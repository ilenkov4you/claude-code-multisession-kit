#!/usr/bin/env python3
"""Claude Code session transcripts for a retrospective: which sessions belonged to a task, what the user said, how much limit was spent.

Reads local transcripts of the sessions opened in this project folder on this computer
(~/.claude/projects/<project path with every non-alphanumeric character replaced by "-">/*.jsonl) and changes
nothing. The project folder is CLAUDE_PROJECT_DIR or the current directory; another transcript folder can be
set with the RETRO_SESSIONS_DIR environment variable. Cloud sessions are not here - look at their branches and
the journal.

  python3 -I sessions.py list     --since 2026-11-03 [--until 2026-11-05] [--grep "task-folder"] [--min 3]
  python3 -I sessions.py replicas --since ... [--grep ...] [--min ...] [--width 600] [--buttons]   - the user's messages by session
  python3 -I sessions.py usage    --since ... [--grep ...] [--min ...]                  - spend by session
  python3 -I sessions.py window   --since "2026-11-09 20:40" --until "2026-11-09 23:45" (--ids ... | --grep ...)
                                  - spend of all sessions in a time window: the task's and the rest
  python3 -I sessions.py total    --group "Course=1a2b3c4d,5e6f7a8b" [--group "Books=9c0d1e2f"] [--cap 15]
                                  (or --since/--grep/--min, or --ids) - what the task cost: tokens of every kind,
                                  Claude's time, an estimate of the user's time, agents by type, skills by session;
                                  with --group - by part of the task and in total
  ... --ids 1a2b3c4d,5e6f7a8b     - only these sessions (id prefixes), without --grep and --since

--grep is the text by which a session belongs to the task (the task folder, the product name); --min is how many
times it must occur in a transcript, to cut off sessions that only mentioned the task. Times are local.

replicas shows three kinds of user messages: ordinary messages; messages sent on top of a running turn, while
Claude was working or waiting for an answer to a question - marked "(on top of a turn)"; answers to questions
with options when the user answered in their own words or wrote a message instead. Button answers are shown only
with --buttons; a count is printed at the end of each session. Without this, the most important remarks are
easy to miss: they are often typed as "own words" answers or as messages on top of a turn. A question window
closed without an answer ("[No preference]") is shown as "closed the window without an answer", not as an answer.

usage also lists, under each session, the agents it started (subagents/*.jsonl): description, time, model
replies, context, cache reads, browser actions, limit - and adds them to the total. Agents can cost more than
the sessions that started them, so they must not hide behind a count.

window counts all local sessions (and their agents) that had model replies between --since and --until, and
splits the spend into "task" (sessions from --ids or --grep/--min) and "other". The five-hour window is shared by
all of the user's sessions: the start of the window is resetsAt from get_usage minus five hours; get_usage with
resetsIn under 10 minutes shows the remainder of the old window. A get_usage difference over a task's time
overstates the task's spend whenever other sessions ran in parallel. Shares are by tokens (output, cache write and
cache read); how models weigh in the limit is unknown, so take the task's share of the window as a range between
them. The task's share within one model is for that model's separate weekly limit, if there is one.

total answers "how much did this task cost us". Tokens - all four kinds: cache read, cache write, input and output;
a model reply is counted once by its id, "<synthetic>" replies are not counted. Claude's time - stretches where model
replies in a session or an agent follow each other at most 5 minutes apart; parallel sessions and agents count once.
The user's time is an estimate: from Claude's reply to the user's next message, at most --cap minutes (15) per
message; messages include quoted replies, messages sent on top of a turn and answers in question windows (one window
counts once); a brief from another session and the summary of a compacted session are not the user's. A skill counts
for a session if the session or its agents called Skill, ran a slash command or read files under
.claude/skills/<skill>/. Sessions that ran on another computer are not here: count their time by commits.

A fork of a session is a separate file that starts with a copy of the parent session's records under the parent's
sessionId. The script marks such a session "fork of <parent id>", shows and counts only its own records, and counts
every model reply once by its id in all commands; otherwise a fork's shared replies would be counted twice. A fork's
agents folder also holds copies of the parent's agents, so window and total count ordinary sessions first and forks
after them: a shared model reply goes to the parent, not to the fork.
"""
import argparse, collections, datetime, glob, json, os, re, sys

DIR = None  # set in main(): resolving it at import time would make --help fail without transcripts


def sessions_dir():
    """Transcript folder of this project: Claude Code names it by the project path with everything except
    letters and digits replaced by "-"."""
    if os.environ.get('RETRO_SESSIONS_DIR'):
        return os.path.expanduser(os.environ['RETRO_SESSIONS_DIR'])
    base = os.path.expanduser('~/.claude/projects')
    project = os.path.abspath(os.environ.get('CLAUDE_PROJECT_DIR') or os.getcwd())
    d = os.path.join(base, re.sub(r'[^A-Za-z0-9]', '-', project))
    if os.path.isdir(d):
        return d
    sys.exit(f'No session transcripts in {d}. Run from the project folder or set the folder: '
             'RETRO_SESSIONS_DIR=~/.claude/projects/<folder> python3 -I sessions.py ...')


SKIP_START = ('<system-reminder', '<command-', '<local-command', '<side-sessions', '<task-notification',
              '<ci-monitor', 'Caveat:', '[Request interrupted')


def local(ts):
    try:
        return datetime.datetime.fromisoformat(ts.replace('Z', '+00:00')).astimezone()
    except Exception:
        return None


def day(s, end=False):
    d = datetime.datetime.fromisoformat(s)
    if len(s) <= 10 and end:
        d += datetime.timedelta(days=1)
    return d.astimezone()


def pick(a):
    files = sorted(glob.glob(os.path.join(DIR, '*.jsonl')), key=os.path.getmtime)
    if a.ids:
        want = [x.strip() for x in a.ids.split(',') if x.strip()]
        return [f for f in files if any(os.path.basename(f).startswith(w) for w in want)]
    since = day(a.since) if a.since else None
    until = day(a.until, end=True) if a.until else None
    out = []
    for f in files:
        mt = datetime.datetime.fromtimestamp(os.path.getmtime(f)).astimezone()
        if since and mt < since:
            continue
        if a.grep:
            n = open(f, encoding='utf-8', errors='ignore').read().count(a.grep)
            if n < a.min:
                continue
        first = None
        with open(f, encoding='utf-8', errors='ignore') as fh:
            for line in fh:
                m = re.search(r'"timestamp":"([^"]+)"', line)
                if m:
                    first = local(m.group(1)); break
        if until and first and first >= until:
            continue
        out.append(f)
    return out


def load(f):
    rows = []
    with open(f, encoding='utf-8', errors='ignore') as fh:
        for line in fh:
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    return rows


def split_fork(rows, f):
    """A fork: the first record with a sessionId belongs to the parent session. Returns (own records, first 8 chars of the parent id)."""
    me = os.path.basename(f)[:-6]
    first = next((o.get('sessionId') for o in rows if o.get('sessionId')), None)
    if not first or first == me:
        return rows, None
    return [o for o in rows if o.get('sessionId') != first], first[:8]


def is_fork(f):
    """Whether a file is a fork: its first record with a sessionId belongs to another session. Reads only up to it."""
    me = os.path.basename(f)[:-6]
    with open(f, encoding='utf-8', errors='ignore') as fh:
        for line in fh:
            try:
                s = json.loads(line).get('sessionId')
            except Exception:
                continue
            if s:
                return s != me
    return False


COMPACT = 'This session is being continued from a previous conversation'


def is_compaction(txt):
    """The summary after the context was compacted. A note about artifacts by other authors may stand before
    its first sentence, so the check looks into the first 1500 characters, not only at the start."""
    return COMPACT in txt[:1500]


def user_texts(rows):
    for o in rows:
        if o.get('type') != 'user' or o.get('isMeta') or o.get('isSidechain'):
            continue
        c = o.get('message', {}).get('content')
        texts = [c] if isinstance(c, str) else [b.get('text', '') for b in (c or []) if isinstance(b, dict) and b.get('type') == 'text']
        for t in texts:
            t = t.strip()
            if not t or t.startswith(SKIP_START):
                continue
            yield local(o.get('timestamp', '')), t


def clean(t):
    if isinstance(t, list):
        t = '\n'.join(b.get('text', '') for b in t if isinstance(b, dict) and b.get('type') == 'text')
    t = re.sub(r'<system-reminder>.*?</system-reminder>', '', t or '', flags=re.S).strip()
    return '' if t.startswith(SKIP_START) else t


def queued_texts(rows):
    """The user's messages sent on top of a turn: queued_command attachments with origin.kind = human."""
    for o in rows:
        a = o.get('attachment') or {}
        if a.get('type') == 'queued_command' and (a.get('origin') or {}).get('kind') == 'human':
            t = clean(a.get('prompt'))
            if t:
                yield local(a.get('timestamp') or o.get('timestamp', '')), t


def answers(rows, buttons=False):
    """Answers to questions with options (AskUserQuestion): own words, "answered with a message", with buttons - all."""
    asked, done, stat = {}, set(), collections.Counter()
    out = []
    for o in rows:
        if o.get('type') not in ('assistant', 'user'):
            continue
        for b in (o.get('message') or {}).get('content') or []:
            if not isinstance(b, dict):
                continue
            if b.get('type') == 'tool_use' and b.get('name') == 'AskUserQuestion':
                asked[b.get('id')] = (b.get('input') or {}).get('questions') or []
            elif b.get('type') == 'tool_result' and b.get('tool_use_id') in asked and b['tool_use_id'] not in done:
                done.add(b['tool_use_id'])
                c = b.get('content')
                t = c if isinstance(c, str) else ' '.join(x.get('text', '') for x in c or [] if isinstance(x, dict))
                qs = asked[b['tool_use_id']]
                pos = [t.find('"' + q.get('question', '') + '"="') for q in qs]
                for i, q in enumerate(qs):
                    if pos[i] < 0:
                        continue
                    s0 = pos[i] + len(q.get('question', '')) + 4
                    nxt = [x for x in pos[i + 1:] if x > s0]
                    seg = t[s0:nxt[0]] if nxt else t[s0:]
                    if not nxt:
                        cuts = [k for k in (seg.find('. Read the answers'), seg.find('. You can now'), seg.find(' user notes:')) if k >= 0]
                        seg = seg[:min(cuts)] if cuts else seg
                    for k in ('" selected preview:', '" user notes:'):  # the chosen option's preview and notes are not the answer
                        seg = seg.split(k)[0]
                    seg = seg.rstrip(', ').removesuffix('"')
                    labels = [x.get('label') for x in q.get('options') or []]
                    head = q.get('header') or q.get('question', '')[:40]
                    stat['questions'] += 1
                    if seg.startswith('[No preference'):
                        stat['closed'] += 1
                        out.append((local(o.get('timestamp', '')), f'(question "{head}" - closed the window without an answer)'))
                    elif seg.startswith('[User did not answer'):
                        stat['message'] += 1
                        out.append((local(o.get('timestamp', '')), f'(question "{head}" - answered with a message)'))
                    elif seg in labels:
                        stat['button'] += 1
                        if buttons:
                            out.append((local(o.get('timestamp', '')), f'(question "{head}", button) {seg}'))
                    else:
                        stat['own words'] += 1
                        out.append((local(o.get('timestamp', '')), f'(question "{head}", own words) {seg}'))
                for n in re.findall(r'user notes: ([^"]+)', t):
                    out.append((local(o.get('timestamp', '')), f'(note to the answer) {n.strip()}'))
    return out, stat


def span(rows):
    ts = [local(o['timestamp']) for o in rows if o.get('timestamp')]
    ts = [t for t in ts if t]
    return (min(ts), max(ts)) if ts else (None, None)


def fmt(t):
    return t.strftime('%Y-%m-%d %H:%M') if t else '?'


def title(rows):
    names = [o.get('customTitle') or o.get('summary') for o in rows
             if o.get('type') in ('summary', 'custom-title') and (o.get('summary') or o.get('customTitle'))]
    if names:
        return names[-1]  # the last title: the session may have been renamed
    for t, txt in user_texts(rows):
        return txt.split('\n')[0][:90]
    return ''


def usage(rows, f, seen=None):
    seen = set() if seen is None else seen  # shared by all sessions: a model reply is counted once
    calls, out, cache, maxctx = 0, 0, 0, 0
    tools, limits, ids = collections.Counter(), [], {}
    for o in rows:
        m = o.get('message') or {}
        if o.get('type') == 'assistant':
            for b in m.get('content') or []:
                if isinstance(b, dict) and b.get('type') == 'tool_use':
                    n = b.get('name', '')
                    n = 'browser' if ('Browser' in n or 'chrome' in n) else n.replace('mcp__ccd_turn__', '').replace('mcp__ccd_session_mgmt__', '')
                    tools[n] += 1
                    if 'get_usage' in b.get('name', ''):
                        ids[b.get('id')] = o.get('timestamp')
            mid = m.get('id')
            if mid and mid not in seen:
                seen.add(mid); calls += 1
                u = m.get('usage') or {}
                out += u.get('output_tokens', 0); cache += u.get('cache_read_input_tokens', 0)
                maxctx = max(maxctx, u.get('input_tokens', 0) + u.get('cache_creation_input_tokens', 0) + u.get('cache_read_input_tokens', 0))
        elif o.get('type') == 'user' and isinstance(m.get('content'), list):
            for b in m['content']:
                if isinstance(b, dict) and b.get('type') == 'tool_result' and b.get('tool_use_id') in ids:
                    c = b.get('content')
                    t = c if isinstance(c, str) else ' '.join(x.get('text', '') for x in c or [] if isinstance(x, dict))
                    try:
                        p = json.loads(t)['plan']
                        w = {x['label']: x['percentUsed'] for x in p.get('windows', [])}
                        limits.append((local(ids[b['tool_use_id']]), p.get('plan', ''), w.get('5-hour limit'),
                                       w.get('Weekly · all models')))
                    except Exception:
                        pass
    sub = os.path.join(f[:-6], 'subagents')
    files = sorted(glob.glob(os.path.join(sub, '*.jsonl'))) if os.path.isdir(sub) else []
    detail = []
    for g in files:
        r = load(g)
        u = usage(r, g + '.none', seen)  # an agent has no agents of its own
        try:
            u['description'] = json.load(open(g[:-6] + '.meta.json', encoding='utf-8')).get('description', '')
        except Exception:
            u['description'] = ''
        u['time'] = span(r)
        detail.append(u)
    return {'replies': calls, 'context': maxctx, 'output': out, 'cache': cache, 'agents': len(files),
            'tools': tools.most_common(6), 'limit': limits, 'agent list': detail}


def window(a):
    """Spend of all sessions in a time window: the task's (--ids or --grep) and the rest. One model reply - once."""
    if not (a.since and a.until):
        sys.exit('window: --since and --until with a time are required, e.g. --since "2026-11-09 20:40" --until "2026-11-09 23:45".')
    t0, t1 = day(a.since), day(a.until, end=True)
    task = {os.path.basename(f)[:8] for f in pick(a)} if (a.ids or a.grep) else set()
    files = [f for f in glob.glob(os.path.join(DIR, '*.jsonl'))
             if datetime.datetime.fromtimestamp(os.path.getmtime(f)).astimezone() >= t0]
    keys = ('replies', 'output', 'cache write', 'cache read')
    rows, titles, seen = collections.defaultdict(collections.Counter), {}, set()
    for f in sorted(files, key=is_fork):  # forks last: copies of the parent's agents go to the parent
        sid = os.path.basename(f)[:8]
        sub = os.path.join(f[:-6], 'subagents')
        for g in [f] + (sorted(glob.glob(os.path.join(sub, '*.jsonl'))) if os.path.isdir(sub) else []):
            r = load(g)
            if g == f:
                r, par = split_fork(r, f)
                titles[sid] = (f'[fork of {par}] ' if par else '') + title(r)
            for o in r:
                if o.get('type') != 'assistant':
                    continue
                t = local(o.get('timestamp', ''))
                m = o.get('message') or {}
                mid, model = m.get('id'), (m.get('model') or '?').replace('claude-', '')
                if not t or not (t0 <= t < t1) or not mid or mid in seen or model == '<synthetic>':
                    continue
                seen.add(mid)
                u = m.get('usage') or {}
                c = rows[(sid, model)]
                c['replies'] += 1
                c['output'] += u.get('output_tokens', 0)
                c['cache write'] += u.get('cache_creation_input_tokens', 0)
                c['cache read'] += u.get('cache_read_input_tokens', 0)
    if not rows:
        sys.exit('No model replies in this window: check --since and --until.')
    if a.grep or a.ids:
        missing = task - {s for s, _ in rows}
        if missing:
            print('Task sessions without model replies in the window: ' + ', '.join(sorted(missing)))
    print(f'window {fmt(t0)} - {fmt(t1)}; task: {len(task & {s for s, _ in rows})} sessions, the rest are "other"')
    print(f'{"session":9} {"model":12} {"replies":>7} {"output":>9} {"cache write":>12} {"cache read":>13}')
    grp, total, by_model = collections.defaultdict(collections.Counter), collections.Counter(), collections.defaultdict(collections.Counter)
    for (sid, model), c in sorted(rows.items(), key=lambda kv: -kv[1]['cache read']):
        g = 'task' if sid in task else 'other'
        print(f'{sid:9} {model:12} {c["replies"]:7} {c["output"]:9} {c["cache write"]:12} {c["cache read"]:13}  '
              f'{g}  "{titles.get(sid, "")[:60]}"')
        for k in keys:
            grp[g][k] += c[k]; total[k] += c[k]; by_model[(model, g)][k] += c[k]; by_model[(model, 'all')][k] += c[k]

    def share(c, base):
        return ', '.join(f'{k} {c[k] / base[k] * 100:.0f} %' for k in keys[1:] if base[k])

    for g in ('task', 'other'):
        if grp[g]['replies']:
            print(f'{g}: replies {grp[g]["replies"]}; share of the window - {share(grp[g], total)}')
    for model in sorted({m for m, _ in by_model}):
        if by_model[(model, 'task')]['replies'] and by_model[(model, 'other')]['replies']:
            print(f'{model}: the task\'s share within the model - {share(by_model[(model, "task")], by_model[(model, "all")])}')


def human_moments(rows):
    """Moments when the user did something in a session: a message, a message on top of a turn, an answer in a
    question window. A brief from another session and the summary of a compacted session are not the user's.
    Several questions of one window are one moment."""
    typed, out = set(), []
    for t, txt in user_texts(rows):
        if txt.startswith('Background (from the session that started this one)') or is_compaction(txt):
            continue
        typed.add(txt); out.append((t, 'message'))
    out += [(t, 'message') for t, txt in queued_texts(rows) if txt not in typed]
    ans, _ = answers(rows, buttons=True)
    out += [(t, 'window answer') for t, txt in ans
            if not txt.startswith('(note') and 'answered with a message' not in txt and 'closed the window' not in txt]
    seen, res = set(), []
    for t, kind in sorted((x for x in out if x[0]), key=lambda x: x[0]):
        if (t, kind) not in seen:
            seen.add((t, kind)); res.append((t, kind))
    return res


def busy(times, gap=datetime.timedelta(minutes=5)):
    """Stretches of work: model replies at most gap apart."""
    out = []
    for t in sorted(x for x in times if x):
        if out and t - out[-1][1] <= gap:
            out[-1][1] = t
        else:
            out.append([t, t])
    return [(x, y) for x, y in out]


def union(iv):
    """How much time the stretches cover, counting parallel ones once."""
    tot, cur = datetime.timedelta(), None
    for x, y in sorted(iv):
        if cur and x <= cur[1]:
            cur[1] = max(cur[1], y)
        else:
            if cur:
                tot += cur[1] - cur[0]
            cur = [x, y]
    return tot + (cur[1] - cur[0] if cur else datetime.timedelta())


SKILL_RX = re.compile(r'\.claude/skills/([A-Za-z0-9_:.-]+)/')


def task_total(a):
    """What the task cost: tokens of every kind, Claude's time, an estimate of the user's time, agents by type,
    skills by session. --group "Name=id1,id2" (repeatable) gives lines per part of the task and a total without
    double counting."""
    groups = []
    for g in a.group or []:
        name, _, ids = g.partition('=')
        if not ids:
            sys.exit(f'--group: expected "Name=id1,id2", got "{g}".')
        b = argparse.Namespace(**vars(a)); b.ids = ids
        fs = pick(b)
        miss = [i for i in ids.split(',') if i.strip() and not any(os.path.basename(f).startswith(i.strip()) for f in fs)]
        if miss:
            sys.exit(f'--group "{name}": no sessions {", ".join(miss)}.')
        groups.append((name.strip(), fs))
    if not groups:
        if not (a.ids or a.since):
            sys.exit('--since YYYY-MM-DD, --ids or --group is required.')
        groups = [('Task', pick(a))]
    cap = datetime.timedelta(minutes=a.cap)
    seen_msg, seen_agent, res = set(), set(), []
    for name, files in groups:
        c = collections.Counter(); models, agents, skills = collections.Counter(), collections.Counter(), collections.defaultdict(set)
        claude_iv, human_iv, sess_time = [], [], datetime.timedelta()
        for f in sorted(files, key=is_fork):  # ordinary sessions before forks: a shared reply goes to the parent
            sid = os.path.basename(f)[:8]
            rows, _ = split_fork(load(f), f)
            c['sessions'] += 1
            sub = os.path.join(f[:-6], 'subagents')
            parts = [rows] + (sorted(glob.glob(os.path.join(sub, '*.jsonl'))) if os.path.isdir(sub) else [])
            asst = []
            for item in parts:
                is_agent = isinstance(item, str)
                if is_agent:
                    if os.path.basename(item) in seen_agent:
                        continue
                    seen_agent.add(os.path.basename(item))
                r = load(item) if is_agent else item
                times, new = [], 0
                for o in r:
                    if o.get('type') == 'user' and not is_agent:
                        cc = (o.get('message') or {}).get('content')
                        if isinstance(cc, str):
                            for s in re.findall(r'<command-name>/?([^<]+)</command-name>', cc):
                                skills['/' + s.strip()].add(sid)
                    if o.get('type') != 'assistant':
                        continue
                    m = o.get('message') or {}
                    t = local(o.get('timestamp', ''))
                    if t:
                        times.append(t)
                    for blk in m.get('content') or []:
                        if isinstance(blk, dict) and blk.get('type') == 'tool_use':
                            inp = blk.get('input') or {}
                            if blk.get('name') == 'Skill' and inp.get('skill'):
                                skills[inp['skill']].add(sid)
                            for s in set(SKILL_RX.findall(json.dumps(inp, ensure_ascii=False))):
                                skills[s].add(sid)
                    mid, model = m.get('id'), m.get('model') or '?'
                    if not mid or mid in seen_msg or model == '<synthetic>':
                        continue
                    seen_msg.add(mid); new += 1
                    u = m.get('usage') or {}
                    c['replies'] += 1
                    c['input'] += u.get('input_tokens', 0)
                    c['cache write'] += u.get('cache_creation_input_tokens', 0)
                    c['cache read'] += u.get('cache_read_input_tokens', 0)
                    c['output'] += u.get('output_tokens', 0)
                    models[model.replace('claude-', '')] += 1
                if is_agent:
                    if not new:
                        continue  # a fork's copy of the parent's agent
                    try:
                        kind = json.load(open(item[:-6] + '.meta.json', encoding='utf-8')).get('agentType') or '?'
                    except Exception:
                        kind = '?'
                    agents[kind] += 1; c['agents'] += 1
                    claude_iv += busy(times)
                else:
                    asst = sorted(times)
                    seg = busy(times); claude_iv += seg
                    sess_time += sum((y - x for x, y in seg), datetime.timedelta())
            for t, kind in human_moments(rows):
                c['messages' if kind == 'message' else 'window answers'] += 1
                prev = [x for x in asst if x < t]
                d = min(max(t - prev[-1], datetime.timedelta(minutes=1)) if prev else datetime.timedelta(minutes=1), cap)
                human_iv.append((t - d, t))
        res.append((name, c, models, agents, skills, claude_iv, human_iv, sess_time))

    def hm(td):
        mins = int(td.total_seconds() // 60)
        return f'{mins // 60} h {mins % 60:02d} min'

    def mln(x):
        return f'{x / 1e6:,.1f}'

    def show(name, c, models, agents, skills, claude_iv, human_iv, sess_time):
        tok = c['input'] + c['cache write'] + c['cache read'] + c['output']
        print(f'== {name}: sessions {c["sessions"]}, agents {c["agents"]}, model replies {c["replies"]}')
        print(f'   tokens {mln(tok)}M: cache read {mln(c["cache read"])}, cache write {mln(c["cache write"])}, '
              f'input {mln(c["input"])}, output {mln(c["output"])}')
        print(f'   Claude worked {hm(union(claude_iv))} (sessions and agents, parallel time counted once); '
              f'sessions without agents - {hm(sess_time)}')
        print(f'   the user: messages {c["messages"]}, answers in question windows {c["window answers"]}, '
              f'about {hm(union(human_iv))} (estimate: from Claude\'s reply to the message, at most {a.cap} min per message)')
        if models:
            print('   models: ' + ', '.join(f'{k} {v}' for k, v in models.most_common()))
        if agents:
            print('   agents: ' + ', '.join(f'{k} {v}' for k, v in agents.most_common()))
        if skills:
            print('   skills (sessions): ' + ', '.join(f'{k} {len(v)}' for k, v in sorted(skills.items(), key=lambda kv: -len(kv[1]))))

    for r in res:
        show(*r)
    if len(res) > 1:
        c, models, agents, skills = collections.Counter(), collections.Counter(), collections.Counter(), collections.defaultdict(set)
        civ, hiv, st = [], [], datetime.timedelta()
        for _, c1, m1, a1, s1, ci, hi, s in res:
            c += c1; models += m1; agents += a1; civ += ci; hiv += hi; st += s
            for k, v in s1.items():
                skills[k] |= v
        show('Total', c, models, agents, skills, civ, hiv, st)


def num(n):
    return f'{n:,}'.replace(',', ' ')


def main():
    global DIR
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('what', choices=['list', 'replicas', 'usage', 'window', 'total'])
    ap.add_argument('--since'); ap.add_argument('--until'); ap.add_argument('--grep')
    ap.add_argument('--min', type=int, default=1); ap.add_argument('--ids'); ap.add_argument('--width', type=int, default=600)
    ap.add_argument('--buttons', action='store_true', help='replicas: show button answers too')
    ap.add_argument('--group', action='append', help='total: "Name=id1,id2", repeatable')
    ap.add_argument('--cap', type=int, default=15, help='total: at most this many minutes of the user\'s time per message')
    a = ap.parse_args()
    DIR = sessions_dir()
    if a.what == 'window':
        return window(a)
    if a.what == 'total':
        return task_total(a)
    if not (a.ids or a.since):
        sys.exit('--since YYYY-MM-DD or --ids is required.')
    files = pick(a)
    if not files:
        sys.exit('No sessions found: check --since, --grep and --min.')
    far = datetime.datetime.max.replace(tzinfo=datetime.timezone.utc)  # a fork without records of its own goes last
    files.sort(key=lambda f: span(split_fork(load(f), f)[0])[0] or far)
    total, seen = collections.Counter(), set()
    for f in files:
        rows, par = split_fork(load(f), f)
        a0, a1 = span(rows)
        sid = os.path.basename(f)[:8]
        hits = open(f, encoding='utf-8', errors='ignore').read().count(a.grep) if a.grep else ''
        head = f'== {sid}  {fmt(a0)} - {fmt(a1)}  "{title(rows)}"' + (f'  ({hits} mentions)' if a.grep else '')
        if par:
            head += f'  [fork of {par}: records shared with it are not shown or counted]'
        print(head)
        if a.what == 'replicas':
            typed = list(user_texts(rows))
            typed_set = {txt for _, txt in typed}
            items = []
            for t, txt in typed:
                if txt.startswith('Background (from the session that started this one)'):
                    txt = '[brief from another session] ' + txt.split('\n', 1)[-1]
                elif is_compaction(txt):
                    txt = '[session compacted, what follows is from the summary]'
                items.append((t, txt))
            items += [(t, '(on top of a turn) ' + txt) for t, txt in queued_texts(rows) if txt not in typed_set]
            ans, stat = answers(rows, a.buttons)
            items += ans
            for t, txt in sorted(items, key=lambda x: x[0] or far):
                txt = re.sub(r'\s*\n\s*', ' / ', txt)
                print(f'  [{fmt(t)}] {txt[:a.width]}' + ('...' if len(txt) > a.width else ''))
            if stat['questions']:
                print(f'  questions with options {stat["questions"]}: button {stat["button"]}, own words '
                      f'{stat["own words"]}, answered with a message {stat["message"]}, '
                      f'closed the window without an answer {stat["closed"]}')
        elif a.what == 'usage':
            u = usage(rows, f, seen)
            print(f'  model replies {u["replies"]}, context up to {num(u["context"])}, output {num(u["output"])}, '
                  f'cache read {num(u["cache"])}, agents {u["agents"]}')
            print('  tools: ' + ', '.join(f'{n} {c}' for n, c in u['tools']))
            if u['limit']:
                first, last = u['limit'][0], u['limit'][-1]
                print(f'  limit ({first[1]}): 5 hours {first[2]} -> {last[2]} %, week {first[3]} -> {last[3]} % '
                      f'({fmt(first[0])} -> {fmt(last[0])}; the 5-hour window may have reset in between)')
            for k in ('replies', 'output', 'cache', 'agents'):
                total[k] += u[k]
            total['browser'] += dict(u['tools']).get('browser', 0)
            for g in u['agent list']:
                t0, t1 = g['time']
                lim = ''
                if g['limit']:
                    lim = f', week {g["limit"][0][3]} -> {g["limit"][-1][3]} %'
                print(f'    agent "{g["description"]}" {t0.strftime("%H:%M") if t0 else "?"}-{t1.strftime("%H:%M") if t1 else "?"}: '
                      f'model replies {g["replies"]}, context up to {num(g["context"])}, cache read {num(g["cache"])}, '
                      f'browser {dict(g["tools"]).get("browser", 0)}{lim}')
                for k in ('replies', 'output', 'cache'):
                    total[k] += g[k]
                    total['agents: ' + k] += g[k]
    if a.what == 'usage' and len(files) > 1:
        print(f'== total {len(files)} sessions: model replies {total["replies"]}, output {num(total["output"])}, '
              f'cache read {num(total["cache"])}, agents {total["agents"]}')
        if total['agents']:
            print(f'   of which agents: model replies {total["agents: replies"]}, '
                  f'cache read {num(total["agents: cache"])}')


if __name__ == '__main__':
    main()
