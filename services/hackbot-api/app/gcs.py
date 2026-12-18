import asyncio
import base64
import binascii
import contextlib
import datetime
import json
import logging
from functools import lru_cache
from typing import Any

import google.auth
from google.api_core.exceptions import NotFound
from google.auth import impersonated_credentials
from google.auth.transport.requests import Request as AuthRequest
from google.cloud import storage
from google.cloud.storage.fileio import BlobWriter

from app.action_handlers.base import ArtifactTooLargeError
from app.config import settings
from app.schemas import ArtifactRef, InputAttachment, RunSummary

log = logging.getLogger(__name__)


class InvalidInputAttachmentError(Exception):
    """A run refers to an attachment it can't be started with."""


def run_prefix(run_id: str) -> str:
    return f"runs/{run_id}/"


def summary_blob_name(run_id: str) -> str:
    return f"{run_prefix(run_id)}summary.json"


@lru_cache(maxsize=1)
def _signing_credentials() -> impersonated_credentials.Credentials:
    """Impersonate-self credentials so we can `sign_bytes` on Cloud Run.

    Cloud Run gives us `compute_engine.Credentials` (metadata-server
    token only — no local private key). Wrap them with
    `impersonated_credentials` targeting the same SA: that produces a
    `Signing` credential that delegates `sign_bytes` to the IAM
    `signBlob` API. The runtime SA needs `roles/iam.serviceAccountTokenCreator`
    on itself for the delegation to work.

    For local dev: `gcloud auth application-default login
    --impersonate-service-account=<sa>` produces an already-signing
    credential and this wrapper is a cheap no-op.
    """
    source, _ = google.auth.default()
    source.refresh(AuthRequest())
    sa_email = getattr(source, "service_account_email", None)
    if not sa_email:
        raise RuntimeError(
            "Default credentials don't expose a service_account_email. "
            "On Cloud Run this should be automatic; for local dev use "
            "`gcloud auth application-default login "
            "--impersonate-service-account=<sa>`."
        )
    return impersonated_credentials.Credentials(
        source_credentials=source,
        target_principal=sa_email,
        target_scopes=["https://www.googleapis.com/auth/cloud-platform"],
    )


@lru_cache(maxsize=1)
def _client() -> storage.Client:
    return storage.Client(
        project=settings.gcp_project or None, credentials=_signing_credentials()
    )


def _generate_post_policy_sync(run_id: str, timeout_seconds: int) -> dict[str, Any]:
    """Mint a V4 signed POST policy for uploads under `runs/<run_id>/`.

    `storage.Client.generate_signed_post_policy_v4` insists on adding an
    exact-match `{"key": blob_name}` condition (see client.py:1918),
    which contradicts the multi-artifact `starts-with` design. We build
    the policy manually so only `starts-with $key, prefix` constrains the
    blob name.
    """
    bucket_name = settings.results_bucket
    if not bucket_name:
        raise RuntimeError("results_bucket not configured")

    prefix = run_prefix(run_id)
    expiration_seconds = timeout_seconds + settings.signed_policy_grace_seconds

    creds = _signing_credentials()
    sa_email = creds.service_account_email

    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    timestamp = now.strftime("%Y%m%dT%H%M%SZ")
    datestamp = now.strftime("%Y%m%d")
    expires_at = now + datetime.timedelta(seconds=expiration_seconds)
    x_goog_credential = f"{sa_email}/{datestamp}/auto/storage/goog4_request"

    conditions: list[dict | list] = [
        {"bucket": bucket_name},
        ["starts-with", "$key", prefix],
        ["content-length-range", 0, settings.signed_policy_max_bytes],
        {"x-goog-date": timestamp},
        {"x-goog-credential": x_goog_credential},
        {"x-goog-algorithm": "GOOG4-RSA-SHA256"},
    ]
    policy_json = json.dumps(
        {
            "conditions": conditions,
            "expiration": expires_at.isoformat() + "Z",
        },
        separators=(",", ":"),
    )
    str_to_sign = base64.b64encode(policy_json.encode("utf-8"))
    signature_bytes = creds.sign_bytes(str_to_sign)
    signature = binascii.hexlify(signature_bytes).decode("utf-8")

    fields = {
        "x-goog-algorithm": "GOOG4-RSA-SHA256",
        "x-goog-credential": x_goog_credential,
        "x-goog-date": timestamp,
        "x-goog-signature": signature,
        "policy": str_to_sign.decode("utf-8"),
    }
    url = f"https://storage.googleapis.com/{bucket_name}/"
    return {"url": url, "fields": fields}


async def generate_results_policy(run_id: str, timeout_seconds: int) -> dict[str, Any]:
    return await asyncio.to_thread(_generate_post_policy_sync, run_id, timeout_seconds)


def _read_summary_sync(run_id: str) -> RunSummary | None:
    bucket = _client().bucket(settings.results_bucket)
    blob = bucket.blob(summary_blob_name(run_id))
    if not blob.exists():
        return None
    raw = blob.download_as_bytes()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        log.warning("summary.json for run %s is not valid JSON", run_id)
        return RunSummary(status="error", error="summary.json is not valid JSON")
    return RunSummary.model_validate(data)


async def read_summary(run_id: str) -> RunSummary | None:
    return await asyncio.to_thread(_read_summary_sync, run_id)


def _download_artifact_bytes_sync(run_id: str, key: str, max_bytes: int) -> bytes:
    bucket = _client().bucket(settings.results_bucket)
    blob = bucket.blob(f"{run_prefix(run_id)}{key}")
    blob.reload()
    if blob.size is not None and blob.size > max_bytes:
        raise ArtifactTooLargeError(key, blob.size, max_bytes)
    return blob.download_as_bytes()


async def download_artifact_bytes(
    run_id: str, key: str, max_bytes: int | None = None
) -> bytes:
    """Fetch the raw bytes of one artifact under a run's prefix.

    Raises `ArtifactTooLargeError` rather than downloading anything bigger than
    ``max_bytes`` (``settings.action_apply_max_bytes`` unless given).
    """
    if max_bytes is None:
        max_bytes = settings.action_apply_max_bytes
    return await asyncio.to_thread(
        _download_artifact_bytes_sync, run_id, key, max_bytes
    )


def _list_artifacts_sync(run_id: str) -> list[ArtifactRef]:
    bucket = _client().bucket(settings.results_bucket)
    prefix = run_prefix(run_id)
    artifacts: list[ArtifactRef] = []
    for blob in _client().list_blobs(bucket, prefix=prefix):
        name = blob.name.removeprefix(prefix)
        if not name:
            continue
        artifacts.append(
            ArtifactRef(
                name=name,
                size=blob.size or 0,
                content_type=blob.content_type,
            )
        )
    return artifacts


async def list_artifacts(run_id: str) -> list[ArtifactRef]:
    return await asyncio.to_thread(_list_artifacts_sync, run_id)


def _generate_artifact_download_url_sync(
    run_id: str, artifact_name: str, expiration_seconds: int
) -> str | None:
    """Mint a V4 signed GET URL for a single artifact, or None if it's missing.

    Reuses the impersonated signing credentials (same `sign_bytes` path as the
    upload POST policy), so the browser can download the object directly from
    GCS without the bucket being public.
    """
    bucket = _client().bucket(settings.results_bucket)
    blob = bucket.blob(f"{run_prefix(run_id)}{artifact_name}")
    if not blob.exists():
        return None
    return blob.generate_signed_url(
        version="v4",
        expiration=datetime.timedelta(seconds=expiration_seconds),
        method="GET",
        credentials=_signing_credentials(),
    )


def _generate_artifact_download_urls_sync(
    run_id: str, artifact_names: list[str], expiration_seconds: int
) -> dict[str, str]:
    bucket = _client().bucket(settings.results_bucket)
    return {
        name: bucket.blob(f"{run_prefix(run_id)}{name}").generate_signed_url(
            version="v4",
            expiration=datetime.timedelta(seconds=expiration_seconds),
            method="GET",
            credentials=_signing_credentials(),
        )
        for name in artifact_names
    }


async def generate_artifact_download_urls(
    run_id: str, artifact_names: list[str], expiration_seconds: int
) -> dict[str, str]:
    """Signed GET URLs for artifacts already listed on the run, by name."""
    return await asyncio.to_thread(
        _generate_artifact_download_urls_sync,
        run_id,
        artifact_names,
        expiration_seconds,
    )


async def generate_artifact_download_url(
    run_id: str, artifact_name: str, expiration_seconds: int = 600
) -> str | None:
    return await asyncio.to_thread(
        _generate_artifact_download_url_sync,
        run_id,
        artifact_name,
        expiration_seconds,
    )


def _inputs_bucket() -> storage.Bucket:
    if not settings.inputs_bucket:
        raise RuntimeError("inputs_bucket not configured")
    return _client().bucket(settings.inputs_bucket)


def _mib(size: int) -> str:
    return f"{size / 1024 / 1024:.1f}"


def input_attachment_key(run_id: str, name: str) -> str:
    return f"{run_id}/{name}"


# How much of a file is held in memory before it is sent on to GCS. Must be a
# multiple of 256 KiB.
_UPLOAD_CHUNK_BYTES = 1024 * 1024


def _open_input_attachment_sync(key: str, content_type: str) -> BlobWriter:
    return (
        _inputs_bucket()
        .blob(key)
        .open("wb", content_type=content_type, chunk_size=_UPLOAD_CHUNK_BYTES)
    )


async def open_input_attachment(key: str, content_type: str) -> BlobWriter:
    """Start streaming one file to GCS. Nothing is stored until it is closed."""
    return await asyncio.to_thread(_open_input_attachment_sync, key, content_type)


async def write_input_attachment(writer: BlobWriter, data: bytes) -> None:
    await asyncio.to_thread(writer.write, data)


async def close_input_attachment(writer: BlobWriter) -> None:
    await asyncio.to_thread(writer.close)


async def cancel_input_attachment(writer: BlobWriter) -> None:
    """Abandon a file part way, so it is never stored."""
    try:
        await asyncio.to_thread(writer.terminate)
    except Exception:
        log.warning("Failed to cancel an input attachment upload", exc_info=True)


def _delete_input_attachments_sync(keys: list[str]) -> None:
    bucket = _inputs_bucket()
    for key in keys:
        with contextlib.suppress(NotFound):
            bucket.delete_blob(key)


async def delete_input_attachments(keys: list[str]) -> None:
    """Delete uploaded files a run won't use. Logs rather than raises."""
    if not keys:
        return
    try:
        await asyncio.to_thread(_delete_input_attachments_sync, keys)
    except Exception:
        log.warning("Failed to delete input attachments %s", keys, exc_info=True)


def _describe_input_attachments_sync(
    attachments: list[InputAttachment],
) -> list[InputAttachment]:
    bucket = _inputs_bucket()
    described: list[InputAttachment] = []
    for attachment in attachments:
        blob = bucket.get_blob(attachment.key)
        if blob is None:
            raise InvalidInputAttachmentError(
                f"Attachment {attachment.name!r} ({attachment.key}) was not uploaded "
                "or is no longer available"
            )
        size = blob.size or 0
        if size > settings.input_attachment_max_bytes:
            raise InvalidInputAttachmentError(
                f"Attachment {attachment.name!r} is {_mib(size)} MiB, over the "
                f"{_mib(settings.input_attachment_max_bytes)} MiB limit"
            )
        described.append(
            InputAttachment(
                key=attachment.key, content_type=blob.content_type, size=size
            )
        )
    return described


async def describe_input_attachments(
    attachments: list[InputAttachment],
) -> list[InputAttachment]:
    """Check each attachment was uploaded, and fill in its type and size."""
    return await asyncio.to_thread(_describe_input_attachments_sync, attachments)


def _generate_input_attachment_download_urls_sync(
    attachments: list[InputAttachment], expiration_seconds: int
) -> dict[str, str]:
    bucket = _inputs_bucket()
    return {
        attachment.name: bucket.blob(attachment.key).generate_signed_url(
            version="v4",
            expiration=datetime.timedelta(seconds=expiration_seconds),
            method="GET",
            credentials=_signing_credentials(),
        )
        for attachment in attachments
    }


async def generate_input_attachment_download_urls(
    attachments: list[InputAttachment], expiration_seconds: int
) -> dict[str, str]:
    """Signed GET URLs for a run's attachments, by name."""
    return await asyncio.to_thread(
        _generate_input_attachment_download_urls_sync, attachments, expiration_seconds
    )
