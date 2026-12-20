"""Apply to Naukri jobs, one at a time, answering only what is known.

Design rules, in order of importance:

1. An application cannot be withdrawn, so dry-run is the default everywhere and
   a real submission needs an explicit flag.
2. One job per batch. Naukri allows five, but if a job asks something the bank
   does not know, the damage is then limited to that single job instead of
   leaving four half-answered applications behind.
3. Never invent an answer. An unknown question stops that application and is
   recorded for you to answer later.
4. Everything that is submitted is written to an audit log with the exact
   answers used, because it went out under your name.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime

from . import util
from .answers import Bank
from .match import parse_years

AUDIT_PATH = util.LOG_DIR / "applications.jsonl"
PASS_LOG_PATH = util.LOG_DIR / "pass_reasons.jsonl"

# Which cards Naukri applies to in-house: the ones showing a checkbox icon.
ELIGIBLE_SCRIPT = r"""
(cfg) => {
    const cards = Array.from(document.querySelectorAll(cfg.card));
    return cards.map((card) => {
        let marker = null;
        try {
            marker = card.querySelector(cfg.eligible_marker);
        } catch (err) {
            marker = null;
        }
        return {
            id: card.getAttribute(cfg.id_attribute),
            eligible: !!marker,
        };
    }).filter((row) => row.id);
}
"""

# Reading the panel is done in one shot: which question is showing, is there a
# text box, are there choices, is Save enabled.
PANEL_SCRIPT = r"""
(cfg) => {
    const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();
    const visible = (el) => {
        const rect = el.getBoundingClientRect();
        return rect.width > 10 && rect.height > 10;
    };

    // The messages and the input box live in SIBLING containers, both of whose
    // classes match "chat". Scoping to the innermost match picks the message
    // list and loses the input, so take the OUTERMOST container that holds a
    // text input - that is the drawer holding both.
    let candidates = [];
    try {
        candidates = Array.from(document.querySelectorAll(cfg.panel)).filter(visible);
    } catch (err) {
        candidates = [];
    }
    if (!candidates.length) return { open: false };

    // Only inputs that can actually be used: answered option widgets are left
    // in the message list, just hidden. Counting those kept the message list
    // looking like the panel, so the text box - a sibling of it - was out of
    // scope and the next typed question had nowhere to go.
    const holdsInput = (el) => Array.from(el.querySelectorAll(
        'input, textarea, [contenteditable="true"]'
    )).some(visible);
    const readTexts = (el) => Array.from(el.querySelectorAll('*'))
        .filter((node) => visible(node) && node.children.length === 0)
        .map((node) => clean(node.textContent))
        .filter((text) => text && text.length > 2 && text.length < 240);

    // Button labels are not conversation: counting them makes the input
    // container look like the panel, since it holds the box and a Save.
    const NOISE = /^(save|send|submit|next|continue|cancel|close|skip|type message.*)$/i;
    const saidCount = (el) => readTexts(el).filter(
        (text) => !NOISE.test(text)
    ).length;

    // "drawer" also matches Naukri's navbar profile menu, so a candidate only
    // counts as the question panel if it holds a conversation: something said
    // AND the message box. Of those, the innermost is the drawer rather than
    // any page-level dialog wrapped around it.
    const speaks = candidates.filter(
        (el) => holdsInput(el) && saidCount(el) > 0
    );
    const innermost = (list) => list.filter(
        (el) => !list.some((other) => other !== el && el.contains(other))
    )[0] || null;

    let panel = innermost(speaks);
    if (!panel) {
        // No input yet: the chattiest candidate is the one rendering messages.
        const ranked = candidates
            .map((el) => [saidCount(el), el])
            .filter((pair) => pair[0] > 0)
            .sort((a, b) => b[0] - a[0]);
        panel = ranked.length ? ranked[0][1] : null;
    }
    if (!panel) return { open: false };

    const scope = panel;
    const texts = readTexts(scope);

    const firstMatch = (selectors) => {
        for (const selector of selectors || []) {
            let found = [];
            try {
                found = Array.from(scope.querySelectorAll(selector)).filter(visible);
            } catch (err) {
                // Playwright-only syntax such as :visible is not valid CSS here.
                continue;
            }
            if (found.length) return found;
        }
        return [];
    };

    // Tags from an earlier read may sit on controls that have since been
    // replaced, so clear them before re-tagging.
    document.querySelectorAll('[data-pr-choice], [data-pr-input], [data-pr-save],'
                              + ' [data-pr-control]')
        .forEach((el) => {
            el.removeAttribute('data-pr-choice');
            el.removeAttribute('data-pr-input');
            el.removeAttribute('data-pr-save');
            el.removeAttribute('data-pr-control');
        });

    const inputs = firstMatch(cfg.text_input);
    if (inputs.length) inputs[0].setAttribute('data-pr-input', '1');

    // Options are gathered from EVERY selector, not the first that matches
    // something: the bot avatar sits in a "chipMsg" div, so a chip selector
    // hits that and hides the real radios behind it.
    const allMatches = (selectors) => {
        const out = [];
        for (const selector of selectors || []) {
            let found = [];
            try {
                found = Array.from(scope.querySelectorAll(selector));
            } catch (err) {
                continue;
            }
            for (const el of found) if (!out.includes(el)) out.push(el);
        }
        return out;
    };

    // A radio is 13px square and its label is a SIBLING, not a parent, so the
    // label is both the readable text and the better click target.
    //
    // Naukri reuses id="Yes" for every question's widget, so a document-wide
    // label[for="Yes"] lookup can return another question's label - and
    // clicking that ticks a stale radio while this one stays empty. Resolve
    // within the input's own container first and only then fall back.
    const labelFor = (control) => {
        if (!control) return null;
        const own = control.closest('label');
        if (own) return own;

        let sibling = control.nextElementSibling;
        while (sibling) {
            if (sibling.tagName === 'LABEL') return sibling;
            sibling = sibling.nextElementSibling;
        }
        const near = control.parentElement
            && control.parentElement.querySelector('label');
        if (near) return near;

        if (!control.id) return null;
        try {
            return scope.querySelector('label[for="' + control.id + '"]');
        } catch (err) {
            return null;
        }
    };
    const controlOf = (el) => (
        el.matches('input[type="radio"], input[type="checkbox"]')
            ? el
            : el.querySelector('input[type="radio"], input[type="checkbox"]')
    );
    const shown = (el) => {
        const rect = el.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0;
    };

    const seen = new Set();
    const choices = [];
    allMatches(cfg.choice).forEach((el) => {
        const box = controlOf(el);
        const label = labelFor(box);
        const target = label || el;
        const text = clean(label ? label.textContent : el.textContent)
            || clean(el.getAttribute('aria-label') || (box && box.value) || '');

        if (!text || text.length > 80) return;
        if (!shown(target) && !shown(el)) return;
        const key = text.toLowerCase();
        if (seen.has(key)) return;
        seen.add(key);

        target.setAttribute('data-pr-choice', String(choices.length));
        // The control is tagged separately: clicking the label is the natural
        // gesture, but ticking the input is the reliable fallback.
        if (box) box.setAttribute('data-pr-control', String(choices.length));
        choices.push({
            text: text,
            index: choices.length,
            kind: box ? box.type : 'button',
            checked: box
                ? !!box.checked
                : (el.getAttribute('aria-checked') === 'true'
                   || /selected|active|checked/i.test(el.className || '')),
        });
    });

    // Find Save by its label rather than the config selectors, which use
    // Playwright syntax. It has to be looked for in the whole drawer, not the
    // panel: options are real radio inputs, so the message list qualifies as
    // the panel and Save sits in a sibling footer, outside it.
    const wrappers = candidates.filter(
        (el) => el === scope || el.contains(scope)
    );
    const drawer = wrappers.filter(
        (el) => !wrappers.some((other) => other !== el && other.contains(el))
    )[0] || scope;

    // Naukri's Save is a plain div, and a nested one: container > send >
    // sendMsg, all reading "Save". The innermost carries the handler.
    //
    // Deepest first, THEN visible, because textContent ignores visibility: a
    // wrapper around a hidden Save reads as "Save" itself, and tagging that
    // wrapper reports a submit that never happened - the typed answer then sat
    // in the box unsent, since Enter is only tried when Save is missing.
    const SUBMIT = /^(save|send|submit|next|continue)$/i;
    const labelled = Array.from(drawer.querySelectorAll(
        'button, [role="button"], div, span, a'
    )).filter((el) => SUBMIT.test(clean(el.textContent)));
    const deepest = labelled.filter(
        (el) => !labelled.some((other) => other !== el && el.contains(other))
    );
    const save = deepest.filter(visible)[0];
    if (save) save.setAttribute('data-pr-save', '1');

    return {
        open: true,
        texts: texts.slice(0, 20),
        hasInput: inputs.length > 0,
        inputDisabled: inputs.length
            ? !!(inputs[0].disabled || inputs[0].readOnly) : false,
        choices: choices.slice(0, 20),
        multi: choices.some((choice) => choice.kind === 'checkbox'),
        hasSave: !!save,
        panelClass: clean((panel.className || '').toString()).slice(0, 120),
        html: panel.outerHTML.slice(0, 4000),
    };
}
"""

# The panel opens with a greeting and instructions before the first question
# arrives. Treating those as questions is how the first live run stopped.
CHATTER = re.compile(
    r"thank you for showing interest"
    r"|kindly answer"
    r"|answer all the recruiter"
    r"|successfully apply"
    r"|please answer"
    r"|^hi\b|^hello\b",
    re.I,
)
UI_NOISE = re.compile(
    r"^(save|send|cancel|close|skip|next|submit|type message.*)$", re.I
)


def pick_question(texts: list[str], given: set[str] | None = None,
                  asked: set[str] | None = None) -> str | None:
    """The question being asked, ignoring greetings, labels and our own replies.

    The transcript grows downwards and echoes back what we typed, so the newest
    message that is neither chatter nor one of our answers is the live question.
    """
    given = given or set()
    asked = asked or set()

    useful = [
        text.strip() for text in texts
        if text.strip()
        and not CHATTER.search(text)
        and not UI_NOISE.match(text.strip())
        and text.strip() not in given
    ]
    if not useful:
        return None

    # Anything already answered is history; if nothing is new, hand back the
    # old question so the caller can tell the thread has not moved on.
    fresh = [text for text in useful if text not in asked]
    pool = fresh or useful
    asks = [text for text in pool if "?" in text]
    return asks[-1] if asks else pool[-1]


def wait_for_question(page, apply_cfg: dict, logger: logging.Logger,
                      given: set[str] | None = None,
                      asked: set[str] | None = None,
                      timeout_ms: int = 25000, poll_ms: int = 1000
                      ) -> tuple[dict, str | None]:
    """Wait for a real question, not the greeting.

    The panel renders its intro immediately and the first question a few
    seconds later, so this polls until something answerable appears.
    """
    deadline = time.monotonic() + timeout_ms / 1000
    asked = asked or set()
    panel: dict = {}
    question = None

    while time.monotonic() < deadline:
        panel = read_panel(page, apply_cfg)
        if not panel.get("open"):
            return panel, None

        # Option labels are on screen as plain text too, and they linger for a
        # moment after one is picked. They are answers, never questions.
        ignore = set(given or set()) | {
            choice["text"] for choice in panel.get("choices") or []
        }
        question = pick_question(panel.get("texts") or [], ignore, asked)
        ready = panel.get("hasInput") or panel.get("choices")
        # A question we have already answered is the transcript, not a prompt:
        # keep waiting for the next one to render.
        if question and ready and question not in asked:
            return panel, question

        logger.debug("waiting for a question; panel texts: %s",
                     panel.get("texts"))
        page.wait_for_timeout(poll_ms)

    # Timed out: hand back whatever is showing so the caller can see the
    # thread stopped moving.
    return panel, question


@dataclass
class Outcome:
    job_id: str
    title: str
    company: str
    status: str  # applied | would-apply | stopped | failed | skipped | unclear
    answered: list[dict] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    detail: str = ""

    def summary(self) -> str:
        bits = [f"{self.status}: {self.title[:44]} @ {self.company[:24]}"]
        if self.answered:
            bits.append(f"answered {len(self.answered)}")
        if self.unknown:
            bits.append(f"unknown: {'; '.join(self.unknown)}")
        if self.detail:
            bits.append(self.detail)
        return " | ".join(bits)


def apply_config(config: dict, site: str = "naukri") -> dict:
    cfg = config.get("sites", {}).get(site, {}).get("apply")
    if not cfg:
        raise util.SelectorMiss(f"no 'apply' configuration for site {site!r}")
    return cfg


def audit(entry: dict) -> None:
    AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
    entry = {"at": datetime.now().isoformat(timespec="seconds"), **entry}
    with AUDIT_PATH.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def read_audit() -> list[dict]:
    if not AUDIT_PATH.exists():
        return []
    rows = []
    for line in AUDIT_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def log_pass_reasons(counts: dict[str, int]) -> None:
    """Record why jobs were passed over this run, aggregated by reason.

    One line per run rather than one per job that did not match - the tally
    is what is useful for tuning `title_keywords` / `title_excludes` /
    `locations` later, not the individual card.
    """
    if not counts:
        return
    PASS_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    entry = {"at": datetime.now().isoformat(timespec="seconds"), "counts": counts}
    with PASS_LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def read_pass_reasons() -> list[dict]:
    if not PASS_LOG_PATH.exists():
        return []
    rows = []
    for line in PASS_LOG_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def applied_today() -> list[dict]:
    today = date.today().isoformat()
    return [
        row for row in read_audit()
        if row.get("status") == "applied" and row.get("at", "").startswith(today)
    ]


def already_applied_ids() -> set[str]:
    """Jobs never to touch again.

    An unclear outcome counts: it may have gone through, and a duplicate
    application is worse than a missed one. So does blocked, which means the
    employer wants a form filled somewhere off Naukri - retrying that spends an
    attempt every run on a job that can never be finished here.
    """
    return {
        row.get("job_id")
        for row in read_audit()
        if row.get("status") in ("applied", "unclear", "blocked")
    }


def job_key(title: str, company: str) -> tuple[str, str]:
    """A fingerprint for a listing that survives it getting a different id.

    The recommended-jobs page renders the same physical opening under more
    than one tab, and Naukri gives that render its own job id each time - so
    two cards with different ids can be the same job, applied to twice inside
    one run. Title + company is loose (two genuinely different openings can
    share both), but skipping a possible duplicate is safer than applying to
    the same job under your name a second time.
    """
    return (_norm(title), _norm(company))


def already_applied_keys() -> set[tuple[str, str]]:
    """Title/company fingerprints never to touch again, alongside job ids.

    Catches the case a bare id check misses: the identical listing carries a
    different id on another tab, or the recruiter reposts it minutes later
    under a new id while a run is still going.
    """
    return {
        job_key(row.get("title", ""), row.get("company", ""))
        for row in read_audit()
        if row.get("status") in ("applied", "unclear", "blocked")
        and row.get("title")
    }


def eligibility(page, jobs_cfg: dict, apply_cfg: dict) -> dict[str, bool]:
    rows = page.evaluate(ELIGIBLE_SCRIPT, {
        "card": jobs_cfg["card"],
        "id_attribute": jobs_cfg.get("id_attribute", "data-job-id"),
        "eligible_marker": apply_cfg["eligible_marker"],
    })
    return {row["id"]: row["eligible"] for row in rows}


def read_panel(page, apply_cfg: dict) -> dict:
    try:
        return page.evaluate(PANEL_SCRIPT, {
            "panel": apply_cfg["panel"],
            "text_input": apply_cfg["text_input"],
            "choice": apply_cfg["choice"],
        })
    except Exception as exc:
        # Naukri sometimes navigates away (e.g. direct apply redirect) while we
        # are still reading the panel. Treat it as "panel closed / no questions".
        if "execution context was destroyed" in str(exc).lower():
            return {"open": False, "navigated": True}
        raise


def _click_first(page, selectors: list[str], timeout_ms: int = 4000) -> bool:
    for selector in selectors:
        locator = page.locator(selector).first
        try:
            if locator.count() and locator.is_visible():
                locator.click(timeout=timeout_ms)
                return True
        except Exception:
            continue
    return False


def _click_tagged(page, attribute: str, value: str = "1",
                  fill: str | None = None, timeout_ms: int = 4000,
                  force: bool = False) -> bool:
    """Act on an element the panel reader tagged.

    Tagging is how a control is addressed exactly: matching on visible text
    risks hitting the same words in a job card behind the drawer.
    """
    locator = page.locator(f"[{attribute}='{value}']").first
    try:
        if locator.count() == 0:
            return False
        if not force:
            locator.scroll_into_view_if_needed(timeout=timeout_ms)
        if fill is None:
            locator.click(timeout=timeout_ms, force=force)
        else:
            locator.fill(fill, timeout=timeout_ms)
        return True
    except Exception:
        return False


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


# A skill question often arrives as bands rather than a text box: "0-1 years",
# "1-2 years", "Less than 1 year", "5+ years". The bank holds one figure, so
# the answer is whichever band contains it - on text alone, "1 year 2 months"
# matches none of them and the application stops for nothing.
BAND_NONE = re.compile(r"\b(fresher|no experience|none|not applicable|n\.?a\.?)\b",
                       re.I)
BAND_RANGE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:-|\u2013|to)\s*(\d+(?:\.\d+)?)", re.I)
BAND_UNDER = re.compile(r"(?:less than|under|below|up\s*to|upto|<)\s*(\d+(?:\.\d+)?)",
                        re.I)
BAND_OVER = re.compile(r"(?:more than|greater than|above|over|at least|>)\s*"
                       r"(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*\+", re.I)
BAND_BARE = re.compile(r"\s*(\d+(?:\.\d+)?)\s*(?:years?|yrs?|months?|mos?)?\s*", re.I)


def _band(text: str) -> tuple[float, float | None] | None:
    """The span of experience an option describes, in years, or None.

    A high of None means open ended. A band whose ends are equal is a single
    figure, matched loosely, so "1 year" still answers 1 year 2 months.
    """
    label = (text or "").strip()
    if not label:
        return None
    if BAND_NONE.search(label):
        return (0.0, 0.0)

    in_months = bool(re.search(r"\bmonths?\b|\bmos?\b", label, re.I))

    def years(value: str) -> float:
        number = float(value)
        return round(number / 12, 2) if in_months else number

    found = BAND_RANGE.search(label)
    if found:
        return (years(found.group(1)), years(found.group(2)))
    found = BAND_UNDER.search(label)
    if found:
        return (0.0, years(found.group(1)))
    found = BAND_OVER.search(label)
    if found:
        return (years(found.group(1) or found.group(2)), None)
    found = BAND_BARE.fullmatch(label)
    if found:
        value = years(found.group(1))
        return (value, value)
    return None


def match_band(answer: str, choices: list[dict]) -> dict | None:
    """The option whose band of years contains the answer, or nothing.

    The narrowest containing band wins, and a band the figure sits inside
    beats one it merely touches the top of: at exactly 1 year, "1-2 years" is
    the intended answer rather than "0-1 years".
    """
    value = parse_years(answer)
    if value is None and BAND_NONE.search(answer or ""):
        value = 0.0  # "No experience" is a figure too, and Fresher is its band
    if value is None:
        return None

    best: tuple[int, float, dict] | None = None
    for choice in choices:
        band = _band(choice.get("text", ""))
        if band is None:
            continue
        low, high = band

        if high is not None and low == high:
            # Fresher means none at all, so six months is "less than a year"
            # rather than the zero band it rounds down to.
            if low == 0.0 and value > 0:
                continue
            if low != 0.0 and int(value) != int(low):
                continue
            inside, width = 1, 0.0
        else:
            if value < low or (high is not None and value > high):
                continue
            width = (high - low) if high is not None else 99.0
            inside = 1 if high is None or value < high else 0

        candidate = (inside, -width, choice)
        if best is None or candidate[:2] > best[:2]:
            best = candidate
    return best[2] if best else None


# A "question" that is really an instruction to go and fill something in
# elsewhere: a Google form, a document link, a careers portal.
OFF_SITE_FORM = re.compile(r"https?://\S+", re.I)

YES_NO = re.compile(r"^(yes|yeah|yep|no|nope|true|false)\b", re.I)
SAME_AS = {"yeah": "yes", "yep": "yes", "true": "yes",
           "nope": "no", "false": "no"}


def _polarity(text: str) -> str | None:
    """Whether a phrase begins by saying yes or by saying no."""
    found = YES_NO.match((text or "").strip())
    if not found:
        return None
    word = found.group(1).lower()
    return SAME_AS.get(word, word)


def match_choice_scored(answer: str, choices: list[dict]
                        ) -> tuple[dict | None, float]:
    """The option that says what the answer says, plus how sure that is.

    The confidence mirrors how the match was found - an exact match is
    certain, a band or a polarity match is a step looser, and a bare
    substring is the loosest pass tried before giving up. It is recorded
    alongside the answer so a run's log can be scanned afterwards for the
    matches worth a second look, without changing which option gets clicked.
    """
    target = _norm(answer)
    if not target:
        return None, 0.0
    scored = [(_norm(choice["text"]), choice) for choice in choices]

    for text, choice in scored:
        if text == target:
            return choice, 1.0

    # Arithmetic before the loose text pass: at 2 years exactly, "2-5 years"
    # is the band meant, but "2 years" is also a substring of "1-2 years".
    banded = match_band(answer, choices)
    if banded is not None:
        return banded, 0.85

    # A yes or a no is the answer, whatever qualification follows it. Recruiters
    # write the qualification into the option too - "No, would need at least 30
    # Days" against an answer of "No - 60 days notice, buyout possible" - and
    # neither contains the other, so the text passes miss it entirely.
    wanted = _polarity(target)
    if wanted:
        same = [(text, choice) for text, choice in scored
                if _polarity(text) == wanted]
        if same:
            # Several options can share a polarity ("No, 30 days" and "No, 60
            # days"), so prefer the one with most words in common.
            words = set(target.split())
            best_text, best_choice = max(
                same, key=lambda item: len(words & set(item[0].split())))
            overlap = len(words & set(best_text.split()))
            return best_choice, (0.65 if overlap else 0.5)

    for text, choice in scored:
        if text and (text in target or target in text):
            return choice, 0.55
    return None, 0.0


def match_choice(answer: str, choices: list[dict]) -> dict | None:
    """The option that says what the answer says, or nothing."""
    return match_choice_scored(answer, choices)[0]


_SKIP_RE = re.compile(
    r"\b(skip|prefer not (to answer)?|not (applicable|apply)|n/?a)\b", re.I)

# Naukri sometimes surfaces its own error page text as a "question".
# These are never real recruiter questions — close the drawer and move on.
_NAUKRI_ERROR_RE = re.compile(
    r"something went wrong[.!]?\s*(please\s+try\s+again)?", re.I)


def _find_skip_choice(panel: dict) -> dict | None:
    """A choice that explicitly offers to skip or opt out, if one is present."""
    for choice in panel.get("choices") or []:
        if _SKIP_RE.search(choice.get("text", "")):
            return choice
    return None


def choose_options(answer: str, panel: dict
                   ) -> tuple[list[tuple[dict, float]], list[str]]:
    """Which options to click for this answer, and which parts found nothing.

    A multi-select answer is written comma separated in the bank. Parts with no
    matching option are reported but not fatal - the option simply may not be
    offered - whereas matching nothing at all is. Each pick carries the
    confidence it was found with, so a loose match can be flagged for review
    without holding up the click that answers the question.
    """
    choices = panel.get("choices") or []
    parts = ([part.strip() for part in re.split(r"[,;|]", answer) if part.strip()]
             if panel.get("multi") else [answer])

    picked: list[tuple[dict, float]] = []
    missed: list[str] = []
    for part in parts:
        found, confidence = match_choice_scored(part, choices)
        if found is None:
            missed.append(part)
        elif found["index"] not in {choice["index"] for choice, _ in picked}:
            picked.append((found, confidence))
    return picked, missed


def _visible_any(page, selectors: list[str]) -> str | None:
    for selector in selectors or []:
        try:
            locator = page.locator(selector).first
            if locator.count() and locator.is_visible():
                return selector
        except Exception:
            continue
    return None


def select_choice(page, apply_cfg: dict, text: str,
                  logger: logging.Logger) -> bool:
    """Pick an option and confirm it took.

    A click that Playwright reports as successful can still leave a custom
    radio unchecked, which once produced an application logged as sent with
    the question never answered. So each attempt is verified, and the option
    is only considered chosen when the control reads back as selected or the
    question has moved on.
    """
    wanted = _norm(text)

    def current() -> dict | None:
        panel = read_panel(page, apply_cfg)
        if not panel.get("choices"):
            return None  # the question is gone: it was answered
        return next(
            (choice for choice in panel["choices"]
             if _norm(choice["text"]) == wanted),
            None,
        )

    for attempt in range(3):
        choice = current()
        if choice is None:
            return True
        if choice.get("checked"):
            return True

        index = str(choice["index"])
        has_control = choice.get("kind") in ("radio", "checkbox")

        # The input is tried before its label because Naukri reuses id="Yes"
        # across questions: a label click is resolved by the browser through
        # the document, so it can tick a stale widget while the live one is
        # left empty - which is exactly how an unanswered question got logged
        # as applied.
        if attempt == 0 and has_control:
            locator = page.locator(f"[data-pr-control='{index}']").first
            try:
                locator.check(force=True, timeout=3000)
            except Exception:
                _click_tagged(page, "data-pr-control", index, force=True)
        elif attempt == 0 or (attempt == 1 and has_control):
            _click_tagged(page, "data-pr-choice", index)
        else:
            logger.debug("option %r still not selected, clicking it directly",
                         text)
            attribute = "data-pr-control" if has_control else "data-pr-choice"
            try:
                page.eval_on_selector(
                    f"[{attribute}='{index}']",
                    """el => {
                        if ('checked' in el) el.checked = true;
                        el.click();
                        el.dispatchEvent(new Event('input', {bubbles: true}));
                        el.dispatchEvent(new Event('change', {bubbles: true}));
                    }""",
                )
            except Exception:
                pass

        page.wait_for_timeout(600)

    choice = current()
    return choice is None or bool(choice.get("checked"))


def _press_enter(page, attribute: str, value: str = "1") -> bool:
    """Send a typed answer the way a person would.

    Naukri's drawer has no Save button at all: the footer is a contenteditable
    div and Enter submits.
    """
    locator = page.locator(f"[{attribute}='{value}']").first
    try:
        if locator.count() == 0:
            return False
        locator.press("Enter", timeout=4000)
        return True
    except Exception:
        return False


def applied_already(page, apply_cfg: dict) -> str | None:
    """Evidence that the application went through, or nothing.

    A job with no screening questions is submitted on the Apply click and
    Naukri navigates to its confirmation page, so there is never a drawer to
    wait for. Missing that is how a successful application got logged as a
    failure.
    """
    url = (page.url or "").lower()
    for marker in apply_cfg.get("success_url_markers") or []:
        if marker.lower() in url:
            return f"url contains {marker!r}"

    hit = _visible_any(page, apply_cfg.get("success_marker") or [])
    return f"page shows {hit}" if hit else None


def wait_after_apply(page, apply_cfg: dict, logger: logging.Logger,
                     timeout_ms: int = 20000, poll_ms: int = 1000
                     ) -> tuple[str, dict]:
    """What happened after clicking Apply: questions, applied, or unclear."""
    deadline = time.monotonic() + timeout_ms / 1000
    panel: dict = {}

    while time.monotonic() < deadline:
        panel = read_panel(page, apply_cfg)

        if panel.get("navigated"):
            # Page navigated away under us — treat as applied with no questions.
            logger.info("applied with no questions (page navigated)")
            return "applied", panel

        if panel.get("open"):
            return "questions", panel

        confirmation = applied_already(page, apply_cfg)
        if confirmation:
            logger.info("applied with no questions (%s)", confirmation)
            return "applied", panel

        page.wait_for_timeout(poll_ms)

    return "unclear", panel


def wants_choice(panel: dict, answer: str) -> bool:
    """Whether this question is answered by clicking rather than typing."""
    choices = panel.get("choices") or []
    if not choices:
        return False
    if any(choice["kind"] in ("radio", "checkbox") for choice in choices):
        return True
    if not panel.get("hasInput") or panel.get("inputDisabled"):
        return True
    # Chips carrying no real control may just be decoration in the drawer, so
    # only believe them when the answer actually names one.
    picked, _ = choose_options(answer, panel)
    return bool(picked)


def _tick(card, apply_cfg: dict) -> tuple[bool, str]:
    """Select a job card.

    The icon itself is the reliable target: its wrapper is often a zero-size
    div, which Playwright refuses to click. Force is the last resort, for when
    an overlay covers the icon.
    """
    attempts = [
        (card.locator(apply_cfg["eligible_marker"]).first, False),
        (card.locator(apply_cfg["checkbox"]).first, False),
        (card.locator(apply_cfg["checkbox"]).first, True),
    ]
    last = "no checkbox found on the card"

    for target, force in attempts:
        try:
            if target.count() == 0:
                continue
            target.scroll_into_view_if_needed(timeout=3000)
            target.click(timeout=3000, force=force)
            return True, ""
        except Exception as error:
            last = str(error).split("\n")[0]
    return False, last


def _dump_widget_debug(page, name: str, logger: logging.Logger) -> None:
    """Screenshot + HTML when the drawer shows a shape the code cannot drive.

    Same idea as the profile-edit "selector-miss" dump: an unknown question
    is a bank gap and is expected, but a question the bank *did* resolve that
    still could not be typed, clicked, or saved is a markup gap - the drawer
    is rendering a widget (a date-picker, a disabled field, a custom control)
    that none of the current selectors match. Saving the page here means the
    real widget can be inspected once, instead of waiting for it to recur.
    """
    try:
        path = util.dump_debug(page, name)
        logger.info("saved debug dump to %s.html/.png", path)
    except Exception as error:
        logger.debug("could not save debug dump: %s", error)


def answer_questions(page, apply_cfg: dict, bank: Bank, logger: logging.Logger,
                     recorded: list[dict], max_questions: int = 12
                     ) -> tuple[list[dict], list[str]]:
    """Answer the panel's questions from the bank until it closes.

    Returns what was answered and what was not known. Stops at the first
    unknown question rather than guessing.
    """
    answered: list[dict] = []
    unknown: list[str] = []
    asked: set[str] = set()
    given: set[str] = set()

    for round_number in range(max_questions):
        # First round waits longest: the panel has just opened.
        panel, question = wait_for_question(
            page, apply_cfg, logger, given=given, asked=asked,
            timeout_ms=25000 if round_number == 0 else 12000,
        )
        recorded.append(panel)

        if not panel.get("open"):
            logger.info("question panel closed")
            break

        if not question:
            logger.warning("panel is open but no question appeared")
            unknown.append("[panel open, no question detected]")
            break

        if _NAUKRI_ERROR_RE.search(question):
            logger.warning("Naukri error page text appeared as question (%r); "
                           "closing drawer and marking as unclear.", question[:60])
            unknown.append(f"[naukri error page: {question[:60]}]")
            break

        if question in asked:
            # The thread stopped moving. That is only success if the site says
            # so; otherwise the last answer never registered and calling this
            # "applied" would hide an application that was never completed.
            confirmation = applied_already(page, apply_cfg)
            if confirmation:
                logger.info("finished (%s)", confirmation)
            else:
                logger.warning("panel stuck on %r; the answer did not register",
                               question[:60])
                unknown.append(f"{question} [answer did not register]")
            break
        asked.add(question)

        result = bank.resolve(question)
        if not result.resolved:
            # Before stopping, check whether one of the presented choices is a
            # skip option. "Skip this question", "Skip", "Prefer not to answer"
            # — recruiters add them so applicants are not forced to answer
            # something irrelevant. Using it is strictly better than stopping.
            skip_choice = _find_skip_choice(panel)
            if skip_choice is not None:
                logger.info("unknown question but skip option available; "
                            "selecting %r for %r", skip_choice["text"],
                            question[:60])
                select_choice(page, apply_cfg, skip_choice["text"], logger)
                answered.append({"question": question,
                                 "answer": f"[skipped: {skip_choice['text']}]"})
                continue

            logger.warning("unknown question, stopping this application: %r "
                           "(%s)", question, result.reason)
            # Naming the technology makes the fix obvious: it is one -Skill
            # away, not a whole question to teach.
            note = (f"{question} [no experience listed for "
                    f"{result.unknown_skill}]") if result.unknown_skill \
                else question
            unknown.append(note)
            break

        logger.info("answering %r with %r", question[:60], result.answer)

        # Options win over the text box: the drawer keeps its message box
        # mounted even for questions that must be answered by clicking.
        if wants_choice(panel, result.answer):
            picked, missed = choose_options(result.answer, panel)
            labels = ", ".join(choice["text"] for choice in panel["choices"])
            if not picked:
                skip_choice = _find_skip_choice(panel)
                if skip_choice is not None:
                    logger.info("answer %r did not match any option; "
                                "using skip choice %r",
                                result.answer, skip_choice["text"])
                    select_choice(page, apply_cfg, skip_choice["text"], logger)
                    answered.append({"question": question,
                                     "answer": f"[skipped: {skip_choice['text']}]"})
                    continue
                unknown.append(f"{question} [choices: {labels}]")
                logger.warning("no option matched %r; offered: %s",
                               result.answer, labels)
                _dump_widget_debug(page, "apply-no-option-matched", logger)
                break
            if missed:
                logger.info("not offered as options, skipped: %s",
                            ", ".join(missed))

            failed = None
            for choice, _confidence in picked:
                if choice["checked"]:
                    continue
                if not select_choice(page, apply_cfg, choice["text"], logger):
                    failed = choice["text"]
                    break
            if failed:
                unknown.append(f"{question} [could not select {failed}]")
                logger.error("option %r would not select; stopping", failed)
                _dump_widget_debug(page, "apply-choice-not-selectable", logger)
                break
            used = ", ".join(choice["text"] for choice, _confidence in picked)
            # The weakest of the picks, since a multi-select answer is only as
            # trustworthy as its shakiest option.
            score = min((confidence for _choice, confidence in picked), default=1.0)
            typed = False
        else:
            if not _click_tagged(page, "data-pr-input", fill=result.answer):
                unknown.append(f"{question} [no input found]")
                logger.error("could not find the input box; stopping")
                # The panel has no tagged text input and no choices either -
                # a third widget shape (seen so far only on date-picker
                # questions like "What is your desired start date?"). Save
                # what the page actually looks like so the real markup can
                # be inspected without waiting for the run to happen again.
                _dump_widget_debug(page, "apply-no-input-found", logger)
                break
            used = result.answer
            score = result.score
            typed = True

        # Save if there is one, Enter if the answer was typed, and neither for
        # options, which usually advance on the click itself.
        how = "tagged Save"
        saved = _click_tagged(page, "data-pr-save")
        if not saved:
            how = "configured Save"
            saved = _click_first(page, apply_cfg["save_button"])
        if not saved and typed:
            how = "Enter"
            saved = _press_enter(page, "data-pr-input")
        logger.debug("submitted the answer with %s (worked=%s)", how, saved)
        if not saved and typed:
            unknown.append(f"{question} [no way to submit the answer]")
            logger.error("no Save button and Enter did not work; stopping")
            _dump_widget_debug(page, "apply-no-save-button", logger)
            break
        if not saved:
            # Some option questions advance on the click alone, so this is not
            # fatal - but it is how a ticked radio goes unsubmitted, which
            # looked for a while like the click itself failing.
            logger.warning("selected an option but found nothing to submit it "
                           "with; the drawer may not advance")

        answered.append({"question": question, "answer": used,
                         "matched": result.question_id, "score": round(score, 2)})
        # The panel echoes replies back into the thread; remember ours so they
        # are not mistaken for the next question.
        given.add(used.strip())
        given.update(part.strip() for part in used.split(","))

    return answered, unknown


def confirm_on_list(page, jobs_cfg: dict, apply_cfg: dict, job_id: str) -> bool:
    """Does the job's card now say it was applied to?

    Only used to rescue jobs from a batch that stopped part way: the card
    itself is the one place that knows whether that particular application
    went through.
    """
    from . import jobs as jobs_reader

    markers = apply_cfg.get("applied_marker") or []
    if not markers:
        return False
    try:
        card = jobs_reader.card_locator(page, jobs_cfg, job_id)
        if card.count() == 0:
            return False
        for marker in markers:
            if card.locator(marker).count() > 0:
                return True
    except Exception:
        return False
    return False


def apply_to_batch(page, jobs: list[dict], jobs_cfg: dict, apply_cfg: dict,
                   bank: Bank, logger: logging.Logger) -> list[Outcome]:
    """Tick several cards and apply to all of them in one click.

    Naukri allows five at a time and most jobs ask nothing, so this is far
    quicker than one at a time. The cost is attribution: when the questions
    that follow cannot be answered, there is no way to tell which jobs of the
    batch went through, so every job in it is recorded as unclear and never
    retried. Keep batches small if you would rather have clean records.
    """
    from . import jobs as jobs_reader

    outcomes = [
        Outcome(job_id=job["id"], title=job.get("title", ""),
                company=job.get("company", ""), status="would-apply")
        for job in jobs
    ]
    recorded: list[dict] = []
    ticked: list[tuple[dict, Outcome]] = []

    for job, outcome in zip(jobs, outcomes):
        card = jobs_reader.card_locator(page, jobs_cfg, job["id"])
        if card.count() == 0:
            outcome.status = "failed"
            outcome.detail = "card not on the page"
            continue
        ok, error = _tick(card, apply_cfg)
        if not ok:
            outcome.status = "failed"
            outcome.detail = f"could not tick the checkbox: {error}"
            continue
        ticked.append((job, outcome))
        page.wait_for_timeout(400)

    if not ticked:
        return outcomes

    if not _click_first(page, [apply_cfg["apply_button"]]):
        for _, outcome in ticked:
            outcome.status = "failed"
            outcome.detail = "Apply button not clickable (still disabled?)"
        return outcomes

    logger.info("submitted %d jobs in one batch", len(ticked))

    state, first = wait_after_apply(page, apply_cfg, logger)
    recorded.append(first)
    answered: list[dict] = []
    unknown: list[str] = []

    if state == "questions":
        answered, unknown = answer_questions(
            page, apply_cfg, bank, logger, recorded,
            max_questions=12 * len(ticked),
        )
    elif state == "unclear":
        unknown.append("[no questions and no confirmation]")
        logger.warning("unclear outcome for the batch; saving a debug dump")
        try:
            util.dump_debug(page, "apply-batch-unclear")
        except Exception:
            pass

    for job, outcome in ticked:
        outcome.answered = answered
        outcome.unknown = unknown
        if unknown:
            outcome.status = "unclear"
            outcome.detail = (f"batch of {len(ticked)} stopped part way; "
                              f"check this one on Naukri")
        else:
            outcome.status = "applied"
            outcome.detail = f"applied in a batch of {len(ticked)}"

        audit({
            "job_id": job["id"],
            "title": job.get("title"),
            "company": job.get("company"),
            "status": outcome.status,
            "answered": answered,
            "unknown": unknown,
            "batch": [item["id"] for item, _ in ticked],
            "panels": recorded,
        })

    return outcomes


def apply_to_job(page, job: dict, jobs_cfg: dict, apply_cfg: dict, bank: Bank,
                 logger: logging.Logger, dry_run: bool = True) -> Outcome:
    """Tick one job, submit it, and answer what follows."""
    from . import jobs as jobs_reader

    outcome = Outcome(job_id=job["id"], title=job.get("title", ""),
                      company=job.get("company", ""), status="would-apply")
    recorded: list[dict] = []

    card = jobs_reader.card_locator(page, jobs_cfg, job["id"])
    if card.count() == 0:
        outcome.status = "failed"
        outcome.detail = "card not on the page"
        return outcome

    if dry_run:
        preview = []
        for question in ("What is your notice period?",
                         "What is your expected CTC?"):
            result = bank.resolve(question)
            preview.append({"question": question, "answer": result.answer,
                            "matched": result.question_id})
        outcome.answered = preview
        outcome.detail = "dry run, nothing submitted"
        return outcome

    ticked, error = _tick(card, apply_cfg)
    if not ticked:
        outcome.status = "failed"
        outcome.detail = f"could not tick the checkbox: {error}"
        return outcome

    page.wait_for_timeout(800)

    if not _click_first(page, [apply_cfg["apply_button"]]):
        outcome.status = "failed"
        outcome.detail = "Apply button not clickable (still disabled?)"
        return outcome

    logger.info("submitted %s - %s", job.get("title"), job.get("company"))

    state, first = wait_after_apply(page, apply_cfg, logger)
    recorded.append(first)
    answered: list[dict] = []
    unknown: list[str] = []

    if state == "applied":
        outcome.status = "applied"
        outcome.detail = "no screening questions"
    elif state == "questions":
        answered, unknown = answer_questions(page, apply_cfg, bank, logger,
                                             recorded)
        outcome.answered = answered
        outcome.unknown = unknown
        if unknown and any(OFF_SITE_FORM.search(question)
                           for question in unknown):
            # "Fill out this form to proceed: https://forms.gle/..." cannot be
            # answered here at all, so stop retrying it: it came back on three
            # runs in a row and spent an attempt each time.
            outcome.status = "blocked"
            outcome.detail = "asks for a form to be filled off Naukri"
        else:
            outcome.status = "stopped" if unknown else "applied"
    else:
        # Neither a question nor a confirmation: it may or may not have gone
        # through, so it is never retried and the page is kept for you to look
        # at.
        outcome.status = "unclear"
        outcome.detail = "no questions and no confirmation - check Naukri"
        logger.warning("unclear outcome for %s; saving a debug dump",
                       job.get("title"))
        try:
            util.dump_debug(page, "apply-unclear")
        except Exception:
            pass

    audit({
        "job_id": job["id"],
        "title": job.get("title"),
        "company": job.get("company"),
        "status": outcome.status,
        "answered": answered,
        "unknown": unknown,
        "panels": recorded,
    })
    return outcome
