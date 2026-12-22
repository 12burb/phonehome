"""Uses a running phonehome MCP server the way an assistant does. Runs only when PHONEHOME_MCP_URL is set:

    PHONEHOME_MCP_URL=https://phonehome-nine.vercel.app/mcp pytest -s tests/test_hosted_mcp.py
"""
import asyncio, json, os
import pytest

URL = os.environ.get("PHONEHOME_MCP_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set PHONEHOME_MCP_URL to test a running server")

COMPOSE = """services:
  grafana:
    image: grafana/grafana:latest
  db:
    image: postgres:16
"""


async def session():
    from mcp import ClientSession
    try:
        from mcp.client.streamable_http import streamable_http_client as connect
    except ImportError:  # older mcp 1.x
        from mcp.client.streamable_http import streamablehttp_client as connect
    async with connect(URL) as streams:
        async with ClientSession(streams[0], streams[1]) as s:
            await s.initialize()
            out = {"tools": sorted(t.name for t in (await s.list_tools()).tools)}

            async def call(name, **args):
                r = await s.call_tool(name, args)
                assert not getattr(r, "isError", getattr(r, "is_error", False)), (name, r)
                return json.loads(r.content[0].text)

            out["grafana"] = await call("lookup_app", app="grafana")
            out["unknown"] = await call("lookup_app", app="no-such-app-zz")
            out["media"] = await call("search_apps", category="Media", limit=5)
            out["host"] = await call("lookup_host", host="stats.grafana.org")
            out["audit"] = await call("audit_compose", compose_yaml=COMPOSE)
            out["bad"] = await call("audit_compose", compose_yaml="a: [")
            out["summary"] = await call("registry_summary")
            out["again"] = await call("refresh_registry")
            out["block"] = await call("blocklist", format="hosts")
            return out


def test_an_assistant_can_use_every_tool():
    out = asyncio.run(asyncio.wait_for(session(), 120))
    print(json.dumps({k: out[k] for k in ("tools", "audit")}, indent=1)[:3000])
    assert out["tools"] == ["audit_compose", "blocklist", "lookup_app", "lookup_host", "refresh_registry", "registry_summary", "search_apps"]
    assert out["grafana"]["id"] == "grafana" and out["grafana"]["calls"]
    assert "error" in out["unknown"]
    assert out["media"]["count"] > 5 and len(out["media"]["apps"]) == 5
    assert "grafana" in {m["app"] for m in out["host"]["matches"]}
    assert out["audit"]["exit_code"] == 2 and any(m.startswith("grafana:") for m in out["audit"]["missing_optouts"])
    assert "invalid YAML" in out["bad"]["error"]
    assert "0.0.0.0 stats.grafana.org" in json.dumps(out["block"])
    assert out["summary"]["app_count"] == out["again"]["app_count"] > 10_000
