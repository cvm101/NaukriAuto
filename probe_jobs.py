r"""Read-only probe of the Naukri recommended-jobs page.

Loads the page with your saved session, scrolls until the lazy-loaded list
stops growing, and prints the jobs it can read. It reads only: no clicks, no
Apply buttons, no forms, nothing submitted anywhere.

Run:  .\probe.ps1
"""

from __future__ import annotations

import json
import sys
from datetime import datetime

from refresher import browser, jobs as jobs_reader, util
from refresher.site import navigate


def print_report(result: dict, page_title: str, limit: int = 8) -> None:
    found = result["jobs"]
    print()
    print(f"Page title: {page_title}")

    print("\nPer tab:\n")
    for tab in result["tabs"]:
        advertised = tab["count"] if tab["count"] is not None else "?"
        short = "" if tab["count"] in (None, tab["read"]) else \
            f"   <- {tab['count'] - tab['read']} not reached, raise 'scrolls'"
        print(f"  {tab['label']:<20} read {tab['read']:>3} of {advertised}{short}")

    total_read = sum(tab["read"] for tab in result["tabs"])
    print(f"\nTotal read across tabs: {total_read}")
    print(f"Distinct jobs after de-duplication: {len(found)}")

    if not found:
        print("\nNo jobs read. Either the list did not render, or the card")
        print("selector in config.json -> sites.naukri.jobs no longer matches.")
        print("The saved .html dump below shows what the page actually served.")
        return

    overlap = [job for job in found if len(job.get("tabs", [])) > 1]
    if overlap:
        print(f"Recommended under more than one tab: {len(overlap)}")

    print(f"\nFirst {min(limit, len(found))} jobs:\n")
    for job in found[:limit]:
        print(f"  [{job['id']}] {job['title']}")
        print(f"      {job['company']}  |  {job['experience']}  |  "
              f"{job['salary']}  |  {job['location']}")
        print(f"      via {', '.join(job.get('tabs') or ['?'])}")

    missing = {
        field
        for field in ("title", "company", "experience", "salary", "location")
        if not any(job.get(field) for job in found)
    }
    if missing:
        print(f"\nFields that came back empty for every job: {sorted(missing)}")
        print("Those selectors need updating in config.json.")


def main() -> int:
    config = util.load_config()
    logger = util.setup_logging(verbose=True)

    if not util.has_signed_in():
        logger.error("Not signed in. Run .\\login.ps1 first.")
        return 2

    jobs_cfg = jobs_reader.jobs_config(config)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    util.DEBUG_DIR.mkdir(parents=True, exist_ok=True)

    with browser.browser_context(config, headed=True) as context:
        page = browser.blank_page(context)
        navigate(page, jobs_cfg["list_url"], logger)
        page.wait_for_timeout(4000)

        if any(m in page.url.lower() for m in ("login", "nlogin")):
            logger.error("Redirected to %s - session expired. Run .\\login.ps1", page.url)
            return 1

        logger.info("Loaded %s", page.url)
        result = jobs_reader.collect_all_tabs(page, jobs_cfg, logger)
        page_title = page.title()

        base = util.DEBUG_DIR / f"{stamp}-jobs-probe"
        base.with_suffix(".json").write_text(
            json.dumps(result, indent=2), encoding="utf-8"
        )
        base.with_suffix(".html").write_text(page.content(), encoding="utf-8")
        page.screenshot(path=str(base.with_suffix(".png")), full_page=True)

    print_report(result, page_title)
    print(f"\nWrote:\n  {base.with_suffix('.json')}\n  {base.with_suffix('.html')}"
          f"\n  {base.with_suffix('.png')}")
    print("\nRead-only apart from the tab headers, which have to be clicked to")
    print("render each list. No job card, checkbox or Apply button was touched.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
