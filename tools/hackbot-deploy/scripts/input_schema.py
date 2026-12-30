"""Print an agent's inputs as JSON Schema, for hackbot-api to validate requests with.

    python - <agent> < tools/hackbot-deploy/scripts/input_schema.py

The build pipes it into the image it just built (agents/cloudbuild.yaml), since it
imports the agent, so it can only use what every agent has. The release checks the
schema and stores it in the agent's deployment record with what it reads from
``hackbot.toml``.
"""

import argparse
import importlib
import json

from hackbot_runtime import BaseAgentInputs


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("agent", help="The agent's name, as in agents/<name>.")
    args = parser.parse_args()
    module_name = f"hackbot_agents.{args.agent.replace('-', '_')}.__main__"
    model = getattr(importlib.import_module(module_name), "AgentInputs", None)
    if not (isinstance(model, type) and issubclass(model, BaseAgentInputs)):
        parser.error(f"{module_name} has no AgentInputs based on BaseAgentInputs")
    print(json.dumps(model.model_json_schema()))


if __name__ == "__main__":
    main()
