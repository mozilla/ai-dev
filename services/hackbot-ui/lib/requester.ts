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
    "Hackbot-Requester-Username": requester.email,
  };
}
