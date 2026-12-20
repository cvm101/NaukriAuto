r"""Print the markup around a radio option, from a stalled panel in the log.

The shape of that markup - what wraps the input, what is clickable, what is
hidden - is what decides why a click does not take.

Run:  .venv\Scripts\python.exe tools\dump_choice_html.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from refresher.applier import AUDIT_PATH  # noqa: E402


def main() -> int:
    rows = [json.loads(line) for line in
            AUDIT_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = [row for row in rows
            if "did not register" in json.dumps(row.get("unknown") or [])]
    if not rows:
        print("no stalled option question in the log")
        return 1

    html = (rows[-1].get("panels") or [{}])[-1].get("html") or ""
    found = re.search(r'type="radio"', html)
    if not found:
        print("no radio in that panel")
        return 1

    start = max(0, found.start() - 1200)
    end = min(len(html), found.start() + 1600)
    snippet = html[start:end]
    snippet = re.sub(r">\s*<", ">\n<", snippet)
    print(snippet)
    return 0


if __name__ == "__main__":
    sys.exit(main())
