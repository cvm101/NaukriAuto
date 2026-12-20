"""Git merge driver for the answer bank.

Installed locally by ensure_merge_driver(). Git calls this with the ancestor,
our file, and their file. The combined JSON is written back over our file and
a zero exit tells git the conflict is resolved.

During a rebase git swaps the sides: the file it calls "ours" is the branch
being replayed onto, and "theirs" is the local commit. Clash winners follow
the local copy in both cases. Questions and skills are still united either way.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from refresher.sync import combine_text, rebase_in_progress  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 3:
        print("usage: merge_driver.py <base> <ours> <theirs>", file=sys.stderr)
        return 1
    base_path, ours_path, theirs_path = (Path(args[0]), Path(args[1]), Path(args[2]))

    def read(path: Path) -> str | None:
        if not path.exists() or path.stat().st_size == 0:
            return None
        return path.read_text(encoding="utf-8", errors="replace")

    # Rebase labels the commit being replayed as "theirs". That commit is the
    # local work, so it wins when one field was edited on both sides.
    local_is_theirs = rebase_in_progress(Path.cwd())
    base_text, ours_text, theirs_text = read(base_path), read(ours_path), read(theirs_path)
    if local_is_theirs:
        rendered, _clashes = combine_text(base_text, theirs_text, ours_text)
    else:
        rendered, _clashes = combine_text(base_text, ours_text, theirs_text)
    if rendered is None:
        return 1
    ours_path.write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
