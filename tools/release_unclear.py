r"""Free the unclear jobs that were never actually applied to.

An unclear record means Apply was pressed and the outcome is unknown, so the job
is never touched again - the right default, since a duplicate application is
worse than a missed one. But a batch that stops part way leaves several jobs
unclear when only some of them really failed, and those are good matches going
to waste.

Naukri removes a job from your recommendations once you apply. So a job still on
the list was not applied to, and can safely be freed for a retry. One still
listed is treated as free; one that has gone is treated as applied, which is the
safe reading either way.

    .venv\Scripts\python.exe tools\release_unclear.py         # report only
    .venv\Scripts\python.exe tools\release_unclear.py --fix   # rewrite records
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from refresher import applier, browser, jobs as jobs_reader, util  # noqa: E402
from refresher.site import navigate  # noqa: E402


def main() -> int:
    fix = "--fix" in sys.argv
    today_only = "--all" not in sys.argv
    config = util.load_config()
    logger = util.setup_logging(verbose=False)
    if not util.has_signed_in():
        print("Not signed in. Run .\\login.ps1 first.")
        return 2

    jobs_cfg = jobs_reader.jobs_config(config)
    rows = applier.read_audit()
    today = date.today().isoformat()
    unclear = [row for row in rows
               if row.get("status") == "unclear"
               and (not today_only or row.get("at", "").startswith(today))]
    if not unclear:
        print("\nNothing unclear to check.")
        return 0

    wanted = {row.get("job_id") for row in unclear}
    print(f"\n{len(unclear)} unclear records to check against the live list.")

    # Headed: the jobs page serves nothing to a headless browser.
    still_listed: set[str] = set()
    with browser.browser_context(config, headed=True) as context:
        page = browser.blank_page(context)
        navigate(page, jobs_cfg["list_url"], logger)
        page.wait_for_timeout(4000)

        tabs = jobs_reader.read_tabs(page, jobs_cfg) or [
            {"id": "", "label": "(single list)", "active": True}]
        for tab in tabs:
            if not tab.get("active"):
                try:
                    jobs_reader.switch_tab(page, jobs_cfg, tab, logger)
                except Exception as error:
                    print(f"  {tab['label']}: could not open ({error})")
                    continue
            found = jobs_reader.collect_jobs(page, jobs_cfg, logger)["jobs"]
            here = {job["id"] for job in found} & wanted
            still_listed |= here
            print(f"  {tab['label']}: {len(here)} of them still listed")

    print()
    freed = 0
    for row in unclear:
        listed = row.get("job_id") in still_listed
        print(f"  {'free   ' if listed else 'applied'}  "
              f"{(row.get('title') or '')[:50]:<52} "
              f"{(row.get('company') or '')[:20]}")
        if listed:
            freed += 1
            row["status"] = "stopped"
            row["detail"] = ("still on the list afterwards, so it was never "
                             "submitted")

    print(f"\n{freed} were never applied to and can be retried; "
          f"{len(unclear) - freed} had gone from the list and are left as "
          f"applied.")
    if not fix:
        print("\nRun again with --fix to rewrite those records.")
        return 0

    applier.AUDIT_PATH.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8")
    print(f"Audit log rewritten: {applier.AUDIT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
