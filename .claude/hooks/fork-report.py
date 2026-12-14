#!/usr/bin/env python3
"""A fork ("btw" side session) that committed files must tell the main session before it ends its turn.

Why. In the Claude desktop app a fork of a session can do real work - fill in a form, fix a file,
commit. If it only writes that into the journal, the main session does not know: it asks the user for
what is already done, or finds the change by accident in the git history. The rule is simple: a fork
that did work or learned something the main session needs sends it a SendMessage right away. This hook
enforces it for the most visible case - a commit.

Fires at the end of a turn (Stop). A fork is recognised by the reminder "The user forked this session
from another session" in the transcript; the main session's address (`local_...`) is taken from the same
reminder. If after the last such reminder there was a successful commit (git commit, or
git-commit-own.py without --dry-run), and after the last commit there was no SendMessage to the main
session, the hook does not let the turn end and tells Claude what to do. The second time in a row
(stop_hook_active) it lets the turn end: Claude may explain in its reply why the main session does not
need to know.

Replay on past cases - python3 -I fork-report.py --replay [transcript.jsonl ...]: over fork transcripts
(by default - all transcripts of this project in ~/.claude/projects/<project folder with / replaced by ->/)
shows where the hook would have stopped the end of the turn.
"""
import json
import os
import re
import sys

FORK = 'The user forked this session from another session'
COMMIT = re.compile(r'\bgit(?:\s+-C\s+\S+)?\s+commit\b|git-commit-own\.py')
SHA = re.compile(r'(?m)^\[[^\]\n]*\b[0-9a-f]{7,}\] |^[0-9a-f]{7,12} \S|\d+ files? changed|pushed to origin|^work commit: [0-9a-f]{7,}')


def transcripts_dir():
    """Transcript folder of this project: Claude Code names it by the project path with every
    character other than letters and digits replaced by "-"."""
    project = os.path.abspath(os.environ.get('CLAUDE_PROJECT_DIR') or os.getcwd())
    return os.path.join(os.path.expanduser('~/.claude/projects'), re.sub(r'[^A-Za-z0-9]', '-', project))


def text_of(cont):
    if isinstance(cont, str):
        return cont
    if isinstance(cont, list):
        return ''.join(x.get('text', '') for x in cont if isinstance(x, dict) and isinstance(x.get('text'), str))
    return ''


def scan(lines):
    """(main session address, is there an unreported commit now, list of events) from transcript lines."""
    parent = None
    state = None  # None - not a fork; otherwise {'commit': n, 'send': n}
    pending = {}
    events = []
    for n, line in enumerate(lines):
        if FORK not in line and '"tool_use"' not in line and '"tool_result"' not in line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        msg = d.get('message') or {}
        cont = msg.get('content') if isinstance(msg, dict) else None
        if d.get('type') == 'user' and FORK in line:
            t = text_of(cont)
            # a real fork reminder names the main session's `local_...` right after the phrase;
            # the phrase without an address is someone else's text in a message (for example this hook's
            # own source code pasted into a conversation) and must not turn the session into a "fork"
            m = re.search(re.escape(FORK) + r'.{0,3000}?`(local_[0-9a-f-]+)`', t, re.S)
            if m:
                parent = m.group(1)
                state = {'commit': -1, 'send': -1}
                pending = {}
                events.append((n, 'fork', parent))
                continue
        if state is None or not isinstance(cont, list):
            continue
        for c in cont:
            if not isinstance(c, dict):
                continue
            if c.get('type') == 'tool_use':
                inp = c.get('input') or {}
                if c.get('name') == 'Bash':
                    cmd = inp.get('command', '')
                    if COMMIT.search(cmd) and '--dry-run' not in cmd:
                        pending[c.get('id')] = n
                elif c.get('name') == 'SendMessage':
                    to = str(inp.get('to', ''))
                    if parent is None or parent in to or to.startswith('local_'):
                        state['send'] = n
                        events.append((n, 'send', to))
            elif c.get('type') == 'tool_result' and c.get('tool_use_id') in pending:
                pending.pop(c.get('tool_use_id'))
                out = text_of(c.get('content'))
                # a successful commit: "[main abc1234] ..." from git commit, "abc1234 ..." from git-commit-own.py,
                # "N files changed", "pushed to origin" or "work commit: abc1234" (output is often cut with tail);
                # help text, an error and "nothing to commit" are not commits
                ok = bool(SHA.search(out))
                if ok:
                    state['commit'] = n
                    events.append((n, 'commit', out[:80].replace('\n', ' ')))
    unreported = state is not None and state['commit'] > state['send']
    return parent, unreported, events


def message(parent):
    to = parent or 'the main session address from the fork reminder'
    return ('fork-report hook: this fork (btw) committed files but has not told the main session after the commit. '
            f'Send it a SendMessage (to: {to}): what changed and why, the commit id and the files - and then end '
            'the turn. If the main session really does not need this, tell the user why in your reply.')


def replay(paths):
    for p in paths:
        try:
            lines = open(p, encoding='utf-8', errors='replace').readlines()
        except OSError:
            continue
        parent, unreported, events = scan(lines)
        if not any(e[1] == 'commit' for e in events):
            continue
        print(os.path.basename(p), 'would block' if unreported else 'would let through', parent)
        for e in events:
            print('   ', e)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == '--replay':
        paths = sys.argv[2:]
        if not paths:
            d = transcripts_dir()
            if not os.path.isdir(d):
                sys.exit(f'no transcripts in {d}: pass transcript files explicitly')
            paths = [os.path.join(d, n) for n in sorted(os.listdir(d)) if n.endswith('.jsonl')]
            paths = [p for p in paths if FORK in open(p, encoding='utf-8', errors='replace').read()]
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
        parent, unreported, _ = scan(f)
    if unreported:
        print(json.dumps({'decision': 'block', 'reason': message(parent)}))


if __name__ == '__main__':
    main()
