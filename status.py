"""Show whether the last run worked, and when the next one is due.

Run:  .venv\\Scripts\\python.exe status.py
"""

from __future__ import annotations

import subprocess
import sys
from datetime import datetime

from refresher import util

TASK_NAME = "ProfileRefresher"

MEANING = {
    "updated": "edited and confirmed on the reloaded profile",
    "visited": "signed-in visit recorded (visit_only mode)",
    "dry-run": "dry run only, nothing was saved",
    "saved-unverified": "save was clicked but the new text could not be read back",
    "session-expired": "signed out, re-run login_setup.py",
    "selector-miss": "page markup changed, re-run with --discover",
    "unreachable": "the profile page would not load, check profile_url in config.json",
    "error": "unexpected failure, see the log",
}

GOOD = {"updated", "visited", "dry-run"}


def show_sessions() -> None:
    print("Sign-in")
    if not util.has_signed_in():
        print(f"  not signed in yet - run {util.login_command()}")
        return
    recorded = util.SIGNIN_MARKER.read_text(encoding="utf-8").splitlines()
    when, labels = recorded[0], ", ".join(recorded[1:]) or "unknown"
    print(f"  signed in {when} ({labels})")


def show_runs() -> bool:
    state = util.read_state()
    print("\nLast run per site")
    if not state:
        print("  no run recorded yet")
        return True

    all_good = True
    for site, entry in state.items():
        outcome = entry.get("outcome", "?")
        note = MEANING.get(outcome, "")
        flag = "ok " if outcome in GOOD else "!! "
        if outcome not in GOOD:
            all_good = False
        print(f"  {flag}{site:<12} {entry.get('last_run', '?')}  {outcome}")
        if note:
            print(f"     {note}")
        detail = (entry.get("detail") or "").strip()
        if detail and outcome in GOOD:
            print(f"     {detail}")
    return all_good


def show_log(lines: int = 12) -> None:
    log = util.LOG_DIR / "refresh.log"
    print(f"\nLast {lines} log lines")
    if not log.exists():
        print("  no log yet")
        return
    tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
    for line in tail:
        print(f"  {line}")


def show_debug() -> None:
    if not util.DEBUG_DIR.exists():
        return
    shots = sorted(util.DEBUG_DIR.glob("*.png"))
    if not shots:
        return
    newest = shots[-1]
    stamp = datetime.fromtimestamp(newest.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    print(f"\nDebug artifacts: {len(shots)} in {util.DEBUG_DIR}")
    print(f"  newest {newest.name} ({stamp})")


def show_schedule() -> None:
    print("\nSchedule")
    try:
        done = subprocess.run(
            ["schtasks", "/query", "/tn", TASK_NAME, "/fo", "LIST", "/v"],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except Exception as exc:
        print(f"  could not query Task Scheduler ({exc!r})")
        return

    if done.returncode != 0:
        print(f"  task '{TASK_NAME}' is not registered - run schedule_task.ps1")
        return

    wanted = ("Next Run Time", "Last Run Time", "Last Result", "Status")
    for line in done.stdout.splitlines():
        label, _, value = line.partition(":")
        if label.strip() in wanted:
            print(f"  {label.strip():<15} {value.strip()}")


def main() -> int:
    print("\nProfile Refresher status")
    print("=" * 40)
    show_sessions()
    all_good = show_runs()
    show_debug()
    show_schedule()
    show_log()
    print()
    if not all_good:
        print("Something needs attention - see the flagged site above.\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
