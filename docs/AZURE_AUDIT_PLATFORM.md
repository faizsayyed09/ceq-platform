# Azure Service Desk Audit Platform

## Status and scope

**Status: Proposed target architecture.** This document records the user-selected direction; it does not claim the design is implemented, deployed, or approved for production. Existing CEQ v3 documents under `docs/ceq-v3/` are retained as historical design and implementation evidence. See [Repository health](./REPOSITORY_HEALTH.md) for the current code baseline.

The target processes 3,000–4,000 calls per day with average durations of 10–15 minutes. Those are user-provided workload requirements, not measured capacity. Worker concurrency, service quotas, latency objectives, cost, retention, recovery objectives, and compliance approval remain to be established.

## Target flow

```text
Genesys Cloud
  | OAuth client credentials; metadata and recording retrieval
  v
Azure ingestion and asynchronous processing
  |-- Encrypted transient audio -> Azure AI Speech Fast Transcription
  |                                  -> delete audio after confirmed success
  |-- Azure AI Language Smart Redaction + role-aware policy validation
  |                                  -> protected audit projection
  |
Designated mailbox -> ServiceNow attachment intake
                       -> validate and protect ticket data
                       -> correlate within restricted processing boundary
  |
  +--> protected audit context -> MatchaOS KB lookup (where verified)
                                   -> validate articles and citations
                                   -> completion gate
                                   -> assemble minimized audit package
                                   -> MatchaOS audit API (where verified)
                                   -> SharePoint authoritative final audit record
                                          |--> minimized email: analyst To, manager CC
                                          +--> permissioned Power BI reporting
```

The queue, worker runtime, mailbox connector, storage services, and networking pattern are architecture decisions for the next design phase. Evaluate Azure-native options against the measured workload, quotas, identity boundaries, data residency, and operational needs before selecting resources.

## Azure platform shape

**Proposed, not deployed:** retain FastAPI on Azure Container Apps as an authenticated intake/status API, enqueue metadata-only work messages on Azure Service Bus, and process interactions with event-driven Azure Container Apps Jobs. Store only opaque job identifiers, lifecycle state, correlation IDs, timestamps, and safe error codes in a durable status store. Do not place call text, audio, ticket rows, access tokens, or PHI in queue messages or job state. Select the status store and its retention only after the data owner approves the retention policy.

The stated workload implies about 20.8–41.7 concurrent calls on average if distributed uniformly over 24 hours (3,000 × 10 through 4,000 × 15 minutes, divided by 1,440 minutes/day). This is arithmetic from the user-provided volume and duration, not a peak or capacity target. Peak arrival rates, retries, job deadlines, regional quotas, and cost are still unknown and must be measured before setting autoscale limits.

Use the Container Apps Job execution as an at-least-once worker: claim a job idempotently, fetch fresh source material, execute processing, write the final record, then acknowledge the queue message. On failure, persist only a safe failure code and allow configured retry/dead-letter handling. A lost acknowledgement must not create duplicate audits or notifications.

### Service/API evidence

| Service/integration | Documented evidence | Implementation boundary |
|---|---|---|
| Azure AI Speech Fast Transcription | **Documented:** the REST route is `POST /speechtotext/transcriptions:transcribe?api-version=2025-10-15`; request is multipart with an audio file and JSON `definition`. It supports `diarization` and separate `channels`. Public limits are under 500 MB and under 5 hours per file; service quota is shared with batch transcription. | **Implemented, unit-tested:** `services/azure_speech.py` sends a seekable audio stream as multipart data using Entra authentication, enforces an under-500-MB byte limit, accepts explicit locale/diarization/channel options, retries throttling/server responses, and avoids logging response content. It is not yet wired to an ingestion worker or live Azure resource. Recording cleanup after successful transcription remains to be implemented at the orchestration boundary. |
| Azure identity and Genesys secret | **Documented:** use a managed identity for production Azure resource access and scope Key Vault access to the required secret. | **Implemented, unit-tested:** `services/azure_identity.py` selects developer credentials only in local/dev/test environments and managed identity in production. Production settings resolve the Genesys client secret from Key Vault or an explicitly mounted `GENESYS_CLIENT_SECRET_FILE`; direct environment secrets and manual testing tokens are rejected. The existing Bicep passes the Key Vault URI and configured secret name, with Key Vault Secrets User access assigned to the app identity. Live identity/RBAC/Key Vault behavior is not yet validated. |
| Genesys recording media | **Observed:** recording metadata supplies media URIs separately from OAuth-protected metadata endpoints. | **Adapted, unit-tested:** media downloads no longer forward the Genesys bearer token to a media URI; the URI itself must use HTTPS. Host allowlisting and live Genesys validation remain open. |
| Azure AI Language Text PII | **Documented:** the current documentation identifies Text PII as a synchronous text redaction feature with category/offset/confidence output and redacted text. `2026-05-01` is identified as GA; configurable redaction policies and confidence thresholds are documented for preview versions. The synchronous API is stateless and returns results in the response. | **Implemented, unit-tested:** `services/azure_language.py` calls the GA Text PII endpoint with Entra authentication, enforces the documented 5,120-character per-document bound, validates per-document errors and redaction evidence, and returns category/offset/confidence metadata without echoing entity values. It is not yet wired into the workflow or evaluated against approved labeled data. Workforce-name exceptions and thresholds remain blocked on policy-owner approval; operational identifiers should remain in a separate protected metadata projection. |
| Azure Container Apps Jobs | **Documented:** Event jobs can be triggered by queue messages using KEDA scalers. Azure documents at-least-once behavior as a workload design requirement and recommends retry-safe processing. | Use a queue-triggered job only with application-level idempotency, durable status, bounded parallelism, and dead-letter/replay operations. Worker scale values are not set until load tests and quota checks. |
| Microsoft Graph mailbox | **Documented:** Graph exposes message/attachment APIs and application `Mail.Read` permission. Exchange Online application RBAC can constrain an application to a mailbox scope. | **Implemented, unit-tested:** `services/graph_mailbox.py` uses configured mailbox identity, token scope, approved attachment extensions, and a required byte cap; it reads messages without requesting subject/body and stages raw attachment bytes only in memory inside a close-on-exit context. The hourly scheduler, report validation/correlation, mailbox RBAC, and live Graph access are not yet integrated or validated. |
| SharePoint via Graph | **Documented:** Selected permissions can scope access down to site, list, list item, file, or folder, and require both Entra consent and an explicit resource assignment. | Prefer `Lists.SelectedOperations.Selected` or a narrower selected scope for the audit list/library after validating the exact operations; avoid tenant-wide `Sites.ReadWrite.All`. |

References: [Fast Transcription](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/fast-transcription-create), [Fast Transcription diarization and channels](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/configure-language-identification-diarization), [Text PII overview](https://learn.microsoft.com/en-us/azure/ai-services/language-service/personally-identifiable-information/text-pii-overview), [Text PII redaction](https://learn.microsoft.com/en-us/azure/ai-services/language-service/personally-identifiable-information/how-to/redact-text-pii), [Container Apps Jobs](https://learn.microsoft.com/en-us/azure/container-apps/jobs), [Graph list messages](https://learn.microsoft.com/en-us/graph/api/user-list-messages?view=graph-rest-1.0), [Graph list attachments](https://learn.microsoft.com/en-us/graph/api/message-list-attachments?view=graph-rest-1.0), [Graph get attachment](https://learn.microsoft.com/en-us/graph/api/attachment-get?view=graph-rest-1.0), [Exchange Online application RBAC](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac), and [SharePoint Selected permissions](https://learn.microsoft.com/en-us/graph/permissions-selected-overview).

## Ownership and data boundaries

| Capability | Target owner | Boundary |
|---|---|---|
| Recording and interaction metadata | Genesys Cloud source; Azure ingestion service processes it | Production OAuth uses client credentials. Client secrets are retrieved from Key Vault using managed identity. Temporary/manual tokens are development-only and rejected in production. |
| Audio transcription | Azure AI Speech Fast Transcription | Send recordings directly to the transcription service. Delete the temporary audio only after successful transcription is confirmed. No raw audio in logs or audit records. |
| PHI protection | Azure processing boundary | Evaluate Smart Redaction with a role-aware policy and validation gate. Patient PHI is protected; workforce identifiers may be preserved only when their role is supported by evidence and no nearby patient identifier makes preservation unsafe. Fail closed or route uncertain cases for review. |
| ServiceNow reports | Designated mailbox is the intake source; Azure processes attachments | Validate the expected report before use, apply the approved PHI policy before downstream processing, minimize temporary copies, and remove temporary ticket datasets after correlation completes. Mailbox identity and connector are not yet selected. |
| Knowledge articles and audit engine | MatchaOS APIs if verified to support the required operations | The supplied OpenAPI is documentation, not runtime proof. Verify authentication, article retrieval, audit submission/results, citations, size limits, and error/retry behavior. Design a minimal Azure-side adapter only for confirmed gaps; do not duplicate API capabilities speculatively. |
| Final audit record | SharePoint | SharePoint is the user-selected system of record. Schema, versioning, permissions, retention, evidence-link behavior, and recovery are open design items. |
| Notifications and analytics | Approved email service and Power BI | Email contains only minimized information and links to authorized records. Power BI access and row-level permissions must follow the approved audit data policy for trends, coaching, errors, CSAT, and quality reporting. |

Raw audio, unprotected transcript text, and temporary ticket datasets must not be copied to logs, email, Power BI, or the final audit record. Persist only the minimum protected evidence needed to explain audit outcomes. Do not select or claim retention periods until the data owner and compliance owner approve them.

The audit package is submitted only after transcription, PHI validation, ticket correlation, and KB retrieval have completed successfully or have an explicit approved review outcome. Include protected transcript evidence, relevant Genesys metadata, correlated ticket references, validated KB citations, policy/version attestations, and required provenance; exclude raw audio and unnecessary source text.

## Security and resilience requirements

- Use managed identities for Azure service-to-service access wherever supported; scope each identity to its specific resource and operation.
- Keep Genesys client secrets in Key Vault. No secret in source, flow exports, image layers, logs, test fixtures, or committed configuration.
- Keep any temporary/manual Genesys token path development-only, with an explicit production startup/configuration guard.
- Use authenticated, encrypted connections and encrypted transient storage; validate private networking and service eligibility with security and compliance owners.
- Use durable job state, idempotency, bounded retries, backpressure, and a dead-letter/recovery path. Exact Azure services and retry/retention values are not yet approved.
- Log correlation identifiers, counts, durations, model/service versions, and outcome codes only. Do not log names, transcript text, ticket content, recordings, or tokens.
- Provide health/readiness checks, correlated traces, queue-age and failure metrics, alerts, deployment rollback, backup/restore, and disaster-recovery procedures.
- Test duplicate delivery, delayed recordings, malformed/stale reports, throttling, partial failures, retries, deletion, and recovery with synthetic or approved de-identified data.

## PHI and audit accuracy

Smart Redaction is a proposed service choice, not proof that the resulting projection meets the policy. Before production use, evaluate it on a policy-owner-approved labeled corpus, including patient identifiers, clinician/staff callers, analyst identity, caller-name correlation, metadata, and cases where patient identifiers occur near workforce names. Measure the required recall and workforce-name preservation with targets approved by the policy owner; do not invent thresholds.

Preserve analyst name, call date/time, and relevant Genesys metadata when authorized. Preserve caller names only when the role-aware policy supports the identity as workforce and nearby context does not indicate a patient. Otherwise redact or require review. Keep policy version, validation status, and counts/evidence needed for auditability without retaining unnecessary source text.

## MatchaOS API boundary

The user selected MatchaOS as the preferred API host for knowledge lookup and audit execution. **Documented from the supplied OpenAPI:** `POST /v1/completions` accepts a `mission_id` and `input`; folder/file, flow-run, and model routes are also listed. The supplied contract does not expose a dedicated KB lookup, audit-engine submission, or audit-result endpoint. Existing CEQ code has a MatchaOS Mission-completion client, but that is not proof of the required KB/audit Mission configuration or output schema.

Before production, confirm that the relevant MatchaOS Missions can provide cited KB results, accept the protected audit package, return the required findings/scoring/evidence, and support the needed authentication and payload sizes. Use the existing completion route only if those contracts pass tests. Build a small Azure-side adapter only if the MatchaOS platform owner confirms that the completion route cannot meet the requirement and approves the missing contract. Do not invent a new endpoint or silently fall back to another system.

## Evidence and open decisions

| Item | Evidence/status |
|---|---|
| Target use of Genesys, Azure Speech, PHI protection, ServiceNow mailbox reports, MatchaOS APIs, SharePoint, email, and Power BI | **Proposed**, based on the user-selected target brief |
| 3,000–4,000 calls/day and 10–15 minute average duration | **Documented as user requirement; capacity not yet tested** |
| MatchaOS required KB/audit operations and authentication | **Unknown** until API contract and runtime validation |
| Smart Redaction accuracy and workforce-name preservation | **Unknown** until evaluation and policy-owner approval |
| Mailbox connector, SharePoint schema/access model, and email identity lookup | **Unknown** |
| Retention, latency/SLO, PHI thresholds, RTO/RPO, and cost targets | **Unknown**; obtain owner decisions before implementation |
| Healthcare/security compliance and service eligibility | **Unknown** until formal organizational review; this design is not a compliance attestation |
| Azure subscription access in the current environment | **Observed:** Azure CLI is installed but not signed in; the Azure subscription-list tool returned no subscriptions. Cloud resource validation and deployment are blocked until an authorized subscription is available. |

## Delivery gates

1. Establish a clean repository baseline and module KEEP/ADAPT/REWRITE/RETIRE inventory.
2. Verify API contracts, security assumptions, workload limits, retention, and recovery decisions.
3. Implement each processing boundary with focused tests and privacy-safe telemetry.
4. Run shadow/parity and failure-mode tests before any behavior cutover.
5. Retire active legacy components only after their replacements pass parity/shadow gates and owners approve retirement.
