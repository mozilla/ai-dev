import assert from "node:assert/strict";
import { test } from "node:test";

import {
  attachmentFiles,
  charCount,
  checkAttachments,
  MAX_ATTACHMENT_BYTES,
  MAX_FIELD_CHARS,
  OTHER_DETAILS_NAME,
  overLimitMessage,
} from "./attachments.ts";

test("counts an emoji as one character, as the API does", () => {
  assert.equal(charCount("😀😀"), 2);
  assert.equal("😀😀".length, 4);
});

test("a field at the limit is fine", () => {
  assert.equal(overLimitMessage("Test scope", "a".repeat(MAX_FIELD_CHARS)), null);
});

test("a field over the limit points to Other details", () => {
  const message = overLimitMessage("Test scope", "a".repeat(8001));
  assert.match(message ?? "", /Test scope is 8,001 characters/);
  assert.match(message ?? "", /8,000 character limit/);
  assert.match(message ?? "", /Other details/);
});

test("other details become a text file before the picked files", async () => {
  const picked = new File(["png"], "shot.png", { type: "image/png" });

  const files = attachmentFiles("  More context  ", [picked]);

  assert.deepEqual(
    files.map((f) => f.name),
    [OTHER_DETAILS_NAME, "shot.png"]
  );
  assert.equal(files[0].type, "text/plain");
  assert.equal(await files[0].text(), "More context");
});

test("empty other details add no file", () => {
  assert.deepEqual(attachmentFiles("   ", []), []);
});

test("valid files pass", () => {
  assert.equal(
    checkAttachments([
      { name: OTHER_DETAILS_NAME, size: 10 },
      { name: "Screen shot 1.png", size: MAX_ATTACHMENT_BYTES },
    ]),
    null
  );
});

test("more than ten files are refused", () => {
  const files = Array.from({ length: 11 }, (_, i) => ({
    name: `f${i}.txt`,
    size: 1,
  }));
  assert.match(checkAttachments(files) ?? "", /at most 10 files/);
});

test("files over 10 MB are refused", () => {
  assert.match(
    checkAttachments([{ name: "big.pdf", size: MAX_ATTACHMENT_BYTES + 1 }]) ?? "",
    /"big.pdf" is over the 10 MB limit/
  );
});

test("files over 30 MB together are refused", () => {
  const files = ["a.pdf", "b.pdf", "c.pdf", "d.pdf"].map((name) => ({
    name,
    size: MAX_ATTACHMENT_BYTES,
  }));
  assert.equal(checkAttachments(files.slice(0, 3)), null);
  assert.match(checkAttachments(files) ?? "", /30 MB limit in total/);
});

test("unsafe names are refused", () => {
  for (const name of [".hidden", "a/b.png", "shot.png ", "café.png"]) {
    assert.match(checkAttachments([{ name, size: 1 }]) ?? "", /Rename/, name);
  }
});

test("duplicate names are refused", () => {
  assert.match(
    checkAttachments([
      { name: "shot.png", size: 1 },
      { name: "shot.png", size: 1 },
    ]) ?? "",
    /Two files are named "shot.png"/
  );
});

test("a picked file can't take the Other details name", () => {
  assert.match(
    checkAttachments([
      { name: OTHER_DETAILS_NAME, size: 1 },
      { name: OTHER_DETAILS_NAME, size: 1 },
    ]) ?? "",
    /that name is used for Other details/
  );
});
