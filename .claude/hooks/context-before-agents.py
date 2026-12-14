#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Before an agent is launched in a session above 250k tokens, blocks the launch once and reminds Claude to
suggest a new session.

Why. Every agent's report wakes the session that launched it, and that turn re-reads the session's whole
context. A long session that is about to start a wave of agents (or wait for a window reset with agents
queued) pays for its context once per report. The reminders tied to a commit (context-after-commit.py) or
to the user's message (context-on-message.py) do not fire at that moment, and they start at a higher
threshold; this hook catches the moment right before the agents go out.

Fires before an Agent call (PreToolUse, matcher "Agent"). Takes the context of the last model reply from
the session transcript (the tail of the file: input + cache read + cache write). Above the limit (250k by
default, the KIT_AGENT_CONTEXT_LIMIT environment variable changes it), if the hook has not blocked a launch
in this session yet, it prints a reminder and blocks the call (exit code 2). A repeated call goes through:
the hook blocks only the first launch in a session. If agents were launched in a batch, one of them is
blocked (the state file is created atomically), and Claude launches it again.

Test: echo '{"session_id":"t","transcript_path":"<transcript.jsonl>","tool_name":"Agent"}' | python3 -I context-before-agents.py
(afterwards delete the state file; `python3 -I context-before-agents.py --state t` prints its path).
"""
import json
import os
import re
import sys
import tempfile

LIMIT = int(os.environ.get("KIT_AGENT_CONTEXT_LIMIT") or 250_000)
TAIL = 4 * 1024 * 1024

MESSAGE = (
    "context-before-agents hook: this session's context is about {k}k tokens, more than {limit}k. Every agent's "
    "report wakes the session and re-reads this whole context. Before launching agents, suggest to the user in one "
    "line to launch them from a new session: a brief in a file with the user's words verbatim, the new session "
    "detached right after it starts. If another session started this one, tell that session via SendMessage what "
    "is left instead. If the user has already decided to continue here, or the agent is a single short one, repeat "
    "the call: the hook blocks only the first launch in a session."
)


def usage_tokens(u):
    return (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) \
        + (u.get("cache_creation_input_tokens") or 0)


def last_context(path):
    """Context of the last model reply: read the tail of the transcript first, the whole file only if needed."""
    size = os.path.getsize(path)
    for start in ([max(0, size - TAIL), 0] if size > TAIL else [0]):
        last = 0
        with open(path, "rb") as f:
            f.seek(start)
            if start:
                f.readline()
            for raw in f:
                if b'"usage"' not in raw:
                    continue
                try:
                    d = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue
                m = d.get("message")
                if d.get("type") == "assistant" and isinstance(m, dict) and isinstance(m.get("usage"), dict):
                    last = usage_tokens(m["usage"])
        if last:
            return last
    return 0


def state_file(session_id):
    safe = re.sub(r"[^A-Za-z0-9_-]", "", str(session_id)) or "unknown"
    return os.path.join(tempfile.gettempdir(), f"context-before-agents-{safe}.done")


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--state":
        print(state_file(sys.argv[2]))
        return 0
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 0
    try:
        data = json.load(sys.stdin)
    except ValueError:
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
        with open(sf, "x") as f:  # "x": out of a batch of simultaneous launches only the first is blocked
            f.write(str(ctx))
    except OSError:
        return 0
    print(MESSAGE.format(k=round(ctx / 1000), limit=round(LIMIT / 1000)), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
