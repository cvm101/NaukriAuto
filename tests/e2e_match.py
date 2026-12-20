r"""Check the match rules that decide which jobs are applied to.

No browser and no network: these are pure string rules, and they are the last
thing standing between you and an application to a job wanting ten years.

Run:  .venv\Scripts\python.exe tests\e2e_match.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from refresher import applier, match  # noqa: E402

CRITERIA = {
    "years_experience": 1.2,
    "experience_slack_years": 1.0,
    "allow_unspecified_experience": True,
    "allow_unspecified_location": True,
    "locations": ["gurugram", "delhi", "noida", "bengaluru", "remote"],
    "title_keywords": ["developer", "engineer", "sde", "java", "fullstack"],
    "title_excludes": ["ai", "ml", "machine learning", "generative", "agentic",
                       "data scientist", ".net", "dot net", "c#", "salesforce",
                       "sap"],
    "allow_unspecified_title": False,
}

# (title, should apply, what it is testing). An Endocrinology vacancy asking
# 1-3 yrs in Pune once passed experience and location and was applied to.
TITLES = [
    ("Java Backend Developer-S", True, "your field"),
    ("Software Engineer 2 (Fullstack)", True, "your field"),
    ("SDE 1 (Frontend) at A FinTech Company", True, "abbreviation"),
    ("Endocrinology", False, "a doctor's job"),
    ("Nursing Staff", False, "nothing to do with you"),
    ("Sales Manager", False, "wrong field entirely"),
    ("Sap Consultant", False, "adjacent but not your work"),
    ("Java Developers - Immediate Joiners", True, "plural still matches"),
    ("", False, "no title is not a licence to apply"),
    # "engineer" and "developer" are broad enough to admit other people's
    # stacks, and those roles ask about tools that are not on the resume.
    ("AI ML Engineer - Geo", False, "a stack you do not work in"),
    ("Generative AI / Agentic AI Engineer", False, "same, spelled out"),
    ("Dot Net Developer", False, "another stack"),
    ("C# Developer", False, "another stack"),
    ("Salesforce Developer", False, "a platform, not your work"),
    ("Senior Software Engineer - .Net, Azure", False, "excluded mid-title"),
    ("Data Scientist", False, "adjacent but not your work"),
    ("Java Springboot Microservices Professional", True, "still your field"),
    ("Backend Developer", True, "plainly your field"),
    ("Junior DevOps Engineer", True, "close enough to your field"),
    # "ai" must not fire on a word that merely contains those letters.
    ("Senior Java Engineer, Chain Services", True, "no false exclusion"),
]

# (experience, location, should apply, what it is testing)
CASES = [
    ("0-2 Yrs", "Gurugram", True, "squarely in range"),
    ("1-3 Yrs", "Noida", True, "in range"),
    ("2-5 Yrs", "Bengaluru", True, "just above, within slack"),
    ("3-6 Yrs", "Bengaluru", False, "beyond slack"),
    ("5-8 Yrs", "Gurugram", False, "well beyond"),
    ("8+ Yrs", "Remote", False, "open ended and far too senior"),
    ("0-1 Yrs", "Delhi", False, "capped below current experience"),
    ("", "Gurugram", True, "experience not stated"),
    ("Not disclosed", "Noida", True, "experience not a number"),
    ("0-2 Yrs", "Coimbatore", False, "city not on the list"),
    ("0-2 Yrs", "Hybrid - Gurugram", True, "work mode prefix ignored"),
    ("0-2 Yrs", "Chennai, Bengaluru", True, "one city of several matches"),
    ("0-2 Yrs", "", True, "location not stated"),
    ("1-4 Yrs", "Remote", True, "remote counts as a location"),
]

# Willing to move anywhere: the city list stops deciding, but experience and
# the role still do.
ANYWHERE = [
    ("0-2 Yrs", "Coimbatore", True, "a city not on the list is fine now"),
    ("0-2 Yrs", "Mohali, Chandigarh", True, "so is any other"),
    ("5-8 Yrs", "Coimbatore", False, "experience still decides"),
]

YEARS = [
    ("1 year 2 months", 1.17),
    ("5 years", 5.0),
    ("6 months", 0.5),
    ("3", 3.0),
]

RANGES = [
    ("5-8 Yrs", (5.0, 8.0)),
    ("0-2 Yrs", (0.0, 2.0)),
    ("3+ Yrs", (3.0, None)),
    ("2 - 6 yrs", (2.0, 6.0)),
    ("Not disclosed", (None, None)),
]

# A skill question asked as radio bands. The bank answers with one figure, so
# the band containing it has to be picked - on text alone "1 year 2 months"
# matches none of these and the application stops for nothing.
BANDS = ["Fresher", "Less than 1 year", "1-2 years", "2-4 years",
         "4-6 years", "6+ years"]

# (answer, expected option, what it is testing)
BAND_CASES = [
    ("1 year 2 months", "1-2 years", "your figure, from the resume"),
    ("6 months", "Less than 1 year", "under a year"),
    ("2 years", "2-4 years", "on a boundary, the band it sits inside wins"),
    ("5 years", "4-6 years", "mid range"),
    ("9 years", "6+ years", "open ended top band"),
    ("No experience", "Fresher", "nothing to declare"),
    ("Yes", None, "not an amount of time, so no band"),
    ("12-15 LPA", None, "a salary must never be read as years"),
]

# Recruiters write their own qualification into the option, so neither the
# answer nor the option contains the other. A live run had an answer in the
# bank and still stopped, because none of the text passes matched.
POLARITY_CHOICES = ["Yes, I can join Immediately",
                    "No, would need at least 30 Days"]
NOTICE_CHOICES = ["Yes, immediately", "No, 30 days notice",
                  "No, 60 days notice"]

# (answer, choices, expected option, what it is testing)
POLARITY_CASES = [
    ("No - 60 days notice, buyout possible", POLARITY_CHOICES,
     "No, would need at least 30 Days", "a no is a no, however qualified"),
    ("Yes, for the right role", POLARITY_CHOICES,
     "Yes, I can join Immediately", "and a yes is a yes"),
    ("No - 60 days notice, buyout possible", NOTICE_CHOICES,
     "No, 60 days notice", "the closest no when several are offered"),
    ("Bangalore", POLARITY_CHOICES, None,
     "an answer that says neither must not be forced into one"),
]


def main() -> int:
    failures: list[str] = []

    print("\nparsing your experience:")
    for text, expected in YEARS:
        got = match.parse_years(text)
        ok = got == expected
        print(f"  {'ok ' if ok else 'BAD'} {text:<18} -> {got}")
        if not ok:
            failures.append(f"parse_years({text!r}) gave {got}, wanted {expected}")

    print("\nparsing what a job asks for:")
    for text, expected in RANGES:
        got = match.parse_experience_range(text)
        ok = got == expected
        print(f"  {'ok ' if ok else 'BAD'} {text:<18} -> {got}")
        if not ok:
            failures.append(f"range({text!r}) gave {got}, wanted {expected}")

    print("\npicking a band when the question is radio buttons:")
    choices = [{"index": index, "text": text, "kind": "radio"}
               for index, text in enumerate(BANDS)]
    for answer, expected, note in BAND_CASES:
        found = applier.match_choice(answer, choices)
        got = found["text"] if found else None
        ok = got == expected
        print(f"  {'ok ' if ok else 'BAD'} {answer:<18} -> {str(got):<18} {note}")
        if not ok:
            failures.append(f"match_choice({answer!r}) gave {got!r}, "
                            f"wanted {expected!r}")

    print("\nanswering an option that carries its own qualification:")
    for answer, labels, expected, note in POLARITY_CASES:
        choices = [{"index": index, "text": text}
                   for index, text in enumerate(labels)]
        found = applier.match_choice(answer, choices)
        got = found["text"] if found else None
        ok = got == expected
        print(f"  {'ok ' if ok else 'BAD'} {answer[:34]:<36} -> "
              f"{str(got)[:32]:<34} {note}")
        if not ok:
            failures.append(f"match_choice({answer!r}, {labels!r}) gave "
                            f"{got!r}, wanted {expected!r}")

    print("\nis this job even your field:")
    for title, expected, note in TITLES:
        got, why = match.role_ok(title, CRITERIA)
        ok = got == expected
        print(f"  {'ok ' if ok else 'BAD'} {title or '-':<40} "
              f"{'apply' if got else 'skip':<6} {note}")
        if not ok:
            failures.append(f"role_ok({title!r}) gave {got} ({why})")

    print(f"\napply decisions at {CRITERIA['years_experience']} yrs "
          f"(+{CRITERIA['experience_slack_years']} slack):")
    for experience, location, expected, note in CASES:
        job = {"experience": experience, "location": location,
               "title": "Engineer", "company": "Somewhere"}
        got, why = match.assess(job, CRITERIA)
        ok = got == expected
        verdict = "apply" if got else f"skip ({why})"
        print(f"  {'ok ' if ok else 'BAD'} {experience or '-':<14} "
              f"{location or '-':<20} {verdict:<34} {note}")
        if not ok:
            failures.append(
                f"{experience!r} in {location!r}: expected "
                f"{'apply' if expected else 'skip'}, got {verdict}"
            )

    print("\nsame, willing to move anywhere:")
    anywhere = dict(CRITERIA, any_location=True)
    for experience, location, expected, note in ANYWHERE:
        job = {"experience": experience, "location": location,
               "title": "Engineer", "company": "Somewhere"}
        got, why = match.assess(job, anywhere)
        ok = got == expected
        verdict = "apply" if got else f"skip ({why})"
        print(f"  {'ok ' if ok else 'BAD'} {experience or '-':<14} "
              f"{location or '-':<20} {verdict:<34} {note}")
        if not ok:
            failures.append(
                f"anywhere: {experience!r} in {location!r}: expected "
                f"{'apply' if expected else 'skip'}, got {verdict}")

    # No criteria at all must mean no filtering, not no jobs.
    if not match.assess({"experience": "10-15 Yrs", "location": "Mars"}, {})[0]:
        failures.append("empty criteria filtered a job out")

    print("-" * 64)
    if failures:
        for message in failures:
            print(f"FAIL: {message}")
        return 1

    print(f"PASS: {len(YEARS)} experience strings, {len(RANGES)} job bands,")
    print(f"      {len(BAND_CASES)} banded answers, {len(TITLES)} role titles")
    print(f"      and {len(CASES)} apply decisions all came out right.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
