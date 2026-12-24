"""Tests for GCS helpers: the artifact download size guard and input attachments."""

import pytest
from app import gcs
from app.action_handlers import ArtifactTooLargeError
from google.api_core.exceptions import NotFound


class _FakeBlob:
    """A blob whose size is only known after `reload()`, as with real GCS."""

    def __init__(self, size):
        self.size = None
        self._size = size
        self.downloaded = False

    def reload(self):
        self.size = self._size

    def download_as_bytes(self):
        self.downloaded = True
        return b"x" * self._size


@pytest.fixture
def blob(monkeypatch):
    blob = _FakeBlob(size=10)
    bucket = type("Bucket", (), {"blob": lambda self, name: blob})()
    client = type("Client", (), {"bucket": lambda self, name: bucket})()
    monkeypatch.setattr(gcs, "_client", lambda: client)
    return blob


async def test_download_at_the_limit(blob):
    assert await gcs.download_artifact_bytes("run-1", "k", max_bytes=10) == b"x" * 10


async def test_download_over_the_limit_raises_without_downloading(blob):
    with pytest.raises(ArtifactTooLargeError) as excinfo:
        await gcs.download_artifact_bytes("run-1", "k", max_bytes=9)
    assert excinfo.value.size == 10
    assert excinfo.value.max_bytes == 9
    assert not blob.downloaded


async def test_download_defaults_to_the_configured_limit(blob, monkeypatch):
    monkeypatch.setattr(gcs.settings, "action_apply_max_bytes", 9)
    with pytest.raises(ArtifactTooLargeError):
        await gcs.download_artifact_bytes("run-1", "k")
    assert not blob.downloaded


async def test_a_custom_limit_overrides_the_default(blob, monkeypatch):
    monkeypatch.setattr(gcs.settings, "action_apply_max_bytes", 9)
    assert await gcs.download_artifact_bytes("run-1", "k", max_bytes=10) == b"x" * 10


class _FakeInputBlob:
    def __init__(self, bucket, name):
        self.bucket = bucket
        self.name = name
        self.signed = []

    def upload_from_string(self, content, content_type):
        self.bucket.stored[self.name] = (content, content_type)

    def generate_signed_url(self, **kwargs):
        self.signed.append(kwargs)
        return f"https://signed.example/{self.name}"


class _FakeInputsBucket:
    def __init__(self):
        self.stored: dict[str, tuple[bytes, str]] = {}
        self.blobs: list[_FakeInputBlob] = []

    def blob(self, name):
        blob = _FakeInputBlob(self, name)
        self.blobs.append(blob)
        return blob

    def delete_blob(self, name):
        if name not in self.stored:
            raise NotFound(name)
        del self.stored[name]


@pytest.fixture
def inputs_bucket(monkeypatch):
    bucket = _FakeInputsBucket()
    client = type("Client", (), {"bucket": lambda self, name: bucket})()
    monkeypatch.setattr(gcs, "_client", lambda: client)
    monkeypatch.setattr(gcs, "_signing_credentials", lambda: "creds")
    monkeypatch.setattr(gcs.settings, "inputs_bucket", "hackbot-inputs")
    return bucket


RUN_ID = "0193a6f2-7c1e-7b4a-9d2e-3f5a6b7c8d9e"
KEY = f"{RUN_ID}/shot.png"


def test_keys_group_files_under_their_run():
    assert gcs.input_attachment_key(RUN_ID, "shot.png") == KEY


async def test_uploads_keep_the_content_type(inputs_bucket):
    await gcs.upload_input_attachment(KEY, b"png", "image/png")

    assert inputs_bucket.stored == {KEY: (b"png", "image/png")}


async def test_deleting_skips_files_that_are_already_gone(inputs_bucket):
    inputs_bucket.stored[KEY] = (b"png", "image/png")

    await gcs.delete_input_attachments([KEY, f"{RUN_ID}/gone.txt"])

    assert inputs_bucket.stored == {}


async def test_a_failed_delete_is_logged_not_raised(inputs_bucket, monkeypatch):
    monkeypatch.setattr(gcs.settings, "inputs_bucket", "")

    await gcs.delete_input_attachments([KEY])


async def test_download_urls_are_signed_gets_by_name(inputs_bucket):
    urls = await gcs.generate_input_attachment_download_urls(
        {"shot.png": KEY}, expiration_seconds=120
    )

    assert urls == {"shot.png": f"https://signed.example/{KEY}"}
    [signed] = inputs_bucket.blobs[0].signed
    assert signed["method"] == "GET"
    assert signed["expiration"].total_seconds() == 120


async def test_attachments_need_the_inputs_bucket(inputs_bucket, monkeypatch):
    monkeypatch.setattr(gcs.settings, "inputs_bucket", "")

    with pytest.raises(RuntimeError, match="inputs_bucket"):
        await gcs.upload_input_attachment(KEY, b"png", "image/png")
