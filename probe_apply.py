r"""Read-only probe of the apply affordances on the recommended-jobs page.

Answers one question the saved page could not: which cards Naukri applies to
in-house. Those show a checkbox and count towards the "select upto 5 jobs"
batch; the rest hand you off to a company site. The checkbox is rendered by
JavaScript, so it can only be seen live.

What this does: reads the page, then HOVERS a few cards, because the checkbox
may only render on hover. Hovering is the only interaction.

What this never does: tick a checkbox, click Apply, or submit anything.

Run:  .\probe.ps1 -Apply
"""

from __future__ import annotations

import json
import sys
from datetime import datetime

from refresher import browser, jobs as jobs_reader, util
from refresher.site import navigate

# Per card: is there a checkbox container, and does it actually contain
# anything? Plus any text that marks an external application.
CARDS_SCRIPT = r"""
(cfg) => {
    const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();
    const cards = Array.from(document.querySelectorAll(cfg.card));

    return cards.map((card, index) => {
        const box = card.querySelector('.tuple-check-box, [class*="check-box"]');
        const title = card.querySelector('p.title, .title');
        const text = clean(card.innerText).toLowerCase();
        return {
            index: index,
            id: card.getAttribute(cfg.id_attribute),
            title: clean(title ? title.textContent : '').slice(0, 60),
            hasBox: !!box,
            boxChildren: box ? box.children.length : 0,
            boxHtml: box ? clean(box.innerHTML).slice(0, 160) : null,
            inputs: card.querySelectorAll('input').length,
            companySite: text.includes('company site') || text.includes('apply on company'),
        };
    });
}
"""

PAGE_SCRIPT = r"""
() => {
    const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();
    const button = document.querySelector(
        '.multi-apply-button, button[class*="apply"]'
    );
    const capText = Array.from(document.querySelectorAll('div, span, p'))
        .map((el) => clean(el.textContent))
        .find((text) => /select\s+upto\s+\d+\s+job/i.test(text));

    return {
        applyButton: button ? {
            text: clean(button.textContent),
            disabled: button.disabled === true ||
                      button.className.indexOf('opaque') !== -1,
            className: button.className,
        } : null,
        capText: capText || null,
        checkboxInputs: document.querySelectorAll('input[type="checkbox"]').length,
    };
}
"""

HOVER_SAMPLE = 6


def main() -> int:
    config = util.load_config()
    logger = util.setup_logging(verbose=True)

    if not util.has_signed_in():
        logger.error("Not signed in. Run .\\login.ps1 first.")
        return 2

    jobs_cfg = jobs_reader.jobs_config(config)
    script_args = {
        "card": jobs_cfg["card"],
        "id_attribute": jobs_cfg.get("id_attribute", "data-job-id"),
    }
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    util.DEBUG_DIR.mkdir(parents=True, exist_ok=True)

    with browser.browser_context(config, headed=True) as context:
        page = browser.blank_page(context)
        navigate(page, jobs_cfg["list_url"], logger)
        page.wait_for_timeout(4000)

        if any(m in page.url.lower() for m in ("login", "nlogin")):
            logger.error("Redirected to %s - session expired. Run .\\login.ps1", page.url)
            return 1

        page_info = page.evaluate(PAGE_SCRIPT)
        before = page.evaluate(CARDS_SCRIPT, script_args)
        logger.info("read %d cards before hovering", len(before))

        # Hover a sample: the checkbox may only be rendered on hover.
        hovered = []
        for card in before[:HOVER_SAMPLE]:
            if not card["id"]:
                continue
            locator = jobs_reader.card_locator(page, jobs_cfg, card["id"])
            try:
                locator.hover(timeout=4000)
                page.wait_for_timeout(500)
            except Exception as error:
                logger.debug("could not hover %s: %s", card["id"], error)
                continue
            after = page.evaluate(CARDS_SCRIPT, script_args)
            match = next((c for c in after if c["id"] == card["id"]), None)
            if match:
                hovered.append({"before": card, "after": match})

        after_all = page.evaluate(CARDS_SCRIPT, script_args)
        page_after = page.evaluate(PAGE_SCRIPT)

        report = {
            "page_before": page_info,
            "page_after_hover": page_after,
            "cards_before": before,
            "cards_after": after_all,
            "hover_pairs": hovered,
        }
        base = util.DEBUG_DIR / f"{stamp}-apply-probe"
        base.with_suffix(".json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        base.with_suffix(".html").write_text(page.content(), encoding="utf-8")
        page.screenshot(path=str(base.with_suffix(".png")), full_page=False)

    print()
    print(f"Cards on the page: {len(before)}")
    print(f"Checkbox inputs before hover: {page_info['checkboxInputs']}")
    print(f"Checkbox inputs after hover:  {page_after['checkboxInputs']}")
    print(f"Batch cap text: {page_info['capText'] or page_after['capText']!r}")
    print(f"Apply button: {page_info['applyButton']}")

    populated = [c for c in after_all if c["boxChildren"]]
    print(f"\nCards whose checkbox container has content: "
          f"{len(populated)} of {len(after_all)}")

    print("\nHover results:\n")
    for pair in hovered:
        b, a = pair["before"], pair["after"]
        print(f"  {a['title'][:44]:<46} children {b['boxChildren']} -> "
              f"{a['boxChildren']}, inputs {b['inputs']} -> {a['inputs']}")

    sample = next((c for c in after_all if c["boxHtml"]), None)
    if sample:
        print(f"\nFirst non-empty checkbox container:\n  {sample['boxHtml']}")
    else:
        print("\nNo checkbox container ever had content. The checkbox may need a")
        print("different trigger, or these jobs are not Naukri-apply eligible.")

    print(f"\nWrote:\n  {base.with_suffix('.json')}\n  {base.with_suffix('.html')}"
          f"\n  {base.with_suffix('.png')}")
    print("\nHovering was the only interaction. No checkbox was ticked, no Apply")
    print("button was clicked, nothing was submitted.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
