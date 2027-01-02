# Configuration and operations

Select one standalone YAML file and a unique project name. Use Linux Docker Engine with Compose v2.24 or newer. No auxiliary files, build step or pre-created directories are required for standard local storage. External database provisioning and trusted TLS roots remain administrative tasks. For local builds follow the [quick start](README.md) with `--pull never`.

| File under `compose/` | Services |
|---|---|
| `full.yaml` | Platform, PostgreSQL, Gateway, Runner, Sandbox Manager |
| `platform.yaml` | Platform, PostgreSQL |
| `platform-external-db.yaml` | Platform with external PostgreSQL |
| `gateway.yaml` | Gateway |
| `runner.yaml` | Runner, Sandbox Manager |
| `node.yaml` | Gateway, Runner, Sandbox Manager |

## Settings

Set only the variables for your package. Use a private `.env` with mode 0600 or export variables from the deployment environment. See `.env.example` for names and defaults. Shell values override file values. Use `--env-file .env` explicitly. Never commit the file or print the resolved configuration. Use `config -q` for validation.

| Variable | Meaning and default |
|---|---|
| `PYEWIT_IMAGE_PREFIX` | Registry and namespace, default `ghcr.io/beakylabs`. Override for development builds. |
| `PYEWIT_VERSION` | Common tag, default `0.3.0` (reserved). For this preview select a published exact development tag. Images are `pyewit`, `pyewit-gateway`, `pyewit-runner` and `pyewit-sandbox-manager`. |
| `PYEWIT_PROXY_NETWORK` | Required for every [Web package](#proxy-network). Supply a unique name for this installation. |
| `PYEWIT_PROXY_EXTERNAL` | `false` creates a managed network. `true` selects an existing one. |
| `PYEWIT_POSTGRES_IMAGE` | Separate database image, default `postgres:17-bookworm`. Use a compatible 17.x image and data directory. |
| `PYEWIT_POSTGRES_PASSWORD` | Required only for full and platform. Supplied to PostgreSQL alone at initial setup. Changing it does not rotate existing credentials. |
| `PYEWIT_DB_ADDRESS` | Required for platform-external-db. Supply `host:port` or `[IPv6]:port`, without credentials. Other Platform packages use `pyewit-db-internal:5432`. |
| `PYEWIT_PLATFORM_UID`, `PYEWIT_PLATFORM_GID` | Optional decimal owner for Platform and its migrator, default 10001 for both. |
| `PYEWIT_GATEWAY_UID`, `PYEWIT_GATEWAY_GID` | Gateway, 10002. |
| `PYEWIT_RUNNER_UID`, `PYEWIT_RUNNER_GID` | Runner, 10003. |
| `PYEWIT_SANDBOXMANAGER_UID`, `PYEWIT_SANDBOXMANAGER_GID` | Sandbox Manager, 10004. |

## Storage and identity

Use one stable Compose project or Coolify resource UUID per installation. All managed storage uses distinct local [named volumes](https://docs.docker.com/engine/storage/volumes/) with copy-up disabled on every mount. The application cannot determine who owned an empty volume. The administrator must ensure exclusive assignment, trusted local filesystem and daemon, working file locks, backups, and unique physical names after any manager normalization. Check resolved names, driver, mount targets and access before starting. Never share a volume between projects, add driver options, redirect a target, or use a project already owned by another installation.

| Component | Project volume keys | Persistent contents |
|---|---|---|
| Every package | `membership` | Installation manifest, including the role IDs and the SQL UUID where applicable |
| Platform | `platformkeys`, `platformadmin` | Current key, separate identity and rotation history |
| Bundled PostgreSQL | `cluster`, `appauth`, `migratorauth` | Cluster and two isolated login directories |
| Gateway | `gatewaydata`, `gatewaykeys`, `gatewayadmin` | Role data, current key, separate identity and rotation history |
| Runner | `runnerdata` | Role data at `/var/lib/pyewit/runner` |
| Sandbox Manager | `sandboxmanagerdata` | Role data at `/var/lib/pyewit/sandboxes` |

The package includes just the rows for its components. Gateway uses `/var/lib/pyewit/gateway`. All targets are fixed. Earlier preview host paths, key locations and volume names are incompatible. Remove obsolete storage settings. They cannot select or import existing data. Preserve old archives separately. A new project, a changed UUID or complete loss of all state can silently start a **different installation**. Confirm identity before allowing traffic.

Use `up` for the whole project. An ephemeral `storage-check` with no network inspects only these volumes read-only. Init jobs lock and recheck their own resources before writing. A fresh installation needs every required root empty, accessible and 0:0 mode 0755, including any pre-existing assigned volumes. A configured external database must also be reachable, provisioned and empty of application and foreign objects. There is no initialization toggle. An existing set must match the project, role, recorded identities, permissions, credentials, current keys and database. PostgreSQL may write its own service files during startup after physical checks. Platform checks SQL before application changes. Only the local database wrapper and short-lived init/check jobs start with elevated rights. The check can read sensitive files. Only use trusted images and keep the daemon private.

The service identities `pyewit-platform`, `pyewit-gateway`, `pyewit-runner` and `pyewit-manager` use the numeric UID and GID settings above. The minimal images require no host accounts. Role directories use mode 0700. Use distinct positive service UIDs and distinct GIDs, reserving 999 for PostgreSQL. Init jobs create the 32-byte Platform and Gateway keys. Each ordinary consumer sees only its current regular single-link file at `/run/secrets/platform.key` or `/run/secrets/gateway.key`, mode 0400 in a dedicated read-only directory. The migrator shares Platform's read-only view. Admin volumes hold the identity and older versions. Runner and Manager have no key mount. A role with no application data still needs its identity. The preview implements no Gateway workload, execution or sandbox provisioning.

Keep each role's `identity` record intact. Its `Instance` is exactly 32 lowercase hexadecimal characters. Platform and Gateway require a positive `Version` and the lowercase SHA-256 `Digest` of the current key. Runner and Manager require an explicit zero and an empty string. Missing, duplicate or unexpected fields invalidate a record. Stop on a rejected identity and restore a verified set. Never regenerate the record manually.

The first init job (Platform, otherwise Gateway, otherwise Runner) owns the only writable mount of `membership`. On a new installation it enrolls its own role, reserves distinct random IDs for the other roles and publishes a single `manifest` file (0:0, directory 0700, file 0400) by atomic rename with file and directory synchronization. It contains no keys or credentials. Its installation ID is the SHA-256 digest of the canonical record with an empty installation ID. Other jobs read the assigned IDs under lock. All role initializations must succeed before migrations or application startup. Ordinary services have no manifest mount.

On reuse the offline check compares the exact role set and every role ID. Platform also verifies the database UUID under the migration lock. A project name alone cannot establish membership. Missing, extra, malformed or mixed records block startup. Never initialize roles individually, swap mounts during startup or import an earlier preview without a manifest. A leftover manifest, a temporary file or a missing role after interruption requires explicit recovery. A complete installation is checked again on the next full startup.

**Backup boundary.** A matching installation ID cannot prove that the copies were taken at the same time or protect against an administrator rewriting the files. Restore one coordinated snapshot, even after key rotation.

On failure keep traffic off, stop writers, inspect job exits and compare suffixes, physical names, owners, modes, identities and database against the backup inventory privately. Stop on missing, mixed, unreadable or unrelated state, even if only history remains. A stopped service may retain old mounts. Never bypass dependencies with a direct service start or treat a restart as a complete storage check. A crash can leave an incomplete first installation. Preserve all evidence and recover the full set before retrying. Do not repair by clearing a volume, guessing permissions or running bootstrap again.

## Web interface

The Platform image includes the compiled interface and sets `PYEWIT_WEB_ADDRESS=:8080`. The Compose packages publish no ports. Keep this development service on an isolated network. For a direct local binary, use the repository root with a built `web/dist`, set `PYEWIT_WEB_ADDRESS=127.0.0.1:8080` and provide the normal database configuration. Startup requires successful database validation and a usable listener. The other processes have no UI.

Only the anonymous page, bundled assets and license files are available. The process serves static files from its trusted image. Do not mount writable content over `/web/dist`. A browser stores non-sensitive preferences in host cookies for up to a year. They apply across tabs and ports on that host. Cookies provide no identity or permissions. Clear the site's cookies to return to defaults.

Sandbox Manager runs with `network_mode: none` in the full, runner and node packages. Keep it disconnected from application, database and proxy networks. Only its loopback interface should be present. The preview does not mount a Docker socket.

### Proxy network

For `full`, `platform` and `platform-external-db`, set `PYEWIT_PROXY_NETWORK` to a distinct network name for this installation, for example a private site identifier followed by `-web`. Use a short lower-case DNS label with letters, digits and internal hyphens. Keep the whole upstream alias (including `-platform`) within 63 characters. Empty and missing names fail configuration. The three node-only packages ignore both proxy settings.

| `PYEWIT_PROXY_EXTERNAL` | What to provide |
|---|---|
| `false` (default) | A new, unused name. Compose creates the network and manages its lifetime. Attach your external reverse proxy to it after creation. |
| `true` | The exact name of a dedicated network already provisioned for the proxy on this daemon. Compose must find it at startup and leaves it in place at teardown. |

Choose a unique, stable project name **and** a unique network name. [Compose uses an explicit network name as supplied](https://docs.docker.com/reference/compose-file/networks/#name) across the entire daemon. Never reuse another project's network, a built-in network, the application's default network, a manager-wide network or the database network. Never copy a populated proxy setting to a new installation. Compose can warn and still reuse a network. Before a first start, list names and check the owner and members of any existing network. Stop on a collision. For a managed restart, verify the project and network labels against the original installation.

```sh
docker network ls --format '{{.Name}}'
docker network inspect --format '{{.Id}} {{with .Labels}}{{index . "com.docker.compose.project"}} {{index . "com.docker.compose.network"}}{{end}} {{range .Containers}}{{.Name}} {{end}}' NETWORK_NAME
```

Replace `NETWORK_NAME` with the actual name when inspecting an existing network. For managed networks the labels must identify your project and `proxy`. Keep the proxy's own lifecycle separate. On this network route HTTP to `<network-name>-platform:8080`. Use the specific alias if the proxy serves multiple projects. Terminate HTTPS and manage certificates, DNS and access policy on your proxy. Only Platform joins this network from these packages. Platform also keeps its application and database connections. Anyone who can attach to an application or proxy network can potentially reach the Web listener. Restrict Docker access and network membership. Revoke a peer by disconnecting it and removing its routing and access rights.

To change mode or network name, back up the original settings and storage. Stop proxy traffic and disconnect the proxy from a managed network. Run `docker compose down` with the original project, file and environment, **without** `--volumes`. Check network ownership again, set the new name and boolean, then run `config -q` and `up -d` with the same project and storage. A restart alone cannot change membership. A missing external network must stop startup. Restore that network or revert the settings explicitly. Never switch to a published port. Verify health, migration exit, installation identity, keys, data and proxy routing before reopening traffic. An old instance may still be running after a failed update.

**Local checks.** Verify all six models, missing names and invalid booleans. Test both proxy modes and switch back on the same installation. Verify the HTTPS route and preservation of keys and data. Check your actual Coolify configuration separately. This preview serves static content. Streaming and WebSocket traffic still require later verification.

## PostgreSQL

Use one dedicated, fresh PostgreSQL 17 cluster and database named `pyewit`. Require SCRAM authentication for TCP clients, UTF-8 and trusted administrator access. Keep the cluster, credential files, logs and volumes private. Never enable parameter or statement logging for secret-bearing operations. This preview supports synthetic installations only. Use an empty bootstrapped database or a verified installation of the consolidated baseline. Older experimental databases require [separate assessment](#incompatible-experimental-databases).

### Bundled database

For `platform` and `full`, choose the [proxy network](#proxy-network) and set a strong unique `PYEWIT_POSTGRES_PASSWORD` in your private environment. A randomly generated hexadecimal value avoids interpolation. Choose a published development tag as described below.

```sh
docker compose --env-file .env -p pyewit-preview -f compose/platform.yaml config -q
docker compose --env-file .env -p pyewit-preview -f compose/platform.yaml up -d
docker compose --env-file .env -p pyewit-preview -f compose/platform.yaml ps -a
```

PostgreSQL alone receives the initial administrator password. The wrapper prepares only empty dedicated roots and drops to UID 999 before the official entrypoint initializes `cluster/`. The package embeds [bootstrap.sql](compose/bootstrap.sql) and [credentials.sh](compose/credentials.sh). They create roles and two separate random login files at first initialization. Only successful bootstrap writes the private cluster/pyewit-storage marker. Preserve it with the cluster. Never create it manually. A missing or incompatible marker blocks PostgreSQL startup before the engine can write to existing data. Each client gets only its own read-only volume at `/run/db` through group 999. Preserve cluster and login volumes together. A partial cluster or damaged credentials require recovery. The private network carries unencrypted PostgreSQL traffic between these services only. PostgreSQL listens on loopback and its private network alias. No database port is published.

Store the cluster and root as UID 999 mode 0700. The cluster directory may use group 0. Keep login directories 999:999 mode 0750 and password files 999:999 mode 0640.

### External database

An administrator creates the empty database, connects to it and executes [bootstrap.sql](compose/bootstrap.sql) once with error stop enabled. Use a protected psql session to set distinct passwords with `\password pyewit_app` and `\password pyewit_migrator`. Do not give the application an administrative account. Allow connections from the three clients and reserve headroom for administration and migrations beyond 24 directory and 24 organization sessions per process.

Choose the [proxy network](#proxy-network) and set `PYEWIT_DB_ADDRESS`, `PYEWIT_APP_PASSWORD` and `PYEWIT_MIGRATOR_PASSWORD` in the private environment. Each service receives only its own password as `PYEWIT_DB_PASSWORD`. Use a hostname covered by the server certificate. `PYEWIT_DB_TLS` defaults to `verify-full`. `PYEWIT_DB_CA_FILE` points to a readable public CA bundle on the Docker host, by default `/etc/ssl/certs/ca-certificates.crt`. The file must already exist. Platform, its init job and migrator mount it read-only at `/run/db/ca.pem` with host path creation disabled. Only an isolated test network should use `disable`. Follow the bundled example with `compose/platform-external-db.yaml`. This package starts no local database. Use the same image tag across all packages.

### Role matrix

| Identity | Operations |
|---|---|
| Administrator | Owns database and bootstraps roles. Keep this identity outside all Platform containers. |
| `pyewit_migrator` | Creates schemas and SQL logins, grants CONNECT, owns migrations and installed objects. CREATEROLE makes this a trusted maintenance identity. |
| `pyewit_provision` | Reserves a positive numeric ID and requests activation only. No direct schema or password access. |
| `pyewit_app` | Reads compatibility and the directory with encrypted envelopes for ready organizations. The SQL account alone has no decryption key. |
| `pyewit_scheduler` | CONNECT only. No scheduling operations are available. |
| `pyewit_<id>` | Distinct login for `org_<id>`. Reads its own identity and uses explicitly granted application objects only. No DDL, temporary tables or ledger access. |

The provisioner and scheduler start without passwords. There is no default organization. A pending ID has no schema or login. Only an explicit activation request followed by migration allocates them. No account or invitation flow is available. The migrator creates independent random passwords, sends salted SCRAM-SHA-256 verifiers to PostgreSQL and stores only authenticated ciphertext in application tables. The server sees a verifier during provisioning. Keep SQL statement, bind parameter and error parameter logging disabled for credential operations. Never expose a role dump or raw error context.

### Key custody and recovery

At first initialization the Platform init job generates a 32-byte master key. The database records the installation UUID, key version and a keyed check. HMAC-SHA-256 separates the check and SQL credential encryption purposes. AES-256-GCM uses a fresh random nonce and authenticates installation, key version, organization, role and generation. The serving process checks the authorized ID and decrypts one envelope for a short-lived connection. A wrong or missing master key blocks startup. Invalid ciphertext denies the affected checkout and the migrator isolates the login before restoring access. The trusted Platform process can read the entire directory and use the key. A compromised process, host, Docker administrator, database owner or migrator remains outside the isolation boundary.

Keep a dated inventory of the project, physical volumes, package and image digests, service IDs, login owners, manifest installation ID, role identities and versions and `SELECT installation_id,key_version FROM pyewit.installation`. Never include raw keys, full configuration or passwords. Record revocations independently.

1. Quiesce clients, jobs and maintenance. Stop services cleanly and stop the bundled database last. Verify shutdown. With writers stopped, copy the complete `membership` volume, all role data and the entire cluster consistently, preserving numeric owners, permissions and markers. For an external database arrange an equivalent consistent PostgreSQL backup including roles, privileges and login credentials. A schema dump alone is insufficient. See [PostgreSQL backup methods](https://www.postgresql.org/docs/17/backup.html).
2. In separate protected offline custody save both current key volumes, their administrative histories and the two login volumes where present. Protect the external credentials separately. Match copies by inventory and version, verify integrity, and keep every version required by retained backups. Repeat after creation, ownership changes and every rotation.
3. Rehearse on an isolated new project with unique network and **no traffic**. Create empty project volumes without starting jobs (`docker compose create` with the selected project, file and environment). Restore all matched copies before any start. For a different project, the authorized custodian must verify the old project and replace only the exact old project in each copied `identity` JSON field `Project` and the first field of the copied `cluster/pyewit-storage` line. Keep the manifest byte-for-byte unchanged, including on a new project. Preserve all other values, hashes, file ownership and modes. Never manufacture a missing marker or change the source. Keep separate recovery copies. Use the original SQL installation identity, roles, keys and version.
4. Start the entire verified package. Compare the installation ID and every manifest entry with the inventory. Check migration status, SQL identity, key versions, protected login access, organization data, role data and service health. Reconcile revocations and replace stale credentials before reconnecting. Never substitute a new key for a lost one. Reject any mismatched backup.

### Explicit maintenance

Use the original project, Compose file and settings for every command below. Block traffic, disable automated restarts and redeploys, verify the installation, take the coordinated backup, stop all clients and ensure no migration or other maintenance is running. Keep the verified SQL server available for Platform rotation. Use one operator at a time. Never attach a Docker socket to the services.

```sh
docker compose run --rm --no-deps platform-init rotate 1
docker compose run --rm --no-deps gateway-init rotate 1
```

Choose **one** job and replace 1 with its expected current version. The Platform job uses the migration login and rewraps SQL credentials in a transaction. The Gateway job changes only its own key and identity records. Both retain the previous key privately. A regular upgrade or environment change cannot request rotation. If interrupted after staging, stop all writers and compare the saved version, pending record, active key and SQL status privately. Retry the same command with the original version only on a matching interrupted operation. Verify a completed change before attempting another. A stale version, stray temporary file or irreconcilable history requires explicit recovery from a consistent copy. Never delete evidence to force startup.

To reassign an existing role after backup, stop that role and all readers, set the new UID and GID together and run its job with the **previous** numeric IDs, for example `docker compose run --rm --no-deps gateway-init owner 10002 10002`. This changes only the verified roots and known identity and key files. The operator must assess any additional data separately. Never recursively change an unknown tree. Verify permissions, repeat the complete startup and check identity, versions and data before reopening.

For a single login, use a protected administrator session. Substitute the verified organization ID for the example 42 and record the current generation. Request a replacement with `UPDATE pyewit.organizations SET reissue=true WHERE id=42 AND generation=1` for generation 1. For a durable revocation set `suspended=true,reissue=true` together. Run the migrator, verify `id,state,isolating,suspended,generation,reissue` and confirm the old login fails. A request alone is not proof of revocation. A suspended organization stays offline through rotations. After authorization and repair clear only `suspended` and rerun migration. Preserve independent administrator restrictions. To place a hold during an existing fence use the persistent suspension flag, since repeating NOLOGIN on an already disabled role leaves no distinguishable event.

### Schema compatibility

Each installation starts with one global migration and one migration per activated organization. Credentials use protected envelopes from the first activation. The migrator checks the applied global history and the organization migration list recorded at the last global checkpoint. Each ordinal must match the SHA-256 of the original script. After interruption use the same complete package. A missing or changed script blocks migration before key handling or login changes. Damage confined to one organization's own ledger requires the isolation checks below.

### Incompatible experimental databases

Foreign installations and incompatible experimental schemas have no in-place upgrade path. Always start with a dedicated project and new volumes, keys and credentials. Do not mix environment files or import state from a different product. An identical version number alone does not establish compatibility. A blocked migration leaves these databases untouched, including any exposed credentials. A rejection does not revoke them.

1. Stop before connecting services to an uncertain installation. On a migration compatibility error keep the original database, roles, volumes, backup copies and matching keys intact and protected. Never edit checksums, clear a ledger, rerun bootstrap or reuse a data directory to bypass this check.
2. Have the administrator identify the original build and compare the global and organization histories with trusted copies. Use an isolated copy for assessment. Check the records of authorized access, suspensions, unfinished operations and key versions separately. Never display credentials or raw configuration. Historical dumps, physical pages, logs and WAL may contain plaintext passwords.
3. If data must be retained, obtain approval for a separate recovery plan before transfer. Use a fresh dedicated installation with independent keys and logins. Replace and invalidate all historically exposed credentials before any authorized reuse. Do not copy old credentials, role grants or ledgers into the new installation. Reconcile revocations from independent records and keep uncertain access disabled.
4. Verify data integrity, denial of prior logins, effective permissions and organization isolation before authorizing service. A clean installation does not recover previous data. Keep preserved copies protected.

### Failure boundary

Both installations require the original bootstrap privileges, including CREATEROLE and administration of the generated roles for the migrator. Avoid role memberships, shared roles and proxy logins. No superuser or general signaling grant is required for either Platform process. The migrator serializes upgrades on a reserved session. Its durable global checkpoint denies new application checkouts. On a local organization failure it commits NOLOGIN and schema revocation with `isolating=true`. Transactions can still finish **before** isolation is confirmed.

PostgreSQL 17 publishes a starting backend before its initial transaction ends. The migrator waits for unresolved startup transactions, allows a short grace period and signals only the affected role's remaining backends. It borrows that role's privileges in a transaction always rolled back. The drain has a five-second statement deadline and waits up to 1.5 seconds per termination. A fresh check must find no remaining backend, no login permission and no prepared two-phase transaction for the role. Only then can `isolating` clear. SQL prepared statements disappear with their sessions. An unresolved two-phase transaction blocks startup until the responsible coordinator reconciles it. Never guess its outcome. Timeouts, missing privileges and interrupted isolation require investigation and a retry. The final compatibility flag commits with successful verification. Other organizations may then start. A subsequent successful schema migration restores only managed access.

### Diagnosis and restart

Expect the migrator to exit with status zero before Platform starts. Stop serving before upgrades. Use `up -d` to enforce dependency ordering. After interruption repeat it with `--force-recreate` and unchanged settings. The migrator serializes concurrent runs and commits changes with their checksums separately for the global schema and each organization. Review only sanitized service messages. Check host, port, CA, role attributes, grants and file permissions when startup fails. Incompatible global history or uncertain isolation blocks startup. Restore the matching trusted scripts and required privileges before retrying. Never edit applied scripts or clear history to force a match.

For `organization unavailable` use the numeric ID to check `SELECT id,state FROM pyewit.organizations` as administrator. Other compatible organizations can continue. Correct the cause, rerun the migrator via Compose and check for `ready`. Do not print credential columns or resolved configuration. If initialization was interrupted before the bootstrap finished, have the administrator inspect the private directory and database before attempting recovery.

## Coolify and manual updates

1. The repository and images are publication targets. Wait for verification before using them. Confirm successful Quality and [Publish development](CONTRIBUTING.md#compose-and-development-distribution) jobs on the intended commit, all four published indexes with both architectures and successful anonymous pulls. Use `PYEWIT_VERSION=0.3.0-dev.<full commit>` for the first deployment. For a subsequent redeploy test, use `PYEWIT_VERSION=develop` only after all four aliases match the verified indexes. Never consume a moving alias during a push, a failed promotion or an unverified run. A registry cannot switch four repositories atomically.
2. In Coolify choose **Public Git Repository**, `https://github.com/BeakyLabs/pyewit`, branch `develop/0.3.0`, **Docker Compose**, base `/` and e.g. `/compose/platform.yaml`. Use the normal parser. Leave raw mode, predefined networks, automatic deployment and preview deployments off. Assign only Platform a private HTTPS domain routed to internal port 8080. Keep DNS, trusted certificates and TLS termination on the administrator's proxy. Do not publish host ports or assign domains to other services.
3. In Environment Variables set the version and the required runtime secrets. For all three Web packages set `PYEWIT_PROXY_NETWORK` and check `PYEWIT_PROXY_EXTERNAL`. Add these runtime variables explicitly if discovery misses them. Follow the [network selection and ownership checks](#proxy-network). For an existing dedicated proxy network supply its exact name and `true`. For a new name use `false` and arrange proxy attachment. The global predefined-network option is separate. Bundled Platform also needs the initial PostgreSQL password. External Platform needs the database address and two login passwords, plus a CA path if the host bundle is insufficient. Node, Gateway and Runner need just the version. Keep the image prefix and PostgreSQL image defaults for standard installations. Do not add unrelated secrets. Fixed `masked` entries prevent a manager-supplied environment file from distributing a password to other services. Do not override them inside the Compose definition.
4. Keep the original resource UUID across reload and redeploy. Verify each normalized volume is unique, local and stable with nocopy, and that COMPOSE_PROJECT_NAME resolves consistently. Before deployment confirm the parsed image references, project volumes, separate internal database network and alias, masked inputs, migration dependency and `restart: "no"`. Confirm the proxy network name and boolean survive Reload Compose, only Platform joins the selected network, and no service has a host port. Verify the router targets the intended network and upstream. Check [Coolify Compose behavior](https://coolify.io/docs/applications/builds/docker-compose) for the installed version. Older releases can interpret path variables differently. Managers may [add networks and a common environment file](https://github.com/coollabsio/coolify/blob/main/bootstrap/helpers/parsers.php). Stop if isolation, storage, required variables or dependency conditions change.
5. Deploy manually. Check successful storage-check and role init exits. Expect healthy bundled PostgreSQL where applicable, one `migrations complete` and exit 0 from `pyewit-migrator`, then healthy Platform and HTTP 200 on the private HTTPS site. The health probe checks the page after database validation at startup. A stopped one-shot can affect aggregate status in some managers. Verify its exit code and service order separately. Other roles report `started (process only)`. They have no public listeners.

### Verify and recover an update

Record the current project, volume mapping, installation UUID, key version, Git commit, image IDs and registry digests before each update. Back up the database including roles, login files and keys under separate protected custody. Check the restoration procedure on an isolated copy. Only proceed on a compatible schema. Inspect the running container without printing its environment.

```sh
docker inspect --format '{{.Image}} {{index .Config.Labels "org.opencontainers.image.revision"}} {{index .Config.Labels "org.opencontainers.image.version"}}' CONTAINER
docker image inspect --format '{{.Architecture}} {{json .RepoDigests}}' IMAGE_ID
```

Compare the registry index and native manifest for the selected architecture with Quality. The local image ID may represent a config or manifest. Confirm that migrator and Platform use the same ID. All roles must show the expected revision. Keep traffic off while updating. Do not combine old and new builds.

The `develop` alias tracks the last approved publication. Git can advance independently. Check the resolved Compose commit against the published SHA before loading or deploying it. Stop on a mismatch unless the exact combination has been tested. After a reviewed Git change, use **Reload Compose** to refresh the definition. Confirm a real change in the parsed definition and check that required values, overrides and secret references survived. Loading a definition does not refresh running images. For a second successful build, pin the new exact tag or leave `develop` unchanged for an isolated alias test. Stop the previous services, use **Redeploy** with image pulling enabled and verify changed IDs, revision, digest, one successful migration, readiness and the same installation, data and keys. On standard Compose use the original options with `stop`, `pull` and `up -d --force-recreate`. For locally built images use `up --pull never -d --force-recreate`.

If startup fails, keep traffic off. Preserve all volumes and logs privately, check `ps -a`, the actual revision and the migration checkpoint. Resolve the cause and retry the same verified package. Never use `down --volumes` on a persistent installation. Revert to a previous exact package only after verifying schema compatibility. Otherwise restore a consistent database, roles, credentials and matching key versions on separate storage, reconcile revocations, verify isolation and data before reopening. Follow [key recovery](#key-custody-and-recovery) and the [experimental database boundary](#incompatible-experimental-databases).
