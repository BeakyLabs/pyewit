# Contributing to Pyewit

## Development setup

Use a trusted, full clone on Linux amd64 or arm64, a writable user home outside the checkout, Git with worktree configuration and support for this repository's object format, Python 3.11+, curl, CA certificates, GNU tar, gzip, GNU timeout and standard Linux utilities. Use your own account. No administrator access, shell profile edits or IDE settings are needed. The tools below are for contributions. See the [README](README.md) for running the product.

Run this once from the root of each development worktree.

```sh
scripts/setup.sh
```

Setup checks for conflicting hooks before installation. It reuses verified tools, activates the tracked hooks and runs `scripts/doctor.sh`. A relative `core.hooksPath=.githooks` already in use is preserved. If Git has no active hook path, setup enables native worktree configuration when safe and sets the path only in this worktree. It stops on custom paths, existing executable hooks in the default location or incompatible shared settings. Review those settings with their owner. Keep all existing protections.

Use ordinary `git commit` and `git push`. For a branch with no upstream, use **Publish Branch** in VS Code or `git push -u origin <current-branch>` once. The first publication requires `origin/develop/0.2.0` locally. Check it with `git rev-parse --verify origin/develop/0.2.0`. Setup leaves remotes, upstreams and push preferences untouched.

### VS Code and Remote SSH

Open the correct worktree and select its branch in Source Control. Run setup with the account that runs Git, on the Linux host for Remote SSH. Restarting a terminal or exporting variables is unnecessary.

To test a real client, use a regular Linux account and a trusted complete clone at the commit under review. Run `python3 -B tests/editor.py local` from that clone on the Linux desktop. For Remote SSH connect to a Linux host in VS Code and run `python3 -B tests/editor.py ssh` there. Each command creates a dedicated workspace and its only destination, a local bare repository. It installs or reuses the verified tools, runs doctor, checks the destination and stages a harmless edit. The repository has no GitHub remote. Use the printed workspace only for the test. Avoid concurrent Git operations and keep the editor's automatic push disabled for the session.

Open the printed folder in the selected client. In its integrated terminal run `python3 -B tests/editor.py watch`. Leave it running. Wait for each prompt before using Source Control.

1. Enter a message and **Commit** the staged edit.
2. Select **Publish Branch** to `origin`. Cancel if prompted to publish to a hosting service.
3. Enter another message and **Commit** the second staged edit.
4. Choose **Push**. Leave the temporary Go file unstaged. Expect a type error. The observer checks the unchanged remote tip and removes just its own probe.
5. On the next prompt choose **Push** again. Wait for confirmation and close the temporary window.

The observer verifies both published tips and hook status, saves a small result JSON next to the temporary directory and removes the disposable checkout and bare repository on success. Extra changes can block cleanup. The shared tool installation remains available. Record the VS Code version, session type, test SHA and outcome. Check **Git: Show Git Output** for errors. The result file alone cannot prove which UI was used. `python3 -B tests/editor.py simulate` tests the observer with command-line Git using a separate throwaway session.

### Tool lifecycle

- `scripts/tools.sh` installs the same locked tools for setup and CI. The Go version must match `go.mod`. SHA-256 checks precede extraction of Go and release assets. Go installs the pinned govulncheck module with checksum verification. The installer checks the embedded module version and checksum. It records local fingerprints for the Go distribution and tools. Protect your home and installation receipts.
- `scripts/env.sh` selects the matching bundle and checks integrity and versions before use. Tools live in `~/.local/share/pyewit/<key>`. Build, module and lint caches use `~/.cache/pyewit/<key>`. The key includes Linux architecture, Go version and the lock digest. Verified downloads are reused by architecture and digest. Keep these directories outside the checkout.
- Run `scripts/doctor.sh` for diagnostics. After a lock update run `scripts/setup.sh` again. If a check reports damage, move the indicated bundle or cached asset aside, review the cause and repeat setup. Missing tools and failed checks block the operation. Setup needs network access for uncached assets and Go modules. Hooks never install tools. Go toolchain switching, module fetching and VCS downloads are disabled during local checks. Run setup again after module changes. It downloads the pinned PostgreSQL driver from the Go module proxy and checks the module cache. Git transport, the full security preflight, vulnerability databases and container image pulls can require network access.
- To retire a worktree, `scripts/setup.sh --remove` removes only the hook activation owned by this setup. It retains existing hook paths, the Git worktree extension and shared downloads. Use the paths printed by doctor to retire a specific bundle and its matching cache only after all checkouts using that key have been retired. Never delete the shared parent directory to remove a single version.

### Reproduce the checks

```sh
scripts/quality.sh quick
scripts/quality.sh intermediate
. ./scripts/env.sh
pyewit_web_env
web/node_modules/.bin/playwright install chromium --only-shell
scripts/quality.sh preflight
python3 -B tests/environment.py
```

Run the environment test as an unprivileged user after committing. It copies the verified bundle to a temporary home, uses a complete standalone clone of HEAD, exercises both hooks and pushes only to a temporary local bare repository. Use `--cold` for an explicit fresh installation with downloads. The full preflight also requires a trusted local Docker daemon and Compose v2.24+. If the previous development ref is missing, supply its verified commit as the last argument to `intermediate` or `preflight`.

The quick hook reads the actual index blobs and tracked working files. Intermediate and CI preflight also scan the selected commit, including hidden paths, binary content and the checks themselves. The build scans all four executables and the site. Keep the eight incompatible database inputs in Pyewit SQL, pinned by the test manifest and loaded directly without rewriting.

### Git fixture isolation

Git exports repository locations to hooks. In a linked worktree, changing the child process directory alone can leave Git pointing at the calling worktree. Use `tests/git_lab.py` for disposable repositories, including setup and indirect subprocesses. Clear inherited Git settings only for those children, verify the expected root, administration paths, index and file-only destination before writes, and leave the calling hook's own checks in their original context.

The environment test runs real pushes from a standalone clone and a linked worktree. Each must reject the same tip twice at the policy stage and accept it after the deliberate error is removed. It checks both worktrees, identity, configuration, local refs, hooks, logical index, files, remote and expected tracking updates. A stdin-only invocation of the hook cannot cover the exported Git environment.

## Checks

- Before commit, `quick` checks staged contents with Gitleaks and runs whitespace, gofmt, module tidiness, vet, golangci-lint including dupl and unused code, Ruff, workflow lint and duplication gates. The web check also runs vue-tsc, ESLint with SonarJS, Stylelint, Prettier, Knip, generated token checks, component and translation guards and jscpd. Keep source and index consistent.
- Before a push, the hook checks the outgoing range and requires the checked-out tip. `intermediate` adds Go tests, isolated import graph violations, policy tests, builds and process checks. For a first push it compares with the previous development branch. Both range and history scans use `--diff-merges=first-parent` and follow every parent. Run `python3 -B tests/merge_scan.py` to test changes found only in a merge or its second parent, even with identical endpoints. The clean control also checks that unrelated refs stay outside the outgoing range. After committing, add `--clean-preflight` to exercise a clean merge through the pre-push hook and full preflight in a temporary clone with Docker. This test never pushes.
- `preflight` requires a clean checkout. It scans the tracked snapshot, runs intermediate checks, instruments isolated builds, tries deliberate defects and synthetic secret markers, builds local images and exercises all six packages. It creates temporary projects with dedicated volumes and removes only those projects and volumes. Local test images remain tagged for inspection.
- `scripts/secrets.sh history` scans all reachable history including removed files. Use a full clone with all branches and tags. The scan rejects shallow checkouts and uses `--all --diff-merges=first-parent` to traverse all refs, including both sides of merges. [Merge diffs](https://git-scm.com/docs/git-log) compare each merge with its first parent so that changes made during conflict resolution are visible. The [weekly job](.github/workflows/quality.yml) runs separately on the [default branch](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) on Mondays at 03:17 UTC with [full checkout](https://github.com/actions/checkout#usage) (`fetch-depth: 0`). Compare `reports/gitleaks-history-scope.txt` (HEAD, reachable commit count and local refs) with the branch and tag tips at checkout. Read the scan result in the job log and `reports/gitleaks-history.json`. The reachable count includes commits that may have no diff to scan. Resolve every finding before approval. Never commit real secrets. Additional exceptions require explicit maintainer approval and individual review.
- The [workflow](.github/workflows/quality.yml) uses the same scripts. Review only reports associated with the exact commit. The ignored `reports/` directory includes the commit ID, coverage, duplicate counts, redacted secret scans and full security reports. Protect reports against unauthorized access. Review report contents before sharing. Previous runs are retained locally under `.quality-*/`.

The preflight deliberately creates an unmatched lint path in an isolated copy. The real linter returns zero with exactly one warning and no issues. Both quick and preflight must still reject it. Separate fixtures check an unused local module, an unused function and duplicated Go test lines in one component below the aggregate threshold. None of these fixtures changes the tracked configuration.

For image upload tests, inspect `reports/image-{normal,coverage}-{encode,decode,reject}.json` even on failure. The ordered events distinguish a missed pointer release from a rejected form or a pending image conversion. A successful test holds the operation through a second save attempt and context disposal, then waits for the original handler to settle. The reports contain only fixed event names and a completion flag. Keep user input, file contents and browser snapshots out of these diagnostics.

The identity checks cover tracked paths and content, generated executables and the Web bundle. Only the original migration fixtures (pinned by file digest) and the precise SQL test adapter are historical. The browser tests assert the visible and accessible product name. Publication tests check all four workflow conditions, repository, branch, image set and registry scopes without contacting a registry.

## Measurement

Run `python3 -B tests/host_paths.py` from the repository root before considering host storage ready. This offline probe checks service mount origins, fixed targets and access with defaults, empty values, individual and combined overrides for all six packages. It currently fails on missing host binds. A successful preflight alone does not clear this installation blocker. No daemon or existing installation is needed for the probe.

Go application scope comprises `cmd` and `internal`. Report each component with its entry point and count shared code once. Go statement profiles combine covered binaries and the PostgreSQL integration test executable through `covdata` in set mode. The test binary alone exercises only part of the application. Executable lines are distinct statement start lines from the Go AST mapped to profile blocks. Function counts come from function declarations and the function profile. For branches, a separate temporary build records both Boolean outcomes of each if and counted loop condition and its short-circuit operands. Zero conditions means not applicable. This is separate from Go statement coverage. After preflight, rerun `python3 -B tests/reports.py` in the same checkout to validate its reports. When Go is absent from the shell path, the check loads the verified local tools offline. The final check recomputes expected counts from the Go syntax trees, sums both columns per metric and checks the Go profile and function listing. A zero denominator is valid only for a branch metric without conditions. Extend the probe before adding unsupported control structures. All measurable counts must be complete before rounding. Test and build harness code is outside application coverage.

SQL scripts are exercised on both real database configurations. Go metrics cannot measure SQL branches. Keep versioned scripts immutable, append each new script in the owning scope and exercise the old prefix, a new installation, rejection and recovery. The Platform database boundary owns the driver. Domain modules must use a scoped transaction, apply their own permissions and write only their own tables.

The full preflight requires rootful Docker Engine on Linux with reachability from the host to isolated bridge addresses. It never needs a database URL from the operator. Run the scale check alone after setup with the following commands.

```sh
. ./scripts/env.sh
pyewit_env quick
python3 -B tests/postgres.py
```

This uses an ephemeral database and 48 workers, tests 100, 500 and 1,000 schemas, checks history and a skewed write load and recovers a single incompatible schema. For the two database modes and the combined coverage report use `python3 -B tests/metrics.py` in the same shell. The database suite runs real concurrent sessions with a held row lock, an open cursor, SQL and driver statements, an interrupted fence and a prepared two-phase transaction. It tests login and master key rotation, revoked access, an actual registry dump and isolated restore with matching and mismatched keys. Disposable clusters enable eight prepared transactions. The external integration and Compose tests use a short-lived TLS certificate for the external service and probe network access from the excluded services. Allow enough disk space for the Docker images and temporary clusters. Never pass a real cluster to the test executable.

### Migration compatibility tests

The production migration lists start with one global and one organization script. From the first supported release, preserve every distributed script and checksum and append changes in order. A development commit by itself does not establish a supported release. Never add an experimental conversion path to the shipped lists.

The integration suite in `tests/metrics.py` runs each scenario on a separate disposable cluster in both database modes. The test executable reconstructs earlier histories using `internal/platform/testdata/preview` and compares state before and after rejection. Other tests pass synthetic increments to the production migration engine and interrupt it between organizations. They cover normal recovery, independent permission withdrawals and rejection of shortened or modified script lists. The build check in `tests/process.py` inspects the Platform executable for the expected baseline and excludes experimental scripts and test markers.

For duplication, scan Go files including Go tests with dupl and measure the union of lines in identical runs of at least 100 Go tokens across files or positions. Count both occurrences against their owning components. The denominator is all distinct token-bearing lines per component, excluding comments. The maximum is 0.5% for every component. No aggregate can override a failure.

## Security and changes

OSV-Scanner and Trivy block High and Critical findings. govulncheck blocks any reachable vulnerable symbol. Opengrep uses the repository rules and blocks ERROR. Preserve lower levels in the report. Missing, interrupted or failed scans block verification. Each entry in `security.json` records the process exit code, SHA-256 digest of the original report and policy result. The final gate rereads all eight files and recomputes the verdict, including source and image checks. OSV exit 1 requires identified vulnerabilities with matching groups. Exit 0 accepts empty results for a module with no dependencies. A digest ties the summary to its file. Use the artifact digest from Actions to check the archive itself. Never print raw secret values.

Keep each executable independent. Shared code cannot import service code. Include a regression for each behavior change and test error paths without external accounts. Frontend, browser checks, worker execution, backup and restore checks will accompany the relevant functionality. This preview has no user-facing HTTP endpoint.

## Historical secret scan

The five entries in [the fingerprint file](.gitleaksignore) apply to individual historical occurrences. Each identity includes the full commit hash, path, rule and starting line. The original commits remain intact. There are no path or rule exclusions.

| Commit | Test location | Reason |
|---|---|---|
| bc6b39066be0 | tests/unit/diagnostics.test.mjs 515–517 | Two simulated PEM blocks test redaction |
| d8f155e9fa49 | tests/unit/diagnostics.test.mjs 497 | Simulated Atlassian token tests redaction |
| d8f155e9fa49 | tests/unit/keyring.test.ts 87 | Constant HKDF salt in the key rotation fixture |
| d8f155e9fa49 | tests/integration/api/hardening.ts 45 | Same salt in the legacy data fixture |
| 3a3d5ff0b8eb | tests/unit/diagnostics.test.mjs 290 | Simulated API key tests redaction |

From a complete clone, run `python3 tests/history.py` after committing. It compares all reachable commits with and without the five entries in a temporary local clone. It also removes one entry at a time and exercises both hooks and the preflight with fresh synthetic inputs, including the same path, rule and line in a different commit. It also checks detection on a remote branch, a tag, a second parent and the merge itself outside HEAD. A shallow checkout must fail before scanning. It never pushes. The ordinary preflight and the separate periodic history scan keep their own scopes.

## Fresh Linux x64 installation

Quality runs its ordinary preflight on pushes, pull requests and manual runs. The weekly event keeps its separate history scan. The extra `cold-setup-amd64` job uses a new Linux x64 runner with read-only permissions. On a manual run, check `cold_amd64` to request it. Leaving the box unchecked runs the ordinary x64 checks without preparing native archives. On push or pull request the [selector](scripts/cold.py) defines the path list in one place. It covers the installation, hooks and their dependencies, including the code they compile and exercise, test harness, configuration and workflow. Documentation-only changes can skip the extra installation.

The selector checks every commit since the previous push tip or the pull request merge base, including deletions, both sides of renames and reverted changes. Missing bases, rewritten push history or uncertain ranges trigger the test. The selection log records the reason without file names. The job summary records the event, commit, architecture, user ID, requested mode and outcome. Require a successful job and `cold=True` in the test log. The fresh test creates an empty home, rejects a corrupt download, installs from the lock, checks reuse and exercises Git only against a local bare remote. A failed installation fails Quality.

## Concurrent checks and failure evidence

Run concurrent preflights in distinct complete checkouts with independent homes, caches and Docker projects. Do not share a checkout's reports or binaries. The linter retains its native lock. The wrapper waits serially, keeps the five-minute lint timeout and caps the entire invocation at 330 seconds with a five-second termination grace period. No automatic retries. The negative suite holds a private lock for six seconds to verify that lint waits and still runs.

An unexpected subprocess result in a probe is reported as a bounded JSON record on failure and saved under `reports/failure-<run>.jsonl` in the invoking checkout when writable. It includes a test ID, execution ID, stage, tool, commit if available, elapsed milliseconds, exit status and recognized diagnostic fragments only. Unknown output stays private. A missing process has a null status. The latest status per quality level is written to `reports/quality-<level>.txt`. These observations supplement the required scanner reports. They never turn a failed check into a pass.

## Browser preview

Use the verified setup above. Node 24.16.0 and the dependencies from `web/package-lock.json` are development tools. The installer verifies the Node archive for the current architecture and runs npm ci with lifecycle scripts disabled. The per-user web bundle under `~/.local/share/pyewit/web-*` is keyed by the archive digest, manifest and lock. A worktree-local symlink selects the dependency tree. Checks verify file fingerprints and symlink targets. Nuxt UI writes templates to the ignored `web/.nuxt-ui` in the current checkout. Run setup again after dependency changes. Before removing an old cache, verify that no other checkout links to it. Removing hooks leaves the cache and other worktrees intact.

From the repository root run the following in a fresh shell. Use a private browser profile and synthetic data.

```sh
. ./scripts/env.sh
pyewit_web_env
cd web
npm run lab
python3 -m http.server 39188 --bind 127.0.0.1 --directory dist-lab
```

Open [the component lab](http://127.0.0.1:39188/) and use Elenco, Modulo and Notifiche. Try the search field, row action menu, image crop and context switch. The account and records are synthetic. Reload to reset the records. Language, sidebar and appearance use their own lab cookie names. Stop the server with Ctrl+C. To view the anonymous product page, build with `npm run build` and serve `dist` on loopback. Only this build enters the Platform image. No external runtime asset service is needed.

Vue components in `web/app` consume App controls, design roles and central variants. Change palettes or sizes under `web/shared/appearance`, then run `npm run ds:generate` in `web`. Use Italian source messages and the English catalog in `web/shared/en.json`. Keep translated parameters identical. UI tests use Chromium and the two loopback ports 39186 and 39187. Preflight needs the Chromium headless shell for the locked Playwright version and its Linux system libraries. CI installs these explicitly. The Git hooks never download browsers.

Preflight runs the regular builds and Playwright, then separate Istanbul builds of both entries. The application scope includes all TypeScript and Vue modules under `web/app` and TypeScript under `web/shared`. The Vite plugin measures generated JavaScript including render functions. Standalone build configuration, test fixtures and third-party packages are outside that scope. Inspect `reports/web/generated` for line locations. The gate requires every source file and all measured lines, statements, functions and branches per file and in total. Web duplication includes tests, tooling and styles, with a maximum of 0.5%. Security checks include the npm lock and web sources. Screenshots in `reports/screens` cover mobile and desktop. Review them manually alongside keyboard navigation, zoom, focus, contrast and motion settings.

## Compose and development distribution

Edit `compose/node.yaml`, the service definitions in `compose/platform.yaml`, `compose/platform-external-db.yaml` and the canonical bootstrap files. Run `python3 scripts/packages.py --write` to embed the database entrypoint and update the derived packages. Quick checks reject drift. The consumer needs only the selected definition and runtime variables. Keep the four image names in discovery, scan, packaging and Compose checks synchronized.

The Compose preflight checks all six resolved models, project isolation, no published ports and the [proxy network](CONFIGURATION.md#proxy-network). It checks that Sandbox Manager has no network attachment and verifies the loopback interface in its network namespace at startup, restart and recreation. It exercises a peer on the network, rejects a missing external network, switches back to managed mode and verifies persistence. All networks are disposable test resources. Live TLS routing and deployment-manager behavior need a separate check.

Build on a trusted, disposable native Linux host with rootful Docker Engine and Buildx (tested with 0.39.1). The daemon needs registry access for the [BuildKit image pinned by multi-platform digest](scripts/images.py). The [docker-container driver](https://docs.docker.com/build/builders/drivers/docker-container/) runs a privileged worker. Keep production credentials and untrusted workloads off that host. Each invocation creates a distinct builder with networking disabled, checks its driver and BuildKit version, and removes it on exit. It leaves the selected builder and daemon settings alone. After interruption check for an orphaned builder before retrying. Never fall back to the default exporter.

Preflight compiles all four roles twice. Each build bypasses the Docker cache, uses the commit time and [rewrites timestamps](https://github.com/moby/buildkit/blob/master/docs/build-repro.md) in an explicit [local Docker archive](https://docs.docker.com/build/exporters/oci-docker/). Separate validation and loading avoid automatic unpack during export. This also normalizes directories created by the builder. `reports/images-1.json` and `reports/images-2.json` record the stage, engine, storage and builder information and hashes of inputs, binaries, configuration, history, layer timestamps, uncompressed layers and OCI manifests. Check the last stage on failure. A pending attempt has no result. Compare both reports within one native job. Archive framing and the local tag are outside the OCI manifest.

Every rebuilt ID must match on that engine. Classic storage can identify the configuration while [containerd](https://docs.docker.com/engine/storage/containerd/) can identify the manifest. Each ID must resolve to the validated content. Preflight checks the actual containers, Trivy image IDs and ordered layer digests and verifies the local tags between stages. Eligible jobs retain the second export and revalidate it after the scans. Publication checks the original manifest and compressed blobs again and uses those exact bytes. Different toolchains or dependency paths can still change web output names. Any difference in published content under the same exact tag is a conflict.

Compose tests build an independent `local-fixture` image for each role with the same pinned worker and explicit export as the candidates. The daemon's built-in builder can turn `COPY --chmod=a=rX` into mode 0444 on directories, blocking traversal by non-root users. Compare `reports/fixture-builder.json` with the environment in `images-2.json`. Use the verified build scripts for local previews.

For `full`, `platform` and `platform-external-db`, preflight checks the live site both before and after the image switch. Each check uses the current container address, compares every published file with the local bundle and checks denied paths and security headers. Inspect `reports/site-<package>-first.json` and `reports/site-<package>-final.json` for the stage, image ID, user, public directory and file modes, ownership, hashes and HTTP statuses. File and request keys are SHA-256 hashes of the URL path including its leading slash. For example, use `printf %s / | sha256sum` for the home page. A successful health check alone cannot certify the bundle.

Only [Publish development](.github/workflows/publish.yml) can publish from the tip of `BeakyLabs/pyewit` on `develop/0.3.0`. Restrict changes to this branch, workflows and package write access to trusted maintainers. Require review before integrating external contributions. Allow the repository's Actions token to write the four development packages. Check organization rules for Actions and package creation, repository links and permissions on existing packages. [GitHub Container Registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry) starts new packages private by default. An administrator must review and enable public visibility for each before anonymous pulls. Do not expose private images, supply a personal token, or configure a deployment webhook.

Quality has read access only. Pushes to this branch run native Linux amd64 and arm64 preflights and environment tests. The selector and any selected cold installation must pass. Only successful native jobs save their tested images for one day. For fresh evidence on the same tip, start **Quality** on that branch with **cold_amd64** checked. Require both native jobs and a successful `native-ready` in one attempt. A partial retry is insufficient.

Before enabling publication, drain older workflows and prevent legacy reruns with write access. Protect both main and the development branch against deletion and force pushes with active rulesets without bypasses. Configure [environment](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments) `ghcr-development` with only the exact development branch, a single required reviewer (MarcoCastano), self-review allowed and administrator bypass disabled. Check effective settings in the UI. Keep repository Actions variable `PYEWIT_VERIFIED_SHA` absent until independent compliance checks pass. An administrator then sets it to the full verified tip. This records a human decision. Cancel pending requests before revoking it since running workflows can retain old values.

MarcoCastano starts **Publish development** on the development branch with the full SHA, Quality run ID and attempt. Inspect the summary, approvals required, artifacts, expiry and digests before approving. Reject any discrepancy. Only the protected job requests package write access. It checks the approval record and reviewed evidence again, downloads by artifact ID with strict digest matching and verifies tested image IDs, SHA, roles, architectures and layer digests. It creates OCI indexes without executing artifacts. The ephemeral token goes to GitHub and GHCR only. The summary records the source, index and native manifest digests. The [operator guide](CONFIGURATION.md#verify-and-recover-an-update) describes how to confirm the running version. These checks trust GitHub, administrators and the workflow source. A writer could change the workflow, and missing environment protection can expose job credentials before a script stops.

The [OCI upload session](https://github.com/opencontainers/distribution-spec/blob/main/spec.md#post-then-put) supplies the destination. The client resolves relative references against the opening request and accepts absolute HTTPS URLs only at the GHCR origin. It preserves the path and query bytes and appends one digest. It rejects ambiguous references, redirects and conflicting digests. An `upload location` error occurs before sending that blob. A `blob location`, digest or length error can occur after storage. Check the reported category and HTTP status where available. Never log session URLs, raw headers, response bodies or credentials.

After an uncertain write, keep the full set on hold. During a new authorized run, the client checks storage at the canonical blob address and verifies the digest and size. Missing content requires a fresh session. Never replay a previous session URL. Run `python3 -B -m unittest discover -s tests -p test_registry.py` for offline HTTP framing, rejection and recovery tests.

Keep this workflow the only writer. A [serialized job](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency) checks the branch tip before writes and after promotion. Identical exact tags are reusable. Any conflicting `0.3.0-dev.<full commit>` blocks promotion. Never overwrite or delete conflicting tags. Inspect the provenance, correct the cause and use a new reviewed commit. Registry writes and Git pushes have no shared transaction. A timeout, canceled run, network fault or newer push can leave partial tags. Never deploy from a failed, pending or superseded run. All exact indexes and child manifests must read back before `develop` can move. Platform moves last. Compare every digest and require the final successful run at the current tip. If uncertain, suspend alias consumption and stay on the last known complete compatible exact set. To recover a transient error start a fresh request and review for the current trusted tip. Publication re-runs are denied. Refresh Quality first if evidence expired. The `develop` alias denotes the last approved publication and can lag behind Git. Reconcile all four aliases before resuming. No stable tags, releases or deployment operations are part of Quality.

Storage tests require isolated local Docker with ordinary local volumes, Linux ownership and flock. Coverage executes the shared test binary in a networkless container with disposable tmpfs and restricted capabilities. Compose tests operate on randomly generated synthetic projects, including loss, reassignment, rotation and cold recovery. Never supply production volumes or credentials.
