#!/bin/sh
# Runs pending Alembic migrations (when RUN_MIGRATIONS=true) before handing
# off to the real CMD. Previously nothing ran migrations automatically —
# they had to be applied by hand before every deploy, or the app started
# against a stale schema.
#
# Only the `api` service sets RUN_MIGRATIONS=true (see docker-compose.yml /
# docker-compose.prod.yml) — the `worker` service shares this image but
# overrides CMD with `rq worker ...`, and should not race the API container
# to apply migrations. With the canary deploy pattern in scripts/deploy.sh
# (instance 1 goes healthy before instance 2 starts), by the time a second
# replica runs this, `alembic upgrade head` is already a safe no-op.
set -e

if [ "${RUN_MIGRATIONS:-false}" = "true" ]; then
    echo "docker-entrypoint: running alembic upgrade head..."
    alembic upgrade head
    echo "docker-entrypoint: migrations complete."
fi

exec "$@"
