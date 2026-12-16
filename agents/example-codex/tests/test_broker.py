"""The broker serves Codex only the read tools the agent needs, over HTTP."""

from agent_tools.mcp_server import serve
from hackbot_agents.example_codex import broker
from hackbot_agents.example_codex.config import BUGZILLA_READ_TOOLS
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def _inputs() -> broker.BrokerInputs:
    return broker.BrokerInputs(
        bugzilla_api_url="https://bugzilla.example.com/rest",
        bugzilla_api_key="k" * 40,
    )


async def test_broker_serves_only_the_read_tools():
    server = broker.build_server(_inputs())

    async with (
        serve(server) as url,
        streamable_http_client(url) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        names = {t.name for t in (await session.list_tools()).tools}

    assert names == set(BUGZILLA_READ_TOOLS)
