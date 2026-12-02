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

The user selected MatchaOS as the preferred API host for knowledge lookup and audit execution. The supplied OpenAPI lists documented routes, but route presence alone does not establish that the required article, audit, or evidence contracts are available or operational. Confirm the exact API operations and live behavior before implementing clients. If an operation is missing, document the gap and propose the smallest suitable adapter/API for approval.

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

## Delivery gates

1. Establish a clean repository baseline and module KEEP/ADAPT/REWRITE/RETIRE inventory.
2. Verify API contracts, security assumptions, workload limits, retention, and recovery decisions.
3. Implement each processing boundary with focused tests and privacy-safe telemetry.
4. Run shadow/parity and failure-mode tests before any behavior cutover.
5. Retire active legacy components only after their replacements pass parity/shadow gates and owners approve retirement.
