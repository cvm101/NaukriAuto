r"""What does a card look like once you have applied to that job?

Naukri's applied-jobs page refuses direct navigation, so the card on the list is
the practical place to confirm an application. This compares cards for jobs
known to be applied against the rest, so the marker can be read from evidence
rather than guessed.

    .venv\Scripts\python.exe tools\peek_cards.py 250826018344 250827001234
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from refresher import applier, browser, jobs as jobs_reader, util  # noqa: E402
from refresher.site import navigate  # noqa: E402

CARD_SCRIPT = r"""
(args) => {
    const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();
    const card = document.querySelector(
        `[${args.attribute}="${args.id}"]`
    );
    if (!card) return null;

    // Anything that could be a status: short leaf texts and telling classes.
    const leaves = Array.from(card.querySelectorAll('*'))
        .filter((el) => el.children.length === 0)
        .map((el) => ({
            tag: el.tagName.toLowerCase(),
            text: clean(el.textContent).slice(0, 40),
            className: (el.className || '').toString().slice(0, 70),
        }))
        .filter((item) => item.text && item.text.length < 40);

    return {
        text: clean(card.innerText).slice(0, 260),
        className: (card.className || '').toString(),
        leaves: leaves.slice(0, 40),
    };
}
"""


def main() -> int:
    ids = [arg for arg in sys.argv[1:] if arg.isdigit()]
    config = util.load_config()
    logger = util.setup_logging(verbose=False)
    jobs_cfg = jobs_reader.jobs_config(config)
    apply_cfg = applier.apply_config(config)

    audit = applier.read_audit()
    by_id = {row.get("job_id"): row for row in audit}
    if not ids:
        # Default: one known-applied job and a few unclear ones to compare.
        applied = [row["job_id"] for row in audit
                   if row.get("status") == "applied"][-2:]
        unclear = [row["job_id"] for row in audit
                   if row.get("status") == "unclear"][-4:]
        ids = applied + unclear

    # Headed: this page serves nothing to a headless browser.
    with browser.browser_context(config, headed=True) as context:
        page = browser.blank_page(context)
        navigate(page, jobs_cfg["list_url"], logger)
        page.wait_for_timeout(4000)
        jobs_reader.collect_jobs(page, jobs_cfg, logger)

        attribute = jobs_cfg.get("id_attribute", "data-job-id")
        pending = list(ids)
        tabs = jobs_reader.read_tabs(page, jobs_cfg) or [
            {"id": "", "label": "(single list)", "active": True}]

        for tab in tabs:
            if not pending:
                break
            if not tab.get("active"):
                try:
                    jobs_reader.switch_tab(page, jobs_cfg, tab, logger)
                except Exception as error:
                    print(f"\n[{tab['label']}] could not open: {error}")
                    continue
            jobs_reader.collect_jobs(page, jobs_cfg, logger)
            print(f"\n--- {tab['label']} ---")

            for job_id in list(pending):
                row = by_id.get(job_id, {})
                info = page.evaluate(CARD_SCRIPT,
                                     {"attribute": attribute, "id": job_id})
                if info is None:
                    continue
                pending.remove(job_id)
                print(f"\n=== {job_id}  logged as {row.get('status', '?')}  "
                      f"{(row.get('title') or '')[:44]}")
                print(f"    card text: {info['text'][:180]}")
                marks = [item for item in info["leaves"]
                         if "applied" in item["text"].lower()
                         or "applied" in item["className"].lower()]
                print(f"    anything saying applied: "
                      f"{json.dumps(marks) if marks else 'no'}")
                print(f"    confirm_on_list says: "
                      f"{applier.confirm_on_list(page, jobs_cfg, apply_cfg, job_id)}")

        for job_id in pending:
            row = by_id.get(job_id, {})
            print(f"\n=== {job_id}  logged as {row.get('status', '?')}  "
                  f"{(row.get('title') or '')[:44]}")
            print("    gone from every tab (Naukri drops jobs you applied to)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
