# Pyewit 0.3.0 • Development preview

> **In development.** This preview is for testing only. For the previous implementation, see [the historical source on `develop/0.2.0`](https://github.com/BeakyLabs/pyewit/tree/develop/0.2.0).

Pyewit currently provides four foreground processes and six Docker Compose packages for testing installation and shutdown on Linux. Each service validates its settings, reports startup and waits for SIGTERM or SIGINT. Platform requires PostgreSQL. Temporary jobs check [project storage](CONFIGURATION.md#storage-and-identity), enroll keys and update isolated organization schemas before startup. See [database setup and recovery](CONFIGURATION.md#postgresql). Platform serves the initial web interface with theme, density and language preferences. Authentication, worker execution and node registration remain unavailable.

## Install from a published development build

[BeakyLabs/pyewit](https://github.com/BeakyLabs/pyewit) is the official source repository. Check image availability separately for the full commit SHA you want to install.

1. Find the successful [Publish development](https://github.com/BeakyLabs/pyewit/actions/workflows/publish.yml) request for that SHA on `develop/0.3.0`. Check its linked [Quality](https://github.com/BeakyLabs/pyewit/actions/workflows/quality.yml) attempt and the successful `publish-development` job. A skipped job leaves publication unverified. Record the [index and platform digests](CONTRIBUTING.md#compose-and-development-distribution) from the job summary.
2. On a clean Docker host with Buildx and no registry credentials, set `SHA` to that full commit SHA and run the following checks. Compare each index digest and both Linux manifest digests with the summary. Proceed only if all four images match and all eight anonymous pulls succeed.

```sh
(
  set -eu
  for image in pyewit pyewit-gateway pyewit-runner pyewit-sandbox-manager; do
    ref="ghcr.io/beakylabs/$image:0.3.0-dev.${SHA:?Set SHA to the full commit SHA}"
    docker buildx imagetools inspect "$ref"
    docker pull --platform linux/amd64 "$ref"
    docker pull --platform linux/arm64 "$ref"
  done
)
```

Use a new, dedicated Pyewit installation. Keep the project name and Coolify UUID stable. Previous preview storage is incompatible and is never imported. Do not reuse another product’s volumes, credentials or configuration. Choose [one Compose file](CONFIGURATION.md) at that same commit. The branch can advance while `develop` still points to an earlier approved publication. Docker Engine and Compose v2.24+ can run it on Linux amd64 or arm64 without the source tree or development tools. Set `PYEWIT_VERSION` to `0.3.0-dev.<full commit>`. The exact default `0.3.0` is reserved for a future release. For all three Web packages choose a unique `PYEWIT_PROXY_NETWORK` and follow [proxy setup](CONFIGURATION.md#proxy-network). Only set `PYEWIT_PROXY_EXTERNAL=true` for an existing dedicated network. For a fresh `platform.yaml` or `full.yaml` also provide a new private `PYEWIT_POSTGRES_PASSWORD`. Start with synthetic data only. See [Coolify and manual updates](CONFIGURATION.md#coolify-and-manual-updates) for the Git-based installation and the `develop` alias.

## Run a local node

Install Docker Engine with Compose v2.24 or newer. The local image build uses the [development tools](CONTRIBUTING.md). Use Linux amd64 or arm64, a local Docker daemon and a fresh checkout. Published images are not required. Run these commands from the repository root in one shell.

```sh
scripts/tools.sh
. ./scripts/env.sh
pyewit_env quick
export PYEWIT_IMAGE_PREFIX=localhost/pyewit-preview
export PYEWIT_VERSION=0.3.0
scripts/images.sh
docker compose -p pyewit-preview -f compose/node.yaml up --pull never -d
docker compose -p pyewit-preview -f compose/node.yaml logs
docker compose -p pyewit-preview -f compose/node.yaml restart
docker compose -p pyewit-preview -f compose/node.yaml stop
docker compose -p pyewit-preview -f compose/node.yaml down
```

Expect `started (process only)` for gateway, runner and sandboxmanager. Check the logs after stopping to see `stopped`. The containers expose no ports. The node example mounts no host paths or Docker socket. Choose a unique project name on a shared daemon. The example keeps project volumes.

## Try the interface

Use [the isolated browser preview](CONTRIBUTING.md#browser-preview) for a local walkthrough without a database. Choose **Aspetto** to try one of 18 presets, change four colors, share a theme code or change the interface density. Preview changes are local to the dialog. Save to persist them on this browser. The language selector takes effect immediately.

The default palette uses Porcellana in light mode and Grafite in dark mode. The anonymous page keeps its dark backdrop. Changing only the density keeps the current palette. Applying a preset code selects the same colors and mode as its button, even if the colors already match the preview. Other codes keep the current mode. Choose **Ripristina menta** and save to return to the default palette for that mode. The icon, font and brand assets ship with the application.

## Where to look

- [Configuration and operations](CONFIGURATION.md) describes the packages, settings and external database boundary.
- [Contributing and testing](CONTRIBUTING.md) covers setup, checks and interpreting reports.
- `cmd/` contains entry points. `internal/` holds service-specific configuration and the shared process lifecycle. `scripts/` provides build and quality commands. `tests/` exercises the executable and deployment boundaries.

[Apache License 2.0](LICENSE)
