from __future__ import annotations

import io
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import PurePath
from typing import BinaryIO, Any
from urllib.parse import quote, urlsplit

import requests


class GraphMailboxError(RuntimeError):
    pass


@dataclass(frozen=True)
class MailAttachment:
    message_id: str
    attachment_id: str
    received_at: str
    content_type: str
    extension: str
    size_bytes: int


class GraphMailboxAttachmentClient:
    def __init__(
        self,
        *,
        graph_base_url: str,
        mailbox_id: str,
        token_provider: Callable[[str], str],
        token_scope: str,
        allowed_extensions: Sequence[str],
        max_attachment_bytes: int,
        timeout_seconds: tuple[float, float],
        page_size: int = 100,
        session: requests.Session | None = None,
        retry_attempts: int = 3,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        parsed = urlsplit(graph_base_url)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or not parsed.path.rstrip("/").endswith("/v1.0")
        ):
            raise GraphMailboxError("Microsoft Graph base URL must be an HTTPS v1.0 endpoint")
        normalized_extensions = frozenset(
            extension.lower() if extension.startswith(".") else f".{extension.lower()}"
            for extension in allowed_extensions
            if extension.strip()
        )
        if not normalized_extensions or max_attachment_bytes < 1:
            raise GraphMailboxError("Attachment types and a positive size limit are required")
        if not mailbox_id.strip() or not token_scope.strip():
            raise GraphMailboxError("Mailbox identity and Microsoft Graph token scope are required")
        if len(timeout_seconds) != 2 or timeout_seconds[0] <= 0 or timeout_seconds[1] <= 0:
            raise GraphMailboxError("Graph connect and read timeouts must be positive")
        if not 1 <= page_size <= 1000 or retry_attempts < 1:
            raise GraphMailboxError("Graph page size or retry attempts are invalid")
        self.base_url = graph_base_url.rstrip("/")
        self.base_host = parsed.netloc.lower()
        self.base_path = parsed.path.rstrip("/")
        self.mailbox_id = mailbox_id
        self.token_provider = token_provider
        self.token_scope = token_scope
        self.allowed_extensions = normalized_extensions
        self.max_attachment_bytes = max_attachment_bytes
        self.timeout_seconds = timeout_seconds
        self.page_size = page_size
        self.session = session or requests.Session()
        self.retry_attempts = retry_attempts
        self.sleep = sleep

    def list_attachments_since(self, since: datetime) -> list[MailAttachment]:
        if since.tzinfo is None:
            raise GraphMailboxError("Mailbox retrieval time must include a timezone")
        timestamp = since.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        mailbox = quote(self.mailbox_id, safe="")
        url = f"{self.base_url}/users/{mailbox}/messages"
        params = {
            "$filter": f"hasAttachments eq true and receivedDateTime ge {timestamp}",
            "$select": "id,receivedDateTime,hasAttachments",
            "$top": self.page_size,
        }
        attachments: list[MailAttachment] = []
        while url:
            response = self._request(url, params=params)
            params = None
            payload = self._json(response)
            messages = payload.get("value")
            if not isinstance(messages, list):
                raise GraphMailboxError("Microsoft Graph message response was invalid")
            for message in messages:
                if not isinstance(message, dict):
                    raise GraphMailboxError("Microsoft Graph message response contained an invalid item")
                message_id = message.get("id")
                received_at = message.get("receivedDateTime")
                if not isinstance(message_id, str) or not isinstance(received_at, str):
                    raise GraphMailboxError("Microsoft Graph message response omitted required metadata")
                attachments.extend(self._list_message_attachments(message_id, received_at))
            next_url = payload.get("@odata.nextLink")
            if next_url is not None and not self._is_safe_next_link(next_url):
                raise GraphMailboxError("Microsoft Graph returned an unsafe paging URL")
            url = next_url or ""
        return attachments

    def _list_message_attachments(self, message_id: str, received_at: str) -> list[MailAttachment]:
        mailbox = quote(self.mailbox_id, safe="")
        message = quote(message_id, safe="")
        url = f"{self.base_url}/users/{mailbox}/messages/{message}/attachments"
        response = self._request(url, params={"$select": "id,name,contentType,size,isInline"})
        payload = self._json(response)
        rows = payload.get("value")
        if not isinstance(rows, list):
            raise GraphMailboxError("Microsoft Graph attachment response was invalid")
        result: list[MailAttachment] = []
        for row in rows:
            if not isinstance(row, dict):
                raise GraphMailboxError("Microsoft Graph attachment response contained an invalid item")
            if row.get("@odata.type") != "#microsoft.graph.fileAttachment" or row.get("isInline", False):
                continue
            name, attachment_id = row.get("name"), row.get("id")
            content_type = row.get("contentType")
            size = row.get("size")
            if not isinstance(name, str) or not isinstance(attachment_id, str):
                raise GraphMailboxError("Microsoft Graph file attachment omitted required metadata")
            if not isinstance(content_type, str) or not isinstance(size, int) or size <= 0:
                raise GraphMailboxError("Microsoft Graph file attachment metadata was invalid")
            extension = PurePath(name).suffix.lower()
            if extension not in self.allowed_extensions:
                continue
            if size > self.max_attachment_bytes:
                raise GraphMailboxError("Mailbox attachment exceeds the configured size limit")
            result.append(MailAttachment(
                message_id=message_id,
                attachment_id=attachment_id,
                received_at=received_at,
                content_type=content_type,
                extension=extension,
                size_bytes=size,
            ))
        return result

    @contextmanager
    def open_attachment(self, attachment: MailAttachment) -> Iterator[BinaryIO]:
        mailbox = quote(self.mailbox_id, safe="")
        message = quote(attachment.message_id, safe="")
        attachment_id = quote(attachment.attachment_id, safe="")
        url = f"{self.base_url}/users/{mailbox}/messages/{message}/attachments/{attachment_id}/$value"
        response = self._request(url, stream=True, accept="application/octet-stream")
        temporary = io.BytesIO()
        total = 0
        try:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > self.max_attachment_bytes or total > attachment.size_bytes:
                    raise GraphMailboxError("Downloaded mailbox attachment exceeded its declared size")
                temporary.write(chunk)
            if total != attachment.size_bytes:
                raise GraphMailboxError("Downloaded mailbox attachment size did not match its metadata")
            temporary.seek(0)
            yield temporary
        except OSError as exc:
            raise GraphMailboxError("Mailbox attachment could not be staged for correlation") from exc
        except requests.RequestException as exc:
            raise GraphMailboxError("Mailbox attachment download failed") from exc
        finally:
            response.close()
            temporary.close()

    def _request(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        stream: bool = False,
        accept: str = "application/json",
    ) -> requests.Response:
        for attempt in range(self.retry_attempts):
            token = self.token_provider(self.token_scope)
            if not token:
                raise GraphMailboxError("Azure identity did not provide a Microsoft Graph token")
            try:
                response = self.session.get(
                    url,
                    params=params,
                    headers={"Authorization": f"Bearer {token}", "Accept": accept},
                    timeout=self.timeout_seconds,
                    stream=stream,
                )
            except requests.RequestException as exc:
                if attempt + 1 < self.retry_attempts:
                    self.sleep(self._retry_delay(None, attempt))
                    continue
                raise GraphMailboxError("Microsoft Graph request failed") from exc
            if response.status_code == 429 or response.status_code >= 500:
                if attempt + 1 < self.retry_attempts:
                    self.sleep(self._retry_delay(response.headers.get("retry-after"), attempt))
                    response.close()
                    continue
            if response.status_code != 200:
                response.close()
                raise GraphMailboxError(f"Microsoft Graph returned HTTP {response.status_code}")
            return response
        raise GraphMailboxError("Microsoft Graph retry limit was reached")

    @staticmethod
    def _json(response: requests.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except (TypeError, ValueError) as exc:
            response.close()
            raise GraphMailboxError("Microsoft Graph response was not valid JSON") from exc
        response.close()
        if not isinstance(payload, dict):
            raise GraphMailboxError("Microsoft Graph response was not a JSON object")
        return payload

    def _is_safe_next_link(self, url: Any) -> bool:
        if not isinstance(url, str):
            return False
        parsed = urlsplit(url)
        return (
            parsed.scheme == "https"
            and parsed.netloc.lower() == self.base_host
            and parsed.username is None
            and parsed.password is None
            and parsed.path.startswith(f"{self.base_path}/")
            and not parsed.fragment
        )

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
