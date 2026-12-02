# CEQ Platform

CEQ Platform is a FastAPI service for Genesys recording retrieval, transcription, role-aware PHI protection, ticket pre-match, knowledge lookup, audit workflows, reports, and artifacts.

## Architecture

The selected target is an Azure-centered Service Desk audit platform: Genesys recording ingestion, Azure AI Speech transcription, role-aware PHI protection, ServiceNow report correlation, verified MatchaOS knowledge/audit APIs, and SharePoint as the authoritative final audit store. The target is **proposed and not yet implemented or production-validated**.

See the [target architecture](docs/AZURE_AUDIT_PLATFORM.md), [repository health and migration dispositions](docs/REPOSITORY_HEALTH.md), [current code architecture](docs/ARCHITECTURE.md), and [services inventory](docs/SERVICES.md). The documents under `docs/ceq-v3/` are retained as historical implementation/design evidence; their former decisions do not override the newly selected target.

## Run locally

```powershell
python -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env.local
uvicorn api.main:app --reload --host 127.0.0.1 --port 8000
```

## Test

```powershell
python -m pytest -q
```

## Docker

```powershell
docker compose --env-file docker/.env.example -f docker/docker-compose.yml config
docker compose --env-file docker/.env.example -f docker/docker-compose.yml up --build
```

The API-only Compose path is the maintained local deployment. Langflow components and legacy flow exports remain compatibility assets; they are not authoritative deployment components.

## Security

Use Key Vault, Container Apps secrets, mounted `_FILE` secrets, or approved environment configuration. Never commit keys, recordings, transcripts, ticket exports, reports, or PHI.

## Maintained documentation

- [Azure audit platform target](docs/AZURE_AUDIT_PLATFORM.md)
- [Repository health and cleanup record](docs/REPOSITORY_HEALTH.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Services](docs/SERVICES.md)
- [Deployment](docs/DEPLOYMENT.md)
- [Development](docs/DEVELOPMENT.md)
- [Testing](docs/TESTING.md)
- [Security](docs/SECURITY.md)
- [Environment](docs/ENVIRONMENT.md)
- [Status](docs/STATUS.md)
- [Changelog](docs/CHANGELOG.md)
