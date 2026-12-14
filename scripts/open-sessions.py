#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unarchived Claude Code sessions on this Mac - in every organization of the Claude desktop app.

The app's sidebar shows only the sessions of the organization the app is in right now (for example a
personal account and a Team account). The session files of all organizations stay on disk, so this script
sees them from any organization and shows what is left in the other one: title, last activity and the
summary of the last turn. Use it before and after switching organizations, so that sessions waiting for
your answer do not get lost.

Usage: python3 scripts/open-sessions.py            - all organizations
       python3 scripts/open-sessions.py --other    - only the organizations the app is not in now
       python3 scripts/open-sessions.py --days 3   - only sessions active within 3 days
       python3 scripts/open-sessions.py --hook     - SessionStart hook: sessions of other organizations
           active within 3 days that wait for the user's answer or a check; prints nothing if there are none

Organization names: the KIT_ORG_NAMES environment variable, "uuid=Personal,uuid=Team"; otherwise the
first 8 characters of the organization id.

Relies on the app's internal files (~/Library/Application Support/Claude/claude-code-sessions/<account>/
<organization>/local_*.json and their fields isArchived, lastActivityAt, title, postTurnSummary); if the
app changes them, the script finds nothing.
"""
import argparse
import datetime
import glob
import json
import os

BASE = os.path.expanduser('~/Library/Application Support/Claude')
SESSIONS = os.path.join(BASE, 'claude-code-sessions')
WAITING = ('blocked', 'review_ready')


def org_names():
    names = {}
    for pair in os.environ.get('KIT_ORG_NAMES', '').split(','):
        uuid, _, name = pair.partition('=')
        if uuid.strip() and name.strip():
            names[uuid.strip()] = name.strip()
    return names


def current_org():
    """This session's organization: the app's environment variable, otherwise the folder of the newest session file."""
    if os.environ.get('CLAUDE_CODE_ORGANIZATION_UUID'):
        return os.environ['CLAUDE_CODE_ORGANIZATION_UUID']
    files = glob.glob(os.path.join(SESSIONS, '*', '*', 'local_*.json'))
    if not files:
        return None
    newest = max(files, key=os.path.getmtime)
    return os.path.basename(os.path.dirname(newest))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--other', action='store_true', help='only the organizations the app is not in now')
    ap.add_argument('--days', type=float, default=0, help='only sessions active within this many days')
    ap.add_argument('--hook', action='store_true', help='SessionStart hook mode')
    args = ap.parse_args()
    if args.hook:
        args.other, args.days = True, args.days or 3
    try:
        account = json.load(open(os.path.join(BASE, 'config.json')))['lastKnownAccountUuid']
    except Exception:
        account = '*'
    names = org_names()
    cur = current_org()
    since = 0
    if args.days:
        since = (datetime.datetime.now() - datetime.timedelta(days=args.days)).timestamp() * 1000
    for org_dir in sorted(glob.glob(os.path.join(SESSIONS, account, '*'))):
        org = os.path.basename(org_dir)
        if args.other and org == cur:
            continue
        rows = []
        for f in glob.glob(os.path.join(org_dir, 'local_*.json')):
            try:
                d = json.load(open(f))
            except Exception:
                continue
            if d.get('isArchived'):
                continue
            last = d.get('lastActivityAt') or d.get('createdAt') or 0
            if last < since:
                continue
            s = d.get('postTurnSummary') or {}
            status = s.get('status_category') or ''
            detail = s.get('needs_action') or s.get('status_detail') or ''
            if args.hook and status not in WAITING:
                continue
            rows.append((last, d.get('title') or '(untitled)', status, detail, d.get('sessionId')))
        if not rows:
            continue
        name = names.get(org, org[:8])
        mark = ' - the app is here now' if org == cur else ''
        if args.hook:
            print(f'Claude Code sessions of another organization ({name}) that wait for the user\'s answer or a check, '
                  'active within 3 days (open-sessions hook). They cannot be opened from here: name to the user those '
                  'that wait for their answer, and say they can be continued by switching the app to that organization '
                  'or by a new session with a continuation brief. Full list - python3 scripts/open-sessions.py --other.')
        else:
            print(f'## {name}{mark}: {len(rows)} unarchived')
        for last, title, status, detail, sid in sorted(rows, reverse=True):
            when = datetime.datetime.fromtimestamp(last / 1000).strftime('%Y-%m-%d %H:%M')
            line = f'- {when} "{title}"'
            if status:
                line += f' [{status}]'
            if detail:
                line += f': {detail[:200]}'
            print(line + f'  ({sid})')
        print()


if __name__ == '__main__':
    main()
