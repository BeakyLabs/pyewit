#!/bin/sh
set -eu
# Keep the linter's own lock. Its five-minute timeout starts after acquisition.
# Bound the whole invocation, including the wait, without retrying failures.
exec timeout --kill-after=5s 330s golangci-lint run --allow-serial-runners --timeout=5m "$@"
