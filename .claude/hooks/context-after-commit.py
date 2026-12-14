#!/usr/bin/env python3
"""After a commit in a long session, reminds Claude to suggest a new session to the user.

Why. Every reply of a session re-reads its whole context, so a session at 600-700 thousand tokens costs
several times more per reply than a fresh one. The natural moment to move on is right after a finished
piece of work has been committed. A rule like "above 300k tokens, suggest a new session after the next
commit" tends not to fire on its own: nothing ties it to the commit, and a session sees its own context
size only if it asks for it. This hook ties the reminder to the commit.

Fires after Bash (PostToolUse). If the command is a successful commit (git commit, or git-commit-own.py
without --dry-run), it takes the context size of the last model reply from the session transcript
(input + cache read + cache write). Above the limit (300k tokens by default, the KIT_CONTEXT_LIMIT
environment variable changes it) it adds a reminder for Claude. Once per session: a second reminder after
the user has said "let's continue here" would be exactly the repetition the user does not want.

Replay on past cases - python3 -I context-after-commit.py --replay transcript.jsonl ...:
shows every successful commit in the transcript, the context at that moment and whether the hook would fire.
"""
import json
import os
import re
import sys
import tempfile

# 300k: well below the point where the app compacts the conversation on its own (around 368k of a 400k window)
LIMIT = int(os.environ.get("KIT_CONTEXT_LIMIT") or 300_000)
COMMIT = re.compile(r'\bgit(?:\s+-C\s+\S+)?(?:\s+-c\s+\S+)*\s+commit\b|git-commit-own\.py')
# The commit succeeded even if the push failed afterwards: the output may then show only the push error.
DONE = re.compile(r'(?m)^\[[^\]\n]*\b[0-9a-f]{7,}\] |\d+ files? changed|pushed to origin|failed to push|^work commit: [0-9a-f]{7,}')

MESSAGE = (
    "context-after-commit hook: the commit went through, and this session's context is about {k}k tokens, "
    "more than {limit}k. If work here continues, suggest to the user in one line to continue in a new session "
    "(brief in the user's own words; detach the new session right after starting it). If the user has already "
    "decided to continue here, or the work is finished, suggest nothing. The hook reminds once per session."
)


def is_commit(command, response):
    if not COMMIT.search(command or "") or "--dry-run" in (command or ""):
        return False
    return bool(DONE.search(response or ""))


def response_text(r):
    """Text of the command output: output lines as lines, not escaped JSON (otherwise ^ won't find line starts)."""
    if isinstance(r, str):
        return r
    if isinstance(r, dict):
        return "\n".join(response_text(v) for k, v in r.items() if k in ("stdout", "stderr", "output", "text", "content"))
    if isinstance(r, list):
        return "\n".join(response_text(x) for x in r)
    return ""


def usage_tokens(u):
    return (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) \
        + (u.get("cache_creation_input_tokens") or 0)


def last_context(path):
    """Context of the last model reply in the session transcript."""
    last = 0
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"usage"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            m = d.get("message")
            if d.get("type") == "assistant" and isinstance(m, dict) and isinstance(m.get("usage"), dict):
                last = usage_tokens(m["usage"])
    return last


def state_file(session_id):
    safe = re.sub(r"[^A-Za-z0-9_-]", "", str(session_id)) or "unknown"
    return os.path.join(tempfile.gettempdir(), f"context-after-commit-{safe}.done")


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    if data.get("tool_name") != "Bash":
        return 0
    command = (data.get("tool_input") or {}).get("command", "")
    response = response_text(data.get("tool_response"))
    if not is_commit(command, response):
        return 0
    path = data.get("transcript_path")
    if not path or not os.path.exists(path):
        return 0
    sf = state_file(data.get("session_id"))
    if os.path.exists(sf):
        return 0
    try:
        ctx = last_context(path)
    except Exception:  # the hook must not get in the way because of its own error
        return 0
    if ctx <= LIMIT:
        return 0
    try:
        open(sf, "w").close()
    except OSError:
        pass
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                             "additionalContext": MESSAGE.format(k=round(ctx / 1000),
                                                                                 limit=round(LIMIT / 1000))}}))
    return 0


def replay(paths):
    from datetime import datetime
    for path in paths:
        print("==", os.path.basename(path))
        last, pending, said = 0, {}, False
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                m = d.get("message")
                if not isinstance(m, dict):
                    continue
                if d.get("type") == "assistant":
                    if isinstance(m.get("usage"), dict):
                        last = usage_tokens(m["usage"])
                    for c in m.get("content") or []:
                        if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == "Bash":
                            pending[c.get("id")] = (c.get("input") or {}).get("command", "")
                elif d.get("type") == "user":
                    for c in m.get("content") or []:
                        if not (isinstance(c, dict) and c.get("type") == "tool_result"):
                            continue
                        cmd = pending.pop(c.get("tool_use_id"), None)
                        if cmd is None:
                            continue
                        resp = response_text(c.get("content"))
                        if not is_commit(cmd, resp):
                            continue
                        t = d.get("timestamp", "")
                        try:
                            t = datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
                        except ValueError:
                            pass
                        fire = last > LIMIT and not said
                        said = said or fire
                        print(f"  {t}  commit, context {round(last / 1000)}k"
                              + ("  <- reminder" if fire else ""))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--replay":
        replay(sys.argv[2:])
        sys.exit(0)
    sys.exit(main())
