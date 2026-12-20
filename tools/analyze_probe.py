"""Inspect a saved probe dump to work out how the job list is really built.

Answers the questions that decide the parsing strategy: are the cards in an
iframe, are they plain anchors under some other URL shape, or is the whole list
sitting in an embedded JSON blob that would be far more robust to read than the
DOM?

Run:  .venv\\Scripts\\python.exe tools\\analyze_probe.py
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEBUG_DIR = ROOT / "logs" / "debug"


def latest_dump() -> Path | None:
    dumps = sorted(DEBUG_DIR.glob("*-jobs-probe.html"))
    return dumps[-1] if dumps else None


def section(title: str) -> None:
    print(f"\n{'=' * 62}\n{title}\n{'=' * 62}")


def main() -> int:
    path = latest_dump()
    if path is None:
        print(f"No probe dump found in {DEBUG_DIR}. Run .\\probe.ps1 first.")
        return 1

    html = path.read_text(encoding="utf-8", errors="replace")
    print(f"\nAnalysing {path.name}  ({len(html):,} chars)")

    section("Frames")
    iframes = re.findall(r"<iframe\b[^>]*", html)
    print(f"iframe tags: {len(iframes)}")
    for tag in iframes[:5]:
        src = re.search(r'src="([^"]*)"', tag)
        print(f"  src={src.group(1) if src else '(none)'}")

    section("Anchors: where do links actually point?")
    hrefs = re.findall(r'<a\b[^>]*href="([^"]+)"', html)
    print(f"total anchors: {len(hrefs)}")
    shapes = Counter()
    for href in hrefs:
        cleaned = re.sub(r"^https?://[^/]+", "", href)
        parts = [p for p in cleaned.split("/") if p]
        shapes["/" + (parts[0] if parts else "")] += 1
    for shape, count in shapes.most_common(15):
        print(f"  {count:>5}x  {shape}")

    section("Anchors that look job-ish")
    joblike = [h for h in hrefs if re.search(r"job|jd|walkin", h, re.I)]
    print(f"count: {len(joblike)}")
    for href in joblike[:12]:
        print(f"  {href[:110]}")

    section("Most common class tokens")
    tokens = Counter()
    for value in re.findall(r'class="([^"]+)"', html):
        for token in value.split():
            tokens[token] += 1
    for token, count in tokens.most_common(30):
        print(f"  {count:>5}x  {token}")

    section("Embedded JSON payloads")
    scripts = re.findall(
        r'<script[^>]*id="([^"]+)"[^>]*type="application/json"[^>]*>',
        html,
    )
    print(f"json script tags by id: {scripts or '(none)'}")
    for marker in (
        "__NEXT_DATA__",
        "__INITIAL_STATE__",
        "__APOLLO_STATE__",
        "window.__",
        "jobDetails",
        "recommendedJobs",
        "jobId",
        "tupleId",
    ):
        print(f"  {marker:<20} {html.count(marker):>5} occurrences")

    section("Attributes that could carry a job id")
    for pattern in (
        r'data-[a-z-]*job[a-z-]*="[^"]{1,60}"',
        r'id="[^"]*job[^"]*"',
        r'href="[^"]*jobs?/[^"]{5,80}"',
    ):
        found = Counter(re.findall(pattern, html, re.I))
        print(f"\n  pattern {pattern}")
        for value, count in found.most_common(6):
            print(f"    {count:>4}x  {value[:100]}")
        if not found:
            print("    (none)")

    section("Sample card markup")
    # Third card, to skip any header element that shares the class name.
    positions = [m.start() for m in re.finditer(r'class="[^"]*jobTuple[^"]*"', html)]
    print(f"elements with a jobTuple class: {len(positions)}")
    if len(positions) >= 3:
        start = html.rfind("<", 0, positions[2])
        print(html[start:start + 3000])

    section("Apply affordances")
    for pattern in (
        r'type="checkbox"',
        r"tuple-check-box",
        r"multi-apply-button",
        r"apply-button",
        r"walkin",
        r"company-site",
    ):
        print(f"  {pattern:<22} {len(re.findall(pattern, html, re.I)):>5}")

    # Is the checkbox container ever populated, or filled in only on hover?
    boxes = [m.start() for m in re.finditer(r"tuple-check-box", html)]
    filled = [p for p in boxes if "></div>" not in html[p:p + 90]]
    print(f"\n  check-box containers: {len(boxes)}, non-empty: {len(filled)}")
    if filled:
        start = html.rfind("<", 0, filled[0])
        print(f"  first non-empty:\n    {html[start:start + 400]}")

    section("Tabs")
    for label in ("Applies", "Preferences", "You may like", "Profile"):
        hits = [m.start() for m in re.finditer(re.escape(label), html)]
        print(f"\n  {label!r}: {len(hits)} occurrences")
        for pos in hits[:2]:
            start = max(0, html.rfind("<", 0, pos - 200))
            print(f"    ...{html[start:pos + 220]}...")

    section("Keyword sightings")
    for keyword in (
        "job-listings",
        "srp-jobtuple",
        "jobTuple",
        "cust-job-tuple",
        "Apply",
        "saveJob",
        "No recommended",
        "no jobs",
        "Something went wrong",
        "login",
    ):
        print(f"  {keyword:<20} {html.count(keyword):>5}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
