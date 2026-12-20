"""Test the job reader against a local mock listing.

Runs the real extraction script and the real config selectors, against markup
shaped like the captured Naukri page, so a JavaScript or selector mistake is
caught here instead of wasting a live run. Touches no job portal and no
account.

Run:  .venv\\Scripts\\python.exe tests\\e2e_probe.py
"""

from __future__ import annotations

import functools
import http.server
import socketserver
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from refresher import browser, jobs as jobs_reader, util  # noqa: E402

PORT = 8766
TESTS_DIR = Path(__file__).resolve().parent
PAGE_URL = f"http://127.0.0.1:{PORT}/mock_jobs.html"

EXPECTED_TABS = [
    ("Profile", 4),
    ("Applies", 2),
    ("Preferences", 1),
    ("You might like", 2),
]
# Two jobs are listed under two tabs each, so 9 reads collapse to 7 jobs.
EXPECTED_READS = 9
EXPECTED_JOBS = 7
EXPECTED_FIRST = {
    "id": "250826000001",
    "title": "Java Backend Developer",
    "company": "Acme Corp",
    "experience": "5-8 Yrs",
    "salary": "18-25 Lacs PA",
    "location": "Bengaluru",
    "posted": "2 Days Ago",
}


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def start_server() -> socketserver.TCPServer:
    handler = functools.partial(QuietHandler, directory=str(TESTS_DIR))
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def main() -> int:
    config = util.load_config()
    config["browser"]["profile_dir"] = "tests/.browser-profile-test"
    logger = util.setup_logging(verbose=False)
    jobs_cfg = jobs_reader.jobs_config(config)

    httpd = start_server()
    print(f"\nServing mock jobs page at {PAGE_URL}\n")

    # Scrolling is what makes this slow and it does nothing on a short mock
    # page, so switch it off for the test only.
    jobs_cfg = {**jobs_cfg, "scrolls": 0}

    try:
        with browser.browser_context(config, headed=False) as context:
            page = browser.blank_page(context)
            page.goto(PAGE_URL, wait_until="domcontentloaded")
            result = jobs_reader.collect_all_tabs(page, jobs_cfg, logger)
            # The apply flow will reach cards this way, so prove it resolves.
            locator_count = jobs_reader.card_locator(
                page, jobs_cfg, "250826000001"
            ).count()
    finally:
        httpd.shutdown()

    found = result["jobs"]
    print("tabs:")
    for tab in result["tabs"]:
        print(f"  {tab['label']:<18} advertised {tab['count']}  read {tab['read']}")
    print(f"\ndistinct jobs   {len(found)}")
    for job in found:
        print(f"  [{job['id']}] {job['title']} | {job['company']} | "
              f"{job['experience']} | {job['salary']} | {job['location']} | "
              f"via {', '.join(job['tabs'])}")

    by_id = {job["id"]: job for job in found}
    first = by_id.get(EXPECTED_FIRST["id"], {})
    tab_shape = [(tab["label"], tab["count"]) for tab in result["tabs"]]
    total_read = sum(tab["read"] for tab in result["tabs"])
    wrong_fields = [
        f"{field}: expected {value!r}, got {first.get(field)!r}"
        for field, value in EXPECTED_FIRST.items()
        if first.get(field) != value
    ]

    checks = [
        (
            tab_shape == EXPECTED_TABS,
            f"tabs wrong: expected {EXPECTED_TABS}, got {tab_shape}",
        ),
        (
            all(tab["read"] == tab["count"] for tab in result["tabs"]),
            "a tab read a different number of jobs than it advertised: "
            + str([(t["label"], t["count"], t["read"]) for t in result["tabs"]]),
        ),
        (
            total_read == EXPECTED_READS,
            f"expected {EXPECTED_READS} reads across tabs, got {total_read} "
            f"(the promo card without a job id may be leaking in)",
        ),
        (
            len(found) == EXPECTED_JOBS,
            f"expected {EXPECTED_JOBS} distinct jobs, got {len(found)}",
        ),
        (not wrong_fields, f"field extraction wrong -> {wrong_fields}"),
        (
            first.get("tabs") == ["Profile", "You might like"],
            f"cross-tab jobs must record every tab, got {first.get('tabs')}",
        ),
        (
            by_id.get("250826000003", {}).get("tabs") == ["Profile", "Applies"],
            "second cross-tab job recorded the wrong tabs: "
            f"{by_id.get('250826000003', {}).get('tabs')}",
        ),
        (
            all(job["id"] for job in found),
            "a job came back without an id, so it could not be clicked later",
        ),
        (
            locator_count == 1,
            f"card_locator matched {locator_count} elements, expected exactly 1",
        ),
        (
            all("Reviews" not in job["company"] for job in found),
            "the AmbitionBox reviews link was picked up as the company name",
        ),
    ]

    failures = [message for ok, message in checks if not ok]
    print("-" * 60)
    if failures:
        for message in failures:
            print(f"FAIL: {message}")
        return 1

    print(f"PASS: read all 4 tabs ({EXPECTED_READS} reads), collapsed them to")
    print(f"      {EXPECTED_JOBS} distinct jobs with every field and tab recorded,")
    print("      ignored the promo card, and located a card by job id.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
