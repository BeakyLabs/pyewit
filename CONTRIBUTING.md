# Contributing to ForgIA

Use a complete Git clone on Linux amd64 or arm64. Install Go 1.27.5, Python 3.11+, Git, curl, tar, GNU coreutils and Docker with the Compose plugin. The test account must be able to run Docker. Run only on a trusted local daemon. Commands below assume the repository root and an upstream `origin/develop/0.2.0`. A checkout without that ref can provide the verified development base commit as the last argument to `intermediate` or `preflight`.

```sh
export FORGIA_TOOLS="$HOME/.local/forgia-tools"
scripts/tools.sh "$FORGIA_TOOLS"
export PATH="$FORGIA_TOOLS:$PATH"
git config core.hooksPath .githooks
scripts/quality.sh quick
scripts/quality.sh intermediate
scripts/quality.sh preflight
```

The installer verifies SHA-256 digests from `scripts/tools.lock` for the installed architecture. Go resolves the pinned govulncheck module through its module checksum mechanism. Tool downloads, vulnerability databases and the PostgreSQL image require network access. No application credentials are needed. Keep tool binaries and caches outside the checkout.

## Checks

- Before commit, `quick` checks staged contents with Gitleaks and runs whitespace, gofmt, module tidiness, vet, golangci-lint including dupl and unused code, Ruff, workflow lint and duplication gates. Keep source and index consistent.
- Before a push, the hook checks the outgoing range and requires the checked-out tip. `intermediate` adds Go tests, isolated import graph violations, policy tests, builds and process checks. For a first push it compares with the previous development branch.
- `preflight` requires a clean checkout. It scans the tracked snapshot, runs intermediate checks, instruments isolated builds, tries deliberate defects and synthetic secret markers, builds local images and exercises all six packages. It creates temporary projects with dedicated volumes and removes only those projects and volumes. Local test images remain tagged for inspection.
- `scripts/secrets.sh history` scans all reachable history including removed files. Use a full clone with all branches and tags. The scan rejects shallow checkouts and uses `--all --diff-merges=first-parent` to traverse all refs, including both sides of merges. [Merge diffs](https://git-scm.com/docs/git-log) compare each merge with its first parent so that changes made during conflict resolution are visible. The [weekly job](.github/workflows/quality.yml) runs separately on the [default branch](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) on Mondays at 03:17 UTC with [full checkout](https://github.com/actions/checkout#usage) (`fetch-depth: 0`). Compare `reports/gitleaks-history-scope.txt` (HEAD, reachable commit count and local refs) with the branch and tag tips at checkout. Read the scan result in the job log and `reports/gitleaks-history.json`. The reachable count includes commits that may have no diff to scan. Resolve every finding before approval. Never commit real secrets. Additional exceptions require explicit maintainer approval and individual review.
- The [workflow](.github/workflows/quality.yml) uses the same scripts. Review only reports associated with the exact commit. The ignored `reports/` directory includes the commit ID, coverage, duplicate counts, redacted secret scans and full security reports. Protect reports against unauthorized access. Review report contents before sharing. Previous runs are retained locally under `.quality-*/`.

## Measurement

Application scope comprises `cmd` and `internal`. Report each component with its entry point and count shared code once. Go statement profiles come from covered binaries and `covdata`. Executable lines are distinct statement start lines from the Go AST mapped to profile blocks. Function counts come from function declarations and the function profile. For branches, a separate temporary build records both Boolean outcomes of each if condition and its short-circuit operands. Zero conditions means not applicable. This is separate from Go statement coverage. Extend the probe before adding unsupported control structures. All measurable counts must be complete before rounding. Test and build harness code is outside application coverage.

For duplication, scan Go files including Go tests with dupl and measure the union of lines in identical runs of at least 100 Go tokens across files or positions. Count both occurrences against their owning components. The denominator is all distinct token-bearing lines per component, excluding comments. The maximum is 0.5% for every component. No aggregate can override a failure.

## Security and changes

OSV-Scanner and Trivy block High and Critical findings. govulncheck blocks any reachable vulnerable symbol. Opengrep uses the repository rules and blocks ERROR. Preserve lower levels in the report. Missing, interrupted or failed scans block verification. Never print raw secret values.

Keep each executable independent. Shared code cannot import service code. Include a regression for each behavior change and test error paths without external accounts. Frontend, browser checks, worker execution, database migrations, backup and restore checks will accompany the relevant functionality. This preview has no user-facing HTTP endpoint.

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
