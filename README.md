# claude-code-multisession-kit

Tools for working with many Claude Code sessions in one project folder: a script that commits only the current session's own changes, checks that run when a session opens, guard hooks, and three skills - a dispatcher for tasks that span several sessions or agents, a retrospective built from session transcripts, and archiving of old sessions.

This kit comes from the system I use every day to run pmclub, an online school for project and product managers: more than 1,200 Claude Code sessions and about 5,900 commits since October 2026, with several sessions working in one project folder at once.

## The problem it solves

When several Claude Code sessions work in the same folder - in parallel or one stage after another - the same things go wrong again and again:

- **Commits collide.** All sessions share one git index. One session stages its version of a shared file (a journal, a status file), another overwrites it, and a commit carries someone else's half-finished edits while losing its own.
- **Waiting goes unnoticed.** A session asks a question and waits; the five-hour usage window runs out meanwhile; after the reset nobody wakes the session up, and the work stands still for hours.
- **Follow-ups get lost.** "Check the numbers on Friday" or "run a retrospective after the launch" is written in a journal entry that no later session reads.
- **Long sessions get expensive,** and side sessions (forks) finish work the main session never hears about.
- **The machine runs out of memory** with dozens of idle sessions open.
- **Coordination is ad hoc.** A coordinating session promises things the app cannot do (start sessions from a scheduled check), misjudges the shared usage window, or reports "nothing new" twenty times.

The kit is a set of small, independent pieces aimed at exactly these failures. Each piece came out of a real failure in daily multi-session work; the hooks that read transcripts have a `--replay` mode, and they were replayed against transcripts of past sessions before being kept. Take what you need; nothing depends on everything else.

## What's inside

| Path | Kind | What it does |
|---|---|---|
| `scripts/git-commit-own.py` | script | Commits only this session's files and edits through a temporary index, never touching the shared index; retries if another session moved the branch; refuses to commit a whole shared journal or skill file without `--whole`, and with `--whole` stops if more than one journal entry changed; stops when edits would leave a second copy of a journal entry; catches a stale commit message; takes a folder as all its files. When a push is rejected, merges with the remote commits without stash and pushes again (`--push-only` to retry later); the last line names the work commit, not the merge. |
| `scripts/git-check.py` | SessionStart hook | Reports uncommitted files older than a day, unpushed and unpulled commits - in the project repo and in top-level subfolders with their own repo - and tells Claude to sort them out itself instead of listing them to the user. |
| `scripts/checks-due.py` | SessionStart hook | Shows open journal checklist items whose date has come (`- [ ] 2026-12-03 - check ...`), from the last 90 days. Tells Claude to name to the user only the items that need the user, and to close items already done. |
| `scripts/retro-due.py` | SessionStart hook | Shows open retrospective items from the last 90 days, for Claude to run or schedule itself. |
| `scripts/journal_items.py` | module + script | The one journal parser both hooks use: checklist items, "Open questions" sections, dates, merging of copied items, closing by `- [x]`. `list` prints every open item of all journals. |
| `scripts/memory-check.py` | SessionStart + UserPromptSubmit hook (macOS) | Warns when RAM is overloaded (memory pressure, swap, total memory of Claude Code sessions) and suggests what to close or archive. Samples at most every 10 minutes. |
| `scripts/deck2pdf.py` | script (macOS + Chrome) | Turns a claude.ai slide deck (Artifact of the "Slides" type, files fetched with the Artifact tool) into a 1920x1080 PDF and checks that every word of every slide landed on its page. |
| `scripts/save-token.sh` | script | Saves an API token to `~/.config/<service>/token` from a hidden terminal prompt - no clipboard, nothing in the chat. |
| `scripts/open-sessions.py` | script + SessionStart hook (desktop app) | Lists unarchived sessions in every organization of the Claude desktop app (for example personal and Team); as a hook, shows those in the other organization that wait for the user. |
| `.claude/hooks/usage-before-question.py` | PreToolUse hook (desktop app) | Blocks a question to the user until the session has called `get_usage` and scheduled a one-off check after the usage window resets. |
| `.claude/hooks/window-hides-message.py` | PreToolUse hook (desktop app) | Blocks an `AskUserQuestion` window about texts (posts, drafts, pages) that has no previews: the open window hides the message above it. For a contested choice it asks for an example in each option's preview. |
| `.claude/hooks/context-after-commit.py` | PostToolUse hook | After a successful commit in a session above 300k tokens of context, reminds Claude once to suggest a new session. |
| `.claude/hooks/fork-report.py` | Stop hook (desktop app) | A fork ("btw" side session) that committed files cannot end its turn until it has told the main session via `SendMessage`. |
| `.claude/hooks/no-video-sound.py` | PreToolUse hook | Blocks navigation to video sites in the app's built-in browser or Claude in Chrome unless the very next step mutes and pauses all media. |
| `.claude/hooks/no-cd.sh` | PreToolUse hook | Blocks `cd` in Bash commands, so the session's working directory and file links stay stable. |
| `.claude/hooks/py-utf8.py` | PreToolUse hook (macOS system Python) | Blocks running Python code with a line over 1 KB of non-ASCII text and no encoding declaration - the system Python 3.9 on macOS fails on such lines at random. |
| `.claude/hooks/context-on-message.py` | UserPromptSubmit hook | On a user message in a session above 300k tokens of context, reminds Claude to suggest a new session - once per 100k tokens of growth. |
| `.claude/hooks/context-before-agents.py` | PreToolUse hook | Blocks the first agent launch in a session above 250k tokens once and reminds Claude to suggest a new session: every agent's report re-reads the whole context. |
| `.claude/hooks/detach-check.py` | Stop hook (desktop app) | A session that started another session in this turn and did not detach it gets a reminder to detach, so the new session's notes stop waking it. |
| `.claude/hooks/question-answer-last.py` | UserPromptSubmit hook | On a user message with a question, reminds Claude that the full answer goes into the last message of the turn, not a status line in the middle. |
| `.claude/skills/dispatcher/` | skill | How to run a task across several sessions or agents: agents inside one session by default, plan and cost (also before a wave of agents), launching everything in the user's turn, session cards when the app will not launch, briefs, scheduled checks with usage, a browser lock, wrap-up, retrospective. |
| `.claude/skills/retro/` | skill + `scripts/sessions.py`, `scripts/spend.py` | A retrospective from facts, run by a background agent: sessions of the task, the user's own messages (including answers typed into option questions), model replies, agents, context, the task's share of the usage window, and what the whole task cost (`total`: tokens, Claude's time, an estimate of the user's time, agents, skills). |
| `.claude/skills/archive-sessions/` | skill | Archives idle sessions safely: skips running, pinned, families with a fresh member, sessions waiting for the user's answer, and worktrees with unsaved work. |
| `settings.example.json` | example | The `hooks` section that wires all of the above. |

## How to install

Copy what you want into your project and wire the hooks:

```bash
KIT=/path/to/claude-code-multisession-kit
PROJECT=/path/to/your/project
mkdir -p "$PROJECT/scripts" "$PROJECT/.claude/hooks" "$PROJECT/.claude/skills"
cp "$KIT"/scripts/* "$PROJECT/scripts/"
cp "$KIT"/.claude/hooks/* "$PROJECT/.claude/hooks/"
cp -R "$KIT"/.claude/skills/dispatcher "$KIT"/.claude/skills/retro "$KIT"/.claude/skills/archive-sessions "$PROJECT/.claude/skills/"
chmod +x "$PROJECT/.claude/hooks/no-cd.sh" "$PROJECT/scripts/save-token.sh"
```

Then merge the `hooks` section of `settings.example.json` into `$PROJECT/.claude/settings.json` (or `settings.local.json` if you do not want to commit it), keeping only the hooks you want. Hook commands use `$CLAUDE_PROJECT_DIR`, which Claude Code sets for hooks. Open `/hooks` in a session to check what is active; new hooks apply to sessions started afterwards.

`memory-check.py` and the "Current time" line are machine-wide by nature: you can move them to `~/.claude/settings.json` with absolute paths instead.

The skills need no setup: Claude Code picks up `.claude/skills/<name>/SKILL.md` in the project. The kit has no agents.

### Conventions the scripts expect

- **Project root.** The scripts assume they live in `<project>/scripts/`. If not, set `KIT_ROOT` to the project folder.
- **Journal.** Session notes go to `journal/YYYY-MM-DD.md` in the project root and, optionally, in top-level subfolders (`<subfolder>/journal/...`) if you keep one folder per product or area. A different folder name: `KIT_JOURNAL_DIR`. `checks-due.py`, `retro-due.py` and the journal guard of `git-commit-own.py` use it. Without a journal these three simply find nothing.
- **Dated checks** start with the date: `- [ ] 2026-12-03 - check the open rate`, also `- [ ] 3.12 - ...`, `- [ ] (proposal) Fri 4.12 - ...`.
- **Retrospective items:** `- [ ] Retro on <task> after <event>`, `- [ ] Extend the retro on <task> with work after <date and time>`.
- **Open questions** to the user go into the "Next" part of an entry as `- [ ] To <name>: <question>`. `journal_items.py` also reads plain `- ...` lines under a heading that starts with "Open questions", but the hooks show only `- [ ]` items.
- **How far back.** The hooks read journal files from the last 90 days by the date in the file name, and show each item by its own date.
- **Nested repositories.** `git-check.py` also checks top-level subfolders that have their own `.git`.
- **Transcripts.** `sessions.py` and the `--replay` modes of the hooks read `~/.claude/projects/<project path with every non-alphanumeric character replaced by ->/`; run them from the project folder, or set `RETRO_SESSIONS_DIR`.

| Variable | Used by | Default |
|---|---|---|
| `KIT_ROOT` | git-check, checks-due, retro-due, journal_items | parent of the `scripts/` folder |
| `KIT_JOURNAL_DIR` | checks-due, retro-due, journal_items, git-commit-own | `journal` |
| `KIT_PEOPLE` | journal_items (the "who" column of `list` and `tsv`) | none; e.g. `Alex,Sam` |
| `KIT_CONTEXT_LIMIT` | context-after-commit, context-on-message | `300000` tokens |
| `KIT_AGENT_CONTEXT_LIMIT` | context-before-agents | `250000` tokens |
| `KIT_ORG_NAMES` | open-sessions (names for organization ids) | none; e.g. `<uuid>=Personal,<uuid>=Team` |
| `RETRO_SESSIONS_DIR` | retro/scripts/sessions.py | derived from `CLAUDE_PROJECT_DIR` or the current folder |

### Lines worth adding to your CLAUDE.md

The hooks enforce behaviour; Claude works better when the rule is also written down:

```markdown
- When several sessions work in this folder, commit with `scripts/git-commit-own.py`: own files with --file,
  shared files (journal, status) only with --edits. Never `git add` shared files: sessions share one index.
  Never stash: if a push is rejected, the script merges by itself; name the commit from its "work commit:" line.
- Before every wait after which the work is not finished (a question to the user, the end of a turn with
  agents running), call get_usage and schedule a one-off check (CronCreate, recurring: false) a few minutes
  after the five-hour window resets, with the text "If the work is not finished, continue: ...".
- A check that waits for an event goes into the journal as an item starting with the date the event will
  have happened: `- [ ] 2026-12-03 - ...`.
- A session that hands a task over to another session adds "- [ ] Retro on <task> after <event>" to the
  "Next" part of its journal entry.
```

### Using git-commit-own.py

```bash
# own new or exclusively edited files
python3 -I scripts/git-commit-own.py . -m "Add pricing page draft" --file drafts/pricing.md --push

# your own entry in a shared journal: insert it at the top of the committed version
cat > /tmp/edits.json <<'EOF'
{"journal/2026-12-01.md": [["^", "# 2026-12-01 (14:10) - pricing page\n\n- drafted the page\n\n"]]}
EOF
python3 -I scripts/git-commit-own.py . -m @/tmp/msg-pricing.txt --edits /tmp/edits.json --push

# a whole new folder (files ignored by .gitignore are skipped)
python3 -I scripts/git-commit-own.py . -m "Add the pricing research" --file research/pricing --push

# the push was rejected because the remote changed files that hold uncommitted edits: push again later
python3 -I scripts/git-commit-own.py . --push-only

# see what would be committed
python3 -I scripts/git-commit-own.py . -m "..." --file a.md --dry-run
```

Run `python3 scripts/git-commit-own.py --help` and read the docstring for the exact rules of `--edits` (insertions, replacements, deletions, `^` and `$`).

## Requirements

- Claude Code. The dispatcher and archive-sessions skills and the `usage-before-question`, `window-hides-message` and `fork-report` hooks rely on the **Claude desktop app** (Code tab): its session tools (`list_sessions`, `get_session`, `get_usage`, `archive_session`, `SendMessage`, `stop_session`, `wrap_up`), its question window (`AskUserQuestion` with option previews), forks and scheduled checks (`CronCreate`). Wire these hooks only where you use the desktop app: in a terminal session there is no `get_usage`, so `usage-before-question` would block the first question in every 10-minute stretch.
- Python 3.9 or newer, standard library only.
- git; the merge after a rejected push needs git 2.38 or newer (`git merge-tree --write-tree`).
- `jq` for `no-cd.sh`.
- macOS for `memory-check.py` (`top`, `sysctl`), `deck2pdf.py` (also Google Chrome in `/Applications` and `osascript`), and `py-utf8.py` (only relevant to the system Python 3.9).

## Limitations

- Built and used on one Mac with the Claude desktop app in late 2026. Tool names (`mcp__ccd_*`, `mcp__Claude_Browser__*`, `mcp__claude-in-chrome__*`), the `get_usage` reply format (`"5-hour limit"`, `resetsAt`), the fork reminder text and app behaviour (for example, that new sessions cannot be started from a scheduled check) are those of that app version and may change.
- Several pieces parse session transcripts (`~/.claude/projects/*.jsonl`), an internal, undocumented format. If it changes, `sessions.py`, `usage-before-question.py`, `context-after-commit.py` and `fork-report.py` may stop seeing what they look for. The hooks are written to fail open: on their own errors they let the call through.
- The skills are written for one person who works with Claude across many sessions in one folder, keeps a journal and a decision file per task. Adapt the wording to your setup.
- `git-commit-own.py` commits to the current branch and pushes to `origin`; it is not meant for merges or rebases. `--edits` expects UTF-8 text files.
- Hooks are guardrails, not guarantees. The blocking hooks that could get in the way of a legitimate call (`usage-before-question`, `window-hides-message`) let a repeated call through within 10 minutes; `fork-report` lets the second stop in a row through.
- Thresholds (300k tokens, 80 % of the window, 90 days of journals, three days for archiving, memory limits) are judgement calls from one person's work. Change them in the code.
- Several hook messages encode a working style: housekeeping (old uncommitted files, Claude's own dated checks, pending retrospectives) is handled by Claude and not listed to the user. If you want to see all of it, edit the message text in `git-check.py`, `checks-due.py` and `retro-due.py`.

## Credits

Built with Claude Code by Dmitrii Ilenkov - https://ilenkov.com

## License

MIT, see [LICENSE](LICENSE).
