r"""What did the drawer look like on a job the run reported as stalled?

Reads the panel HTML captured in the audit log and reports the state of any
radio or checkbox in it.

READ THE OUTPUT CAREFULLY. The panel is captured when the question is first
READ, before anything is clicked, so "unchecked" here is the state BEFORE the
answer - it is not evidence that a click failed. Two further caveats: a radio
ticked by script sets a DOM property that never appears in serialised HTML,
and the run's own verification reads that live property instead. Use this to
see the markup, not to judge whether an answer registered.

Run:  .venv\Scripts\python.exe tools\check_choice.py Infosys
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from refresher.applier import AUDIT_PATH  # noqa: E402

CONTROL = re.compile(r"<input[^>]*type=[\"'](?:radio|checkbox)[\"'][^>]*>", re.I)
CHECKED = re.compile(r"\bchecked\b", re.I)


def main() -> int:
    needle = (sys.argv[1] if len(sys.argv) > 1 else "").lower()

    rows = [json.loads(line) for line in
            AUDIT_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    if needle:
        rows = [row for row in rows
                if needle in json.dumps(row).lower()]
    if not rows:
        print(f"nothing in the audit log matching {needle!r}")
        return 1

    for row in rows[-3:]:
        print(f"\n{row.get('at', '?')}  {row['status']}  "
              f"{row.get('title')} @ {row.get('company')}")
        for question in row.get("unknown") or []:
            print(f"  unresolved: {question[:80]}")

        panel = (row.get("panels") or [{}])[-1]
        controls = CONTROL.findall(panel.get("html") or "")
        if not controls:
            print("  no radio or checkbox in the last panel captured")
            continue
        for control in controls:
            state = "CHECKED" if CHECKED.search(control) else "unchecked"
            print(f"  {state:<9} {control[:110]}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
