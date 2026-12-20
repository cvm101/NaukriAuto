#!/usr/bin/env bash
# Apply to matching Naukri jobs.
#
#   bash apply.sh              dry run: what it would do, nothing sent
#   bash apply.sh --apply      really apply
#   bash apply.sh --apply --limit 3
#   bash apply.sh --log
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
export PLAYWRIGHT_BROWSERS_PATH="$ROOT/browsers"
"$ROOT/.venv/bin/python" "$ROOT/apply_jobs.py" "$@"
