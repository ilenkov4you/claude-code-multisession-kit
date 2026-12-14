---
name: retro
description: Claude's retrospective after a big task - the task's sessions, the user's messages and the limit spent from session transcripts, a review by a template into the journal. Use it when a task took several sessions or a whole day, and when the user says "retro", "retrospective", "lessons learned", "what worked and what didn't".
---

# Retrospective after a big task

Why: every big task teaches something about the subject, about the user and about Claude itself, and without a review this is lost between sessions. The review must rest on facts - the user's messages, usage numbers, the journal - and not on Claude's memory of how it went. The most concrete lessons usually come from the user's own messages ("I don't understand", "give me the links first") and from limit numbers, and those are exactly what first-pass summaries leave out.

## In brief: what it does and when to call it

Claude's retrospective after a big task - a multi-session job, a whole day of work, the end of a long run. Collects the task's sessions, the user's messages and the limit spent with a script over the local session transcripts, reads the project journal and past retrospectives and answers by a template - summary, what was done, what was learned, what worked, what did not (with quotes and numbers), what to do differently, side learnings, what next and ideas, open questions, proposed changes to rules, skills and agents (applied after the user's "yes", or applied right away and offered for reverting if the user allows that for skills and agents); writes the result into the journal and pitfalls into the project's pitfalls table. Use it whenever a task took several sessions or a whole day, as the last item of a multi-session brief, and when the user says "retro", "retrospective", "lessons learned", "what did you learn", "what worked and what didn't", "what would you do differently", "what should we add to the rules, skills, agents" - even if the word "retro" is not used. Not for summarising chats and not for reviewing someone else's work.

The skill's description is kept to one or two sentences on purpose: the descriptions of all skills are loaded into every session's context, so the full description lives here.

## When

- The task took several sessions or a whole day.
- The last item of any multi-session brief written to a file: add it when you write the brief. A session that hands a task over to another session writes "- [ ] Retro on <task> after <event>" in the "Next" part of its journal entry; the `retro-due.py` hook shows such items at session start. Make the condition an event the user will notice (the end of a named session, a launch, a date), not an ongoing activity that never ends.
- The user asks, in any words from the description.

If a retrospective on the task already exists, do not repeat it: read it and add only what is missing, with a link to the earlier entry.

## Who runs it

A background agent with a narrow toolset (a general-purpose executor agent, if you keep one) inside the session where the work ended. The agent's fresh context is cheaper than the long session's, and the run does not wait for the user. The agent's brief: the task and its sessions (id prefixes or the text for `--grep`), the journal entry for the result, and the path to this skill file - the agent reads it and follows steps 1-4. The agent asks the user nothing: it writes its questions into the "Open questions" section. The session reads the result, applies what it may apply (section "After the yes") and asks the user one question window from step 4. A retrospective that was not run before its session was archived is run the same way by any session where the `retro-due.py` hook showed its item.

Start the agent as soon as the work ends. Postponing a retrospective until the five-hour window resets is the user's call; the session postpones it by itself only if, at the current tempo, the window would run out before the retrospective is done.

## 1. Boundaries of the task

Which work, which part of the project, from which date to which. Find the journal entries on the topic (`grep -n "^# " journal/<date>.md`) and the tag by which sessions belong to the task - usually the task's folder name or the product name.

## 2. Data - with scripts, not by hand

Sessions started through Remote Control (`entrypoint: remote-control` in the transcript) are in the same local transcripts and are found by `list`. They have no Chrome and no built-in browser: check this when the retrospective looks at why a browser step was not done.

```bash
S=.claude/skills/retro/scripts/sessions.py
python3 -I $S list     --since <YYYY-MM-DD> --grep "<tag>" --min 20   # which sessions worked on the task
python3 -I $S replicas --since <YYYY-MM-DD> --grep "<tag>" --min 20   # the user's messages by session, with own-words answers to option questions and messages sent on top of a turn (--buttons adds button answers)
python3 -I $S usage    --since <YYYY-MM-DD> --grep "<tag>" --min 20   # model replies, browser, context, limit - and the agents inside sessions
python3 -I $S window   --since "<YYYY-MM-DD HH:MM>" --until "<YYYY-MM-DD HH:MM>" --grep "<tag>" --min 20   # the task's share of everything spent in a time window
python3 -I $S total    --group "<part>=<id>,<id>" --group "<part>=<id>"   # what the task cost: tokens, Claude's time, the user's time, agents, skills
python3 -I .claude/skills/retro/scripts/spend.py --since "<YYYY-MM-DD HH:MM>" [--until ...]   # where the usage of all sessions went over a period: token kinds, context size, what started each turn
```

To "how can we spend fewer tokens" and to compare periods before and after a change in how you work - `spend.py`: run it for both periods and compare.

To "how much did the task cost" - `total`. Pick the sessions with `list` (as the tag, prefer the path of the task folder: a product name also stands in the rules every session loads and matches unrelated sessions), check borderline ones by their first message, split them by parts of the task with `--group`, and tell the user what was left out of the count and what Claude decided. The user's time is an estimate - call it that. Sessions that ran on another computer are not visible here: count that time by commits (`git log --author`).

`--min` cuts off sessions that only mentioned the tag (a session that mentions the tag a few times in passing is not about the task); remove an extra session with `--ids`. The script reads only local transcripts of the sessions opened in this project folder on this computer (`~/.claude/projects/<project path with / replaced by ->/`; another folder - the `RETRO_SESSIONS_DIR` variable). Cloud sessions - by their branches and the journal. The limit is visible only where Claude called `get_usage`.

Also read:
- the journal for the period: decisions, Claude's decisions, what was not done, pitfalls;
- the task's status and overview files, if there are any;
- `git log --oneline --since <date>` - what was committed;
- past retrospectives on the task and the project's pitfalls table, so as not to repeat them.

In the messages look for: re-asks and "I don't understand", corrections, dissatisfaction, questions about cost and limit, decisions the user made differently from what Claude proposed, and requests the user had to repeat.

## 3. Answer template

1. **Summary** - two or three sentences with numbers: what the subject is and where it stands now.
2. **What was done** - briefly, with commits.
3. **What was learned** - about the subject, the business, the people: facts with numbers, not the process.
4. **What worked** and should be kept.
5. **What did not work** - each with a fact: the user's quote verbatim and short, a usage number, a missed mistake. Separately - estimates against facts: what was promised in time and limit and what it actually took.
6. **What to do differently** - one item for every "did not work", concrete.
7. **Side learnings** - technology, techniques, tool pitfalls.
8. **What next with the subject, and ideas** - with effect and cost, marked "(proposal)".
9. **Open questions** - to the user, to other people, to the data; what waits for a decision. Questions that belong to another part of the project or to another session are only listed with the name of the session where they will be decided, and the retrospective session does not try to decide them: the user opened this session for this task's review and will not follow a detour.
10. **Rules, skills, agents** - numbered proposals: the file, what changes, and the case where the problem showed. A new skill or agent only for recurring work; if none is needed, say so and label it "Claude's conclusion", so that a later session does not read the line as a joint decision.

Rules of the review:
- no flattery, neither to the user nor to yourself; "worked" and "did not work" come with facts;
- call Claude's decision Claude's decision, and the user's decision in the user's words;
- do not invent causes: if you do not know why something happened, say so or move it to the questions;
- names of customers and clients and the texts of their answers stay out of the review;
- do not repeat what past retrospectives already say - link to them.

## 4. Writing it down

- The journal - a new entry on top: "# <date> (time) - <task>: retro", sections by the template; sources on the first line (which sessions, the script, which journals).
- An open question to the user or to another person that is decided in this project also goes into the "Next" part of the entry as an item "- [ ] To <name>: <the full question>": hooks and reviews of open items see only "- [ ]" lines, and a question written as a plain "- To <name>: ..." line is never picked up again.
- Pitfalls - lines in the project's pitfalls table, if there is one, in its format "what happened -> how to avoid it".
- Facts about Claude's time, the user's time, waiting and limit - a line in the project's time-norms file, if there is one: the work, Claude's time, the human's time, the limit, when. Norms lines are data and can be added without a separate "yes". Without them the next task is estimated by eye, and AI work tends to be estimated many times too high.
- Before showing it - a self-check of the entry, especially of the proposals:
  - search for "step [0-9]", "rule [0-9]", "item [0-9]", "ibid", "same as above", "see above" - replace them with names and full phrases: the reader does not remember numbers, and every item must read on its own;
  - one proposal is one change the user can accept or reject separately;
  - a proposal that changes an earlier choice (an agent's model, a threshold, a format, a name) first searches the journals for who made that choice and why, and names what it found; "the reason is not recorded anywhere" only after such a search. Otherwise a deliberate decision gets reverted by a proposal that did not know it existed;
  - before proposing a rule, search for it in the processes and skills. If it already exists and did not work, do not propose a repeat but answer why it did not work: where it lives, which moment it is tied to, whether the session read it (from its transcript);
  - a fact about an external service ("does not open from country X", "has no API") that a proposal rests on - check it against what the sessions actually did in the last day, not against an earlier conclusion;
  - usage numbers only from `sessions.py`: an ad-hoc count over transcript lines counts one model reply several times;
  - a proposal for a skill that serves many products (courses, podcasts, pages) checks whether the user's words were about one product or about all of them. One product's decision goes into that product's files, and into the skill only as a link.
- In the chat - the same review briefly, by section, with clickable links to the files. The proposals from "Rules, skills, agents" go into the message itself, a paragraph each in plain words: what changes, where it stands, an example on something the user knows, and why. If skill and agent edits were already applied (section "After the yes"), each such paragraph starts with "Applied" and says how much the skill's text grew. At the end - one question window: which applied edits to revert, which other proposals to apply, and the open questions to the user, up to four questions per window; put the text of each proposal into its option preview too (while the window is open, the user does not see the message above it). Why: proposals that stand only in the previews, with the message saying "below is a question about which to apply", come back as "I don't understand your proposals"; and questions asked as plain text next to a button question stay unanswered for days, because a scheduled check repeats only the button question. A scheduled check that did not find an answer asks the whole window again.
- In the chat refer to the user's messages by their substance and a short quote, not by time: the time next to a quote is for the journal, where it serves as a source; the user does not remember what was said at 02:11.
- If new technical concepts came up for the user, add a short "What's new" block.

## 5. After the "yes"

By default: apply the accepted proposals, mark them "applied" in the journal with a link to the entry and commit (with `scripts/git-commit-own.py` when other sessions share the folder). Rules and skills are not changed without a "yes".

If the user allows Claude to edit skills and agents by itself: apply those edits right after the review, before the chat message, commit and push them, give the size of each skill's text before and after, and revert by a commit whatever the user rejects. Project rules, the user's profile and anything that goes outside stay "only after a yes" in either mode.

A session that was started by another session usually cannot write into `.claude/`: the app's protection answers "This session only shares the folder", and detaching the session (`detach_session`) does not change that. Do not work around the protection - neither with a script through Bash nor through another path to the same skill files. Leave the skill and agent edits as text in the retrospective entry with an item "- [ ] Apply to the skill ..." for a session that can write there, tell the user "not applied", and give a ready command or a brief for a session the user opens themselves. A small installer script in the journal folder that applies all the edits at once is convenient for that.

Cost: 10-20 minutes; no browser is needed - the script reads the transcripts on disk.
