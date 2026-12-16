"""Bugzilla MCP broker.

Sidecar container that holds the Bugzilla API key and serves the read-only
Bugzilla MCP tools over HTTP. Codex, in the agent container of the same Cloud
Run Job task, connects to it at ``BROKER_URL/mcp``. The agent container itself
binds no Bugzilla credentials.
"""

import logging

import uvicorn
from agent_tools import bugzilla
from agent_tools.mcp_server import build_mcp_server
from bugzilla_client import BugzillaClient, BugzillaSettings
from fastmcp import FastMCP
from hackbot_agents.example_codex.config import BUGZILLA_READ_TOOLS
from pydantic_settings import BaseSettings, SettingsConfigDict
from starlette.applications import Starlette

log = logging.getLogger(__name__)


class BrokerInputs(BaseSettings):
    bugzilla_api_url: str
    bugzilla_api_key: str
    host: str = "0.0.0.0"
    port: int = 8765

    model_config = SettingsConfigDict(extra="ignore")


def build_server(inputs: BrokerInputs) -> FastMCP:
    client = BugzillaClient(
        BugzillaSettings(
            api_url=inputs.bugzilla_api_url, api_key=inputs.bugzilla_api_key
        )
    )
    return build_mcp_server(
        "bugzilla",
        bugzilla.BugzillaContext(client=client),
        [t for t in bugzilla.TOOLS if t.name in BUGZILLA_READ_TOOLS],
    )


def build_app(inputs: BrokerInputs) -> Starlette:
    return build_server(inputs).http_app(
        path="/mcp", stateless_http=True, json_response=True
    )


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    inputs = BrokerInputs()  # type: ignore[call-arg]
    log.info("bugzilla broker starting on %s:%d (read-only)", inputs.host, inputs.port)
    uvicorn.run(build_app(inputs), host=inputs.host, port=inputs.port, log_config=None)


if __name__ == "__main__":
    main()
