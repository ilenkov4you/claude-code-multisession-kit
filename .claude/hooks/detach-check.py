#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A session that started another session in this turn and did not detach it - a reminder to detach.

Why. In the Claude desktop app a session started from another one stays linked to it: every note the new
session sends wakes the starting session, and that turn re-reads the starting session's whole context. That
is right for a dispatcher waiting for its parts, and wasteful when the new session carries on with new work
the user asked for, or takes over a task because the old session's context grew too long. Such sessions
should be detached right after the start (`detach_session`). A written rule is easy to forget at the moment
of the start; this hook ties it to the end of that turn.

Fires at the end of a turn (Stop). A session start in the transcript is either the reply "Started session ...
(session_id: local_...)" to start_session, or the reminder "The user started your proposal ... as session
local_..." (the user clicked a session card). If the start happened in this turn (no user message or
reminder after it) and no detach_session with its id followed, the hook blocks the end of the turn once and
tells Claude the rule. The second stop in a row (stop_hook_active) goes through: if the new session is the
dispatcher's own part and its notes are awaited, Claude says in its reply why it does not detach. In later
turns the hook is silent about the same session.

A session that detached itself is not blocked: the app writes `"lineageDetached": true` into its file
~/Library/Application Support/Claude/claude-code-sessions/<account>/<organization>/<session id>.json. A card
whose brief starts with "first detach yourself: detach_session with the value self" detaches itself, and the
starting session cannot detach it again.

Replay on past cases - python3 -I detach-check.py --replay [transcript.jsonl ...]: shows every session start
in the transcripts (by default - this project's transcripts that contain a session start), whether it was
detached and whether the hook would have blocked the end of that turn.
"""
import glob
import json
import os
import re
import sys

APP_SESSIONS = os.path.expanduser('~/Library/Application Support/Claude/claude-code-sessions')
# The reply is "(session_id: local_...)" or, when the session got a name, "(session_id: local_..., name: ...)".
STARTED = re.compile(r'Started session .{0,300}?\(session_id: (local_[0-9a-f-]+)[,)]', re.S)
CARD = re.compile(r'The user started your proposal \S+ .{0,300}? as session (local_[0-9a-f-]+)', re.S)


def detached_by_app(sid):
    """The app marked the session as detached (it detached itself or was detached)."""
    for p in glob.glob(os.path.join(glob.escape(APP_SESSIONS), '*', '*', sid + '.json')):
        try:
            with open(p, encoding='utf-8') as f:
                if json.load(f).get('lineageDetached'):
                    return True
        except (OSError, ValueError):
            continue
    return False


def transcripts_dir():
    """This project's transcript folder: the project path with everything except letters and digits replaced by "-"."""
    project = os.path.abspath(os.environ.get('CLAUDE_PROJECT_DIR') or os.getcwd())
    return os.path.join(os.path.expanduser('~/.claude/projects'), re.sub(r'[^A-Za-z0-9]', '-', project))


def text_of(cont):
    if isinstance(cont, str):
        return cont
    if isinstance(cont, list):
        out = []
        for x in cont:
            if isinstance(x, dict):
                if isinstance(x.get('text'), str):
                    out.append(x['text'])
                elif x.get('type') == 'tool_result':
                    out.append(text_of(x.get('content')))
        return ''.join(out)
    return ''


def scan(lines):
    """Events of a transcript and the starts without a detach in the last turn."""
    events = []
    started = {}   # session id -> line of the start
    detached = set()
    boundary = -1  # line of the last user message or reminder - the start of the turn
    calls = set()  # ids of start_session calls: "Started session" counts only in their results, not in the
                   # output of other commands that happen to contain the same words
    for n, line in enumerate(lines):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        msg = d.get('message') or {}
        cont = msg.get('content') if isinstance(msg, dict) else None
        is_result = isinstance(cont, list) and any(isinstance(c, dict) and c.get('type') == 'tool_result' for c in cont)
        if d.get('type') == 'user' and not is_result:
            t = text_of(cont)
            if not t.strip():
                continue
            m = CARD.search(t) if '<system-reminder>' in t else None
            if m:
                started[m.group(1)] = n
                events.append((n, 'start by card', m.group(1)))
            elif not t.lstrip().startswith('<system-reminder>'):
                events.append((n, 'message', t.strip()[:60].replace('\n', ' ')))
            else:
                events.append((n, 'reminder', ''))
            boundary = n
            continue
        if not isinstance(cont, list):
            continue
        for c in cont:
            if not isinstance(c, dict):
                continue
            if c.get('type') == 'tool_use' and str(c.get('name', '')).endswith('__start_session'):
                calls.add(c.get('id'))
            if c.get('type') == 'tool_use' and str(c.get('name', '')).endswith('detach_session'):
                sid = str((c.get('input') or {}).get('session_id', ''))
                detached.add(sid)
                events.append((n, 'detach', sid))
            elif c.get('type') == 'tool_result' and c.get('tool_use_id') in calls:
                m = STARTED.search(text_of(c.get('content')))
                if m:
                    started[m.group(1)] = n
                    events.append((n, 'start', m.group(1)))
    open_now = [s for s, n in started.items() if n >= boundary and s not in detached]
    return events, open_now


def message(sids):
    return ('detach-check hook: in this turn you started the session ' + ', '.join(sids) + ' and did not detach it. '
            'A session that carries on with new work the user asked for, or takes over a task because this session\'s '
            'context is too long, is detached right after the start (`detach_session`): otherwise every note it sends '
            'wakes this session, and this session re-reads its whole context. Detach it, then end the turn. If it is '
            'your own part of the task and you are waiting for its notes (a dispatcher), say in one line of your reply '
            'why you do not detach it.')


def replay(paths):
    for p in paths:
        try:
            lines = open(p, encoding='utf-8', errors='replace').readlines()
        except OSError:
            continue
        events, _ = scan(lines)
        starts = [e for e in events if e[1].startswith('start')]
        if not starts:
            continue
        print('==', os.path.basename(p))
        for n, kind, sid in starts:
            det = [e[0] for e in events if e[1] == 'detach' and e[2] == sid and e[0] > n]
            nxt = [e[0] for e in events if e[1] in ('message', 'reminder', 'start by card') and e[0] > n]
            end_turn = nxt[0] if nxt else len(lines)
            stop = not det or det[0] > end_turn
            later = [e for e in events if e[1] == 'message' and n < e[0] <= (det[0] if det else len(lines))]
            by_app = not det and detached_by_app(sid)
            if by_app:
                stop = False
            print(f'   line {n} {kind} {sid[:14]}: detach {"line " + str(det[0]) if det else ("by itself (app file)" if by_app else "none")};'
                  f' the hook {"would block the end of the turn" if stop else "would stay silent"}; user messages before the detach {len(later)}'
                  + (f', the last one: "{later[-1][2]}"' if later else ''))


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ('-h', '--help'):
        print(__doc__)
        return
    if len(sys.argv) > 1 and sys.argv[1] == '--replay':
        paths = sys.argv[2:]
        if not paths:
            d = transcripts_dir()
            if not os.path.isdir(d):
                sys.exit(f'No transcripts in {d}: run from the project folder or pass transcript files.')
            paths = [os.path.join(d, n) for n in sorted(os.listdir(d)) if n.endswith('.jsonl')]
            paths = [p for p in paths if 'Started session' in open(p, encoding='utf-8', errors='replace').read()]
        replay(paths)
        return
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return
    if data.get('stop_hook_active'):
        return
    path = data.get('transcript_path')
    if not path or not os.path.isfile(path):
        return
    with open(path, encoding='utf-8', errors='replace') as f:
        _, open_now = scan(f.readlines())
    open_now = [s for s in open_now if not detached_by_app(s)]
    if open_now:
        print(json.dumps({'decision': 'block', 'reason': message(open_now)}))


if __name__ == '__main__':
    main()
