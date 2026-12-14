---
name: archive-sessions
description: Archive old Claude Code sessions in the Claude desktop app - picks sessions idle for more than three days and leaves alone running, pinned and waiting ones and those with unsaved work. Use it when the user asks to archive, clean up or tidy old sessions or to clear the sidebar.
---

# Archiving old sessions

Why: dozens of idle sessions clutter the sidebar, and each one keeps a process that holds memory even when it is silent (the `memory-check.py` hook suggests this skill when they add up). Archiving is reversible: a session comes back from the archive in the app's sidebar or with `unarchive_session`. Deleting (`delete_session`) is irreversible: only on the user's direct request.

## In brief: what it does and when to call it

Archives old Claude Code sessions in the Claude desktop app (the Code tab). Picks sessions idle for more than three days or older than a boundary the user named. Leaves alone running and pinned sessions, families where at least one session is fresh, sessions that wait for the user's answer, and sessions with unsaved work in their own copy of the repository (worktree). Archives the root sessions of families (their child sessions follow), checks the list again, writes a journal entry and commits it. Use it whenever the user asks to archive, clean up or tidy old sessions, to sort out the session list or the sidebar - even if the word "archive" is not used. Not for deleting sessions for good (only on the user's direct request) and not for a retrospective over sessions (retro).

## 1. The list

- Load the tools in one call: `ToolSearch` with `select:mcp__ccd_session_mgmt__list_sessions,mcp__ccd_session_mgmt__archive_session,mcp__ccd_session_mgmt__get_session,mcp__ccd_session_mgmt__list_events`.
- Call `list_sessions` with `limit` 200: by default it returns 20 sessions, and the old ones are not among them. The current session is not in the list.

## 2. What counts as old

- If the user named a boundary ("older than a week", "everything before the 10th", "except the launch sessions"), select by it.
- Otherwise a session is old when its last activity (`lastActivityAt`) was more than three days ago. Compute times with a command (`date`), not in your head. If around the boundary sessions are hours apart and beyond it there is a gap of a day or more, draw the boundary at the gap and say so in the report.
- If nothing is older than three days, do not stop there: ask the user for a boundary and give the number of sessions for each option (how many are older than one day, two days and so on).
- Do not archive, even if the session is old:
  - a running one (`isRunning: true`);
  - a pinned one (`pinned: true`);
  - any session of a family that has a fresh or running session. A family is a session and everything it started (`startedBy`), down the chain. A dispatcher finds its sessions with `list_sessions` with `linked`, and archiving in the middle of a task breaks its checks;
  - a session in its own copy of the repository (the worktree and branch are visible in `get_session`) if that copy has uncommitted changes or unpushed commits: archiving deletes the copy. Check with `git -C <folder> status --short` and `git -C <folder> log @{u}..` and tell the user what you found. Sessions opened directly in the project folder, without a copy of their own, lose no files when archived.
  - a session with an unanswered question to the user or with a proposed new-session card the user has neither started nor dismissed: archiving makes the card disappear, and the question gets lost. Before archiving, look at the last events of every selected session (`list_events` with `limit` 8, all calls in one message): a turn that ends with a question to the user (a question window, buttons under the message, a question in the text) or a permission dialog, or a proposed card, means the session waits for the user. Do not archive such sessions; give the user a list instead: which session and what in it waits for them.
- Sessions of scheduled tasks appear anew at every run; their old runs can be archived.

## 3. Archiving

- Do not ask for consent for each session: the user's request is the consent, and archiving is reversible.
- Archive only the root sessions of families: without `startedBy`, or with a `startedBy` that is not in the list. Child sessions that have finished go to the archive together with their root, and the call's result lists them. Send all calls in one message.
- In `reason` write briefly: "Old session: last activity <date>".
- In auto mode the first `archive_session` call may come back with the error "a hook changed this call's input": the app adds a `session` field with the session's title and date to the call. Repeat the calls with the input from the error text as is, in one message and only those calls. Better, pass the `session` field in the same form right away; such a call goes through the first time. The form of the field: `"<title>" (auto-generated title), folder <cwd>, last active YYYY-MM-DD (<sessionId>)` - the title and folder from `list_sessions`, the date is the day of `lastActivityAt`. Sessions named by an agent have `title set by an agent` instead of `auto-generated title`; `list_sessions` does not show this directly, but in practice it matched the sessions that have a `name` field. If the form does not match, the error gives the right input - repeat it as is. If the repeat is rejected too, do not repeat again: tell the user that auto mode cannot verify the call and suggest approving the archiving manually.

## 4. Check and report

- Call `list_sessions` again and compare: only the sessions you decided to keep should remain. If one did not go to the archive (it is open on screen, it is running), name it and the reason. The app does not archive a session with "Keep computer awake" switched on, and the setting itself keeps the computer from sleeping: name such a session to the user and say what to do - switch the setting off in the session's menu or archive the session from the sidebar.
- In the report tell the user how many sessions were archived and from which days, what they were about (by topic, not a list of fifty titles), what was kept and why. Call a boundary Claude chose by itself Claude's choice.

## 5. Journal and commit

- An entry in the journal (`journal/YYYY-MM-DD.md` of the project root, or of the part of the project the session works in): what was archived, the boundary and who chose it, what was kept.
- Commit with `scripts/git-commit-own.py` using `--edits` (the journal is shared by sessions) and `--push`.
