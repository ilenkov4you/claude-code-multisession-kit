#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Journal items - one parser for the SessionStart hooks (checks-due.py, retro-due.py) and anything else
that reviews open journal items.

Finds the journal files of the project root and of its top-level subfolders (`journal/YYYY-MM-DD*.md` in
the root and in every top-level folder except those starting with "." or "_") and reads two kinds of open
items, plus the closing "- [x]" items:
- "- [ ]" - a checklist item (`[-*] [ ] ...`, any indentation);
- "Open questions" - a line "- ..." without a checkbox at the start of a line inside a section whose
  heading starts with "Open questions" (retrospectives often record questions to the user this way).
Every item carries: folder, file, line number, the entry ("# ...") and section ("## ...") above it, the
kind, the entry date from the file name, the date at the start of the item if there is one
("2026-11-26 - ...", "26.11 - ...", "(proposal) Fri 27.11 ...", "25-26.11 ..."), and whom it names
(names from the KIT_PEOPLE environment variable, comma-separated, and the "(proposal)" mark).

Merging and closing. The same text (whitespace collapsed, first 200 characters) in several entries is one
item, taken from the latest file; an item whose text stands anywhere in the selection as "- [x]" is closed.
retro-due.py also treats as closed an item to which a result was appended when it was closed
(prefix=True).

Why one module. When every hook parses the journal on its own, they drift apart: one learns a new date
format or a new kind of item and the others keep missing it.

The file name uses an underscore so the hooks can import it. Hooks run as `python3 -I`, and in that mode
Python does not put the script's folder on sys.path: the hook adds it itself.

Settings (environment variables):
  KIT_ROOT          project root; default - the parent of the folder holding this script
  KIT_JOURNAL_DIR   name of the journal folder; default "journal"
  KIT_PEOPLE        names to tag in the "who" column, e.g. "Alex,Sam"; default - none

Commands:
  python3 -I scripts/journal_items.py list [--folder <name|root>] [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--kind item|question]
      open items after merging and closing, tab-separated
  python3 -I scripts/journal_items.py tsv <journal folder> <from YYYY-MM-DD> <to YYYY-MM-DD> <out.tsv>
      all items of both kinds in one journal for a period, without merging or closing, with a grouping hint
      for similar texts - a starting point for reviewing open items by hand or with an agent
"""
import csv
import difflib
import os
import re
import sys
from collections import Counter, namedtuple
from datetime import date, timedelta
from pathlib import Path

JOURNAL = os.environ.get('KIT_JOURNAL_DIR', 'journal')
NAME = re.compile(r'^(\d{4})-(\d{2})-(\d{2})')
ITEM = re.compile(r'^\s*[-*] \[ \] (?P<text>.*)$')
DONE = re.compile(r'^\s*[-*] \[[xX]\] (?P<text>.*)$')
QUESTION = re.compile(r'- (?!\[[ xX]\])(?P<text>.+)')  # from the start of the line, no indentation
OPEN_SECTION = re.compile(r'Open questions', re.I)
# A date at the start of an item: optionally "(proposal...) " and a weekday, asterisks, then "2026-11-26",
# "26.11", "26.11.2026" or "25-26.11". Both ISO and day.month forms are recognised: an item written in one
# form and searched for in the other is never shown.
DATED = re.compile(r'(?:\(proposal[^)]*\) )?(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*\.?,? )?\**'
                   r'(?:(?P<iy>\d{4})-(?P<im>\d{1,2})-(?P<iday>\d{1,2})'
                   r'|(?P<d>\d{1,2})(?:[–-]\d{1,2})?\.(?P<m>\d{1,2})(?:\.(?P<y>\d{4}))?)(?!\d)', re.I)
# An item about a retrospective: "Retro on ...", "Retrospective on ...", "(proposal) Retro ...",
# "Extend the retro on <task> with work after ...". Words that merely start with "retro" (retroactive) are not.
RETRO = re.compile(r'(?:\(proposal[^)]*\) )?(?:Extend (?:the )?)?retro(?:spective)?\b', re.I)
WHO = [(n.strip(), re.compile(r'\b' + re.escape(n.strip()) + r'\b', re.I))
       for n in os.environ.get('KIT_PEOPLE', '').split(',') if n.strip()] \
    + [('proposal', re.compile(r'\(proposal', re.I))]
POINT = 'item'
QUEST = 'question'

Item = namedtuple('Item', 'folder fdir file fdate line entry section kind text raw due who')
Item.__doc__ = ('An open item: folder name, folder path, file, entry date from the file name, line number, entry, '
                'section, kind (POINT or QUEST), text stripped, text as in the line, date at the start of the item '
                'or None, whom it names (a tuple of names from WHO).')


def default_root():
    return Path(os.environ.get('KIT_ROOT') or Path(__file__).resolve().parent.parent)


def folder_name(root, fdir):
    return 'root' if fdir == root else fdir.name


def key_of(text):
    return re.sub(r'\s+', ' ', text.strip())[:200]


def who_of(text):
    return tuple(k for k, rx in WHO if rx.search(text))


def item_due(raw, fdate):
    """The date at the start of an item, or None. The year comes from the entry date; "5.01" in December is next year."""
    m = DATED.match(raw)
    if not m:
        return None
    try:
        if m.group('iy'):
            return date(int(m.group('iy')), int(m.group('im')), int(m.group('iday')))
        if m.group('y'):
            return date(int(m.group('y')), int(m.group('m')), int(m.group('d')))
        d = date(fdate.year, int(m.group('m')), int(m.group('d')))
    except ValueError:
        return None
    if d < fdate - timedelta(days=180):
        d = date(fdate.year + 1, d.month, d.day)
    return d


def dated_files(jdir, since=None, until=None):
    """Journal files with a date in the name (`YYYY-MM-DD.md`, `YYYY-MM-DD-<suffix>.md`) in the period: (file, date)."""
    for f in sorted(jdir.glob('*.md')):
        m = NAME.match(f.name)
        if not m:
            continue
        try:
            fdate = date(*map(int, m.groups()))
        except ValueError:
            continue
        if (since and fdate < since) or (until and fdate > until):
            continue
        yield f, fdate


def journal_dirs(root, folder=None):
    """Journals of the root and of top-level subfolders: (folder, journal folder). folder - a subfolder name or "root"."""
    dirs = [root / JOURNAL] + sorted(p / JOURNAL for p in root.iterdir()
                                     if p.is_dir() and not p.name.startswith(('.', '_')))
    for d in dirs:
        if not d.is_dir():
            continue
        if folder and (d.parent.name != folder and not (folder == 'root' and d.parent == root)):
            continue
        yield d.parent, d


def scan_file(f, fdate, folder='', fdir=None):
    """Items of one file: an Item for every open item and a text string for every "- [x]"."""
    entry = sec = ''
    lines = f.read_text(encoding='utf-8', errors='replace').split('\n')
    for n, line in enumerate(lines, 1):
        if line.startswith('# '):
            entry, sec = line[2:].strip(), ''
        elif line.startswith('## '):
            sec = line[3:].strip()
        elif line.startswith('#'):
            sec = line.lstrip('#').strip()
        done = DONE.match(line)
        if done:
            yield done.group('text')
            continue
        m = ITEM.match(line)
        kind = POINT
        if not m and OPEN_SECTION.match(sec):
            m, kind = QUESTION.match(line), QUEST
        if not m:
            continue
        raw = m.group('text')
        text = raw.strip()
        yield Item(folder, fdir, f, fdate, n, entry, sec, kind, text, raw, item_due(raw, fdate), who_of(text))


def read(root=None, since=None, until=None, folder=None):
    """All open items of the root and subfolder journals for the period, and the keys of closed "- [x]" items.

    Returns (items, closed): items - a list of Item in journal order (root, subfolders alphabetically, files by
    date), not merged; closed - the set of key_of(text) of the "- [x]" lines in the same files."""
    root = root or default_root()
    items, closed = [], set()
    for fdir, jdir in journal_dirs(root, folder):
        name = folder_name(root, fdir)
        for f, fdate in dated_files(jdir, since, until):
            try:
                for x in scan_file(f, fdate, name, fdir):
                    if isinstance(x, Item):
                        items.append(x)
                    else:
                        closed.add(key_of(x))
            except OSError:
                continue
    return items, closed


def is_closed(key, closed, prefix=False):
    if prefix:
        return any(c.startswith(key) for c in closed)
    return key in closed


def merge(items, closed=(), prefix=False):
    """Merging and closing: one item per text - the latest one in the journals, in the place of the first;
    items closed as "- [x]" with the same text (prefix=True - with the same beginning) are dropped."""
    found = {}
    for it in items:
        found[key_of(it.text)] = it
    return [it for k, it in found.items() if not is_closed(k, closed, prefix)]


def tsv(jdir, d1, d2, out):
    """All items of one journal for a period, with a grouping hint, as a TSV file."""
    rows = []
    for f, fdate in dated_files(Path(jdir), date.fromisoformat(d1), date.fromisoformat(d2)):
        rows += [x for x in scan_file(f, fdate) if isinstance(x, Item)]

    # grouping hint: a shared long number (8+ digits: an order, a ticket, an object id) or a similar text (difflib > 0.7)
    def text(it):
        return ('(open question, not a checklist item) ' if it.kind == QUEST else '') + it.text

    def norm(t):
        return re.sub(r'[^\w ]', '', t.lower())[:160]

    def ids(t):
        return set(re.findall(r'\b\d{8,}\b', t))

    def similar(a, b):
        # real_quick_ratio and quick_ratio are upper bounds of ratio: same result, many times faster
        sm = difflib.SequenceMatcher(None, a, b)
        return sm.real_quick_ratio() > 0.7 and sm.quick_ratio() > 0.7 and sm.ratio() > 0.7

    texts = [text(r) for r in rows]
    norms = [norm(t) for t in texts]
    nums = [ids(t) for t in texts]
    grp = []
    for i in range(len(rows)):
        for g in grp:
            h = g[0]
            if nums[i] & nums[h] or similar(norms[i], norms[h]):
                g.append(i)
                break
        else:
            grp.append([i])
    with open(out, 'w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh, delimiter='\t')
        w.writerow(['group', 'file', 'line', 'entry', 'section', 'who', 'text'])
        for k, g in enumerate(grp, 1):
            for i in g:
                r = rows[i]
                w.writerow([k, r.file.name, r.line, r.entry, r.section, ','.join(r.who) or '-', texts[i]])
    print(f'items {len(rows)}, groups {len(grp)}')
    # items per entry: shows which entries to read first
    for (f, e), n in sorted(Counter((r.file.name, r.entry) for r in rows).items()):
        print(f'{n:3} {f} | {e[:90]}')


def listing(argv):
    def opt(name):
        return argv[argv.index(name) + 1] if name in argv else None
    root = default_root()
    since, until = opt('--since'), opt('--until')
    kind = {'item': POINT, 'question': QUEST}.get(opt('--kind'))
    items, closed = read(root, since and date.fromisoformat(since), until and date.fromisoformat(until), opt('--folder'))
    w = csv.writer(sys.stdout, delimiter='\t')
    w.writerow(['folder', 'file', 'line', 'entry', 'section', 'kind', 'entry date', 'item date', 'who', 'text'])
    for it in merge(items, closed):
        if kind and it.kind != kind:
            continue
        w.writerow([it.folder, it.file.relative_to(root), it.line, it.entry, it.section, it.kind, it.fdate,
                    it.due or '', ','.join(it.who) or '-', it.text])


if __name__ == '__main__':
    args = sys.argv[1:]
    if args[:1] == ['tsv'] and len(args) == 5:
        tsv(*args[1:])
    elif args[:1] == ['list']:
        listing(args[1:])
    else:
        print(__doc__[__doc__.index('Commands:'):].rstrip())
        sys.exit(0 if args[:1] in (['-h'], ['--help']) else 1)
