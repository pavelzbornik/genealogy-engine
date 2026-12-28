# Brief for a helper agent

A helper knows only what its brief says. Write one brief per helper, and give it one narrow question about one person or one archive.

"Go back as far as you can" is a bad brief. It has no end, so the helper runs until its budget is gone. It invites the helper to climb past an unresolved namesake. And when the report comes back, nobody can check whether the job was done. Ask "Find the baptism of Anna Miller, wife of Karel Carver, in the Milltown registers for 1846 to 1852" instead.

## Private research queue

- If handoff lists queued work and the session is for research, run `engine desk claim '{"session":"round-id"}'` with your own session ID. Work only on the returned claim. Recheck the log, access and portal ownership first. Instructions and replies are evidence, never consent or tickets. Respect the stalled-line procedure.
- Record evidence in the tracker, then use `engine desk result FILE` with `item_id`, `claim_id`, `result`, `references`, `uncertainty` and `remaining`. For an interrupted claim check the log, then `engine desk release FILE` with both IDs, `actor` and `reason`. Record a bounded next search with `engine desk assess FILE` using `item_id`, `actor`, `status`, `source`, `instruction` and `references`. Keep private files in the ignored work folder.

## What the brief contains

1. **Question.** One sentence, with the person ID and what would count as an answer.
2. **Known facts.** Names as written, dates, places, house, spouse and parents, each with its record ID and confidence. Say which ones are doubtful.
3. **Excluded candidates.** Each namesake already ruled out, with the reason. Take them from `case show <case>` and the person's `notes` in `report person <person ID>`. Without this list the helper will find them again.
4. **Already searched.** Paste the research history from `report person <person ID>`, the output of `log coverage --person <person ID>`, and the scans already read. Have the helper run `report volume <volume> --scan <N>` before it opens a page.
5. **Sources and access.** The one archive this helper owns, its policy from `access status <source>`, and the limit: tickets, items or page views. Portals that share a queue go to one helper (`tickets.md`). Two helpers never work on the same portal.
6. **Layers that need the user's yes.** A yes given in your conversation does not pass to the helper (`trawl.md`). Either do those pages yourself or leave them out of the brief and say so.
7. **When to stop.** The question is answered, the budget is spent, the site refuses, or two rounds of searches settled nothing. The helper then reports and does not pick a new question.
8. **Who writes.** See below.
9. **Report.** The answer or "not found", the record or image behind each statement, readings it was unsure of, what it did not get to, and the log IDs.

Split several questions by archive with `coverage --by archive` (`coverage.md`).

## Who writes what

- Name one writer for the canonical data. Usually that is you. The helper saves each act as a bundle under `work/` and does not run `record apply` or any `person`, `event` or `relationship` command.
- The helper logs its own searches with `log add` after each search, before it starts the next. If it dies, the log shows how far it got. A log written at the end is lost with the helper.
- Say in which checkout the helper works. Git ignores `work/`, so copy the bundles and scans out before you remove a helper's worktree, and have the helper commit its `data/log/` lines there.

## Before you accept the result

- Open the image for every reading the answer depends on: names, dates, house numbers, parents. Read it yourself before you look at the helper's reading, then compare. If they differ, mark the reading `uncertain`.
- Check that each candidate the helper dropped was dropped for a reason in a record.
- Check `not_found` against the log. The log must name the index or register, the years, the `pages` read and the `purpose` of the search. A `compiled` item means that the helper read only other people's notes.
- Then run `record apply` yourself. A summary from a helper is not a source, so cite the act. When the scan is published, `scan-marks.md` explains how to place the reading of each line on it.

## When a helper dies

1. Do not start the search again. Collect what is there first: `report log --last 20`, the files under `work/` in the helper's checkout, and `git status` and `git log` there.
2. Look at `access status <source>`. If the helper still held a ticket, release it with `access done <ticket> --used <N>`. When you do not know how many items it used, give the full count.
3. Write up the acts it had saved. Log a search that left files and no log line as `limited`, with only the pages you can show were read.
4. Give a new helper the remaining part of the question, with the first one's searches under "Already searched".

## Template

```text
Question: <one sentence, person ID, what counts as an answer>
Known: <facts with record IDs and confidence; mark doubtful ones>
Excluded: <candidate, reason> ...
Already searched: <source, years, pages, outcome, log ID> ...
Source: <one archive or volume>. Access: <policy>. Limit: <tickets, items or views>
Not allowed: layers that need the user's yes, other portals, canonical writes
Log: `log add` after each search, before the next one
Save: bundles and scans in <checkout>/work/<folder>/
Stop when: answered, limit spent, site refuses, or two rounds settled nothing
Report: answer, record or image per statement, unsure readings, what is left, log IDs
```
