r"""Why jobs were passed over, added up across runs.

Every `apply_jobs.py` run logs one aggregated line per run to
`logs/pass_reasons.jsonl`: how many jobs were skipped and why - not your
stack, experience out of band, location, already applied elsewhere,
duplicate listing under another id. This adds those counts up so a keyword
or a city worth adding shows itself, instead of scrolling terminal output
from a run that already finished.

    .venv\Scripts\python.exe tools\pass_reasons.py
    .venv\Scripts\python.exe tools\pass_reasons.py --days 7
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from refresher import applier  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=0,
                        help="only runs from the last N days (default: all-time)")
    parser.add_argument("--top", type=int, default=15,
                        help="how many reasons to show (default: 15)")
    args = parser.parse_args()

    rows = applier.read_pass_reasons()
    if not rows:
        print("\nNo runs have logged pass reasons yet - run apply_jobs.py "
              "(dry run is fine) first.\n")
        return 0

    if args.days:
        cutoff = (datetime.now() - timedelta(days=args.days)).isoformat()
        rows = [row for row in rows if row.get("at", "") >= cutoff]
        if not rows:
            print(f"\nNo runs in the last {args.days} day(s).\n")
            return 0

    totals: Counter[str] = Counter()
    for row in rows:
        totals.update(row.get("counts") or {})

    window = f"last {args.days} day(s)" if args.days else "all-time"
    total_passed = sum(totals.values())
    print(f"\n{len(rows)} run(s), {window}: {total_passed} job(s) passed over\n")
    for reason, count in totals.most_common(args.top):
        print(f"  {count:>5}  {reason}")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
