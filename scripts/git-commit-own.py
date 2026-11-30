#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Commit only this session's own changes when several Claude Code sessions work in one repository.

Why. Sessions in one folder share one git index (the list of what goes into the next commit). If two
sessions stage their versions of a shared file (a status file, a journal), the last one overwrites the
first, and one session's commit carries the other session's edits while losing its own. This script
never touches the shared index: it builds the commit in a temporary index from the latest committed
version of the files plus this session's changes, and moves the branch only if nobody moved it in the
meantime; otherwise it rebuilds.

  python3 -I git-commit-own.py <repo folder> -m "message" \\
      [--file path ...]         own files as a whole: new files or files only this session edits;
                                the flag can be repeated and the files add up; a symlink (including
                                one to a folder) is committed as a link, not as a copy; a file deleted
                                on disk is removed from the commit (for a rename pass both the old and
                                the new path via --file); a skill or agent (.claude/skills/,
                                .claude/agents/) that already exists in the last commit, and a journal
                                file that already exists there, are taken only with --whole
      [--whole]                 allow --file for a skill, agent or journal that only this session edits
      [--edits edits.json]      shared files, only your own edits: {"path": [["before", "after"], ...]}
      [--push]                  push to origin after committing
      [--dry-run]               show what would go into the commit and change nothing
      [--same-message]          allow a message whose first line equals that of the last commit or of
                                any branch commit from the last two hours

Paths are relative to the repository folder. A "before -> after" edit is applied to the file's version
in the last commit: "before" must occur there exactly once (an insertion is "anchor" -> "new text +
anchor"). If the file is not in the last commit yet (a new shared journal that already holds other
sessions' uncommitted sections), the edits are applied to empty text: [["", "my section"]] commits only
your own section.

When is an edit already done (and skipped)? An insertion (the "before" anchor lies entirely inside
"after") is done when "after" is already in the last commit. A replacement is done only when "before"
is gone from the last commit and "after" is there: a short "after" may already occur elsewhere in the
file, so its presence alone proves nothing. A deletion ("before" -> "" or "before" -> a part of it) is
done when "before" is gone from the last commit. Every "after" must also be in the file on disk, and a
deleted "before" must not be there any more: this catches typos in the edits.

Insert at the start of a file: "before" = "^". [["^", "my section\\n\\n"]] puts "after" first in the
version from the last commit and checks only "after" on disk. Use it to commit your own journal entry
that sits above other sessions' uncommitted entries: an ordinary anchor does not work there, because on
disk other sessions' text lies between your section and the anchor.

Insert at the end of a file: "before" = "$". [["$", "\\nmy section\\n"]] appends "after" to the version
from the last commit and checks only "after" on disk. Use it for your own entry at the end of a file,
after other sessions' uncommitted sections.

If the first non-empty line of a "^" or "$" insertion is a heading ("# ...") that is already in the last
commit, the script stops: another session's commit has already carried your entry, and the insertion
would create a second copy. Commit your entry as a "before -> after" replacement against its version in
the last commit instead.

A long message comes from a file: -m @message.txt. Put Co-Authored-By trailers into the message itself.

If the first line of the message equals that of the last commit or of any commit of the branch in the
last two hours, the script stops: the message file was probably not updated (for example, the command
that writes it failed). Two hours, and not only the last commit, because with neighbouring sessions the
last commit is often someone else's. To repeat a message on purpose, pass --same-message.

A skill or agent that already exists in the last commit is not taken via --file unless --whole is given:
several sessions often edit such files at once, and committing the whole file would carry other
sessions' lines. Commit your own edits via --edits; a new skill file or a symlink is taken via --file as
usual.

A journal file (any file inside a folder named "journal"; set another name with the KIT_JOURNAL_DIR
environment variable) that already exists in the last commit is not taken via --file without --whole
either: several sessions write to a shared journal, and the whole file would carry their unfinished
entries.
"""
import argparse, json, os, subprocess, sys, tempfile, time, unicodedata

JOURNAL = unicodedata.normalize('NFC', os.environ.get('KIT_JOURNAL_DIR', 'journal'))


def git(repo, *args, inp=None, env=None, check=True):
    # core.quotepath=off: without it git prints non-ASCII paths as quoted octal escapes, the script does
    # not recognise its own path in the shared index, and the entry of a file the commit deleted stays
    # there (git status shows it as staged "AD", and a later pull stops).
    r = subprocess.run(['git', '-c', 'core.quotepath=off', '-C', repo, *args], input=inp,
                       capture_output=True, env=env)
    if check and r.returncode != 0:
        sys.exit(f'git {" ".join(args[:3])}...: {r.stderr.decode("utf-8", "replace").strip()}')
    return r


def out(repo, *args, **kw):
    return git(repo, *args, **kw).stdout.decode('utf-8').strip()


def mode_at(repo, rev, path):
    s = git(repo, 'ls-tree', rev, '--', path, check=False).stdout.decode().split()
    return s[0] if s else '100644'


def blob_at(repo, rev, path):
    r = git(repo, 'rev-parse', '--verify', '-q', f'{rev}:{path}', check=False)
    return r.stdout.decode().strip() if r.returncode == 0 else None


def heading_dup(path, n, text, new):
    """A "^"/"$" insertion whose heading is already in the last commit would be a second copy."""
    first = next((l for l in new.splitlines() if l.strip()), '')
    if first.startswith('#') and first in text.splitlines():
        sys.exit(f'{path}, edit {n}: the heading "{first}" is already in the last commit - '
                 'another commit has carried the entry there, and the insertion would make a second copy. '
                 'Commit your entry as a "before -> after" replacement against its version in the last commit')


def apply_edits(path, text, edits, disk):
    for n, (old, new) in enumerate(edits, 1):
        if new not in disk:
            sys.exit(f'{path}, edit {n}: "after" is not in the file on disk - check the edits')
        if old in ('^', '$') and new not in text:
            heading_dup(path, n, text, new)
        if old == '^':
            # Insert at the start: on disk your "after" may stand above other sessions' uncommitted
            # sections, so no anchor from the last commit is needed.
            if new in text:
                print(f'  {path}, edit {n}: already in the last commit, skipping')
            else:
                text = new + text
            continue
        if old == '$':
            # Insert at the end: on disk your lines may follow other sessions' uncommitted sections,
            # and the last commit has no anchor for them.
            if new in text:
                print(f'  {path}, edit {n}: already in the last commit, skipping')
            else:
                if text and not text.endswith('\n'):
                    text += '\n'
                text = text + new
            continue
        if new != old and new in old:
            # Deletion (empty "after") or shortening: "after" is in the text before the edit too,
            # so the edit counts as done only when "before" is gone.
            if old in disk:
                sys.exit(f'{path}, edit {n}: a deletion, but "before" is still in the file on disk - check the edits')
            done = old not in text
        elif old in new:
            done = new in text  # an insertion keeps its anchor in the text after the edit
        else:
            # Replacement: a short "after" may already stand elsewhere in the file,
            # so the edit counts as done only when "before" is gone from the last commit.
            done = old not in text and new in text
        if done:
            print(f'  {path}, edit {n}: already in the last commit, skipping')
            continue
        c = text.count(old)
        if c != 1:
            sys.exit(f'{path}, edit {n}: "before" occurs {c} times in the last commit, exactly 1 is required')
        text = text.replace(old, new)
    return text


def build(repo, old, files, edits, env):
    git(repo, 'read-tree', old, env=env)
    for p in files:
        full = os.path.join(repo, p)
        if os.path.islink(full):
            # A symlink is committed as a link: mode 120000 and the path it points to,
            # not as a copy of the file (and a link to a folder works too).
            mode = '120000'
            b = out(repo, 'hash-object', '-w', '--stdin', inp=os.readlink(full).encode('utf-8'))
            # remove the folder the link replaced from the commit, otherwise git refuses to put the link there
            git(repo, 'update-index', '--replace', '--add', '--cacheinfo', f'{mode},{b},{p}', env=env)
            continue
        elif os.path.isfile(full):
            mode = '100755' if os.access(full, os.X_OK) else '100644'
            b = out(repo, 'hash-object', '-w', '--', p)
        elif not os.path.lexists(full) and blob_at(repo, old, p) is not None:
            # The file was deleted on disk: remove it from the commit too. For a rename pass both
            # paths via --file: the new one is added, the old one removed.
            git(repo, 'update-index', '--force-remove', '--', p, env=env)
            continue
        else:
            sys.exit(f'no such file: {p}')
        git(repo, 'update-index', '--add', '--cacheinfo', f'{mode},{b},{p}', env=env)
    for p, ed in edits.items():
        if not os.path.isfile(os.path.join(repo, p)):
            sys.exit(f'no such file: {p}')
        # The file is not in the last commit: apply the edits to empty text, so your part of a new
        # shared file is committed without other sessions' sections.
        text = (git(repo, 'show', f'{old}:{p}').stdout.decode('utf-8')
                if blob_at(repo, old, p) is not None else '')
        disk = open(os.path.join(repo, p), encoding='utf-8').read()
        new = apply_edits(p, text, ed, disk)
        b = out(repo, 'hash-object', '-w', '--stdin', inp=new.encode('utf-8'))
        git(repo, 'update-index', '--add', '--cacheinfo', f'100644,{b},{p}', env=env)
    return out(repo, 'write-tree', env=env)


def sync_shared_index(repo, old, new, paths):
    """The shared index still holds the old version of the path - put the new one there, otherwise
    git status shows a "revert" as staged. If another session has staged its own version, leave it."""
    for p in paths:
        rows = [x.split(None, 3) for x in out(repo, 'ls-files', '-s', '--', p).splitlines()]
        exact = [r for r in rows if r[3] == p]
        cur = exact[0][1] if exact else None
        b, mode = blob_at(repo, new, p), mode_at(repo, new, p)
        if b is None:
            # The commit deleted the file: remove it from the shared index if its previous version is there.
            if cur is not None and cur == blob_at(repo, old, p):
                git(repo, 'update-index', '--force-remove', '--', p, check=False)
            continue
        under = [r for r in rows if r[3] != p]  # files of a folder that a symlink replaced in the commit
        if under and mode == '120000':
            was = {r[3]: r[2] for r in (x.split(None, 3) for x in
                   out(repo, 'ls-tree', '-r', old, '--', p).splitlines())}
            same = all(was.get(r[3]) == r[1] for r in under)
            cur = None if same else 'foreign'
        if cur in (None, blob_at(repo, old, p)):
            for _ in range(10):
                r = git(repo, 'update-index', '--replace', '--add', '--cacheinfo', f'{mode},{b},{p}',
                        check=False)
                if r.returncode == 0:
                    break
                time.sleep(3)
            else:
                print(f'  the shared index is locked, {p} was not updated there: git status will show it as staged')
        else:
            print(f'  the shared index holds another session\'s staged version of {p} - leaving it alone')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('repo')
    ap.add_argument('-m', required=True)
    # extend: both "--file a b" and "--file a --file b" give both files (a repeated flag must not drop the earlier one)
    ap.add_argument('--file', nargs='*', action='extend', default=[])
    ap.add_argument('--edits')
    ap.add_argument('--push', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--same-message', action='store_true')
    ap.add_argument('--whole', action='store_true')
    a = ap.parse_args()
    a.file = [f.rstrip('/') for f in a.file]  # ".claude/skills/retro/" is the symlink itself, not the folder behind it
    repo = out(os.path.abspath(a.repo), 'rev-parse', '--show-toplevel')
    if not a.whole:
        shared = [p for p in a.file
                  if os.path.normpath(p).startswith(('.claude/skills/', '.claude/agents/'))
                  and os.path.isfile(os.path.join(repo, p)) and not os.path.islink(os.path.join(repo, p))
                  and blob_at(repo, 'HEAD', os.path.normpath(p)) is not None]
        if shared:
            sys.exit('a skill or agent already in the last commit may be edited by several sessions: '
                     + ', '.join(shared) + '. Commit your own edits via --edits ("before -> after"); '
                     'if only this session edits the file (it created it today), pass --whole')
        journals = [p for p in a.file
                    if JOURNAL in unicodedata.normalize('NFC', os.path.normpath(p)).split(os.sep)[:-1]
                    and os.path.isfile(os.path.join(repo, p))
                    and blob_at(repo, 'HEAD', os.path.normpath(p)) is not None]
        if journals:
            sys.exit('a journal already in the last commit is shared by several sessions: '
                     + ', '.join(journals) + '. Commit your own entry via --edits (insertion "^" or "$", '
                     'or a "before -> after" edit); if only this session edits the journal, pass --whole')
    msg = open(a.m[1:], encoding='utf-8').read() if a.m.startswith('@') else a.m
    edits = json.load(open(a.edits, encoding='utf-8')) if a.edits else {}
    if not a.file and not edits:
        sys.exit('nothing to commit: no --file and no --edits')
    branch = out(repo, 'symbolic-ref', '--short', 'HEAD')
    first = msg.strip().split('\n')[0].strip()
    # the last commit and every branch commit of the last two hours: with neighbouring sessions the last one is often someone else's
    recent = out(repo, 'log', '--since=2 hours ago', '--format=%h %s').splitlines()
    recent.append(out(repo, 'log', '-1', '--format=%h %s'))
    same = [r.split(' ', 1)[0] for r in recent if r.split(' ', 1)[1:] == [first]]
    if same and not a.same_message:
        sys.exit(f'the first line of the message ("{first}") is the same as in commit {same[0]} (the last one or '
                 'within two hours): the message file was probably not updated. Check it; if this is intended, '
                 'pass --same-message')
    tmp = tempfile.mkdtemp()
    env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, 'index'))
    for attempt in range(1, 6):
        old = out(repo, 'rev-parse', 'HEAD')
        tree = build(repo, old, a.file, edits, env)
        if tree == out(repo, 'rev-parse', f'{old}^{{tree}}'):
            print('nothing to commit: all of this is already in the last commit')
            return
        if a.dry_run:
            print(out(repo, 'diff', '--stat', old, tree))
            return
        new = out(repo, 'commit-tree', tree, '-p', old, inp=msg.encode('utf-8'))
        if git(repo, 'update-ref', f'refs/heads/{branch}', new, old, check=False).returncode == 0:
            break
        print(f'another session moved the branch meanwhile, rebuilding (attempt {attempt})')
        time.sleep(2)
    else:
        sys.exit('could not commit in 5 attempts')
    sync_shared_index(repo, old, new, list(a.file) + list(edits))
    print(out(repo, 'log', '--oneline', '-1', new))
    print(out(repo, 'diff', '--stat', old, new))
    if a.push:
        r = git(repo, 'push', '-q', 'origin', branch, check=False)
        print(f'pushed to origin/{branch}' if r.returncode == 0 else
              'not pushed: ' + r.stderr.decode('utf-8', 'replace').strip())


if __name__ == '__main__':
    main()
