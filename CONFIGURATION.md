# Configuration and operations

Each YAML file runs independently. With matching local images or a registry mirror, operators need only Docker and Compose. For local builds follow the [quick start](README.md). Set the same image prefix and version in build and deployment. The version is an exact image tag. There is no automatic update.

| File under `compose/` | Services |
|---|---|
| `full.yaml` | Platform, PostgreSQL, Gateway, Runner, Sandbox Manager |
| `platform.yaml` | Platform, PostgreSQL |
| `platform-external-db.yaml` | Platform only |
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

Use normalized absolute container paths below root. Keep volume targets distinct from executables and secrets. Never supply host credentials as paths. Missing settings, invalid paths or an unsupported command cause startup failure. Check service logs and the name of the setting. The only supported command is `serve`.

## External endpoint example

After building the images, use an isolated project and the sample configuration. The reserved address is intentionally unreachable. The Platform checks address syntax only and makes no connection.

```sh
export FORGIA_IMAGE_PREFIX=localhost/forgia-preview FORGIA_VERSION=0.3.0
docker compose --env-file .env.example -p forgia-preview-ext -f compose/platform-external-db.yaml config -q
docker compose --env-file .env.example -p forgia-preview-ext -f compose/platform-external-db.yaml up --pull never -d
docker compose --env-file .env.example -p forgia-preview-ext -f compose/platform-external-db.yaml logs
docker compose --env-file .env.example -p forgia-preview-ext -f compose/platform-external-db.yaml down
```

The bundled database packages wait for PostgreSQL health. No migrations, application roles or tenant schemas are installed. External operation will require separate administrative, migration, provisioning, application, scheduler and organization privileges. A temporary migrator using the Platform image will eventually receive dedicated credentials. Do not supply those credentials to the serving process. Initialization, privilege checks and isolation have yet to be implemented.

## Maintenance

Keep the same project name and settings across restarts. Stop with `docker compose stop` using the original options. To replace a local build, rebuild the images and run `up --pull never -d --force-recreate` with those options. Inspect `ps -a` and logs. Preserve the named volumes and back up any data first. Never use `down --volumes` on persistent installations. There are no application identities or application data to restore in this preview.
