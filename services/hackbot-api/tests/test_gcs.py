"""Tests for GCS helpers: the artifact download size guard and input attachments."""

import pytest
from app import gcs
from app.action_handlers import ArtifactTooLargeError
from app.schemas import InputAttachment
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
    def __init__(self, name, size=None, content_type=None):
        self.name = name
        self.size = size
        self.content_type = content_type
        self.signed = []
        self.opened = []

    def generate_signed_url(self, **kwargs):
        self.signed.append(kwargs)
        return f"https://signed.example/{self.name}"

    def open(self, mode, **kwargs):
        self.opened.append((mode, kwargs))
        return "writer"


class _FakeInputsBucket:
    def __init__(self):
        self.stored: dict[str, _FakeInputBlob] = {}
        self.blobs: list[_FakeInputBlob] = []

    def blob(self, name):
        blob = _FakeInputBlob(name)
        self.blobs.append(blob)
        return blob

    def get_blob(self, name):
        return self.stored.get(name)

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
    monkeypatch.setattr(gcs.settings, "input_attachment_max_bytes", 1024 * 1024)
    return bucket


KEY = "0193a6f2-7c1e-7b4a-9d2e-3f5a6b7c8d9e/shot.png"


def test_keys_group_files_under_their_run():
    assert gcs.input_attachment_key("run-1", "shot.png") == "run-1/shot.png"


async def test_files_stream_in_small_chunks(inputs_bucket):
    writer = await gcs.open_input_attachment(KEY, "image/png")

    assert writer == "writer"
    [blob] = inputs_bucket.blobs
    assert blob.name == KEY
    [(mode, kwargs)] = blob.opened
    assert mode == "wb"
    assert kwargs["content_type"] == "image/png"
    # A file is sent on in pieces of this size, not held in memory whole.
    assert kwargs["chunk_size"] == 1024 * 1024


async def test_deleting_skips_files_that_are_already_gone(inputs_bucket):
    inputs_bucket.stored[KEY] = _FakeInputBlob(KEY)

    await gcs.delete_input_attachments([KEY, "0193a6f2-0000-7000-8000-000000000000/x"])

    assert inputs_bucket.stored == {}


async def test_a_failed_delete_is_logged_not_raised(inputs_bucket, monkeypatch):
    monkeypatch.setattr(gcs.settings, "inputs_bucket", "")

    await gcs.delete_input_attachments([KEY])


async def test_cancelling_never_raises():
    class Writer:
        def terminate(self):
            raise RuntimeError("network")

    await gcs.cancel_input_attachment(Writer())


async def test_describing_attachments_fills_in_their_metadata(inputs_bucket):
    inputs_bucket.stored[KEY] = _FakeInputBlob(KEY, size=3, content_type="image/png")

    [described] = await gcs.describe_input_attachments([InputAttachment(key=KEY)])

    assert described == InputAttachment(
        key=KEY, name="shot.png", content_type="image/png", size=3
    )


async def test_an_attachment_that_was_not_uploaded_is_invalid(inputs_bucket):
    with pytest.raises(gcs.InvalidInputAttachmentError, match="was not uploaded"):
        await gcs.describe_input_attachments([InputAttachment(key=KEY)])


async def test_an_attachment_over_the_size_limit_is_invalid(inputs_bucket):
    inputs_bucket.stored[KEY] = _FakeInputBlob(KEY, size=2 * 1024 * 1024)

    with pytest.raises(
        gcs.InvalidInputAttachmentError, match=r"is 2\.0 MiB, over the 1\.0 MiB"
    ):
        await gcs.describe_input_attachments([InputAttachment(key=KEY)])


async def test_download_urls_are_signed_gets_by_name(inputs_bucket):
    urls = await gcs.generate_input_attachment_download_urls(
        [InputAttachment(key=KEY)], expiration_seconds=120
    )

    assert urls == {"shot.png": f"https://signed.example/{KEY}"}
    [signed] = inputs_bucket.blobs[0].signed
    assert signed["method"] == "GET"
    assert signed["expiration"].total_seconds() == 120


async def test_attachments_need_the_inputs_bucket(inputs_bucket, monkeypatch):
    monkeypatch.setattr(gcs.settings, "inputs_bucket", "")

    with pytest.raises(RuntimeError, match="inputs_bucket"):
        await gcs.describe_input_attachments([InputAttachment(key=KEY)])
