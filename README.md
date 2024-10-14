# DocPulse

DocPulse is a multi-tenant document intelligence platform for turning PDFs and images into validated, searchable data. Teams define extraction schemas, upload document batches directly to S3-compatible storage, review uncertain fields, and export verified results as CSV or JSON.

The local demo uses a mock extraction provider, 30 synthetic PDFs, PostgreSQL, Redis, and MinIO. The mock returns plausible schema-shaped values without reading document content. No real customer documents or paid API credentials are needed.

![DocPulse review interface](docs/review-interface.png)

## What is implemented

- Email/password authentication, JWT access tokens, rotating refresh tokens, lockout protection, and server-side RBAC
- Organization-scoped schemas, documents, extractions, exports, analytics, team members, and API keys
- Schema builder for text, number, currency, date, boolean, and nested array fields
- Direct browser-to-S3/MinIO presigned uploads, up to 50 files per batch and 20 MB per file
- Celery extraction worker with PDF/image preparation, retries, status transitions, and token tracking
- Replaceable mock and Anthropic vision providers
- Decimal currency normalization, ISO date normalization, required-field validation, and confidence routing
- PDF/image review interface, editable fields, separate correction audit data, and idempotent review completion
- Review queue, document filtering, CSV/JSON export, dashboard, analytics, team management, notifications, and schema-scoped API keys
- Synthetic seed data: 15 invoices, 10 contracts, and 5 receipts

## Architecture

```text
Next.js web (:3009)
  ├── Cookie-authenticated dashboard requests ┐
  └── presigned PUT ───────────────▶ MinIO/S3 (:9009)
                                             │
                                             ▼
FastAPI (:8009) ──▶ PostgreSQL (:5409)   Celery worker
      │                    ▲                  │
      └── enqueue ─▶ Redis (:6309) ──────────┘
                                             │
                                  Mock provider or Claude vision
```

The API enforces tenant scope at every query boundary. Files follow the key format `{organization_id}/{schema_id}/{document_id}/{filename}`. The frontend never proxies document bodies through FastAPI.

## Quick start

Requirements: Docker, Node.js 20+, Python 3.12+, and Poppler (`brew install poppler` on macOS or `apt-get install poppler-utils` on Debian/Ubuntu).

```bash
./setup.sh
./start.sh
```

Open <http://localhost:3009>.

Demo accounts:

- `admin@docpulse.dev` / `Demo1234!`
- `operator@docpulse.dev` / `Demo1234!`

## Connect real services

Local development defaults to `AI_PROVIDER=mock`, which produces synthetic values without reading the document. To extract actual document content, create an [Anthropic API key](https://platform.claude.com/docs/en/get-api-key) and set these values in the ignored root `.env`:

```dotenv
AI_PROVIDER=anthropic
ANTHROPIC_API_KEY=your-key
CLAUDE_MODEL=claude-opus-5-5
```

Check the [current model list](https://platform.claude.com/docs/en/models/overview) and choose a model available to your account. Restart the API and Celery worker, upload a **new** document, and inspect its extracted fields; seeded documents remain synthetic demo results. DocPulse sends rendered page images and the schema, never the filename or user identity. Each response is parsed, type-coerced, validated, and stored with per-field confidence metadata. Multi-page scalar conflicts prefer later pages; arrays are concatenated. API usage may incur charges.

MinIO is included for local storage. For real S3, [create a bucket](https://docs.aws.amazon.com/en_en/AmazonS3/latest/userguide/create-bucket-overview.html), set `AWS_REGION` and `S3_BUCKET`, and give the server's AWS identity the object permissions it needs for upload, download, deletion, and bucket inspection. Set `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` if you use static credentials, or leave them blank for an AWS role/standard credential chain. Clear `S3_ENDPOINT_URL` and `S3_PUBLIC_ENDPOINT_URL` to use AWS S3. Because the browser uploads directly and previews PDFs through presigned URLs, [configure bucket CORS](https://docs.aws.amazon.com/AmazonS3/latest/userguide/cors.html) for the actual web origin and `PUT`/`GET` requests with `Content-Type`. Restart the API and worker after changing storage settings.

Email defaults to `EMAIL_PROVIDER=console`. To send mail, set `EMAIL_PROVIDER=smtp`, `EMAIL_FROM`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, and `SMTP_PASSWORD` using your mail provider's values. SMTP delivery has not been tested against a real provider. This project has no GitHub App or GitHub OAuth integration; GitHub is only relevant if you publish the repository or run its CI workflow there.

For a public deployment, replace `JWT_SECRET`, set HTTPS `APP_URL` and `COOKIE_SECURE=true`, and provide production `DATABASE_URL`, `REDIS_URL`, `CELERY_BROKER_URL`, and `API_PROXY_TARGET`. Keep keys in environment or a secret store, never in the repository. The localhost URLs in this README are local development links, not hosted sites.

Token counts are stored for cost analysis. Actual cost depends on the selected model, page resolution, image dimensions, number of pages, and current provider pricing; consult Anthropic pricing before enabling production traffic.

Documents may contain PII or financial data. Review provider retention/privacy terms, use least-privilege storage credentials, and establish a retention policy before production use.

## API upload flow

1. `POST /api/v1/documents/presign` with a schema ID and file metadata.
2. `PUT` each file directly to the returned `upload_url` using the returned headers.
3. `POST /api/v1/documents/confirm` with the signed `upload_tokens`.
4. Poll `GET /api/v1/documents/batch/{batch_id}` or a document resource.

Interactive API documentation is available at <http://localhost:8009/api/docs>.
For automated clients, create an API key in **Settings → API keys** and send it as `X-API-Key` on presign, confirm, document, batch-status, and extraction-read requests. A schema-scoped key can access only documents in its schema. Other operations require a signed-in user.

## Verification

```bash
cd apps/api
.venv/bin/ruff format --check .
.venv/bin/ruff check .
.venv/bin/mypy .
.venv/bin/pytest -q tests/unit
.venv/bin/pytest -q tests/integration

cd ../web
npm run lint
npm run typecheck
npm run build
npm run test:e2e
```

Integration tests require a separate PostgreSQL database whose name ends in `_test`, such as `docpulse_test`. Set `DATABASE_URL` to that database and `ENVIRONMENT=test` before running them. Browser tests require the running stack, seeded demo data, and Chrome/Chromium (`npx playwright install chromium` if needed). CI runs API unit/integration checks and web lint, typecheck, and build; the browser flow is verified locally.

## Engineering decisions

- `Decimal` is used for currency before JSON serialization to prevent binary floating-point drift.
- Confidence values are routing signals, not calibrated probabilities. Required null values or confidence below `CONFIDENCE_THRESHOLD` enter human review.
- Signed upload tokens bind document, tenant, storage key, and filename between presign and confirmation.
- External storage, email, job, and AI behavior is isolated behind service/provider boundaries.
- The local mock provider and synthetic PDFs keep the complete demo repeatable without leaking data or incurring model cost.

The Anthropic adapter is implemented but requires a valid API key and has not been verified against the live provider in this local setup. The local mock demonstrates the application workflow, not extraction accuracy.

See [the implementation plan](docs/IMPLEMENTATION_PLAN.md) for traceability and ports.
