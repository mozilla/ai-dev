# The UI

[hackbot-ui](../../../services/hackbot-ui/) is the web interface: a Next.js application, and a
client of the [API](api.md). It has no database.

## How it works

**The browser never talks to the API.** It calls the UI's own server, which checks the session
and then calls the API with its key. So the key stays on the server, and the name of the person
asking comes from their session, not from the browser.

**Sign-in uses Google, for `@mozilla.com` accounts only.** The domain is checked at sign-in,
and again on every request. The session lives in an encrypted cookie, so every instance of the
UI has to share the same secret.

**It has its own list of agents**, in [lib/agents.ts](../../../services/hackbot-ui/lib/agents.ts),
and a form for each one's inputs. A new agent has to be added there as well as in the API.

## Local development

`docker compose up` in the service's folder starts the UI with a local API and
[sample runs](api.md#sample-runs). You sign in on a separate local page, which isn't part of
the production image: the UI itself has no way around the login.

After you change `package.json`, update the lock file with `npm install --package-lock-only`,
then run `docker compose up --build -V`.

To run it without Docker, copy `.env.example` to `.env.local` and fill it in. You need an API
to connect to, and a Google OAuth client. Then run `npm install` and `npm run dev`.
