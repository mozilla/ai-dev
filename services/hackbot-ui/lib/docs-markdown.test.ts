import assert from "node:assert/strict";
import { test } from "vitest";

import { resolveLink, toSitePath } from "./docs-markdown.ts";

test("README.md becomes its folder's index", () => {
  assert.equal(toSitePath("README.md"), "index.md");
  assert.equal(toSitePath("guides/README.md"), "guides/index.md");
  assert.equal(toSitePath("api.md"), "api.md");
});

test("links between docs point at site pages", () => {
  const from = "docs/hackbot/agents.md";
  assert.equal(
    resolveLink("actions.md#chaining-agents", from),
    "/docs/actions#chaining-agents"
  );
  assert.equal(resolveLink("README.md", from), "/docs");
  assert.equal(resolveLink("README.md#code-map", from), "/docs#code-map");
  assert.equal(resolveLink("guides/README.md", from), "/docs/guides");
});

test("links to the rest of the repository point at GitHub", () => {
  const from = "docs/hackbot/agents.md";
  assert.equal(
    resolveLink("../../services/hackbot-api/app/agents.py", from),
    "https://github.com/mozilla/ai-dev/blob/master/services/hackbot-api/app/agents.py"
  );
  assert.equal(
    resolveLink("../../agents/", from),
    "https://github.com/mozilla/ai-dev/tree/master/agents/"
  );
  // Docs outside docs/hackbot/ aren't published on the site.
  assert.equal(
    resolveLink("../data.md", from),
    "https://github.com/mozilla/ai-dev/blob/master/docs/data.md"
  );
});

test("absolute links and same-page anchors are unchanged", () => {
  for (const href of ["https://example.com/a.md", "#deduplication", "/runs"]) {
    assert.equal(resolveLink(href, "docs/hackbot/api.md"), href);
  }
});
