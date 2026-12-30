# Prepare only the three dedicated roots, before dropping privileges.
set -eu
cd /var/lib/postgresql/data
app=/run/forgia-app
migrator=/run/forgia-migrator
check() {
  test ! -L "$1"
  test "$(stat -c '%u:%g:%a' "$1")" = "999:999:$2"
}
empty() {
  test -d "$1" && test ! -L "$1" || exit 1
  entry=$(find "$1" -mindepth 1 -maxdepth 1 -print -quit)
  test -z "$entry"
}
if [ ! -e cluster ]; then
  empty .
  empty "$app"
  empty "$migrator"
  chown 999:999 . "$app" "$migrator"
  chmod 700 .
  chmod 750 "$app" "$migrator"
  # BOOTSTRAP
else
  check . 700
  # Older official root entrypoints created PGDATA as 999:0, still owner-only.
  test -d cluster && test ! -L cluster || exit 1
  case "$(stat -c '%u:%g:%a' cluster)" in
    999:999:700|999:0:700) ;;
    *) exit 1 ;;
  esac
  test -f cluster/PG_VERSION && test ! -L cluster/PG_VERSION || exit 1
  test "$(cat cluster/PG_VERSION)" = 17
  for role in app migrator; do
    dir="/run/forgia-$role"
    if [ -e "$role" ]; then test "$role" -ef "$dir"; fi
    check "$dir" 750
    check "$dir/password" 640
    test -f "$dir/password"
    test "$(stat -c '%h:%s' "$dir/password")" = 1:37
  done
fi
# A manager may also attach a project-wide network. Never listen there.
exec gosu postgres docker-entrypoint.sh postgres -c listen_addresses=127.0.0.1,forgia-db-internal
