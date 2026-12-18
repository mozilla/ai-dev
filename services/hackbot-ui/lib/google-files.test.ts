import assert from "node:assert/strict";
import { test } from "node:test";

import {
  attachmentName,
  driveErrorReason,
  exportFormat,
  findGoogleFileLinks,
  toFile,
  UNREAD_LINKS_NAME,
  unreadLinksFile,
} from "./google-files.ts";

const DOC_ID = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789";

test("finds Docs, Sheets, Slides and Drive links in any of the texts", () => {
  const links = findGoogleFileLinks(
    `Spec: https://docs.google.com/document/d/${DOC_ID}/edit?tab=t.0.`,
    "Data in https://docs.google.com/spreadsheets/d/sheet_id-12345/edit#gid=0",
    "(https://docs.google.com/presentation/d/slides-id-12345/view) and " +
      "https://drive.google.com/file/d/file-id-123456/view?usp=sharing, also " +
      "https://drive.google.com/open?id=open-id-123456"
  );

  assert.deepEqual(
    links.map((link) => link.id),
    [DOC_ID, "sheet_id-12345", "slides-id-12345", "file-id-123456", "open-id-123456"]
  );
  assert.equal(
    links[0].url,
    `https://docs.google.com/document/d/${DOC_ID}/edit?tab=t.0`
  );
  assert.equal(
    links[2].url,
    "https://docs.google.com/presentation/d/slides-id-12345/view"
  );
});

test("a file linked twice is read once", () => {
  const links = findGoogleFileLinks(
    `https://docs.google.com/document/d/${DOC_ID}/edit`,
    `https://docs.google.com/document/d/${DOC_ID}/view`
  );

  assert.equal(links.length, 1);
});

test("other links are left alone", () => {
  assert.deepEqual(
    findGoogleFileLinks(
      "https://bugzilla.mozilla.org/show_bug.cgi?id=123456789 and " +
        "https://docs.google.com/forms and https://example.com/d/abcdefghijkl"
    ),
    []
  );
});

test("Google's own formats are exported as text", () => {
  assert.deepEqual(exportFormat("application/vnd.google-apps.document"), {
    mimeType: "text/markdown",
    extension: "md",
  });
  assert.equal(exportFormat("application/pdf"), null);
  assert.throws(() => exportFormat("application/vnd.google-apps.form"));
});

test("access failures say what to do", () => {
  const url = "https://docs.google.com/document/d/x/edit";

  assert.match(driveErrorReason(403, url), /don't have access.*share it/);
  assert.match(driveErrorReason(404, url), /not found/);
  assert.match(driveErrorReason(401, url), /sign in again/);
  assert.match(driveErrorReason(500, url), /failed \(500\)/);
});

test("names are made safe and unique", () => {
  const taken = new Set(["Tab Groups spec.md"]);

  assert.equal(attachmentName("Tab Groups spec", "md", taken), "Tab Groups spec-2.md");
  assert.equal(attachmentName("Tab Groups spec", "md", taken), "Tab Groups spec-3.md");
  assert.equal(attachmentName("[Draft] Q3: plan/v2", "md", taken), "Draft Q3 plan v2.md");
  assert.equal(attachmentName("report.pdf", "", taken), "report.pdf");
  assert.equal(attachmentName("???", "txt", taken), "google-file.txt");
});

test("text files start with their source link", async () => {
  const file = toFile(
    {
      url: "https://docs.google.com/document/d/x/edit",
      title: "Spec",
      extension: "md",
      contentType: "text/markdown",
      base64: btoa("# Spec"),
    },
    new Set()
  );

  assert.equal(file.name, "Spec.md");
  assert.equal(
    await file.text(),
    "Source: https://docs.google.com/document/d/x/edit\n\n# Spec"
  );
});

test("other files are kept as they are", async () => {
  const file = toFile(
    {
      url: "https://drive.google.com/file/d/x/view",
      title: "plan.pdf",
      extension: "",
      contentType: "application/pdf",
      base64: btoa("%PDF"),
    },
    new Set()
  );

  assert.equal(file.name, "plan.pdf");
  assert.equal(await file.text(), "%PDF");
});

test("links that couldn't be read are listed for the agent", async () => {
  const file = unreadLinksFile([{ url: "https://a", reason: "No access." }]);

  assert.equal(file.name, UNREAD_LINKS_NAME);
  assert.match(await file.text(), /- https:\/\/a: No access\./);
});
