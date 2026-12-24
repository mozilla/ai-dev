// The same limits as hackbot-api, which checks them again.

export const MAX_FIELD_CHARS = 8000;
export const MAX_OTHER_DETAILS_CHARS = 50000;
export const MAX_ATTACHMENTS = 10;
export const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024;
// Base64 adds a third, and Cloud Run refuses requests over 32 MiB.
export const MAX_ATTACHMENTS_TOTAL_BYTES = 20 * 1024 * 1024;
export const OTHER_DETAILS_NAME = "other-details.txt";

const NAME_PATTERN = /^[A-Za-z0-9](?:[A-Za-z0-9._ -]*[A-Za-z0-9._-])?$/;

// Counts characters as the API does, so an emoji counts once.
export function charCount(text: string): number {
  return [...text].length;
}

export function formatCount(n: number): string {
  return n.toLocaleString("en-US");
}

export function overLimitMessage(label: string, text: string): string | null {
  const count = charCount(text);
  if (count <= MAX_FIELD_CHARS) return null;
  return (
    `${label} is ${formatCount(count)} characters, over the ` +
    `${formatCount(MAX_FIELD_CHARS)} character limit. ` +
    "Put the rest in Other details."
  );
}

export function attachmentFiles(otherDetails: string, picked: File[]): File[] {
  const text = otherDetails.trim();
  if (!text) return picked;
  const details = new File([text], OTHER_DETAILS_NAME, { type: "text/plain" });
  return [details, ...picked];
}

export function checkAttachments(
  files: { name: string; size: number }[]
): string | null {
  if (files.length > MAX_ATTACHMENTS) {
    return (
      `Attach at most ${MAX_ATTACHMENTS} files, counting Other details as one.`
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
      return file.name === OTHER_DETAILS_NAME
        ? `Rename your "${OTHER_DETAILS_NAME}" file: that name is used for Other details.`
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

// Other details is sent as text, and picked files as base64.
export async function inlineAttachments(
  files: File[]
): Promise<Record<string, InlineAttachment>> {
  const attachments: Record<string, InlineAttachment> = {};
  for (const file of files) {
    const content_type = file.type || "application/octet-stream";
    attachments[file.name] =
      file.name === OTHER_DETAILS_NAME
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
