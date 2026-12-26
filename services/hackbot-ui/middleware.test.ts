import assert from "node:assert/strict";
import { unstable_doesMiddlewareMatch } from "next/experimental/testing/server";
import { test } from "vitest";

import { config } from "./middleware.ts";

function needsLogin(url: string) {
  return unstable_doesMiddlewareMatch({ config, nextConfig: {}, url });
}

test("the docs and their search are public", () => {
  for (const url of [
    "/docs",
    "/docs/",
    "/docs/platform/ui",
    "/docs/search?query=agent",
  ]) {
    assert.equal(needsLogin(url), false, url);
  }
});

test("everything else needs a login", () => {
  for (const url of [
    "/",
    "/runs/1",
    "/runs/docs",
    "/docs-admin",
    "/docsearch",
    "/api/agents",
    "/api/runs",
    "/api/runs/1/artifacts/docs/a.txt",
    "/api/docs",
  ]) {
    assert.equal(needsLogin(url), true, url);
  }
});
