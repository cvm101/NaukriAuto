"""What a day's runs did, and what is still waiting on you.

The audit log records every attempt; this turns it into the two things worth
reading afterwards - what went out, and which questions stopped an application
and are still unanswered.

"Still unanswered" is checked against the bank rather than taken from the log: a
question that stopped a run this morning is often answered by lunchtime, and
listing it again would send you looking for work already done.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date

from refresher import applier, util
from refresher.answers import Bank

# The log annotates a question with why it could not be answered - "[no
# experience listed for Golang]" - which is not part of the question itself.
NOTE = re.compile(r"\s*\[[^\]]*\]\s*$")
LINK = re.compile(r"https?://", re.I)


def rows_for(when: str | None = None) -> list[dict]:
    when = when or date.today().isoformat()
    return [row for row in applier.read_audit()
            if row.get("at", "").startswith(when)]


def outstanding(rows: list[dict], bank: Bank | None = None) -> list[str]:
    """Questions that stopped an application and still have no answer."""
    bank = bank or Bank.load()
    left = []
    for question in dict.fromkeys(question for row in rows
                                  for question in row.get("unknown", [])):
        plain = NOTE.sub("", question).strip()
        # A link is not a question you can answer here, wherever in the text it
        # appears - "To proceed, fill out the form: https://forms.gle/..." is
        # the same dead end as the bare URL. Those jobs are recorded as blocked
        # and listed under their own heading.
        if not plain or LINK.search(plain):
            continue
        if not bank.resolve(plain).resolved:
            left.append(plain)
    return left


def rank_unknown(rows: list[dict], bank: Bank | None = None,
                 top: int = 12) -> list[tuple[str, int]]:
    """Still-unanswered questions, ranked by how often they've stopped a run.

    A question taught once stops recurring, so this is naturally biased
    towards whatever is worth teaching next - the busiest blocker, not just
    the newest one.
    """
    bank = bank or Bank.load()
    counts: Counter[str] = Counter()
    for row in rows:
        for question in row.get("unknown", []):
            plain = NOTE.sub("", question).strip()
            if not plain or LINK.search(plain):
                continue
            counts[plain] += 1
    return [(question, count) for question, count in counts.most_common()
            if not bank.resolve(question).resolved][:top]


# Below this, an answer that went out is worth a glance rather than a guess:
# it was accepted (nothing stopped for it), but it was the loosest kind of
# match tried, not an exact one.
LOW_CONFIDENCE = 0.85


def low_confidence(rows: list[dict], threshold: float = LOW_CONFIDENCE
                   ) -> list[dict]:
    """Submitted answers that matched loosely enough to be worth checking.

    Every match still came from the bank - nothing here was invented - but a
    band, a polarity, or a substring match can occasionally pick the wrong
    option among several that are worded alike, and that is cheaper to catch
    by reading a short list afterwards than by re-checking every job.
    """
    out = []
    for row in rows:
        for item in row.get("answered", []):
            score = item.get("score")
            if score is not None and score < threshold:
                out.append({**item, "title": row.get("title", ""),
                           "company": row.get("company", "")})
    return out


def teach_command(question: str) -> str:
    """The command that would answer one question."""
    skill = Bank.load().skill_asked(question)
    if skill:
        return util.answers_command(
            "skill", f"{skill}=<how long, or: No experience>")
    return util.answers_command("learn", f"{question}=<answer>")


def summarise(when: str | None = None, detail: bool = True) -> str:
    """The day in words, ready to print or write to a file."""
    when = when or date.today().isoformat()
    rows = rows_for(when)
    if not rows:
        return f"{when}: nothing recorded."

    counts = Counter(row.get("status") for row in rows)
    lines = [f"{when}: " + ", ".join(f"{count} {status}"
                                     for status, count in counts.most_common())]

    applied = [row for row in rows if row.get("status") == "applied"]
    if applied:
        lines.append("")
        lines.append(f"Applied to ({len(applied)}):")
        lines += [f"  {(row.get('title') or '')[:46]:<48} "
                  f"{(row.get('company') or '')[:24]}" for row in applied]

    blocked = [row for row in rows if row.get("status") == "blocked"]
    if blocked and detail:
        lines.append("")
        lines.append(f"Cannot be applied to here ({len(blocked)}) - they want a "
                     f"form filled off Naukri:")
        lines += [f"  {(row.get('title') or '')[:46]:<48} "
                  f"{(row.get('company') or '')[:24]}" for row in blocked]

    left = outstanding(rows)
    lines.append("")
    if not left:
        lines.append("Every question that stopped a run has since been answered.")
    else:
        lines.append(f"Waiting on you ({len(left)}). Each of these stopped an "
                     f"application rather than guess:")
        for question in left:
            lines.append("")
            lines.append(f"  {question}")
            lines.append(f"    {teach_command(question)}")
    return "\n".join(lines)


def summarise_all(top: int = 12) -> str:
    """The whole history in words: totals, the busiest blockers, and any
    submitted answer loose enough to be worth a second look.

    Unlike `summarise`, this is not for one day - it is the view for deciding
    what to teach next, since a question asked by three recruiters this month
    is worth more than whatever merely happened today.
    """
    rows = applier.read_audit()
    if not rows:
        return "Nothing recorded yet."
    bank = Bank.load()

    counts = Counter(row.get("status") for row in rows)
    lines = [f"All-time ({len(rows)} entries): " + ", ".join(
        f"{count} {status}" for status, count in counts.most_common())]

    ranked = rank_unknown(rows, bank, top)
    lines.append("")
    if not ranked:
        lines.append("No recurring unanswered question stands out right now.")
    else:
        lines.append(f"Recurring blockers, ranked by how often they've stopped "
                     f"a run ({len(ranked)} shown):")
        for question, count in ranked:
            lines.append("")
            lines.append(f"  {count:>3}x  {question}")
            lines.append(f"        {teach_command(question)}")

    weak = low_confidence(rows)
    if weak:
        lines.append("")
        lines.append(f"Loosely matched answers, worth a glance ({len(weak)}):")
        for item in weak[-12:]:
            lines.append(
                f"  ({item.get('score', 0):.2f}) {item['question'][:52]:<54} "
                f"-> {item['answer'][:28]:<30} "
                f"{item['title'][:26]} @ {item['company'][:20]}")
    return "\n".join(lines)
