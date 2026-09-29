#!/usr/bin/env bash
# ── chaos.sh — local chaos engineering for the docker-compose stack ─────────
#
# Injects real failures into the LOCAL docker-compose stack (docker-compose.yml
# at repo root: services `api`, `worker`, `postgres`, `redis`) and polls the
# API's health endpoints to judge whether it degraded gracefully or hard-crashed.
#
# "Graceful" here is not an invented contract — it's exactly what
# apps/api/src/api/routers/health.py and apps/api/src/api/services/queue.py
# already implement:
#   - health.py's `/health*` endpoints ALWAYS return HTTP 200, even when a
#     dependency is down (docstring: "so load balancers don't drop traffic").
#     The body's "status" field flips to "degraded" instead.
#   - queue.py's `queue_for()` falls back to an in-process InMemoryQueue when
#     Redis is unreachable, so enqueue() never raises.
# So: HTTP 200 (any body) during an outage = graceful. Connection refused,
# timeout, or 5xx = hard crash = FAIL.
#
# Usage:
#   scripts/chaos.sh kill-worker
#   scripts/chaos.sh pause-redis [seconds]      (default 15)
#   scripts/chaos.sh pause-postgres [seconds]   (default 15)
#   scripts/chaos.sh restart-api
#   scripts/chaos.sh run-all
#   scripts/chaos.sh --help
#
# Env vars:
#   COMPOSE_FILE   path to docker-compose.yml (default: repo root's)
#   API_BASE       API base URL (default: http://localhost:8000)
#   RECOVERY_TIMEOUT  seconds to wait for recovery after restoring a
#                     dependency (default 60 — see docs/BUILD_PLAN_80_to_100.md §S8-1)

set -uo pipefail
# NOTE: deliberately not `-e` — a single failed docker/curl call mid-scenario
# should not abort the script before it prints a verdict.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="${COMPOSE_FILE:-$REPO_ROOT/docker-compose.yml}"
API_BASE="${API_BASE:-http://localhost:8000}"
POLL_INTERVAL="${POLL_INTERVAL:-2}"
RECOVERY_TIMEOUT="${RECOVERY_TIMEOUT:-60}"
STAYS_ALIVE_WINDOW="${STAYS_ALIVE_WINDOW:-20}"

# ── docker compose v2 vs v1 ──────────────────────────────────────────────
if docker compose version >/dev/null 2>&1; then
  DC=(docker compose -f "$COMPOSE_FILE")
elif command -v docker-compose >/dev/null 2>&1; then
  DC=(docker-compose -f "$COMPOSE_FILE")
else
  echo "ERROR: neither 'docker compose' (v2) nor 'docker-compose' (v1) found on PATH." >&2
  exit 1
fi

if ! command -v curl >/dev/null 2>&1; then
  echo "ERROR: curl is required and was not found on PATH." >&2
  exit 1
fi

# ── HTTP helpers ─────────────────────────────────────────────────────────

http_code() {
  curl -s -o /dev/null -w '%{http_code}' --max-time 3 "$1" 2>/dev/null || echo "000"
}

json_field() {
  # $1 = url, $2 = top-level JSON key (e.g. "status")
  curl -s --max-time 3 "$1" 2>/dev/null \
    | python -c "import sys,json; d=json.load(sys.stdin); print(d.get('$2','?'))" 2>/dev/null \
    || echo "?"
}

# Polls $1 every POLL_INTERVAL for $2 seconds; FAILS (returns 1) if ANY
# poll doesn't get HTTP 200. Use when nothing should ever go down.
assert_stays_alive() {
  local url="$1" duration="$2"
  local elapsed=0 all_ok=1 code
  while [ "$elapsed" -lt "$duration" ]; do
    code=$(http_code "$url")
    if [ "$code" = "200" ]; then
      echo "    [${elapsed}s] $url -> HTTP $code"
    else
      echo "    [${elapsed}s] $url -> HTTP ${code:-000} (DOWN)"
      all_ok=0
    fi
    sleep "$POLL_INTERVAL"
    elapsed=$((elapsed + POLL_INTERVAL))
  done
  [ "$all_ok" -eq 1 ]
}

# Polls $1 every POLL_INTERVAL for up to $2 seconds; PASSES (returns 0) as
# soon as HTTP 200 is seen. Use when waiting for recovery.
wait_until_alive() {
  local url="$1" timeout="$2"
  local elapsed=0 code
  while [ "$elapsed" -lt "$timeout" ]; do
    code=$(http_code "$url")
    if [ "$code" = "200" ]; then
      echo "    [${elapsed}s] $url -> HTTP $code (recovered)"
      return 0
    fi
    echo "    [${elapsed}s] $url -> HTTP ${code:-000} (waiting)"
    sleep "$POLL_INTERVAL"
    elapsed=$((elapsed + POLL_INTERVAL))
  done
  return 1
}

# ── Chaos actions ────────────────────────────────────────────────────────

cmd_kill_worker() {
  echo "=== chaos: kill-worker ==="
  echo "-> docker compose kill worker"
  "${DC[@]}" kill worker
  echo "-> API has no runtime dependency on the worker process (jobs just sit"
  echo "   queued in Redis until a worker drains them), so the pass criterion"
  echo "   is simply: every health endpoint keeps responding HTTP 200 for ${STAYS_ALIVE_WINDOW}s."
  local ok=1
  for path in /health /health/db /health/queue; do
    assert_stays_alive "$API_BASE$path" "$STAYS_ALIVE_WINDOW" || ok=0
  done
  echo "-> restoring: docker compose up -d worker"
  "${DC[@]}" up -d worker
  if [ "$ok" -eq 1 ]; then
    echo "VERDICT: PASS -- API stayed fully healthy with the worker killed."
  else
    echo "VERDICT: FAIL -- a health endpoint stopped responding while the worker was down."
  fi
}

cmd_pause_redis() {
  local seconds="${1:-15}"
  echo "=== chaos: pause-redis (${seconds}s) ==="
  echo "-> docker compose pause redis"
  "${DC[@]}" pause redis
  echo "-> while paused, checking /health stays reachable (queue.py's InMemoryQueue"
  echo "   fallback + health.py's always-200 contract means this should degrade, not crash)"
  local alive=1
  assert_stays_alive "$API_BASE/health" "$seconds" || alive=0
  local queue_status
  queue_status=$(json_field "$API_BASE/health/queue" "status")
  echo "    /health/queue status field = '$queue_status' (expect 'degraded' while Redis is paused)"

  echo "-> docker compose unpause redis"
  "${DC[@]}" unpause redis
  echo "-> waiting up to ${RECOVERY_TIMEOUT}s for /health/queue to report status=ok again"
  local recovered=0 elapsed=0
  while [ "$elapsed" -lt "$RECOVERY_TIMEOUT" ]; do
    queue_status=$(json_field "$API_BASE/health/queue" "status")
    echo "    [${elapsed}s] /health/queue status = '$queue_status'"
    if [ "$queue_status" = "ok" ]; then
      recovered=1
      break
    fi
    sleep "$POLL_INTERVAL"
    elapsed=$((elapsed + POLL_INTERVAL))
  done

  if [ "$alive" -eq 1 ] && [ "$recovered" -eq 1 ]; then
    echo "VERDICT: PASS -- API stayed up (HTTP 200) throughout the Redis outage and recovered to status=ok within ${RECOVERY_TIMEOUT}s."
  elif [ "$alive" -eq 1 ]; then
    echo "VERDICT: DEGRADED -- API stayed up during the outage but /health/queue did not report recovery within ${RECOVERY_TIMEOUT}s."
  else
    echo "VERDICT: FAIL -- /health stopped responding with HTTP 200 while Redis was paused."
  fi
}

cmd_pause_postgres() {
  local seconds="${1:-15}"
  echo "=== chaos: pause-postgres (${seconds}s) ==="
  echo "-> docker compose pause postgres"
  "${DC[@]}" pause postgres
  echo "-> while paused, checking /health stays reachable (health.py's _check_db()"
  echo "   catches the connection error and reports status=degraded, HTTP still 200)"
  local alive=1
  assert_stays_alive "$API_BASE/health" "$seconds" || alive=0
  local db_status
  db_status=$(json_field "$API_BASE/health/db" "status")
  echo "    /health/db status field = '$db_status' (expect 'degraded' while Postgres is paused)"

  echo "-> docker compose unpause postgres"
  "${DC[@]}" unpause postgres
  echo "-> waiting up to ${RECOVERY_TIMEOUT}s for /health/db to report status=ok again"
  local recovered=0 elapsed=0
  while [ "$elapsed" -lt "$RECOVERY_TIMEOUT" ]; do
    db_status=$(json_field "$API_BASE/health/db" "status")
    echo "    [${elapsed}s] /health/db status = '$db_status'"
    if [ "$db_status" = "ok" ]; then
      recovered=1
      break
    fi
    sleep "$POLL_INTERVAL"
    elapsed=$((elapsed + POLL_INTERVAL))
  done

  if [ "$alive" -eq 1 ] && [ "$recovered" -eq 1 ]; then
    echo "VERDICT: PASS -- API stayed up (HTTP 200) throughout the Postgres outage and recovered to status=ok within ${RECOVERY_TIMEOUT}s."
  elif [ "$alive" -eq 1 ]; then
    echo "VERDICT: DEGRADED -- API stayed up during the outage but /health/db did not report recovery within ${RECOVERY_TIMEOUT}s."
  else
    echo "VERDICT: FAIL -- /health stopped responding with HTTP 200 while Postgres was paused."
  fi
}

cmd_restart_api() {
  echo "=== chaos: restart-api ==="
  echo "-> docker compose restart api"
  "${DC[@]}" restart api
  echo "-> waiting up to ${RECOVERY_TIMEOUT}s for /health to return HTTP 200"
  if wait_until_alive "$API_BASE/health" "$RECOVERY_TIMEOUT"; then
    echo "VERDICT: PASS -- API recovered within ${RECOVERY_TIMEOUT}s of restart."
  else
    echo "VERDICT: FAIL -- API did not respond with HTTP 200 within ${RECOVERY_TIMEOUT}s of restart."
  fi
}

cmd_run_all() {
  echo "############################################################"
  echo "# chaos.sh run-all -- full local chaos suite"
  echo "############################################################"
  cmd_kill_worker
  echo
  echo "--- recovery pause (10s) before next action ---"
  sleep 10
  cmd_pause_redis 15
  echo
  echo "--- recovery pause (10s) before next action ---"
  sleep 10
  cmd_pause_postgres 15
  echo
  echo "--- recovery pause (10s) before next action ---"
  sleep 10
  cmd_restart_api
  echo
  echo "############################################################"
  echo "# run-all complete"
  echo "############################################################"
}

usage() {
  cat <<'EOF'
chaos.sh — local chaos engineering for the docker-compose stack

Usage:
  scripts/chaos.sh kill-worker
  scripts/chaos.sh pause-redis [seconds]       (default 15)
  scripts/chaos.sh pause-postgres [seconds]    (default 15)
  scripts/chaos.sh restart-api
  scripts/chaos.sh run-all
  scripts/chaos.sh --help

Env vars:
  COMPOSE_FILE       path to docker-compose.yml (default: repo root's)
  API_BASE           API base URL (default: http://localhost:8000)
  POLL_INTERVAL       seconds between health polls (default: 2)
  RECOVERY_TIMEOUT    seconds to wait for recovery after restoring a
                       dependency (default: 60)
  STAYS_ALIVE_WINDOW  seconds to watch health stay up during kill-worker
                       (default: 20)

Requires the local stack to already be running (`docker compose up -d`)
and the API reachable at API_BASE. Each command restores the dependency
it broke before printing its verdict, so the stack is left healthy
whether the scenario passed or failed.
EOF
}

case "${1:-}" in
  kill-worker) cmd_kill_worker ;;
  pause-redis) cmd_pause_redis "${2:-15}" ;;
  pause-postgres) cmd_pause_postgres "${2:-15}" ;;
  restart-api) cmd_restart_api ;;
  run-all) cmd_run_all ;;
  -h|--help|"") usage ;;
  *)
    echo "Unknown command: $1" >&2
    usage
    exit 1
    ;;
esac
