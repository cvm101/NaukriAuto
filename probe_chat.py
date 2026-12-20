r"""Record the structure of Naukri's apply question panel while YOU drive.

The question panel only exists after Apply is clicked, and an application
cannot be withdrawn. So instead of the script applying to something to find
out how the panel is built, you apply to one job by hand and this watches:
every time the panel changes it records the question, the input and the
buttons.

That gives the apply loop real markup to work against, the same way the job
list was built, without a single automated submission happening first.

This script never clicks anything. It only looks.

Run:  .\probe.ps1 -Chat
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from datetime import datetime

from refresher import browser, jobs as jobs_reader, util
from refresher.site import navigate

WATCH_SECONDS = 240
POLL_MS = 900

# Anything that could hold a question: a dialog, or a container whose class
# hints at a chat/drawer/modal, that also contains a text input or a button.
PANEL_SCRIPT = r"""
() => {
    const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();
    const visible = (el) => {
        const rect = el.getBoundingClientRect();
        return rect.width > 20 && rect.height > 20;
    };

    const selector = [
        '[role="dialog"]',
        '[class*="chat" i]',
        '[class*="bot" i]',
        '[class*="drawer" i]',
        '[class*="modal" i]',
        '[class*="popup" i]',
        '[class*="question" i]',
    ].join(', ');

    let nodes = [];
    try {
        nodes = Array.from(document.querySelectorAll(selector));
    } catch (err) {
        nodes = Array.from(document.querySelectorAll('[role="dialog"]'));
    }

    const describe = (el) => ({
        tag: el.tagName.toLowerCase(),
        id: el.id || null,
        className: clean((el.className || '').toString()).slice(0, 160),
        placeholder: el.getAttribute ? el.getAttribute('placeholder') : null,
        type: el.getAttribute ? el.getAttribute('type') : null,
        text: clean(el.textContent).slice(0, 120),
        disabled: el.disabled === true,
    });

    const panels = [];
    for (const node of nodes) {
        if (!visible(node)) continue;
        const inputs = Array.from(
            node.querySelectorAll('input, textarea, [contenteditable="true"]')
        ).filter(visible);
        const buttons = Array.from(
            node.querySelectorAll('button, [role="button"]')
        ).filter(visible);
        const radios = Array.from(
            node.querySelectorAll('input[type="radio"], input[type="checkbox"]')
        );
        if (!inputs.length && !buttons.length) continue;

        // Innermost panel only: skip a node that merely contains another match.
        if (nodes.some((other) => other !== node && node.contains(other)
                        && visible(other))) {
            continue;
        }

        // Short standalone texts, one of which is the question itself.
        const texts = Array.from(node.querySelectorAll('*'))
            .filter((el) => visible(el) && el.children.length === 0)
            .map((el) => ({
                className: clean((el.className || '').toString()).slice(0, 90),
                tag: el.tagName.toLowerCase(),
                text: clean(el.textContent),
            }))
            .filter((item) => item.text && item.text.length < 220);

        panels.push({
            panel: describe(node),
            inputs: inputs.map(describe),
            buttons: buttons.map(describe),
            choiceCount: radios.length,
            texts: texts,
            html: node.outerHTML.slice(0, 6000),
        });
    }

    return {
        url: location.href,
        panels: panels,
        appliedMarkers: Array.from(document.querySelectorAll('*'))
            .filter((el) => el.children.length === 0)
            .map((el) => clean(el.textContent))
            .filter((text) => /applied|application sent|successfully/i.test(text))
            .slice(0, 5),
    };
}
"""


def fingerprint(snapshot: dict) -> str:
    """Identity of a panel state, so only real changes are recorded."""
    payload = json.dumps(
        [
            {
                "panel": p["panel"],
                "inputs": p["inputs"],
                "buttons": p["buttons"],
                "texts": [t["text"] for t in p["texts"]],
            }
            for p in snapshot["panels"]
        ],
        sort_keys=True,
    )
    return hashlib.sha1(payload.encode()).hexdigest()


def likely_question(panel: dict) -> str | None:
    """The question is usually the only sentence ending in a question mark."""
    asks = [t["text"] for t in panel["texts"] if t["text"].endswith("?")]
    if asks:
        return max(asks, key=len)
    longest = sorted(panel["texts"], key=lambda t: -len(t["text"]))
    return longest[0]["text"] if longest else None


def main() -> int:
    config = util.load_config()
    logger = util.setup_logging(verbose=False)

    if not util.has_signed_in():
        logger.error("Not signed in. Run .\\login.ps1 first.")
        return 2

    jobs_cfg = jobs_reader.jobs_config(config)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    util.DEBUG_DIR.mkdir(parents=True, exist_ok=True)
    snapshots: list[dict] = []

    print("\n" + "=" * 68)
    print("  YOU drive this one. The script only watches and records.")
    print("=" * 68)
    print("""
  1. A browser window opens on your recommended jobs.
  2. Pick ONE job you would genuinely be happy to be contacted about.
     An application cannot be withdrawn once sent.
  3. Tick it, click Apply, and answer the questions yourself.
  4. Every time the question panel changes, the structure is recorded.

  Recording for up to {seconds} seconds. Press Ctrl+C when you are done.
""".format(seconds=WATCH_SECONDS))
    input("  Press Enter to open the browser... ")

    with browser.browser_context(config, headed=True) as context:
        page = browser.blank_page(context)
        navigate(page, jobs_cfg["list_url"], logger)
        page.wait_for_timeout(3000)

        if any(m in page.url.lower() for m in ("login", "nlogin")):
            logger.error("Redirected to %s - session expired. Run .\\login.ps1",
                         page.url)
            return 1

        print("  Page is open. Go ahead and apply to one job.\n")
        seen: set[str] = set()
        deadline = time.time() + WATCH_SECONDS

        try:
            while time.time() < deadline:
                try:
                    snapshot = page.evaluate(PANEL_SCRIPT)
                except Exception as error:
                    logger.debug("poll failed: %s", error)
                    page.wait_for_timeout(POLL_MS)
                    continue

                if snapshot["panels"]:
                    key = fingerprint(snapshot)
                    if key not in seen:
                        seen.add(key)
                        snapshot["captured_at"] = datetime.now().isoformat(
                            timespec="seconds")
                        snapshots.append(snapshot)
                        for panel in snapshot["panels"]:
                            question = likely_question(panel)
                            inputs = ", ".join(
                                f"{i['tag']}[{i.get('placeholder') or i.get('type') or ''}]"
                                for i in panel["inputs"]) or "none"
                            buttons = ", ".join(
                                f"{b['text'] or '?'}{' (disabled)' if b['disabled'] else ''}"
                                for b in panel["buttons"]) or "none"
                            print(f"  [{len(snapshots):>2}] {question or '(no text)'}")
                            print(f"       inputs: {inputs}")
                            print(f"       buttons: {buttons}")
                            if panel["choiceCount"]:
                                print(f"       choices: {panel['choiceCount']}")

                page.wait_for_timeout(POLL_MS)
        except KeyboardInterrupt:
            print("\n  Stopped by you.")

    base = util.DEBUG_DIR / f"{stamp}-chat-probe"
    base.with_suffix(".json").write_text(
        json.dumps(snapshots, indent=2), encoding="utf-8"
    )

    print(f"\n  Captured {len(snapshots)} distinct panel states.")
    if not snapshots:
        print("""
  Nothing was captured. Either no application was started, or the panel is
  built in a way these selectors missed. The JSON is still written; send it
  over and the selectors can be widened.""")
    else:
        classes = {
            p["panel"]["className"]
            for snap in snapshots for p in snap["panels"]
        }
        print("\n  Panel containers seen:")
        for name in sorted(classes):
            print(f"    {name}")

    print(f"\n  Wrote: {base.with_suffix('.json')}")
    print("\n  Nothing was clicked by the script. Every action was yours.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
