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
   change (a trailing period toggles on and off), so the "last active" stamp
   moves and recruiters see you.
2. **Match** — collects the recommended-jobs feed, then filters by title
   keywords, excluded stacks, experience range and locations, all from
   `config.json`.
3. **Apply** — for each eligible card: ticks it, clicks Apply, and answers
   the recruiter's chat questions from your personal answer bank
   (`answers.json`).
4. **Never guesses** — a question the bank has no answer for **stops that
   application** and reports it, instead of inventing something. You teach
   the answer once and it is handled everywhere from then on.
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

## Requirements

- **Python 3.10+** (`python3 --version` on macOS, `py --version` on Windows)
- **git**
- ~400 MB free disk (Chromium is downloaded into the project folder)
- macOS or Windows

---

## Setup

Clone, then pick your OS. Do not run the `.py` files with system Python —
always use the `.venv` interpreter (the wrappers do that for you).

### macOS / Linux

```bash
git clone https://github.com/cvm101/profile-refresher.git
cd profile-refresher
python3 --version          # must print 3.10 or newer
bash install.sh            # creates .venv, installs Playwright + Chromium
.venv/bin/python selftest.py               # install sanity check
bash login.sh              # sign in once in a visible browser window
```

If macOS refuses to open Chromium:
**System Settings → Privacy & Security → Open Anyway**.

### Windows

```powershell
git clone https://github.com/cvm101/profile-refresher.git
cd profile-refresher
py --version               # must print 3.10 or newer
powershell -ExecutionPolicy Bypass -File .\install.ps1
.venv\Scripts\python.exe selftest.py       # install sanity check
.\login.ps1                # sign in once in a visible browser window
```

PowerShell needs the `.\` prefix on local scripts. Never double-click a
`.py` file.

`login.sh` / `login.ps1` is **once per machine**. Cookies stay in
`browser-profile/` and are git-ignored. When a session expires, a run
reports `session-expired` and you simply sign in again the same way.

### First run on a fresh clone

Nothing to do by hand — the first command that needs them creates them:

- `config.json` is copied from `config.example.json`
- `answers.json` is copied from `answers.seed.json`

Then personalise (macOS on the left, Windows on the right):

```bash
bash answers.sh                        #  .\answers.ps1
bash answers.sh --fill                 #  .\answers.ps1 -Fill
bash answers.sh --skill "java=1 year 2 months"    # .\answers.ps1 -Skill 'java=1 year 2 months'
```

`--fill` prompts for every fact that is still empty: notice period, current
and expected CTC, total experience, home cities and so on. `--skill` adds one
technology per call — repeat it for each skill your resume claims.

### First real run — always a dry run first

Check everything works without sending anything:

```bash
.venv/bin/python run_refresh.py --headed --dry-run     # profile nudge, plan only
bash apply.sh                                          # apply pass, plan only
```

```powershell
.venv\Scripts\python.exe run_refresh.py --headed --dry-run
.\apply.ps1
```

A working dry run prints something like `Naukri: added trailing '.'`. Then
one real profile nudge:

```bash
.venv/bin/python run_refresh.py --headed
```

```powershell
.venv\Scripts\python.exe run_refresh.py --headed
```

---

## Daily use

From the repo folder:

```bash
bash apply.sh --apply                         # refresh + apply, capped and safe
bash apply.sh                                 # apply pass without submitting
.venv/bin/python status.py                    # what happened in the last runs
```

```powershell
.\apply.ps1 -Apply
.\apply.ps1
.venv\Scripts\python.exe status.py
```

A Chromium window must stay open until the run finishes — do not close it.

### Applying — full flags

```bash
bash apply.sh                     # dry run: what it would do, nothing sent
bash apply.sh --apply             # really apply, one at a time
bash apply.sh --apply --limit 3   # really apply, three in total then stop
bash apply.sh --apply --batch 5   # five ticked and applied in one click
bash apply.sh --log               # everything submitted so far, all-time totals
bash apply.sh --count             # just the totals: all-time and today
```

```powershell
.\apply.ps1                       # dry run
.\apply.ps1 -Apply
.\apply.ps1 -Apply -Limit 3
.\apply.ps1 -Apply -Batch 5
.\apply.ps1 -Log
.\apply.ps1 -Count
```

Only jobs Naukri handles in-house are applied to — the cards showing a
checkbox icon; the rest hand off to a company site and are skipped.

### Answer as you go

With `--apply` / `-Apply`, when a pass finishes and some jobs stopped on a
question the bank did not know, it asks you **right there**: type the answer
(Enter = skip, `q` = stop asking). Answers are saved and used the next time.
Turn it off with `--no-teach` (`-NoTeach` on Windows).

### What it needs you to teach

The run prints the unknown questions at the end:

```
Questions it did not know, so it stopped rather than guess:

  How many years of experience do you have in Rest Assured?
  Are you open for both development and support activities?

Teach it these with:
  ...
```

Missed the window? Today's blockers, and only the ones still unanswered:

```bash
.venv/bin/python tools/today.py        # today's applications + open questions
.venv/bin/python tools/today.py --all  # ranked by how often they blocked you
```

```powershell
.venv\Scripts\python.exe tools\today.py
.venv\Scripts\python.exe tools\today.py --all
```

### Teach one answer

`.ps1` files are Windows-only; on macOS use `answers.sh`. Copy the **exact
question text** either way.

```bash
bash answers.sh --skill "Rest Assured=No experience"
bash answers.sh --learn "Are you open for both development and support activities?=Yes"
```

```powershell
.\answers.ps1 -Skill 'Rest Assured=No experience'
.\answers.ps1 -Learn "Are you open for both development and support activities?=Yes"
```

| Kind | When | Windows flag | macOS flag |
| --- | --- | --- | --- |
| Skill | "How many years in *X*?" | `-Skill` | `--skill` |
| Learn | Yes/No, URLs, anything else | `-Learn` | `--learn` |

Full flag map:

| Windows | macOS |
| --- | --- |
| `.\answers.ps1` | `bash answers.sh` |
| `.\answers.ps1 -Fill` | `bash answers.sh --fill` |
| `.\answers.ps1 -Set 'notice_period=2 Months'` | `bash answers.sh --set "notice_period=2 Months"` |
| `.\answers.ps1 -Ask 'Relocate to Pune?'` | `bash answers.sh --ask "Relocate to Pune?"` |
| `.\answers.ps1 -Learn 'Q=A'` | `bash answers.sh --learn "Q=A"` |
| `.\answers.ps1 -Skill 'java=1 year'` | `bash answers.sh --skill "java=1 year"` |
| `.\answers.ps1 -ForgetSkill 'react'` | `bash answers.sh --forget-skill "react"` |
| `.\answers.ps1 -AbsorbSeed` | `bash answers.sh --absorb-seed` |

Typical loop: **apply → read the unknown list → teach → apply again.** It
never guesses — a wrong CTC or fake skill is worse than skipping that job.

### Staying updated (no conflicts, ever)

The question bank ships with the repo; your answers live in the git-ignored
`answers.json`. When this repo adds new questions and you `git pull`, git
never touches your answers because it does not know about the file.

After a pull, fold in what is new:

```bash
bash answers.sh --absorb-seed      # (Windows: .\answers.ps1 -AbsorbSeed)
```

It adds only new questions, new phrasings and new facts (blank, ready for
`--fill`). Every answer you gave is left untouched.

### Scheduling

Not used in the default workflow — you run apply by hand. If you want a timer:

```bash
bash schedule_mac.sh               # macOS launchd agent
bash schedule_mac.sh --remove
```

```powershell
powershell -ExecutionPolicy Bypass -File .\schedule_task.ps1 -Time 09:00,15:00 -WithApply
powershell -ExecutionPolicy Bypass -File .\schedule_task.ps1 -Remove
```

A visible Chromium window still appears during scheduled runs.

---

## Sync between your own machines (optional, off by default)

By default the bot is fully local: nothing is ever fetched or pushed, so
`git pull` can never conflict with your answers. To have `answers.json`
follow you between machines you control, host the repo in your **own private**
remote (fork it or push it privately — do not use a public URL) and set in
`config.json`:

```json
"sync": { "enabled": true }
```

When enabled, only `answers.json` is committed and pushed (config, logs and
browser state never leave the machine). Both machines edit `answers.json`
between syncs, so pulls **combine** the banks instead of stopping on a
conflict: new questions and skills from either side are kept, and a field
edited on both sides keeps this machine's value. A custom git merge driver
(`.gitattributes`, registered automatically by `install.sh`) does this even
for a hand-run `git pull`.

Second machine:

```bash
git clone <your-private-repo-url>
cd profile-refresher
bash install.sh          # or .\install.ps1 on Windows
bash login.sh            # cookies are per machine
bash apply.sh --apply
```

Skip one push: `bash apply.sh --apply --no-sync`.

Shared: `answers.json` (facts, skills, learned questions) and, if you changed
them, `config.json` filters. **Never shared:** `browser-profile/` (login),
`logs/`, `state.json`.

---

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
updates every question that uses it. Matching is fuzzy, so a rewording still
lands on the right fact.

Two rules make this safe:

- **Nothing is invented.** A question that does not match, or that matches a
  fact you left empty, is never answered with a guess. It stops and asks you.
- **New questions are learned once.** Taught answers are reused verbatim. It
  does not learn by itself while running, on purpose.

### One question per technology

"How many years of experience do you have in Playwright?" is answered only
from the skills list, never from your total experience. Version suffixes
match ("Spring Boot 3" resolves from `spring boot`), but never the other way
round ("Spring Cloud Gateway" is not answered from `spring`). Keep the list
equal to what your resume claims, and drop what it does not:

```bash
bash answers.sh --skill "java=1 year 2 months"
bash answers.sh --forget-skill "react"
```

To fill the list from a resume rather than memory:

```bash
.venv/bin/python tools/read_resume.py "YourResume.pdf"   # prints text, no network
```

Resumes are git-ignored (`*.pdf`, `*.docx`).

### Choice questions and experience bands

Some questions arrive as radio buttons, chips or multi-select checkboxes.
You still store plain text and it is matched against the options on screen;
for multi-select, separate values with commas
(`--set "known_frameworks=Java, Spring Boot"`).

Skill bands ("Fresher / Less than 1 year / 1-2 years / 2-4 years / 4+ years")
are picked by arithmetic: `1 year 2 months` selects "1-2 years", the narrowest
band containing the figure.

`--ask` checks a phrasing without applying to anything:

```bash
bash answers.sh --ask "Are you willing to relocate to Bengaluru?"
```

```
Question: Are you willing to relocate to Bengaluru?
Outcome:  matched willing_to_relocate (1.00)
Answer:   Yes, for the right role
```

---

## Reading the job list (read-only probes)

```bash
.venv/bin/python probe_jobs.py    # reads all four tabs, saves a snapshot to logs/debug/
```

```powershell
.\probe.ps1                       # same thing on Windows
```

It clicks nothing but tab headers and submits nothing. If a tab reads fewer
jobs than its own label shows, raise `scrolls` in `config.json`.

---

## Did it work?

```bash
.venv/bin/python status.py
```

```powershell
.venv\Scripts\python.exe status.py
```

It prints whether you are signed in, the last refresh outcome, and the tail
of the log. The real proof is on the portal: the profile's last-updated date
should read today, and the headline will have gained or lost a single
trailing period.

Underneath, three files hold the detail:

- `logs/refresh.log` — every run, rotated at 1 MB
- `state.json` — the last outcome per site
- `logs/debug/` — screenshot and HTML saved automatically whenever something
  does not match

Outcomes you may see:

| Outcome | Meaning |
| --- | --- |
| `updated` | Edited and confirmed on the reloaded profile |
| `saved-unverified` | Save was clicked but the new text could not be read back — usually stale display text, not a failed save; the next run reading the new value proves it saved |
| `session-expired` | Re-run `bash login.sh` / `.\login.ps1` |
| `selector-miss` | The page markup changed; see below |

## Fixing selectors

When a portal redesigns its profile page, ask the tool what is on the page now:

```bash
.venv/bin/python run_refresh.py --site naukri --headed --discover --dry-run
```

It logs every text input, textarea and editable element with its `id`, `name`,
`class` and current value, and drops a screenshot plus full HTML into
`logs/debug/`. Put the correct selector at the top of the matching list in
`config.json` — each field takes a list and they are tried in order, so the
old ones can stay underneath as fallbacks.

---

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

With the venv installed, the full end-to-end suites drive a local mock that
mimics Naukri's markup:

```bash
.venv/bin/python tests/e2e_mock.py    # the real refresh flow against a mock profile page
.venv/bin/python tests/e2e_apply.py   # the whole apply flow, including "stops rather than guess"
.venv/bin/python tests/e2e_probe.py   # the job reader against a mock listing
```

```powershell
.venv\Scripts\python.exe selftest.py
.venv\Scripts\python.exe tests\e2e_mock.py
.venv\Scripts\python.exe tests\e2e_apply.py
.venv\Scripts\python.exe tests\e2e_probe.py
```

The tests use their own answer bank and their own browser profile; your real
files are untouched, and nothing is sent anywhere.

---

## Where things live

```
profile-refresher/
│
├── config.json           your filters + selectors (git-ignored, auto-created
│                         from config.example.json on first run)
├── answers.json          your answers (git-ignored, auto-created from
│                         answers.seed.json on first run)
│
├── run_refresh.py        the profile-refresh run
├── apply_jobs.py         the apply loop
├── answer_bank.py        view/edit/learn answers
├── login_setup.py        one-time sign-in helper
├── status.py             "did it work?"
├── selftest.py           install check
├── install.sh / .ps1     creates .venv + downloads Chromium
├── schedule_mac.sh       macOS launchd agent
├── schedule_task.ps1     Windows Task Scheduler entry
│
├── refresher/            the library: browser, jobs, match, applier,
│                         answers, sync, report
├── tools/                small probes for debugging selectors and pages
├── tests/                end-to-end suites against local mock pages
│
└── created at runtime, gitignored
    ├── .venv/            Python packages
    ├── browsers/         Chromium, about 300 MB
    ├── browser-profile/  this machine's Naukri cookies
    ├── logs/             apply history, last-run notes, debug screenshots
    └── state.json        last profile-refresh outcome
```

## Configuration

`config.json` (auto-created from `config.example.json`):

- `sites.<name>.enabled` — turn a portal off without deleting it
- `sites.<name>.visit_only` — load the profile while signed in, skip editing
- `sites.naukri.apply.match` — `title_keywords`, `title_excludes`, experience
  range, `locations` (or `any_location: true`)
- `sites.naukri.apply.per_tab_cap` — most applications per tab in one run;
  `0` means no ceiling beyond the daily cap
- `sites.naukri.apply.daily_cap` — the real ceiling: total applications today
  across every tab and every run, enforced from the audit log
- `browser.jitter_minutes` — random delay for scheduled runs
- `browser.timeout_ms` — per-action Playwright timeout

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| macOS blocks Chromium | System Settings → Privacy & Security → Open Anyway |
| PowerShell "running scripts is disabled" | run with `powershell -ExecutionPolicy Bypass -File .\script.ps1` |
| `bash: answers.sh: command not found` | you are outside the repo folder, or forgot `bash` in front |
| `session-expired` | sign in again: `bash login.sh` / `.\login.ps1` |
| `selector-miss` | re-run with `--discover --dry-run`, update selectors in `config.json` |
| A tab reads fewer jobs than its label | raise `scrolls` in `config.json` |
| Applying to the same job twice | does not happen — jobs are fingerprinted by title + company as well as id |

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