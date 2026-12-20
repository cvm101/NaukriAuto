"""Push the answer bank so another machine can keep learning.

Syncing is opt-in. config.json decides: ``"sync": {"enabled": false}``
turns every fetch, commit and push off — the default shipped in the public
template — while a config without a ``sync`` key keeps the original
cross-machine behaviour.

The remote is the memory between devices. Browser cookies, run logs and
config.json stay local — only answers.json ever leaves this machine.

Both machines edit answers.json between syncs. A textual rebase stops on that
file every time, so pulls combine it instead: new questions and skills from
either side are kept, and a field edited on both sides keeps this machine's
value.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# How the bot answers. Apply history and debug dumps stay on this machine.
# Only the answer bank syncs: config.json holds personal filters and is
# git-ignored in this template, so it never leaves the machine even when
# sync is opted into.
SYNC_PATHS = [
    "answers.json",
]

# Lists of names, not ordered settings. Both machines' additions stay.
_STRING_LIST_KEYS = {"home_cities", "role_titles"}
_MISSING = object()


def _exec(args: list[str], root: Path) -> subprocess.CompletedProcess | None:
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX"):
        env.pop(key, None)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("GIT_MERGE_AUTOEDIT", "no")
    # Rebase --continue asks an editor to confirm the message. Never block.
    env.setdefault(
        "GIT_EDITOR",
        f'"{Path(sys.executable).as_posix()}" -c "import sys; raise SystemExit(0)"',
    )
    try:
        return subprocess.run(
            ["git"] + args,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
    except FileNotFoundError:
        return None


def _run(args: list[str], root: Path | None = None) -> tuple[int, str]:
    result = _exec(args, root or ROOT)
    if result is None:
        return 127, "git is not installed"
    return result.returncode, (result.stdout + result.stderr).strip()


def _out(args: list[str], root: Path | None = None) -> tuple[int, str]:
    result = _exec(args, root or ROOT)
    if result is None:
        return 127, ""
    return result.returncode, result.stdout


def _logger(logger: logging.Logger | None) -> logging.Logger:
    return logger or logging.getLogger("refresher.sync")


def _git_path(root: Path, name: str) -> Path | None:
    code, out = _out(["rev-parse", "--git-path", name], root)
    if code != 0 or not out.strip():
        return None
    path = Path(out.strip())
    if not path.is_absolute():
        path = root / path
    return path


def rebase_in_progress(root: Path | None = None) -> bool:
    """True only for a real rebase, not a leftover autostash marker."""
    root = root or ROOT
    for name in ("rebase-merge", "rebase-apply"):
        path = _git_path(root, name)
        if path and path.is_dir() and (path / "head-name").exists():
            return True
    return False


def _merging(root: Path) -> bool:
    return _run(["rev-parse", "-q", "--verify", "MERGE_HEAD"], root)[0] == 0


def _unmerged(root: Path) -> list[str]:
    code, out = _out(["diff", "--name-only", "--diff-filter=U"], root)
    if code != 0:
        return []
    return [line.strip().strip('"') for line in out.splitlines() if line.strip()]


def _show(root: Path, spec: str) -> str | None:
    code, out = _out(["show", spec], root)
    if code != 0:
        return None
    return out


def _stage(root: Path, number: int, path: str) -> str | None:
    return _show(root, f":{number}:{path}")


def has_remote(root: Path | None = None) -> bool:
    code, remotes = _run(["remote"], root)
    return code == 0 and bool(remotes.strip())


def _parse_obj(text: str | None) -> dict | None:
    if text is None or not str(text).strip():
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    return data


def _pick(base, ours, theirs, base_has: bool) -> tuple[object, bool]:
    """Return (value, clashed). A clash keeps this machine's value."""
    if ours == theirs:
        return copy.deepcopy(ours), False
    if base_has and ours == base:
        return copy.deepcopy(theirs), False
    if base_has and theirs == base:
        return copy.deepcopy(ours), False
    return copy.deepcopy(ours), True


def _union_strings(*groups: list | None) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for group in groups:
        for item in group or []:
            if isinstance(item, str) and item not in seen:
                seen.add(item)
                merged.append(item)
    return merged


def _index_questions(items) -> tuple[list[str], dict]:
    order: list[str] = []
    by_id: dict = {}
    for item in items or []:
        if isinstance(item, dict) and item.get("id"):
            key = str(item["id"])
            if key not in by_id:
                order.append(key)
            by_id[key] = item
    return order, by_id


def _merge_question(base, ours, theirs, clashes: list[str], path: str) -> dict:
    base = base if isinstance(base, dict) else {}
    ours = ours if isinstance(ours, dict) else {}
    theirs = theirs if isinstance(theirs, dict) else {}
    merged: dict = {}
    for key in list(dict.fromkeys(list(ours) + list(theirs))):
        if key == "match":
            merged["match"] = _union_strings(
                ours.get("match") if isinstance(ours.get("match"), list) else [],
                theirs.get("match") if isinstance(theirs.get("match"), list) else [],
            )
            continue
        if key == "learned":
            merged["learned"] = bool(ours.get("learned") or theirs.get("learned"))
            continue
        o_has, t_has = key in ours, key in theirs
        if o_has and t_has:
            value, clashed = _pick(base.get(key), ours[key], theirs[key], key in base)
            if clashed:
                clashes.append(f"{path}.{key}")
            merged[key] = value
        elif o_has:
            merged[key] = copy.deepcopy(ours[key])
        else:
            merged[key] = copy.deepcopy(theirs[key])
    return merged


def _merge_questions(base, ours, theirs, clashes: list[str], path: str) -> list:
    b_order, base_by = _index_questions(base)
    o_order, ours_by = _index_questions(ours)
    t_order, theirs_by = _index_questions(theirs)
    del b_order
    order: list[str] = []
    seen: set[str] = set()
    for key in o_order + t_order:
        if key not in seen:
            seen.add(key)
            order.append(key)
    merged = []
    for key in order:
        if key in ours_by and key in theirs_by:
            merged.append(_merge_question(
                base_by.get(key), ours_by[key], theirs_by[key], clashes, f"{path}.{key}"))
        elif key in ours_by:
            merged.append(copy.deepcopy(ours_by[key]))
        else:
            merged.append(copy.deepcopy(theirs_by[key]))
    return merged


def _merge_value(base, ours, theirs, clashes: list[str], path: str):
    if isinstance(ours, dict) and isinstance(theirs, dict):
        return _merge_dict(base if isinstance(base, dict) else {}, ours, theirs, clashes, path)
    if isinstance(ours, list) and isinstance(theirs, list):
        items = list(ours) + list(theirs)
        if items and all(isinstance(item, dict) and item.get("id") for item in items):
            return _merge_questions(
                base if isinstance(base, list) else [], ours, theirs, clashes, path)
    base_has = base is not _MISSING
    value, clashed = _pick(base, ours, theirs, base_has)
    if clashed:
        clashes.append(path)
    return value


def _merge_dict(base: dict, ours: dict, theirs: dict,
                clashes: list[str], path: str) -> dict:
    merged: dict = {}
    for key in list(dict.fromkeys(list(ours) + list(theirs))):
        child = f"{path}.{key}" if path else str(key)
        o_has, t_has = key in ours, key in theirs
        ancestor = base[key] if key in base else _MISSING
        if key == "questions" and (o_has or t_has):
            merged[key] = _merge_questions(
                ancestor if isinstance(ancestor, list) else [],
                ours.get(key) if isinstance(ours.get(key), list) else [],
                theirs.get(key) if isinstance(theirs.get(key), list) else [],
                clashes, child)
            continue
        if key in _STRING_LIST_KEYS and (o_has or t_has):
            merged[key] = _union_strings(
                ours.get(key) if isinstance(ours.get(key), list) else [],
                theirs.get(key) if isinstance(theirs.get(key), list) else [],
            )
            continue
        if o_has and t_has:
            merged[key] = _merge_value(ancestor, ours[key], theirs[key], clashes, child)
        elif o_has:
            merged[key] = copy.deepcopy(ours[key])
        else:
            merged[key] = copy.deepcopy(theirs[key])
    return merged


def merge_documents(base: dict | None, ours: dict | None,
                    theirs: dict | None) -> tuple[dict, list[str]]:
    """Union of two answer banks. `ours` wins when one field changed on both."""
    clashes: list[str] = []
    merged = _merge_dict(
        base if isinstance(base, dict) else {},
        ours if isinstance(ours, dict) else {},
        theirs if isinstance(theirs, dict) else {},
        clashes, "")
    return merged, clashes


def combine_text(base_text: str | None, ours_text: str | None,
                 theirs_text: str | None) -> tuple[str | None, list[str]]:
    """Render the combined JSON, or (None, []) when our side is not JSON."""
    ours = _parse_obj(ours_text)
    if ours is None:
        return None, []
    theirs = _parse_obj(theirs_text)
    if theirs is None:
        return json.dumps(ours, indent=2, ensure_ascii=False), []
    base = _parse_obj(base_text)
    if base is None:
        base = {}
    merged, clashes = merge_documents(base, ours, theirs)
    return json.dumps(merged, indent=2, ensure_ascii=False), clashes


def _snapshot(root: Path) -> dict[str, str | None]:
    found: dict[str, str | None] = {}
    for path in SYNC_PATHS:
        file = root / path
        found[path] = file.read_text(encoding="utf-8") if file.exists() else None
    return found


def _restore(root: Path, snapshots: dict[str, str | None]) -> None:
    for path, text in snapshots.items():
        dest = root / path
        if text is None:
            if dest.exists():
                dest.unlink()
        else:
            dest.write_text(text, encoding="utf-8")


def _park_sync_files(root: Path) -> None:
    """Put tracked sync files back to HEAD so merge can update them.

    The caller's snapshot still holds uncommitted learning.
    """
    for path in SYNC_PATHS:
        dest = root / path
        code, tracked = _out(["ls-files", "--", path], root)
        if code != 0:
            continue
        if not tracked.strip():
            if dest.exists():
                dest.unlink()
            continue
        if _run(["diff", "--quiet", "HEAD", "--", path], root)[0] != 0:
            _run(["checkout", "HEAD", "--", path], root)


def _write_combined(root: Path, path: str, base_text: str | None,
                    ours_text: str | None, theirs_text: str | None,
                    log: logging.Logger) -> bool:
    rendered, clashes = combine_text(base_text, ours_text, theirs_text)
    dest = root / path
    if rendered is None:
        log.warning("git sync: left %s unchanged; this copy is not valid JSON.", path)
        if ours_text is not None:
            dest.write_text(ours_text, encoding="utf-8")
        return False
    current = dest.read_text(encoding="utf-8") if dest.exists() else None
    try:
        same = current is not None and json.loads(current) == json.loads(rendered)
    except json.JSONDecodeError:
        same = False
    if not same:
        dest.write_text(rendered, encoding="utf-8")
        log.info("git sync: combined %s from both machines.", path)
    if clashes:
        shown = ", ".join(clashes[:5])
        more = "" if len(clashes) <= 5 else f" (+{len(clashes) - 5} more)"
        log.info("git sync: %s kept this machine's value for %s%s.", path, shown, more)
    return True


def _combine_snapshots(root: Path, snapshots: dict[str, str | None],
                       base_sha: str, remote_sha: str, log: logging.Logger) -> None:
    for path in SYNC_PATHS:
        _write_combined(
            root, path,
            _show(root, f"{base_sha}:{path}"),
            snapshots.get(path),
            _show(root, f"{remote_sha}:{path}"),
            log)


def _commit_merge(root: Path, log: logging.Logger, reason: str | None) -> bool:
    if not _merging(root):
        return True
    for path in SYNC_PATHS:
        if (root / path).exists():
            _run(["add", "-f", path], root)
    if _unmerged(root):
        log.warning("git sync: merge still has conflicts: %s", ", ".join(_unmerged(root)))
        return False
    when = datetime.now().strftime("%Y-%m-%d %H:%M")
    label = reason or "merge answers"
    code, out = _run(["commit", "--allow-empty", "-m", f"sync: {label} {when}"], root)
    if code != 0:
        log.warning("git sync: merge commit failed: %s", out)
        return False
    log.info("git sync: merged remote answers.")
    return True


def _finish_open_merge(root: Path, log: logging.Logger, reason: str | None) -> bool:
    """Resolve an answers.json conflict left by a pull that already started."""
    other = [path for path in _unmerged(root) if path not in SYNC_PATHS]
    if other:
        log.warning("git sync: merge is in progress and %s still conflicts.",
                    ", ".join(other))
        return False
    for path in SYNC_PATHS:
        base = _stage(root, 1, path)
        ours = _stage(root, 2, path)
        theirs = _stage(root, 3, path)
        if ours is None and theirs is None and base is None:
            continue
        if not _write_combined(root, path, base, ours, theirs, log):
            return False
        _run(["add", "-f", path], root)
    return _commit_merge(root, log, reason)


def _continue_rebase(root: Path, log: logging.Logger) -> bool:
    """Finish a rebase whose only conflicts are the answer bank."""
    for _ in range(50):
        if not rebase_in_progress(root):
            log.info("git sync: pulled.")
            return True
        other = [path for path in _unmerged(root) if path not in SYNC_PATHS]
        if other:
            log.warning(
                "git sync: rebase is in progress and %s still conflicts.",
                ", ".join(other))
            return False
        for path in _unmerged(root):
            # Stage 2 is the branch we are replaying onto. Stage 3 is the
            # local commit, and that one wins a same-field clash.
            if not _write_combined(
                root, path,
                _stage(root, 1, path),
                _stage(root, 3, path),
                _stage(root, 2, path),
                log):
                return False
            _run(["add", "-f", path], root)
        code, out = _run(["rebase", "--continue"], root)
        if code != 0 and "git rebase --skip" in out:
            code, out = _run(["rebase", "--skip"], root)
        if code != 0 and rebase_in_progress(root) and not _unmerged(root):
            log.warning("git sync: rebase could not continue: %s", out)
            return False
        if code != 0 and not rebase_in_progress(root):
            log.warning("git sync: rebase failed: %s", out)
            return False
    log.warning("git sync: rebase did not finish.")
    return False


def _clear_incomplete_rebase(root: Path, log: logging.Logger) -> bool:
    if rebase_in_progress(root):
        return _continue_rebase(root, log)
    leftover = _git_path(root, "rebase-merge")
    if leftover and leftover.is_dir():
        code, out = _run(["rebase", "--quit"], root)
        if code != 0:
            log.warning("git sync: could not clear a stuck rebase: %s", out)
            return False
        log.info("git sync: cleared a stuck rebase left by an earlier conflict.")
    return True


def ensure_merge_driver(root: Path | None = None) -> bool:
    """Point this clone's git at the answer-bank merge driver.

    The command cannot be committed (git would ignore it), so every sync and
    install registers it locally. A hand-run git pull then combines the file
    the same way.
    """
    root = root or ROOT
    driver = ROOT / "refresher" / "merge_driver.py"
    if not driver.exists():
        return False
    command = f'"{Path(sys.executable).as_posix()}" "{driver.as_posix()}" %O %A %B'
    code, current = _out(["config", "--local", "--get", "merge.answers-json.driver"], root)
    if code != 0 or current.strip() != command:
        code, out = _run(["config", "--local", "merge.answers-json.driver", command], root)
        if code != 0:
            logging.getLogger("refresher.sync").warning(
                "git sync: could not install the merge driver: %s", out)
            return False
    code, _ = _run(["config", "--local", "merge.answers-json.name",
                    "Combine answer banks from both machines"], root)
    return code == 0


def sync_enabled(root: Path | None = None) -> bool:
    """Read the sync gate from config.json.

    ``sync.enabled: false`` disables every git operation. A config with no
    ``sync`` section — the private setup's — leaves sync on, and a config
    that cannot be read does too, so tests and bare repos behave exactly as
    before. One deliberate exception: a fresh clone of the public template
    has no config.json yet but does have the example next door, and the
    example ships with sync off — so stay off until the first run creates a
    real config.
    """
    root = root or ROOT
    if not (root / "config.json").exists():
        # Bare checkout (tests, bare repos): nothing to gate on, sync on.
        # Template checkout (example present, first run not done yet): the
        # example's default is off, so stay off.
        return not (root / "config.example.json").exists()
    try:
        from refresher.util import load_config

        config = load_config(root / "config.json")
    except Exception:
        return True
    section = (config or {}).get("sync")
    if not isinstance(section, dict):
        return True
    enabled = section.get("enabled")
    return True if enabled is None else bool(enabled)


def pull_learning(logger: logging.Logger | None = None, *,
                  root: Path | None = None,
                  reason: str | None = None) -> bool:
    """Bring the other machine's answers in without a conflict stop."""
    log = _logger(logger)
    root = root or ROOT
    if not sync_enabled(root):
        log.info("git sync: disabled by config.json, skipping pull.")
        return True
    if not has_remote(root):
        log.info("git sync: no remote configured, skipping pull.")
        return True
    was_rebasing = rebase_in_progress(root)
    if not _clear_incomplete_rebase(root, log):
        return False
    if was_rebasing:
        return True
    if _merging(root):
        return _finish_open_merge(root, log, reason)

    ensure_merge_driver(root)
    code, out = _run(["fetch"], root)
    if code != 0:
        log.warning("git sync: fetch failed: %s", out)
        return False

    code, upstream = _out(["rev-parse", "@{u}"], root)
    if code != 0:
        log.warning("git sync: no upstream branch, skipping pull.")
        return False
    upstream = upstream.strip()
    code, head = _out(["rev-parse", "HEAD"], root)
    if code != 0:
        log.warning("git sync: pull failed: %s", head)
        return False
    head = head.strip()
    code, base = _out(["merge-base", "HEAD", upstream], root)
    if code != 0:
        log.warning("git sync: pull failed: %s", base)
        return False
    base = base.strip()
    if base == upstream:
        log.info("git sync: already up to date.")
        return True

    snapshots = _snapshot(root)
    _park_sync_files(root)

    if base == head:
        code, out = _run(["merge", "--ff-only", upstream], root)
        if code != 0:
            _restore(root, snapshots)
            log.warning("git sync: pull failed: %s", out)
            return False
        _combine_snapshots(root, snapshots, base, upstream, log)
        log.info("git sync: pulled.")
        return True

    code, out = _run(["merge", "--no-commit", upstream], root)
    unmerged = _unmerged(root)
    if code != 0 and not _merging(root) and not unmerged:
        _restore(root, snapshots)
        log.warning("git sync: pull failed: %s", out)
        return False
    other = [path for path in unmerged if path not in SYNC_PATHS]
    if other:
        if _merging(root):
            _run(["merge", "--abort"], root)
        _restore(root, snapshots)
        log.warning("git sync: pull conflict in %s.", ", ".join(other))
        return False

    _combine_snapshots(root, snapshots, base, upstream, log)
    for path in SYNC_PATHS:
        if (root / path).exists():
            _run(["add", "-f", path], root)
    if not _commit_merge(root, log, reason):
        return False
    log.info("git sync: pulled.")
    return True


def push_learning(logger: logging.Logger | None = None,
                  reason: str = "run") -> None:
    """Pull, commit tracked learning files, pull again, then push.

    Never fails the caller. A rejected push is almost always a missed pull,
    so this always integrates the remote first.
    """
    log = _logger(logger)
    if not sync_enabled():
        log.info("git sync: disabled by config.json, skipping push.")
        return
    if not has_remote():
        log.info("git sync: no remote configured, skipping push.")
        return

    if not pull_learning(log, reason=reason):
        log.warning("git sync: skipping push until pull succeeds.")
        return

    existing = [path for path in SYNC_PATHS if (ROOT / path).exists()]
    if not existing:
        return

    # answers.json used to be ignored; force-add so a leftover ignore still works.
    _run(["add", "-f"] + existing)

    code, _ = _run(["diff", "--cached", "--quiet"])
    if code == 0:
        log.info("git sync: nothing changed, no commit needed.")
        # Still push in case an earlier commit never made it to the remote.
        _push(log)
        return

    when = datetime.now().strftime("%Y-%m-%d %H:%M")
    code, out = _run(["commit", "-m", f"sync: {reason} {when}"])
    if code != 0:
        log.warning("git sync: commit failed: %s", out)
        return
    log.info("git sync: committed.")

    if not pull_learning(log, reason=reason):
        log.warning("git sync: skipping push until pull succeeds.")
        return
    _push(log)


def _push(log: logging.Logger) -> None:
    code, out = _run(["push"])
    if code != 0:
        log.warning("git sync: push failed (will retry next run): %s", out)
        return
    log.info("git sync: pushed.")
