#!/usr/bin/env bash
# Open a headed browser so you can sign in to Naukri (and Instahyre if enabled).
# Run once, then never again unless your session expires.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
export PLAYWRIGHT_BROWSERS_PATH="$ROOT/browsers"
"$ROOT/.venv/bin/python" "$ROOT/login_setup.py" "$@"
