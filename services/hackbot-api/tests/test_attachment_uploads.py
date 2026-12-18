"""Tests for reading multipart run requests and streaming their files to GCS."""

import json

import pytest
from app import gcs
from app.attachment_uploads import InvalidUploadError, MultipartRun, is_multipart
from app.config import settings

BOUNDARY = "testboundary"
CONTENT_TYPE = f"multipart/form-data; boundary={BOUNDARY}"
RUN_ID = "0193a6f2-7c1e-7b4a-9d2e-3f5a6b7c8d9e"


def _part(name: str, data: bytes, filename: str | None = None, ctype=None) -> bytes:
    disposition = f'form-data; name="{name}"'
    if filename is not None:
        disposition += f'; filename="{filename}"'
    headers = f"Content-Disposition: {disposition}\r\n"
    if ctype:
        headers += f"Content-Type: {ctype}\r\n"
    return f"--{BOUNDARY}\r\n{headers}\r\n".encode() + data + b"\r\n"


def _body(*parts: bytes) -> bytes:
    return b"".join(parts) + f"--{BOUNDARY}--\r\n".encode()


def _inputs(value=None) -> bytes:
    return _part("inputs", json.dumps(value or {"bug_id": 1}).encode())


def _file(filename: str, data: bytes, ctype: str = "image/png") -> bytes:
    return _part("files", data, filename, ctype)


async def _chunks(body: bytes, size: int):
    for start in range(0, len(body), size):
        yield body[start : start + size]


class _Writer:
    def __init__(self, key, content_type):
        self.key = key
        self.content_type = content_type
        self.data = bytearray()
        self.closed = False
        self.cancelled = False


@pytest.fixture
def stored(monkeypatch):
    """Files written through the gcs helpers, by key."""
    writers: dict[str, _Writer] = {}
    deleted: list[str] = []

    async def open_(key, content_type):
        writers[key] = _Writer(key, content_type)
        return writers[key]

    async def write(writer, data):
        writer.data += data

    async def close(writer):
        writer.closed = True

    async def cancel(writer):
        writer.cancelled = True

    async def delete(keys):
        deleted.extend(keys)

    monkeypatch.setattr(gcs, "open_input_attachment", open_)
    monkeypatch.setattr(gcs, "write_input_attachment", write)
    monkeypatch.setattr(gcs, "close_input_attachment", close)
    monkeypatch.setattr(gcs, "cancel_input_attachment", cancel)
    monkeypatch.setattr(gcs, "delete_input_attachments", delete)
    writers["deleted"] = deleted
    return writers


async def _read(body: bytes, chunk: int = 64 * 1024):
    run = MultipartRun(CONTENT_TYPE, _chunks(body, chunk))
    inputs = await run.read_inputs()
    return inputs, await run.upload_files(RUN_ID)


def test_is_multipart():
    assert is_multipart("multipart/form-data; boundary=x")
    assert is_multipart("Multipart/Form-Data; boundary=x")
    assert not is_multipart("application/json")
    assert not is_multipart(None)


def test_no_boundary_is_refused():
    with pytest.raises(InvalidUploadError, match="boundary"):
        MultipartRun("multipart/form-data", _chunks(b"", 1))


@pytest.mark.parametrize("chunk", [1, 7, 64 * 1024])
async def test_reads_inputs_and_files_in_any_chunk_size(stored, chunk):
    png = bytes(range(256)) * 40
    body = _body(
        _inputs({"bug_id": 7}),
        _file("shot.png", png),
        _file("notes.txt", b"hello", "text/plain"),
    )

    inputs, uploaded = await _read(body, chunk)

    assert inputs == {"bug_id": 7}
    assert [(a.key, a.name, a.content_type, a.size) for a in uploaded] == [
        (f"{RUN_ID}/shot.png", "shot.png", "image/png", len(png)),
        (f"{RUN_ID}/notes.txt", "notes.txt", "text/plain", 5),
    ]
    assert bytes(stored[f"{RUN_ID}/shot.png"].data) == png
    assert stored[f"{RUN_ID}/notes.txt"].closed
    assert stored["deleted"] == []


async def test_a_file_without_a_content_type_is_octet_stream(stored):
    _, uploaded = await _read(_body(_inputs(), _part("files", b"x", "a.bin")))

    assert uploaded[0].content_type == "application/octet-stream"


async def test_no_files_is_fine(stored):
    inputs, uploaded = await _read(_body(_inputs()))

    assert inputs == {"bug_id": 1}
    assert uploaded == []


async def test_gcs_gets_data_before_the_body_ends(stored):
    seen_before_end: list[int] = []
    pieces = [
        f"--{BOUNDARY}\r\n".encode()
        + b'Content-Disposition: form-data; name="inputs"\r\n\r\n{}\r\n',
        f"--{BOUNDARY}\r\n".encode()
        + b'Content-Disposition: form-data; name="files"; filename="big.bin"\r\n\r\n',
        b"a" * 1000,
        b"b" * 1000,
        b"c" * 1000,
        f"\r\n--{BOUNDARY}--\r\n".encode(),
    ]

    async def body():
        for piece in pieces:
            writer = stored.get(f"{RUN_ID}/big.bin")
            if piece.startswith(b"\r\n--"):
                seen_before_end.append(len(writer.data))
            yield piece

    run = MultipartRun(CONTENT_TYPE, body())
    await run.read_inputs()
    await run.upload_files(RUN_ID)

    # The parser holds back a few bytes in case they start the boundary.
    assert seen_before_end[0] >= 2000
    assert len(stored[f"{RUN_ID}/big.bin"].data) == 3000


async def test_the_first_part_must_be_the_inputs(stored):
    run = MultipartRun(CONTENT_TYPE, _chunks(_body(_file("a.png", b"x")), 1024))

    with pytest.raises(InvalidUploadError, match="first part"):
        await run.read_inputs()


@pytest.mark.parametrize(
    ("data", "message"),
    [(b"{not json", "not valid JSON"), (b"[1, 2]", "JSON object")],
)
async def test_bad_inputs_are_refused(data, message):
    run = MultipartRun(CONTENT_TYPE, _chunks(_body(_part("inputs", data)), 1024))

    with pytest.raises(InvalidUploadError, match=message):
        await run.read_inputs()


async def test_large_inputs_are_refused():
    big = json.dumps({"x": "a" * (1024 * 1024)}).encode()
    run = MultipartRun(CONTENT_TYPE, _chunks(_body(_part("inputs", big)), 4096))

    with pytest.raises(InvalidUploadError, match="too large"):
        await run.read_inputs()


async def test_a_malformed_body_is_refused():
    run = MultipartRun(CONTENT_TYPE, _chunks(b"--wrongboundary\r\n\r\n", 1024))

    with pytest.raises(InvalidUploadError):
        await run.read_inputs()


async def test_a_body_cut_off_in_a_file_stores_nothing(stored):
    body = _body(_inputs(), _file("a.png", b"done"), _file("b.png", b"x" * 100))
    cut = body[: body.index(b"x" * 100) + 50]

    with pytest.raises(InvalidUploadError, match="ended inside 'b.png'"):
        await _read(cut)

    assert stored[f"{RUN_ID}/b.png"].cancelled
    assert not stored[f"{RUN_ID}/b.png"].closed
    assert stored["deleted"] == [f"{RUN_ID}/a.png"]


async def test_a_part_without_a_filename_is_refused(stored):
    body = _body(_inputs(), _part("notes", b"plain field"))

    with pytest.raises(InvalidUploadError, match="must be a file"):
        await _read(body)


@pytest.mark.parametrize("name", [".hidden", "../etc/passwd", "a/b.png", "a" * 256])
async def test_bad_names_are_refused(stored, name):
    with pytest.raises(InvalidUploadError, match="Attachment name"):
        await _read(_body(_inputs(), _file(name, b"x")))


async def test_duplicate_names_are_refused(stored):
    body = _body(_inputs(), _file("a.png", b"1"), _file("a.png", b"2"))

    with pytest.raises(InvalidUploadError, match="Duplicate"):
        await _read(body)

    assert stored["deleted"] == [f"{RUN_ID}/a.png"]


async def test_too_many_files_are_refused(stored):
    files = [_file(f"{i}.png", b"x") for i in range(11)]

    with pytest.raises(InvalidUploadError, match="at most 10"):
        await _read(_body(_inputs(), *files))

    assert len(stored["deleted"]) == 10


async def test_a_file_over_the_limit_is_cancelled(stored, monkeypatch):
    monkeypatch.setattr(settings, "input_attachment_max_bytes", 100)

    with pytest.raises(InvalidUploadError, match="limit"):
        await _read(_body(_inputs(), _file("big.png", b"x" * 101)), chunk=10)

    assert stored[f"{RUN_ID}/big.png"].cancelled
    assert len(stored[f"{RUN_ID}/big.png"].data) <= 100


async def test_files_over_the_run_total_are_refused(stored, monkeypatch):
    monkeypatch.setattr(settings, "input_attachments_max_total_bytes", 150)
    body = _body(_inputs(), _file("a.png", b"x" * 100), _file("b.png", b"x" * 100))

    with pytest.raises(InvalidUploadError, match="per run"):
        await _read(body)

    assert stored[f"{RUN_ID}/b.png"].cancelled
    assert stored["deleted"] == [f"{RUN_ID}/a.png"]


async def test_a_gcs_failure_deletes_earlier_files(stored, monkeypatch):
    async def fail(writer, data):
        if writer.key.endswith("b.png"):
            raise RuntimeError("gcs down")
        writer.data += data

    monkeypatch.setattr(gcs, "write_input_attachment", fail)
    body = _body(_inputs(), _file("a.png", b"1"), _file("b.png", b"2"))

    with pytest.raises(RuntimeError, match="gcs down"):
        await _read(body)

    assert stored[f"{RUN_ID}/b.png"].cancelled
    assert stored["deleted"] == [f"{RUN_ID}/a.png"]
