import "server-only";

import { MAX_ATTACHMENT_BYTES } from "./attachments";
import {
  driveErrorReason,
  exportFormat,
  type GoogleFileLink,
  type GoogleFileResult,
} from "./google-files";

const DRIVE_FILES = "https://www.googleapis.com/drive/v3/files";

async function drive(path: string, token: string): Promise<Response> {
  return fetch(`${DRIVE_FILES}/${path}`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
}

export async function readGoogleFile(
  link: GoogleFileLink,
  token: string
): Promise<GoogleFileResult> {
  const id = encodeURIComponent(link.id);
  const meta = await drive(
    `${id}?fields=name,mimeType,size&supportsAllDrives=true`,
    token
  );
  if (!meta.ok) return { url: link.url, reason: driveErrorReason(meta.status, link.url) };
  const { name, mimeType, size } = (await meta.json()) as {
    name: string;
    mimeType: string;
    size?: string;
  };

  let format: ReturnType<typeof exportFormat>;
  try {
    format = exportFormat(mimeType);
  } catch (err) {
    return { url: link.url, reason: `${name}: ${(err as Error).message}` };
  }
  const tooLarge = {
    url: link.url,
    reason: `"${name}" is over the 10 MB limit.`,
  };
  if (Number(size ?? 0) > MAX_ATTACHMENT_BYTES) return tooLarge;

  const content = await drive(
    format
      ? `${id}/export?mimeType=${encodeURIComponent(format.mimeType)}`
      : `${id}?alt=media&supportsAllDrives=true`,
    token
  );
  if (!content.ok) {
    // Drive refuses to export files over its own 10 MB limit.
    if (content.status === 403 && format) return tooLarge;
    return { url: link.url, reason: driveErrorReason(content.status, link.url) };
  }
  const bytes = Buffer.from(await content.arrayBuffer());
  if (bytes.length > MAX_ATTACHMENT_BYTES) return tooLarge;
  return {
    url: link.url,
    title: name,
    extension: format?.extension ?? "",
    contentType: format?.mimeType ?? mimeType,
    base64: bytes.toString("base64"),
  };
}
