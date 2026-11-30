#!/usr/bin/env python3
"""RAM overload on a Mac - a hook for session start and for every user message (macOS only).

Many Claude Code sessions open at once (each one around 0.2 GB even when idle) plus a browser can push
a Mac into heavy swapping, and the user usually finds out only when everything freezes. The script
samples the Mac's memory (`top`, `sysctl`) and, if it is overloaded, prints a warning for Claude with
numbers and recommendations. If everything is fine, it prints nothing.

Overload (thresholds are a judgement call; adjust them below):
- macOS itself reports critical memory pressure (`kern.memorystatus_vm_pressure_level` = 4);
- more than half of the RAM is swapped out to disk (4 GB on an 8 GB Mac);
- Claude Code session processes together take 3 GB or more.

To keep the hook fast and quiet, memory is sampled at most every 10 minutes and the warning repeats at
most every 30 minutes (a shared state file ~/.claude/memory-check.json for all sessions).

Manual run, without pauses and with a report even when everything is fine:
    python3 scripts/memory-check.py --force
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

STATE = Path.home() / '.claude' / 'memory-check.json'
CHECK_EVERY = 10 * 60
WARN_EVERY = 30 * 60
GB = 1024 ** 3
CC_LIMIT = 3 * GB          # Claude Code sessions together
APP_MIN = 300 * 1024 ** 2  # do not suggest closing apps smaller than this

HINTS = {
    'zoom.us': 'can be closed if you are not in a call',
    'Google Chrome': 'close extra tabs and windows',
    'Telegram': 'can be closed if not needed right now',
    'Creative Cloud': 'can be closed, it runs in the background',
    'Creative Cloud UI Helper': 'can be closed, it runs in the background',
}
NAMES = {'zoom.us': 'Zoom'}


def run(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout


def size(text):
    m = re.match(r'([\d.]+)([BKMGT])', text)
    if not m:
        return 0
    return float(m.group(1)) * 1024 ** 'BKMGT'.index(m.group(2))


def gb(n):
    return f'{n / GB:.1f} GB'


def snapshot():
    ram = int(run('sysctl', '-n', 'hw.memsize'))
    level = int(run('sysctl', '-n', 'kern.memorystatus_vm_pressure_level') or 1)
    swap = run('sysctl', '-n', 'vm.swapusage')
    used = re.search(r'used = ([\d.]+)M', swap)
    swap_used = float(used.group(1)) * 1024 ** 2 if used else 0

    mem = {}
    for line in run('top', '-l', '1', '-stats', 'pid,mem', '-n', '1000').splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit():
            mem[parts[0]] = size(parts[1])

    apps, cc, cc_count = {}, 0, 0
    for line in run('ps', '-axo', 'pid=,comm=').splitlines():
        pid, _, path = line.strip().partition(' ')
        n = mem.get(pid, 0)
        if '/claude-code/' in path:
            cc += n
            cc_count += n >= 30 * 1024 ** 2
            continue
        m = re.search(r'/([^/]+)\.app/', path)
        if m:
            apps[m.group(1)] = apps.get(m.group(1), 0) + n
    return dict(ram=ram, level=level, swap=swap_used, cc=cc, cc_count=cc_count, apps=apps)


def report(s):
    reasons = []
    if s['level'] >= 4:
        reasons.append('macOS reports critical memory pressure')
    if s['swap'] >= s['ram'] / 2:
        reasons.append(f'{gb(s["swap"])} swapped out to disk with {gb(s["ram"])} of RAM')
    if s['cc'] >= CC_LIMIT:
        reasons.append(f'{s["cc_count"]} Claude Code sessions hold {gb(s["cc"])}')

    tips = []
    if s['cc'] >= CC_LIMIT / 2:
        tips.append(f'Archive old Claude Code sessions with the archive-sessions skill: {s["cc_count"]} sessions '
                    f'hold {gb(s["cc"])}, about 0.2 GB each even when idle. Claude lists sessions idle for more '
                    'than a day and archives them after the user says yes.')
    others = sorted(((n, a) for a, n in s['apps'].items() if a != 'Claude' and n >= APP_MIN), reverse=True)
    for n, a in others[:4]:
        tips.append(f'{NAMES.get(a, a)} takes {gb(n)} - {HINTS.get(a, "can be closed if not needed right now")}.')
    claude_app = s['apps'].get('Claude', 0)
    if claude_app >= 3 * GB:
        tips.append(f'The Claude app takes {gb(claude_app)}: restart it (Cmd+Q and open again) '
                    'when no session is working.')
    if s['swap'] >= s['ram'] / 2:
        tips.append('Swapped-out memory is released gradually. If the Mac is still slow after unloading, '
                    'restart it.')
    return reasons, tips


def main():
    force = '--force' in sys.argv
    now = time.time()
    try:
        state = json.loads(STATE.read_text())
    except (OSError, ValueError):
        state = {}
    if not force and now - state.get('last_check', 0) < CHECK_EVERY:
        return
    state['last_check'] = now

    s = snapshot()
    reasons, tips = report(s)
    warn = reasons and (force or now - state.get('last_warn', 0) >= WARN_EVERY)
    if warn:
        state['last_warn'] = now
    try:
        STATE.write_text(json.dumps(state))
    except OSError:
        pass

    status = (f'Now: Claude Code sessions - {s["cc_count"]} holding {gb(s["cc"])}, swapped out {gb(s["swap"])}, '
              f'macOS memory pressure level - {s["level"]} (1 normal, 2 elevated, 4 critical).')
    if warn:
        print('RAM is overloaded (memory-check hook). '
              'At the start of your reply briefly warn the user: why it is overloaded and what to do.')
        print('Why: ' + '; '.join(reasons) + '.')
        print(status)
        print('What to do:')
        print('\n'.join(f'- {t}' for t in tips))
    elif force:
        print('Memory is fine.' if not reasons else 'Memory is overloaded.')
        print(status)
        if tips:
            print('What can be done:')
            print('\n'.join(f'- {t}' for t in tips))


if __name__ == '__main__':
    try:
        main()
    except Exception:
        sys.exit(0)
