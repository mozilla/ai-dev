# Hackbot UI

The web interface of [`hackbot-api`](../hackbot-api), built with Next.js. It keeps no state
of its own: runs come from the API.

- How people use it: [the usage guide](../../docs/hackbot/usage/README.md).
- Architecture, sign-in, deployment and environment variables:
  [the UI page](../../docs/hackbot/platform/ui.md).

## Run it locally

This runs the UI with a local API, a database and sample runs. It needs no credentials:

```bash
cd services/hackbot-ui
docker compose up --build
```

Open http://localhost:3001 to sign in. It sends you to the UI at http://localhost:3000.
Edits to the UI and to `hackbot-api/app` reload live. Runs can't start and actions can't be
applied, since [the local API has no real credentials](../../docs/hackbot/platform/api.md#what-works-locally).

To run it without Docker, or to change its dependencies, see
[local development](../../docs/hackbot/platform/ui.md#local-development).

## Test it

```bash
npm install
npm test
```
