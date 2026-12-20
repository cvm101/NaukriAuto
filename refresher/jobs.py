"""Read a recommended-jobs listing into plain job records.

Naukri's recommended-jobs page does not link job titles: each card is an
<article> carrying the job id in a data attribute, and the title is ordinary
text with a JavaScript click handler. So cards are found by that data
attribute, and a card is later acted on by clicking it rather than by
navigating to a URL that the page never exposes.

Reading only. Nothing here clicks, applies, or submits.
"""

from __future__ import annotations

import logging

from . import util

# Field selectors come from config.json so markup changes stay a config edit.
EXTRACT_SCRIPT = r"""
(cfg) => {
    const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();

    // Text first, title attribute second: the visible text is untruncated on
    // these cards, while the attribute keeps trailing padding.
    const pick = (card, selectors) => {
        for (const selector of selectors || []) {
            let el = null;
            try {
                el = card.querySelector(selector);
            } catch (err) {
                continue;
            }
            if (!el) continue;
            const text = clean(el.textContent);
            if (text) return text;
            const attr = clean(el.getAttribute('title'));
            if (attr) return attr;
        }
        return '';
    };

    let cards = [];
    try {
        cards = Array.from(document.querySelectorAll(cfg.card));
    } catch (err) {
        return { error: 'invalid card selector: ' + cfg.card, cardsSeen: 0, jobs: [] };
    }

    const jobs = cards
        .map((card, index) => {
            const job = { index: index, id: clean(card.getAttribute(cfg.id_attribute)) };
            for (const name of Object.keys(cfg.fields || {})) {
                job[name] = pick(card, cfg.fields[name]);
            }
            return job;
        })
        .filter((job) => job.id && job.title);

    return { error: null, cardsSeen: cards.length, jobs: jobs };
}
"""


# The recommended-jobs page splits its jobs across tabs (Profile, Applies,
# Preferences, You might like), each a separate list rendered into the same
# place. The label carries its own count, which is worth reading as a check
# that scrolling reached the end of the list.
TABS_SCRIPT = r"""
(cfg) => {
    const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();

    let items = [];
    try {
        items = Array.from(document.querySelectorAll(cfg.item));
    } catch (err) {
        return [];
    }

    return items
        .map((item) => {
            const labelEl = item.querySelector(cfg.label) || item;
            const text = clean(labelEl.textContent);
            const counted = text.match(/^(.*?)\s*\((\d+)\)\s*$/);
            const classes = (item.className || '') + ' ' + (labelEl.className || '');
            return {
                id: item.getAttribute('id') || '',
                label: counted ? counted[1] : text,
                count: counted ? parseInt(counted[2], 10) : null,
                active: classes.indexOf(cfg.active_class) !== -1,
            };
        })
        .filter((tab) => tab.label);
}
"""


def jobs_config(config: dict, site: str = "naukri") -> dict:
    """The jobs block for a site, with a clear error if it is missing."""
    site_config = config.get("sites", {}).get(site, {})
    jobs = site_config.get("jobs")
    if not jobs:
        raise util.SelectorMiss(f"no 'jobs' configuration for site {site!r}")
    return jobs


def scroll_until_settled(page, card_selector: str, rounds: int,
                         logger: logging.Logger) -> int:
    """Scroll while the list keeps growing, then stop.

    The list loads lazily, so a fixed number of scrolls either wastes time or
    stops early depending on how many jobs there are today.
    """
    count = 0
    stable_rounds = 0

    for step in range(rounds):
        page.mouse.wheel(0, 2000)
        page.wait_for_timeout(1200)
        current = page.locator(card_selector).count()

        if current == count:
            stable_rounds += 1
            if stable_rounds >= 2:
                logger.debug("card count settled at %d after %d scrolls",
                             current, step + 1)
                break
        else:
            stable_rounds = 0
            logger.debug("scroll %d/%d: %d cards", step + 1, rounds, current)
        count = current

    return count


def collect_jobs(page, jobs_cfg: dict, logger: logging.Logger,
                 scroll: bool = True) -> dict:
    """Extract every job card currently on the page.

    Returns the raw payload including ``cardsSeen`` so a zero result can be
    told apart from a selector that matched nothing.
    """
    card_selector = jobs_cfg["card"]

    if scroll:
        scroll_until_settled(
            page, card_selector, int(jobs_cfg.get("scrolls", 8)), logger
        )
        page.wait_for_timeout(1000)

    payload = page.evaluate(EXTRACT_SCRIPT, {
        "card": card_selector,
        "id_attribute": jobs_cfg.get("id_attribute", "data-job-id"),
        "fields": jobs_cfg.get("fields", {}),
    })

    if payload.get("error"):
        raise util.SelectorMiss(payload["error"])

    # The same job can appear twice when the list re-renders mid-scroll.
    unique: dict[str, dict] = {}
    for job in payload["jobs"]:
        unique.setdefault(job["id"], job)
    payload["jobs"] = list(unique.values())

    logger.info("read %d job cards (%d elements matched)",
                len(payload["jobs"]), payload["cardsSeen"])
    return payload


def card_locator(page, jobs_cfg: dict, job_id: str):
    """Locate one card by job id, for the apply flow to click later."""
    attribute = jobs_cfg.get("id_attribute", "data-job-id")
    return page.locator(f'[{attribute}="{job_id}"]').first


def read_tabs(page, jobs_cfg: dict) -> list[dict]:
    """List the job tabs on the page, with their labels and advertised counts."""
    tabs_cfg = jobs_cfg.get("tabs")
    if not tabs_cfg:
        return []
    return page.evaluate(TABS_SCRIPT, {
        "item": tabs_cfg["item"],
        "label": tabs_cfg.get("label", ".tab-list-item"),
        "active_class": tabs_cfg.get("active_class", "tab-list-active"),
    })


def _first_card_id(page, jobs_cfg: dict) -> str | None:
    return page.evaluate(
        """([selector, attribute]) => {
            const first = document.querySelector(selector);
            return first ? first.getAttribute(attribute) : null;
        }""",
        [jobs_cfg["card"], jobs_cfg.get("id_attribute", "data-job-id")],
    )


def switch_tab(page, jobs_cfg: dict, tab: dict, logger: logging.Logger) -> None:
    """Click a tab header and wait for its list to render.

    Clicks the tab only. Job cards, checkboxes and Apply buttons are never
    touched here.
    """
    tabs_cfg = jobs_cfg.get("tabs", {})
    label_selector = tabs_cfg.get("label", ".tab-list-item")

    scope = page.locator(f"#{tab['id']}") if tab.get("id") else page.get_by_text(
        tab["label"], exact=False
    )
    target = scope.locator(label_selector).first
    if target.count() == 0:
        target = scope.first

    before = _first_card_id(page, jobs_cfg)
    page.evaluate("window.scrollTo(0, 0)")
    target.click()

    # The list is replaced in place, so wait for the first card to change
    # rather than for a navigation that never happens.
    try:
        page.wait_for_function(
            """([selector, attribute, before]) => {
                const first = document.querySelector(selector);
                if (!first) return false;
                return first.getAttribute(attribute) !== before;
            }""",
            arg=[jobs_cfg["card"], jobs_cfg.get("id_attribute", "data-job-id"), before],
            timeout=8000,
        )
    except Exception:
        # Two tabs can legitimately open with the same job at the top.
        logger.debug("tab %r: first card unchanged, falling back to a fixed wait",
                     tab["label"])
        page.wait_for_timeout(2500)

    page.wait_for_timeout(800)


def collect_all_tabs(page, jobs_cfg: dict, logger: logging.Logger) -> dict:
    """Read every job tab in turn.

    Returns each tab's jobs plus a de-duplicated union, since the same job is
    often recommended under more than one tab.
    """
    tabs = read_tabs(page, jobs_cfg)
    include = set(jobs_cfg.get("tabs", {}).get("include") or [])
    if include:
        tabs = [tab for tab in tabs if tab["id"] in include or tab["label"] in include]

    if not tabs:
        logger.info("no job tabs found; reading the page as a single list")
        payload = collect_jobs(page, jobs_cfg, logger)
        return {
            "tabs": [{"id": "", "label": "(single list)", "count": None,
                      "read": len(payload["jobs"]), "jobs": payload["jobs"]}],
            "jobs": payload["jobs"],
        }

    logger.info("found %d tabs: %s", len(tabs),
                ", ".join(f"{t['label']} ({t['count']})" for t in tabs))

    results = []
    union: dict[str, dict] = {}

    for tab in tabs:
        if not tab["active"]:
            switch_tab(page, jobs_cfg, tab, logger)

        payload = collect_jobs(page, jobs_cfg, logger)
        found = payload["jobs"]
        logger.info("tab %r: read %d of %s advertised",
                    tab["label"], len(found), tab["count"])

        for job in found:
            job.setdefault("tabs", [])
            existing = union.get(job["id"])
            if existing:
                existing["tabs"].append(tab["label"])
            else:
                job["tabs"] = [tab["label"]]
                union[job["id"]] = job

        results.append({**tab, "read": len(found), "jobs": found})

    return {"tabs": results, "jobs": list(union.values())}
