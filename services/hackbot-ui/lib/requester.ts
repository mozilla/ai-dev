export interface Requester {
  email: string;
  googleId: string;
  name: string;
}

// JSON.stringify keeps non-ASCII characters as they are, but header values
// must be ASCII, so escape the rest as JSON \uXXXX.
function jsonStringifyAscii(value: unknown): string {
  return JSON.stringify(value).replace(
    /[\u007f-\uffff]/g,
    (chr) => `\\u${chr.charCodeAt(0).toString(16).padStart(4, "0")}`
  );
}

export function requesterHeaders(requester: Requester): Record<string, string> {
  return {
    // TODO: drop X-On-Behalf-Of once hackbot-api reads only Hackbot-Requester.
    "X-On-Behalf-Of": requester.email,
    "Hackbot-Source": "ui",
    "Hackbot-Requester": jsonStringifyAscii({
      provider: "google",
      id: requester.googleId,
      nick: requester.email.split("@")[0],
      name: requester.name,
      email: requester.email,
    }),
  };
}
