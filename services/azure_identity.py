from __future__ import annotations

import re
from collections.abc import Callable
from urllib.parse import quote, urlsplit

import requests


class AzureIdentityConfigurationError(RuntimeError):
    pass


class AzureIdentityRequestError(RuntimeError):
    pass


def create_azure_credential(app_environment: str, *, managed_identity_client_id: str | None = None):
    try:
        from azure.identity import DefaultAzureCredential, ManagedIdentityCredential
    except ImportError as exc:
        raise AzureIdentityConfigurationError("azure-identity is required for Azure resource access") from exc

    environment = app_environment.strip().lower()
    if environment in {"development", "dev", "local", "test"}:
        return DefaultAzureCredential(exclude_interactive_browser_credential=True)
    if environment not in {"production", "prod"}:
        raise AzureIdentityConfigurationError("APP_ENV must identify a supported runtime environment")
    return ManagedIdentityCredential(client_id=managed_identity_client_id or None)


class KeyVaultSecretProvider:
    def __init__(
        self,
        *,
        vault_url: str,
        token_provider: Callable[[str], str],
        token_scope: str,
        session: requests.Session | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        parsed = urlsplit(vault_url)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            raise AzureIdentityConfigurationError("Key Vault URL must be an HTTPS resource URL")
        if not token_scope.strip():
            raise AzureIdentityConfigurationError("Key Vault token scope is required")
        self.vault_url = vault_url.rstrip("/")
        self.token_provider = token_provider
        self.token_scope = token_scope
        self.session = session or requests.Session()
        self.timeout_seconds = timeout_seconds

    def get_secret(self, name: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9-]{1,127}", name or ""):
            raise AzureIdentityConfigurationError("Key Vault secret name is invalid")
        token = self.token_provider(self.token_scope)
        if not token:
            raise AzureIdentityRequestError("Azure identity did not provide a Key Vault token")
        url = f"{self.vault_url}/secrets/{quote(name, safe='')}?api-version=7.4"
        try:
            response = self.session.get(
                url,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                timeout=self.timeout_seconds,
            )
        except requests.RequestException as exc:
            raise AzureIdentityRequestError("Key Vault request failed") from exc
        if response.status_code != 200:
            raise AzureIdentityRequestError(f"Key Vault returned HTTP {response.status_code}")
        try:
            payload = response.json()
        except (TypeError, ValueError) as exc:
            raise AzureIdentityRequestError("Key Vault response was not valid JSON") from exc
        value = payload.get("value") if isinstance(payload, dict) else None
        if not isinstance(value, str) or not value.strip():
            raise AzureIdentityRequestError("Key Vault response did not contain a secret value")
        return value
