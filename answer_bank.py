r"""Manage the answers used when applying.

Windows                                  macOS / Linux
  .\answers.ps1                            bash answers.sh
  .\answers.ps1 -Fill                      bash answers.sh --fill
  .\answers.ps1 -Set 'notice_period=2 Months'
                                           bash answers.sh --set "notice_period=2 Months"
  .\answers.ps1 -Ask 'Relocate to Pune?'   bash answers.sh --ask "Relocate to Pune?"
  .\answers.ps1 -Learn 'Do you know Bash?=Yes'
                                           bash answers.sh --learn "Do you know Bash?=Yes"
  .\answers.ps1 -Skill 'java=1 year'       bash answers.sh --skill "java=1 year"
  .\answers.ps1 -AbsorbSeed                after a git pull: take new questions,
                                           keep every answer you have given

Nothing here touches a job portal. It only edits answers.json on your machine.
"""

from __future__ import annotations

import argparse
import sys

from refresher.answers import Bank
from refresher import sync, util


def show(bank: Bank) -> None:
    filled, missing = bank.filled_facts(), bank.missing_facts()

    print(f"\nFacts filled in: {len(filled)} of {len(bank.facts)}\n")
    for key in filled:
        print(f"  {key:<24} {bank.fact(key)}")

    if missing:
        print(f"\nStill empty ({len(missing)}) - questions needing these will pause"
              " and ask you:\n")
        for key in missing:
            print(f"  {key:<24} {bank.facts[key].get('prompt', '')}")

    if bank.skills:
        print(f"\nTechnologies known ({len(bank.skills)}) - anything else asked"
              " about stops the application:\n")
        for name, value in sorted(bank.skills.items()):
            print(f"  {name:<22} {value}")
    else:
        print("\nNo technologies listed yet. Questions like \"how many years in"
              "\n  React?\" will stop until you add them:"
              "\n    " + util.answers_command("skill", "react=1 year 2 months"))

    learned = [q for q in bank.questions if q.get("learned")]
    print(f"\nQuestions known: {len(bank.questions)}"
          f" ({len(learned)} learned from real applications)")
    if learned:
        for entry in learned:
            print(f"  {entry['match'][0][:60]!r} -> {entry['answer'][:40]!r}")
    print(f"\nRun  {util.answers_command('fill')}  to fill the empty ones.\n")


def fill(bank: Bank) -> None:
    missing = bank.missing_facts()
    if not missing:
        print("\nEverything is filled in already. Use -Set to change a value.\n")
        return

    print(f"\n{len(missing)} to fill. Press Enter to skip any of them.\n")
    for key in missing:
        prompt = bank.facts[key].get("prompt", key)
        try:
            value = input(f"  {prompt}\n  {key} = ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nStopped. What you entered so far is saved.")
            break
        if value:
            bank.set_fact(key, value)
        print()

    bank.save()
    remaining = bank.missing_facts()
    print(f"Saved. {len(bank.filled_facts())} filled, {len(remaining)} still empty.\n")
    sync.push_learning(reason="learn")


def ask(bank: Bank, question: str) -> int:
    result = bank.resolve(question)
    print(f"\nQuestion: {question}")
    print(f"Outcome:  {result.reason}")
    if result.resolved:
        print(f"Answer:   {result.answer}\n")
        return 0
    print("\nThis one would pause and ask you during an application.\n")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fill", action="store_true",
                        help="prompt for every empty fact")
    parser.add_argument("--set", metavar="KEY=VALUE", action="append", default=[],
                        help="set one fact, repeatable")
    parser.add_argument("--ask", metavar="QUESTION",
                        help="test what would be answered for a question")
    parser.add_argument("--learn", metavar="QUESTION=ANSWER", action="append",
                        default=[],
                        help="teach one question the bank stopped on, repeatable")
    parser.add_argument("--skill", metavar="NAME=EXPERIENCE", action="append",
                        default=[],
                        help="how long you have used one technology, repeatable")
    parser.add_argument("--forget-skill", metavar="NAME", action="append",
                        default=[],
                        help="drop a technology you should not claim, repeatable")
    parser.add_argument("--absorb-seed", action="store_true",
                        help="after a git pull: add new questions and phrasings "
                             "from answers.seed.json, keeping all your answers")
    args = parser.parse_args()

    if args.absorb_seed:
        bank = Bank.load()
        added = bank.absorb_seed()
        bank.save()
        print(f"\nFrom the seed: {added['questions']} new questions, "
              f"{added['phrases']} new phrasings for questions you have, "
              f"{added['facts']} new facts.\n"
              "Nothing you answered, taught or filled in was changed.\n"
              f"Run  {util.answers_command('fill')}  if any new facts need "
              "values.\n")
        return 0

    mutating = bool(args.set or args.forget_skill or args.skill
                    or args.learn or args.fill)
    if mutating:
        sync.pull_learning()

    bank = Bank.load()

    if args.set:
        for pair in args.set:
            if "=" not in pair:
                print(f"Expected KEY=VALUE, got {pair!r}")
                return 2
            key, value = pair.split("=", 1)
            key = key.strip()
            if key not in bank.facts:
                print(f"Unknown fact {key!r}. Known: {', '.join(bank.facts)}")
                return 2
            bank.set_fact(key, value)
            print(f"  {key} = {bank.fact(key)}")
        bank.save()
        sync.push_learning(reason="learn")
        return 0

    if args.forget_skill:
        for name in args.forget_skill:
            gone = bank.forget_skill(name)
            print(f"  {name:<20} {'dropped' if gone else 'was not listed'}")
        bank.save()
        sync.push_learning(reason="learn")
        return 0

    if args.skill:
        for pair in args.skill:
            if "=" not in pair:
                print(f"Expected NAME=EXPERIENCE, got {pair!r}")
                return 2
            name, value = pair.split("=", 1)
            name, value = name.strip(), value.strip()
            if not name or not value:
                print(f"Both sides are needed: {pair!r}")
                return 2
            bank.set_skill(name, value)
            print(f"  {name:<20} {value}")
        bank.save()
        sync.push_learning(reason="learn")
        return 0

    if args.learn:
        for pair in args.learn:
            if "=" not in pair:
                print(f"Expected QUESTION=ANSWER, got {pair!r}")
                return 2
            question, answer = pair.split("=", 1)
            question, answer = question.strip(), answer.strip()
            if not question or not answer:
                print(f"Both sides are needed: {pair!r}")
                return 2
            bank.learn(question, answer)
            print(f"  learned {question[:56]!r} -> {answer!r}")
        bank.save()
        # Prove it matches, since a stored answer that does not match the next
        # phrasing of the question is no use.
        for pair in args.learn:
            question = pair.split("=", 1)[0].strip()
            result = bank.resolve(question)
            print(f"  check   {'ok ' if result.resolved else 'NOT MATCHED'} "
                  f"{question[:50]!r}")
        sync.push_learning(reason="learn")
        return 0

    if args.ask:
        return ask(bank, args.ask)

    if args.fill:
        fill(bank)
        return 0

    show(bank)
    return 0


if __name__ == "__main__":
    sys.exit(main())
