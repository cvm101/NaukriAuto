"""Decide whether a job is worth applying to, from what the card shows.

Three things are checked, because only three are reliably on a listing card:
the role in the title, the experience band and the location. Everything else
on a card is marketing.

A card that does not state a requirement is treated as open rather than
excluded: Naukri hides salary constantly, and "Not disclosed" is not a reason
to skip a job you would otherwise want.

Pure functions over strings. Nothing here touches a page.
"""

from __future__ import annotations

import re

# "5-8 Yrs", "3 - 6 yrs", "0-1 Yrs"
RANGE = re.compile(r"(\d+(?:\.\d+)?)\s*[-\u2013to]+\s*(\d+(?:\.\d+)?)", re.I)
# "3+ Yrs", "Minimum 4 years"
OPEN_ENDED = re.compile(r"(\d+(?:\.\d+)?)\s*\+", re.I)
SINGLE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:\+\s*)?(?:yrs?|years?)", re.I)

YEARS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:\+\s*)?(?:yrs?|years?)", re.I)
MONTHS = re.compile(r"(\d+)\s*(?:months?|mos?)", re.I)


def parse_years(text: str) -> float | None:
    """Turn "1 year 2 months" into 1.17."""
    if not text:
        return None
    years = YEARS.search(text)
    months = MONTHS.search(text)
    if not years and not months:
        bare = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*", text)
        return float(bare.group(1)) if bare else None
    total = float(years.group(1)) if years else 0.0
    if months:
        total += int(months.group(1)) / 12
    return round(total, 2)


def parse_experience_range(text: str) -> tuple[float | None, float | None]:
    """The band a job asks for, as (minimum, maximum). None means unstated."""
    if not text:
        return (None, None)

    found = RANGE.search(text)
    if found:
        return (float(found.group(1)), float(found.group(2)))

    found = OPEN_ENDED.search(text) or SINGLE.search(text)
    if found:
        return (float(found.group(1)), None)
    return (None, None)


def split_locations(text: str) -> list[str]:
    """The cities on a card: "Hybrid - Gurugram, Noida" -> gurugram, noida."""
    if not text:
        return []
    cleaned = re.sub(r"\b(hybrid|remote|onsite|work from office)\b\s*[-:]",
                     " ", text, flags=re.I)
    parts = re.split(r"[,/|]|\s+or\s+|\(|\)", cleaned)
    return [part.strip().lower() for part in parts if part.strip()]


def _word_pattern(keyword: str) -> str:
    """Match a keyword as a whole word, allowing a trailing plural.

    \\b cannot be used at either end: it needs a word character beside it, so
    "\\bc#\\b" and "\\b.net\\b" match nothing at all. Guarding with lookarounds
    instead keeps "ml" out of "html" while letting ".net" match "asp.net".
    """
    body = re.escape(keyword).replace(r"\ ", r"\s+")
    prefix = r"(?<![a-z0-9])" if keyword[:1].isalnum() else ""
    suffix = r"s?(?![a-z0-9])" if keyword[-1:].isalnum() else ""
    return prefix + body + suffix


def role_ok(job_title: str, criteria: dict) -> tuple[bool, str]:
    """Is this the kind of work you do at all?

    Experience and location alone once let an Endocrinology vacancy through:
    1-3 yrs in Pune passes both. The title is the only field on a card that
    says what the job actually is, so one of your keywords has to appear in
    it. Matching is on whole words, or "engineer" would pull in "engineering
    manager" but also, less happily, "sales engineer" - so keep the list
    specific.
    """
    keywords = [item.lower() for item in criteria.get("title_keywords") or []]
    if not keywords:
        return True, ""

    title = (job_title or "").lower()
    if not title:
        return (True, "") if criteria.get("allow_unspecified_title", False) \
            else (False, "no title on the card")

    # A keyword as broad as "engineer" or "developer" lets in whole stacks you
    # do not work in - an ML engineer or a .NET developer passes on the noun
    # alone. Those also ask screening questions about tools that are not on
    # your resume, so they stall rather than apply. Excluded first: a title
    # says what it is before it says what it needs.
    for keyword in [item.lower() for item in criteria.get("title_excludes") or []]:
        if keyword and re.search(_word_pattern(keyword), title):
            return False, f"not your stack: {job_title.strip()[:40]}"

    for keyword in keywords:
        # "Java Developers - immediate joiners" should match "developer".
        if re.search(_word_pattern(keyword), title):
            return True, ""
    return False, f"not your field: {job_title.strip()[:40]}"


def experience_ok(job_experience: str, criteria: dict) -> tuple[bool, str]:
    years = float(criteria.get("years_experience") or 0)
    slack = float(criteria.get("experience_slack_years") or 0)
    low, high = parse_experience_range(job_experience)

    if low is None and high is None:
        if criteria.get("allow_unspecified_experience", True):
            return True, ""
        return False, "experience not stated"

    # Slack only widens the bottom: recruiters ask for more than they settle
    # for, but a hard maximum means the role is pitched above this level.
    if low is not None and low > years + slack:
        return False, f"wants {job_experience.strip()}, you have {years}"
    if high is not None and high < years:
        return False, f"capped at {job_experience.strip()}, you have {years}"
    return True, ""


def location_ok(job_location: str, criteria: dict) -> tuple[bool, str]:
    # Willing to move anywhere, so nowhere is a reason to skip. The city list
    # is kept rather than emptied: it still says where you live, which is a
    # different question from where you would work.
    if criteria.get("any_location"):
        return True, ""

    allowed = [item.lower() for item in criteria.get("locations") or []]
    if not allowed:
        return True, ""

    cities = split_locations(job_location)
    if not cities:
        if criteria.get("allow_unspecified_location", True):
            return True, ""
        return False, "location not stated"

    for city in cities:
        if any(city in item or item in city for item in allowed):
            return True, ""
    return False, f"location {job_location.strip()}"


def assess(job: dict, criteria: dict) -> tuple[bool, str]:
    """Whether to apply, and if not, the reason in words."""
    if not criteria:
        return True, ""

    ok, why = role_ok(job.get("title", ""), criteria)
    if not ok:
        return False, why

    ok, why = experience_ok(job.get("experience", ""), criteria)
    if not ok:
        return False, why

    ok, why = location_ok(job.get("location", ""), criteria)
    if not ok:
        return False, why
    return True, ""
