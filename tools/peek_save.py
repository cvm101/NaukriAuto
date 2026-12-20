r"""What does the panel reader think Save is? Throwaway diagnostic on the mock.

    .venv\Scripts\python.exe tools\peek_save.py
"""

from __future__ import annotations

import functools
import http.server
import socketserver
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from refresher import applier, browser, jobs as jobs_reader, util  # noqa: E402

PORT = 8771


def serve() -> socketserver.TCPServer:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler,
                                directory=str(ROOT / "tests"))
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def main() -> int:
    config = util.load_config()
    config["browser"]["profile_dir"] = "tests/.browser-profile-test"
    logger = util.setup_logging(verbose=False)
    jobs_cfg = {**jobs_reader.jobs_config(config), "scrolls": 0}
    apply_cfg = applier.apply_config(config)
    httpd = serve()

    try:
        with browser.browser_context(config, headed=False) as context:
            page = browser.blank_page(context)
            page.goto(f"http://127.0.0.1:{PORT}/mock_jobs.html")
            page.wait_for_timeout(600)

            card = jobs_reader.card_locator(page, jobs_cfg, "250826000001")
            applier._tick(card, apply_cfg)
            page.wait_for_timeout(500)
            applier._click_first(page, [apply_cfg["apply_button"]])

            panel, question = applier.wait_for_question(page, apply_cfg, logger)
            print(f"question: {question!r}")
            print(f"hasInput: {panel.get('hasInput')}  "
                  f"choices: {[c['text'] for c in panel.get('choices') or []]}")

            found = page.evaluate("""() => {
                const el = document.querySelector('[data-pr-save]');
                if (!el) return null;
                const rect = el.getBoundingClientRect();
                return {
                    tag: el.tagName.toLowerCase(),
                    className: (el.className || '').toString(),
                    id: el.id || null,
                    text: (el.textContent || '').trim().slice(0, 40),
                    width: rect.width, height: rect.height,
                    display: getComputedStyle(el).display,
                    parentDisplay: el.parentElement
                        ? getComputedStyle(el.parentElement).display : null,
                };
            }""")
            print(f"data-pr-save: {found}")

            matched = [selector for selector in apply_cfg["save_button"]
                       if page.locator(selector).count() > 0]
            print(f"config Save selectors matching: {matched}")
            for selector in matched:
                print(f"  {selector} -> visible="
                      f"{page.locator(selector).first.is_visible()}")
    finally:
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
