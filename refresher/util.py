"""Config loading, logging, the text toggle, and selector helpers."""

from __future__ import annotations

import json
import logging
import os
import shutil
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Every "run this next" hint has to be typeable on the machine reading it.
# Printing PowerShell on a Mac meant the suggested fix could not be pasted.
ON_WINDOWS = os.name == "nt"
LOG_DIR = ROOT / "logs"
DEBUG_DIR = LOG_DIR / "debug"
STATE_FILE = ROOT / "state.json"
# The profile folder exists as soon as Chromium runs once, so a separate marker
# is what actually distinguishes "signed in" from "browser has been launched".
SIGNIN_MARKER = ROOT / ".signed-in"

TRAILING_MARKER = "."


class SessionExpired(RuntimeError):
    """The saved browser session is no longer signed in."""


class SelectorMiss(RuntimeError):
    """None of the configured selectors matched the live page."""


class SiteUnreachable(RuntimeError):
    """The profile page would not load at all."""


def login_command() -> str:
    return ".\\login.ps1" if ON_WINDOWS else "bash login.sh"


def install_command() -> str:
    return ".\\install.ps1" if ON_WINDOWS else "bash install.sh"


def apply_command() -> str:
    return ".\\apply.ps1 -Apply" if ON_WINDOWS else "bash apply.sh --apply"


def answers_command(flag: str = "", value: str | None = None) -> str:
    """One answer-bank command, written for the shell the user is in.

    ``flag`` is the long option without dashes: "fill", "learn", "skill".
    """
    if not flag:
        return ".\\answers.ps1" if ON_WINDOWS else "bash answers.sh"
    if ON_WINDOWS:
        # PowerShell params are -Fill / -Learn / -Skill / -ForgetSkill.
        param = "".join(part.capitalize() for part in flag.split("-"))
        base = f".\\answers.ps1 -{param}"
        return f"{base} \"{value}\"" if value is not None else base
    base = f"bash answers.sh --{flag}"
    return f"{base} \"{value}\"" if value is not None else base


def load_config(path: Path | None = None) -> dict:
    path = path or ROOT / "config.json"
    if not path.exists():
        # First run on a fresh clone. config.json is personal (match filters,
        # cities) and git-ignored, so it is created once from
        # config.example.json and after that never touched by git again.
        example = ROOT / "config.example.json"
        if example.exists():
            shutil.copyfile(example, path)
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def setup_logging(verbose: bool = False) -> logging.Logger:
    LOG_DIR.mkdir(exist_ok=True)
    logger = logging.getLogger("refresher")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    fmt = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )

    file_handler = RotatingFileHandler(
        LOG_DIR / "refresh.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    file_handler.setLevel(logging.DEBUG)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(fmt)
    stream_handler.setLevel(logging.DEBUG if verbose else logging.INFO)

    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    return logger


def toggle_text(text: str) -> tuple[str, str]:
    """Add or remove one trailing period, so runs alternate and never drift."""
    base = text.rstrip()
    if not base:
        raise ValueError("field is empty, nothing to toggle")
    if base.endswith(TRAILING_MARKER):
        return base[: -len(TRAILING_MARKER)].rstrip(), "removed trailing '.'"
    return base + TRAILING_MARKER, "added trailing '.'"


def first_visible(scope, selectors: list[str], timeout_ms: int = 4000):
    """Return the first selector in the list that resolves to a visible element."""
    for selector in selectors:
        locator = scope.locator(selector).first
        try:
            locator.wait_for(state="visible", timeout=timeout_ms)
            return locator, selector
        except Exception:
            continue
    return None, None


def dump_debug(page, name: str) -> Path:
    """Screenshot + HTML so a broken selector can be fixed without guesswork."""
    DEBUG_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = DEBUG_DIR / f"{stamp}-{name}"
    try:
        page.screenshot(path=str(base.with_suffix(".png")), full_page=True)
    except Exception:
        pass
    try:
        base.with_suffix(".html").write_text(page.content(), encoding="utf-8")
    except Exception:
        pass
    return base


def discover_fields(page) -> list[dict]:
    """List every editable field on the page, to repair selectors after a redesign."""
    script = """
    () => [...document.querySelectorAll(
        'input[type=text], textarea, [contenteditable=true]'
    )].map(el => ({
        tag: el.tagName.toLowerCase(),
        id: el.id || null,
        name: el.getAttribute('name'),
        cls: (el.className && el.className.toString().slice(0, 90)) || null,
        placeholder: el.getAttribute('placeholder'),
        value: ((el.value != null ? el.value : el.innerText) || '').slice(0, 90)
    }))
    """
    try:
        return page.evaluate(script)
    except Exception:
        return []


def mark_signed_in(labels: list[str]) -> None:
    SIGNIN_MARKER.write_text(
        f"{datetime.now().isoformat(timespec='seconds')}\n" + "\n".join(labels),
        encoding="utf-8",
    )


def has_signed_in() -> bool:
    return SIGNIN_MARKER.exists()


def read_state() -> dict:
    if not STATE_FILE.exists():
        return {}
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def record_run(site: str, outcome: str, detail: str = "") -> None:
    state = read_state()
    state[site] = {
        "last_run": datetime.now().isoformat(timespec="seconds"),
        "outcome": outcome,
        "detail": detail,
    }
    write_state(state)
