// The signed-in person a run is created for.
export interface Requester {
  email: string;
  googleId: string | null;
}

// Headers telling hackbot-api where a run comes from and who asked for it.
export function requesterHeaders(requester: Requester): Record<string, string> {
  const headers: Record<string, string> = {
    "X-On-Behalf-Of": requester.email,
    "Hackbot-Source": "ui",
  };
  // Sessions from before the Google account ID was kept have none; the email
  // is never sent as the ID instead.
  if (requester.googleId) {
    headers["Hackbot-Requester-Identity-Provider"] = "google";
    headers["Hackbot-Requester-Id"] = requester.googleId;
    // Headers are ASCII-only, so the name is percent-encoded.
    headers["Hackbot-Requester-Username"] = encodeURIComponent(requester.email);
  }
  return headers;
}
