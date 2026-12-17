#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."

compose=(docker compose -f docker-compose.yml)

# An exported variable takes precedence over .env. Discard the container's
# database file path if it was accidentally exported as the host directory.
container_db_path=/data/mediahub.db
if [[ ! -d "$container_db_path" ]]; then
    if [[ ${MEDIAHUB_DB_DIR:-} == "$container_db_path" ]]; then
        unset MEDIAHUB_DB_DIR
    fi

    db_dir=$("${compose[@]}" config --environment | sed -n 's/^MEDIAHUB_DB_DIR=//p')
    if [[ "$db_dir" == "$container_db_path" ]]; then
        export MEDIAHUB_DB_DIR=./data
        printf 'Using ./data for the database mount. %s is the path inside the container.\n' "$container_db_path" >&2
    fi
fi

"${compose[@]}" up --build --wait --wait-timeout 60

binding=$("${compose[@]}" port mediahub 8000)
printf 'MediaHub is ready at http://localhost:%s\n' "${binding##*:}"
