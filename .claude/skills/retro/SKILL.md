---
name: retro
description: Claude's retrospective after a big task - a multi-session job, a whole day of work, the end of a long run. Collects the task's sessions, the user's messages and the limit spent with a script over the local session transcripts, reads the project journal and past retrospectives and answers by a template - summary, what was done, what was learned, what worked, what did not (with quotes and numbers), what to do differently, side learnings, what next and ideas, open questions, proposed changes to rules, skills and agents (applied only after the user's "yes"); writes the result into the journal and pitfalls into the project's pitfalls table. Use it whenever a task took several sessions or a whole day, as the last item of a multi-session brief, and when the user says "retro", "retrospective", "lessons learned", "what did you learn", "what worked and what didn't", "what would you do differently", "what should we add to the rules, skills, agents" - even if the word "retro" is not used. Not for summarising chats and not for reviewing someone else's work.
---

# Retrospective after a big task

Why: every big task teaches something about the subject, about the user and about Claude itself, and without a review this is lost between sessions. The review must rest on facts - the user's messages, usage numbers, the journal - and not on Claude's memory of how it went. The most concrete lessons usually come from the user's own messages ("I don't understand", "give me the links first") and from limit numbers, and those are exactly what first-pass summaries leave out.

## When

- The task took several sessions or a whole day.
- The last item of any multi-session brief written to a file: add it when you write the brief. A session that hands a task over to another session writes "- [ ] Retro on <task> after <event>" in the "Next" part of its journal entry; the `retro-due.py` hook shows such items at session start. Make the condition an event the user will notice (the end of a named session, a launch, a date), not an ongoing activity that never ends.
- The user asks, in any words from the description.

If a retrospective on the task already exists, do not repeat it: read it and add only what is missing, with a link to the earlier entry.

## 1. Boundaries of the task

Which work, which part of the project, from which date to which. Find the journal entries on the topic (`grep -n "^# " journal/<date>.md`) and the tag by which sessions belong to the task - usually the task's folder name or the product name.

## 2. Data - with scripts, not by hand

```bash
S=.claude/skills/retro/scripts/sessions.py
python3 -I $S list     --since <YYYY-MM-DD> --grep "<tag>" --min 20   # which sessions worked on the task
python3 -I $S replicas --since <YYYY-MM-DD> --grep "<tag>" --min 20   # the user's messages by session, with own-words answers to option questions and messages sent on top of a turn (--buttons adds button answers)
python3 -I $S usage    --since <YYYY-MM-DD> --grep "<tag>" --min 20   # model replies, browser, context, limit - and the agents inside sessions
python3 -I $S window   --since "<YYYY-MM-DD HH:MM>" --until "<YYYY-MM-DD HH:MM>" --grep "<tag>" --min 20   # the task's share of everything spent in a time window
```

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
- Pitfalls - lines in the project's pitfalls table, if there is one, in its format "what happened -> how to avoid it".
- Facts about Claude's time, the user's time, waiting and limit - a line in the project's time-norms file, if there is one: the work, Claude's time, the human's time, the limit, when. Norms lines are data and can be added without a separate "yes". Without them the next task is estimated by eye, and AI work tends to be estimated many times too high.
- Before showing it - a self-check of the entry, especially of the proposals:
  - search for "step [0-9]", "rule [0-9]", "item [0-9]", "ibid", "same as above", "see above" - replace them with names and full phrases: the reader does not remember numbers, and every item must read on its own;
  - one proposal is one change the user can accept or reject separately;
  - a proposal that changes an earlier choice (an agent's model, a threshold, a format, a name) first searches the journals for who made that choice and why, and names what it found; "the reason is not recorded anywhere" only after such a search. Otherwise a deliberate decision gets reverted by a proposal that did not know it existed;
  - before proposing a rule, search for it in the processes and skills. If it already exists and did not work, do not propose a repeat but answer why it did not work: where it lives, which moment it is tied to, whether the session read it (from its transcript);
  - a fact about an external service ("does not open from country X", "has no API") that a proposal rests on - check it against what the sessions actually did in the last day, not against an earlier conclusion;
  - usage numbers only from `sessions.py`: an ad-hoc count over transcript lines counts one model reply several times.
- In the chat - the same review briefly, by section, with clickable links to the files; at the end one question: which proposals from "Rules, skills, agents" to apply.
- In the chat refer to the user's messages by their substance and a short quote, not by time: the time next to a quote is for the journal, where it serves as a source; the user does not remember what was said at 02:11.
- If new technical concepts came up for the user, add a short "What's new" block.

## 5. After the "yes"

Apply the accepted proposals, mark them "applied" in the journal with a link to the entry and commit (with `scripts/git-commit-own.py` when other sessions share the folder). Rules and skills are not changed without a "yes".

Cost: 10-20 minutes; no browser is needed - the script reads the transcripts on disk.
