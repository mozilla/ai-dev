import assert from "node:assert/strict";
import { test } from "node:test";
import { createElement } from "react";
import { renderToString } from "react-dom/server";

import { FindingsView } from "./FindingsView.tsx";

test("server-rendered findings use production Bugzilla links before hydration", () => {
  const findings = { bug_id: 123, nested: [{ bug_id: 456 }] };
  const html = renderToString(createElement(FindingsView, { findings }));

  for (const id of [123, 456]) {
    assert.ok(
      html.includes(`href="https://bugzilla.mozilla.org/show_bug.cgi?id=${id}"`)
    );
  }
});
