"""Test the whole apply flow against a local mock, submitting nothing real.

Covers what actually matters before a real application is ever sent:

- only Naukri-apply-eligible cards (the ones with a checkbox) are candidates
- a dry run submits nothing at all
- a real run ticks the box, clicks Apply, answers from the bank and logs it
- a question the bank does not know STOPS that application instead of guessing
- the audit log records the exact answers that were sent

Uses its own answer bank and its own audit log, so your real answers.json and
logs/applications.jsonl are untouched.

Run:  .venv\\Scripts\\python.exe tests\\e2e_apply.py
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import socketserver
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from refresher import applier, browser, jobs as jobs_reader, util  # noqa: E402
from refresher.answers import SEED_PATH, Bank  # noqa: E402

PORT = 8768
TESTS_DIR = Path(__file__).resolve().parent
PAGE_URL = f"http://127.0.0.1:{PORT}/mock_jobs.html"

FACTS = {
    "notice_period": "60 days",
    "expected_ctc": "18-22 LPA",
    "willing_to_relocate": "Yes",
}

# Taught at runtime: a multi-select the seed bank has no pattern for.
SKILLS_QUESTION = "Which of these do you know?"
SKILLS_ANSWER = "Java, Spring Boot"

# A second Yes/No question, asked after one has already been answered. By then
# the page holds two inputs with id="Yes", so a label whose for="Yes" resolves
# through the document ticks the wrong, hidden one. That is what silently left
# a live question unanswered while the application was logged as sent.
OFFICE_QUESTION = "Are you comfortable working from office all 5 days?"
OFFICE_ANSWER = "Yes"

# A skill question offered as bands. The bank answers with a figure, so the
# band holding it has to be picked: on text alone "1 year 2 months" matches
# none of "Fresher / Less than 1 year / 1-2 years / 2-4 years / 4+ years".
JAVA_QUESTION = "How many years of experience do you have in Java?"
JAVA_SKILL = "1 year 2 months"
JAVA_BAND = "1-2 years"

KNOWN_JOB = "250826000001"    # text, radio, checkbox and text again
UNKNOWN_JOB = "250826000003"  # asks about a passport, which the bank knows not
SILENT_JOB = "250826000007"   # no questions at all: confirmed on the spot


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def start_server() -> socketserver.TCPServer:
    handler = functools.partial(QuietHandler, directory=str(TESTS_DIR))
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def main() -> int:
    config = util.load_config()
    config["browser"]["profile_dir"] = "tests/.browser-profile-test"
    logger = util.setup_logging(verbose=bool(os.environ.get("PR_VERBOSE")))

    jobs_cfg = {**jobs_reader.jobs_config(config), "scrolls": 0}
    apply_cfg = applier.apply_config(config)

    failures: list[str] = []

    with tempfile.TemporaryDirectory() as tmp:
        # Own bank, own audit log: nothing personal is read or written.
        bank_path = Path(tmp) / "answers.json"
        bank_path.write_text(SEED_PATH.read_text(encoding="utf-8"), encoding="utf-8")
        bank = Bank.load(path=bank_path)
        for key, value in FACTS.items():
            bank.set_fact(key, value)
        bank.learn(SKILLS_QUESTION, SKILLS_ANSWER)
        bank.learn(OFFICE_QUESTION, OFFICE_ANSWER)
        bank.set_skill("java", JAVA_SKILL)

        applier.AUDIT_PATH = Path(tmp) / "applications.jsonl"

        httpd = start_server()
        print(f"\nServing mock at {PAGE_URL}\n")
        try:
            with browser.browser_context(config, headed=False) as context:
                page = browser.blank_page(context)
                page.goto(PAGE_URL, wait_until="domcontentloaded")

                payload = jobs_reader.collect_jobs(page, jobs_cfg, logger,
                                                   scroll=False)
                eligible = applier.eligibility(page, jobs_cfg, apply_cfg)
                by_id = {job["id"]: job for job in payload["jobs"]}

                print("eligibility on this tab:")
                for job_id, ok in eligible.items():
                    print(f"  {job_id}  eligible={ok}  "
                          f"{by_id.get(job_id, {}).get('title', '')[:34]}")

                if eligible.get("250826000002") is not False:
                    failures.append(
                        "a card without a checkbox was reported as eligible"
                    )
                if not eligible.get(KNOWN_JOB):
                    failures.append("a card with a checkbox was missed")

                # 1. Dry run must submit nothing.
                dry = applier.apply_to_job(page, by_id[KNOWN_JOB], jobs_cfg,
                                           apply_cfg, bank, logger, dry_run=True)
                print(f"\ndry run:  {dry.summary()}")
                if dry.status != "would-apply":
                    failures.append(f"dry run status was {dry.status!r}")
                if applier.read_audit():
                    failures.append("a dry run wrote to the audit log")
                if page.locator("#applied-banner").is_visible():
                    failures.append("a dry run actually applied")

                # 2. Real run on a job whose questions are all known. Reload
                #    first: the dry run left the mock's drawer part way through
                #    its queue, and answering into that measures nothing.
                page.reload(wait_until="domcontentloaded")
                page.wait_for_timeout(500)
                real = applier.apply_to_job(page, by_id[KNOWN_JOB], jobs_cfg,
                                            apply_cfg, bank, logger,
                                            dry_run=False)
                print(f"real run: {real.summary()}")
                sent = page.evaluate("() => window.__mockAnswers || []")
                print("what the page received:")
                for item in sent:
                    print(f"  Q {item['question']}\n  A {item['answer']}")

                if real.status != "applied":
                    failures.append(
                        f"expected 'applied', got {real.status!r} "
                        f"({real.detail} {real.unknown})"
                    )
                if len(real.answered) != 6:
                    failures.append(
                        f"expected 6 answers, got {len(real.answered)}"
                    )
                expected = {
                    "What is your notice period?": "60 days",
                    "Are you willing to relocate to Bengaluru?": "Yes",
                    SKILLS_QUESTION: SKILLS_ANSWER,
                    "What is your expected CTC?": "18-22 LPA",
                    OFFICE_QUESTION: OFFICE_ANSWER,
                    JAVA_QUESTION: JAVA_BAND,
                }
                answered_questions = {item["question"] for item in sent}
                for wanted in expected:
                    if wanted not in answered_questions:
                        failures.append(f"never answered {wanted!r}")
                for item in sent:
                    if expected.get(item["question"]) != item["answer"]:
                        failures.append(
                            f"page received {item['answer']!r} for "
                            f"{item['question']!r}"
                        )

                # 3. Real run on a job asking something unknown must stop.
                page.reload(wait_until="domcontentloaded")
                page.wait_for_timeout(500)
                stopped = applier.apply_to_job(page, by_id[UNKNOWN_JOB], jobs_cfg,
                                               apply_cfg, bank, logger,
                                               dry_run=False)
                print(f"\nunknown:  {stopped.summary()}")
                if stopped.status != "stopped":
                    failures.append(
                        f"expected 'stopped' on an unknown question, got "
                        f"{stopped.status!r}"
                    )
                if not any("passport" in q.lower() for q in stopped.unknown):
                    failures.append(
                        f"the unknown question was not reported: {stopped.unknown}"
                    )
                after = page.evaluate("() => window.__mockAnswers || []")
                if any("passport" in a["question"].lower() for a in after):
                    failures.append("it answered a question it did not know")

                # 4. A job with no questions is confirmed straight away, with
                #    no drawer to wait for. Reporting that as a failure is what
                #    made a real application look like it had not happened.
                page.reload(wait_until="domcontentloaded")
                page.wait_for_timeout(500)
                silent = applier.apply_to_job(page, by_id[SILENT_JOB], jobs_cfg,
                                              apply_cfg, bank, logger,
                                              dry_run=False)
                print(f"\nno questions: {silent.summary()}")
                if silent.status != "applied":
                    failures.append(
                        f"a job with no questions came out as {silent.status!r} "
                        f"({silent.detail} {silent.unknown})"
                    )
                if silent.answered:
                    failures.append("it answered questions that were never asked")

                # 5. Five at a time: several cards ticked, one Apply click,
                #    then the questions of the whole batch in one drawer.
                page.reload(wait_until="domcontentloaded")
                page.wait_for_timeout(500)
                chunk = [by_id[KNOWN_JOB], by_id[SILENT_JOB]]
                batched = applier.apply_to_batch(page, chunk, jobs_cfg,
                                                 apply_cfg, bank, logger)
                print("\nbatch of 2:")
                for outcome in batched:
                    print(f"  {outcome.summary()}")
                if [o.status for o in batched] != ["applied", "applied"]:
                    failures.append(
                        f"a batch of 2 came out as "
                        f"{[o.status for o in batched]}"
                    )
                if not batched[0].answered:
                    failures.append("the batch answered nothing at all")
        finally:
            httpd.shutdown()

        rows = applier.read_audit()
        print(f"\naudit log: {len(rows)} entries")
        for row in rows:
            print(f"  {row['status']:<8} {row['title'][:34]:<36} "
                  f"answered={len(row['answered'])} unknown={len(row['unknown'])}")
        if len(rows) != 5:
            failures.append(f"expected 5 audit entries, got {len(rows)}")
        if rows and not all("answered" in r for r in rows):
            failures.append("an audit entry did not record the answers used")
        if rows:
            first = json.dumps(rows[0])
            if "60 days" not in first:
                failures.append("the audit log did not record the answer text")

    print("-" * 64)
    if failures:
        for message in failures:
            print(f"FAIL: {message}")
        return 1

    print("PASS: eligibility respected, dry run submitted nothing, a known job")
    print("      applied with the right answers, an unknown question stopped it,")
    print("      and every submission was recorded in the audit log.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
