"""Persistent Chromium profile, so the login survives between scheduled runs."""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

from . import util

# Pin the browser download next to the project so a scheduled task, a plain
# terminal and an IDE terminal all resolve to the same Chromium. Must be set
# before playwright is imported.
BROWSERS_DIR = util.ROOT / "browsers"
os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(BROWSERS_DIR)

from playwright.sync_api import sync_playwright  # noqa: E402

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def profile_path(config: dict) -> Path:
    return util.ROOT / config["browser"].get("profile_dir", "browser-profile")


@contextmanager
def browser_context(config: dict, headed: bool = False, slow_mo: int = 0):
    if not BROWSERS_DIR.exists():
        raise RuntimeError(
            f"No Chromium found at {BROWSERS_DIR}. "
            f"Run {util.install_command()} first."
        )

    directory = profile_path(config)
    directory.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(directory),
            headless=not headed,
            slow_mo=slow_mo,
            viewport={"width": 1366, "height": 900},
            user_agent=USER_AGENT,
            locale="en-IN",
            timezone_id="Asia/Kolkata",
            args=["--disable-blink-features=AutomationControlled"],
        )
        context.set_default_timeout(config["browser"].get("timeout_ms", 30000))
        try:
            yield context
        finally:
            context.close()


def blank_page(context):
    """Reuse the tab Chromium always opens instead of stacking new ones."""
    if context.pages:
        return context.pages[0]
    return context.new_page()
