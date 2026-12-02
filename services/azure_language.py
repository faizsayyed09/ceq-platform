from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import requests


class AzureLanguageError(RuntimeError):
    pass


class AzureLanguagePiiClient:
    API_VERSION = "2026-05-01"
    TOKEN_SCOPE = "https://cognitiveservices.azure.com/.default"
    MAX_DOCUMENT_CHARACTERS = 5120

    def __init__(
        self,
        *,
        endpoint: str,
        token_provider: Callable[[str], str],
        timeout_seconds: tuple[float, float],
        session: requests.Session | None = None,
        retry_attempts: int = 3,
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
            raise AzureLanguageError("Language endpoint must be an HTTPS resource URL")
        if len(timeout_seconds) != 2 or timeout_seconds[0] <= 0 or timeout_seconds[1] <= 0:
            raise AzureLanguageError("Language connect and read timeouts must be positive")
        if retry_attempts < 1:
            raise AzureLanguageError("Language retry attempts must be positive")
        self.endpoint = endpoint.rstrip("/")
        self.token_provider = token_provider
        self.timeout_seconds = timeout_seconds
        self.session = session or requests.Session()
        self.retry_attempts = retry_attempts
        self.sleep = sleep

    def redact(self, text: str, *, language: str | None = None) -> dict[str, Any]:
        if not isinstance(text, str) or not text.strip():
            raise AzureLanguageError("PII input must be non-empty text")
        if len(text) > self.MAX_DOCUMENT_CHARACTERS:
            raise AzureLanguageError("PII input exceeds the per-document text limit")
        if language is not None and not language.strip():
            raise AzureLanguageError("Language cannot be empty")

        document_id = str(uuid4())
        document: dict[str, str] = {"id": document_id, "text": text}
        if language is not None:
            document["language"] = language
        body = {
            "kind": "PiiEntityRecognition",
            "parameters": {"modelVersion": "latest"},
            "analysisInput": {"documents": [document]},
        }
        url = f"{self.endpoint}/language/:analyze-text?api-version={self.API_VERSION}"

        for attempt in range(self.retry_attempts):
            token = self.token_provider(self.TOKEN_SCOPE)
            if not token:
                raise AzureLanguageError("Azure identity did not provide a Language token")
            try:
                response = self.session.post(
                    url,
                    data=json.dumps(body, separators=(",", ":"), ensure_ascii=True),
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                    },
                    timeout=self.timeout_seconds,
                )
            except requests.RequestException as exc:
                raise AzureLanguageError("Language PII request failed") from exc
            if response.status_code == 429 or response.status_code >= 500:
                if attempt + 1 < self.retry_attempts:
                    self.sleep(self._retry_delay(response.headers.get("retry-after"), attempt))
                    continue
            if response.status_code != 200:
                raise AzureLanguageError(f"Language PII returned HTTP {response.status_code}")
            try:
                payload = response.json()
            except (TypeError, ValueError) as exc:
                raise AzureLanguageError("Language PII response was not valid JSON") from exc
            return self._validate_response(payload, document_id)
        raise AzureLanguageError("Language PII retry limit was reached")

    @staticmethod
    def _validate_response(payload: Any, document_id: str) -> dict[str, Any]:
        results = payload.get("results") if isinstance(payload, dict) else None
        errors = results.get("errors") if isinstance(results, dict) else None
        documents = results.get("documents") if isinstance(results, dict) else None
        if errors:
            raise AzureLanguageError("Language PII reported a document processing error")
        if not isinstance(documents, list) or len(documents) != 1:
            raise AzureLanguageError("Language PII response did not contain exactly one document")
        result = documents[0]
        if not isinstance(result, dict) or result.get("id") != document_id:
            raise AzureLanguageError("Language PII response document identifier did not match")
        redacted_text = result.get("redactedText")
        entities = result.get("entities")
        if not isinstance(redacted_text, str) or not isinstance(entities, list):
            raise AzureLanguageError("Language PII response did not contain redaction evidence")
        findings: list[dict[str, Any]] = []
        for entity in entities:
            if not isinstance(entity, dict):
                raise AzureLanguageError("Language PII response contained an invalid entity")
            category = entity.get("category") or entity.get("type")
            offset = entity.get("offset")
            length = entity.get("length")
            confidence = entity.get("confidenceScore")
            if (
                not isinstance(category, str)
                or not isinstance(offset, int)
                or not isinstance(length, int)
                or offset < 0
                or length < 0
            ):
                raise AzureLanguageError("Language PII response contained invalid entity evidence")
            findings.append({
                "category": category,
                "offset": offset,
                "length": length,
                "confidence": confidence if isinstance(confidence, (int, float)) else None,
            })
        return {
            "redacted_text": redacted_text,
            "findings": findings,
            "model_version": results.get("modelVersion"),
            "policy_version": "azure-language-text-pii/2026-05-01",
        }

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
