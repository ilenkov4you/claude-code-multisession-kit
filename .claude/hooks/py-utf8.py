#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Before a terminal command with python3: code with a long non-ASCII line must declare its encoding.

The system Python on macOS (/usr/bin/python3, 3.9) without an encoding declaration reads a line of code
in chunks: the first one 1,023 bytes, then the buffer grows by 1 KB. It validates every chunk as UTF-8,
and if a chunk boundary cuts a multi-byte character (any non-ASCII letter: Cyrillic, Greek, accented
Latin, and so on), it fails with "SyntaxError: Non-UTF-8 code ... but no encoding declared" - both in
`python3 - <<EOF` and in a file. A line shorter than 1 KB never fails; a longer one fails depending on
where the boundary falls, so the error looks random. A `# -*- coding: utf-8 -*-` line among the first two
lines of the code fixes it. Sessions that write scripts with long non-English strings hit this often.

Fires before Bash. Looks at:
  - the text of a heredoc (`<<EOF ... EOF`) if the line that starts it runs python or writes a .py file;
  - a .py file the command runs with python3 (path relative to the command's working directory), if it exists.
If the first two lines of the code have no `coding:` or `coding=`, and some line is longer than 1,020 bytes
and contains non-ASCII characters, it blocks the command (exit code 2) and tells Claude what to fix.
The behaviour was measured only with the system Python 3.9 on macOS; with another Python, use the replay
mode below to see whether the hook catches anything for you.

Replay on past cases - python3 -I py-utf8.py --replay [transcript.jsonl ...]: over session transcripts
(by default - this project's transcripts in ~/.claude/projects/ for the last 7 days) counts how many
"Non-UTF-8 code" errors the hook would have caught, how many it would have missed and how many commands
it would have blocked for nothing.
"""
import json
import os
import re
import shlex
import sys
import time

LIMIT = 1020
CODING = re.compile(r'^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+')
HEREDOC = re.compile(r'<<(-?)[ \t]*([\'"]?)([A-Za-z_][\w]*)\2')
PY = re.compile(r'(?:^|[\s;&|(/])python3?(?:\.\d+)?(?=\s|$)')


def transcripts_dir():
    """Transcript folder of this project: Claude Code names it by the project path with every
    character other than letters and digits replaced by "-"."""
    project = os.path.abspath(os.environ.get('CLAUDE_PROJECT_DIR') or os.getcwd())
    return os.path.join(os.path.expanduser('~/.claude/projects'), re.sub(r'[^A-Za-z0-9]', '-', project))


def bad_line(code):
    """Number and length of the first line on which Python 3.9 may fail, or None."""
    lines = code.split('\n')
    if any(CODING.match(l) for l in lines[:2]):
        return None
    for i, l in enumerate(lines, 1):
        b = l.encode('utf-8', 'surrogatepass')
        if len(b) > LIMIT and any(ord(c) > 127 for c in l):
            return i, len(b)
    return None


def heredocs(cmd):
    """(starting line, text) of every heredoc in the command."""
    out = []
    lines = cmd.split('\n')
    i = 0
    while i < len(lines):
        start = lines[i]
        found = list(HEREDOC.finditer(start))
        i += 1
        for m in found:
            dash, word = m.group(1), m.group(3)
            body = []
            while i < len(lines):
                l = lines[i]
                i += 1
                if (l.lstrip('\t') if dash else l) == word:
                    break
                body.append(l)
            out.append((start, '\n'.join(body)))
    return out


def script_files(cmd, cwd):
    """.py files the command runs with python."""
    files = []
    for part in re.split(r'[;&|\n]+', cmd):
        if not PY.search(part):
            continue
        try:
            toks = shlex.split(part, comments=False)
        except ValueError:
            continue
        seen_py = False
        skip = False
        for t in toks:
            if not seen_py:
                seen_py = bool(re.fullmatch(r'(?:.*/)?python3?(?:\.\d+)?', t))
                continue
            if skip:
                skip = False
                continue
            if t in ('-X', '-W', '-m', '-c'):
                if t in ('-m', '-c'):
                    break
                skip = True
                continue
            if t.startswith('-'):
                continue
            if t.endswith('.py'):
                p = os.path.expanduser(t)
                files.append(p if os.path.isabs(p) else os.path.join(cwd or '.', p))
            break
    return files


def check(cmd, cwd):
    """Blocking text or None."""
    if 'python' not in cmd and '.py' not in cmd:
        return None
    for start, body in heredocs(cmd):
        if PY.search(start.split('<<')[0]) or re.search(r'>\s*\S+\.py\b', start):
            r = bad_line(body)
            if r:
                return f'heredoc code line {r[0]} is {r[1]} bytes with non-ASCII characters'
    for p in script_files(cmd, cwd):
        try:
            if os.path.getsize(p) > 5_000_000:
                continue
            code = open(p, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        r = bad_line(code)
        if r:
            return f'line {r[0]} of {p} is {r[1]} bytes with non-ASCII characters'
    return None


MESSAGE = ('py-utf8 hook: {where}, and there is no encoding line at the top of the code. The system Python 3.9 '
           'on macOS reads a line of code in 1 KB chunks and, if a boundary cuts a non-ASCII character, fails with '
           '"Non-UTF-8 code". Put `# -*- coding: utf-8 -*-` as the first line of the code (in the heredoc or in '
           'the file) and repeat the command.')


def replay(paths):
    caught = missed = extra = total = 0
    examples = []
    for path in paths:
        pending = {}
        try:
            f = open(path, encoding='utf-8', errors='replace')
        except OSError:
            continue
        with f:
            for line in f:
                if '"Bash"' not in line and '"tool_result"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                msg = d.get('message') or {}
                cont = msg.get('content') if isinstance(msg, dict) else None
                if not isinstance(cont, list):
                    continue
                for c in cont:
                    if not isinstance(c, dict):
                        continue
                    if c.get('type') == 'tool_use' and c.get('name') == 'Bash':
                        cmd = (c.get('input') or {}).get('command', '')
                        pending[c.get('id')] = check(cmd, d.get('cwd'))
                        total += 1
                    elif c.get('type') == 'tool_result' and c.get('tool_use_id') in pending:
                        stop = pending.pop(c.get('tool_use_id'))
                        rc = c.get('content')
                        text = rc if isinstance(rc, str) else ''.join(
                            x.get('text', '') for x in rc if isinstance(x, dict)) if isinstance(rc, list) else ''
                        failed = 'Non-UTF-8 code' in text and 'no encoding declared' in text
                        if failed and stop:
                            caught += 1
                        elif failed:
                            missed += 1
                            if len(examples) < 5:
                                examples.append(os.path.basename(path))
                        elif stop:
                            extra += 1
    print(f'Bash commands: {total}; "Non-UTF-8 code" errors: would catch {caught}, would miss {missed}; '
          f'would block without an error: {extra}')
    if examples:
        print('missed ones are in:', ', '.join(examples))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == '--replay':
        paths = sys.argv[2:]
        if not paths:
            d = transcripts_dir()
            if not os.path.isdir(d):
                sys.exit(f'no transcripts in {d}: pass transcript files explicitly')
            week = time.time() - 7 * 86400
            paths = [os.path.join(d, n) for n in os.listdir(d)
                     if n.endswith('.jsonl') and os.path.getmtime(os.path.join(d, n)) > week]
        replay(paths)
        return
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return
    if data.get('tool_name') != 'Bash':
        return
    cmd = (data.get('tool_input') or {}).get('command') or ''
    where = check(cmd, data.get('cwd'))
    if where:
        print(MESSAGE.format(where=where), file=sys.stderr)
        sys.exit(2)


if __name__ == '__main__':
    main()
