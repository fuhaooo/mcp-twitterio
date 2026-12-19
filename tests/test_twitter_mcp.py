"""
Twitter API MCP服务的测试
"""
import asyncio

import httpx
import pytest

import main
from mcp.server.fastmcp import FastMCP
from main import mcp


def test_mcp_instance():
    """测试MCP实例是否正确创建"""
    assert isinstance(mcp, FastMCP)
    assert mcp.name == "TwitterAPI Client"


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
        "advanced_search_tweets"
    ]
    
    tool_names = [tool.name for tool in asyncio.run(mcp.list_tools())]
    for tool in required_tools:
        assert tool in tool_names, f"工具 '{tool}' 未注册"


@pytest.fixture
def requests_seen(monkeypatch):
    monkeypatch.delenv("BLIPBIRD_API_KEY", raising=False)
    monkeypatch.delenv("TWITTER_API_KEY", raising=False)
    seen = []
    client = httpx.AsyncClient

    def handle(request):
        seen.append(request)
        if request.url.host == "api.twitterapi.io":
            return httpx.Response(410)
        if request.url.params.get("query") == "limited":
            return httpx.Response(429)
        return httpx.Response(200, json={"tweets": [], "next_cursor": "next"})

    def create(**kwargs):
        return client(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(main.httpx, "AsyncClient", create)
    return seen


def test_search_cursor_and_credentials(requests_seen, monkeypatch):
    monkeypatch.setenv("TWITTER_API_KEY", "legacy")
    monkeypatch.setenv("BLIPBIRD_API_KEY", " new ")
    result = asyncio.run(main.advanced_search_tweets("X & Y", cursor="a+b"))
    assert result["next_cursor"] == "next"
    request, = requests_seen
    assert request.url.host == "api.blipbird.com"
    assert request.headers["X-API-Key"] == "new"
    assert request.url.path == "/twitter/tweet/advanced_search"
    assert dict(request.url.params) == {"query": "X & Y", "queryType": "Latest", "cursor": "a+b"}


def test_legacy_key_stays_on_legacy_host(requests_seen, monkeypatch):
    monkeypatch.setenv("TWITTER_API_KEY", "legacy")
    with pytest.raises(httpx.HTTPStatusError) as error:
        asyncio.run(main.get_user_info_by_username("user&extra=1"))
    assert error.value.response.status_code == 410
    request, = requests_seen
    assert request.url.host == "api.twitterapi.io"
    assert request.headers["X-API-Key"] == "legacy"
    assert dict(request.url.params) == {"userName": "user&extra=1"}


def test_rate_limit_never_switches_hosts(requests_seen, monkeypatch):
    monkeypatch.setenv("TWITTER_API_KEY", "legacy")
    monkeypatch.setenv("BLIPBIRD_API_KEY", "new")
    with pytest.raises(httpx.HTTPStatusError) as error:
        asyncio.run(main.advanced_search_tweets("limited"))
    assert error.value.response.status_code == 429
    assert len(requests_seen) == 1


def test_missing_key_fails_locally(requests_seen):
    with pytest.raises(ValueError, match="BLIPBIRD_API_KEY"):
        asyncio.run(main.get_client())
    assert requests_seen == []
