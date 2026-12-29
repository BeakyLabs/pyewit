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
| `FORGIA_KEY_DIR` | Private host directory for this installation only. Default `/opt/forgia/keys`. Mounted at `/run/keys` in the two Platform containers. |
| `FORGIA_MASTER_ROTATE_FROM` | Leave empty for ordinary startup. Only the migrator accepts a rotation request for the current numeric key version. |
| `FORGIA_GATEWAY_DATA` | Named volume target, default `/var/lib/forgia/gateway`. |
| `FORGIA_GATEWAY_KEY_FILE` | Reserved key location, default `/run/secrets/gateway.key`. Path syntax only. No secret file should be provisioned yet. |
| `FORGIA_RUNNER_DATA` | Distinct volume target, default `/var/lib/forgia/runner`. |
| `FORGIA_SANDBOX_ROOT` | Workspace volume target, default `/var/lib/forgia/sandboxes`. |

Use normalized absolute container paths below root. Keep volume targets distinct from executables and secrets. Never supply host credentials as paths. Missing settings, invalid paths or an unsupported command cause startup failure. Check service logs and the name of the setting. Platform packages run `migrate` in a temporary container and `serve` in the permanent container using the same image tag. Other services accept only `serve`.

## Web interface

The Platform image includes the compiled interface and sets `FORGIA_WEB_ADDRESS=:8080`. The Compose packages publish no ports. Keep this development service on an isolated network. For a direct local binary, use the repository root with a built `web/dist`, set `FORGIA_WEB_ADDRESS=127.0.0.1:8080` and provide the normal database configuration. Startup requires successful database validation and a usable listener. The other processes have no UI.

Only the anonymous page, bundled assets and license files are available. The process serves static files from its trusted image. Do not mount writable content over `/web/dist`. A browser stores non-sensitive preferences in host cookies for up to a year. They apply across tabs and ports on that host. Cookies provide no identity or permissions. Clear the site's cookies to return to defaults.

## PostgreSQL

Use one dedicated, fresh PostgreSQL 17 cluster and database named `forgia`. Require SCRAM authentication for TCP clients, UTF-8 and trusted administrator access. Keep the cluster, credential files, logs and volumes private. Never enable parameter or statement logging for secret-bearing operations. This preview supports synthetic installations only. Use an empty bootstrapped database or a verified installation of the consolidated baseline. Older experimental databases require [separate assessment](#incompatible-experimental-databases).

Before either installation, prepare a separate private host directory for the master key. Choose an absolute path outside database, backup and repository trees. Use a trusted parent, mode 0700 and the host identity mapped to container UID 65532. On a conventional rootful host an administrator can use `install -d -m 0700 -o 65532 -g 65532 /opt/forgia/keys` for a new empty directory. Use a different directory per installation. The migrator writes files with mode 0600. The serving process has a read-only mount. No other service gets this directory. Keep only the versions needed online in this mount.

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
| `forgia_app` | Reads compatibility and the directory with encrypted envelopes for ready organizations. The SQL account alone has no decryption key. |
| `forgia_scheduler` | CONNECT only. No scheduling operations are available. |
| `forgia_<id>` | Distinct login for `org_<id>`. Reads its own identity and uses explicitly granted application objects only. No DDL, temporary tables or ledger access. |

The provisioner and scheduler start without passwords. There is no default organization. A pending ID has no schema or login. Only an explicit activation request followed by migration allocates them. No account or invitation flow is available. The migrator creates independent random passwords, sends salted SCRAM-SHA-256 verifiers to PostgreSQL and stores only authenticated ciphertext in application tables. The server sees a verifier during provisioning. Keep SQL statement, bind parameter and error parameter logging disabled for credential operations. Never expose a role dump or raw error context.

### Key custody and recovery

At first initialization the migrator generates a 32-byte master key. The database records the installation UUID, key version and a keyed check. HMAC-SHA-256 separates the check and SQL credential encryption purposes. AES-256-GCM uses a fresh random nonce and authenticates installation, key version, organization, role and generation. The serving process checks the authorized ID and decrypts one envelope for a short-lived connection. A wrong or missing master key blocks startup. Invalid ciphertext denies the affected checkout and the migrator isolates the login before restoring access. The trusted Platform process can read the entire directory and use the key. A compromised process, host, Docker administrator, database owner or migrator remains outside the isolation boundary.

As administrator, keep the output of `SELECT installation_id,key_version FROM forgia.installation` with each consistent backup. Back up the corresponding `<installation_id>.<key_version>.key` **separately** in protected offline storage on creation and after rotation. Retain the versions referenced by older copies. Never store key bytes in the manifest. Restore matching database, roles and key file to an isolated environment before serving. Preserve ownership and permissions. A schema-only dump cannot rebuild role passwords. If restoring older credentials, reconcile revocations and request replacement before reconnecting clients. Without the matching key, stop and recover it from the custodian. Never create a substitute for an established installation.

Stop serving before maintenance and coordinate administrators with the migrator. For a master key change, set `FORGIA_MASTER_ROTATE_FROM` to the current version and recreate the two containers. The migrator prepares the next version and re-encrypts all issued credentials, including suspended ones, in one database transaction. Check the version and backup reminder and clear the setting. Repeating the same request after commit does not advance it twice. After interruption preserve both files, inspect the committed version and repeat the same request. If the process died near commit, perform the backup even if the reminder was interrupted. An incomplete new file blocks recovery until a custodian verifies the state.

For a single login, use a protected administrator session. Substitute the verified organization ID for the example 42 and record the current generation. Request a replacement with `UPDATE forgia.organizations SET reissue=true WHERE id=42 AND generation=1` for generation 1. For a durable revocation set `suspended=true,reissue=true` together. Run the migrator, verify `id,state,isolating,suspended,generation,reissue` and confirm the old login fails. A request alone is not proof of revocation. A suspended organization stays offline through rotations. After authorization and repair clear only `suspended` and rerun migration. Preserve independent administrator restrictions. To place a hold during an existing fence use the persistent suspension flag, since repeating NOLOGIN on an already disabled role leaves no distinguishable event.

### Schema compatibility

Each installation starts with one global migration and one migration per activated organization. Credentials use protected envelopes from the first activation. The migrator checks the applied global history and the organization migration list recorded at the last global checkpoint. Each ordinal must match the SHA-256 of the original script. After interruption use the same complete package. A missing or changed script blocks migration before key handling or login changes. Damage confined to one organization's own ledger requires the isolation checks below.

### Incompatible experimental databases

Earlier experimental schemas, including versions 001 through 005 of the old global series, have no in-place upgrade path. An identical version number alone does not establish compatibility. A blocked migration leaves these databases untouched, including any exposed credentials. A rejection does not revoke them.

1. Stop before connecting services to an uncertain installation. On a migration compatibility error keep the original database, roles, volumes, backup copies and matching keys intact and protected. Never edit checksums, clear a ledger, rerun bootstrap or reuse a data directory to bypass this check.
2. Have the administrator identify the original build and compare the global and organization histories with trusted copies. Use an isolated copy for assessment. Check the records of authorized access, suspensions, unfinished operations and key versions separately. Never display credentials or raw configuration. Historical dumps, physical pages, logs and WAL may contain plaintext passwords.
3. If data must be retained, obtain approval for a separate recovery plan before transfer. Use a fresh dedicated installation with independent keys and logins. Replace and invalidate all historically exposed credentials before any authorized reuse. Do not copy old credentials, role grants or ledgers into the new installation. Reconcile revocations from independent records and keep uncertain access disabled.
4. Verify data integrity, denial of prior logins, effective permissions and organization isolation before authorizing service. A clean installation does not recover previous data. Keep preserved copies protected.

### Failure boundary

Both installations require the original bootstrap privileges, including CREATEROLE and administration of the generated roles for the migrator. Avoid role memberships, shared roles and proxy logins. No superuser or general signaling grant is required for either Platform process. The migrator serializes upgrades on a reserved session. Its durable global checkpoint denies new application checkouts. On a local organization failure it commits NOLOGIN and schema revocation with `isolating=true`. Transactions can still finish **before** isolation is confirmed.

PostgreSQL 17 publishes a starting backend before its initial transaction ends. The migrator waits for unresolved startup transactions, allows a short grace period and signals only the affected role's remaining backends. It borrows that role's privileges in a transaction always rolled back. The drain has a five-second statement deadline and waits up to 1.5 seconds per termination. A fresh check must find no remaining backend, no login permission and no prepared two-phase transaction for the role. Only then can `isolating` clear. SQL prepared statements disappear with their sessions. An unresolved two-phase transaction blocks startup until the responsible coordinator reconciles it. Never guess its outcome. Timeouts, missing privileges and interrupted isolation require investigation and a retry. The final compatibility flag commits with successful verification. Other organizations may then start. A subsequent successful schema migration restores only managed access.

### Diagnosis and restart

Expect the migrator to exit with status zero before Platform starts. Stop serving before upgrades. Use `up -d` to enforce dependency ordering. After interruption repeat it with `--force-recreate` and unchanged settings. The migrator serializes concurrent runs and commits changes with their checksums separately for the global schema and each organization. Review only sanitized service messages. Check host, port, CA, role attributes, grants and file permissions when startup fails. Incompatible global history or uncertain isolation blocks startup. Restore the matching trusted scripts and required privileges before retrying. Never edit applied scripts or clear history to force a match.

For `organization unavailable` use the numeric ID to check `SELECT id,state FROM forgia.organizations` as administrator. Other compatible organizations can continue. Correct the cause, rerun the migrator via Compose and check for `ready`. Do not print credential columns or resolved configuration. If initialization was interrupted before the bootstrap finished, have the administrator inspect the private directory and database before attempting recovery.

## Maintenance

Keep the same project name and settings across restarts. Stop with `docker compose stop` using the original options. To replace a local build, rebuild the images and run `up --pull never -d --force-recreate` with those options. Inspect `ps -a` and logs. Preserve bind mounts and named volumes and back up any data first. Never use `down --volumes` on persistent installations. There are no application identities or application data to restore in this preview.
