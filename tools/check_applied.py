r"""Ask Naukri which jobs you actually applied to, and settle the unclear ones.

A batch that stops part way leaves its jobs unaccounted for: the drawer is
shared, so there is no way to tell from it which of the five went through. This
reads Naukri's own applied list and matches it against the audit log, which is
the only authoritative answer.

Read-only on the site. It can rewrite the audit log's unclear entries to match
what Naukri says, with --fix.

    .venv\Scripts\python.exe tools\check_applied.py
    .venv\Scripts\python.exe tools\check_applied.py --fix
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from refresher import applier, browser, util  # noqa: E402
from refresher.site import navigate  # noqa: E402

APPLIED_URL = "https://www.naukri.com/mnjuser/allappliedjobs"

# The applied list is its own page with its own markup, so read it loosely:
# every row that names a job, with whatever title and company it shows.
LIST_SCRIPT = r"""
() => {
    const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();
    const rows = Array.from(document.querySelectorAll(
        '.appliedJobTuple, article, [class*="jobTuple" i], [class*="apply-job" i]'
    ));

    const seen = new Set();
    const out = [];
    rows.forEach((row) => {
        const link = row.querySelector('a[href*="job-listings"], a.title, .title');
        const title = clean(link ? link.textContent : '');
        if (!title || title.length < 3) return;
        const company = clean((row.querySelector(
            '.comp-name, .companyInfo, [class*="company" i]'
        ) || {}).textContent || '');
        const key = title + '|' + company;
        if (seen.has(key)) return;
        seen.add(key);
        out.push({title: title, company: company, text: clean(row.innerText).slice(0, 200)});
    });
    return {count: rows.length, jobs: out};
}
"""


# When the row selectors miss, this says what the page is actually made of.
SHAPE_SCRIPT = r"""
() => {
    const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();
    const counts = {};
    ['article', '.appliedJobTuple', '[class*="jobTuple" i]', '[class*="tuple" i]',
     'a[href*="job-listings"]', '[class*="job" i]', '[class*="card" i]',
     '[class*="row" i]'].forEach((selector) => {
        try { counts[selector] = document.querySelectorAll(selector).length; }
        catch (err) { counts[selector] = 'bad selector'; }
    });

    const links = Array.from(document.querySelectorAll('a[href*="job-listings"]'))
        .slice(0, 5)
        .map((el) => ({
            text: clean(el.textContent).slice(0, 60),
            parentClass: (el.parentElement ? el.parentElement.className : '')
                .toString().slice(0, 80),
            grandClass: (el.parentElement && el.parentElement.parentElement
                ? el.parentElement.parentElement.className : '')
                .toString().slice(0, 80),
        }));

    return {
        counts: counts,
        sampleLinks: links,
        bodyStart: clean(document.body.innerText).slice(0, 400),
    };
}
"""


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def main() -> int:
    fix = "--fix" in sys.argv
    config = util.load_config()
    logger = util.setup_logging(verbose=False)
    if not util.has_signed_in():
        print("Not signed in. Run .\\login.ps1 first.")
        return 2

    audit_rows = applier.read_audit()
    today = date.today().isoformat()
    unclear = [row for row in audit_rows
               if row.get("status") == "unclear"
               and row.get("at", "").startswith(today)]
    if not unclear:
        print("\nNothing unclear today.")
        return 0

    print(f"\n{len(unclear)} unclear applications today. Asking Naukri.")

    with browser.browser_context(config, headed=False) as context:
        page = browser.blank_page(context)
        navigate(page, APPLIED_URL, logger)
        page.wait_for_timeout(5000)
        for _ in range(6):  # the list is paged in as you scroll
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(900)
        found = page.evaluate(LIST_SCRIPT)
        if not found["jobs"]:
            print(f"url: {page.url}")
            print(f"structure: {json.dumps(page.evaluate(SHAPE_SCRIPT), indent=2)}")
            print(f"dump: {util.dump_debug(page, 'applied-list')}")

    applied = found["jobs"]
    print(f"Naukri lists {len(applied)} applied jobs on that page.\n")
    if not applied:
        print("Could not read the applied list; leaving the audit log alone.")
        return 1

    titles = [norm(job["title"]) for job in applied]

    def on_naukri(title: str) -> bool:
        wanted = norm(title)
        if not wanted:
            return False
        # Cards truncate titles, so match either way round.
        return any(wanted in item or item in wanted for item in titles
                   if len(item) > 8)

    resolved = 0
    for row in unclear:
        title = row.get("title") or ""
        hit = on_naukri(title)
        print(f"  {'APPLIED ' if hit else 'not there'}  {title[:52]:<54} "
              f"{(row.get('company') or '')[:22]}")
        if hit:
            resolved += 1
            row["status"] = "applied"
            row["detail"] = "confirmed on Naukri's applied list"

    print(f"\n{resolved} of {len(unclear)} did go through.")

    if not fix:
        print("\nRun again with --fix to correct the audit log.")
        return 0

    path = applier.AUDIT_PATH
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in audit_rows)
        + "\n", encoding="utf-8")
    print(f"Audit log rewritten: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
