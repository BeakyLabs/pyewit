# Configuration and operations

Select one YAML file. Keep the two PostgreSQL bootstrap files alongside it when using the bundled database. With matching local images or a registry mirror, operators need only Docker and Compose. For local builds follow the [quick start](README.md). Set the same image prefix and version in build and deployment. The version is an exact image tag. There is no automatic update.

| File under `compose/` | Services |
|---|---|
| `full.yaml` | Platform, PostgreSQL, Gateway, Runner, Sandbox Manager |
| `platform.yaml` | Platform, PostgreSQL |
| `platform-external-db.yaml` | Platform with external PostgreSQL |
| `gateway.yaml` | Gateway |
| `runner.yaml` | Runner, Sandbox Manager |
| `node.yaml` | Gateway, Runner, Sandbox Manager |

## Settings

Copy `.env.example` to a private `.env` with mode 0600 or export variables from the deployment environment. Shell values override file values. Use `--env-file .env` explicitly. Never commit the file or print the resolved configuration. Use `config -q` for validation.

| Variable | Meaning and default |
|---|---|
| `FORGIA_IMAGE_PREFIX` | Registry and namespace, default `ghcr.io/fucinalabs`. Override for development builds. |
| `FORGIA_VERSION` | Common tag, default `0.3.0`. Images are `forgia`, `forgia-gateway`, `forgia-runner` and `forgia-sandbox-manager`. |
| `FORGIA_POSTGRES_IMAGE` | Separate database image, default `postgres:17-bookworm`. Use a compatible 17.x image and data directory. |
| `FORGIA_POSTGRES_PASSWORD` | Required only for full and platform. Supplied to PostgreSQL alone at initial setup. Changing it does not rotate existing credentials. |
| `FORGIA_DB_ADDRESS` | Required for platform-external-db. Supply `host:port` or `[IPv6]:port`, without credentials. Other Platform packages use `postgres:5432`. |
| `FORGIA_GATEWAY_DATA` | Named volume target, default `/var/lib/forgia/gateway`. |
| `FORGIA_GATEWAY_KEY_FILE` | Reserved key location, default `/run/secrets/gateway.key`. Path syntax only. No secret file should be provisioned yet. |
| `FORGIA_RUNNER_DATA` | Distinct volume target, default `/var/lib/forgia/runner`. |
| `FORGIA_SANDBOX_ROOT` | Workspace volume target, default `/var/lib/forgia/sandboxes`. |

Use normalized absolute container paths below root. Keep volume targets distinct from executables and secrets. Never supply host credentials as paths. Missing settings, invalid paths or an unsupported command cause startup failure. Check service logs and the name of the setting. Platform packages run `migrate` in a temporary container and `serve` in the permanent container using the same image tag. Other services accept only `serve`.

## PostgreSQL

Use one dedicated, fresh PostgreSQL 17 cluster and database named `forgia`. Require SCRAM authentication for TCP clients, UTF-8 and trusted administrator access. Keep the cluster, credential files, logs and volumes private. Never enable parameter or statement logging for secret-bearing operations. This preview supports synthetic installations only. It cannot convert earlier installations or import application data.

### Bundled database

For `platform` and `full`, set a unique `FORGIA_POSTGRES_PASSWORD` in your private environment. Choose a new absolute host directory with `FORGIA_POSTGRES_DIR` (default `/opt/forgia/postgres`). Its parent must be private and trusted. Keep a distinct path per project. The previous preview's named volume is separate and must be preserved. Never point the bind mount at an existing installation.

```sh
docker compose --env-file .env -p forgia-preview -f compose/platform.yaml config -q
docker compose --env-file .env -p forgia-preview -f compose/platform.yaml up -d
docker compose --env-file .env -p forgia-preview -f compose/platform.yaml ps -a
```

PostgreSQL alone receives the initial administrator password. The official bookworm entrypoint initializes `cluster/` as postgres. On first use [bootstrap.sql](compose/bootstrap.sql) establishes roles and [credentials.sh](compose/credentials.sh) creates separate random app and migrator passwords. The corresponding service receives only its own read-only subdirectory at `/run/db` through group 999. Keep the default PostgreSQL image identity. Preserve all three directories together. The installation does not regenerate missing credentials during normal restart. The dedicated internal bridge carries unencrypted PostgreSQL traffic between these services only. No database port is published.

### External database

An administrator creates the empty database, connects to it and executes [bootstrap.sql](compose/bootstrap.sql) once with error stop enabled. Use a protected psql session to set distinct passwords with `\password forgia_app` and `\password forgia_migrator`. Do not give the application an administrative account. Allow connections from both containers and reserve headroom for administration and migrations beyond 24 directory and 24 organization sessions per process.

Set `FORGIA_DB_ADDRESS`, `FORGIA_APP_PASSWORD` and `FORGIA_MIGRATOR_PASSWORD` in the private environment. Each service receives only its own password as `FORGIA_DB_PASSWORD`. Use a hostname covered by the server certificate. `FORGIA_DB_TLS` defaults to `verify-full`. `FORGIA_DB_CA_FILE` points to a readable public CA bundle on the Docker host, by default `/etc/ssl/certs/ca-certificates.crt`. Only an isolated test network should use `disable`. Follow the bundled example with `compose/platform-external-db.yaml`. This package starts no local database. Use the same image tag across all packages.

### Role matrix

| Identity | Operations |
|---|---|
| Administrator | Owns database and bootstraps roles. Keep this identity outside both Platform containers. |
| `forgia_migrator` | Creates schemas and SQL logins, grants CONNECT, owns migrations and installed objects. CREATEROLE makes this a trusted maintenance identity. |
| `forgia_provision` | Reserves a positive numeric ID and requests activation only. No direct schema or password access. |
| `forgia_app` | Reads compatibility and the global directory including login material for ready organizations. Trusted to select the authorized organization. |
| `forgia_scheduler` | CONNECT only. No scheduling operations are available. |
| `forgia_<id>` | Distinct login for `org_<id>`. Reads its own identity and uses explicitly granted application objects only. No DDL, temporary tables or ledger access. |

The provisioner and scheduler start without passwords. There is no default organization. A pending ID has no schema or login. Only an explicit activation request followed by migration allocates them. No account or invitation flow is available. The installation registry stores generated organization login secrets in readable form for the trusted application. Restrict all database copies and host access accordingly. The schema boundary does not protect against a compromised Platform process, database owner or Docker administrator.

### Diagnosis and restart

Expect the migrator to exit with status zero before Platform starts. Stop serving before upgrades. Use `up -d` to enforce dependency ordering. After interruption repeat it with `--force-recreate` and unchanged settings. The migrator serializes concurrent runs and commits changes with their checksums separately for the global schema and each organization. Review only sanitized service messages. Check host, port, CA, role attributes, grants and file permissions when startup fails. Incompatible global history or uncertain isolation blocks startup. Restore the matching trusted scripts and required privileges before retrying. Never edit applied scripts or clear history to force a match.

For `organization unavailable` use the numeric ID to check `SELECT id,state FROM forgia.organizations` as administrator. Other compatible organizations can continue. Correct the cause, rerun the migrator via Compose and check for `ready`. Do not print credential columns or resolved configuration. If initialization was interrupted before the bootstrap finished, have the administrator inspect the private directory and database before attempting recovery.

## Maintenance

Keep the same project name and settings across restarts. Stop with `docker compose stop` using the original options. To replace a local build, rebuild the images and run `up --pull never -d --force-recreate` with those options. Inspect `ps -a` and logs. Preserve bind mounts and named volumes and back up any data first. Never use `down --volumes` on persistent installations. There are no application identities or application data to restore in this preview.
