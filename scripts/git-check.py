#!/usr/bin/env python3
"""Unsaved work in git - a SessionStart hook.

Checks the project repository and every top-level subfolder that has its own repository (a folder with
.git inside) and prints, for Claude, only the repositories where there is something to say:
- uncommitted files that have not changed for more than a day (fresh ones are most likely the work of a
  session that is still running, so the hook stays silent about them; deleted files are not counted as
  "old": their age is unknown);
- commits not pushed to the remote;
- commits on the remote not pulled into the folder.

Before comparing, it fetches branch information from the remote (git fetch): this does not change the
files in the folder. If everything is clean or git is unavailable, it prints nothing: a session start
must never stumble on a hook.

The message tells Claude to handle this itself rather than report it: leftovers of finished sessions are
Claude's housekeeping, and a start-of-session message full of them buries what really needs the user.
Fresh files and files of running sessions stay untouched; old files of sessions that have ended are
committed separately if they are worth keeping.

Project root: the KIT_ROOT environment variable, otherwise the parent of the folder holding this script
(the script is expected in <project>/scripts/).

Manual run: python3 scripts/git-check.py
"""
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

ROOT = Path(os.environ.get("KIT_ROOT") or Path(__file__).resolve().parent.parent)
ROOT_NAME = f"{ROOT.name} (project root)"
DAY = 24 * 3600
SHOW_OLDEST = 5
ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}


def git(repo, *args, timeout=10):
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, timeout=timeout, env=ENV)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.decode("utf-8", "replace").strip())
    return out.stdout.decode("utf-8", "replace")


def changed_paths(repo):
    """Paths of uncommitted files: modified, new, deleted."""
    parts = git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all").split("\0")
    paths, i = [], 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        if entry[0] in "RC":  # rename: the old path follows
            i += 1
        paths.append(entry[3:])
    return paths


def files(n):
    return f"{n} file" if n == 1 else f"{n} files"


def check(repo, name):
    try:
        fetched = True
        try:
            git(repo, "fetch", "--quiet", timeout=15)
        except Exception:
            fetched = False

        paths = changed_paths(repo)
        now = time.time()
        old = []
        for p in paths:
            try:
                mtime = (repo / p).lstat().st_mtime
            except OSError:
                continue
            if now - mtime > DAY:
                old.append((mtime, p))
        old.sort()

        ahead = behind = 0
        try:
            behind, ahead = map(int, git(repo, "rev-list", "--left-right", "--count", "@{u}...HEAD").split())
        except Exception:
            pass

        if not (old or ahead or behind):
            return None
        said = []
        if old:
            oldest = "; ".join(f"{date.fromtimestamp(m).isoformat()} {p}" for m, p in old[:SHOW_OLDEST])
            said.append(
                f"{files(len(paths))} uncommitted, {len(old)} of them unchanged for more than a day "
                f"(oldest: {oldest})"
            )
        if ahead:
            said.append(f"commits not pushed: {ahead}")
        if behind:
            said.append(f"commits not pulled from the remote: {behind}")
        if not fetched:
            said.append("could not reach the remote now, the difference is as of the last fetch")
        return f"- {name}: " + "; ".join(said) + "."
    except Exception:
        return None


def main():
    repos = [(ROOT, ROOT_NAME)]
    for d in sorted(ROOT.iterdir()):
        if d.is_dir() and not d.name.startswith((".", "_")) and (d / ".git").exists():
            repos.append((d, d.name))
    with ThreadPoolExecutor() as pool:
        lines = [l for l in pool.map(lambda r: check(*r), repos) if l]
    if not lines:
        return
    print(
        "Unsaved work in git (git-check hook). This is housekeeping for you, not for the user: do not list it in your "
        "reply, sort it out yourself. Leave alone files that changed less than a day ago or belong to a session that is "
        "still running. Old files of sessions that have ended: commit those worth keeping in a separate commit "
        "(scripts/git-commit-own.py)."
    )
    print("\n".join(lines))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(0)
