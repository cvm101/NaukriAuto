# Profile Refresher & Auto-Apply

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

A Playwright bot that keeps your Naukri (and optionally Instahyre) profile
fresh and applies to matching jobs for you — while never submitting an answer
it does not already know.

Built as a personal job-hunt tool, released as a template: clone it, fill in
your own facts and filters, and it works the same way for you. The repository
ships **zero personal data** — everything about you is created locally on
first run (see [Privacy model](#privacy-model)).

## What it does

1. **Refresh** — opens your profile, re-saves the resume headline with a tiny
   change (trailing period toggles on and off), so the "last active" stamp
   moves and recruiters see you.
2. **Match** — collects the recommended-jobs feed, then filters by title
   keywords, excluded stacks, experience range and locations, all from
   `config.json`.
3. **Apply** — for each eligible card: ticks it, clicks Apply, and answers
   the recruiter's chat questions from your personal answer bank
   (`answers.json`).
4. **Never guesses** — a question the bank has no answer for **stops that
   application** and reports it, instead of inventing something. You teach
   the answer once (`bash answers.sh --learn "question=answer"`) and it is
   handled everywhere from then on.
5. **Audit log** — every submitted application, with the exact questions and
   answers sent, is recorded in `logs/applications.jsonl`.

## Privacy model

Everything personal stays on your machine and is git-ignored:

| File | What it holds |
| --- | --- |
| `config.json` | your match filters (skills, cities, experience), sync preference |
| `answers.json` | your answers: facts, skills, learned questions |
| `state.json`, `logs/` | run history and audit trail |
| `browser-profile/` | your signed-in session cookies |

**The repository itself carries nothing personal.** What git tracks is the
code, blank templates and mock test pages — no answers, no filters, no logs,
no resumes, no browser session. Everything in the table above is git-ignored
and never leaves your machine.

The repo ships `config.example.json` and `answers.seed.json` templates. On
first run they are copied to the real (ignored) files, which you then fill in.

A note on the seed: it carries **questions, not answers**. The 180+ questions
in it are ones real applications have actually asked, with their phrasings —
but every learned answer ships blank, and the `{fact}` templates stay empty
until you fill the facts in. Anything you have not answered yet pauses and
asks you, exactly like an unknown question.

## Quick start (macOS / Linux)

```bash
git clone https://github.com/cvm101/profile-refresher.git
cd profile-refresher
bash install.sh        # venv + Playwright + Chromium
bash login.sh          # sign in once; the session is reused after
bash answers.sh --fill # fill your facts (experience, CTC, notice period…)
bash answers.sh --skill "java=1 year 2 months"
```

Windows (PowerShell): `.\install.ps1`, `.\login.ps1`, `.\answers.ps1 -Fill`.

## Daily use

```bash
.venv/bin/python run_refresh.py --headed      # refresh the profile
bash apply.sh --apply                         # refresh + apply, capped and safe
bash apply.sh                                 # apply pass without submitting
.venv/bin/python status.py                    # what happened in the last runs
```

Windows equivalents: `.\refresh.ps1`, `.\apply.ps1 -Apply`, `.\status.ps1`.

### Answer bank management

```bash
bash answers.sh                            # what is filled in, what is missing
bash answers.sh --fill                     # interactive fill of empty facts
bash answers.sh --set notice_period="60 days"
bash answers.sh --learn "Are you willing to relocate?=Yes"
bash answers.sh --skill "spring boot=3 years"
bash answers.sh --forget-skill kotlin
bash answers.sh --ask "What is your expected CTC?"   # test what it would answer
bash answers.sh --absorb-seed                # after a git pull: take new
                                             # questions, keep every answer
```

### Staying updated (no conflicts, ever)

The question bank ships with the repo; your answers live in the git-ignored
`answers.json`. That split is what makes updates safe: when this repo adds
new questions and you `git pull`, git never touches your answers because it
does not know about the file.

After a pull, fold in what is new:

```bash
bash answers.sh --absorb-seed   # (Windows: .\answers.ps1 -AbsorbSeed)
```

It adds only what the seed has and you do not — new questions, new phrasings
for questions you already have, new facts (blank, ready for `--fill`). Every
answer you gave, skill you listed and fact you filled in is left untouched,
so there is nothing to conflict.

### Scheduling

```bash
bash schedule_mac.sh     # macOS launchd agent, three runs a day
```

Windows: `.\schedule_task.ps1` creates the Task Scheduler entry.

## Sync between your own machines (optional, off by default)

By default the bot is fully local: nothing is ever fetched or pushed, so
`git pull` can never conflict with your answers. To have `answers.json` follow
you between machines you control, host the repo in your **own private** remote
and set in `config.json`:

```json
"sync": { "enabled": true }
```

When enabled, only `answers.json` is committed and pushed (config, logs and
browser state never leave the machine). Both machines edit `answers.json`
between syncs, so pulls **combine** the banks instead of stopping on a
conflict: new questions and skills from either side are kept, and a field
edited on both sides keeps this machine's value. A custom git merge driver
(`.gitattributes`, registered automatically) does this even for a hand-run
`git pull`.

## How the answering works

Questions in `answers.json` are matched to recruiter prompts by phrases:

```json
{
  "id": "notice_period",
  "answer": "{notice_period}",
  "match": ["notice period", "what is your notice period"]
}
```

The `answer` is a template filled from your `facts`, so changing a fact once
updates every question that uses it. Learned answers are stored verbatim.
Multiple-choice questions pick the option whose text matches the answer
("60 days" → "No, 60 days notice"); skill questions answer per skill from the
`skills` map, and pick the correct radio band ("1 year 2 months" → "1-2 years").

## Tests

```bash
.venv/bin/python selftest.py   # everything, including a real Chromium launch
```

The pure-logic suites also run on a plain Python 3, without installing
Playwright at all — handy for a quick check on a fresh clone:

```bash
python3 tests/e2e_match.py        # matching and filtering rules
python3 tests/e2e_answers.py      # answer bank: matching, refusing, learning
python3 tests/e2e_sync_merge.py   # cross-machine merge driver
```

The tests use their own answer bank and their own browser profile; your real
files are untouched.

## Layout

```
refresher/          the library: browser, jobs, match, applier, answers, sync
run_daily.py        refresh + apply + report in one command
run_refresh.py      profile refresh only
apply_jobs.py       the apply loop
answer_bank.py      view/edit/learn answers
login_setup.py      one-time sign-in helper
status.py           last-run summary
tools/              small probes for debugging selectors and pages
tests/              end-to-end suites against local mock pages
```

## Disclaimer

Automating activity on a job portal may be against its terms of service. Use
at your own risk, keep the caps conservative (`batch_size`, `per_run_cap`,
`daily_cap`), and read every application in the audit log.

## Contributing

Issues and pull requests are welcome. The most useful contributions:

- **New question phrasings** for `answers.seed.json` — questions only;
  never include your answers or anything personal in a PR.
- **Selector fixes** when Naukri changes its markup. If you attach captured
  HTML or screenshots, strip anything about you first.
- **New portals** — the `sites` section of the config is built for it.

By opening a pull request you confirm the diff carries no personal data.

## License

[MIT](LICENSE)
