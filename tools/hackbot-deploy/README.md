# hackbot-deploy

The tool behind Hackbot's releases. It reads the `[deploy]` table of each agent's
`hackbot.toml`, records which image runs in each environment, and promotes and rolls back.
Terraform owns the infrastructure, and this owns which image runs on it.

- To release something: [shipping an agent](../../docs/hackbot/agents/shipping.md), or
  [operating the platform](../../docs/hackbot/platform/operations.md).
- The `hackbot.toml` tables, the commands and what a deploy checks:
  [the deployment reference](../../docs/hackbot/platform/deployment.md).
- Agents that run on their own VM: [Cloud Batch runners](../../docs/hackbot/platform/cloud-batch.md).

## Run it

From the repo root, with Application Default Credentials:

```sh
uv run --package hackbot-deploy python -m hackbot_deploy --help
```
