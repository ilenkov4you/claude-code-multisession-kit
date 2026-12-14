#!/usr/bin/env python3
"""The question window hides the message - texts a question is about must be in the option previews.

Why. In the Claude desktop app, while an AskUserQuestion window is open the user does not see the
message above it. If Claude puts drafts (posts, a letter, a page) into the message and then asks about
them in a window without previews, the user has to answer about texts they cannot see.

Fires before AskUserQuestion. If a question talks about a text the user has to read (post, text,
document, draft, lesson, email, letter, message, slide, carousel, variant, version, page, paragraph,
copy) and none of that question's options has a preview, it blocks the call (exit code 2) and tells
Claude what to do: put the texts into the option previews, or ask without the window - a question under
the message (wrap_up) or plain text when the texts are already in the message. A repeated call of the
same session within 10 minutes after a block is let through, so a question that does not need any text
("start the session now?") does not get stuck. A contested question with options (choosing a rule, a
threshold, an approach) must not be pushed through by a repeat: the hook's message asks Claude to give each
option a preview with an example on the user's own case - what happens if they pick it. Abstract options
without examples tend to come back as "I don't understand, explain with examples". Adjust WORDS to your
language and the kinds of texts you work with.

Self-test: python3 -I window-hides-message.py --test - a window without previews is blocked, a window with
previews passes, a question without text words passes.
"""
import json
import os
import re
import sys
import tempfile
import time

RETRY = 600  # seconds
WORDS = re.compile(r'\b(?:post|text|document|draft|lesson|e-?mail|letter|message|slide|carousel|variant|version'
                   r'|page|paragraph|copy)', re.I)


def needs_preview(q):
    text = q.get('question', '')
    if not WORDS.search(text):
        return False
    return not any((o.get('preview') or '').strip() for o in q.get('options', []))


def check(tool_input):
    bad = [q.get('header') or q.get('question', '')[:40] for q in tool_input.get('questions', []) if needs_preview(q)]
    return bad


def stamp_path(session):
    safe = re.sub(r'[^A-Za-z0-9_-]', '', str(session)) or 'unknown'
    return os.path.join(tempfile.gettempdir(), f'window-hides-message-{safe}.stamp')


def main():
    if '--test' in sys.argv:
        no_prev = {'questions': [{'question': 'The Tuesday and Thursday posts end with a call to action. What do we put in these two posts?',
                                  'header': 'Call to action', 'options': [{'label': 'Link in the text'}, {'label': 'Keep as is'}]}]}
        with_prev = {'questions': [{'question': 'Which post goes out on Monday? The text of each variant is in the preview.',
                                    'header': 'Monday', 'options': [{'label': 'B', 'preview': 'Last month we...'}, {'label': 'A', 'preview': 'AI already...'}]}]}
        no_words = {'questions': [{'question': 'Start the next session now?', 'header': 'Next session',
                                   'options': [{'label': 'Yes'}, {'label': 'Later'}]}]}
        r = (check(no_prev), check(with_prev), check(no_words))
        print('without previews:', 'blocked' if r[0] else 'passed')
        print('with previews:', 'blocked' if r[1] else 'passed')
        print('no words about a text:', 'blocked' if r[2] else 'passed')
        sys.exit(0 if (r[0] and not r[1] and not r[2]) else 1)
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    if data.get('tool_name') != 'AskUserQuestion':
        sys.exit(0)
    bad = check(data.get('tool_input') or {})
    if not bad:
        sys.exit(0)
    sp = stamp_path(data.get('session_id', 'x'))
    try:
        if time.time() - os.path.getmtime(sp) < RETRY:
            os.remove(sp)
            sys.exit(0)
    except OSError:
        pass
    try:
        open(sp, 'w').close()
    except OSError:
        pass
    sys.stderr.write(
        'The question window hides the message: while it is open, the user does not see the text above it. '
        f'Questions without previews about a text the user has to read: {", ".join(bad)}. '
        'Put the texts themselves (the post, the paragraph, the variant) into the previews of this question\'s options, '
        'or ask without the window - as a question under the message (wrap_up) once the texts are in the message. '
        'If the question does not require reading any text, repeat the call - a second call within 10 minutes is let through. '
        'Exception - a contested question with options (choosing a rule, a threshold, an approach): do not push it through '
        'by repeating; give each option a preview with an example on the user\'s own case - what happens if they pick it.\n')
    sys.exit(2)


if __name__ == '__main__':
    main()
