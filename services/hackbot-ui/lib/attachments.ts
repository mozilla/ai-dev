// The same limits as hackbot-api, which checks them again.

export const MAX_ATTACHMENTS = 10;
export const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024;
// Base64 adds a third, and Cloud Run refuses requests over 32 MiB.
export const MAX_ATTACHMENTS_TOTAL_BYTES = 20 * 1024 * 1024;
export const DETAILS_NAME = "details.md";

const NAME_PATTERN = /^[A-Za-z0-9](?:[A-Za-z0-9._ -]*[A-Za-z0-9._-])?$/;

export function attachmentFiles(details: string, picked: File[]): File[] {
  const file = new File([details.trim()], DETAILS_NAME, { type: "text/markdown" });
  return [file, ...picked];
}

export function checkAttachments(
  files: { name: string; size: number }[]
): string | null {
  if (files.length > MAX_ATTACHMENTS) {
    return (
      `Attach at most ${MAX_ATTACHMENTS - 1} files, since Details is sent as one.`
    );
  }
  const seen = new Set<string>();
  for (const file of files) {
    if (!NAME_PATTERN.test(file.name) || file.name.length > 255) {
      return (
        `Rename "${file.name}": use only letters, digits, spaces, dots, ` +
        "dashes and underscores, starting with a letter or digit."
      );
    }
    if (seen.has(file.name)) {
      return file.name === DETAILS_NAME
        ? `Rename your "${DETAILS_NAME}" file: that name is used for Details.`
        : `Two files are named "${file.name}". Rename one of them.`;
    }
    seen.add(file.name);
    if (file.size > MAX_ATTACHMENT_BYTES) {
      return `"${file.name}" is over the 10 MB limit.`;
    }
  }
  const total = files.reduce((sum, file) => sum + file.size, 0);
  if (total > MAX_ATTACHMENTS_TOTAL_BYTES) {
    return "The attachments are over the 20 MB limit in total.";
  }
  return null;
}

export interface InlineAttachment {
  source: "inline";
  encoding: "text" | "base64";
  content_type: string;
  data: string;
}

function base64(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return btoa(binary);
}

// Details is sent as text, and picked files as base64.
export async function inlineAttachments(
  files: File[]
): Promise<Record<string, InlineAttachment>> {
  const attachments: Record<string, InlineAttachment> = {};
  for (const file of files) {
    const content_type = file.type || "application/octet-stream";
    attachments[file.name] =
      file.name === DETAILS_NAME
        ? { source: "inline", encoding: "text", content_type, data: await file.text() }
        : {
            source: "inline",
            encoding: "base64",
            content_type,
            data: base64(new Uint8Array(await file.arrayBuffer())),
          };
  }
  return attachments;
}
