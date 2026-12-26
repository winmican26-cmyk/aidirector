"""Locust load test for the AI Director API.

Locust is NOT a project dependency (it's a dev-only load testing tool) —
install it yourself before running this file:

    pip install locust

Run (from repo root, against a locally running `docker compose up` stack,
or apps/api's `uvicorn` dev server on :8000):

    locust -f scripts/load_test.py --host http://localhost:8000

Then open http://localhost:8089 to set concurrent users / spawn rate and
start the run, or run headless:

    locust -f scripts/load_test.py --host http://localhost:8000 \\
        --headless -u 50 -r 5 -t 2m --csv=scripts/.load_test_results

Suggested scenarios (from docs/BUILD_PLAN_80_to_100.md §S8-4):
  - API burst:            -u 100 -r 20 -t 1m   (100 req/s burst against /health)
  - Sustained light load: -u 20  -r 2  -t 10m   (background traffic)
  - Upload concurrency:   set LOAD_TEST_BEARER_TOKEN and run PresignedUploadUser
                           at -u 10 -r 10 -t 30s  (10 concurrent presign requests —
                           see the "Upload concurrency" note below for why this
                           only exercises presign, not the full PUT-to-R2 flow)

── Why most tasks here are unauthenticated ─────────────────────────────────
Every real endpoint under /api/v1/* (apps/api/src/api/routers/uploads.py,
jobs.py, ...) requires a Firebase ID token — apps/api/src/api/deps.py's
`require_claims()` rejects any request without a valid
`Authorization: Bearer <token>` that `api.auth.verify_firebase_token()` accepts
(RS256, verified against Google/Firebase's public keys). Locust cannot run the
Firebase sign-in flow, and minting a real, signed test ID token requires a
live Firebase client/project credential this script has no business embedding.

So: by default, load only hits the endpoints that need no auth at all
(/health, /health/db, /health/queue, /health/r2, /health/stripe — see
apps/api/src/api/routers/health.py). If you export a real bearer token —

    export LOAD_TEST_BEARER_TOKEN="eyJhbGciOi..."   # a real Firebase ID token
      # get one: sign in to the app in a browser against your Firebase
      # project, open devtools → Network / Application → copy the ID token
      # from an authenticated request (`Authorization: Bearer ...`) or
      # `user.getIdToken()`. NEVER use a production user's token here.

— PresignedUploadUser and JobsReaderUser activate and exercise
POST /api/v1/uploads/presign and GET /api/v1/jobs against a real tenant.
Without the token, those User classes are still loaded by Locust but every
task immediately no-ops (see `_skip_if_unauthenticated`), so `locust -f
scripts/load_test.py` never 401-floods the API by default.

We do NOT fake authentication, sign our own JWTs, or bypass
`verify_firebase_token()` — that would test a code path production traffic never
takes.
"""

from __future__ import annotations

import os
import random
import string
import uuid

from locust import HttpUser, between, constant, task

# ── Config ────────────────────────────────────────────────────────────────

# A real Firebase ID token. See the module docstring for how to get one.
# Left unset, every authenticated task below is skipped (not faked).
BEARER_TOKEN = os.environ.get("LOAD_TEST_BEARER_TOKEN", "")

_AUTH_HEADERS = {"Authorization": f"Bearer {BEARER_TOKEN}"} if BEARER_TOKEN else {}


def _skip_if_unauthenticated() -> bool:
    """Return True (meaning: skip this task) when no bearer token is set."""
    return not BEARER_TOKEN


def _random_filename() -> str:
    stem = "".join(random.choices(string.ascii_lowercase + string.digits, k=8))
    return f"loadtest_{stem}.mp4"


# ── Unauthenticated: /health* — cheap, high-weight, always run ─────────────


class HealthUser(HttpUser):
    """Hits the health endpoints defined in
    apps/api/src/api/routers/health.py. These never require auth and are
    the safest, cheapest surface to burst-test — real load balancers /
    uptime checks hit exactly these paths in production.
    """

    # No think-time between health pings; this class exists to generate
    # burst/sustained load against the cheapest possible endpoint.
    wait_time = constant(0)

    @task(10)
    def health(self) -> None:
        # Aggregate check — DB + queue + stripe + r2. Always returns HTTP
        # 200 by design (see health.py docstring), body carries "degraded".
        self.client.get("/health", name="/health")

    @task(3)
    def health_db(self) -> None:
        self.client.get("/health/db", name="/health/db")

    @task(3)
    def health_queue(self) -> None:
        self.client.get("/health/queue", name="/health/queue")

    @task(1)
    def health_r2(self) -> None:
        self.client.get("/health/r2", name="/health/r2")

    @task(1)
    def health_stripe(self) -> None:
        self.client.get("/health/stripe", name="/health/stripe")


# ── Authenticated: presign + jobs — only run with LOAD_TEST_BEARER_TOKEN ───


class PresignedUploadUser(HttpUser):
    """Exercises POST /api/v1/uploads/presign (apps/api/src/api/routers/
    uploads.py). Rate-limited server-side to 10/minute per bearer token
    (see @limiter.limit("10/minute") on the route) — keep concurrent users
    low or expect 429s, which is itself useful signal for capacity planning.

    This does NOT perform the actual PUT to R2 or call
    /uploads/{id}/complete — that would require a real video file and
    would pollute the target tenant's Upload rows / R2 bucket with
    load-test noise. Presign-only load still exercises DB writes
    (Upload row + UsageEvent), quota checks (check_match_quota), and R2
    presigned-URL generation — the expensive part of this endpoint.
    """

    wait_time = between(1, 3)

    @task
    def presign_upload(self) -> None:
        if _skip_if_unauthenticated():
            return
        payload = {
            "filename": _random_filename(),
            "content_type": "video/mp4",
            "size_bytes": random.randint(1_000_000, 50_000_000),  # 1-50 MB
            "sport": "football",
        }
        with self.client.post(
            "/api/v1/uploads/presign",
            json=payload,
            headers=_AUTH_HEADERS,
            name="/api/v1/uploads/presign",
            catch_response=True,
        ) as resp:
            if resp.status_code == 429:
                resp.success()  # rate limiting working as designed, not a failure
            elif resp.status_code == 402:
                resp.success()  # quota exhausted — also a valid, expected response
            elif resp.status_code >= 500:
                resp.failure(f"server error: {resp.status_code}")
            # else: default 2xx/4xx pass/fail handling applies


class JobsReaderUser(HttpUser):
    """Exercises GET /api/v1/jobs (apps/api/src/api/routers/jobs.py) — a
    read-only, DB-backed, tenant-scoped list query. Good for measuring
    read-path latency under load without mutating any state.
    """

    wait_time = between(1, 3)

    @task
    def list_jobs(self) -> None:
        if _skip_if_unauthenticated():
            return
        self.client.get(
            "/api/v1/jobs",
            headers=_AUTH_HEADERS,
            name="/api/v1/jobs [list]",
        )


# ── Suggested standalone invocation for each scenario ───────────────────────
#
# Only /health* load (no auth needed — this is the default, safe scenario):
#   locust -f scripts/load_test.py --host http://localhost:8000 \
#       --headless -u 100 -r 20 -t 1m HealthUser
#
# Full mix, including authenticated presign/jobs traffic:
#   export LOAD_TEST_BEARER_TOKEN="eyJ..."
#   locust -f scripts/load_test.py --host http://localhost:8000 \
#       --headless -u 30 -r 5 -t 2m
