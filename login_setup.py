"""One-time interactive sign-in. Run this yourself; nothing is typed for you.

Opens a real browser window, you log into each portal by hand (password, OTP,
captcha, whatever it asks), and the session cookies are kept in the local
browser profile so the scheduled runs never need your password.
"""

from __future__ import annotations

import sys

from refresher import browser, util
from refresher.site import open_profile


def confirm_signed_in(page, site: dict, logger) -> bool:
    """True when the profile page loads without bouncing us to a login screen."""
    try:
        open_profile(page, site, logger)
        return True
    except util.SessionExpired:
        return False
    except Exception as exc:
        logger.warning("%s: could not confirm sign-in (%s)", site["label"], exc)
        return False


def main() -> int:
    config = util.load_config()
    logger = util.setup_logging()
    sites = {n: s for n, s in config["sites"].items() if s.get("enabled")}

    if not sites:
        logger.error("No sites are enabled in config.json.")
        return 1

    print()
    print("A browser window will open for each portal.")
    print("Log in normally, then come back here and press Enter.")
    print()

    failures = []
    signed_in = []
    with browser.browser_context(config, headed=True) as context:
        for index, (name, site) in enumerate(sites.items()):
            label = site["label"]
            page = browser.blank_page(context) if index == 0 else context.new_page()

            # A previous attempt may already have left a good session behind.
            if confirm_signed_in(page, site, logger):
                logger.info("%s: already signed in, nothing to do.", label)
                signed_in.append(label)
                continue

            page.goto(site["login_url"], wait_until="domcontentloaded")
            input(f"  -> Log into {label}, then press Enter here... ")

            if confirm_signed_in(page, site, logger):
                logger.info("%s: signed in, session saved.", label)
                signed_in.append(label)
            else:
                logger.error("%s: still signed out. Try again.", label)
                failures.append(label)

    if signed_in:
        util.mark_signed_in(signed_in)

    print()
    if failures:
        print(f"Not signed in: {', '.join(failures)}. Re-run this script for those.")
        return 1

    print("All sessions saved. Next: run a dry run to check the selectors:")
    print(r"  .venv\Scripts\python.exe run_refresh.py --headed --dry-run")
    return 0


if __name__ == "__main__":
    sys.exit(main())
