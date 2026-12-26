# Hackbot UI

How the [web interface](../../../services/hackbot-ui/) works, and how to develop and deploy it.

## Architecture

```
Browser ──> Next.js route handlers (/api/*) ──> hackbot-api (X-API-Key)
            └─ better-auth (Google, @mozilla.com only)
```

The `hackbot-api` key never reaches the browser: every call goes through a
server-side route handler in `app/api/*` that injects the `X-API-Key` header
(see `lib/hackbot.ts`). Those handlers also re-validate the session.

### Authentication

Sign-in is **Google OAuth via [better-auth](https://better-auth.com)**, limited
to `@mozilla.com` accounts:

- **No database, fully stateless.** `lib/auth.ts` configures better-auth with
  no `database`, so the session lives entirely in a signed + encrypted (JWE)
  cookie and the server never queries any store to validate it. The only shared
  state is `BETTER_AUTH_SECRET`. See better-auth's
  [stateless session docs](https://better-auth.com/docs/concepts/session-management#basic-stateless-setup).
- The `@mozilla.com` restriction is enforced in two mode-independent layers:
  the Google provider's `mapProfileToUser` rejects non-Mozilla identities during
  the OAuth callback (before a session is issued), and `getAuthedEmail()`
  (`lib/session.ts`) re-checks the domain on every proxy request. `hd: "mozilla.com"`
  is also passed to Google as a UI hint.
- `middleware.ts` redirects unauthenticated visitors to `/login` (and returns
  `401` JSON for `/api/*`).

## Adding an agent

The agent list in [`lib/agents.ts`](../../../services/hackbot-ui/lib/agents.ts) is shared by the trigger form and the run
filter. The form's fields for each agent are in
[`components/TriggerForm.tsx`](../../../services/hackbot-ui/components/TriggerForm.tsx).

## Local development

### With Docker Compose

Runs the UI together with a local [`hackbot-api`](../../../services/hackbot-api) and its
database. No credentials or configuration needed:

```bash
cd services/hackbot-ui
docker compose up --build
```

Then open http://localhost:3001 to sign in. It creates a session for
`local-developer@mozilla.com` and sends you to the UI at http://localhost:3000.
Open it again whenever you are signed out: the Google button on the login page
only works if you set up an OAuth client in `.env.local`, as below.

- Edits to the UI reload live, and so do edits to `hackbot-api/app`.
- After changing `package.json`, run `npm install --package-lock-only` to update
  the lock file, then `docker compose up --build -V` to refresh `node_modules`.
- The database starts with sample runs covering each status and the main views.
  To add or edit them, see
  [sample runs](api.md#sample-runs).
- New runs fail to start and applying actions fails, as
  [the local API has no real credentials](api.md#what-works-locally).

The sign-in on port 3001 is a separate server, `dev/login.ts`, that shares the
UI's local `BETTER_AUTH_SECRET`. The UI has no login bypass of its own, and
`dev/` is not part of the production image.

### Without Docker

1. Install dependencies:

   ```bash
   npm install
   ```

2. Configure the environment:

   ```bash
   cp .env.example .env.local
   # fill in HACKBOT_API_URL, HACKBOT_API_KEY,
   # BETTER_AUTH_SECRET, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET
   ```

   For the Google OAuth client, add this authorized redirect URI:
   `http://localhost:3000/api/auth/callback/google`

   (No database setup or migration step: auth is stateless.)

3. Run it:

   ```bash
   npm run dev
   ```

   Open http://localhost:3000. You'll be redirected to `/login`.

## Production build / container

Run from the repository root; the Dockerfile builds from the root context.

```bash
docker build -t hackbot-ui -f services/hackbot-ui/Dockerfile .
docker run -p 3000:3000 --env-file services/hackbot-ui/.env.local hackbot-ui
```

The image uses Next.js `output: "standalone"`.

### Cloud Run

Releases go through the [deployment pipeline](deployment.md), by
changing `VERSION`. `./deploy.sh`, described here, deploys the UI on its own to a project
outside that pipeline.

Stateless auth makes this Cloud Run-friendly out of the box: sessions are
self-contained cookies, so they survive scale-to-zero and work across any number
of instances, **as long as every instance shares the same `BETTER_AUTH_SECRET`**
(set it as a secret/env var on the service). No database to provision.

Use `./deploy.sh` (build → push to Artifact Registry → `gcloud run deploy`). It
keeps secrets in Secret Manager and reads everything else from env vars. The
service runs as a **dedicated least-privilege service account**
(`hackbot-ui-run@<project>`) that the script creates and grants
`secretmanager.secretAccessor` on just the three secrets it reads, with no other GCP
permissions (it reaches hackbot-api over HTTPS with the API key, not via IAM).

The hackbot-api key reuses the existing shared **`external-api-key`** secret
(override with `API_KEY_SECRET=...`), so only two UI-specific secrets need
creating: `hackbot-ui-auth-secret` and `hackbot-ui-google-secret`.

```bash
# one-time: enable APIs + create the two UI secrets (see the header of deploy.sh).
# The deployer needs run.admin + iam.serviceAccountUser on the new SA.

# first deploy (no BETTER_AUTH_URL yet: Cloud Run assigns the URL):
PROJECT=my-proj REGION=us-central1 \
HACKBOT_API_URL=https://hackbot-api-xxxx.run.app \
GOOGLE_CLIENT_ID=xxx.apps.googleusercontent.com \
./deploy.sh

# then: add <printed-url>/api/auth/callback/google to the Google OAuth client,
# and re-run with BETTER_AUTH_URL=<printed-url> to finalize.
```

`HACKBOT_API_URL` is the hackbot-api's public Cloud Run URL; `HACKBOT_API_KEY`
must match its `X-API-Key`.

## Environment variables

| Variable               | Purpose                                            |
| ---------------------- | -------------------------------------------------- |
| `HACKBOT_API_URL`      | Base URL of hackbot-api (no trailing slash)        |
| `HACKBOT_API_KEY`      | Value for the `X-API-Key` header (server-side)     |
| `WEAVE_PROJECT`        | Weave `entity/project` for run trace links         |
| `BETTER_AUTH_URL`      | Public base URL of this app                        |
| `BETTER_AUTH_SECRET`   | Session signing secret (`openssl rand -base64 32`) |
| `GOOGLE_CLIENT_ID`     | Google OAuth client ID                             |
| `GOOGLE_CLIENT_SECRET` | Google OAuth client secret                         |
