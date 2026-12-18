import { NextResponse } from "next/server";

import { apiErrorResponse } from "@/lib/api-errors";
import { createRunWithFiles } from "@/lib/hackbot";
import { getAuthedEmail } from "@/lib/session";

export const dynamic = "force-dynamic";

// POST /api/upload-run/:agent  multipart/form-data: `inputs` JSON, then files
// Streams the body on to hackbot-api, which stores the files and starts the run.
// Left out of the middleware so Next.js doesn't buffer, and cut off, the body.
export async function POST(
  req: Request,
  { params }: { params: Promise<{ agent: string }> }
) {
  const email = await getAuthedEmail();
  if (!email) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const contentType = req.headers.get("content-type") ?? "";
  if (!contentType.startsWith("multipart/form-data") || !req.body) {
    return NextResponse.json(
      { error: "Expected a multipart/form-data body" },
      { status: 400 }
    );
  }

  const { agent } = await params;
  try {
    const run = await createRunWithFiles(agent, req.body, contentType, email);
    return NextResponse.json(run, { status: 201 });
  } catch (err) {
    return apiErrorResponse(err);
  }
}
