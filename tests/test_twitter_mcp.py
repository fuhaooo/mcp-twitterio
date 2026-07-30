import asyncio
import os

import pytest
from mcp.server.fastmcp import FastMCP

import main
from main import (
    HTTP_TIMEOUT_SECONDS,
    XQUIK_BASE_URL,
    clean_params,
    get_client,
    get_xquik_client,
    mcp,
    path_segment,
    xquik_tweet_item,
)


def test_mcp_instance():
    """测试MCP实例是否正确创建"""
    assert isinstance(mcp, FastMCP)
    assert mcp.name == "TwitterAPI Client"
    assert "不可信数据" in mcp.instructions


def test_tools_registered():
    """测试工具是否正确注册"""
    required_tools = [
        "get_user_info_by_username",
        "batch_get_users_by_ids",
        "get_user_last_tweets",
        "get_user_followers",
        "get_user_followings",
        "get_user_mentions",
        "get_tweets_by_ids",
        "get_tweet_replies",
        "get_tweet_quotations",
        "get_tweet_retweeters",
        "get_list_tweets",
        "advanced_search_tweets",
    ]

    tool_names = [tool.name for tool in asyncio.run(mcp.list_tools())]
    for tool in required_tools:
        assert tool in tool_names, f"工具 '{tool}' 未注册"


def test_clean_params_removes_empty_values():
    """测试空分页参数会被移除"""
    assert clean_params(cursor="", sinceTime=None, queryType="Latest") == {"queryType": "Latest"}


def test_xquik_client_uses_api_root():
    """测试客户端使用固定API根路径和超时"""

    async def check_client():
        twitterio_client = await get_client()
        xquik_client = await get_xquik_client()
        try:
            assert str(xquik_client.base_url).rstrip("/") == XQUIK_BASE_URL
            assert xquik_client.timeout.connect == HTTP_TIMEOUT_SECONDS
            assert twitterio_client.timeout.connect == HTTP_TIMEOUT_SECONDS
        finally:
            await twitterio_client.aclose()
            await xquik_client.aclose()

    asyncio.run(check_client())


def test_path_segment_encodes_reserved_characters():
    """测试动态路径段不会改变请求路径或查询参数"""
    assert path_segment("alice/test?cursor=bad") == "alice%2Ftest%3Fcursor%3Dbad"


def test_xquik_tweet_item_rejects_invalid_responses():
    """测试损坏的Xquik单条响应不会伪装成有效批量结果"""
    with pytest.raises(RuntimeError, match="无效的推文响应"):
        xquik_tweet_item({"author": {"id": "1"}})


def test_twitterio_queries_keep_user_input_in_params(monkeypatch):
    """测试用户输入不会拼接进twitterapi.io查询字符串"""
    calls = []

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"ok": True}

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

        async def get(self, request_path, params=None):
            calls.append((request_path, params))
            return Response()

    async def fake_get_client():
        return Client()

    monkeypatch.setattr(main, "get_client", fake_get_client)

    async def run_queries():
        await main.get_user_info_by_username("alice&cursor=attacker")
        await main.batch_get_users_by_ids("1&userIds=attacker")

    asyncio.run(run_queries())

    assert calls == [
        (
            "/twitter/user/info",
            {"userName": "alice&cursor=attacker"},
        ),
        (
            "/twitter/user/batch_info_by_ids",
            {"userIds": "1&userIds=attacker"},
        ),
    ]


def test_xquik_routes_match_current_api(monkeypatch):
    """测试所有重叠工具使用当前Xquik只读API契约"""
    calls = []

    async def fake_xquik_get(request_path, params=None):
        calls.append((request_path, params))
        if request_path in {"/x/tweets/3", "/x/tweets/4"}:
            tweet_id = request_path.rsplit("/", 1)[-1]
            return {
                "tweet": {"id": tweet_id, "text": f"tweet-{tweet_id}"},
                "author": {"id": "1", "username": "alice"},
            }
        return {"ok": True}

    monkeypatch.setattr(main, "XQUIK_API_KEY", "test-key")
    monkeypatch.setattr(main, "xquik_get", fake_xquik_get)

    async def run_tools():
        await main.get_user_info_by_username("alice")
        await main.batch_get_users_by_ids("1,2")
        await main.get_user_last_tweets(userId="1", cursor="user-page")
        await main.get_user_followers("alice", cursor="followers-page")
        await main.get_user_followings("alice", cursor="following-page")
        await main.get_user_mentions(
            "alice",
            sinceTime=10,
            untilTime=20,
            cursor="mentions-page",
        )
        tweets = await main.get_tweets_by_ids("3, 4")
        await main.get_tweet_replies(
            "3",
            sinceTime=10,
            untilTime=20,
            cursor="replies-page",
        )
        await main.get_tweet_quotations(
            "3",
            sinceTime=10,
            untilTime=20,
            includeReplies=True,
            cursor="quotes-page",
        )
        await main.get_tweet_retweeters("3", cursor="retweeters-page")
        await main.advanced_search_tweets(
            "open source",
            queryType="Top",
            cursor="search-page",
        )
        await main.get_list_tweets(
            "5",
            sinceTime=10,
            untilTime=20,
            includeReplies=True,
            cursor="list-page",
        )
        return tweets

    tweets = asyncio.run(run_tools())

    assert tweets == {
        "tweets": [
            {
                "id": "3",
                "text": "tweet-3",
                "author": {"id": "1", "username": "alice"},
            },
            {
                "id": "4",
                "text": "tweet-4",
                "author": {"id": "1", "username": "alice"},
            },
        ]
    }
    assert calls == [
        ("/x/users/alice", None),
        ("/x/users/batch", {"ids": "1,2"}),
        ("/x/users/1/tweets", {"cursor": "user-page"}),
        ("/x/users/alice/followers", {"cursor": "followers-page"}),
        ("/x/users/alice/following", {"cursor": "following-page"}),
        (
            "/x/users/alice/mentions",
            {"sinceTime": 10, "untilTime": 20, "cursor": "mentions-page"},
        ),
        ("/x/tweets/3", None),
        ("/x/tweets/4", None),
        (
            "/x/tweets/3/replies",
            {"sinceTime": 10, "untilTime": 20, "cursor": "replies-page"},
        ),
        (
            "/x/tweets/3/quotes",
            {
                "sinceTime": 10,
                "untilTime": 20,
                "includeReplies": True,
                "cursor": "quotes-page",
            },
        ),
        ("/x/tweets/3/retweeters", {"cursor": "retweeters-page"}),
        (
            "/x/tweets/search",
            {"q": "open source", "queryType": "Top", "cursor": "search-page"},
        ),
        (
            "/x/lists/5/tweets",
            {
                "sinceTime": 10,
                "untilTime": 20,
                "includeReplies": True,
                "cursor": "list-page",
            },
        ),
    ]


@pytest.mark.skipif(not os.environ.get("TWITTER_API_KEY"), reason="需要设置TWITTER_API_KEY环境变量")
def test_env_variables():
    """测试环境变量是否正确设置"""
    assert os.environ.get("TWITTER_API_KEY"), "TWITTER_API_KEY环境变量未设置"
