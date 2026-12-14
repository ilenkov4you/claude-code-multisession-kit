#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Open retrospectives - a SessionStart hook.

Convention: a session that hands a task over to another session (or that finishes a multi-session
task) writes a checklist item about the retrospective in the "Next" part of its journal entry:

    - [ ] Retro on <task> after the session "<name>" ends
    - [ ] (proposal) Retrospective on <task> after the launch
    - [ ] Extend the retro on <task> with work after 2026-11-23 00:40

The script scans the journals of the project root and of its top-level subfolders
(`journal/YYYY-MM-DD*.md`) of the last 90 days and prints these open items for Claude: folder, file, entry
heading and the item itself. An item copied into several entries is printed once (from the latest file),
and an item closed anywhere as "- [x]" with the same text - or with the same text plus a result appended
at the end, as people often do when closing - is not printed. If there are none, it prints nothing: a
session start must never stumble on a hook.

Why. A retrospective proposed at the end of a long chain of sessions is easily lost: the next sessions
do not re-read old entries, and the item stays open for days. Why 90 days: an item with the condition
"after the launch" must not vanish after a week while the launch has not happened yet. Make the condition
an event the user will notice (the end of a named session, a launch, a date), not an ongoing activity that
never ends.

Why the hook tells Claude not to list the items to the user: a retrospective is Claude's own work. Whether
to run it now is decided by the session (by the retro skill, as a background agent), and the user sees the
result, not a list of pending reviews.

Parsing (which files, what counts as an item, merging and closing) lives in the shared module
journal_items.py next to this script; this hook takes only "- [ ]" items from it.

Settings (environment variables):
  KIT_ROOT          project root; default - the parent of the folder holding this script
  KIT_JOURNAL_DIR   name of the journal folder; default "journal"

Manual run:              python3 scripts/retro-due.py
Another selection start: python3 scripts/retro-due.py --since 2026-12-01
"""
import os
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(os.environ.get('KIT_ROOT') or Path(__file__).resolve().parent.parent)
DAYS = 90
LIMIT = 30  # item lines in the output, as in checks-due


def main(argv):
    if '-h' in argv or '--help' in argv:
        print(__doc__)
        return
    # the shared parser lives next to this script; python3 -I does not put the script's folder on sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import journal_items as ji
    since = date.today() - timedelta(days=DAYS)
    if '--since' in argv:
        since = date.fromisoformat(argv[argv.index('--since') + 1])
    items, closed = ji.read(ROOT, since)
    retro = [it for it in items if it.kind == ji.POINT and ji.RETRO.match(it.raw)]
    rows = [f'- {it.folder}, {it.file.relative_to(ROOT)}, entry "{it.entry[:120]}": {it.text[:300]}'
            for it in ji.merge(retro, closed, prefix=True)]
    if not rows:
        return
    print(f'Open retrospectives in the journals since {since.isoformat()} (retro-due hook). '
          'Do not list them to the user: they are your own work. An item whose condition has come or is not set '
          '("after the session ... ends", "after the launch") can be run now by the retro skill - decide yourself '
          'whether to run it now; skip items whose condition has not come yet. '
          'Close an item that is already done in the journal with a link to the result.')
    print('\n'.join(rows[:LIMIT]))
    if len(rows) > LIMIT:
        print(f'... and {len(rows) - LIMIT} more: python3 -I scripts/journal_items.py list shows all open items.')


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except Exception:
        sys.exit(0)
