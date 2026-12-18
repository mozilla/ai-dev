"""Read a multipart run request and stream its files straight to GCS.

The body is read as it arrives, so a file is never held in memory whole: each
piece goes on to GCS before the next is read.
"""

import json
from collections import deque
from collections.abc import AsyncIterable, AsyncIterator

from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import MultipartParser, parse_options_header

from app import gcs
from app.config import settings
from app.schemas import ATTACHMENT_NAME_RE, MAX_INPUT_ATTACHMENTS, InputAttachment

INPUTS_PART = "inputs"
_MAX_INPUTS_BYTES = 1024 * 1024


class InvalidUploadError(Exception):
    """The request's files can't be used to start a run."""


def is_multipart(content_type: str | None) -> bool:
    return (content_type or "").lower().startswith("multipart/form-data")


def _mib(size: int) -> str:
    return f"{size / 1024 / 1024:.1f}"


class MultipartRun:
    """The `inputs` part first, then one part per file."""

    def __init__(self, content_type: str, body: AsyncIterable[bytes]) -> None:
        _, options = parse_options_header(content_type)
        boundary = options.get(b"boundary")
        if not boundary:
            raise InvalidUploadError("The multipart body has no boundary")
        self._body: AsyncIterator[bytes] = aiter(body)
        self._body_ended = False
        self._events: deque[tuple[str, object]] = deque()
        self._headers: dict[bytes, bytes] = {}
        self._field = b""
        self._value = b""
        self._parser = MultipartParser(
            boundary,
            callbacks={
                "on_part_begin": self._on_part_begin,
                "on_header_field": self._on_header_field,
                "on_header_value": self._on_header_value,
                "on_header_end": self._on_header_end,
                "on_headers_finished": self._on_headers_finished,
                "on_part_data": self._on_part_data,
                "on_part_end": self._on_part_end,
            },
        )

    # The parser calls these as it reads; they only queue what they saw.
    def _on_part_begin(self) -> None:
        self._headers = {}

    def _on_header_field(self, data: bytes, start: int, end: int) -> None:
        self._field += data[start:end]

    def _on_header_value(self, data: bytes, start: int, end: int) -> None:
        self._value += data[start:end]

    def _on_header_end(self) -> None:
        self._headers[self._field.lower()] = self._value
        self._field = self._value = b""

    def _on_headers_finished(self) -> None:
        self._events.append(("part", self._headers))

    def _on_part_data(self, data: bytes, start: int, end: int) -> None:
        self._events.append(("data", bytes(data[start:end])))

    def _on_part_end(self) -> None:
        self._events.append(("end", None))

    async def _next(self) -> tuple[str, object] | None:
        """The next thing in the body, reading more of it only when needed."""
        while not self._events:
            if self._body_ended:
                return None
            try:
                chunk = await anext(self._body)
            except StopAsyncIteration:
                self._body_ended = True
                chunk = None
            try:
                if chunk is None:
                    self._parser.finalize()
                elif chunk:
                    self._parser.write(chunk)
            except MultipartParseError as exc:
                raise InvalidUploadError(
                    f"The multipart body is malformed: {exc}"
                ) from exc
        return self._events.popleft()

    async def read_inputs(self) -> dict:
        """The run's inputs, from the JSON part named `inputs`."""
        event = await self._next()
        name, filename, _ = _describe_part(event)
        if name != INPUTS_PART or filename is not None:
            raise InvalidUploadError(
                f"The first part must be the run's inputs, named '{INPUTS_PART}'"
            )
        data = bytearray()
        while (event := await self._next()) is not None and event[0] == "data":
            data += event[1]
            if len(data) > _MAX_INPUTS_BYTES:
                raise InvalidUploadError("The inputs part is too large")
        if event is None:
            raise InvalidUploadError("The body ended inside the inputs part")
        try:
            inputs = json.loads(data)
        except ValueError as exc:
            raise InvalidUploadError("The inputs part is not valid JSON") from exc
        if not isinstance(inputs, dict):
            raise InvalidUploadError("The inputs part must be a JSON object")
        return inputs

    async def upload_files(self, run_id: str) -> list[InputAttachment]:
        """Stream every remaining part to GCS as `<run_id>/<name>`.

        If anything fails, the files already stored are deleted again.
        """
        uploaded: list[InputAttachment] = []
        total = 0
        try:
            while (event := await self._next()) is not None:
                _, filename, content_type = _describe_part(event)
                _check_file(filename, [a.name for a in uploaded])
                key = gcs.input_attachment_key(run_id, filename)
                writer = await gcs.open_input_attachment(key, content_type)
                size = 0
                try:
                    while (event := await self._next()) is not None:
                        if event[0] != "data":
                            break
                        size += len(event[1])
                        total += len(event[1])
                        _check_size(filename, size, total)
                        await gcs.write_input_attachment(writer, event[1])
                    if event is None:
                        raise InvalidUploadError(f"The body ended inside '{filename}'")
                    await gcs.close_input_attachment(writer)
                except BaseException:
                    await gcs.cancel_input_attachment(writer)
                    raise
                uploaded.append(
                    InputAttachment(key=key, content_type=content_type, size=size)
                )
        except BaseException:
            await gcs.delete_input_attachments([a.key for a in uploaded])
            raise
        return uploaded


def _describe_part(event: tuple[str, object] | None) -> tuple[str, str | None, str]:
    """A part's name, file name and content type."""
    if event is None or event[0] != "part":
        raise InvalidUploadError("Expected another part in the multipart body")
    headers: dict[bytes, bytes] = event[1]
    _, options = parse_options_header(headers.get(b"content-disposition", b""))
    name = options.get(b"name", b"").decode("utf-8", "replace")
    filename = options.get(b"filename")
    content_type = headers.get(b"content-type", b"application/octet-stream")
    return (
        name,
        filename.decode("utf-8", "replace") if filename is not None else None,
        content_type.decode("latin-1") or "application/octet-stream",
    )


def _check_file(filename: str | None, earlier: list[str]) -> None:
    if filename is None:
        raise InvalidUploadError("Every part after the inputs must be a file")
    if not ATTACHMENT_NAME_RE.match(filename):
        raise InvalidUploadError(
            f"Attachment name {filename!r} must use only letters, digits, "
            "spaces, dots, dashes and underscores, and start with a letter or digit"
        )
    if filename in earlier:
        raise InvalidUploadError(f"Duplicate attachment name: {filename}")
    if len(earlier) >= MAX_INPUT_ATTACHMENTS:
        raise InvalidUploadError(
            f"A run takes at most {MAX_INPUT_ATTACHMENTS} attachments"
        )


def _check_size(filename: str, size: int, total: int) -> None:
    if size > settings.input_attachment_max_bytes:
        raise InvalidUploadError(
            f"Attachment {filename!r} is over the "
            f"{_mib(settings.input_attachment_max_bytes)} MiB limit"
        )
    if total > settings.input_attachments_max_total_bytes:
        raise InvalidUploadError(
            "The attachments are over the "
            f"{_mib(settings.input_attachments_max_total_bytes)} MiB limit per run"
        )
