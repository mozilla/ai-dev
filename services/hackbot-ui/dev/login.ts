// Local development only: signs you in to the UI without Google.
//
// Sessions are stateless cookies signed with BETTER_AUTH_SECRET, and browsers
// share localhost cookies across ports. So this server, holding the same local
// secret, can issue a session the UI accepts, and the UI itself needs no login
// bypass. It is run by compose.yml and is not part of the production image.
import { createServer } from "node:http";

import { betterAuth } from "better-auth";

import { auth } from "../lib/auth.ts";

const PORT = 3001;
const UI_URL = process.env.BETTER_AUTH_URL as string;

createServer(async (req, res) => {
  if (req.url !== "/") {
    res.writeHead(404).end();
    return;
  }
  try {
    // A new instance each time starts with an empty in-memory store, so the
    // same developer can sign up again.
    const devAuth = betterAuth({
      ...auth.options,
      emailAndPassword: { enabled: true },
    });
    const { headers } = await devAuth.api.signUpEmail({
      body: {
        name: "Local Developer",
        email: "local-developer@mozilla.com",
        password: crypto.randomUUID(),
        googleId: "local-developer",
      },
      returnHeaders: true,
    });
    res
      .writeHead(302, {
        Location: UI_URL,
        "Set-Cookie": headers.getSetCookie(),
      })
      .end();
  } catch (err) {
    console.error(err);
    res.writeHead(500).end("Sign-in failed, see the container's log.");
  }
}).listen(PORT, () => {
  console.log(`Open http://localhost:${PORT} to sign in to ${UI_URL}`);
});
