r"""What happened today: what was applied to, and what is still waiting on you.

    .venv\Scripts\python.exe tools\today.py
    .venv\Scripts\python.exe tools\today.py 2026-08-26
    .venv\Scripts\python.exe tools\today.py --all

`--all` looks past today: every recurring question ranked by how often it has
stopped a run (teach the busiest one first, not just the newest), plus any
submitted answer that matched loosely enough to be worth a second glance.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from refresher import report  # noqa: E402


def main() -> int:
    args = sys.argv[1:]
    print()
    if args and args[0] in ("--all", "-a"):
        print(report.summarise_all())
    else:
        print(report.summarise(args[0] if args else None))
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
