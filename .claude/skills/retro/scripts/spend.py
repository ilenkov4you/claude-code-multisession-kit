#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Where the usage went over a period: all local sessions of this project and their agents.

  python3 -I spend.py --since "2026-11-23 00:30" [--until "2026-12-07 00:30"] [--top 20]

Why: to answer "how can we spend fewer tokens?" from the past weeks rather than in theory, and to compare
two periods - before and after a change in how you work (shorter rule files, a narrow executor agent,
agents instead of sessions for the parts of a task).

What it counts. One model reply - once, by its id; forks are counted after ordinary sessions (as in
sessions.py). "<synthetic>" replies are not counted. How the limit weighs the kinds of tokens is not
published, so the "weight" uses the ratio of API prices as an approximation: input 1, cache write 2 (the
one-hour cache), cache read 0.1, output 5. Sections:
- totals by kind of token, model, effort, sessions vs agents and context size;
- context of a reply by bucket (under 100k, 100-200k, 200-400k, 400-700k, over 700k);
- what started a session's turn: the user, a message from another session, the brief from the launching
  session, an app notice about launched sessions, a scheduled check, an agent or background command that
  finished, continuation after compaction; short turns (up to four replies, no agents launched) separately -
  these are checks that did no work;
- the starting context (first reply) of sessions and agents by day, and of agents by type;
- cache rewrites over 50k tokens outside the first reply: how many came after a break of more than an hour
  (the prompt cache expired) and what started that turn;
- the heaviest sessions and agent types;
- the size of tool results (thousands of characters) and images.
Cloud sessions and sessions on other computers are not here.

Needs sessions.py from the same folder.
"""
import argparse, collections, datetime, glob, importlib.util, json, os, statistics, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ss = None  # sessions.py from the same folder, loaded in main(): --help works without it
W ={'in': 1, 'cw': 2, 'cr': 0.1, 'out': 5}
KIND = {'human': 'the user', 'peer': 'message from another session', 'scheduled': 'scheduled check',
        'task_notification': 'agent or background command finished'}


def bucket(ctx):
    for b, lim in (('under 100k', 1e5), ('100-200k', 2e5), ('200-400k', 4e5), ('400-700k', 7e5)):
        if ctx < lim:
            return b
    return 'over 700k'


def trigger(o, text):
    if o.get('isCompactSummary'):
        return 'continuation after compaction'
    t = o.get('turnOrigin')
    if t == 'host_synthetic':
        return 'brief from the launching session' if text.startswith('Background (from the session') else 'app notice about launched sessions'
    return KIND.get(t, t or 'other')


def text_of(ct):
    if isinstance(ct, str):
        return ct
    if isinstance(ct, list):
        return ' '.join(b.get('text', '') for b in ct if isinstance(b, dict) and b.get('type') == 'text')
    return ''


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--since', required=True); ap.add_argument('--until')
    ap.add_argument('--top', type=int, default=20)
    a = ap.parse_args()
    global ss
    path = os.path.join(HERE, 'sessions.py')
    if not os.path.isfile(path):
        sys.exit(f'spend.py needs sessions.py of the retro skill in the same folder: {path}')
    spec = importlib.util.spec_from_file_location('sessions', path)
    ss = importlib.util.module_from_spec(spec); spec.loader.exec_module(ss)
    ss.DIR = ss.sessions_dir()
    t0 = datetime.datetime.fromisoformat(a.since).astimezone()
    t1 = datetime.datetime.fromisoformat(a.until).astimezone() if a.until else datetime.datetime.now().astimezone()

    seen, tot = set(), collections.Counter()
    by = collections.defaultdict(collections.Counter)
    sess, titles = collections.defaultdict(collections.Counter), {}
    atype = collections.defaultdict(collections.Counter)
    first_s, first_a = collections.defaultdict(list), collections.defaultdict(list)
    first_by_type = collections.defaultdict(list)
    turns = collections.defaultdict(lambda: collections.Counter())
    miss = []
    tchars, timgs, tcalls = collections.Counter(), collections.Counter(), collections.Counter()

    files = [f for f in glob.glob(os.path.join(ss.DIR, '*.jsonl'))
             if datetime.datetime.fromtimestamp(os.path.getmtime(f)).astimezone() >= t0]
    for f in sorted(files, key=ss.is_fork):
        sid = os.path.basename(f)[:8]
        sub = os.path.join(f[:-6], 'subagents')
        for g in [f] + (sorted(glob.glob(os.path.join(sub, '*.jsonl'))) if os.path.isdir(sub) else []):
            agent = g != f
            rows = ss.load(g)
            kind = ''
            if agent:
                try:
                    meta = json.load(open(g[:-6] + '.meta.json', encoding='utf-8'))
                    kind = meta.get('agentType', '?')
                except Exception:
                    kind = '?'
            else:
                rows, par = ss.split_fork(rows, f)
                titles[sid] = (f'[fork of {par}] ' if par else '') + ss.title(rows)
            trig, turn, prev, first, names = ('agent' if agent else 'start'), None, None, True, {}
            for o in rows:
                m = o.get('message') or {}
                t = ss.local(o['timestamp']) if o.get('timestamp') else None
                if o.get('type') == 'user':
                    ct = m.get('content')
                    if not agent and (o.get('turnOrigin') or o.get('isCompactSummary')):
                        trig = trigger(o, text_of(ct)); turn = None
                    if isinstance(ct, list) and t and t0 <= t < t1:
                        for b in ct:
                            if isinstance(b, dict) and b.get('type') == 'tool_result':
                                n = names.get(b.get('tool_use_id'), '?'); c = b.get('content')
                                if isinstance(c, str):
                                    tchars[n] += len(c)
                                elif isinstance(c, list):
                                    for x in c:
                                        if isinstance(x, dict) and x.get('type') == 'text':
                                            tchars[n] += len(x.get('text', ''))
                                        elif isinstance(x, dict) and x.get('type') == 'image':
                                            timgs[n] += 1
                    continue
                if o.get('type') != 'assistant':
                    continue
                launched = False
                for b in m.get('content') or []:
                    if isinstance(b, dict) and b.get('type') == 'tool_use':
                        n = b.get('name', '')
                        n = 'browser' if ('Browser' in n or 'chrome' in n) else ('mcp:' + n.split('__')[1][:14] if n.startswith('mcp__') else n)
                        names[b.get('id')] = n
                        launched = launched or n == 'Agent'
                mid, model = m.get('id'), (m.get('model') or '?').replace('claude-', '')
                if not mid or mid in seen or model == '<synthetic>':
                    continue
                seen.add(mid)
                if not t or not (t0 <= t < t1):
                    prev = t; continue
                for b in m.get('content') or []:
                    if isinstance(b, dict) and b.get('type') == 'tool_use':
                        tcalls[names.get(b.get('id'), '?')] += 1
                u = m.get('usage') or {}
                x = collections.Counter(n=1, **{'in': u.get('input_tokens', 0), 'cw': u.get('cache_creation_input_tokens', 0),
                                                'cr': u.get('cache_read_input_tokens', 0), 'out': u.get('output_tokens', 0)})
                ctx = x['in'] + x['cw'] + x['cr']
                x['w'] = sum(x[k] * W[k] for k in W)
                tot.update(x)
                by['model ' + model].update(x)
                by['effort ' + str(o.get('effort'))].update(x)
                by['who: ' + ('agents' if agent else 'sessions')].update(x)
                by['context ' + bucket(ctx)].update(x)
                sess[sid].update(x); sess[sid]['max'] = max(sess[sid]['max'], ctx)
                if agent:
                    sess[sid]['agents'] += x['w']; atype[kind].update(x)
                else:
                    if turn is None:
                        turn = collections.Counter(); turns[trig + '\x00' + str(len(turns))] = turn
                    turn['n'] += 1; turn['w'] += x['w']; turn['agents'] += launched
                if first:
                    (first_a if agent else first_s)[t.strftime('%m-%d')].append(ctx)
                    if agent:
                        first_by_type[kind].append(ctx)
                    first = False
                elif x['cw'] > 50000:
                    gap = (t - prev).total_seconds() / 60 if prev else -1
                    miss.append((gap, x['cw'], trig))
                prev = t

    if not tot['n']:
        sys.exit('No model replies in this period.')
    mln = lambda v: f'{v / 1e6:,.1f}'
    pct = lambda v: f'{v / tot["w"] * 100:5.1f} %'

    def line(k, c):
        return f'{k:44} {c["n"]:7} {mln(c["out"]):>7} {mln(c["cw"]):>8} {mln(c["cr"]):>9} {mln(c["w"]):>8} {pct(c["w"])}'

    print(f'Period {t0:%Y-%m-%d %H:%M} - {t1:%Y-%m-%d %H:%M}; sessions with replies: {len(sess)}; weight by API prices, millions')
    print(f'{"":44} {"replies":>7} {"output":>7} {"c.write":>8} {"c.read":>9} {"weight":>8}   share')
    print(line('TOTAL', tot))
    for k in sorted(by, key=lambda k: (k.split(' ')[0], -by[k]['w'])):
        print(line(k, by[k]))
    print('Share of weight by kind: ' + ', '.join(f'{name} {tot[k] * W[k] / tot["w"] * 100:.0f} %' for k, name in
                                                (('cr', 'cache read'), ('cw', 'cache write'), ('out', 'output'), ('in', 'input'))))

    print('\nWhat started a session\'s turn (weight of the sessions themselves, without agents):')
    agg = collections.defaultdict(collections.Counter)
    for k, c in turns.items():
        name = k.split('\x00')[0]
        agg[name]['turns'] += 1; agg[name]['n'] += c['n']; agg[name]['w'] += c['w']
        if c['n'] <= 4 and not c['agents']:
            agg[name]['short'] += 1; agg[name]['w_short'] += c['w']
    for name, c in sorted(agg.items(), key=lambda kv: -kv[1]['w']):
        print(f'  {name:40} turns {c["turns"]:5}, replies {c["n"]:6}, weight {mln(c["w"]):>7} ({pct(c["w"])}); '
              f'short without agents: {c["short"]} turns, {pct(c["w_short"])}')

    print('\nStarting context, median in thousands of tokens (sessions / agents):')
    for d in sorted(set(first_s) | set(first_a)):
        s = f'{statistics.median(first_s[d]) / 1e3:.0f} (n={len(first_s[d])})' if first_s[d] else '-'
        g = f'{statistics.median(first_a[d]) / 1e3:.0f} (n={len(first_a[d])})' if first_a[d] else '-'
        print(f'  {d}: {s} / {g}')
    print('  agents by type: ' + '; '.join(f'{k} {statistics.median(v) / 1e3:.0f} (n={len(v)})' for k, v in
                                          sorted(first_by_type.items(), key=lambda kv: -len(kv[1]))[:12]))

    long_ = [m for m in miss if m[0] > 60]
    print(f'\nCache rewrites over 50k outside the first reply: {len(miss)} times, {mln(sum(m[1] for m in miss))}M written '
          f'({pct(sum(m[1] for m in miss) * W["cw"])}); after a break of more than an hour - {len(long_)} times. What started '
          'the turn: ' + ', '.join(f'{k} {v}' for k, v in collections.Counter(m[2] for m in long_).most_common()))

    print(f'\nSessions by weight (with their agents), top {a.top}:')
    for sid, c in sorted(sess.items(), key=lambda kv: -kv[1]['w'])[:a.top]:
        print(f'  {sid} {c["n"]:5} replies, weight {mln(c["w"]):>6} ({pct(c["w"])}), context up to {c["max"] / 1e3:.0f}k, '
              f'agents {c["agents"] / max(c["w"], 1) * 100:.0f} %  "{titles.get(sid, "")[:70]}"')
    print('\nAgents by type:')
    for k, c in sorted(atype.items(), key=lambda kv: -kv[1]['w'])[:a.top]:
        print(line(k, c))
    print('\nTool results: thousands of characters, calls, images')
    for k, v in tchars.most_common(12):
        print(f'  {k:26} {v / 1e3:9,.0f} {tcalls[k]:6} {timgs[k]:5}')


if __name__ == '__main__':
    main()
