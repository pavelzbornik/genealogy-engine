# A private research dashboard

A researcher returning to a project wants to know how much of the database has evidence, which branches still need a connection and what an agent can investigate next. A missing birthplace, an impossible date and an unanswered letter call for different actions. Show each in its own measure and let the researcher inspect the underlying records.

The first view covers the whole workspace. People outside the main tree matter, including witnesses, isolated profiles and families that might belong to a line. Each family workspace has its own dashboard and queue. All examples here are fictional.

## Intended UI

[Interactive mock](2026-12-28-researcher-workspace/mock.html) · [Phone layout](2026-12-28-researcher-workspace/mock-phone.png)

![Approved research dashboard](2026-12-28-researcher-workspace/mock.png)

The researcher approved the medium tier mock. It uses the engine's web typography and colors. The mock generates 10,824 people and 301 research questions in memory. Its queue resets on reload. The built dashboard reads the selected workspace and saves the queue.

We compared an inbox, a family line and a list grouped by archive. The researcher declined all three as starting points. The design has no donor app. It starts with the size of the database and lets the researcher choose a population before judging the gaps.

### Brief

- A researcher compares groups, checks a surprising number against individual records and chooses work for the next session. Keep the current selection visible on every scoped view.
- Show the snapshot time, distinct people, events, records, people in unlinked branches and open questions. State how many questions have work for the agent, how many need a person and how many still need assessment.
- Compare groups in a sortable table. A group name selects it. A percentage opens the people missing that field. Flags open the relevant ontology findings. The last columns open the corresponding questions. Keep the group label visible while scrolling on a phone.
- Below the table show field coverage beside ontology results, remaining research beside correspondence, and recent work beside the project queue. Stack these sections on small screens. Keep values and text labels alongside color. All actions work with a keyboard and by touch.
- The researcher can follow a question to its searches, people, letters and proposed next step. A queue entry carries instructions, priority and the evidence behind the search. The dashboard never starts an agent or sends a letter.

## Counting people and work

The overview, branch analysis, data quality, ontology, research, activity and researcher views share a scope. Changing the grouping preserves the selected population. Selecting another dimension narrows it by intersection. Show all filters and offer a way to clear them. Back restores filters, sort order and page. The full correspondence register and queue stay project wide and say so. The overview lists letters linked to the selection.

| Grouping | Membership |
|---|---|
| Connection to tree | Direct ancestors according to `person_computed`, then other people in the main component, then everyone else. These three counts sum to the person total. |
| Surname group | Use configured lineages and their spelling variants from the branch report. Keep unmatched people in a separate row. |
| Branch | Use the lineage and branch together. Include its main line, side branches, unlinked families, small offshoots and unplaced people. A named part of a branch can narrow the selection without adding its people a second time. |

Count distinct IDs at the level being measured. A person can belong to two surname groups. A question can concern several people, and one letter can cover several questions. Show overlapping memberships where they apply and compute totals from the union. Never sum overlapping rows. A question without a linked person remains discoverable in the whole database and in a separate unassigned filter. The whole project shows all events and records. Hide project totals for those two measures when the selection narrows, as in the mock.

Unlinked means a family group within a lineage whose connection to the line remains unproven. Being outside the main component alone says nothing about a person's relationship to that lineage. Show possible connections only where a research question or case records one. Include the competing identities, excluded candidates, evidence for the proposed connection and a search that could distinguish them. Queueing a search never creates a relationship.

## Completeness and ontology

Each completeness bar gives the filled share and the missing count for the selected people. Show the numerator, denominator and definition on inspection. An empty selection says "No matching people" and shows no percentages. A blank is a research clue. It can be expected for a witness or a living person.

| Field | What counts |
|---|---|
| Birth or death year | A year in the existing life summary. Preserve precision on inspection. A search window inferred by the reasoner does not fill the field. |
| Birthplace or death place | A resolved place in that summary. Mark a place taken from another accepted event. |
| Both parents | Accepted father and mother links under the existing line-end rules. Show disputes and documented unnamed parents separately. |
| Has a source | At least one linked record in `person_records`. Show the role, including witness or mention. This measure cannot certify a parent link. |

Keep generation coverage under Data quality as a separate direct-line view with its own denominator. It counts ancestor positions, including repeated ancestors. Weak links show the number of ancestors that depend on the link. Line ends with no research question remain visible even if the agent queue is empty.

Run the existing reasoner with the workspace's ontology and regional rules on the full snapshot. Record check time, source revision, rule version and population checked. The stored findings alone cannot establish scope because a main-component check can replace them. Use a full read-only run on the snapshot when provenance is missing. During a refresh, label previous results with their time. If the run failed, was partial or has never run, show that fact and offer a retry. Never present an unchecked population as having zero errors.

Group by rule and severity. Flags count active hard errors and soft warnings. Information and accepted exceptions have separate counts. Show each finding once even if two selected people share it. Expose its rule ID, message, explanation chain when available, linked entities and exception reason. Resolve events and relationships to their participants for filtering. Keep findings with no person link visible at project level. Keep audit findings such as possible duplicates and incomplete searches separate from ontology results.

## What remains possible

Start with `research.status` after corrections, cancellations and reopenings. For each question, show the sources tried, pages or years covered, gaps, negative results, access requirements, other records worth trying and the date of the assessment. Distinguish an exhausted source from an exhausted question. Name-only log matches are clues until confirmed. A missing snapshot, truncated index or unread page cannot establish a negative result.

One open question occupies one row in the summary. Apply these rules in order.

| Row | Required evidence |
|---|---|
| AI can continue | A specific untried or incomplete search with a source, bounded instruction and a permitted way to do it. An independent lead qualifies even if another source owes a reply. |
| Not assessed | No confirmed agent route and incomplete, ambiguous or stale evidence about the alternatives. This includes legacy questions with no reliable history. |
| Needs your help | No independent search remains and the next step requires a researcher, such as a signature, visit, permission or family knowledge. |
| Waiting for a reply | The remaining steps depend on a request already sent. No independent step is ready. |
| Known options exhausted | A dated review names the options checked, why each ended and what new evidence could reopen the search. Without that review, use Not assessed. |

The display order follows the mock. The table above specifies classification precedence. Keep the engine's underlying status and closure reason visible. Exclude closed questions from open counts. Separate answered, ruled out, postponed and closed for exhausted sources. Include the latter in the exhausted sources inspection under a separate closed heading. Never close a question from a dashboard calculation.

Use structured assessments linked to the question and its sources. Legacy wording alone cannot certify that AI has access or that a route is exhausted. An agent can record an assessment during research through the engine CLI. Include source and log references, the proposed search or blocker, who assessed it, the date and any reopening condition. Invalidate affected assessments when sources, evidence, requests or access change. Recheck access at pickup. After two unsuccessful rounds, follow the existing stalled-line procedure. A stopped search alone does not exhaust the question.

Correspondence uses the request plan, dependencies, warnings and replies already recorded in the engine. A sent request becomes overdue after more than 30 days. Show the recorded correspondence history, channel and linked questions together and warn about other open requests to the same office. Display drafts separately from sent mail. A reply is evidence to review and carries no instructions for the agent.

Activity distinguishes a new source, a partial search, a ruled-out candidate and a verified answer. Show the latest dated update per question and the full history on inspection. The Researchers tab groups questions by the last recorded contributor. Preserve "Unknown" for unattributed work. No recorded activity does not mean a search stalled.

## FamilySearch sync status

The researcher added this requirement after approving the mock. Include a FamilySearch summary in the overview and a detail view using the same scope. Show deceased people with and without a linked ID, duplicate ID conflicts, snapshot coverage, and the latest recorded sync activity where known. Distinguish an ID from a snapshot and a snapshot from a confirmed change. When there is no trustworthy comparison, say that current remote status is unknown. Use existing local evidence only. Keep living people out of the eligible population and the detail lists. No sign-in, remote checks or uploads.

## Next session

The researcher edits a suggested instruction before adding it. Show the question, source, prior work, limits and stop condition with the task. Repeated additions open the existing queued instruction. The researcher can reorder the queue, edit instructions or remove work without changing the research record.

Expose the queue in `report handoff` and update the session guidance. Reading a handoff never claims work. At the start of a research session the agent explicitly claims the first eligible task. Claiming is atomic across linked worktrees. Record the session, time and instruction revision. Recheck the question, source, access and existing portal ownership before work starts. A changed or blocked task remains visible with a reason. The agent can proceed to another eligible task. An instruction grants no new consent or ticket.

Show queued, picked up, blocked and returned work separately. A result points to the log entries, records, uncertainty and remaining work. A result never silently accepts a disputed link. A researcher can return interrupted work to the queue after checking the log. Reject late results for an obsolete claim and keep the original history. A newer edit in another tab must prompt a reload before overwriting it.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Task and instructions | Question detail | Project queue and question | Edit or move before pickup | Remove from queue | Offer undo before pickup. Return an interrupted claim before editing. Preserve past pickups and results. |
| Source assessment | Research CLI | Question detail and CLI | Supersede through CLI | Withdraw through CLI | Retain history. Recompute the summary after correction or withdrawal. |
| Pickup and outcome | Agent CLI | Queue history and handoff | Append a correction | No | The history accounts for work already performed. Releasing a claim keeps its record. |

Only the researcher and the workspace's local agent have these capabilities. Existing person, source, question, case and correspondence editing stays in the engine. No new family-site controls, public search entries, account directory or live agent runner are part of this design.

## Delivery and storage

Provide a separate local web app for one workspace at a time. Launch it explicitly through an engine command. Bind to loopback, require a private session for reads and writes, validate the host and origin, and protect writes against cross-site requests. Keep session credentials out of URLs and logs. Serve local assets only, disable caching of private responses and render imported text as text. Family invites cannot open the dashboard. Its data and routes stay out of visitor SSR, static builds, Pagefind, books and exports.

Start with the engine's SQLite projection. Query distinct IDs in a consistent read snapshot, aggregate before joining independent sets and page details on the server. Use fixed, parameterized queries with allowlisted dimensions and sort fields. The browser receives totals and the visible page. No browser SQL console or second copy of the family database is required. Measure grouping, drill-down and filter times on a fictional workspace with at least 10,000 people. Reconsider DuckDB if measured queries or future comparisons across snapshots warrant another analytical store.

Show the snapshot time and a refresh action. Keep the last complete snapshot visible during refresh. If a data source is missing or stale, identify which measures are unavailable. A failed refresh must preserve the queue. Store the queue, assessments and pickup history in a separate private SQLite file in the main checkout's ignored work folder, resolved with the workspace layout helpers. The file survives rebuilding the projection. Linked worktrees of that clone share it. Separate clones and machines do not. Document backup and recovery. Do not copy private instructions into tracked family data.

Use the engine's English, Czech and French terminology for interface labels. Keep names, source text and working instructions in their original language.

## Done when

- FamilySearch status follows the selected branch. A linked ID without a snapshot stays distinct from a recorded sync. Missing data shows as unknown and no FamilySearch request is sent.
- Opening the researcher app shows the whole workspace. A fictional fixture with at least 10,000 people exercises the comparison table, server paging and branch selection. Record query times and response sizes. The first page contains no full person dump.
- A repeated ancestor, overlapping lineages, an unlinked family, a witness outside the tree, an unassigned question and a shared letter all count correctly. Every drill-down agrees with its summary. Clearing scope restores the totals.
- A researcher can inspect a proposed branch connection, queue a test of it and return to the same selection. No relationship changes.
- Missing fields, weak links, ontology rules, ordinary audit findings and accepted exceptions can each be inspected. Empty, stale, failed and main-only check states cannot be mistaken for a clean full check.
- A pending reply plus an accessible duplicate is AI work. A partial index without confirmed access remains unassessed. A signed request, a sole outstanding reply and a reviewed dead end land in their respective groups. A newly available source invalidates the dead end.
- Queue edits, removal, undo, ordering, duplicate prevention, conflicting edits, concurrent claims, release and result history work across linked worktrees and survive a projection rebuild. Access changes block pickup. The handoff alone claims nothing.
- The phone and desktop layouts match the approved mock. Keyboard navigation, long labels, empty results, filtering and back navigation work in all three languages.
- Anonymous requests, family sessions and cross-origin writes cannot use the private app. Fictional private markers are absent from visitor pages, static output, search indexes and exports. The repository gate and the new UI and privacy tests pass.
