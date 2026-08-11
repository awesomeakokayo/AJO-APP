#!/bin/sh
set -e

if [ -z "$SKIP_MIGRATIONS" ]; then
    echo "Running database migrations (alembic upgrade head)..."
    alembic upgrade head
else
    echo "SKIP_MIGRATIONS set; skipping alembic upgrade"
fi

echo "Starting application: $*"
exec "$@"
