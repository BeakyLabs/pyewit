# ForgIA 0.3.0 • Development preview

> **In development.** This preview is for testing only. For the previous implementation, see [ForgIA 0.2.0 on `develop/0.2.0`](https://github.com/FucinaLabs/forgIA/tree/develop/0.2.0).

ForgIA currently provides four foreground processes and six Docker Compose packages for testing installation and shutdown on Linux. Each service validates its settings, reports startup and waits for SIGTERM or SIGINT. Platform requires PostgreSQL. Its temporary migrator initializes the installation and updates isolated organization schemas before startup. See [database setup and recovery](CONFIGURATION.md#postgresql). There is no HTTP listener, web UI, worker execution or node registration yet.

## Run a local node

Install Docker Engine with Compose v2.24 or newer and Go 1.27.5. Use Linux amd64 or arm64, a local Docker daemon and a fresh checkout. Published images are not required. Run these commands from the repository root in one shell.

```sh
export FORGIA_IMAGE_PREFIX=localhost/forgia-preview
export FORGIA_VERSION=0.3.0
scripts/images.sh
docker compose -p forgia-preview -f compose/node.yaml up --pull never -d
docker compose -p forgia-preview -f compose/node.yaml logs
docker compose -p forgia-preview -f compose/node.yaml restart
docker compose -p forgia-preview -f compose/node.yaml stop
docker compose -p forgia-preview -f compose/node.yaml down
```

Expect `started (process only)` for gateway, runner and sandboxmanager. Check the logs after stopping to see `stopped`. The containers expose no ports. The node example mounts no host paths or Docker socket. Choose a unique project name on a shared daemon. The example keeps project volumes.

## Where to look

- [Configuration and operations](CONFIGURATION.md) describes the packages, settings and external database boundary.
- [Contributing and testing](CONTRIBUTING.md) covers setup, checks and interpreting reports.
- `cmd/` contains entry points. `internal/` holds service-specific configuration and the shared process lifecycle. `scripts/` provides build and quality commands. `tests/` exercises the executable and deployment boundaries.

[Apache License 2.0](LICENSE)
