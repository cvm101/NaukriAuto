#!/usr/bin/env bash
# View and edit the answer bank.
#
#   bash answers.sh                         what is filled in, what is not
#   bash answers.sh --fill                  fill empty ones interactively
#   bash answers.sh --set notice_period="60 days"
#   bash answers.sh --learn "question=answer"
#   bash answers.sh --skill "java=1 year 2 months"
#   bash answers.sh --absorb-seed           after a git pull: take new questions,
#                                           keep every answer you have given
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
export PLAYWRIGHT_BROWSERS_PATH="$ROOT/browsers"
"$ROOT/.venv/bin/python" "$ROOT/answer_bank.py" "$@"
