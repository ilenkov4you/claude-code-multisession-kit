#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""On a user message in a long session, reminds Claude to suggest a new session - once per 100k tokens of growth.

Why. context-after-commit.py reminds once, after the first commit above the threshold. In practice long
sessions keep going after that one reminder: most of their expensive replies come later, after more
messages from the user and from other sessions. Every reply re-reads the whole context, so replies at
400k+ tokens cost several times more than replies in a fresh session. This hook repeats the reminder on
the user's message, but only when the context has grown by another 100k since the last reminder.

Fires on UserPromptSubmit. Takes the context of the last model reply from the session transcript (the tail
of the file: input + cache read + cache write). Above the limit (300k by default, the KIT_CONTEXT_LIMIT
environment variable changes it, the same one context-after-commit.py uses), if the context has crossed a
new step of 100k since the last reminder in this session, it adds a reminder for Claude. A session that was
started by another session is told to write to that session instead.

Test: echo '{"session_id":"t","transcript_path":"<transcript.jsonl>"}' | python3 -I context-on-message.py
"""
import json
import os
import re
import sys
import tempfile

LIMIT = int(os.environ.get("KIT_CONTEXT_LIMIT") or 300_000)
STEP = 100_000
TAIL = 4 * 1024 * 1024

MESSAGE = (
    "context-on-message hook: this session's context is about {k}k tokens, more than {limit}k. Every reply re-reads "
    "the whole context. First answer the message. If work here continues, suggest to the user in one line to continue "
    "in a new session after the next commit (a brief in the user's own words, the new session detached right after "
    "it starts). If another session started this one, tell that session via SendMessage what is left instead. If the "
    "user has already decided to continue here, suggest nothing. Next reminder at {n}k."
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
    return os.path.join(tempfile.gettempdir(), f"context-on-message-{safe}.step")


def main():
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
    try:
        ctx = last_context(path)
    except Exception:  # the hook must not get in the way because of its own error
        return 0
    if ctx <= LIMIT:
        return 0
    step = ctx // STEP
    sf = state_file(data.get("session_id"))
    try:
        done = int(open(sf).read().strip() or 0)
    except (OSError, ValueError):
        done = 0
    if step <= done:
        return 0
    try:
        open(sf, "w").write(str(step))
    except OSError:
        pass
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                             "additionalContext": MESSAGE.format(k=round(ctx / 1000), limit=round(LIMIT / 1000),
                                                                                 n=(step + 1) * STEP // 1000)}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
