"""Tests for GCS helpers: the artifact download size guard and input attachments."""

import pytest
from app import gcs
from app.action_handlers import ArtifactTooLargeError
from app.schemas import AttachmentUploadFile, InputAttachment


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

    def generate_signed_url(self, **kwargs):
        self.signed.append(kwargs)
        return f"https://signed.example/{self.name}"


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


@pytest.fixture
def inputs_bucket(monkeypatch):
    bucket = _FakeInputsBucket()
    client = type("Client", (), {"bucket": lambda self, name: bucket})()
    monkeypatch.setattr(gcs, "_client", lambda: client)
    monkeypatch.setattr(gcs, "_signing_credentials", lambda: "creds")
    monkeypatch.setattr(gcs.settings, "inputs_bucket", "hackbot-inputs")
    monkeypatch.setattr(gcs.settings, "input_attachment_max_bytes", 1024 * 1024)
    return bucket


KEY = "uploads/" + "a" * 32 + "/shot.png"


async def test_upload_urls_share_one_upload_id(inputs_bucket):
    uploads = await gcs.generate_input_attachment_upload_urls(
        [
            AttachmentUploadFile(name="shot.png", size=3, content_type="image/png"),
            AttachmentUploadFile(name="notes.txt", size=5),
        ]
    )

    first, second = (upload.key.split("/") for upload in uploads)
    assert first[0] == second[0] == "uploads"
    assert first[1] == second[1]
    assert [first[2], second[2]] == ["shot.png", "notes.txt"]
    # The keys are what a run accepts back.
    assert [InputAttachment(key=u.key).name for u in uploads] == [
        "shot.png",
        "notes.txt",
    ]


async def test_upload_urls_are_signed_puts_capped_at_the_size_limit(inputs_bucket):
    [upload] = await gcs.generate_input_attachment_upload_urls(
        [AttachmentUploadFile(name="shot.png", size=3, content_type="image/png")]
    )

    [signed] = inputs_bucket.blobs[0].signed
    assert signed["method"] == "PUT"
    assert signed["content_type"] == "image/png"
    assert signed["headers"] == {"x-goog-content-length-range": "0,1048576"}
    assert upload.headers == {
        "Content-Type": "image/png",
        "x-goog-content-length-range": "0,1048576",
    }


async def test_an_upload_without_a_type_is_signed_as_binary(inputs_bucket):
    [upload] = await gcs.generate_input_attachment_upload_urls(
        [AttachmentUploadFile(name="notes.txt", size=5)]
    )

    assert upload.headers["Content-Type"] == "application/octet-stream"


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
