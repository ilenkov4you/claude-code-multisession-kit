#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""On a user message with a question, reminds Claude: the full answer goes into the last message of the turn.

Why. When the user asks something on top of a running turn ("what do you need from me for the access?"),
Claude tends to acknowledge it with a short status line in the middle of the turn and carry on. The user
reads the last message of the turn; the steps they asked for never reach them. The reminder also asks for a
short answer up front when the turn is long or the usage window is nearly spent: the limit can cut the turn
off before the last message.

Fires on UserPromptSubmit. If the text contains "?" or one of the TRIGGER phrases and is not a message from
another session, an agent or an app event, it adds a short reminder for Claude. Adjust TRIGGER to your
language.

Test: echo '{"prompt":"what do you need from me?"}' | python3 -I question-answer-last.py
"""
import json
import re
import sys

TRIGGER = re.compile(r"\?|\btell me\b|what do you need from me", re.IGNORECASE)
NOT_THE_USER = ("<agent-message", "<task-notification", "<side-sessions-event", "<ci-monitor-event",
                "Another Claude session sent a message", "[SYSTEM NOTIFICATION")

MESSAGE = (
    "question-answer-last hook: the user's message contains a question. Answer it in full in the last message "
    "of the turn; a short status line in the middle of the turn does not replace the answer. If more than a couple "
    "of steps remain before the end of the turn, or the five-hour usage window is above 80 %, first send a short "
    "answer as a separate message: the limit can cut the turn off."
)


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 0
    try:
        data = json.load(sys.stdin)
    except Exception:  # the hook must not get in the way because of its own error
        return 0
    text = data.get("prompt") or ""
    if not isinstance(text, str) or any(m in text for m in NOT_THE_USER) or not TRIGGER.search(text):
        return 0
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": MESSAGE}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
