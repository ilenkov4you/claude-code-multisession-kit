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
                                a folder means all its files except those ignored by .gitignore;
                                the flag can be repeated and the files add up; a symlink (including
                                one to a folder) is committed as a link, not as a copy; a file deleted
                                on disk is removed from the commit (for a rename pass both the old and
                                the new path via --file); a skill or agent (.claude/skills/,
                                .claude/agents/) that already exists in the last commit, and a journal
                                file that already exists there, are taken only with --whole
      [--whole]                 allow --file for a skill, agent or journal that only this session edits
      [--edits edits.json]      shared files, only your own edits: {"path": [["before", "after"], ...]}
      [--push]                  push to origin after committing; if the remote rejects the push,
                                merge with the remote commits without stash (see below)
      [--push-only]             commit nothing, only push the way --push does (after a rejection,
                                once other sessions' changes are committed); -m is not needed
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
The same check runs after any edits to a file in the journal folder: if an entry heading ("# ...") stands
in the result twice and less often in the last commit, the script stops. Why: a "before -> after"
replacement built from the file on disk can carry a second copy of a neighbouring session's entry.

A long message comes from a file: -m @message.txt. Put Co-Authored-By trailers into the message itself.

Pushing after a rejection. If the remote already has commits this folder does not (another person or a
neighbouring session pushed theirs), --push does not stop at git's "git pull" hint: the script fetches
them (`git fetch`), merges them with its own commit without touching the working files
(`git merge-tree --write-tree`, git 2.38 or newer), fast-forwards the branch to the merge commit
(`git merge --ff-only`) and pushes again. The fast-forward changes on disk only the files that changed on
the remote, and git refuses it if those files hold uncommitted edits; the script then names the files and
changes nothing. If your commit and the remote commits edit the same lines, the script also changes
nothing and names the files. Never stash: a stash hides the uncommitted edits of every session in the
folder. To push later, once those edits are committed, use --push-only.

The last line of the output is "work commit: <hash>"; after a merge, the line before it is
"merge <hash> - not the work commit". Report the commit number to people only from that line: after a
merge `git log -1` shows the merge, and piping the output through `tail` can cut the line off.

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
entries. Only .md files count as journal entries: a helper file of another type in the journal folder is
taken as usual.

With --whole a journal is checked too: the script compares the file on disk with the last commit and names
the entries ("# ...") that changed; if more than one changed, it stops and asks you to commit via --edits.
Why: --whole is meant for "only this session edits this journal", and a second changed entry is usually
another session's unfinished one.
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
    # errors='replace': git diff --stat can cut a long non-ASCII path in the middle of a character, and
    # strict decoding would crash the script after the commit was already made, before the push.
    return git(repo, *args, **kw).stdout.decode('utf-8', 'replace').strip()


def in_journal(path):
    return JOURNAL in unicodedata.normalize('NFC', os.path.normpath(path)).split(os.sep)[:-1]


def expand_dirs(repo, paths):
    """A folder in --file means all its files: new and modified on disk, except those git ignores
    (.gitignore), plus files of the folder from the last commit that were deleted on disk.
    A symlink to a folder stays a symlink."""
    res = []
    for p in paths:
        full = os.path.join(repo, p)
        if os.path.isdir(full) and not os.path.islink(full):
            inside = set(out(repo, 'ls-files', '-co', '--exclude-standard', '--', p).splitlines())
            inside |= set(out(repo, 'ls-tree', '-r', '--name-only', 'HEAD', '--', p).splitlines())
            inside = sorted(x for x in inside if x)
            if not inside:
                sys.exit(f'no files to commit in the folder {p}')
            print(f'  folder {p}: {len(inside)} files')
            res += [x for x in inside if x not in res]
        elif p not in res:
            res.append(p)
    return res


def mode_at(repo, rev, path):
    s = git(repo, 'ls-tree', rev, '--', path, check=False).stdout.decode().split()
    return s[0] if s else '100644'


def blob_at(repo, rev, path):
    r = git(repo, 'rev-parse', '--verify', '-q', f'{rev}:{path}', check=False)
    return r.stdout.decode().strip() if r.returncode == 0 else None


def journal_entries_changed(repo, path):
    """Headings of the journal entries ("# ...") in which the file on disk differs from the last commit."""
    import difflib
    old = git(repo, 'show', f'HEAD:{path}').stdout.decode('utf-8', 'replace').splitlines()
    new = open(os.path.join(repo, path), encoding='utf-8', errors='replace').read().splitlines()
    heads = [i for i, l in enumerate(new) if l.startswith('# ')]

    def head_of(j):
        above = [i for i in heads if i <= j]
        return new[above[-1]] if above else '(start of the file, before the first entry)'

    touched = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        lines = range(j1, j2) if j2 > j1 else ([min(j1, len(new) - 1)] if new else [])
        for j in lines:
            h = head_of(j)
            if h not in touched:
                touched.append(h)
    return touched


def heading_dup(path, n, text, new):
    """A "^"/"$" insertion whose heading is already in the last commit would be a second copy."""
    first = next((l for l in new.splitlines() if l.strip()), '')
    if first.startswith('#') and first in text.splitlines():
        sys.exit(f'{path}, edit {n}: the heading "{first}" is already in the last commit - '
                 'another commit has carried the entry there, and the insertion would make a second copy. '
                 'Commit your entry as a "before -> after" replacement against its version in the last commit')


def journal_dup_after(path, before, after):
    """Edits after which a journal entry heading stands twice: a second copy of an entry."""
    if not in_journal(path):
        return
    from collections import Counter
    was = Counter(l for l in before.splitlines() if l.startswith('# '))
    now = Counter(l for l in after.splitlines() if l.startswith('# '))
    twice = [h for h, c in now.items() if c > 1 and c > was.get(h, 0)]
    if twice:
        sys.exit(f'{path}: after the edits the heading "{twice[0]}" stands in the file {now[twice[0]]} times - '
                 'the edits carried a second copy of an entry (often another session\'s). '
                 'Build "before -> after" from your own lines only')


def apply_edits(path, text, edits, disk):
    before = text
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
    journal_dup_after(path, before, text)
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


MERGED = []  # the merge commit push() made, to name it apart from the work commit


def push(repo, branch):
    """Push the branch; if the remote rejects it, merge with the remote commits without stash and push again."""
    r = git(repo, 'push', '-q', 'origin', branch, check=False)
    if r.returncode == 0:
        print(f'pushed to origin/{branch}')
        return True
    err = r.stderr.decode('utf-8', 'replace').strip()
    if not any(w in err for w in ('rejected', 'fetch first', 'non-fast-forward')):
        print('not pushed: ' + err)
        return False
    p = r
    for attempt in range(1, 4):
        if git(repo, 'fetch', '-q', 'origin', branch, check=False).returncode:
            print('not pushed: could not fetch the remote commits (git fetch)')
            return False
        head = out(repo, 'rev-parse', 'HEAD')
        theirs = out(repo, 'rev-parse', f'origin/{branch}')
        if git(repo, 'merge-base', '--is-ancestor', theirs, head, check=False).returncode != 0:
            m = git(repo, 'merge-tree', '--write-tree', '--name-only', '--no-messages', head, theirs,
                    check=False)
            lines = [x for x in m.stdout.decode('utf-8', 'replace').splitlines() if x.strip()]
            if m.returncode == 1:
                print('not pushed: your commit and the remote commits edit the same lines - '
                      + ', '.join(lines[1:]) + '. The working files are untouched. Merge these files by hand '
                      '(or ask whoever runs the session); do not stash')
                return False
            if m.returncode != 0 or not lines:
                print('not pushed: the merge could not be computed (git merge-tree: '
                      + m.stderr.decode('utf-8', 'replace').strip() + '; it needs git 2.38 or newer). '
                      'Merge with `git pull --no-rebase --no-edit`; do not stash')
                return False
            merge = out(repo, 'commit-tree', lines[0], '-p', head, '-p', theirs,
                        inp=f'Merge remote commits ({branch}): git-commit-own.py --push'.encode('utf-8'))
            f = git(repo, 'merge', '--ff-only', '-q', merge, check=False)
            if f.returncode:
                if out(repo, 'rev-parse', 'HEAD') != head:
                    time.sleep(2)  # a neighbouring session moved the branch: compute the merge again
                    continue
                busy = [x.strip() for x in f.stderr.decode('utf-8', 'replace').splitlines()
                        if x.startswith(('\t', '    '))]
                print('not pushed: the remote commits change files that hold uncommitted edits'
                      + (' - ' + ', '.join(busy) if busy else '') + '. Nothing was touched. Do not stash: '
                      'once these files are committed, push again - '
                      f'python3 -I {os.path.abspath(sys.argv[0])} {repo} --push-only')
                return False
        p = git(repo, 'push', '-q', 'origin', branch, check=False)
        if p.returncode == 0:
            print(f'pushed to origin/{branch} (after merging the remote commits)')
            head = out(repo, 'rev-parse', 'HEAD')
            if len(out(repo, 'rev-list', '--parents', '-n', '1', head).split()) > 2:
                MERGED.append(head)
            return True
        time.sleep(2)  # another commit reached the remote meanwhile
    print('not pushed in 3 attempts: ' + p.stderr.decode('utf-8', 'replace').strip())
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('repo')
    ap.add_argument('-m')
    # extend: both "--file a b" and "--file a --file b" give both files (a repeated flag must not drop the earlier one)
    ap.add_argument('--file', nargs='*', action='extend', default=[])
    ap.add_argument('--edits')
    ap.add_argument('--push', action='store_true')
    ap.add_argument('--push-only', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--same-message', action='store_true')
    ap.add_argument('--whole', action='store_true')
    a = ap.parse_args()
    a.file = [f.rstrip('/') for f in a.file]  # ".claude/skills/retro/" is the symlink itself, not the folder behind it
    repo = out(os.path.abspath(a.repo), 'rev-parse', '--show-toplevel')
    if a.push_only:
        sys.exit(0 if push(repo, out(repo, 'symbolic-ref', '--short', 'HEAD')) else 1)
    if not a.m:
        ap.error('-m "message" is required (or --push-only)')
    a.file = expand_dirs(repo, a.file)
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
                    if in_journal(p) and p.endswith('.md')
                    and os.path.isfile(os.path.join(repo, p))
                    and blob_at(repo, 'HEAD', os.path.normpath(p)) is not None]
        if journals:
            sys.exit('a journal already in the last commit is shared by several sessions: '
                     + ', '.join(journals) + '. Commit your own entry via --edits (insertion "^" or "$", '
                     'or a "before -> after" edit); if only this session edits the journal, pass --whole')
    else:
        for p in a.file:
            # Journal entries ("# ...") only in .md files: comment lines of a helper script in the journal
            # folder are not entries.
            if not in_journal(p) or not p.endswith('.md'):
                continue
            if not os.path.isfile(os.path.join(repo, p)) or blob_at(repo, 'HEAD', os.path.normpath(p)) is None:
                continue
            touched = journal_entries_changed(repo, os.path.normpath(p))
            if len(touched) > 1:
                sys.exit(f'{p}: with --whole the commit would carry changes in {len(touched)} journal entries - '
                         + '; '.join(f'"{h}"' for h in touched)
                         + '. Some of them may be another session\'s uncommitted entry. Commit your own edits via '
                         '--edits (insertion "^" or "$", or a "before -> after" edit)')
    msg =open(a.m[1:], encoding='utf-8').read() if a.m.startswith('@') else a.m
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
        push(repo, branch)
    if MERGED:
        print(f"merge {out(repo, 'rev-parse', '--short', MERGED[-1])} - not the work commit, do not report it as one")
    print(f"work commit: {out(repo, 'rev-parse', '--short', new)}")


if __name__ == '__main__':
    main()
