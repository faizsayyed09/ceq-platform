# CEQ Platform Status

## Architecture

The selected Azure-centered Service Desk audit platform is documented in [Azure Audit Platform](./AZURE_AUDIT_PLATFORM.md). It is a proposed target, not an implemented or production-validated system. The former CEQ v3 design is retained as historical evidence.

## Current repository baseline

- Python/FastAPI application and service modules are present, including Genesys auth/recording, local transcription and PHI processing, ticket matching, knowledge/audit logic, workflow/dispatcher code, and artifact/report providers.
- Langflow components/flows and existing Azure/Docker deployment assets are retained pending a target-state replacement and parity evidence.
- Azure AI Speech Fast Transcription, Azure Language Text PII, Key Vault/managed-identity, and Microsoft Graph mailbox attachment client components have unit-tested implementations, and recording media downloads no longer forward Genesys bearer tokens. They are not yet wired into an end-to-end worker or validated against live cloud resources.
- ServiceNow report validation/correlation, verified MatchaOS KB/audit API, SharePoint system-of-record, email notification, and Power BI integrations have not yet been implemented.
- Production readiness, healthcare compliance, retention, throughput capacity, and recovery objectives have not been validated.

## Verification

The cleanup baseline passed `python -m pytest -q tests` with 212 passed and 1 skipped. Current validation passes `python -m pytest -q tests` (232 passed, 1 skipped), `python -m compileall -q api modules services components contracts providers`, `az bicep build --file infra\main.bicep --stdout`, and `git diff --check`. These are local checks only; no live Azure, Genesys, Graph, or MatchaOS integration has been validated. Details and scan limitations are recorded in [Repository Health](./REPOSITORY_HEALTH.md).

## Next gates

1. Verify whether MatchaOS Mission completions satisfy the KB/audit API contracts and identity requirements; the supplied OpenAPI has no dedicated KB/audit paths.
2. Obtain approved decisions for PHI thresholds, retention, latency, recovery, mailbox access, and SharePoint permissions/schema.
3. Configure an authorized Azure subscription before infrastructure validation, quota checks, or deployment.
4. Implement one migration phase at a time, recording module tests before changes.
5. Require parity/shadow evidence before retiring any active implementation.
