"""Print an agent's inputs as JSON Schema, for hackbot-api to validate requests with.

    python - <agent> < tools/hackbot-deploy/scripts/input_schema.py

The build pipes it into the image it just built (agents/cloudbuild.yaml), since it
imports the agent, so it can only use what every agent has. The release stores the
schema in the agent's deployment record with what it reads from ``hackbot.toml``.
"""

import argparse
import importlib
import json
from typing import Any

from pydantic_settings import BaseSettings

# Fields hackbot-api adds to every agent's inputs and handles itself.
_PLATFORM_FIELDS = frozenset({"require_review", "runner"})

# Variables the platform sets on the agent container. An input is passed as the
# variable named after it, so none can have one of these names.
_PLATFORM_ENV = frozenset(
    {
        "BROKER_URL",
        "HACKBOT_RUNNER",
        "PARENT_ARTIFACTS",
        "RESULTS_BUCKET",
        "RESULTS_POLICY_FIELDS",
        "RESULTS_POLICY_URL",
        "RESULTS_PREFIX",
        "RUN_ID",
        "SENTRY_DSN",
        "SOURCE_REPO",
    }
)

# Inputs hackbot-api reads itself, so what they accept isn't the agent's choice.
_SHARED_SCHEMAS = {
    "bug_id": {"type": "integer"},
    "parent_run_id": {"type": "string", "format": "uuid"},
}


class DefinitionError(Exception):
    """The agent's inputs can't be offered to callers as they are."""


def input_schema(model: type[BaseSettings]) -> dict[str, Any]:
    """The JSON Schema of an agent's inputs. Every field is one a caller can set."""
    for name, field in model.model_fields.items():
        if field.alias or field.validation_alias:
            raise DefinitionError(
                f"AgentInputs.{name}: an input can't have an alias, since it is "
                f"passed as {name.upper()}"
            )
        if name in _PLATFORM_FIELDS:
            raise DefinitionError(
                f"AgentInputs.{name}: every agent has this input, and the platform "
                "handles it"
            )
        if name.upper() in _PLATFORM_ENV:
            raise DefinitionError(
                f"AgentInputs.{name}: the platform sets {name.upper()}, so it isn't "
                "an input; get it from the HackbotContext"
            )
    schema = model.model_json_schema()
    for name, shared in _SHARED_SCHEMAS.items():
        declared = schema["properties"].get(name)
        if not declared:
            continue
        for option in declared.get("anyOf", [declared]):
            if option != {"type": "null"} and not option.items() >= shared.items():
                raise DefinitionError(
                    f"AgentInputs.{name}: its schema must be {shared}"
                )
    return schema


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("agent", help="The agent's name, as in agents/<name>.")
    args = parser.parse_args()
    module_name = f"hackbot_agents.{args.agent.replace('-', '_')}.__main__"
    model = getattr(importlib.import_module(module_name), "AgentInputs", None)
    if not (isinstance(model, type) and issubclass(model, BaseSettings)):
        raise DefinitionError(f"{module_name} has no AgentInputs settings class")
    print(json.dumps(input_schema(model)))


if __name__ == "__main__":
    main()
