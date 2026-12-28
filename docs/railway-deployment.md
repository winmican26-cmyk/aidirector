# Railway deployment checklist

This document describes the service configuration without containing credentials.
Create one Railway project, then add three services from the repository root:
Web, API, and Worker. The Railway configuration files previously referenced
here are not present; set the Dockerfile paths and commands in each Railway
service's Settings, or add current `railway.toml` files later.

## Services

| Service | Source/configuration | Build | Start | Readiness |
|---|---|---|---|---|
| Web | Root directory `/`; Dockerfile `apps/web/Dockerfile` | Docker build; pass Firebase and API `NEXT_PUBLIC_*` variables at build time | Dockerfile default (`node server.js`) | `GET /` |
| API | Root directory `/`; Dockerfile `apps/api/Dockerfile` | Docker build | Dockerfile default (uses Railway `$PORT`) | `GET /health` |
| Worker | Root directory `/`; Dockerfile `apps/api/Dockerfile` | Docker build | `/app/start-worker.sh` | Worker logs and Redis connectivity |

Set `RUN_MIGRATIONS=true` on the API service only. Its Docker entrypoint runs
`alembic upgrade head` before starting the API. Leave it unset on the Worker so
the two services do not race to migrate.

Do not assume the database is migrated. The API entrypoint runs Alembic before
starting the server whenever `RUN_MIGRATIONS=true`; check the API deploy logs
for `migrations complete` before judging its health check. Alembic only applies
pending revisions on later restarts.

The API and Worker must share the same Railway `DATABASE_URL` and `REDIS_URL`.
The worker uses Linux RQ; the Windows `SimpleWorker` workaround is not used.
Use Railway's variable-reference picker so the values resolve to the attached
services instead of typing either database URL manually:

```text
DATABASE_URL=${{Postgres.DATABASE_URL}}
REDIS_URL=${{Redis.REDIS_URL}}
```

`REDIS_URL` must resolve to a complete URL beginning with `redis://` or
`rediss://`. The last Worker crash showed that it received a value without a
Redis URL scheme.

## Variables

Set these in Railway service variables. Railway passes declared Dockerfile
`ARG` values into the image build, which is required for the web app's
`NEXT_PUBLIC_*` values to be included in the Next.js bundle. Never commit
credential values.

### PUBLIC

| Variable | Required | Used by |
|---|---|---|
| `NEXT_PUBLIC_FIREBASE_API_KEY` | Yes | Firebase web SDK |
| `NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN` | Yes | Firebase web SDK |
| `NEXT_PUBLIC_FIREBASE_PROJECT_ID` | Yes | Firebase web SDK |
| `NEXT_PUBLIC_FIREBASE_APP_ID` | Yes | Firebase web SDK |
| `NEXT_PUBLIC_API_URL` | Yes | Web API client; deployed API URL |
| `NEXT_PUBLIC_SENTRY_DSN` | Optional | Web error reporting |

### DATABASE and REDIS

| Variable | Required | Used by |
|---|---|---|
| `DATABASE_URL` | Yes | API, Worker, Alembic |
| `REDIS_URL` | Yes | API queue producer, Worker consumer |

### FIREBASE AUTHENTICATION

| Variable | Required | Used by |
|---|---|---|
| `FIREBASE_PROJECT_ID` | Yes | API Firebase ID-token verification |

Use the Firebase project ID from Firebase Project settings. It must match
`NEXT_PUBLIC_FIREBASE_PROJECT_ID` on Web. For `ALLOWED_ORIGINS`, use a JSON
array such as `["https://web-production-xxxx.up.railway.app"]`. The API also
accepts comma-separated origins, but JSON is clearer. Do not include the API
URL there; CORS origins are browser page origins, usually just the Web domain.

### R2

| Variable | Required | Used by |
|---|---|---|
| `R2_ACCOUNT_ID` | Yes | API R2 endpoint |
| `R2_ACCESS_KEY_ID` | Yes | API presigning/storage |
| `R2_SECRET_ACCESS_KEY` | Yes | API presigning/storage |
| `R2_BUCKET` | Yes | API presigning/storage |
| `R2_PUBLIC_BASE_URL` | Optional | Public media URLs |

### AI and processing

| Variable | Required | Used by |
|---|---|---|
| `ANTHROPIC_API_KEY` | Required for enabled LLM enrichment | Worker/AI adapter |
| `DEEPGRAM_API_KEY` | Optional, required for transcription | Worker |
| `MODAL_TOKEN_ID` | Required if Modal workers are enabled | Modal deployment |
| `MODAL_TOKEN_SECRET` | Required if Modal workers are enabled | Modal deployment |
| `FFMPEG_DRAWTEXT_FONT` | Optional | API/Worker rendering; Docker supplies a default |

### STRIPE

`STRIPE_SECRET_KEY`, `STRIPE_PUBLISHABLE_KEY`, `STRIPE_WEBHOOK_SECRET`,
`STRIPE_METER_ASR_MINUTES`, `STRIPE_METER_GPU_SECONDS`,
`STRIPE_METER_EXPORT_COUNT`, `STRIPE_PRICE_PRO`, and `STRIPE_PRICE_STUDIO`.
Required according to the enabled billing/metering paths; optional for a
non-billing staging deployment.

### APPLICATION and OBSERVABILITY

| Variable | Required | Used by |
|---|---|---|
| `ENV=production` | Yes | API production behavior |
| `ALLOWED_ORIGINS` | Yes | API CORS; JSON array containing the Railway Web origin |
| `APP_BASE_URL` | Yes | API links and redirects; Railway Web origin |
| `PROVENANCE_SIGNING_KEY_B64` | Required for signed artifacts | API/Worker provenance |
| `PROVENANCE_KEY_ID` | Optional | Provenance key label |
| `SENTRY_DSN` | Optional | API error reporting |
| `LOGFIRE_TOKEN` | Optional | API structured logging |

## Firebase Authentication and R2 operator actions

After Railway assigns the Web and API domains:

1. Enable Google sign-in in Firebase Authentication.
2. Add the exact Railway Web hostname (without `https://` or a path) to Firebase Authentication's authorized domains.
3. Set the four Firebase `NEXT_PUBLIC_*` values on Web. Set `FIREBASE_PROJECT_ID` on API and Worker.
4. Set API `ALLOWED_ORIGINS` to a JSON array with the Web origin and `APP_BASE_URL` to that same Web origin.
5. Set Web `NEXT_PUBLIC_API_URL` to the API's HTTPS public URL.
6. Configure R2 bucket CORS with the exact Railway Web origin in `AllowedOrigins`,
   methods `PUT`, `GET`, and `HEAD`, and `Content-Type` in `AllowedHeaders`.
   Expose `ETag`, `Content-Length`, and `Content-Type` for browser upload and
   preview/download requests.

The worker and API both require `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`,
`R2_SECRET_ACCESS_KEY`, and `R2_BUCKET`. `R2_PUBLIC_BASE_URL` is optional; when
unset, the API issues time-limited signed preview/download URLs. The Worker
must share `DATABASE_URL` and `REDIS_URL` with the API.

## E2E

The existing `e2e/football-real.spec.ts` remains unchanged. Select the target with:

```text
E2E_BASE_URL=https://<railway-web-domain>
E2E_AUTH_STATE=<legitimate external storage-state path>
E2E_FOOTBALL_MEDIA=<authorized local media path>
```

Do not store authentication state or media in the repository.
