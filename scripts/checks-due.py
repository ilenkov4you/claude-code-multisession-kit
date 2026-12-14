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
    - [ ] 23.12, 12:00 - ...               (a time after the date is fine)

The script scans the journals of the project root and of its top-level subfolders
(`journal/YYYY-MM-DD*.md`) of the last 90 days and prints, for Claude, the open items whose date has come:
folder, file, entry heading and the item itself. An item copied into several entries is printed once (from
the latest file), and an item closed anywhere as "- [x]" with the same text is not printed. If there is
nothing due, it prints nothing.

Why. Without a reminder tied to the date, such checks stay open for days: nobody re-reads old journal
entries, and a hook that only looks for one kind of item (for example retrospectives) misses the rest.
Why 90 days: journal files are selected by the date in their name, and an item written well before its
date ("- [ ] 21.12 - measure", written on 5.12) would drop out of a two-week selection by the day it is due.
The file selection is wide; each item is printed by its own date.

Why the hook tells Claude not to list everything to the user: most dated items are Claude's own checks
(measure, compare, verify). A start-of-session message full of them buries the few items that need the
user's answer, decision or action. So Claude names only those, does or schedules its own checks itself,
and first searches later journal entries for the item's subject - a check that was done but never ticked
off is closed, not reported.

Parsing (which files, what counts as an item, merging and closing) lives in the shared module
journal_items.py next to this script; this hook takes only "- [ ]" items from it.

An item dated today is printed too, marked "today": a check for this day should reach a session the
same day.

Settings (environment variables):
  KIT_ROOT          project root; default - the parent of the folder holding this script
  KIT_JOURNAL_DIR   name of the journal folder; default "journal"

Manual run:              python3 scripts/checks-due.py
Check for another day:   python3 scripts/checks-due.py --today 2026-11-28 [--folder <subfolder> | --folder root]
Another selection start: python3 scripts/checks-due.py --since 2026-12-01
"""
import os
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(os.environ.get('KIT_ROOT') or Path(__file__).resolve().parent.parent)
DAYS = 90
LIMIT = 30


def main(argv):
    if '-h' in argv or '--help' in argv:
        print(__doc__)
        return
    # the shared parser lives next to this script; python3 -I does not put the script's folder on sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import journal_items as ji
    today = date.today()
    folder = since = None
    if '--today' in argv:
        today = date.fromisoformat(argv[argv.index('--today') + 1])
    if '--folder' in argv:
        folder = argv[argv.index('--folder') + 1]
    if '--since' in argv:
        since = date.fromisoformat(argv[argv.index('--since') + 1])
    items, closed = ji.read(ROOT, since or today - timedelta(days=DAYS), today, folder)
    due = [it for it in items if it.kind == ji.POINT and it.due and it.due <= today]
    rows = []
    for it in sorted(ji.merge(due, closed), key=lambda it: it.due):
        when = 'today' if it.due == today else f'since {it.due.isoformat()}'
        rows.append(f'- {it.folder}, {it.file.relative_to(ROOT)}, entry "{it.entry[:100]}" ({when}): {it.text[:300]}')
    if not rows:
        return
    print('Open journal items whose date has come (checks-due hook). '
          'Name to the user only the items that wait for their answer, decision or action: what the item is, its date '
          'and which folder it belongs to. Your own checks (verify, measure, compare) do yourself or decide yourself '
          'when to do them, and do not list them to the user. Before naming any item, search later journal entries of '
          'that folder for its subject (grep by the item\'s words): if the work is done, close the item with a link to '
          'the entry where it was done, commit, and do not mention it.')
    print('\n'.join(rows[:LIMIT]))
    if len(rows) > LIMIT:
        print(f'... and {len(rows) - LIMIT} more.')


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except Exception:
        sys.exit(0)
