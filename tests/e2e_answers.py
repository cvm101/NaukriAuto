"""Test the answer bank's question matching.

The risk being tested is not "does it match" but "does it match the WRONG
thing": answering a current-CTC question with your expected CTC, or confidently
answering a question nobody asked. A false match sends a wrong answer to a
recruiter, so near-miss pairs are checked explicitly.

No browser and no portal. Runs in a second.

Run:  .venv\\Scripts\\python.exe tests\\e2e_answers.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from refresher.answers import Bank, SEED_PATH  # noqa: E402

FACTS = {
    "notice_period": "60 days",
    "current_ctc": "12 LPA",
    "expected_ctc": "18-22 LPA",
    "total_experience": "4 years",
    "willing_to_relocate": "Yes, for the right role",
    "current_location": "Pune",
}

# question asked -> the entry that must handle it
SHOULD_MATCH = [
    ("What is your notice period?", "notice_period"),
    ("Notice period?", "notice_period"),
    ("Are you willing to relocate to Bengaluru?", "willing_to_relocate"),
    ("Are you ready to relocate to Chennai for this role?", "willing_to_relocate"),
    ("What is your current CTC?", "current_ctc"),
    ("Please share your present CTC", "current_ctc"),
    ("What is your expected CTC?", "expected_ctc"),
    ("Expected salary?", "expected_ctc"),
    ("What are your salary expectations for this position?", "expected_ctc"),
    ("How many years of experience do you have?", "total_experience"),
    ("Total experience", "total_experience"),
    ("Which city are you in?", "current_location"),
    ("How soon can you join?", "joining_time"),
]

# Questions that must NOT be answered from the bank, because guessing would be
# worse than asking. These are deliberately adjacent to real entries.
SHOULD_NOT_MATCH = [
    "Do you have a valid passport?",
    "Rate your English communication out of 10",
    "Have you ever been terminated from a job?",
    "Do you hold a US work visa?",
    "What is your father's name?",
]


SKILLS = {
    "java": "1 year 2 months",
    "spring boot": "1 year 2 months",
    "kubernetes": "1 year 2 months",
    "react": "8 months",
}

# (question, the answer expected, what it is testing). A live run answered
# every one of these with total experience, claiming time on tools that were
# never used.
# Asked with different numbers, so answered by arithmetic against the most you
# will work rather than learned one number at a time.
WEEK_CASES = [
    ("Are you comfortable with 5.5 working days ?", "No", "more than you work"),
    ("Are you comfortable working 6 days a week?", "No", "more again"),
    ("Are you comfortable with 5 working days?", "Yes", "your own week"),
    ("This role requires working from office all 5 days. Are you comfortable?",
     "Yes", "the same week, worded as an office rule"),
    ("What is your notice period? Can you join within 30 days?", "60 days",
     "days of notice are not days of the week, so the bank answers it"),
]

# One question per city and per date, and the answer depends on neither.
F2F_CASES = [
    ("Are you available for in-person interview in Ahmedabad on 5th September ?",
     "Yes", "a city and a date it has never seen"),
    ("Are you available for an F2F (in person) interview?",
     "Yes", "the plain phrasing"),
    ("Can you attend a face to face discussion in Pune this Saturday?",
     "Yes", "worded differently again"),
    ("Are you available for a telephonic interview?",
     None, "not in person, so not this rule"),
]

# One question per city, so it can never be learned once. "Willing to relocate"
# is a different question and must not be answered from where you live.
CITY_CASES = [
    ("Are you currently living in Ahmedabad ?", "No", "not one of your cities"),
    ("Are you currently living in Gurugram?", "Yes", "where you live"),
    ("Do you currently reside in Noida?", "Yes", "another of your cities"),
    ("Are you based in Bengaluru?", "No",
     "you would work there but you do not live there"),
    ("Are you willing to relocate to Ahmedabad?", "Yes, for the right role",
     "relocation is a different question, answered from the bank"),
]

# Every job asks about its own title, so these are answered by rule: your time
# counts towards work you have done, and not towards work you have not.
ROLE_CASES = [
    ("How many years of experience do you have as Frontend Engineer ?",
     "No experience", "a role you have not held"),
    ("How many years of experience do you have as Senior Quality Analyst "
     "Engineer ?", "No experience", "another role you have not held"),
    ("How many years of experience do you have as Software Engineer?",
     "4 years", "your own line of work, from total experience"),
    ("How many years of experience do you have as Backend Engineer (Java)?",
     "4 years", "still your line of work"),
    ("How many years of experience do you have in Terraform?",
     None, "a technology is not a title, so it still stops and asks"),
]

SKILL_CASES = [
    ("How many years of experience do you have in Java?",
     "1 year 2 months", "a skill you have"),
    ("How many years of experience do you have in React?",
     "8 months", "answered per skill, not from total experience"),
    ("Experience in Spring Boot 3 ?",
     "1 year 2 months", "a version suffix still matches"),
    ("How many years of experience do you have in Playwright?",
     None, "a tool you have never used must stop"),
    ("This role requires good experience in Python scripting. "
     "Do you have hands-on experience with Python?",
     None, "no Python on the list, so no answer"),
    # Two prepositions in one question: the skill is the last one, not
    # "experience with Python", which is what a live run reported.
    ("This role requires good experience in Java development. "
     "Do you have hands-on experience with Java?",
     "1 year 2 months", "the skill is the last thing named, not the first"),
    ("How many years of experience do you have?",
     "4 years", "the general question still answers from total experience"),
    # A live run answered this with the whole of the applicant's experience,
    # claiming years in a field they have never worked in.
    # It answered this with the whole of the applicant's experience once. A
    # speciality is not a technology, and it is not your line of work either,
    # so the honest answer is none of it.
    ("How many years of experience do you have as NLP / DL Engineer",
     "No experience", "a speciality you have not worked in"),
    ("How many years of experience do you have as a Java Developer?",
     "1 year 2 months", "'as a' names the same skill as 'in'"),
    # Recruiters misspell, and a live run stopped on this with the skill on
    # the list.
    ("How many years of experience do you have in Kubernates?",
     "1 year 2 months", "a misspelling is the same technology"),
    ("How many years of experience do you have in Kafka?",
     None, "a different short name must not match by spelling"),
]


def main() -> int:
    seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "answers.json"
        path.write_text(json.dumps(seed), encoding="utf-8")
        bank = Bank.load(path=path)
        for key, value in FACTS.items():
            bank.set_fact(key, value)

        failures: list[str] = []

        print("\nmatching:")
        for question, expected_id in SHOULD_MATCH:
            result = bank.resolve(question)
            mark = "ok " if result.question_id == expected_id else "BAD"
            print(f"  {mark} {question[:52]:<54} -> {result.question_id} "
                  f"({result.score:.2f})")
            if result.question_id != expected_id:
                failures.append(
                    f"{question!r} matched {result.question_id!r}, "
                    f"expected {expected_id!r}"
                )

        for name, value in SKILLS.items():
            bank.set_skill(name, value)

        bank.set_role_titles(["software engineer", "backend", "java",
                              "fullstack", "full stack", "sde"])
        print("\nasked about a job title:")
        for question, expected, note in ROLE_CASES:
            result = bank.resolve(question)
            ok = result.answer == expected
            print(f"  {'ok ' if ok else 'BAD'} {question[:56]:<58} "
                  f"-> {str(result.answer):<14} {note}")
            if not ok:
                failures.append(
                    f"resolve({question!r}) gave {result.answer!r}, "
                    f"wanted {expected!r}")

        bank.set_fact("max_working_days", "5")
        print("\nhow long a working week:")
        for question, expected, note in WEEK_CASES:
            result = bank.resolve(question)
            ok = result.answer == expected
            print(f"  {'ok ' if ok else 'BAD'} {question[:58]:<60} "
                  f"-> {str(result.answer):<6} {note}")
            if not ok:
                failures.append(
                    f"resolve({question!r}) gave {result.answer!r}, "
                    f"wanted {expected!r}")

        bank.set_fact("f2f_interview", "Yes")
        print("\nattending in person:")
        for question, expected, note in F2F_CASES:
            result = bank.resolve(question)
            ok = result.answer == expected
            print(f"  {'ok ' if ok else 'BAD'} {question[:58]:<60} "
                  f"-> {str(result.answer):<6} {note}")
            if not ok:
                failures.append(
                    f"resolve({question!r}) gave {result.answer!r}, "
                    f"wanted {expected!r}")

        bank.set_home_cities(["gurugram", "gurgaon", "delhi", "new delhi",
                              "noida", "ghaziabad"])
        print("\nwhere you live:")
        for question, expected, note in CITY_CASES:
            result = bank.resolve(question)
            ok = result.answer == expected
            print(f"  {'ok ' if ok else 'BAD'} {question[:52]:<54} "
                  f"-> {str(result.answer):<6} {note}")
            if not ok:
                failures.append(
                    f"resolve({question!r}) gave {result.answer!r}, "
                    f"wanted {expected!r}")

        print("\nper technology:")
        for question, expected, note in SKILL_CASES:
            result = bank.resolve(question)
            ok = result.answer == expected
            print(f"  {'ok ' if ok else 'BAD'} {question[:48]:<50} "
                  f"-> {str(result.answer)[:18]:<20} {note}")
            if not ok:
                failures.append(
                    f"{question!r} answered {result.answer!r}, "
                    f"expected {expected!r} ({result.reason})"
                )

        print("\nmust not match:")
        for question in SHOULD_NOT_MATCH:
            result = bank.resolve(question)
            mark = "ok " if not result.resolved else "BAD"
            print(f"  {mark} {question[:52]:<54} -> {result.question_id}")
            if result.resolved:
                failures.append(
                    f"{question!r} was wrongly answered with {result.answer!r}"
                )

        # A matched question whose fact is empty must pause, not answer blank.
        bank.set_fact("current_company", "")
        unfilled = bank.resolve("What is your current company?")
        if unfilled.resolved:
            failures.append("an empty fact produced an answer instead of pausing")
        if "current_company" not in unfilled.missing_facts:
            failures.append(
                f"empty fact not reported, got {unfilled.missing_facts}"
            )
        print(f"\nempty fact:      {unfilled.reason}")

        # Facts must flow into the rendered answer.
        relocate = bank.resolve("Are you willing to relocate to Bengaluru?")
        if relocate.answer != FACTS["willing_to_relocate"]:
            failures.append(f"fact not substituted, got {relocate.answer!r}")
        joining = bank.resolve("How soon can you join?")
        if joining.answer != "I can join in 60 days.":
            failures.append(f"template not rendered, got {joining.answer!r}")
        print(f"rendered:        {joining.answer!r}")

        # Learning a new question must make it answerable next time.
        question = "Do you have a valid passport?"
        bank.learn(question, "Yes")
        bank.save()

        relearned = Bank.load(path=path)
        after = relearned.resolve(question)
        if after.answer != "Yes":
            failures.append(f"a learned answer was not reused, got {after.reason}")
        varied = relearned.resolve("Do you have a valid passport ?")
        if varied.answer != "Yes":
            failures.append("a learned answer failed on trivial rephrasing")
        print(f"learned:         {after.reason} -> {after.answer!r}")

    print("-" * 62)
    if failures:
        for message in failures:
            print(f"FAIL: {message}")
        return 1

    print(f"PASS: {len(SHOULD_MATCH)} questions matched correctly, "
          f"{len(SHOULD_NOT_MATCH)} correctly refused,")
    print("      empty facts pause instead of answering, and learned answers stick.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
