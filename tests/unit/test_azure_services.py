import asyncio
import io
import json
from datetime import datetime, timezone

import pytest

from services.azure_identity import (
    AzureIdentityConfigurationError,
    AzureIdentityRequestError,
    KeyVaultSecretProvider,
)
from services.azure_language import AzureLanguageError, AzureLanguagePiiClient
from services.azure_speech import AzureFastTranscriptionClient, AzureSpeechError
from services.graph_mailbox import GraphMailboxAttachmentClient, GraphMailboxError, MailAttachment
from modules.config import Settings, resolve_settings


class MockResponse:
    def __init__(self, status_code=200, payload=None, headers=None, chunks=None):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self.chunks = chunks or []
        self.closed = False

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload

    def iter_content(self, chunk_size=None):
        yield from self.chunks

    def close(self):
        self.closed = True


class MockSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, **kwargs):
        data = kwargs["data"]
        body = data.encode() if isinstance(data, str) else b"".join(data)
        self.calls.append((url, kwargs, body))
        return self.responses.pop(0)

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


def test_fast_transcription_streams_audio_with_entra_auth_and_definition():
    session = MockSession([MockResponse(payload={"phrases": []})])
    scopes = []
    client = AzureFastTranscriptionClient(
        endpoint="https://speech.example.cognitiveservices.azure.com",
        token_provider=lambda scope: scopes.append(scope) or "entra-token",
        timeout_seconds=(5, 120),
        session=session,
        chunk_size_bytes=2,
    )
    audio = io.BytesIO(b"audio")

    result = client.transcribe(audio, locales=("en-US",), max_speakers=3)

    url, kwargs, body = session.calls[0]
    assert url.endswith("/speechtotext/transcriptions:transcribe?api-version=2025-10-15")
    assert kwargs["headers"]["Authorization"] == "Bearer entra-token"
    assert kwargs["headers"]["Content-Length"] == str(len(body))
    assert b"audio" in body
    assert json.dumps(
        {"locales": ["en-US"], "diarization": {"enabled": True, "maxSpeakers": 3}},
        separators=(",", ":"),
    ).encode() in body
    assert scopes == ["https://cognitiveservices.azure.com/.default"]
    assert result == {"phrases": []}


def test_fast_transcription_retries_throttling_and_rewinds_audio():
    sleeps = []
    session = MockSession([
        MockResponse(status_code=429, headers={"retry-after": "1"}),
        MockResponse(payload={"phrases": []}),
    ])
    client = AzureFastTranscriptionClient(
        endpoint="https://speech.example.cognitiveservices.azure.com",
        token_provider=lambda _scope: "entra-token",
        timeout_seconds=(5, 120),
        session=session,
        sleep=sleeps.append,
    )

    client.transcribe(io.BytesIO(b"audio"))

    assert [b"\r\n\r\naudio\r\n--" in call[2] for call in session.calls] == [True, True]
    assert sleeps == [1.0]


def test_fast_transcription_rejects_audio_at_service_size_limit():
    client = AzureFastTranscriptionClient(
        endpoint="https://speech.example.cognitiveservices.azure.com",
        token_provider=lambda _scope: "entra-token",
        timeout_seconds=(5, 120),
        max_file_size_bytes=5,
    )

    with pytest.raises(AzureSpeechError, match="Audio size"):
        client.transcribe(io.BytesIO(b"12345"))


def test_fast_transcription_reports_service_status_without_body():
    session = MockSession([MockResponse(status_code=403)])
    client = AzureFastTranscriptionClient(
        endpoint="https://speech.example.cognitiveservices.azure.com",
        token_provider=lambda _scope: "entra-token",
        timeout_seconds=(5, 120),
        session=session,
        retry_attempts=1,
    )

    with pytest.raises(AzureSpeechError, match="HTTP 403"):
        client.transcribe(io.BytesIO(b"audio"))


def test_key_vault_reads_secret_with_bearer_token():
    session = MockSession([MockResponse(payload={"value": "secret-value"})])
    scopes = []
    provider = KeyVaultSecretProvider(
        vault_url="https://vault.example.vault.azure.net",
        token_provider=lambda scope: scopes.append(scope) or "vault-token",
        token_scope="https://vault.azure.net/.default",
        session=session,
    )

    assert provider.get_secret("genesys-client-secret") == "secret-value"
    url, kwargs = session.calls[0]
    assert url.endswith("/secrets/genesys-client-secret?api-version=7.4")
    assert kwargs["headers"]["Authorization"] == "Bearer vault-token"
    assert scopes == ["https://vault.azure.net/.default"]


def test_key_vault_rejects_non_https_and_invalid_secret_name():
    with pytest.raises(AzureIdentityConfigurationError):
        KeyVaultSecretProvider(
            vault_url="http://vault.example",
            token_provider=lambda _scope: "token",
            token_scope="scope",
        )
    provider = KeyVaultSecretProvider(
        vault_url="https://vault.example.vault.azure.net",
        token_provider=lambda _scope: "token",
        token_scope="scope",
    )

    with pytest.raises(AzureIdentityConfigurationError):
        provider.get_secret("../secret")


def test_key_vault_does_not_expose_response_body_on_http_error():
    session = MockSession([MockResponse(status_code=403)])
    provider = KeyVaultSecretProvider(
        vault_url="https://vault.example.vault.azure.net",
        token_provider=lambda _scope: "token",
        token_scope="scope",
        session=session,
    )

    with pytest.raises(AzureIdentityRequestError, match="HTTP 403"):
        provider.get_secret("genesys-client-secret")


def test_production_settings_resolve_genesys_secret_from_key_vault():
    class SecretProvider:
        def get_secret(self, name):
            assert name == "genesys-client-secret"
            return "resolved-secret"

    settings = Settings(
        app_env="production",
        key_vault_url="https://vault.example.vault.azure.net",
        genesys_client_secret_name="genesys-client-secret",
    )
    resolved = resolve_settings(
        settings,
        environ={},
        secret_provider_factory=lambda _settings: SecretProvider(),
    )

    assert resolved.genesys_client_secret == "resolved-secret"


@pytest.mark.parametrize(
    ("settings", "environ", "error"),
    [
        (Settings(app_env="production", allow_manual_token_testing=True), {}, "Manual Genesys"),
        (Settings(app_env="production"), {"GENESYS_CLIENT_SECRET": "not-a-file"}, "mounted secret file"),
        (
            Settings(app_env="production", key_vault_url="https://vault.example.vault.azure.net"),
            {},
            "configured together",
        ),
        (Settings(app_env="production"), {}, "GENESYS_CLIENT_SECRET_FILE"),
    ],
)
def test_production_settings_reject_unsafe_or_missing_genesys_credentials(settings, environ, error):
    with pytest.raises(RuntimeError, match=error):
        resolve_settings(settings, environ=environ)


def test_production_settings_accept_mounted_genesys_secret_file():
    settings = Settings(app_env="production", genesys_client_secret="file-secret")

    resolved = resolve_settings(settings, environ={"GENESYS_CLIENT_SECRET_FILE": "mounted-file"})

    assert resolved.genesys_client_secret == "file-secret"


def test_language_pii_redacts_and_returns_only_safe_entity_metadata():
    session = MockSession([
        MockResponse(payload={
            "results": {
                "documents": [{
                    "id": "request-id",
                    "redactedText": "Patient [REDACTED]",
                    "entities": [{
                        "text": "secret-value",
                        "category": "Person",
                        "offset": 8,
                        "length": 12,
                        "confidenceScore": 0.99,
                    }],
                }],
                "errors": [],
                "modelVersion": "2026-05-01",
            },
        }),
    ])
    original_response = session.post

    def post_with_generated_id(url, **kwargs):
        body = json.loads(kwargs["data"])
        response = session.responses[0]
        response._payload["results"]["documents"][0]["id"] = body["analysisInput"]["documents"][0]["id"]
        return original_response(url, **kwargs)

    session.post = post_with_generated_id
    scopes = []
    client = AzureLanguagePiiClient(
        endpoint="https://language.example.cognitiveservices.azure.com",
        token_provider=lambda scope: scopes.append(scope) or "entra-token",
        timeout_seconds=(5, 120),
        session=session,
    )

    result = client.redact("Patient secret-value", language="en")

    assert result["redacted_text"] == "Patient [REDACTED]"
    assert result["findings"] == [{
        "category": "Person",
        "offset": 8,
        "length": 12,
        "confidence": 0.99,
    }]
    assert "secret-value" not in repr(result)
    assert scopes == ["https://cognitiveservices.azure.com/.default"]
    assert session.calls[0][1]["headers"]["Authorization"] == "Bearer entra-token"
    assert session.calls[0][0].endswith("/language/:analyze-text?api-version=2026-05-01")


def test_language_pii_retries_throttling_and_checks_document_errors():
    sleeps = []
    session = MockSession([
        MockResponse(status_code=429, headers={"retry-after": "2"}),
        MockResponse(payload={
            "results": {
                "documents": [],
                "errors": [{"id": "untrusted", "error": {"code": "InvalidDocument"}}],
            },
        }),
    ])
    client = AzureLanguagePiiClient(
        endpoint="https://language.example.cognitiveservices.azure.com",
        token_provider=lambda _scope: "entra-token",
        timeout_seconds=(5, 120),
        session=session,
        sleep=sleeps.append,
    )

    with pytest.raises(AzureLanguageError, match="document processing error"):
        client.redact("some text")

    assert len(session.calls) == 2
    assert sleeps == [2.0]


def test_language_pii_rejects_empty_and_over_limit_text():
    client = AzureLanguagePiiClient(
        endpoint="https://language.example.cognitiveservices.azure.com",
        token_provider=lambda _scope: "entra-token",
        timeout_seconds=(5, 120),
    )

    with pytest.raises(AzureLanguageError, match="non-empty"):
        client.redact(" ")
    with pytest.raises(AzureLanguageError, match="text limit"):
        client.redact("x" * (client.MAX_DOCUMENT_CHARACTERS + 1))


def graph_mailbox_client(session):
    return GraphMailboxAttachmentClient(
        graph_base_url="https://graph.microsoft.com/v1.0",
        mailbox_id="audit-mailbox@example.invalid",
        token_provider=lambda _scope: "graph-token",
        token_scope="https://graph.microsoft.com/.default",
        allowed_extensions=(".csv", ".xlsx"),
        max_attachment_bytes=1024,
        timeout_seconds=(5, 120),
        session=session,
    )


def test_graph_mailbox_lists_only_approved_file_attachments_and_omits_filename():
    session = MockSession([
        MockResponse(payload={"value": [{
            "id": "message-id",
            "receivedDateTime": "2026-01-01T01:00:00Z",
            "hasAttachments": True,
        }]}),
        MockResponse(payload={"value": [
            {
                "@odata.type": "#microsoft.graph.fileAttachment",
                "id": "report-id",
                "name": "sensitive-ticket-export.csv",
                "contentType": "text/csv",
                "size": 20,
                "isInline": False,
            },
            {
                "@odata.type": "#microsoft.graph.fileAttachment",
                "id": "inline-id",
                "name": "inline.csv",
                "contentType": "text/csv",
                "size": 12,
                "isInline": True,
            },
            {
                "@odata.type": "#microsoft.graph.fileAttachment",
                "id": "unapproved-id",
                "name": "ticket.pdf",
                "contentType": "application/pdf",
                "size": 15,
                "isInline": False,
            },
        ]}),
    ])
    client = graph_mailbox_client(session)

    attachments = client.list_attachments_since(
        datetime(2026, 1, 1, tzinfo=timezone.utc),
    )

    assert len(attachments) == 1
    assert attachments[0].extension == ".csv"
    assert "sensitive-ticket-export.csv" not in repr(attachments)
    assert session.calls[0][1]["params"]["$select"] == "id,receivedDateTime,hasAttachments"
    assert "subject" not in session.calls[0][1]["params"]["$select"]


def test_graph_mailbox_attachment_is_available_only_inside_cleanup_context():
    session = MockSession([MockResponse(chunks=[b"report", b"-data"])])
    client = graph_mailbox_client(session)
    attachment = MailAttachment(
        message_id="message-id",
        attachment_id="attachment-id",
        received_at="2026-01-01T01:00:00Z",
        content_type="text/csv",
        extension=".csv",
        size_bytes=11,
    )

    with client.open_attachment(attachment) as temporary:
        assert temporary.read() == b"report-data"
        assert not temporary.closed

    assert temporary.closed
    assert session.calls[0][1]["headers"]["Authorization"] == "Bearer graph-token"


def test_graph_mailbox_rejects_oversized_download_and_unsafe_next_link():
    attachment_session = MockSession([MockResponse(chunks=[b"too much"])])
    client = graph_mailbox_client(attachment_session)
    attachment = MailAttachment("message-id", "attachment-id", "", "text/csv", ".csv", 3)

    with pytest.raises(GraphMailboxError, match="exceeded"):
        with client.open_attachment(attachment):
            pass

    page_session = MockSession([MockResponse(payload={
        "value": [],
        "@odata.nextLink": "https://attacker.example/v1.0/users/other/messages",
    })])
    page_client = graph_mailbox_client(page_session)
    with pytest.raises(GraphMailboxError, match="unsafe paging URL"):
        page_client.list_attachments_since(datetime(2026, 1, 1, tzinfo=timezone.utc))
