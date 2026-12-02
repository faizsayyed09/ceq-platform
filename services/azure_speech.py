from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import BinaryIO, Any
from urllib.parse import urlsplit
from uuid import uuid4

import requests


class AzureSpeechError(RuntimeError):
    pass


class _MultipartStream:
    def __init__(
        self,
        audio: BinaryIO,
        *,
        audio_size: int,
        definition: bytes,
        boundary: str,
        chunk_size: int,
    ) -> None:
        self.audio = audio
        self.audio_size = audio_size
        self.chunk_size = chunk_size
        self.prefix = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="audio"; filename="recording"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("ascii")
        self.definition = (
            f"\r\n--{boundary}\r\n"
            'Content-Disposition: form-data; name="definition"\r\n'
            "Content-Type: application/json\r\n\r\n"
        ).encode("ascii") + definition
        self.suffix = f"\r\n--{boundary}--\r\n".encode("ascii")
        self._length = len(self.prefix) + audio_size + len(self.definition) + len(self.suffix)

    def __len__(self) -> int:
        return self._length

    def __iter__(self) -> Iterator[bytes]:
        self.audio.seek(0)
        yield self.prefix
        remaining = self.audio_size
        while remaining:
            chunk = self.audio.read(min(self.chunk_size, remaining))
            if not chunk:
                raise AzureSpeechError("Audio stream ended before its declared length")
            remaining -= len(chunk)
            yield chunk
        yield self.definition
        yield self.suffix


class AzureFastTranscriptionClient:
    API_VERSION = "2025-10-15"
    TOKEN_SCOPE = "https://cognitiveservices.azure.com/.default"

    def __init__(
        self,
        *,
        endpoint: str,
        token_provider: Callable[[str], str],
        timeout_seconds: tuple[float, float],
        session: requests.Session | None = None,
        chunk_size_bytes: int = 1024 * 1024,
        max_file_size_bytes: int = 500 * 1024 * 1024,
        retry_attempts: int = 2,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        parsed = urlsplit(endpoint)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise AzureSpeechError("Speech endpoint must be an HTTPS resource URL")
        if chunk_size_bytes < 1 or max_file_size_bytes < 1 or retry_attempts < 1:
            raise AzureSpeechError("Speech request limits must be positive")
        if len(timeout_seconds) != 2 or timeout_seconds[0] <= 0 or timeout_seconds[1] <= 0:
            raise AzureSpeechError("Speech connect and read timeouts must be positive")
        self.endpoint = endpoint.rstrip("/")
        self.token_provider = token_provider
        self.timeout_seconds = timeout_seconds
        self.session = session or requests.Session()
        self.chunk_size_bytes = chunk_size_bytes
        self.max_file_size_bytes = max_file_size_bytes
        self.retry_attempts = retry_attempts
        self.sleep = sleep

    def transcribe(
        self,
        audio: BinaryIO,
        *,
        locales: Sequence[str] = (),
        max_speakers: int | None = None,
        channels: Sequence[int] = (),
    ) -> dict[str, Any]:
        audio_size = self._get_audio_size(audio)
        if audio_size <= 0 or audio_size >= self.max_file_size_bytes:
            raise AzureSpeechError("Audio size is outside the configured limit")
        if max_speakers is not None and not 2 <= max_speakers <= 35:
            raise AzureSpeechError("max_speakers must be between 2 and 35")
        if max_speakers is not None and len(channels) > 1:
            raise AzureSpeechError("Diarization and multiple-channel transcription cannot be combined")
        if any(channel < 0 for channel in channels):
            raise AzureSpeechError("Audio channel indexes must be non-negative")
        if any(not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", locale) for locale in locales):
            raise AzureSpeechError("A locale value is invalid")

        definition: dict[str, Any] = {}
        if locales:
            definition["locales"] = list(locales)
        if max_speakers is not None:
            definition["diarization"] = {"enabled": True, "maxSpeakers": max_speakers}
        if channels:
            definition["channels"] = list(channels)
        definition_bytes = json.dumps(definition, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        url = f"{self.endpoint}/speechtotext/transcriptions:transcribe?api-version={self.API_VERSION}"

        for attempt in range(self.retry_attempts):
            boundary = uuid4().hex
            body = _MultipartStream(
                audio,
                audio_size=audio_size,
                definition=definition_bytes,
                boundary=boundary,
                chunk_size=self.chunk_size_bytes,
            )
            token = self.token_provider(self.TOKEN_SCOPE)
            if not token:
                raise AzureSpeechError("Azure identity did not provide a Speech token")
            try:
                response = self.session.post(
                    url,
                    data=body,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": f"multipart/form-data; boundary={boundary}",
                        "Content-Length": str(len(body)),
                        "Accept": "application/json",
                    },
                    timeout=self.timeout_seconds,
                )
            except requests.RequestException as exc:
                raise AzureSpeechError("Fast Transcription request failed") from exc
            if response.status_code == 429 or response.status_code >= 500:
                if attempt + 1 < self.retry_attempts:
                    self.sleep(self._retry_delay(response.headers.get("retry-after"), attempt))
                    continue
            if response.status_code != 200:
                raise AzureSpeechError(f"Fast Transcription returned HTTP {response.status_code}")
            try:
                result = response.json()
            except (TypeError, ValueError) as exc:
                raise AzureSpeechError("Fast Transcription response was not valid JSON") from exc
            if not isinstance(result, dict):
                raise AzureSpeechError("Fast Transcription response was not a JSON object")
            return result
        raise AzureSpeechError("Fast Transcription retry limit was reached")

    @staticmethod
    def _get_audio_size(audio: BinaryIO) -> int:
        try:
            current = audio.tell()
            audio.seek(0, 2)
            size = audio.tell()
            audio.seek(current)
        except (AttributeError, OSError) as exc:
            raise AzureSpeechError("Audio input must be a seekable binary stream") from exc
        return size

    @staticmethod
    def _retry_delay(value: str | None, attempt: int) -> float:
        if value:
            try:
                return min(60.0, max(0.0, float(value)))
            except ValueError:
                try:
                    parsed = parsedate_to_datetime(value)
                    return min(60.0, max(0.0, (parsed - datetime.now(parsed.tzinfo or timezone.utc)).total_seconds()))
                except (TypeError, ValueError):
                    pass
        return min(30.0, 2**attempt)
