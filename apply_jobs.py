r"""Apply to Naukri jobs that Naukri handles in-house.

  .\apply.ps1                     dry run: the plan, tab by tab, nothing sent
  .\apply.ps1 -Apply              really apply, all matches per tab
  .\apply.ps1 -Apply -PerTab 2    really apply, up to 2 per tab
  .\apply.ps1 -Apply -Limit 3     really apply, 3 in total then stop
  .\apply.ps1 -Log                what has been submitted so far

Dry run is the default because an application cannot be withdrawn. Jobs are
applied to one at a time, only when the experience band and location on the
card match, and any question the answer bank does not know stops that
application instead of guessing.

Applying often navigates away from the listing - a job with no screening
questions goes straight to Naukri's confirmation page - so the list is reopened
and re-read between applications.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter

from refresher import applier, browser, jobs as jobs_reader, match, sync, util
from refresher.answers import Bank
from refresher.site import navigate


def _totals(rows: list[dict]) -> str:
    """One line: how many applied all-time, and to how many distinct jobs."""
    counts = Counter(row.get("status") for row in rows)
    applied_ids = {row.get("job_id") for row in rows
                  if row.get("status") == "applied"}
    applied_keys = {applier.job_key(row.get("title", ""), row.get("company", ""))
                    for row in rows if row.get("status") == "applied"}
    lines = [
        "All-time: " + ", ".join(f"{count} {status}"
                                 for status, count in counts.most_common()),
        f"Applied, all-time: {counts.get('applied', 0)} attempt(s) across "
        f"{len(applied_keys)} distinct job(s) ({len(applied_ids)} distinct ids "
        "- a job can carry more than one id across tabs/reposts)",
    ]
    return "\n".join(lines)


def show_count() -> int:
    """Just the totals - how many jobs applied to, all-time and today."""
    rows = applier.read_audit()
    if not rows:
        print("\nNothing submitted yet.\n")
        return 0
    print(f"\n{_totals(rows)}")
    print(f"Applied today:     {len(applier.applied_today())}\n")
    return 0


def show_log() -> int:
    rows = applier.read_audit()
    if not rows:
        print("\nNothing submitted yet.\n")
        return 0

    print(f"\n{len(rows)} entries in {applier.AUDIT_PATH}")
    print(_totals(rows))
    print("\nLast 25:")
    for row in rows[-25:]:
        print(f"  {row.get('at')}  {row.get('status'):<9} "
              f"{(row.get('title') or '')[:40]:<42} {(row.get('company') or '')[:22]}")
        for item in row.get("answered", []):
            print(f"      Q {item['question'][:60]}")
            print(f"      A {item['answer'][:60]}")
        for question in row.get("unknown", []):
            print(f"      UNANSWERED {question[:70]}")

    today = applier.applied_today()
    print(f"\nApplied today: {len(today)}\n")
    return 0


def open_list(page, jobs_cfg: dict, logger, tab: dict | None) -> None:
    """Go back to the listing and re-select the tab being worked through."""
    navigate(page, jobs_cfg["list_url"], logger)
    page.wait_for_timeout(3000)
    if tab and not tab.get("active"):
        try:
            jobs_reader.switch_tab(page, jobs_cfg, tab, logger)
        except Exception as error:
            logger.warning("could not reopen tab %r: %s", tab["label"], error)


def survey(page, jobs_cfg: dict, apply_cfg: dict, criteria: dict, logger,
           already: set[str], already_keys: set[tuple[str, str]],
           skip: set[str]) -> tuple[list[dict], list[str]]:
    """Jobs on the current tab worth applying to, and why the rest were passed.

    Deduplication is by id first, but the same listing can render with a
    different id on another tab (or get reposted minutes apart), so a
    title+company fingerprint is checked too - both against everything ever
    applied to, and against other cards already picked in this very pass, so
    two cards for the one job never both make the shortlist together.
    """
    payload = jobs_reader.collect_jobs(page, jobs_cfg, logger)
    eligible = applier.eligibility(page, jobs_cfg, apply_cfg)

    wanted: list[dict] = []
    passed: list[str] = []
    seen_keys: set[tuple[str, str]] = set()

    for job in payload["jobs"]:
        if job["id"] in already or job["id"] in skip:
            continue
        key = applier.job_key(job.get("title", ""), job.get("company", ""))
        if key in already_keys or key in seen_keys:
            passed.append("same listing already handled under another id")
            continue
        if not eligible.get(job["id"]):
            passed.append("applies on the company site")
            continue
        ok, why = match.assess(job, criteria)
        if not ok:
            passed.append(why)
            continue
        wanted.append(job)
        seen_keys.add(key)

    return wanted, passed


def describe(job: dict) -> str:
    bits = [job.get("title", "")[:38], job.get("company", "")[:22]]
    detail = " | ".join(
        part for part in (job.get("experience"), job.get("location")) if part
    )
    return f"{bits[0]:<40} {bits[1]:<24} {detail[:44]}"


def summarise_passes(passed: list[str], limit: int = 4) -> None:
    if not passed:
        return
    counts: dict[str, int] = {}
    for reason in passed:
        counts[reason] = counts.get(reason, 0) + 1
    ranked = sorted(counts.items(), key=lambda item: -item[1])
    print(f"    passed over {len(passed)}: ", end="")
    print("; ".join(f"{reason} ({count})" for reason, count in ranked[:limit]))


_SKILL_NOTE = re.compile(r"^(.*?)\s*\[no experience listed for (.+?)\]$")
_CHOICE_NOTE = re.compile(r"^(.*?)\s*\[choices: (.+?)\]$")


def _classify(note: str) -> tuple[str, str, str] | None:
    """(kind, question_or_skill, hint) for a stop worth teaching, else None.

    Stops like "[panel open, no question detected]" or an off-site form URL
    are not something an answer can fix, so they are never asked about.
    """
    if applier.OFF_SITE_FORM.search(note):
        return None
    skill = _SKILL_NOTE.match(note)
    if skill:
        return "skill", skill.group(2), skill.group(1)
    choice = _CHOICE_NOTE.match(note)
    if choice:
        return "learn", choice.group(1), "options: " + choice.group(2)
    if note.startswith("[") or note.endswith("]"):
        return None
    return "learn", note, ""


def teach_now(bank: Bank, pending: list, declined: set[str]) -> set[str]:
    """Ask about every teachable question that stopped a job, save the answers.

    Returns the original stop notes that were answered. Enter skips one
    (and it is not asked again this session); `q` stops asking altogether.
    Nothing is pushed here - one push happens when the whole session ends.
    """
    notes = list(dict.fromkeys(
        note for outcome in pending for note in outcome.unknown))
    todo = [(note, _classify(note)) for note in notes if note not in declined]
    todo = [(note, info) for note, info in todo if info]
    if not todo:
        return set()

    print(f"\n{len(todo)} question(s) stopped an application. Answer now; "
          "they are saved and pushed to git when this run ends.")
    print("Enter = skip this one, q = stop asking.\n")
    taught: set[str] = set()
    for note, (kind, subject, hint) in todo:
        try:
            if kind == "skill":
                prompt = (f"  How long have you used {subject}? "
                          "(e.g. 2 years 3 months, or: No experience)\n  > ")
            else:
                extra = f"  [{hint}]" if hint else ""
                prompt = f"  {subject}{extra}\n  > "
            value = input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if value.lower() == "q":
            declined.update(n for n, _ in todo if n not in taught)
            break
        if not value:
            declined.add(note)
            print()
            continue
        if kind == "skill":
            bank.set_skill(subject, value)
        else:
            bank.learn(subject, value)
            if not bank.resolve(subject).resolved:
                print("    (saved, but it does not match its own question yet "
                      "- check it)")
        bank.save()
        taught.add(note)
        print()
    if taught:
        print(f"Saved {len(taught)} answer(s) locally.")
    return taught


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="really submit; without this nothing is sent")
    parser.add_argument("--limit", type=int, default=0,
                        help="total applications this run (default: the daily cap)")
    parser.add_argument("--per-tab", type=int, default=0,
                        help="applications per tab; 0 (default) uses config "
                             "per_tab_cap, and 0 there means no per-tab "
                             "limit - apply to everything that matches")
    parser.add_argument("--batch", type=int, default=0,
                        help="jobs ticked and applied in one click "
                             "(default: config batch_cap; 1 = one at a time)")
    parser.add_argument("--log", action="store_true",
                        help="show what has been submitted so far")
    parser.add_argument("--count", action="store_true",
                        help="just the totals: how many jobs applied to, "
                             "all-time and today")
    parser.add_argument("--headless", action="store_true",
                        help="hide the browser (not advised for real runs)")
    parser.add_argument("--no-sync", action="store_true",
                        help="do not git pull/push the answer bank")
    parser.add_argument("--no-teach", action="store_true",
                        help="do not ask about unknown questions at the end; "
                             "just list them (also the case when not run "
                             "from a terminal)")
    args = parser.parse_args()
    interactive = (not args.no_teach and sys.stdin.isatty()
                   and sys.stdout.isatty())

    if args.count:
        return show_count()

    if args.log:
        return show_log()

    config = util.load_config()
    logger = util.setup_logging(verbose=True)

    if args.apply and not args.no_sync:
        sync.pull_learning(logger)

    if not util.has_signed_in():
        logger.error("Not signed in. Run %s first.", util.login_command())
        return 2

    bank = Bank.load()
    missing = bank.missing_facts()
    if missing:
        print(f"\n{len(missing)} answers are still empty: {', '.join(missing)}")
        print("Questions needing them would stop an application.")
        print(f"Run  {util.answers_command('fill')}  first.\n")
        if args.apply:
            return 2

    jobs_cfg = jobs_reader.jobs_config(config)
    apply_cfg = applier.apply_config(config)
    criteria = apply_cfg.get("match") or {}

    daily_cap = int(apply_cfg.get("daily_cap", 10))
    # 0 (the config default) means no per-tab ceiling: apply to every
    # matching job on the tab, stopping only when the tab runs out of
    # candidates or the daily cap (`room`) does. A positive value still
    # works as an explicit ceiling for whoever wants one.
    _per_tab_raw = args.per_tab or int(apply_cfg.get("per_tab_cap", 0))
    per_tab = _per_tab_raw if _per_tab_raw > 0 else None
    # batch_cap is Naukri's ceiling of five; batch_size is what we choose to
    # use. One at a time keeps a stop from tainting four other jobs.
    batch = max(1, args.batch or int(apply_cfg.get("batch_size", 1)))
    batch = min(batch, int(apply_cfg.get("batch_cap", 5)))
    done_today = len(applier.applied_today())
    room = daily_cap - done_today
    if args.limit:
        room = min(room, args.limit)

    if args.apply and room <= 0:
        print(f"\nDaily cap reached: {done_today} of {daily_cap} applied today.\n")
        return 0

    already = applier.already_applied_ids()
    already_keys = applier.already_applied_keys()

    print()
    print(f"Applying to:      experience around "
          f"{criteria.get('years_experience')} yrs "
          f"(+{criteria.get('experience_slack_years')} slack)")
    print("Locations:        "
          + ("anywhere" if criteria.get("any_location")
             else ", ".join(criteria.get("locations", [])[:6]) + "..."))
    print(f"Already applied:  {len(already)} ids, {len(already_keys)} distinct "
          f"listings")
    print(f"Applied today:    {done_today} of {daily_cap}")
    print(f"This run:         "
          f"{'no per-tab limit' if per_tab is None else f'up to {per_tab} per tab'}"
          f", {room} in total")
    print(f"Batch size:       {batch} at a time")

    outcomes: list[applier.Outcome] = []
    # Aggregated across every tab this run, so a keyword or a city worth
    # adding shows itself in tools/pass_reasons.py instead of scrolling
    # terminal output from a run that already finished.
    pass_counter: Counter[str] = Counter()

    with browser.browser_context(config, headed=not args.headless) as context:
        page = browser.blank_page(context)
        navigate(page, jobs_cfg["list_url"], logger)
        page.wait_for_timeout(4000)

        if any(marker in page.url.lower() for marker in ("login", "nlogin")):
            logger.error("Redirected to %s - session expired. Run "
                         + util.login_command(),
                         page.url)
            return 1

        tabs = jobs_reader.read_tabs(page, jobs_cfg)
        include = set(jobs_cfg.get("tabs", {}).get("include") or [])
        if include:
            tabs = [tab for tab in tabs
                    if tab["id"] in include or tab["label"] in include]
        if not tabs:
            tabs = [{"id": "", "label": "(single list)", "active": True}]

        # One pass over every tab, then (interactive runs only) ask about what
        # stopped it, save the answers, and go round again in the same browser.
        declined: set[str] = set()
        while True:
            round_start = len(outcomes)
            for tab in tabs:
                if room <= 0:
                    print("\nDaily cap reached, stopping.")
                    break

                print(f"\n--- {tab['label']} " + "-" * (56 - len(tab['label'])))
                if not tab.get("active"):
                    try:
                        jobs_reader.switch_tab(page, jobs_cfg, tab, logger)
                    except Exception as error:
                        print(f"    could not open this tab: {error}")
                        continue

                skip: set[str] = set()
                applied_here = 0
                # Counted per tab and only while consecutive: a stall is usually
                # one job's odd question, not a broken run, and ending everything
                # on the second one meant three tabs were never opened at all.
                stalls = 0

                while (per_tab is None or applied_here < per_tab) and room > 0:
                    wanted, passed = survey(page, jobs_cfg, apply_cfg, criteria,
                                            logger, already, already_keys, skip)
                    pass_counter.update(passed)
                    if not wanted:
                        print("    nothing left here that matches.")
                        summarise_passes(passed)
                        break

                    if not args.apply:
                        # Dry run: show the whole shortlist for this tab at once.
                        would_apply = len(wanted) if per_tab is None \
                            else min(per_tab, len(wanted))
                        print(f"    {len(wanted)} match; would apply to "
                              f"{would_apply}:")
                        for job in wanted[:per_tab]:
                            print(f"      {describe(job)}")
                        summarise_passes(passed)
                        break

                    caps = [batch, room, len(wanted)]
                    if per_tab is not None:
                        caps.append(per_tab - applied_here)
                    size = min(caps)
                    chunk = wanted[:size]
                    for job in chunk:
                        skip.add(job["id"])

                    if size == 1:
                        print(f"    applying: {describe(chunk[0])}")
                        round_outcomes = [applier.apply_to_job(
                            page, chunk[0], jobs_cfg, apply_cfg, bank, logger,
                            dry_run=False)]
                    else:
                        print(f"    applying to {size} at once:")
                        for job in chunk:
                            print(f"      {describe(job)}")
                        round_outcomes = applier.apply_to_batch(
                            page, chunk, jobs_cfg, apply_cfg, bank, logger)

                    # Applying usually navigates away, and even when it does not
                    # the list needs re-reading before the next pick.
                    open_list(page, jobs_cfg, logger, tab)

                    # A batch that stopped part way leaves its other jobs
                    # unaccounted for. The card knows: if it now reads "Applied",
                    # that one did go through.
                    for outcome in round_outcomes:
                        if outcome.status != "unclear":
                            continue
                        if applier.confirm_on_list(page, jobs_cfg, apply_cfg,
                                                   outcome.job_id):
                            outcome.status = "applied"
                            outcome.detail = "confirmed on the list afterwards"

                    for outcome in round_outcomes:
                        outcomes.append(outcome)
                        print(f"      {outcome.summary()}")
                        if outcome.status in ("applied", "unclear", "stopped"):
                            # "stopped" is only excluded for the rest of THIS run.
                            # The bank has not changed since the last attempt, so
                            # meeting the same job again on another tab (the same
                            # listing is often recommended under several) would
                            # only stall on the very same unanswered question -
                            # burning a tab's worth of time for a result that is
                            # already known. It is deliberately not written to
                            # the audit log as excluded, so once you teach the
                            # answer the next run still retries it fresh.
                            already.add(outcome.job_id)
                            already_keys.add(
                                applier.job_key(outcome.title, outcome.company))
                        if outcome.status in ("applied", "unclear"):
                            # Unclear counts against the cap too. It means the
                            # Apply button was pressed and the result is unknown,
                            # which is exactly what a cap is there to limit; not
                            # counting it once let a run of 3 touch 21 jobs.
                            applied_here += 1
                            room -= 1

                    if any(outcome.unknown for outcome in round_outcomes):
                        stalls += 1
                        if stalls >= 3:
                            print("\n    three in a row stopped part way here; "
                                  "moving on to the next tab.")
                            break
                    else:
                        stalls = 0

            if not (args.apply and interactive) or room <= 0:
                break
            pending = [o for o in outcomes[round_start:]
                       if o.status == "stopped" and o.unknown]
            # No re-run: the answers are used the next time you apply. The
            # push to git happens once, at the end of this run.
            taught = teach_now(bank, pending, declined)
            if taught:
                print("They will be used on the next apply; pushing them "
                      "to git now.")
            break

    applier.log_pass_reasons(dict(pass_counter))

    # Only a job's final attempt counts: one that was stopped and then went
    # through after you answered is no longer a problem.
    final = {outcome.job_id: outcome for outcome in outcomes}
    unknown = [question for outcome in final.values()
               if outcome.status != "applied"
               for question in outcome.unknown]
    if unknown:
        print("\nQuestions it did not know, so it stopped rather than guess:\n")
        for question in dict.fromkeys(unknown):
            print(f"  {question}")
        print("\nTeach it these with:")
        for question in list(dict.fromkeys(unknown))[:4]:
            skill = re.search(r"\[no experience listed for (.+?)\]", question)
            if skill:
                print("  " + util.answers_command(
                    "skill", f"{skill.group(1)}=<how long, or: No experience>"))
            else:
                print("  " + util.answers_command(
                    "learn", f"{question[:56]}=<answer>"))

    unclear = [outcome for outcome in outcomes if outcome.status == "unclear"]
    if unclear:
        print("\nUnclear, please check these on Naukri yourself:\n")
        for outcome in unclear:
            print(f"  {outcome.title} @ {outcome.company}")
        print(f"\n  Screenshots: {util.LOG_DIR / 'debug'}")

    if not args.apply:
        print("\nNothing was submitted. Add -Apply to do it for real.\n")
    else:
        applied = sum(1 for outcome in outcomes if outcome.status == "applied")
        print(f"\nSubmitted: {applied}. Audit log: {applier.AUDIT_PATH}\n")
        if not args.no_sync:
            sync.push_learning(logger, reason="apply")

    return 0


if __name__ == "__main__":
    sys.exit(main())
