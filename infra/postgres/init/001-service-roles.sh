#!/bin/sh
set -eu

psql --set=ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-SQL
DO \$\$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'builder_service') THEN
    CREATE ROLE builder_service LOGIN PASSWORD '${BUILDER_DB_PASSWORD}';
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'runtime_service') THEN
    CREATE ROLE runtime_service LOGIN PASSWORD '${RUNTIME_DB_PASSWORD}';
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'worker_service') THEN
    CREATE ROLE worker_service LOGIN PASSWORD '${WORKER_DB_PASSWORD}';
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'task_service') THEN
    CREATE ROLE task_service LOGIN PASSWORD '${TASK_DB_PASSWORD}';
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'algorithm_service') THEN
    CREATE ROLE algorithm_service LOGIN PASSWORD '${ALGORITHM_DB_PASSWORD}';
  END IF;
END
\$\$;
SQL

PREFECT_DATABASE="${PREFECT_DB:-agent_factory_prefect}"
if ! psql --username "$POSTGRES_USER" --dbname postgres --tuples-only --no-align \
  --command "SELECT 1 FROM pg_database WHERE datname = '${PREFECT_DATABASE}'" | grep -q 1; then
  createdb --username "$POSTGRES_USER" --owner "$POSTGRES_USER" "$PREFECT_DATABASE"
fi

ALGORITHM_DATABASE="${ALGORITHM_DB:-agent_factory_algorithm}"
if ! psql --username "$POSTGRES_USER" --dbname postgres --tuples-only --no-align \
  --command "SELECT 1 FROM pg_database WHERE datname = '${ALGORITHM_DATABASE}'" | grep -q 1; then
  createdb --username "$POSTGRES_USER" --owner algorithm_service "$ALGORITHM_DATABASE"
fi
