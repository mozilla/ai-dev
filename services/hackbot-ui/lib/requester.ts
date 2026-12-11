// The signed-in person a run is created for.
export interface Requester {
  email: string;
  googleId: string;
  name: string;
}

// JSON.stringify keeps non-ASCII characters as they are, but header values
// must be ASCII, so escape the rest as JSON \uXXXX.
function jsonStringifyForHeader(value: unknown): string {
  return JSON.stringify(value).replace(
    /[\u007f-\uffff]/g,
    (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`
  );
}

// Headers telling hackbot-api where a run comes from and who asked for it.
export function requesterHeaders(requester: Requester): Record<string, string> {
  return {
    "X-On-Behalf-Of": requester.email,
    "Hackbot-Source": "ui",
    "Hackbot-Requester": jsonStringifyForHeader({
      provider: "google",
      id: requester.googleId,
      // Only @mozilla.com accounts sign in, so this is their Mozilla username.
      nick: requester.email.split("@")[0],
      name: requester.name,
      email: requester.email,
    }),
  };
}
