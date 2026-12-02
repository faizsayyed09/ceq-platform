# CEQ Platform Status

## Architecture

The selected Azure-centered Service Desk audit platform is documented in [Azure Audit Platform](./AZURE_AUDIT_PLATFORM.md). It is a proposed target, not an implemented or production-validated system. The former CEQ v3 design is retained as historical evidence.

## Current repository baseline

- Python/FastAPI application and service modules are present, including Genesys auth/recording, local transcription and PHI processing, ticket matching, knowledge/audit logic, workflow/dispatcher code, and artifact/report providers.
- Langflow components/flows and existing Azure/Docker deployment assets are retained pending a target-state replacement and parity evidence.
- The target's Azure AI Speech, Smart Redaction, ServiceNow mailbox ingestion, verified MatchaOS API, and SharePoint system-of-record integrations have not been established by this documentation update.
- Production readiness, healthcare compliance, retention, throughput capacity, and recovery objectives have not been validated.

## Verification

The cleanup baseline passed `python -m pytest -q tests` with 212 passed and 1 skipped, and passed `python -m compileall -q api modules services components contracts providers`. Details and scan limitations are recorded in [Repository Health](./REPOSITORY_HEALTH.md).

## Next gates

1. Verify MatchaOS KB/audit API contracts and identity requirements.
2. Obtain approved decisions for PHI thresholds, retention, latency, recovery, mailbox access, and SharePoint permissions/schema.
3. Implement one migration phase at a time, recording module tests before changes.
4. Require parity/shadow evidence before retiring any active implementation.
