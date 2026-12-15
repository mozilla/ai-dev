// Limits and checks for the files attached to a run. They match hackbot-api,
// which checks them again: TEST_PLAN_FIELD_MAX_CHARS, MAX_INPUT_ATTACHMENTS and
// INPUT_ATTACHMENT_MAX_BYTES.

export const MAX_FIELD_CHARS = 8000;
// Other details becomes a file, so the file size limit covers it. This only
// keeps a huge paste from slowing down the form.
export const MAX_OTHER_DETAILS_CHARS = 50000;
export const MAX_ATTACHMENTS = 10;
export const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024;
export const OTHER_DETAILS_NAME = "other-details.txt";

// Each name becomes a file name in the agent's folder: no path separators, no
// leading dot, no trailing space. Same rule as the API.
const NAME_PATTERN = /^[A-Za-z0-9](?:[A-Za-z0-9._ -]*[A-Za-z0-9._-])?$/;

// Characters as Python counts them (code points), so an emoji counts once,
// unlike `String.length`.
export function charCount(text: string): number {
  return [...text].length;
}

export function formatCount(n: number): string {
  return n.toLocaleString("en-US");
}

// The message to show under a field over its limit, or null.
export function overLimitMessage(label: string, text: string): string | null {
  const count = charCount(text);
  if (count <= MAX_FIELD_CHARS) return null;
  return (
    `${label} is ${formatCount(count)} characters, over the ` +
    `${formatCount(MAX_FIELD_CHARS)} character limit. ` +
    "Put the rest in Other details."
  );
}

// The files to upload: the picked ones, plus Other details as a text file.
export function attachmentFiles(otherDetails: string, picked: File[]): File[] {
  const text = otherDetails.trim();
  if (!text) return picked;
  const details = new File([text], OTHER_DETAILS_NAME, { type: "text/plain" });
  return [details, ...picked];
}

// Why these files can't be attached, or null if they can.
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
  return null;
}
