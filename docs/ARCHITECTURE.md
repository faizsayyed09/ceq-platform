# CEQ Platform Architecture

## Current authority

The selected target architecture is documented in [Azure Service Desk Audit Platform](./AZURE_AUDIT_PLATFORM.md). It is **Proposed** and has not yet been implemented, deployed, or validated for production. The former CEQ v3 design is retained as historical evidence under `docs/ceq-v3/`; its index now points to the current target.

## Current repository baseline

This repository currently contains a Python/FastAPI application and runtime-neutral services, contracts, providers, Langflow components/flow exports, Docker packaging, Azure infrastructure, and tests. The code baseline includes Genesys auth/recording, local transcription and PHI logic, ticket matching, knowledge/audit services, workflow/dispatcher code, and artifact/report providers. These are not all target-state implementations.

The current files and migration dispositions are recorded in [Repository Health](./REPOSITORY_HEALTH.md). Active or uncertain code remains until a replacement passes its relevant tests and parity/shadow gates; documentation updates do not imply that anything has been retired.

## Repository boundaries

| Directory | Current role |
|---|---|
| `api/` | FastAPI routes and request/response adapters |
| `services/`, `modules/`, `contracts/` | Current service logic, shared modules, and typed contracts |
| `providers/` | Current external service and artifact adapters |
| `components/`, `flows/` | Existing Langflow compatibility assets; retirement requires parity evidence |
| `docker/`, `infra/`, `.github/workflows/` | Current local packaging, infrastructure, and automation; target deployment path remains under review |
| `tests/` | Existing behavior and migration baseline |
| `docs/` | Current target, operating guidance, and repository evidence |

## Change and release constraints

- Run the existing tests for a module before changing it and preserve the result.
- Never log or commit secrets, recordings, transcripts, ticket exports, or PHI.
- Do not treat local/container storage as production-authoritative.
- Verify API contracts and service limits before integrating them.
- Do not retire a working path until replacement parity/shadow tests pass and the owner approves cutover.
