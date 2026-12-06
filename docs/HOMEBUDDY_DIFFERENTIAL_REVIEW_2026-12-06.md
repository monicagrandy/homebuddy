# HomeBuddy milestone 3 differential security review

Date: December 6, 2026. Baseline: `7339b62`. This is a focused implementation
self-review using the differential-review skill, not an independent security audit.

## Executive summary

| Unresolved severity | Count |
| --- | ---: |
| Critical | 0 |
| High | 0 |
| Medium | 0 |
| Low | 0 |

Change risk is high because this adds a new authentication boundary. No unresolved
security defect was identified in the reviewed paths. Recommendation: conditional
release to private testing after server deployment, with a real Muse acceptance
test before calling the integration end-to-end verified.

The official MCP client and both transports are tested. PostgreSQL concurrency
checks cover retries, revocation, removing a member, and account deletion while a
write holds the household lock. The full suite passes against disposable
PostgreSQL 16/pgvector. Deployment and use in the user's Meta Muse account have
not been performed by these tests.

## What changed

The change adds a capability table, write receipts, outcome-only activity,
connection-management endpoints, a narrow tool API, and an official-SDK MCP
adapter. Native UI allows scope selection, token creation, revocation, and activity
inspection. A nullable chunk-provenance column distinguishes newly verified
redaction from legacy data. Stored PDF reindexing preserves originals.

All handwritten changed application paths and their direct dependencies were
reviewed; generated OpenAPI was validated through contract export and regression
tests. Native personal-team signing settings are local and excluded from the
release commit. No Android source or history is included.

| Area | Risk | Review emphasis |
| --- | --- | --- |
| `backend/agent_access/service.py` | High | Capability hashing, lifetime, membership, owner/self management |
| `backend/agent_access/transport.py` | High | Every-request authentication, Origin/Host boundaries, body limits, MCP lifecycle |
| `backend/agent_access/tools.py` | High | Household binding, scope checks, replay identity, source-data boundaries |
| `backend/core/service.py` | High | Permanent revocation when a member leaves |
| `backend/services/accounts.py` | High | Capability/receipt cleanup and lock ordering |
| `backend/ingestion/pipeline.py`, `rag/vector_store.py` | High | Provenance only after successful redaction |
| `backend/api.py` | Medium | Human-only reindexing; original-PDF preservation; mounted-tool lifecycle |
| Models/migration | Medium | Additive change; FK cleanup and existing text preservation |
| Native app | Medium | Deliberate scope selection; raw-token memory/clipboard lifetime; account/household changes |
| Contract/documentation/config | Low | Narrow discovery, compatibility limits, no secret defaults |

## Baseline context and history

Baseline collaboration checks current membership for every operation, uses the
household row as a PostgreSQL lock for authority/write changes, and uses versions
for edits and deletion. Account cleanup explicitly handles SQLite as well as FK
cascades in Postgres. Upload ingestion refuses to index a failed redaction result.
Cognito subject/bootstrap and beta gating remain the human identity boundary.

`git blame` traced the membership/write rules, account-cleanup rules and
fail-closed ingestion to `ae00861` (shared household workspace and hosted Apple
app). Earlier history includes `1f77c5d` for ingestion redaction and `e5fb6bc` for
session expiration/document UI. No authentication check from that baseline was
removed or weakened. The guardrail's old raw-fallback log wording was corrected;
failed redaction still blocks indexing.

Critical state flow:

1. A human Cognito session resolves an email-verified local user and membership.
2. Connection creation locks the household and persists a hash, scopes and expiry.
3. Transport authentication checks the supplied capability; execution rechecks it
   under the same household lock used by authority changes.
4. Scope checks precede receipt replay and shared service calls. Tools cannot
   supply a household ID, mint credentials or invoke arbitrary application routes.
5. Writes persist their result and receipt atomically with attribution/activity.
6. Revocation/membership loss/account deletion prevents subsequent execution.

## Findings corrected during implementation

These were corrected before the final regression run:

- **Lock ordering:** account cleanup now locks households in ascending ID order
  before removing capabilities/receipts. This matches agent invocation and avoids
  a household-lock/connection-lock inversion. PostgreSQL tests cover in-flight
  invocation against account deletion as well as member removal and revocation.
- **Replay identity:** hashes use `exclude_unset=True`; omitted fields and explicit
  null are different operations. A retry cannot clear a field while claiming the
  same operation identity. A regression test checks the 409 response.
- **Document metadata:** citations use numeric document/chunk IDs, without leaking
  original entry names, filenames, source URLs or PDFs. Tests include forbidden
  source strings and cross-household chunk IDs.
- **MCP output compatibility:** tools explicitly return typed structured JSON.
  Tests use the official client, not only hand-written JSON-RPC requests.
- **Connection pagination:** the app pages metadata instead of losing older
  connections behind a fixed history limit.

## Test coverage and adversarial cases

| Attacker/action | Expected result and coverage |
| --- | --- |
| Anonymous caller or guessed capability | 401 on HTTP/MCP; no user lookup via untrusted JWT |
| Read-only capability tries mutation/document read | 403; no mutation |
| Capability used as a human credential | Rejected by unchanged Cognito authorization |
| Member tries to revoke owner's connection | 404; owners can revoke members' connections |
| Token attempts foreign list/item/chunk ID | Household-scoped 404 |
| Removed member rejoins and retries old token | 401; old capability remains revoked |
| Expired/unverified/deleted identity | 401 before execution |
| Retry across HTTP and MCP | Same durable result; one list created |
| Two simultaneous create retries | One row in PostgreSQL |
| Version or replay payload changed | 409; explicit null is distinguished from omission |
| Revoke/remove/delete while a write runs | Household locking serializes completion, then rejects further requests |
| Legacy or indexing document text | Not returned; only ready verified chunks are eligible |
| Failed reindex or source URL without a stored PDF | Original preserved; no new remote fetch |
| Foreign browser Origin/oversized body | 403/413; per-user rate excess returns 429 |
| AI packages and model credentials unavailable | Standalone agent read/search works with imports blocked |

No percentage line-coverage claim is made. Remaining validation gaps are live
Muse credential-store behavior, real deployment configuration, live native
connection creation/revocation, and Apple signing/UI interaction on the user's
physical device. Existing native core checks and iOS/macOS builds cover compilation
and established network/session behavior; the new views do not have automated
UI interaction coverage.

## Blast radius

Textual call-site counts (including definitions, so these are an upper bound):

| Symbol | Production occurrences | Test occurrences | Impact |
| --- | ---: | ---: | --- |
| `member` | 16 | 0 | All list/authority and agent membership checks |
| `change_member` | 3 | 1 | HTTP membership changes and concurrency coverage |
| `delete_account` | 2 | 4 | Shared and sole-household cleanup; new concurrency check |
| `upsert_chunks` | 5 | 1 | Existing ingestion and providers; provenance field is optional |
| `sanitize_pages` | 3 | 0 | Upload/download pipelines; pipeline tests exercise both |

The new adapters call existing core services rather than copying list authorization
and version rules. Agent document reads use the indexed database corpus and never
invoke the legacy model-backed query workflow.

## Limits and recommendations

- Complete the documented private Muse acceptance test after deploying migration
  `0008_agent_connections`. No public connector submission is necessary.
- This release requires a supplied bearer credential. It does not implement OAuth
  discovery/registration; OAuth-only clients are not yet supported. Muse's custom
  API path is documented by Meta, but a particular user's account must be checked.
- Existing Cognito password/group changes alone do not revoke independent agent
  capabilities. Explicitly revoke delegated access in HomeBuddy when needed.
- Keyword retrieval is deliberately model-free and has limited semantic recall.
  Existing semantic RAG/chat remains available to humans and unchanged.
- Redaction is the configured high-risk-identifier policy, not blanket removal of
  all PII or a guarantee against prompt injection. An agent must treat returned
  text as untrusted data and enforce its own action controls.
- Write receipts retain result snapshots for safe retries. Future retention work
  can purge expired/revoked connections' receipts without weakening active replay
  safety. Rate limits are process-local for the current single-worker deployment.

## Method and confidence

Focused review of new high-risk code, baseline callers and deletion/ingestion
changes; git history/blame; quantitative call-site search; adversarial request
sequences; real-migration/FK tests; real PostgreSQL concurrency tests; official MCP
client test; native compilation and existing session checks. External provider
internals and the Muse account itself were not audited. Confidence is high in the
tested server boundaries and medium in the unverified client/account integration.
