"""Run the real job extractor against the last saved page dump, offline.

The mock page only proves the code works against markup we wrote ourselves.
This serves the actual captured Naukri HTML from disk and reads it with the
real config selectors, so selector changes can be validated without touching
the live site or the account.

Run:  .venv\\Scripts\\python.exe tools\\replay_dump.py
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

PORT = 8767
DEBUG_DIR = util.DEBUG_DIR


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main() -> int:
    dumps = sorted(DEBUG_DIR.glob("*-jobs-probe.html"))
    if not dumps:
        print(f"No dump found in {DEBUG_DIR}. Run .\\probe.ps1 first.")
        return 1
    dump = dumps[-1]

    config = util.load_config()
    config["browser"]["profile_dir"] = "tests/.browser-profile-test"
    logger = util.setup_logging(verbose=False)
    jobs_cfg = jobs_reader.jobs_config(config)

    handler = functools.partial(QuietHandler, directory=str(DEBUG_DIR))
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    print(f"\nReplaying {dump.name}\n")
    try:
        with browser.browser_context(config, headed=False) as context:
            page = browser.blank_page(context)
            # The saved page pulls in remote scripts and images that are either
            # gone or slow; the markup is already on disk, so don't wait on them.
            page.route("**/*", lambda route: (
                route.continue_() if "127.0.0.1" in route.request.url
                else route.abort()
            ))
            page.goto(f"http://127.0.0.1:{PORT}/{dump.name}",
                      wait_until="domcontentloaded")
            # Tabs are read statically: the saved page has no working scripts,
            # so they cannot be clicked here, only parsed.
            tabs = jobs_reader.read_tabs(page, jobs_cfg)
            payload = jobs_reader.collect_jobs(page, jobs_cfg, logger, scroll=False)
    finally:
        httpd.shutdown()

    print("tabs parsed from the real page:")
    for tab in tabs:
        active = "  <- active" if tab["active"] else ""
        print(f"  id={tab['id']:<14} {tab['label']:<18} count={tab['count']}{active}")
    if not tabs:
        print("  (none parsed - the tab selectors need updating)")
    print()

    found = payload["jobs"]
    print(f"card elements matched: {payload['cardsSeen']}")
    print(f"jobs read:             {len(found)}\n")
    for job in found[:10]:
        print(f"  [{job['id']}] {job['title'][:58]}")
        print(f"      {job['company'][:30]:<30} | {job['experience']:<10} | "
              f"{job['salary']:<16} | {job['location'][:28]}")

    empty = {
        field
        for field in ("title", "company", "experience", "salary", "location", "posted")
        if not any(job.get(field) for job in found)
    }
    print("-" * 60)
    if not found:
        print("FAIL: no jobs read from real markup - selectors are wrong.")
        return 1
    if empty:
        print(f"FAIL: these fields were empty for every job: {sorted(empty)}")
        return 1
    print(f"PASS: read {len(found)} jobs from the real captured page.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
