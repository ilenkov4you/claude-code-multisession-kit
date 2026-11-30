#!/usr/bin/env python3
"""Before a question to the user: get_usage and a one-off check scheduled after the window reset.

Rule behind the hook: before every wait after which the work is not finished - a question to the user
included - call get_usage and schedule a one-off check (CronCreate, recurring: false) a few minutes after
the nearest reset of the five-hour usage window. A session whose window ran out while it was waiting for
an answer will not continue by itself: when the user finally answers, the window may be exhausted, and
after the reset nobody wakes the session up. Having the rule in CLAUDE.md is not enough in practice:
sessions ask questions without checking, and the first get_usage can show 100 % of the window.

Fires before mcp__ccd_turn__wrap_up with a question (the "ask" field) and before AskUserQuestion. Reads
the session transcript (transcript_path) and lets the question through if:
  - the last get_usage was no more than 30 minutes ago;
  - after the five-hour window reset from that get_usage (resetsAt) there is a check: a one-off
    CronCreate for a time not earlier than the reset and not yet past, not removed by CronDelete, or a
    recurring CronCreate created in the last three days and not removed. If get_usage gave no reset time
    (the window has not started), a fresh get_usage is enough.
Otherwise it blocks the call (exit code 2) and tells Claude what to do. A second call of the same
session within 10 minutes after a block, with no new get_usage, is let through: a session without
get_usage or CronCreate tools will not get stuck.

Tool names are those of the Claude desktop app (Code tab): mcp__ccd_session_mgmt__get_usage,
mcp__ccd_turn__wrap_up, CronCreate, CronDelete.

Replay on past cases - python3 -I usage-before-question.py --replay <transcript.jsonl>: for every
question in the transcript shows whether the hook would have blocked it or let it through.
"""
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone

FRESH = timedelta(minutes=30)
RETRY = timedelta(minutes=10)
RECURRING_TTL = timedelta(days=3)
USAGE = "mcp__ccd_session_mgmt__get_usage"
QUESTION_TOOLS = ("mcp__ccd_turn__wrap_up", "AskUserQuestion")


def ts_of(d):
    t = d.get("timestamp")
    if not t:
        return None
    try:
        return datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        return None


def five_hour_reset(text):
    """resetsAt of the five-hour window from a get_usage reply, or None."""
    try:
        data = json.loads(text)
    except ValueError:
        m = re.search(r'"resetsAt":\s*"([^"]+)"', text)
        return parse_iso(m.group(1)) if m else None
    windows = ((data.get("plan") or {}).get("windows")) or []
    pick = None
    for w in windows:
        if "5" in str(w.get("label", "")) and "hour" in str(w.get("label", "")).lower():
            pick = w
            break
    if pick is None and windows:
        pick = windows[0]
    return parse_iso((pick or {}).get("resetsAt"))


def parse_iso(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None


def cron_run_at(expr, created):
    """Run time of a one-off check "M H D Mo *" in local time, or None."""
    parts = str(expr).split()
    if len(parts) != 5 or not all(p.isdigit() for p in parts[:4]):
        return None
    mi, h, d, mo = (int(p) for p in parts[:4])
    year = created.astimezone().year
    try:
        run = datetime(year, mo, d, h, mi).astimezone()
        if run < created - timedelta(days=1):
            run = datetime(year + 1, mo, d, h, mi).astimezone()
    except ValueError:
        return None
    return run


def result_text(c):
    cont = c.get("content")
    if isinstance(cont, str):
        return cont
    if isinstance(cont, list):
        return "".join(x.get("text", "") for x in cont if isinstance(x, dict))
    return ""


def scan(path, until=None):
    """State from the transcript: the last get_usage (time, reset) and scheduled checks.

    until - line number to read up to (for --replay)."""
    pending = {}  # call id -> (name, input, time)
    usage = None  # (call time, resetsAt)
    crons = {}  # task id -> {"run": time or None, "recurring": bool, "created": time}
    deleted = set()
    keys = ('"name":"' + USAGE, '"name":"CronCreate"', '"name":"CronDelete"')
    with open(path, encoding="utf-8", errors="replace") as f:
        for n, line in enumerate(f):
            if until is not None and n >= until:
                break
            tool_use = any(k in line for k in keys)
            is_result = pending and '"tool_result"' in line and any(i in line for i in pending)
            if not tool_use and not is_result:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            # the transcript may contain copies of the model request without a timestamp - skip them
            if d.get("type") not in ("assistant", "user"):
                continue
            content = (d.get("message") or {}).get("content")
            if not isinstance(content, list):
                continue
            t = ts_of(d)
            for c in content:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "tool_use" and c.get("name") in (USAGE, "CronCreate", "CronDelete"):
                    if c["name"] == "CronDelete":
                        deleted.add(str((c.get("input") or {}).get("id", "")))
                    else:
                        pending[c.get("id")] = (c["name"], c.get("input") or {}, t)
                elif c.get("type") == "tool_result" and c.get("tool_use_id") in pending:
                    name, inp, t0 = pending.pop(c["tool_use_id"])
                    text = result_text(c)
                    if c.get("is_error"):
                        continue
                    if name == USAGE:
                        usage = (t0 or t, five_hour_reset(text))
                    else:
                        m = re.search(r"task ([0-9a-f]+)", text)
                        tid = m.group(1) if m else str(len(crons))
                        rec = bool(inp.get("recurring", True))
                        created = t0 or t
                        crons[tid] = {
                            "recurring": rec,
                            "created": created,
                            "run": None if rec else cron_run_at(inp.get("cron", ""), created),
                        }
    live = {k: v for k, v in crons.items() if k not in deleted}
    return usage, live


def decide(path, now, until=None):
    """(let through or not, reason for blocking)."""
    usage, crons = scan(path, until)
    if usage is None or usage[0] is None:
        return False, "get_usage has not been called in this session yet"
    reset = usage[1]
    if reset is None:
        age = now - usage[0]
        if age <= FRESH:
            return True, ""
        return False, (f"the last get_usage was {int(age.total_seconds() // 60)} minutes ago "
                       "and gave no reset time")
    if reset <= now:
        local = reset.astimezone().strftime("%H:%M")
        return False, f"the five-hour window from the last get_usage reset at {local}, and there has been no get_usage since"
    for c in crons.values():
        if c["recurring"]:
            if c["created"] and now - c["created"] <= RECURRING_TTL:
                return True, ""
        elif c["run"] is None or (c["run"] >= reset and c["run"] > now):
            return True, ""
    local = reset.astimezone().strftime("%H:%M")
    return False, f"there is no check scheduled after the five-hour window resets at {local}"


def state_file(session_id):
    safe = re.sub(r"[^A-Za-z0-9_-]", "", str(session_id)) or "unknown"
    return os.path.join(tempfile.gettempdir(), f"usage-before-question-{safe}.json")


MESSAGE = (
    "The usage-before-question hook blocked a question to the user: {why}. "
    "A question is a wait too. Before it, while the work is not finished, call get_usage ({usage}); if there is "
    "no one-off check for the nearest reset yet (CronList), schedule one - CronCreate, recurring: false, a few "
    "minutes after resetsAt of the five-hour window, with the text \"Start with get_usage... If the work is not "
    "finished, continue: ...\" and what is left to do. In your message to the user, give the time of the check and "
    "say that it needs the computer awake and the app open. Then ask the question again. If this session has no "
    "get_usage or CronCreate, repeat the call: a second call within 10 minutes is let through."
)


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    tool = data.get("tool_name", "")
    inp = data.get("tool_input") or {}
    if tool not in QUESTION_TOOLS:
        return 0
    if tool == "mcp__ccd_turn__wrap_up" and not str(inp.get("ask") or "").strip():
        return 0
    path = data.get("transcript_path")
    if not path or not os.path.exists(path):
        return 0
    now = datetime.now(timezone.utc)
    try:
        ok, why = decide(path, now)
    except Exception:  # the hook must not break a question because of its own error
        return 0
    if ok:
        return 0
    sf = state_file(data.get("session_id"))
    try:
        with open(sf, encoding="utf-8") as f:
            last = parse_iso(json.load(f).get("blocked"))
    except (OSError, ValueError, AttributeError):
        last = None
    if last and now - last <= RETRY:
        try:
            os.remove(sf)
        except OSError:
            pass
        return 0
    try:
        with open(sf, "w", encoding="utf-8") as f:
            json.dump({"blocked": now.isoformat()}, f)
    except OSError:
        pass
    print(MESSAGE.format(why=why, usage=USAGE), file=sys.stderr)
    return 2


def replay(path):
    """For every question in the transcript: what the hook would have said at that moment."""
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    for n, line in enumerate(lines):
        if not any(('"name":"' + q) in line for q in QUESTION_TOOLS):
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        for c in (d.get("message") or {}).get("content") or []:
            if not isinstance(c, dict) or c.get("type") != "tool_use" or c.get("name") not in QUESTION_TOOLS:
                continue
            inp = c.get("input") or {}
            if c["name"] == "mcp__ccd_turn__wrap_up" and not str(inp.get("ask") or "").strip():
                continue
            t = ts_of(d)
            if t is None:
                continue
            ok, why = decide(path, t, until=n)
            ask = str(inp.get("ask") or (inp.get("questions") or [{}])[0].get("question", ""))[:70]
            local = t.astimezone().strftime("%Y-%m-%d %H:%M")
            print(f"{local}  {'let through' if ok else 'blocked'}  {why}  | {ask}")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--replay":
        replay(sys.argv[2])
        sys.exit(0)
    sys.exit(main())
