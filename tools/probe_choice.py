r"""Dump the drawer at a choice question, to see why a click does not register.

A radio answer that shows in the thread but leaves the question in place means
the drawer wants something more than the click - most likely a submit control
that the configured Save selectors do not match. That can only be seen live, in
the markup, at the moment the question is on screen.

This presses Apply, so run it on a job whose application already stopped part
way: that one is incomplete, and re-opening it costs nothing.

    .venv\Scripts\python.exe tools\probe_choice.py "Data Analyst"

It answers questions from the bank until the first one offering options, dumps
what it sees, clicks one option, dumps again, and stops. It never presses Save,
so the application is left incomplete exactly as it was.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from refresher import applier, browser, jobs as jobs_reader, util
from refresher.answers import Bank
from refresher.site import navigate

# Everything about the drawer that could carry a submit: buttons, anything with
# a click role, and the state of every radio and checkbox inside it.
DRAWER_SCRIPT = r"""
(panelSelector) => {
    const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();

    // The drawer is the deepest match that still holds an input box.
    const holders = Array.from(document.querySelectorAll(panelSelector))
        .filter((el) => {
            const box = el.getBoundingClientRect();
            if (!box.width || !box.height) return false;
            return el.querySelector('input, textarea, [contenteditable="true"]');
        });
    const drawer = holders.length ? holders[holders.length - 1] : null;
    if (!drawer) return {found: false};

    const visible = (el) => {
        const box = el.getBoundingClientRect();
        return box.width > 0 && box.height > 0;
    };

    const clickables = Array.from(drawer.querySelectorAll(
        'button, [role="button"], a, [class*="btn" i], [class*="Btn" i], ' +
        'input[type="submit"], [class*="send" i], [class*="save" i]'
    )).filter(visible).map((el) => ({
        tag: el.tagName.toLowerCase(),
        text: clean(el.textContent).slice(0, 60),
        className: (el.className || '').toString().slice(0, 120),
        id: el.id || null,
        type: el.getAttribute('type'),
        disabled: el.disabled === true ||
                  el.getAttribute('aria-disabled') === 'true',
    }));

    const controls = Array.from(
        drawer.querySelectorAll('input[type="radio"], input[type="checkbox"]')
    ).map((el) => ({
        type: el.type,
        id: el.id || null,
        name: el.name || null,
        value: el.value,
        checked: el.checked,
        visible: visible(el),
        className: (el.className || '').toString().slice(0, 90),
        labelText: clean(
            (el.id && document.querySelector(`label[for="${el.id}"]`)?.textContent) ||
            el.closest('label')?.textContent || ''
        ).slice(0, 60),
        parentHtml: clean(el.parentElement ? el.parentElement.outerHTML : '')
            .slice(0, 400),
    }));

    return {
        found: true,
        className: (drawer.className || '').toString(),
        text: clean(drawer.innerText).slice(0, 1200),
        clickables: clickables,
        controls: controls,
        html: drawer.outerHTML,
    };
}
"""


# The drawer is nested: the options render in the message area while whatever
# submits them may sit in a sibling. This looks page-wide instead.
PAGE_CONTROLS_SCRIPT = r"""
() => {
    const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();
    const visible = (el) => {
        const box = el.getBoundingClientRect();
        return box.width > 0 && box.height > 0;
    };

    const controls = Array.from(document.querySelectorAll(
        'button, [role="button"], input[type="submit"], [class*="btn" i], ' +
        '[class*="save" i], [class*="send" i], [class*="submit" i]'
    )).filter(visible).map((el) => ({
        tag: el.tagName.toLowerCase(),
        text: clean(el.textContent).slice(0, 40),
        className: (el.className || '').toString().slice(0, 120),
    }));

    const roots = Array.from(document.querySelectorAll('[class*="chatbot" i]'))
        .filter(visible);
    const root = roots.length ? roots[0] : null;

    return {
        controls: controls,
        rootClass: root ? (root.className || '').toString() : null,
        rootHtml: root ? root.outerHTML.slice(0, 6000) : '',
    };
}
"""


def snapshot(page, apply_cfg: dict, label: str, stamp: str) -> dict:
    """Record the drawer, and write its markup out for reading."""
    info = page.evaluate(DRAWER_SCRIPT, apply_cfg["panel"])
    if not info.get("found"):
        print(f"\n[{label}] no drawer on screen")
        return info

    html = info.pop("html", "")
    base = util.DEBUG_DIR / f"{stamp}-choice-{label}"
    base.with_suffix(".html").write_text(html, encoding="utf-8")
    base.with_suffix(".json").write_text(json.dumps(info, indent=2),
                                        encoding="utf-8")
    try:
        page.screenshot(path=str(base.with_suffix(".png")), full_page=False)
    except Exception:
        pass

    print(f"\n[{label}] drawer class: {info['className'][:80]}")
    print(f"[{label}] thread text:")
    for line in info["text"].split("\n")[-8:]:
        print(f"    {line[:100]}")

    print(f"\n[{label}] clickable controls in the drawer:")
    for item in info["clickables"]:
        state = " DISABLED" if item["disabled"] else ""
        print(f"    <{item['tag']}> {item['text']!r:<34} "
              f"class={item['className'][:46]!r}{state}")
    if not info["clickables"]:
        print("    none - nothing in the drawer looks clickable")

    print(f"\n[{label}] radio / checkbox controls:")
    for item in info["controls"]:
        print(f"    {item['type']:<8} id={str(item['id'])[:18]:<20} "
              f"name={str(item['name'])[:14]:<16} "
              f"checked={str(item['checked']):<6} "
              f"visible={str(item['visible']):<6} label={item['labelText']!r}")
    if not info["controls"]:
        print("    none - the options are not real inputs")

    return info


def main() -> int:
    wanted = (sys.argv[1] if len(sys.argv) > 1 else "").strip().lower()
    if not wanted:
        print(__doc__)
        return 2

    config = util.load_config()
    logger = util.setup_logging(verbose=True)
    if not util.has_signed_in():
        logger.error("Not signed in. Run .\\login.ps1 first.")
        return 2

    jobs_cfg = jobs_reader.jobs_config(config)
    apply_cfg = applier.apply_config(config)
    bank = Bank.load()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    util.DEBUG_DIR.mkdir(parents=True, exist_ok=True)

    with browser.browser_context(config, headed=True) as context:
        page = browser.blank_page(context)
        navigate(page, jobs_cfg["list_url"], logger)
        page.wait_for_timeout(4000)

        found = jobs_reader.collect_jobs(page, jobs_cfg, logger)["jobs"]
        job = next((row for row in found
                    if wanted in (row.get("title") or "").lower()), None)
        if job is None:
            print(f"\nNo job on this tab has {wanted!r} in its title.")
            return 1
        print(f"\nProbing: {job['title']} @ {job.get('company', '?')} "
              f"({job['id']})")

        card = jobs_reader.card_locator(page, jobs_cfg, job["id"])
        ticked, why = applier._tick(card, apply_cfg)
        if not ticked:
            print(f"\nCould not tick the card: {why}")
            return 1
        page.wait_for_timeout(800)  # Apply stays disabled until the tick lands
        if not applier._click_first(page, [apply_cfg["apply_button"]]):
            print("\nCould not press Apply.")
            return 1

        state, _ = applier.wait_after_apply(page, apply_cfg, logger)
        print(f"after Apply: {state}")
        if state != "questions":
            print(f"url now: {page.url}")
            snapshot(page, apply_cfg, "no-questions", stamp)
            return 0

        # Answer from the bank until a question offers options, then stop and
        # look: that is the question that stalls.
        asked: set[str] = set()
        given: set[str] = set()
        for round_number in range(8):
            panel, question = applier.wait_for_question(
                page, apply_cfg, logger, given=given, asked=asked,
                timeout_ms=25000 if round_number == 0 else 12000,
            )
            if not panel.get("open"):
                print("\nThe drawer closed before any options appeared.")
                print(f"url now: {page.url}")
                print(f"applied marker: "
                      f"{applier.applied_already(page, apply_cfg)!r}")
                snapshot(page, apply_cfg, "closed", stamp)
                return 0
            if not question:
                print("\nThe drawer is open but shows no question.")
                snapshot(page, apply_cfg, "no-question", stamp)
                return 0

            result = bank.resolve(question)
            print(f"\nQuestion: {question}")
            print(f"Bank says: {result.answer!r} "
                  f"(resolved={result.resolved})")

            if panel.get("choices"):
                print(f"Options offered: "
                      f"{[c['text'] for c in panel['choices']]}")
                before = snapshot(page, apply_cfg, "before-click", stamp)

                if not result.resolved:
                    print("\nThe bank cannot answer this one, so nothing was "
                          "clicked. The dump above is still the markup.")
                    return 0

                picked, _ = applier.choose_options(result.answer, panel)
                if not picked:
                    print("\nNo option matches the bank's answer; nothing "
                          "clicked.")
                    return 0
                target = picked[0][0]["text"]
                press = "save" in sys.argv[2:]
                print(f"\nClicking {target!r}"
                      + (" and pressing Save." if press
                         else " - and NOT pressing Save."))
                applier.select_choice(page, apply_cfg, target, logger)
                page.wait_for_timeout(1200)
                after = snapshot(page, apply_cfg, "after-click", stamp)

                if press:
                    how = "tagged Save"
                    ok = applier._click_tagged(page, "data-pr-save")
                    if not ok:
                        how = "configured Save"
                        ok = applier._click_first(page,
                                                  apply_cfg["save_button"])
                    print(f"\npressed Save via {how}: worked={ok}")
                    page.wait_for_timeout(3000)
                    panel2, next_question = applier.wait_for_question(
                        page, apply_cfg, logger, given={result.answer},
                        asked={question}, timeout_ms=12000)
                    print(f"drawer still open: {bool(panel2.get('open'))}")
                    print(f"next question: {next_question!r}")
                    print(f"applied marker: "
                          f"{applier.applied_already(page, apply_cfg)!r}")
                    if next_question or not panel2.get("open"):
                        print("\nThe answer registered: the drawer moved on.")
                    else:
                        print("\nThe drawer did not move on.")
                    return 0

                # The question that matters: did the control end up checked,
                # and is there anything left to press?
                checked = [c for c in after.get("controls", [])
                           if c["checked"]]
                print("\n--- what this means "
                      "----------------------------------------")
                print(f"controls checked after the click: "
                      f"{[c['labelText'] or c['value'] for c in checked]}")
                saves = [c for c in after.get("clickables", [])
                         if c["text"].strip()]
                print(f"buttons still on screen: "
                      f"{[c['text'] for c in saves]}")
                configured = apply_cfg["save_button"]
                hit = [selector for selector in configured
                       if page.locator(selector).count() > 0]
                print(f"configured Save selectors that match: {hit or 'none'}")

                # The options sit in the message area; anything that submits
                # them may be a sibling of it, so look across the whole page.
                wider = page.evaluate(PAGE_CONTROLS_SCRIPT)
                print("\nevery visible control on the page:")
                for item in wider["controls"]:
                    print(f"    <{item['tag']}> {item['text']!r:<26} "
                          f"class={item['className'][:52]!r}")
                print("\nthe chatbot root, as markup:")
                for line in wider["rootHtml"].split("><"):
                    print(f"    {line[:150]}")
                print(f"\nDumps in {util.DEBUG_DIR}")
                return 0

            if not result.resolved:
                print("\nUnknown question and no options; stopping.")
                return 0
            if not applier._click_tagged(page, "data-pr-input",
                                         fill=result.answer):
                print("\nCould not type into the drawer.")
                return 1
            applier._click_tagged(page, "data-pr-save") or \
                applier._click_first(page, apply_cfg["save_button"]) or \
                applier._press_enter(page, "data-pr-input")
            given.add(result.answer.strip())
            asked.add(question)
            page.wait_for_timeout(1500)

    print("\nRan out of rounds before finding a choice question.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
