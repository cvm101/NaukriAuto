"""End-to-end test of the refresh flow against a local mock profile page.

Touches no job portal and no account. It loads the real Naukri selector list
from config.json and points it at a locally served page with equivalent markup,
then runs the actual refresh_site() twice to prove the edit applies, verifies on
reload, and reverses itself on the following run.

Run:  .venv\\Scripts\\python.exe tests\\e2e_mock.py
"""

from __future__ import annotations

import functools
import http.server
import socketserver
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from refresher import browser, util  # noqa: E402
from refresher.site import refresh_site  # noqa: E402

PORT = 8765
TESTS_DIR = Path(__file__).resolve().parent
PAGE_URL = f"http://127.0.0.1:{PORT}/mock_portal.html"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def start_server() -> socketserver.TCPServer:
    handler = functools.partial(QuietHandler, directory=str(TESTS_DIR))
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def build_site() -> dict:
    """Real selectors from config.json, aimed at the mock page."""
    site = dict(util.load_config()["sites"]["naukri"])
    site["label"] = "MockPortal"
    site["profile_url"] = PAGE_URL
    site["login_url"] = PAGE_URL
    return site


def check_failure_paths(page, site: dict, logger) -> list[tuple[bool, str]]:
    """A redesigned page and an expired session must report, not crash."""
    results = []

    redesigned = dict(site, profile_url=f"http://127.0.0.1:{PORT}/bare.html")
    before = len(list(util.DEBUG_DIR.glob("*.png"))) if util.DEBUG_DIR.exists() else 0
    try:
        refresh_site(page, redesigned, logger)
        results.append((False, "redesigned page did not raise SelectorMiss"))
    except util.SelectorMiss as exc:
        results.append((True, ""))
        after = len(list(util.DEBUG_DIR.glob("*.png")))
        results.append(
            (after == before + 1, f"expected 1 new debug screenshot, saw {after - before}")
        )
        print(f"\n[redesign] reported: {exc}\n")
    except Exception as exc:
        results.append((False, f"redesigned page raised {exc!r} instead of SelectorMiss"))

    expired = dict(site, profile_url=f"http://127.0.0.1:{PORT}/login_stub.html")
    try:
        refresh_site(page, expired, logger)
        results.append((False, "expired session did not raise SessionExpired"))
    except util.SessionExpired as exc:
        results.append((True, ""))
        print(f"\n[expired] reported: {exc}\n")
    except Exception as exc:
        results.append((False, f"expired session raised {exc!r} instead of SessionExpired"))

    return results


def read_display(page, site: dict) -> str:
    shown, _ = util.first_visible(page, site["selectors"]["display_text"], 5000)
    assert shown is not None, "mock page never rendered the headline"
    return shown.inner_text().strip()


def main() -> int:
    logger = util.setup_logging(verbose=True)
    site = build_site()

    config = util.load_config()
    # Separate browser profile so the test never disturbs the real saved session.
    config["browser"]["profile_dir"] = "tests/.browser-profile-test"

    httpd = start_server()
    print(f"\nServing mock portal at {PAGE_URL}\n")

    try:
        with browser.browser_context(config, headed=False) as context:
            page = browser.blank_page(context)

            # Start from a known state regardless of earlier test runs.
            page.goto(PAGE_URL, wait_until="domcontentloaded")
            page.evaluate("localStorage.clear()")
            page.reload(wait_until="domcontentloaded")

            original = read_display(page, site)
            print(f"\n[baseline] {original!r}\n")

            first = refresh_site(page, site, logger)
            after_first = read_display(page, site)
            print(f"\n[run 1] {first['outcome']} / {first['detail']} -> {after_first!r}\n")

            second = refresh_site(page, site, logger)
            after_second = read_display(page, site)
            print(f"\n[run 2] {second['outcome']} / {second['detail']} -> {after_second!r}\n")

            checks = [
                (first["outcome"] == "updated", f"run 1 outcome was {first['outcome']}"),
                ("added" in first["detail"], f"run 1 detail was {first['detail']}"),
                (after_first == original + ".", f"run 1 produced {after_first!r}"),
                (second["outcome"] == "updated", f"run 2 outcome was {second['outcome']}"),
                ("removed" in second["detail"], f"run 2 detail was {second['detail']}"),
                (after_second == original, f"run 2 produced {after_second!r}"),
            ]
            checks += check_failure_paths(page, site, logger)
    finally:
        httpd.shutdown()

    failures = [message for ok, message in checks if not ok]
    print("-" * 60)
    if failures:
        for message in failures:
            print(f"FAIL: {message}")
        return 1

    print("PASS: edit applied, verified on reload, and reversed on the next run.")
    print("      redesigned page and expired session both reported cleanly.")
    print(f"      {original!r}")
    print(f"   -> {after_first!r}")
    print(f"   -> {after_second!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
