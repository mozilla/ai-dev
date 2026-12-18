import { headers } from "next/headers";
import { NextResponse } from "next/server";

import { MAX_ATTACHMENTS } from "@/lib/attachments";
import { readGoogleFile } from "@/lib/google-drive";
import { findGoogleFileLinks, GOOGLE_DRIVE_SCOPE } from "@/lib/google-files";
import { auth } from "@/lib/auth";
import { getAuthedEmail } from "@/lib/session";

export const dynamic = "force-dynamic";

// POST /api/google-files  { links: string[] }
// Reads each Google file as the signed-in user: its content, or why it failed.
export async function POST(req: Request) {
  if (!(await getAuthedEmail())) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body" }, { status: 400 });
  }
  const { links } = (body ?? {}) as { links?: unknown };
  if (!Array.isArray(links) || !links.every((l) => typeof l === "string")) {
    return NextResponse.json(
      { error: "Missing 'links' field" },
      { status: 400 }
    );
  }
  const found = findGoogleFileLinks(links.join("\n")).slice(0, MAX_ATTACHMENTS);

  let token: { accessToken?: string; scopes?: string[] } | null = null;
  try {
    token = await auth.api.getAccessToken({
      body: { useAccountCookie: true },
      headers: await headers(),
    });
  } catch {
    token = null;
  }
  if (!token?.accessToken || !token.scopes?.includes(GOOGLE_DRIVE_SCOPE)) {
    const reason =
      "Hackbot can't read your Google files yet. Sign out and sign in again to allow it.";
    return NextResponse.json({
      files: found.map((link) => ({ url: link.url, reason })),
    });
  }

  const accessToken = token.accessToken;
  const files = await Promise.all(
    found.map((link) =>
      readGoogleFile(link, accessToken).catch(() => ({
        url: link.url,
        reason: `Reading ${link.url} failed.`,
      }))
    )
  );
  return NextResponse.json({ files });
}
