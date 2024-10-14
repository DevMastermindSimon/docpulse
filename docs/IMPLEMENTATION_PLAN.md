# DocPulse — Implementation Plan

Source of truth: `portfolio-specs` spec `09-document-intelligence-extraction-platform.md`.

## Architecture

```
Browser (Next.js 15, :3009) ──/api/* rewrite──▶ FastAPI (:8009) ──▶ PostgreSQL 16 (:5409)
   │                                              │  enqueue           ▲
   │ presigned PUT / GET (direct)                 ▼                    │
   └────────────────────────────────▶ MinIO/S3 (:9009) ◀── Celery worker (Redis :6309 broker)
                                                                  │
                                                                  └──▶ AI provider (Claude vision | mock)
```

* **apps/api** — FastAPI + async SQLAlchemy 2 + Alembic + Pydantic v2. Flat packages, run from `apps/api`:
  `core/` (config, logging, security, deps, errors), `models/` (ORM `database.py`, API `schemas.py`),
  `routers/` (auth, team, schemas, documents, review, export, analytics, api_keys, notifications, health),
  `services/` (extraction, ai, pdf, storage, export, validation, audit, cache, email, notifications, jobs),
  `workers/` (Celery app + `extract_document` task), `alembic/`, `tests/`.
* **apps/web** — Next.js 15 App Router, TypeScript strict, Tailwind v4 tokens, TanStack Query, and
  `react-pdf` (dynamic import, no SSR). `/api/*` is rewritten to the API, so auth cookies are first-party.
* **Worker** — the Celery task is sync; it runs the async pipeline with `asyncio.run` on a NullPool engine.
* **Providers** behind small interfaces, selected by env: `AIProvider` (Anthropic / Mock), `StorageService`
  (S3/MinIO via boto3), `EmailProvider` (console / SMTP), `JobQueue` (Celery / in-memory fake for tests).

## Ports (assigned)

web 3009 · API 8009 · Postgres 5409 · Redis 6309 · MinIO 9009 (console 9019) · compose project `docpulse`.

## Key decisions

| Decision | Why |
|---|---|
| Claude model `claude-opus-5-5` (configurable `CLAUDE_MODEL`) instead of `claude-3-5-sonnet` | Spec model is retired; current vision-capable default per the Claude API reference. |
| JSON-only schema prompt plus validation/coercion | The installed SDK accepts effort configuration; Pydantic and field-specific coercion protect the storage boundary. |
| Configurable vision model (`CLAUDE_MODEL`) | Model availability changes; the provider is replaceable and the local demo defaults to a deterministic mock. |
| Per-page calls, bounded concurrency, scalar later-page precedence, **array fields concatenated** | Spec's later-page rule for scalars; line items spanning pages must not be dropped. |
| Currency requested from Claude as strings, stored as `Decimal` → JSON string | Avoids float rounding; `Decimal` arithmetic everywhere. |
| Signed upload tokens (JWT, 10 min) between presign and confirm | Server never trusts client-supplied `s3_key`; no orphan DB rows. |
| `upload_batches` table | Batch progress polling + exactly-once batch-complete email/in-app notification. |
| `refresh_tokens` table | Rotation with reuse detection (revokes the token family). |
| Extra columns: `extraction_schemas.max_pages/render_dpi`, `documents.batch_id`, `document_extractions.requires_review/model/input_tokens/output_tokens` | Spec asks for per-schema page limits / DPI, batch progress, success-rate analytics, token cost tracking. |
| Mock AI provider returns schema-shaped synthetic values without reading document content | Exercises the local upload → extract → review flow without an API key; extraction accuracy requires the real provider. |
| bitnamilegacy/minio image | Upstream `minio/minio` images are no longer pullable. |

## Requirement → implementation → verification

| Requirement | Implementation | Verification |
|---|---|---|
| Auth (JWT 15m/7d, rotation, lockout, cookies) | `routers/auth.py`, `core/security.py` | integration `test_auth.py` |
| Schema builder (text/number/currency/date/boolean/array) | `routers/schemas.py`, `components/schema-form.tsx` | API security integration coverage; frontend type/build checks |
| Presigned upload → confirm → job | `routers/documents.py`, `services/storage_service.py`, upload page | file-boundary integration tests; local MinIO seed verification |
| Extraction pipeline | `services/extraction_service.py`, `ai_service.py`, `pdf_service.py`, `validation_service.py` | `test_pdf_service.py`, `test_validation.py` |
| Review + corrections | `routers/review.py`, document detail page | integration auth/org checks; frontend type/build checks |
| Export CSV/JSON | `services/export_service.py`, `routers/export.py`, export page | `test_export.py` |
| Review queue, search, analytics, dashboard | review/documents/analytics routers and pages | frontend type/build checks; seeded API smoke data |
| API keys (schema-scoped) | `routers/api_keys.py`, `core/deps.py` | security integration tests |
| Org isolation | every query filters `organization_id` | `test_security.py` (cross-org 403) |
| Audit log | `services/audit_service.py` | integration assertions |
| Seed (30 docs, synthetic PDFs in MinIO) | `scripts/seed.py`, `devtools/synthetic_docs.py` | run against local stack |
| CI | `.github/workflows/ci.yml` | Configuration reviewed locally; not executed on GitHub |
