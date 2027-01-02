#!/bin/sh
# Sourced by the official PostgreSQL entrypoint only on an empty cluster.
(
  set -eu
  umask 027
  for account in migrator app; do
    directory="/run/pyewit-$account"
    # Keep generated secrets out of argv, client output and statement text.
    psql --no-psqlrc --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v ON_ERROR_STOP=1 -Atq > "$directory/password" <<SQL
BEGIN;
CREATE TEMP TABLE initial_secret AS SELECT gen_random_uuid()::text AS value;
DO \$\$
BEGIN
  EXECUTE format('ALTER ROLE pyewit_$account PASSWORD %L', (SELECT value FROM initial_secret));
END
\$\$;
SELECT value FROM initial_secret;
COMMIT;
SQL
  done
  # Only a completed first initialization may open this cluster on restart.
  umask 077
  set -C
  printf '%s %s %s\n' "$PYEWIT_PROJECT" "$(sha256sum /run/pyewit-app/password | cut -d' ' -f1)" "$(sha256sum /run/pyewit-migrator/password | cut -d' ' -f1)" > "$PGDATA/pyewit-storage"
)
