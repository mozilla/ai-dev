"""The API as compose.yml runs it: with the sample runs' artifacts downloadable.

Artifacts live in Google Cloud Storage, which a local API has no access to. So
their download URLs point back here instead. Not part of the production image.
"""

from urllib.parse import quote

from app import gcs
from app.main import app
from dev.seed import load_samples
from fastapi import HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

# As the browser sees it, not the UI's container.
PUBLIC_URL = "http://localhost:8080"

ARTIFACTS = {
    (sample["run_id"], name): path
    for sample, artifacts in load_samples()
    for name, path in artifacts.items()
}


async def _download_url(
    run_id: str, artifact_name: str, expiration_seconds: int = 600
) -> str | None:
    if (run_id, artifact_name) not in ARTIFACTS:
        return None
    return f"{PUBLIC_URL}/dev/artifacts/{run_id}/{quote(artifact_name)}"


gcs.generate_artifact_download_url = _download_url

# The UI reads patches from the browser, as the real bucket's CORS config allows.
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000"])


@app.get("/dev/artifacts/{run_id}/{name:path}")
async def download_artifact(run_id: str, name: str) -> FileResponse:
    path = ARTIFACTS.get((run_id, name))
    if path is None:
        raise HTTPException(status_code=404, detail="Artifact not found")
    return FileResponse(path, media_type="text/plain")
