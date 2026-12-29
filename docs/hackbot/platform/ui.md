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

**It is styled with Tailwind.** The app and the docs share one stylesheet,
[app/globals.css](../../../services/hackbot-ui/app/globals.css), which sets the colors for
both. Don't add rules for bare elements there, such as `button` or `a`: they would also
restyle the docs. Use utility classes, or the shared pieces in
[components/ui.tsx](../../../services/hackbot-ui/components/ui.tsx).

## The documentation site

The UI serves these docs at `/docs`, using [Fumadocs](https://fumadocs.dev). Unlike the rest
of the UI, everything under `/docs` is public, as it already is on GitHub, so don't put
anything there that needs a sign-in.

The pages stay plain Markdown that also reads well on GitHub, so
[the site adapts to them](../../../services/hackbot-ui/lib/docs-markdown.ts):

- A page has to start with a `# Title`, or the UI doesn't build. A `README.md` is the first
  page of its folder.
- Links between these docs stay on the site. Links to anything else in the repository go to
  GitHub.
- Diagrams are `mermaid` code blocks, which GitHub draws too. The site
  [draws them at build time](../../../services/hackbot-ui/components/Mermaid.tsx) with a
  different renderer, so check a new one in both. It leaves out half of a two-way arrow.
- `meta.json` sets the order of a folder's pages. Pages it doesn't list come last.

The pages are built into the image, so a change to them appears with the next release of the
UI.

## Local development

`docker compose up` in the service's folder starts the UI with a local API and
[sample runs](api.md#sample-runs). You sign in on a separate local page, which isn't part of
the production image: the UI itself has no way around the login.

After you change `package.json`, update the lock file with `npm install --package-lock-only`,
then run `docker compose up --build -V`.

To run it without Docker, copy `.env.example` to `.env.local` and fill it in. You need an API
to connect to, and a Google OAuth client. Then run `npm install` and `npm run dev`.
