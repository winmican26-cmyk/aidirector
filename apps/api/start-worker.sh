#!/bin/sh
set -eu

: "${REDIS_URL:?REDIS_URL must be configured for the render worker}"
exec rq worker --url "$REDIS_URL" q:render-cpu q:cv q:llm q:export
