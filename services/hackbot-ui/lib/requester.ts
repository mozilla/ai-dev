// The signed-in person a run is created for.
export interface Requester {
  email: string;
  googleId: string;
}

// Headers telling hackbot-api where a run comes from and who asked for it.
export function requesterHeaders(requester: Requester): Record<string, string> {
  return {
    "X-On-Behalf-Of": requester.email,
    "Hackbot-Source": "ui",
    "Hackbot-Requester-Identity-Provider": "google",
    "Hackbot-Requester-Id": requester.googleId,
    // Headers are ASCII-only, so the name is percent-encoded.
    "Hackbot-Requester-Username": encodeURIComponent(requester.email),
  };
}
