#!/usr/bin/env python3
"""Open retrospectives - a SessionStart hook.

Convention: a session that hands a task over to another session (or that finishes a multi-session
task) writes a checklist item about the retrospective in the "Next" part of its journal entry:

    - [ ] Retro on <task> after the session "<name>" ends
    - [ ] (proposal) Retrospective on <task> after the launch
    - [ ] Extend the retro on <task> with work after 2026-11-23 00:40

The script scans the journals of the project root and of its top-level subfolders
(`journal/YYYY-MM-DD*.md`) for the last seven days and prints these open items for Claude: folder, file,
entry heading and the item itself. If there are none, it prints nothing: a session start must never
stumble on a hook.

Why. A retrospective proposed at the end of a long chain of sessions is easily lost: the next sessions
do not re-read old entries, and the item stays open for days. The hook also asks Claude to name each
item's condition, because an item whose condition has not come yet ("after the launch") is "planned for
later", not "overdue". Make the condition an event the user will notice (the end of a named session, a
launch, a date), not an ongoing activity that never ends.

Settings (environment variables):
  KIT_ROOT          project root; default - the parent of the folder holding this script
  KIT_JOURNAL_DIR   name of the journal folder; default "journal"

Manual run: python3 scripts/retro-due.py
"""
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(os.environ.get('KIT_ROOT') or Path(__file__).resolve().parent.parent)
JOURNAL = os.environ.get('KIT_JOURNAL_DIR', 'journal')
DAYS = 7
# the item starts with a retrospective: "Retro ...", "Retrospective ...", "(proposal) Retro ...",
# "Extend the retro on <task> with work after ..."
ITEM = re.compile(r'^\s*[-*] \[ \] ((?:\(proposal\) )?(?:Extend (?:the )?)?retro.*)$', re.I)
NAME = re.compile(r'^(\d{4})-(\d{2})-(\d{2})')


def journals():
    dirs = [ROOT / JOURNAL] + sorted(p / JOURNAL for p in ROOT.iterdir()
                                     if p.is_dir() and not p.name.startswith(('.', '_')))
    since = date.today() - timedelta(days=DAYS)
    for d in dirs:
        if not d.is_dir():
            continue
        for f in sorted(d.glob('*.md')):
            m = NAME.match(f.name)
            if m and date(*map(int, m.groups())) >= since:
                yield d.parent, f


def main():
    found = []
    for folder, f in journals():
        try:
            lines = f.read_text(encoding='utf-8').split('\n')
        except OSError:
            continue
        head = ''
        for line in lines:
            if line.startswith('# '):
                head = line[2:].strip()
            m = ITEM.match(line)
            if m:
                name = 'root' if folder == ROOT else folder.name
                text = m.group(1).strip()
                found.append(f'- {name}, {f.relative_to(ROOT)}, entry "{head[:120]}": {text[:300]}')
    if not found:
        return
    print('Open retrospectives for the last week (retro-due hook). '
          'Mention them briefly in your first reply: which task and where the item is. '
          'For each item name its condition in the item\'s own words ("after the session ... ends", '
          '"after the launch") and the "(proposal)" mark if present. Call an item whose condition has not '
          'come yet "planned for later", not "open". Whether to run a retrospective now is the user\'s call; '
          'close an item that is already done in the journal with a link to the result.')
    print('\n'.join(found))


if __name__ == '__main__':
    try:
        main()
    except Exception:
        sys.exit(0)
