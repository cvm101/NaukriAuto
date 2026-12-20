"""Toggle one trailing period on each profile so the 'last updated' date moves."""

from __future__ import annotations

import argparse
import random
import sys
import time

from refresher import browser, util
from refresher.site import refresh_site


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--site", default="all", help="naukri, instahyre, or all (default: all)"
    )
    parser.add_argument(
        "--headed", action="store_true", help="show the browser window"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="find the field and report, save nothing"
    )
    parser.add_argument(
        "--discover", action="store_true", help="list editable fields to fix selectors"
    )
    parser.add_argument(
        "--scheduled", action="store_true", help="add random delay before running"
    )
    parser.add_argument("--slow", type=int, default=0, help="slow motion ms per action")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = util.load_config()
    logger = util.setup_logging(args.verbose)

    sites = {
        name: site
        for name, site in config["sites"].items()
        if site.get("enabled") and args.site in ("all", name)
    }
    if not sites:
        logger.error("No enabled site matches %r.", args.site)
        return 1

    if args.scheduled:
        jitter = config["browser"].get("jitter_minutes", 0)
        if jitter:
            delay = random.randint(0, jitter * 60)
            logger.info("Scheduled run: waiting %d min %d s before starting.", delay // 60, delay % 60)
            time.sleep(delay)

    if not util.has_signed_in():
        logger.error("No saved sign-in yet. Run login_setup.py first.")
        return 2

    results = []
    with browser.browser_context(config, headed=args.headed, slow_mo=args.slow) as context:
        page = browser.blank_page(context)
        for name, site in sites.items():
            try:
                result = refresh_site(page, site, logger, args.dry_run, args.discover)
            except util.SessionExpired as exc:
                logger.error("%s", exc)
                result = {"site": site["label"], "outcome": "session-expired", "detail": str(exc)}
            except util.SelectorMiss as exc:
                logger.error("%s", exc)
                result = {"site": site["label"], "outcome": "selector-miss", "detail": str(exc)}
            except util.SiteUnreachable as exc:
                logger.error("%s: %s", site["label"], exc)
                result = {"site": site["label"], "outcome": "unreachable", "detail": str(exc)}
            except Exception as exc:  # keep one bad site from killing the other
                logger.exception("%s: unexpected failure", site["label"])
                result = {"site": site["label"], "outcome": "error", "detail": repr(exc)}
            results.append(result)
            util.record_run(name, result["outcome"], result["detail"])

    ok = {"updated", "dry-run", "visited"}
    logger.info("Summary: %s", "; ".join(f"{r['site']}={r['outcome']}" for r in results))
    return 0 if all(r["outcome"] in ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
