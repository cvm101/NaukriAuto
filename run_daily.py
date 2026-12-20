r"""One scheduled run: refresh the profiles, apply to jobs, write the report.

This is what Windows launches morning and afternoon. It does the two things that
never need a decision - nudging the profile update date, and applying to jobs
whose questions are already answered - and then writes down the one thing that
does: the questions it refused to guess at.

    .venv\Scripts\python.exe run_daily.py --scheduled     # what the task runs
    .venv\Scripts\python.exe run_daily.py --dry-run       # nothing submitted

The report goes to logs\last-run.txt, and the full output of each stage to
logs\daily\<when>.log, so a run that went wrong at 9am can still be read at six.
"""

from __future__ import annotations

import argparse
import random
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from refresher import report, sync, util

ROOT = Path(__file__).resolve().parent
# On macOS/Linux the interpreter is bin/python; on Windows Scripts/python.exe.
# Pick whichever exists so the same file works on both.
_win = ROOT / ".venv" / "Scripts" / "python.exe"
_unix = ROOT / ".venv" / "bin" / "python"
PYTHON = _win if _win.exists() else _unix
REPORT_PATH = util.LOG_DIR / "last-run.txt"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scheduled", action="store_true",
                        help="add the configured random delay before starting")
    parser.add_argument("--dry-run", action="store_true",
                        help="go through the motions, submit nothing")
    parser.add_argument("--limit", type=int, default=0,
                        help="most applications this run (default: daily cap)")
    parser.add_argument("--no-refresh", action="store_true",
                        help="skip the profile date nudge")
    parser.add_argument("--no-apply", action="store_true",
                        help="skip applying")
    parser.add_argument("--no-sync", action="store_true",
                        help="skip the git push after the run")
    return parser.parse_args()


def stage(name: str, command: list[str], log, logger,
          timeout: int = 0) -> int:
    """Run one stage, tee its output to the log file, return its exit code.

    ``timeout`` is in seconds; 0 means use the hard ceiling below (20 min for
    profile refresh, 75 min for applying).  A timeout kills the subprocess
    cleanly and records exit code 124 (same convention as GNU timeout(1)).
    Without this the run can freeze forever when Playwright opens a browser
    that hits a CAPTCHA or login wall with nobody watching.
    """
    _DEFAULT_TIMEOUT = 20 * 60    # 20 min — plenty for a profile touch
    limit = timeout or _DEFAULT_TIMEOUT

    logger.info("--- %s (timeout %d min)", name, limit // 60)
    log.write(f"\n{'=' * 70}\n{name}\n{'=' * 70}\n")
    log.flush()

    started = time.time()
    try:
        result = subprocess.run(command, cwd=str(ROOT), capture_output=True,
                                text=True, encoding="utf-8", errors="replace",
                                timeout=limit)
        log.write(result.stdout or "")
        log.write(result.stderr or "")
        log.flush()
        exit_code = result.returncode
    except subprocess.TimeoutExpired as exc:
        took = int(time.time() - started)
        msg = (f"\n[run_daily] {name} timed out after {took}s "
               f"(limit {limit}s) — killed.\n")
        log.write((exc.stdout or b"").decode("utf-8", errors="replace"))
        log.write(msg)
        log.flush()
        logger.error("%s timed out after %ds; process killed.", name, took)
        exit_code = 124   # standard timeout exit code

    took = int(time.time() - started)
    logger.info("%s finished in %ds with exit code %d", name, took, exit_code)
    return exit_code


def main() -> int:
    args = parse_args()
    config = util.load_config()
    logger = util.setup_logging(verbose=False)

    if args.scheduled:
        # Spread the runs out so they do not land on the same second daily.
        jitter = int(config["browser"].get("jitter_minutes", 0))
        if jitter:
            delay = random.randint(0, jitter * 60)
            logger.info("scheduled run: waiting %d min %d s", delay // 60,
                        delay % 60)
            time.sleep(delay)

    if not args.dry_run and not args.no_sync:
        sync.pull_learning(logger)

    if not util.has_signed_in():
        # Nothing can be done without a session, and it needs you at a keyboard.
        message = f"No saved sign-in. Run {util.login_command()} - nothing ran."
        logger.error(message)
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(f"{datetime.now():%Y-%m-%d %H:%M}\n\n{message}\n",
                               encoding="utf-8")
        return 2

    when = datetime.now()
    log_dir = util.LOG_DIR / "daily"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"{when:%Y%m%d-%H%M}.log"

    codes: dict[str, int] = {}
    with log_path.open("w", encoding="utf-8") as log:
        log.write(f"run started {when:%Y-%m-%d %H:%M:%S}\n")

        # Both stages run headed on purpose. Naukri serves a headless browser
        # almost nothing: the job list came back with zero cards, and the
        # profile's own edit control could not be found at all, while the same
        # run headed found both.
        if not args.no_refresh:
            command = [str(PYTHON), "run_refresh.py", "--headed"]
            if args.dry_run:
                command.append("--dry-run")
            codes["profile refresh"] = stage("profile refresh", command, log,
                                             logger, timeout=20 * 60)

        if not args.no_apply:
            command = [str(PYTHON), "apply_jobs.py"]
            if not args.dry_run:
                command.append("--apply")
            # Daily runner already pulls/pushes; skip a second commit mid-run.
            command.append("--no-sync")
            # Split the day's allowance between the two runs, so the morning
            # cannot spend all of it and leave the afternoon nothing to do.
            limit = args.limit or int(
                config["sites"]["naukri"].get("apply", {}).get("per_run_cap", 0))
            if limit:
                command += ["--limit", str(limit)]
            codes["applying"] = stage("applying", command, log, logger,
                                      timeout=75 * 60)

    summary = report.summarise()
    header = (f"{when:%Y-%m-%d %H:%M} run\n"
              + "  ".join(f"{name}: "
                         + ("ok" if code == 0 else f"exit {code}")
                         for name, code in codes.items()))
    text = f"{header}\n\n{summary}\n\nFull output: {log_path}\n"

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(text, encoding="utf-8")
    print()
    print(text)

    if not args.dry_run and not args.no_sync:
        sync.push_learning(logger, reason="daily")

    return 0 if all(code == 0 for code in codes.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
