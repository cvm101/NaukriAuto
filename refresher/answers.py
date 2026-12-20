"""Answer bank for the questions Naukri's apply chat asks.

Two ideas hold this together:

- A small set of *facts* you decide once (notice period, expected CTC, ...).
  Questions map to those facts, so one edit updates every phrasing.
- Nothing is ever invented. If a question does not match, or matches a fact you
  have not filled in, the answer comes back unresolved and the caller must ask
  you rather than guess. Wrong answers to screening questions are worse than no
  answer, because they surface at the offer stage.
"""

from __future__ import annotations

import difflib
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from refresher import util

ROOT = Path(__file__).resolve().parent.parent
BANK_PATH = ROOT / "answers.json"
SEED_PATH = ROOT / "answers.seed.json"

# Enough to accept a rephrasing, high enough to keep "current CTC" and
# "expected CTC" apart. Tuned against tests/e2e_answers.py.
THRESHOLD = 0.72

# Words that carry no meaning in a screening question.
STOP_WORDS = {
    "a", "an", "and", "any", "are", "as", "at", "be", "can", "did", "do",
    "does", "for", "have", "has", "how", "i", "if", "in", "is", "it", "kindly",
    "many", "much", "my", "of", "or", "please", "that", "the", "this", "to",
    "us", "we", "what", "which", "will", "with", "would", "you", "your",
}


def _normalise(text: str) -> str:
    text = (text or "").lower().replace("’", "'")
    text = re.sub(r"[^a-z0-9+#.\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _collapse(text: str) -> str:
    """Trim the noise recruiters wrap a question in, keeping the sentence."""
    return re.sub(r"\s+", " ", (text or "").replace("’", "'")).strip()


def _tokens(text: str) -> set[str]:
    return {t for t in _normalise(text).split() if t not in STOP_WORDS}


def similarity(question: str, phrase: str) -> float:
    """How well a stored phrasing matches an asked question, 0.0 to 1.0."""
    asked, stored = _normalise(question), _normalise(phrase)
    if not asked or not stored:
        return 0.0
    if stored in asked:
        return 1.0

    asked_tokens, stored_tokens = _tokens(question), _tokens(phrase)
    if stored_tokens and stored_tokens <= asked_tokens:
        return 0.95

    overlap = (
        len(asked_tokens & stored_tokens) / len(stored_tokens)
        if stored_tokens else 0.0
    )
    ratio = difflib.SequenceMatcher(None, asked, stored).ratio()
    return max(overlap * 0.9, ratio)


# "How many years of experience do you have in Playwright?", "Experience in
# Kafka ?", "years of exp in React". The technology is whatever trails the
# preposition, minus the punctuation recruiters leave behind.
#
# "as" belongs in that list: "how many years of experience do you have as NLP /
# DL Engineer" is asking about a speciality, and without it the question read as
# a plain total and was answered with the whole of your experience - claiming
# time in a field you have not worked in.
SKILL_QUESTION = re.compile(
    # Greedy on purpose, so the LAST preposition wins. "This role requires good
    # experience in Python scripting. Do you have hands-on experience with
    # Python?" has two, and stopping at the first read the skill as "experience
    # with Python".
    r"(?:years?|yrs?)?\s*(?:of\s+)?(?:experience|exp|hands[- ]?on)\b"
    r".*\b(?:in|with|on|of|as)\s+(?P<skill>[a-z0-9 .+#/&-]{2,40})\s*\??\s*$",
    re.I,
)
# "as a Java Developer" names the same thing as "as Java Developer".
LEADING_ARTICLE = re.compile(r"^(?:a|an|the)\s+", re.I)

# "Are you currently living in Ahmedabad ?", "Do you currently reside in Pune?".
# Deliberately narrow: only where you live now, never "willing to relocate to",
# which is a different question with a different answer and is already learned.
LIVING_IN = re.compile(
    r"\b(?:currently\s+)?(?:living|reside|residing|based|located|stay|staying)"
    r"\s+(?:in|at)\s+(?P<city>[a-z .'-]{3,30})\s*\??\s*$",
    re.I,
)


# "How many years of experience do you have as Frontend Engineer ?" names a job
# title, not a technology, and every job asks it about its own title - so it can
# never be learned one answer at a time.
A_JOB_TITLE = re.compile(
    r"\b(engineer|developer|analyst|architect|consultant|programmer|tester|"
    r"administrator|specialist|sde|lead|manager|scientist|designer)\b", re.I)


# "Are you available for in-person interview in Ahmedabad on 5th September ?"
# One question per city and per date, so it cannot be learned one at a time -
# but the answer does not depend on either.
F2F_INTERVIEW = re.compile(
    r"(?=.*\b(?:interview|discussion|round|drive)\b)"
    r"(?=.*\b(?:in[- ]?person|f2f|face[- ]to[- ]face|walk[- ]?in|"
    r"physical|onsite|on[- ]site)\b)",
    re.I,
)


# "Are you comfortable with 5.5 working days ?", "Can you work 6 days a week?".
# Asked with different numbers, and the answer is arithmetic against the most
# you will work - so it is a rule, not a learned answer per number.
WORKING_DAYS = re.compile(r"(\d(?:\.\d)?)\s*(?:working\s+)?days?\b", re.I)
ABOUT_COMFORT = re.compile(
    r"\b(comfortable|comfort|ok|okay|fine|willing|able|agree|can you work|"
    r"do you work)\b", re.I)
# A number of days that is not a working week.
NOT_A_WEEK = re.compile(r"\b(notice|joining|join|serve|serving|buyout|"
                        r"within|leave|leaves|holiday)\b", re.I)


def working_days_asked(question: str) -> float | None:
    """The number of working days a week a question asks you to accept."""
    text = _collapse(question)
    if NOT_A_WEEK.search(text) or not ABOUT_COMFORT.search(text):
        return None
    found = WORKING_DAYS.search(text)
    if not found:
        return None
    days = float(found.group(1))
    return days if 1 <= days <= 7 else None


def asks_about_f2f(question: str) -> bool:
    """Is this asking whether you can attend an interview in person?"""
    return bool(F2F_INTERVIEW.search(_collapse(question)))


def parse_number(text: str) -> float | None:
    """The first number in a value, or nothing."""
    found = re.search(r"\d(?:\.\d)?", text or "")
    return float(found.group(0)) if found else None


def city_asked(question: str) -> str | None:
    """The city a question asks whether you live in, if it asks that."""
    text = _collapse(question)
    if re.search(r"\b(relocat|willing to move|shift to)\b", text, re.I):
        return None
    found = LIVING_IN.search(text)
    if not found:
        return None
    city = re.sub(r"[\s.?]+$", "", found.group("city")).strip().lower()
    return city or None
# Words that follow the preposition but are not a technology.
NOT_A_SKILL = re.compile(
    r"^(this|the|that|your|our|it|total|overall|current|relevant|above|"
    r"years?|months?|role|domain|field|company|organisation|organization)\b",
    re.I,
)


@dataclass
class Resolution:
    """The outcome of looking a question up."""

    question: str
    answer: str | None = None
    question_id: str | None = None
    score: float = 0.0
    missing_facts: list[str] = field(default_factory=list)
    unknown_skill: str | None = None

    @property
    def resolved(self) -> bool:
        return bool(self.answer)

    @property
    def reason(self) -> str:
        if self.resolved:
            return f"matched {self.question_id} ({self.score:.2f})"
        if self.missing_facts:
            return (f"matched {self.question_id} but these facts are empty: "
                    f"{', '.join(self.missing_facts)}")
        if self.unknown_skill:
            return (f"asks about {self.unknown_skill!r}, which is not in your "
                    f"skills list")
        if self.question_id:
            return (f"matched {self.question_id} ({self.score:.2f}) but no "
                    f"answer is recorded for it - the phrasing ships with the "
                    f"repo, the answer is yours. Teach it with "
                    f"{util.answers_command('learn', f'{self.question}=your answer')}")
        return "no match in the answer bank"


class Bank:
    def __init__(self, data: dict, path: Path):
        self.data = data
        self.path = path

    @classmethod
    def load(cls, path: Path = BANK_PATH, seed: Path = SEED_PATH) -> "Bank":
        if not path.exists():
            if not seed.exists():
                raise FileNotFoundError(f"no answer bank and no seed at {seed}")
            shutil.copy(seed, path)
        return cls(json.loads(path.read_text(encoding="utf-8")), path)

    def save(self) -> None:
        self.path.write_text(
            json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def absorb_seed(self, seed: Path = SEED_PATH) -> dict:
        """Merge what is new in the seed into this bank, keeping every answer.

        For staying current when the repo ships new phrasings: ``git pull`` and
        run this. Your answers, skills and fact values are never touched - only
        material the seed has and you do not flows in, and a question you
        already have only gains the seed's new phrasings, never its answer.
        """
        incoming = json.loads(seed.read_text(encoding="utf-8"))
        added = {"facts": 0, "phrases": 0, "questions": 0}

        for key, spec in incoming.get("facts", {}).items():
            if key not in self.facts:
                self.facts[key] = spec  # ships blank; you fill it in
                added["facts"] += 1

        known = {entry["id"]: entry for entry in self.questions}
        seen = {phrase for entry in self.questions
                for phrase in entry.get("match", [])}
        for entry in incoming.get("questions", []):
            phrases = [p for p in entry.get("match", []) if p not in seen]
            if not phrases:
                continue
            local = known.get(entry["id"])
            if local is not None:
                local.setdefault("match", []).extend(phrases)
                added["phrases"] += len(phrases)
            else:
                # Seed answers are either {fact} templates or blank - never
                # somebody else's personal answer - so both are safe to take.
                self.questions.append(dict(entry, match=phrases))
                added["questions"] += 1
            seen.update(phrases)
        return added

    # -- facts ---------------------------------------------------------------

    @property
    def facts(self) -> dict:
        return self.data.setdefault("facts", {})

    def fact(self, key: str) -> str:
        return (self.facts.get(key, {}) or {}).get("value", "").strip()

    def set_fact(self, key: str, value: str) -> None:
        entry = self.facts.setdefault(key, {"value": "", "prompt": key})
        entry["value"] = value.strip()

    def missing_facts(self) -> list[str]:
        return [key for key in self.facts if not self.fact(key)]

    def filled_facts(self) -> list[str]:
        return [key for key in self.facts if self.fact(key)]

    # -- skills --------------------------------------------------------------

    @property
    def skills(self) -> dict:
        """How long you have used each technology, keyed by its name."""
        return self.data.setdefault("skills", {})

    # -- where you live ------------------------------------------------------

    @property
    def home_cities(self) -> list[str]:
        """The cities you actually live in, for "are you living in X" questions.

        Kept apart from the locations you would work in: you would take a job in
        Bengaluru, but you do not live there, and saying so would be untrue.
        Empty means the question stops and asks, as any unknown does.
        """
        return [str(item).strip().lower()
                for item in self.data.get("home_cities", []) if item]

    def set_home_cities(self, cities: list[str]) -> None:
        self.data["home_cities"] = [str(item).strip().lower()
                                    for item in cities if str(item).strip()]

    # -- the work you do -----------------------------------------------------

    @property
    def role_titles(self) -> list[str]:
        """Job titles that describe your own line of work."""
        return [str(item).strip().lower()
                for item in self.data.get("role_titles", []) if item]

    def set_role_titles(self, titles: list[str]) -> None:
        self.data["role_titles"] = [str(item).strip().lower()
                                    for item in titles if str(item).strip()]

    def role_answer(self, asked: str) -> str | None:
        """Your experience in a job title, if the question names one.

        Time in a role is time in your own line of work: your experience counts
        towards "as a Backend Engineer" but not towards "as a Quality Analyst",
        which you have never been. Anything that is not clearly a job title is
        left alone, so it stops and asks as usual.
        """
        title = _normalise(asked)
        if not title or not A_JOB_TITLE.search(title):
            return None
        if not self.role_titles:
            return None
        if any(mine in title for mine in self.role_titles):
            return self.fact("total_experience") or None
        return "No experience"

    def set_skill(self, name: str, answer: str) -> None:
        self.skills[_normalise(name)] = answer.strip()

    def forget_skill(self, name: str) -> bool:
        """Drop a technology, so questions about it stop and ask you again."""
        return self.skills.pop(_normalise(name), None) is not None

    def skill_asked(self, question: str) -> str | None:
        """The technology a question is asking about, if it is asking that."""
        found = SKILL_QUESTION.search(_collapse(question))
        if not found:
            return None
        skill = re.sub(r"[\s.?]+$", "", found.group("skill")).strip()
        skill = LEADING_ARTICLE.sub("", skill).strip()
        if not skill or NOT_A_SKILL.match(skill):
            return None
        return skill

    def skill_answer(self, skill: str) -> tuple[str | None, float]:
        """Your experience with one technology, and how sure the match is.

        Exact first, then a contained match so "Spring Boot 3" finds
        "spring boot" - but never the reverse, because a question about
        "Spring Cloud Gateway" must not be answered from "spring".
        """
        wanted = _normalise(skill)
        if not wanted:
            return None, 0.0
        if wanted in self.skills:
            return self.skills[wanted], 1.0

        best: tuple[str, int] | None = None
        for name, answer in self.skills.items():
            if name and name in wanted and (best is None or len(name) > best[1]):
                best = (answer, len(name))
        if best:
            return best[0], 0.9

        # A misspelling is still the same technology: a live run stopped on
        # "Kubernates" with kubernetes right there on the list. Only very close
        # spellings of names long enough to be distinctive, so "Java" is never
        # answered from "Kafka".
        near: tuple[float, str] | None = None
        for name, answer in self.skills.items():
            if len(name) < 5 or abs(len(name) - len(wanted)) > 3:
                continue
            score = difflib.SequenceMatcher(None, wanted, name).ratio()
            if score >= 0.85 and (near is None or score > near[0]):
                near = (score, answer)
        if near:
            return near[1], round(near[0], 2)
        return None, 0.0

    # -- questions -----------------------------------------------------------

    @property
    def questions(self) -> list[dict]:
        return self.data.setdefault("questions", [])

    def match(self, question: str, threshold: float = THRESHOLD) -> tuple[dict, float] | None:
        """Best matching entry, or None.

        Ties go to the longer stored phrase: "expected ctc" should win over a
        looser phrase that happens to score the same.
        """
        best: tuple[dict, float, int] | None = None
        waiting: tuple[dict, float, int] | None = None
        for entry in self.questions:
            for phrase in entry.get("match", []):
                score = similarity(question, phrase)
                if score < threshold:
                    continue
                candidate = (entry, score, len(phrase))
                if not entry.get("answer"):
                    if waiting is None or (score, len(phrase)) > (waiting[1], waiting[2]):
                        waiting = candidate
                else:
                    if best is None or (score, len(phrase)) > (best[1], best[2]):
                        best = candidate
        # A question you have answered always beats one still waiting for an
        # answer, however exactly the waiting one matches.
        winner = best or waiting
        return (winner[0], winner[1]) if winner else None

    def resolve(self, question: str, threshold: float = THRESHOLD) -> Resolution:
        """Look a question up and build its answer, or explain why it cannot."""
        # A question about one technology is answered from the skills list, or
        # not at all. This has to come first: "how many years in Playwright?"
        # otherwise fuzzy-matches the generic experience phrasing and answers
        # with your total experience, claiming time on a tool you may never
        # have touched.
        skill = self.skill_asked(question)
        if skill:
            answer, score = self.skill_answer(skill)
            if answer:
                return Resolution(question=question, answer=answer,
                                  question_id=f"skill:{_normalise(skill)}",
                                  score=score)
            # Not a technology on the list - but it may be a job title, and
            # every job asks about its own, so those are answered by rule.
            by_role = self.role_answer(skill)
            if by_role:
                return Resolution(question=question, answer=by_role,
                                  question_id=f"role:{_normalise(skill)}",
                                  score=0.9)
            # Nothing on the skills list and not a job title - but an answer
            # you taught for this exact phrasing still counts. Only a learned
            # literal qualifies: letting the generic experience template win
            # here is what once answered "years in Playwright?" with your
            # total experience, claiming a tool you never touched.
            found = self.match(question, threshold)
            if found and found[0].get("answer") and found[0].get("learned"):
                entry, score = found
                return Resolution(question=question, answer=entry["answer"],
                                  question_id=entry["id"], score=score)
            return Resolution(question=question, unknown_skill=skill)

        # A working week is arithmetic against the most you will work, so every
        # number is answered without being taught each one.
        days = working_days_asked(question)
        limit = parse_number(self.fact("max_working_days"))
        if days is not None and limit is not None:
            return Resolution(question=question,
                              answer="Yes" if days <= limit else "No",
                              question_id="max_working_days", score=1.0)

        # Attending in person does not depend on which city or which date is
        # named, so it is answered from the one fact rather than learned per
        # city - which is what happened, and each new city stopped a run.
        if asks_about_f2f(question):
            available = self.fact("f2f_interview")
            if available:
                return Resolution(question=question, answer=available,
                                  question_id="f2f_interview", score=1.0)

        # "Are you currently living in Ahmedabad?" is one question per city, so
        # it can never be learned once. Answered from where you live instead:
        # the city is either one of yours or it is not.
        city = city_asked(question)
        if city:
            home = [item for item in (self.home_cities or []) if item]
            if home:
                here = any(city in item or item in city for item in home)
                return Resolution(question=question, answer="Yes" if here else "No",
                                  question_id=f"living_in:{city}", score=1.0)

        found = self.match(question, threshold)
        if not found:
            return Resolution(question=question)

        entry, score = found
        if not entry.get("answer"):
            # A phrasing the repo ships whose answer belongs to whoever runs
            # it: stop and ask, exactly as if the question were unknown, but
            # with the id recorded so the reason can say how close it was.
            return Resolution(question=question, question_id=entry["id"],
                              score=score)
        template = entry.get("answer", "")
        needed = re.findall(r"\{(\w+)\}", template)
        missing = [key for key in needed if not self.fact(key)]
        if missing:
            return Resolution(question=question, question_id=entry["id"],
                              score=score, missing_facts=missing)

        answer = template
        for key in needed:
            answer = answer.replace("{" + key + "}", self.fact(key))
        return Resolution(question=question, answer=answer.strip(),
                          question_id=entry["id"], score=score)

    def learn(self, question: str, answer: str) -> dict:
        """Record an answer you supplied for a question the bank did not know.

        Stored as a literal answer under the exact question asked, so it is
        reused verbatim next time rather than re-derived.
        """
        entry_id = re.sub(r"[^a-z0-9]+", "_", _normalise(question))[:48].strip("_")
        entry_id = entry_id or f"learned_{len(self.questions) + 1}"

        for entry in self.questions:
            if entry["id"] == entry_id:
                entry["answer"] = answer
                if question not in entry["match"]:
                    entry["match"].append(_normalise(question))
                return entry

        entry = {
            "id": entry_id,
            "answer": answer,
            "match": [_normalise(question)],
            "learned": True,
        }
        self.questions.append(entry)
        return entry
