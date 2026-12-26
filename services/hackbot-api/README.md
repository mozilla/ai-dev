# Hackbot API

The service that starts Hackbot's agents, tracks their runs, and applies the
actions they record. The [UI](../hackbot-ui) is one of its clients.

## Local development

```bash
cd services/hackbot-api
docker compose up --build
```

This runs the API at http://localhost:8080 with its own Postgres database, and
needs no credentials or configuration. Migrations run on every start, and edits
to `app/` reload live. To run the UI with it, start
[the UI's Compose file](../hackbot-ui/README.md#with-docker-compose) instead,
which includes this one.

Requests need the local API key:

```bash
curl -H "X-API-Key: local" http://localhost:8080/runs
```

The interactive API docs are at http://localhost:8080/docs.

### What works locally

Nothing here can change the real services: every credential is a placeholder, and
Bugzilla and Phabricator also point to a dead address. A `.env` file is not read.
So:

- Reading runs, actions and the sample artifacts works.
- Triggering a run records it, but it fails to start, as there is no Google Cloud
  to run it on.
- Applying a run's actions marks them as failed.

Two things differ from production:

- `DB_HOST` makes the API connect straight to that Postgres host. Without it, the
  API uses the Cloud SQL connector.
- The API is served from `dev/main.py`, which wraps the real app to serve the
  sample runs' artifacts from disk instead of Google Cloud Storage. `dev/` is not
  part of the production image.

### Sample runs

On every start, `dev/seed.py` adds the runs in `dev/sample_runs/` that are not in
the database yet. Each directory is one run:

- `run.json` describes it:

  | Field          | Purpose                                                                                                                 |
  | -------------- | ----------------------------------------------------------------------------------------------------------------------- |
  | `run_id`       | A unique UUID. The UI shows its first characters                                                                        |
  | `agent`        | An agent name from `app/agents.py`                                                                                      |
  | `status`       | A run status, such as `succeeded`                                                                                       |
  | `minutes_ago`  | How long before seeding the run was created                                                                             |
  | `inputs`       | The agent's inputs, checked against its input schema                                                                    |
  | `requested_by` | Optional email. Without it, the run shows as automation                                                                 |
  | `findings`     | Optional. What the agent reported                                                                                       |
  | `actions`      | Optional. Each has a `type`, `params` and `status`, and can have a `result` or `error`. Needs `findings`, even if empty |
  | `error`        | Optional. Why the run failed                                                                                            |

- `artifacts/` holds the run's artifacts, if any, under the names they are listed
  by. Avoid `.log` files, as the repository's `.gitignore` skips them.

Runs already in the database are not updated. After editing a sample, start over
with an empty database, which also deletes any runs you created:

```bash
docker compose down -v
docker compose up
```

The UI's Compose file has a database of its own, so run these from the directory
you started the stack in.

## Tests

```bash
cd services/hackbot-api
uv run --extra dev pytest
```
