#!/bin/sh
# Apply database migrations and seed reference data, then run the command
# (gunicorn by default). Set EVENT_CREATOR_MIGRATE=0 to skip the migration step.
set -eu

cd /app
if [ "${EVENT_CREATOR_MIGRATE:-1}" != "0" ]; then
    python populate_db.py
fi
exec "$@"
