// Google file links in a run's text, read as the user and attached to the run.

export const GOOGLE_DRIVE_SCOPE =
  "https://www.googleapis.com/auth/drive.readonly";
export const UNREAD_LINKS_NAME = "unread-links.txt";

export interface GoogleFileLink {
  url: string;
  id: string;
}

export interface GoogleFile {
  url: string;
  title: string;
  extension: string;
  contentType: string;
  base64: string;
}

export interface GoogleFileFailure {
  url: string;
  reason: string;
}

export type GoogleFileResult = GoogleFile | GoogleFileFailure;

const LINK_RE = /https:\/\/(?:docs|drive)\.google\.com\/[^\s<>"'`]+/g;
const ID_RE = /\/d\/([\w-]{10,})|[?&]id=([\w-]{10,})/;

export function findGoogleFileLinks(...texts: string[]): GoogleFileLink[] {
  const links = new Map<string, GoogleFileLink>();
  for (const text of texts) {
    for (const match of text.matchAll(LINK_RE)) {
      const url = match[0].replace(/[.,;:!?)\]}*_]+$/, "");
      const found = ID_RE.exec(url);
      const id = found?.[1] ?? found?.[2];
      if (id && !links.has(id)) links.set(id, { url, id });
    }
  }
  return [...links.values()];
}

// Google's own formats have no file to download, so they are exported.
const EXPORTS: Record<string, { mimeType: string; extension: string }> = {
  "application/vnd.google-apps.document": {
    mimeType: "text/markdown",
    extension: "md",
  },
  "application/vnd.google-apps.spreadsheet": {
    mimeType: "text/csv",
    extension: "csv",
  },
  "application/vnd.google-apps.presentation": {
    mimeType: "text/plain",
    extension: "txt",
  },
};

export function exportFormat(
  mimeType: string
): { mimeType: string; extension: string } | null {
  if (EXPORTS[mimeType]) return EXPORTS[mimeType];
  if (mimeType.startsWith("application/vnd.google-apps.")) {
    throw new Error("This kind of Google file can't be read.");
  }
  return null;
}

export function driveErrorReason(status: number, url: string): string {
  if (status === 401) {
    return "Your Google sign-in has expired. Sign out and sign in again.";
  }
  if (status === 403) {
    return `You don't have access to ${url}. Ask its owner to share it with you.`;
  }
  if (status === 404) {
    return `${url} was not found, or isn't shared with you.`;
  }
  return `Reading ${url} failed (${status}).`;
}

// A name the API accepts, unique among the run's other files.
export function attachmentName(
  title: string,
  extension: string,
  taken: Set<string>
): string {
  const suffix = extension ? `.${extension}` : "";
  const base =
    title
      .replace(/[^A-Za-z0-9._ -]+/g, " ")
      .replace(/\s+/g, " ")
      .replace(/^[^A-Za-z0-9]+/, "")
      .slice(0, 100)
      .trim() || "google-file";
  let name = `${base}${suffix}`;
  for (let n = 2; taken.has(name); n++) name = `${base}-${n}${suffix}`;
  taken.add(name);
  return name;
}

export function isFailure(result: GoogleFileResult): result is GoogleFileFailure {
  return "reason" in result;
}

export function toFile(file: GoogleFile, taken: Set<string>): File {
  const bytes = Uint8Array.from(atob(file.base64), (c) => c.charCodeAt(0));
  const text = file.contentType.startsWith("text/");
  const parts: BlobPart[] = text ? [`Source: ${file.url}\n\n`, bytes] : [bytes];
  return new File(parts, attachmentName(file.title, file.extension, taken), {
    type: file.contentType,
  });
}

export function unreadLinksFile(failures: GoogleFileFailure[]): File {
  const lines = failures.map((failure) => `- ${failure.url}: ${failure.reason}`);
  const text =
    "These Google file links in the request could not be read:\n\n" +
    `${lines.join("\n")}\n`;
  return new File([text], UNREAD_LINKS_NAME, { type: "text/plain" });
}
