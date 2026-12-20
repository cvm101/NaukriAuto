#!/usr/bin/env bash
# Creates the virtual environment and installs Playwright + Chromium.
# Run once:  bash install.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
VENV="$ROOT/.venv"
PYTHON="$VENV/bin/python"

if [ ! -f "$PYTHON" ]; then
    echo "Creating virtual environment..."
    python3 -m venv "$VENV"
fi

echo "Installing Python packages..."
"$PYTHON" -m pip install --upgrade pip --quiet
"$PYTHON" -m pip install -r "$ROOT/requirements.txt"

# Keep the browser inside the project so the scheduled job and the terminal
# both resolve the same Chromium regardless of any environment variable.
export PLAYWRIGHT_BROWSERS_PATH="$ROOT/browsers"

echo "Downloading the Chromium browser Playwright drives..."
"$PYTHON" -m playwright install chromium

"$PYTHON" -c "import sys; sys.path.insert(0, '$ROOT'); from refresher.sync import ensure_merge_driver; ensure_merge_driver()"

echo ""
echo "Done. Sign in next:"
echo "  bash login.sh"
