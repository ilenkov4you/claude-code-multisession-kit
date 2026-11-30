#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Dated checks that are due - a SessionStart hook.

Convention: when a session plans a check that waits for an event ("after the first survey answers",
"once the first sign-ups arrive"), it writes it in the journal as a checklist item that starts with the
date when the event will have happened:

    - [ ] 2026-12-03 - check the open rate of the welcome email
    - [ ] 3.12 - check ...                 (day.month, the year of the journal file is assumed)
    - [ ] (proposal) Fri 4.12 - ...        (an optional "(proposal)" mark and weekday are allowed)
    - [ ] 3-4.12 - ...                     (a range: the first day counts)

The script scans the journals of the project root and of its top-level subfolders
(`journal/YYYY-MM-DD*.md`, see below) for the last two weeks and prints, for Claude, the open items whose
date has come: folder, file, entry heading and the item itself. An item copied into several entries is
printed once (from the latest file), and an item closed anywhere as "- [x]" with the same text is not
printed. If there is nothing due, it prints nothing.

Why. Without a reminder tied to the date, such checks stay open for days: nobody re-reads old journal
entries, and a hook that only looks for one kind of item (for example retrospectives) misses the rest.

An item dated today is printed too, marked "today": a check for this day should reach a session the
same day.

Settings (environment variables):
  KIT_ROOT          project root; default - the parent of the folder holding this script
  KIT_JOURNAL_DIR   name of the journal folder; default "journal"

Manual run:              python3 scripts/checks-due.py
Check for another day:   python3 scripts/checks-due.py --today 2026-11-28 [--folder <subfolder> | --folder root]
"""
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(os.environ.get('KIT_ROOT') or Path(__file__).resolve().parent.parent)
JOURNAL = os.environ.get('KIT_JOURNAL_DIR', 'journal')
DAYS = 14
LIMIT = 30
NAME = re.compile(r'^(\d{4})-(\d{2})-(\d{2})')
# "- [ ] " + optional "(proposal) " and weekday + a date: "2026-11-26", "26.11", "26.11.2026", "25-26.11"
ITEM = re.compile(
    r'^\s*[-*] \[ \] (?P<text>(?:\(proposal[^)]*\) )?'
    r'(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*\.?,? )?\**'
    r'(?:(?P<iy>\d{4})-(?P<im>\d{1,2})-(?P<id>\d{1,2})'
    r'|(?P<d>\d{1,2})(?:[–-]\d{1,2})?\.(?P<m>\d{1,2})(?:\.(?P<y>\d{4}))?)(?!\d).*)$', re.I)
DONE = re.compile(r'^\s*[-*] \[[xX]\] (?P<text>.*)$')


def key_of(text):
    return re.sub(r'\s+', ' ', text.strip())[:200]


def journals(today, folder=None):
    dirs = [ROOT / JOURNAL] + sorted(p / JOURNAL for p in ROOT.iterdir()
                                     if p.is_dir() and not p.name.startswith(('.', '_')))
    since = today - timedelta(days=DAYS)
    for d in dirs:
        if not d.is_dir():
            continue
        if folder and (d.parent.name != folder and not (folder == 'root' and d.parent == ROOT)):
            continue
        for f in sorted(d.glob('*.md')):
            m = NAME.match(f.name)
            if not m:
                continue
            fdate = date(*map(int, m.groups()))
            if since <= fdate <= today:
                yield d.parent, f, fdate


def item_date(m, fdate):
    try:
        if m.group('iy'):
            return date(int(m.group('iy')), int(m.group('im')), int(m.group('id')))
        if m.group('y'):
            return date(int(m.group('y')), int(m.group('m')), int(m.group('d')))
        d = date(fdate.year, int(m.group('m')), int(m.group('d')))
    except ValueError:
        return None
    # an entry written in December about "5.01" means next year
    if d < fdate - timedelta(days=180):
        d = date(fdate.year + 1, d.month, d.day)
    return d


def main(argv):
    today = date.today()
    folder = None
    if '--today' in argv:
        today = date.fromisoformat(argv[argv.index('--today') + 1])
    if '--folder' in argv:
        folder = argv[argv.index('--folder') + 1]
    found = {}
    closed = set()
    for wdir, f, fdate in journals(today, folder):
        try:
            lines = f.read_text(encoding='utf-8').split('\n')
        except OSError:
            continue
        head = ''
        for line in lines:
            if line.startswith('# '):
                head = line[2:].strip()
            done = DONE.match(line)
            if done:
                closed.add(key_of(done.group('text')))
                continue
            m = ITEM.match(line)
            if not m:
                continue
            due = item_date(m, fdate)
            if not due or due > today:
                continue
            text = m.group('text').strip()
            key = key_of(text)
            name = 'root' if wdir == ROOT else wdir.name
            when = 'today' if due == today else f'since {due.isoformat()}'
            found[key] = (due, f'- {name}, {f.relative_to(ROOT)}, entry "{head[:100]}" ({when}): {text[:300]}')
    rows = [r for k, (_, r) in sorted(found.items(), key=lambda x: x[1][0]) if k not in closed]
    if not rows:
        return
    print('Open journal items whose date has come (checks-due hook). '
          'Mention them briefly in your first reply: what the item is, its date and which folder it belongs to. '
          'If an item is already done, close it in the journal with a link to the result when this session works '
          'in that folder; items of other folders only name. Whether to do a check now is the user\'s call.')
    print('\n'.join(rows[:LIMIT]))
    if len(rows) > LIMIT:
        print(f'... and {len(rows) - LIMIT} more.')


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except Exception:
        sys.exit(0)
