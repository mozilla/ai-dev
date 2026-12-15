import { NextResponse } from "next/server";

import { apiErrorResponse } from "@/lib/api-errors";
import { createAttachmentUploads } from "@/lib/hackbot";
import { getAuthedEmail } from "@/lib/session";
import type { AttachmentUploadFile } from "@/lib/types";

export const dynamic = "force-dynamic";

// POST /api/agents/:agent/attachments  { files: [{ name, size, content_type }] }
// Returns a signed upload URL per file. The browser then PUTs each file
// straight to GCS and starts the run with the returned keys.
export async function POST(
  req: Request,
  { params }: { params: Promise<{ agent: string }> }
) {
  if (!(await getAuthedEmail())) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body" }, { status: 400 });
  }
  const { files } = (body ?? {}) as { files?: AttachmentUploadFile[] };
  if (!Array.isArray(files)) {
    return NextResponse.json(
      { error: "Missing 'files' field" },
      { status: 400 }
    );
  }

  const { agent } = await params;
  try {
    const uploads = await createAttachmentUploads(agent, files);
    return NextResponse.json({ files: uploads });
  } catch (err) {
    return apiErrorResponse(err);
  }
}
