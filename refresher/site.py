"""One config-driven refresh flow, shared by every portal."""

from __future__ import annotations

import logging

from . import util


NAV_RACE = "interrupted by another navigation"

# Transient navigation failures worth a second attempt. ERR_ABORTED in
# particular is what a portal's own client-side redirect looks like from here.
RETRYABLE_NAV = (
    NAV_RACE,
    "ERR_ABORTED",
    "ERR_TIMED_OUT",
    "ERR_CONNECTION_RESET",
    "ERR_NETWORK_CHANGED",
    "Timeout",
    "timeout",
)


def _looks_logged_out(page, site: dict) -> bool:
    url = page.url.lower()
    return any(marker in url for marker in site.get("logged_out_url_markers", []))


def navigate(page, url: str, logger: logging.Logger, attempts: int = 3) -> None:
    """Navigate, tolerating the portal's own redirects.

    Straight after a login these sites push you to their dashboard, which
    cancels an in-flight navigation and makes Playwright raise. Waiting for
    their redirect to settle and asking again gets us there.
    """
    last = None
    for attempt in range(1, attempts + 1):
        # Single-page apps reroute themselves the moment they boot, which aborts
        # a goto waiting for the document. Retries wait only for the navigation
        # to commit, then let the app settle on its own.
        wait_until = "domcontentloaded" if attempt == 1 else "commit"
        try:
            page.goto(url, wait_until=wait_until, timeout=60000)
            if wait_until == "commit":
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=15000)
                except Exception:
                    pass
            return
        except Exception as exc:
            last = exc
            if not any(marker in str(exc) for marker in RETRYABLE_NAV):
                raise
            logger.debug(
                "navigation to %s failed (attempt %d/%d): %s",
                url,
                attempt,
                attempts,
                str(exc).splitlines()[0],
            )
            try:
                page.wait_for_load_state("domcontentloaded", timeout=10000)
            except Exception:
                pass
            page.wait_for_timeout(2000)

    raise util.SiteUnreachable(
        f"could not load {url} after {attempts} attempts "
        f"({str(last).splitlines()[0]}). Check the profile_url in config.json."
    )


def _read_field(locator) -> str:
    try:
        value = locator.input_value()
        if value is not None:
            return value
    except Exception:
        pass
    return locator.inner_text()


def _write_field(locator, text: str) -> None:
    try:
        locator.fill(text)
        return
    except Exception:
        pass
    locator.click()
    locator.press("Control+a")
    locator.type(text, delay=25)


def open_profile(page, site: dict, logger: logging.Logger):
    label = site["label"]
    logger.debug("%s: opening %s", label, site["profile_url"])
    navigate(page, site["profile_url"], logger)
    page.wait_for_timeout(3000)
    if _looks_logged_out(page, site):
        raise util.SessionExpired(
            f"{label}: session expired (landed on {page.url}). "
            f"Re-run login_setup.py to sign in again."
        )
    logger.debug("%s: profile page loaded at %s", label, page.url)


def refresh_site(
    page,
    site: dict,
    logger: logging.Logger,
    dry_run: bool = False,
    discover: bool = False,
) -> dict:
    label = site["label"]
    open_profile(page, site, logger)

    if discover:
        for field in util.discover_fields(page):
            logger.info("%s: editable field %s", label, field)
        util.dump_debug(page, f"{label.lower()}-discover")

    if site.get("visit_only"):
        logger.info("%s: signed-in visit recorded (visit_only mode).", label)
        return {"site": label, "outcome": "visited", "detail": "visit_only"}

    selectors = site["selectors"]

    edit_button, used = util.first_visible(page, selectors["edit_button"])
    if edit_button is None:
        path = util.dump_debug(page, f"{label.lower()}-no-edit-button")
        raise util.SelectorMiss(
            f"{label}: no edit control matched. Debug saved to {path}.* "
            f"Run with --discover and update config.json."
        )
    logger.debug("%s: clicking edit control %r", label, used)
    edit_button.click()
    page.wait_for_timeout(1500)

    field, used = util.first_visible(page, selectors["text_field"])
    if field is None:
        path = util.dump_debug(page, f"{label.lower()}-no-text-field")
        raise util.SelectorMiss(
            f"{label}: edit form opened but no text field matched. "
            f"Debug saved to {path}.*"
        )

    before = _read_field(field)
    after, action = util.toggle_text(before)
    logger.info("%s: %s (%d chars -> %d chars)", label, action, len(before), len(after))
    logger.debug("%s: before=%r after=%r", label, before, after)

    if dry_run:
        logger.info("%s: dry run, nothing saved.", label)
        page.keyboard.press("Escape")
        return {"site": label, "outcome": "dry-run", "detail": action}

    _write_field(field, after)

    save_button, used = util.first_visible(page, selectors["save_button"])
    if save_button is None:
        path = util.dump_debug(page, f"{label.lower()}-no-save-button")
        raise util.SelectorMiss(
            f"{label}: could not find the save button. Debug saved to {path}.*"
        )
    logger.debug("%s: clicking save control %r", label, used)
    save_button.click()
    page.wait_for_timeout(3000)

    verified = _verify(page, site, after, logger)
    outcome = "updated" if verified else "saved-unverified"
    if not verified:
        util.dump_debug(page, f"{label.lower()}-unverified")
        logger.warning(
            "%s: save clicked but the new value could not be confirmed on reload.", label
        )
    else:
        logger.info("%s: update confirmed on the live profile.", label)

    return {"site": label, "outcome": outcome, "detail": action}


def _verify(page, site: dict, expected: str, logger: logging.Logger) -> bool:
    display = site["selectors"].get("display_text") or []
    if not display:
        marker, _ = util.first_visible(page, site["selectors"].get("success_marker", []), 3000)
        return marker is not None

    navigate(page, site["profile_url"], logger)
    page.wait_for_timeout(3000)
    shown, _ = util.first_visible(page, display, 6000)
    if shown is None:
        return False
    actual = shown.inner_text().strip()
    logger.debug("%s: profile now shows %r", site["label"], actual)
    return actual == expected.strip()
