"""Answer-bank sync combines both machines instead of stopping on a conflict.

Run:  .venv\\Scripts\\python.exe tests\\e2e_sync_merge.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from refresher.sync import (  # noqa: E402
    merge_documents,
    pull_learning,
    rebase_in_progress,
)


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX"):
        env.pop(key, None)
    env["GIT_AUTHOR_NAME"] = "Sync Test"
    env["GIT_AUTHOR_EMAIL"] = "sync-test@example.com"
    env["GIT_COMMITTER_NAME"] = "Sync Test"
    env["GIT_COMMITTER_EMAIL"] = "sync-test@example.com"
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed\n{result.stdout}\n{result.stderr}")
    return result


def init_repo(path: Path) -> None:
    git(path, "init", "-b", "main")
    git(path, "config", "user.email", "sync-test@example.com")
    git(path, "config", "user.name", "Sync Test")
    git(path, "config", "commit.gpgsign", "false")


def write_answers(repo: Path, data: dict) -> None:
    (repo / "answers.json").write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def load_answers(repo: Path) -> dict:
    return json.loads((repo / "answers.json").read_text(encoding="utf-8"))


def question_ids(data: dict) -> set[str]:
    return {item["id"] for item in data.get("questions", [])}


BASE = {
    "facts": {"notice_period": {"value": "60 days", "prompt": "Notice"}},
    "questions": [{
        "id": "notice_period",
        "answer": "{notice_period}",
        "match": ["notice period"],
    }],
    "skills": {"java": "1 year"},
    "home_cities": ["pune"],
}


def check_merge() -> list[str]:
    failures = []
    ours = json.loads(json.dumps(BASE))
    theirs = json.loads(json.dumps(BASE))
    ours["questions"].append({
        "id": "passport", "answer": "Yes", "match": ["passport"], "learned": True})
    theirs["questions"].append({
        "id": "visa", "answer": "No", "match": ["visa"], "learned": True})
    ours["skills"]["react"] = "6 months"
    theirs["skills"]["kafka"] = "No experience"
    ours["facts"]["notice_period"]["value"] = "2 months"
    theirs["facts"]["notice_period"]["value"] = "immediate"
    ours["home_cities"] = ["pune", "gurugram"]
    theirs["home_cities"] = ["pune", "delhi"]
    ours["questions"][0]["match"] = ["notice period", "official notice"]
    theirs["questions"][0]["match"] = ["notice period", "how much notice"]

    merged, clashes = merge_documents(BASE, ours, theirs)
    ids = question_ids(merged)
    if ids != {"notice_period", "passport", "visa"}:
        failures.append(f"questions were not united: {sorted(ids)}")
    if merged["skills"] != {"java": "1 year", "react": "6 months", "kafka": "No experience"}:
        failures.append(f"skills were not united: {merged['skills']}")
    if merged["facts"]["notice_period"]["value"] != "2 months":
        failures.append("a fact edited on both machines did not keep this machine's value")
    if "facts.notice_period.value" not in clashes:
        failures.append(f"expected a clash on the notice period, got {clashes}")
    cities = merged["home_cities"]
    if cities != ["pune", "gurugram", "delhi"]:
        failures.append(f"cities were not united: {cities}")
    phrases = merged["questions"][0]["match"]
    if phrases != ["notice period", "official notice", "how much notice"]:
        failures.append(f"match phrases were not united: {phrases}")

    # Only the other machine edited the fact: take theirs.
    theirs_only = json.loads(json.dumps(BASE))
    theirs_only["facts"]["notice_period"]["value"] = "immediate"
    merged, clashes = merge_documents(BASE, BASE, theirs_only)
    if merged["facts"]["notice_period"]["value"] != "immediate" or clashes:
        failures.append("a fact edited only on the other machine was not kept")

    # Selector lists are settings. Do not stitch them together.
    base_cfg = {"sites": {"naukri": {"selectors": ["a"]}}}
    our_cfg = {"sites": {"naukri": {"selectors": ["a", "b"]}}}
    their_cfg = {"sites": {"naukri": {"selectors": ["a", "c"]}}}
    merged, _clashes = merge_documents(base_cfg, our_cfg, their_cfg)
    if merged["sites"]["naukri"]["selectors"] != ["a", "b"]:
        failures.append("selector lists were stitched instead of keeping this machine's")
    return failures


def check_driver(tmp: Path) -> list[str]:
    repo = tmp / "driver"
    repo.mkdir()
    init_repo(repo)
    from refresher.sync import ensure_merge_driver
    shutil.copy(Path(__file__).resolve().parent.parent / ".gitattributes", repo / ".gitattributes")
    write_answers(repo, BASE)
    if not ensure_merge_driver(repo):
        return ["merge driver was not installed"]
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "base")
    git(repo, "branch", "other")

    ours = json.loads(json.dumps(BASE))
    ours["facts"]["notice_period"]["value"] = "2 months"
    ours["questions"].append({"id": "passport", "answer": "Yes", "match": ["passport"]})
    ours["skills"]["react"] = "6 months"
    write_answers(repo, ours)
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "ours")

    git(repo, "checkout", "other")
    theirs = json.loads(json.dumps(BASE))
    theirs["facts"]["notice_period"]["value"] = "immediate"
    theirs["questions"].append({"id": "visa", "answer": "No", "match": ["visa"]})
    theirs["skills"]["kafka"] = "No experience"
    write_answers(repo, theirs)
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "theirs")

    git(repo, "checkout", "main")
    merged_git = git(repo, "merge", "--no-edit", "other", check=False)
    data = load_answers(repo)
    text = (repo / "answers.json").read_text(encoding="utf-8")
    failures = []
    if "<<<<<<<" in text:
        failures.append(f"merge driver left conflict markers\n{merged_git.stderr}")
    if question_ids(data) != {"notice_period", "passport", "visa"}:
        failures.append(f"driver dropped a question: {sorted(question_ids(data))}")
    if data["facts"]["notice_period"]["value"] != "2 months":
        failures.append("driver did not keep this machine's fact")
    if set(data["skills"]) != {"java", "react", "kafka"}:
        failures.append(f"driver dropped a skill: {data['skills']}")
    return failures


def check_pull(tmp: Path) -> list[str]:
    failures = []
    bare = tmp / "remote.git"
    local = tmp / "machine-a"
    local.mkdir()
    git(tmp, "init", "--bare", "-b", "main", str(bare))
    init_repo(local)
    git(local, "remote", "add", "origin", str(bare))
    write_answers(local, BASE)
    git(local, "add", "-A")
    git(local, "commit", "-m", "base")
    git(local, "push", "-u", "origin", "main")
    git(tmp, "clone", str(bare), "machine-b")
    other = tmp / "machine-b"
    init_repo(other)

    remote = json.loads(json.dumps(BASE))
    remote["questions"].append({"id": "visa", "answer": "No", "match": ["visa"]})
    remote["skills"]["kafka"] = "No experience"
    write_answers(other, remote)
    git(other, "add", "-A")
    git(other, "commit", "-m", "remote learn")
    git(other, "push")

    dirty = json.loads(json.dumps(BASE))
    dirty["questions"].append({"id": "passport", "answer": "Yes", "match": ["passport"]})
    dirty["skills"]["react"] = "6 months"
    write_answers(local, dirty)
    if not pull_learning(root=local):
        failures.append("pull failed while this machine was only behind")
    data = load_answers(local)
    if question_ids(data) != {"notice_period", "passport", "visa"}:
        failures.append(f"behind-pull dropped a question: {sorted(question_ids(data))}")
    if "react" not in data["skills"] or "kafka" not in data["skills"]:
        failures.append(f"behind-pull dropped a skill: {data['skills']}")

    # Diverge: each machine commits a different question, and this one also
    # has a newer uncommitted question.
    committed = json.loads(json.dumps(data))
    committed["questions"].append({"id": "offer", "answer": "No", "match": ["offer in hand"]})
    write_answers(local, committed)
    git(local, "add", "answers.json")
    git(local, "commit", "-m", "local learn")

    remote = json.loads(json.dumps(load_answers(other)))
    remote["questions"].append({"id": "relocate_city", "answer": "Yes", "match": ["relocate to jaipur"]})
    write_answers(other, remote)
    git(other, "add", "answers.json")
    git(other, "commit", "-m", "remote learn again")
    git(other, "push")

    extra = json.loads(json.dumps(load_answers(local)))
    extra["questions"].append({"id": "bond", "answer": "No", "match": ["bond"]})
    write_answers(local, extra)
    if not pull_learning(root=local, reason="apply"):
        failures.append("pull failed when the machines had diverged")
    data = load_answers(local)
    ids = question_ids(data)
    wanted = {"notice_period", "passport", "visa", "offer", "relocate_city", "bond"}
    if ids != wanted:
        failures.append(f"diverged pull kept {sorted(ids)}")
    if "<<<<<<<" in (local / "answers.json").read_text(encoding="utf-8"):
        failures.append("diverged pull left conflict markers")
    if rebase_in_progress(local):
        failures.append("diverged pull left a rebase in progress")
    return failures


def check_rebase(tmp: Path) -> list[str]:
    repo = tmp / "rebase"
    repo.mkdir()
    init_repo(repo)
    git(repo, "remote", "add", "origin", str(tmp / "does-not-matter.git"))
    write_answers(repo, BASE)
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "base")
    git(repo, "branch", "feature")

    main_side = json.loads(json.dumps(BASE))
    main_side["facts"]["notice_period"]["value"] = "remote"
    main_side["questions"].append({"id": "visa", "answer": "No", "match": ["visa"]})
    write_answers(repo, main_side)
    git(repo, "commit", "-am", "main")

    git(repo, "checkout", "feature")
    feature = json.loads(json.dumps(BASE))
    feature["facts"]["notice_period"]["value"] = "local"
    feature["questions"].append({"id": "passport", "answer": "Yes", "match": ["passport"]})
    write_answers(repo, feature)
    git(repo, "commit", "-am", "feature")

    rebasing = git(repo, "rebase", "main", check=False)
    if not rebase_in_progress(repo):
        return [f"rebase did not stop for the test\n{rebasing.stdout}\n{rebasing.stderr}"]
    if not pull_learning(root=repo):
        return ["pull did not finish the rebase"]
    data = load_answers(repo)
    failures = []
    if rebase_in_progress(repo):
        failures.append("rebase was left in progress")
    if question_ids(data) != {"notice_period", "visa", "passport"}:
        failures.append(f"rebase dropped a question: {sorted(question_ids(data))}")
    if data["facts"]["notice_period"]["value"] != "local":
        failures.append(
            f"rebase kept {data['facts']['notice_period']['value']!r} instead of the local fact")
    if "<<<<<<<" in (repo / "answers.json").read_text(encoding="utf-8"):
        failures.append("rebase left conflict markers")
    return failures


def main() -> int:
    failures = check_merge()
    parent = Path(tempfile.mkdtemp(prefix="sync-merge-"))
    try:
        failures.extend(check_driver(parent))
        failures.extend(check_pull(parent))
        failures.extend(check_rebase(parent))
    finally:
        shutil.rmtree(parent, ignore_errors=True)

    if failures:
        print("FAIL")
        for message in failures:
            print(f"- {message}")
        return 1
    print("PASS: both machines' questions and skills are kept, and a fact")
    print("      edited on both sides stays with the machine that is syncing.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
