import assert from "node:assert/strict";
import { test } from "node:test";

import { requesterHeaders } from "./requester.ts";

test("the Google account is sent when the session has its ID", () => {
  assert.deepEqual(
    requesterHeaders({ email: "dev@mozilla.com", googleId: "108372044321234567890" }),
    {
      "X-On-Behalf-Of": "dev@mozilla.com",
      "Hackbot-Source": "ui",
      "Hackbot-Requester-Identity-Provider": "google",
      "Hackbot-Requester-Id": "108372044321234567890",
      "Hackbot-Requester-Username": "dev%40mozilla.com",
    }
  );
});

test("no account is sent without the Google account ID", () => {
  assert.deepEqual(requesterHeaders({ email: "dev@mozilla.com", googleId: null }), {
    "X-On-Behalf-Of": "dev@mozilla.com",
    "Hackbot-Source": "ui",
  });
});
