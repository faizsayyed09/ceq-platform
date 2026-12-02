from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Mapping, Protocol

from modules.constants import MAX_AUDIO_DURATION_SECONDS, MAX_FILE_SIZE_MB


class SecretProvider(Protocol):
    def get_secret(self, name: str) -> str: ...


def read_secret_file(environment_name: str) -> str | None:
    file_name = os.getenv(f"{environment_name}_FILE")
    if file_name:
        try:
            return Path(file_name).read_text(encoding="utf-8").strip() or None
        except OSError as exc:
            raise RuntimeError(f"Unable to read {environment_name}_FILE") from exc
    return os.getenv(environment_name) or None


@dataclass(frozen=True)
class Settings:
    app_env: str = os.getenv("APP_ENV", "development")
    log_level: str = os.getenv("LOG_LEVEL", "INFO")
    api_service_token: str | None = read_secret_file("CEQ_API_SERVICE_TOKEN")
    matcha_base_url: str | None = os.getenv("MATCHA_BASE_URL") or None
    matcha_api_key: str | None = read_secret_file("MATCHA_API_KEY")
    matcha_user_agent: str | None = os.getenv("MATCHA_USER_AGENT") or None
    matchaos_base_url: str | None = os.getenv("MATCHAOS_BASE_URL") or None
    matchaos_api_key: str | None = read_secret_file("MATCHAOS_API_KEY")
    matchaos_model: str | None = os.getenv("MATCHAOS_MODEL") or None
    matchaos_rate_limit_per_minute: int = int(os.getenv("MATCHAOS_RATE_LIMIT_PER_MINUTE", "120"))
    snow_folder_id: str | None = os.getenv("SNOW_FOLDER_ID") or None
    snow_mission_id: str | None = os.getenv("SNOW_MISSION_ID") or None
    snow_file_id: str | None = os.getenv("SNOW_FILE_ID") or None
    snow_filename: str | None = os.getenv("SNOW_FILENAME") or None
    azure_storage_account_url: str | None = os.getenv("AZURE_STORAGE_ACCOUNT_URL") or None
    azure_blob_snow_container: str = os.getenv("AZURE_BLOB_SNOW_CONTAINER", "snow")
    azure_blob_kb_container: str = os.getenv("AZURE_BLOB_KB_CONTAINER", "ceq-kb")
    azure_blob_evidence_container: str = os.getenv("AZURE_BLOB_EVIDENCE_CONTAINER", "evidence")
    azure_search_endpoint: str | None = os.getenv("AZURE_SEARCH_ENDPOINT") or None
    azure_search_index: str = os.getenv("AZURE_SEARCH_INDEX", "ceq-kb")
    max_file_size_mb: int = int(os.getenv("MAX_FILE_SIZE_MB", str(MAX_FILE_SIZE_MB)))
    max_audio_duration_seconds: int = int(os.getenv("MAX_AUDIO_DURATION_SECONDS", str(MAX_AUDIO_DURATION_SECONDS)))
    report_dir: str = os.getenv("REPORT_DIR", "generated_reports")
    allow_manual_token_testing: bool = os.getenv("ALLOW_MANUAL_TOKEN_TESTING", "false").lower() == "true"
    phi_protection_mode: str = os.getenv("PHI_PROTECTION_MODE", "AUDIT_MODE")
    prematch_mode: str = os.getenv("PREMATCH_MODE", "shadow").lower()
    prematch_cache_enabled: bool = os.getenv("PREMATCH_CACHE_ENABLED", "false").lower() == "true"
    prematch_top_n: int = int(os.getenv("PREMATCH_TOP_N", "3"))

    genesys_client_id: str | None = os.getenv("GENESYS_CLIENT_ID") or None
    genesys_client_secret: str | None = read_secret_file("GENESYS_CLIENT_SECRET")
    genesys_region: str = os.getenv("GENESYS_REGION", "mypurecloud.com")
    key_vault_url: str | None = os.getenv("KEY_VAULT_URL") or None
    genesys_client_secret_name: str | None = os.getenv("GENESYS_CLIENT_SECRET_NAME") or None
    azure_managed_identity_client_id: str | None = os.getenv("AZURE_MANAGED_IDENTITY_CLIENT_ID") or None
    azure_key_vault_token_scope: str = os.getenv("AZURE_KEY_VAULT_TOKEN_SCOPE", "https://vault.azure.net/.default")


def resolve_settings(
    settings: Settings,
    *,
    environ: Mapping[str, str] | None = None,
    secret_provider_factory: Callable[[Settings], SecretProvider] | None = None,
) -> Settings:
    env = os.environ if environ is None else environ
    if settings.app_env.strip().lower() not in {"production", "prod"}:
        return settings
    if settings.allow_manual_token_testing or env.get("GENESYS_MANUAL_TOKEN"):
        raise RuntimeError("Manual Genesys token testing is not permitted in production")
    if env.get("GENESYS_CLIENT_SECRET") and not env.get("GENESYS_CLIENT_SECRET_FILE"):
        raise RuntimeError("Production Genesys client secrets must use Key Vault or a mounted secret file")
    if settings.key_vault_url or settings.genesys_client_secret_name:
        if not settings.key_vault_url or not settings.genesys_client_secret_name:
            raise RuntimeError("KEY_VAULT_URL and GENESYS_CLIENT_SECRET_NAME must be configured together")
        if secret_provider_factory:
            secret_provider = secret_provider_factory(settings)
        else:
            from services.azure_identity import KeyVaultSecretProvider, create_azure_credential

            credential = create_azure_credential(
                settings.app_env,
                managed_identity_client_id=settings.azure_managed_identity_client_id,
            )
            secret_provider = KeyVaultSecretProvider(
                vault_url=settings.key_vault_url,
                token_provider=lambda scope: credential.get_token(scope).token,
                token_scope=settings.azure_key_vault_token_scope,
            )
        secret = secret_provider.get_secret(settings.genesys_client_secret_name)
        return replace(settings, genesys_client_secret=secret)
    if not env.get("GENESYS_CLIENT_SECRET_FILE") or not settings.genesys_client_secret:
        raise RuntimeError("Production requires Key Vault or GENESYS_CLIENT_SECRET_FILE for Genesys credentials")
    return settings


def get_settings() -> Settings:
    return resolve_settings(Settings())
