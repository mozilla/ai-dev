import assert from "node:assert/strict";
import { test } from "node:test";

import { requesterHeaders } from "./requester.ts";

test("the requester's Google account is sent with the run", () => {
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
