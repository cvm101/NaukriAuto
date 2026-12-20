r"""Print the text of a resume PDF, so its details can be turned into answers.

Local only: reads the file, writes nothing, sends nothing anywhere.

Run:  .venv\Scripts\python.exe tools\read_resume.py "Your_Resume.pdf"
"""

from __future__ import annotations

import sys
from pathlib import Path

try:
    from pypdf import PdfReader
except ImportError:
    print("pypdf is missing. Install it with:")
    print("  .venv\\Scripts\\python.exe -m pip install pypdf")
    raise SystemExit(2)


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2

    path = Path(sys.argv[1])
    if not path.exists():
        print(f"no such file: {path}")
        return 1

    # A Windows console is cp1252, and resumes are full of arrows and dashes
    # it cannot encode. Replace those rather than dying on them.
    def emit(text: str) -> None:
        encoding = sys.stdout.encoding or "utf-8"
        sys.stdout.write(
            text.encode(encoding, errors="replace").decode(encoding) + "\n"
        )

    reader = PdfReader(str(path))
    for number, page in enumerate(reader.pages, start=1):
        emit(f"----- page {number} of {len(reader.pages)} -----")
        emit((page.extract_text() or "").strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
