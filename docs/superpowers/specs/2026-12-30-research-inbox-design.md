# Correspondence, research orders and tasks by branch

Milltown Archives offers to search a register for €48. Before accepting, the researcher wants to check the address, see which questions the scans could answer and find the earlier exchange about the shelf mark. Later, the researcher wants to review all work on that household, including a possible sibling in another town.

This design extends the [private research desk](2026-12-29-research-focus-design.md). The overview stays the starting point. The whole database remains the default, including people outside the root family. Existing assessments, agent pickup, quality checks, FamilySearch status and family-page visibility rules still apply.

## Intended UI

The researcher approved the [interactive mockup](2026-12-30-research-inbox/mock.html) on 30 December 2026. Its data is fictional. The [layout comparison](2026-12-30-research-inbox/prior-art.html) records the alternatives and their sources. This is a medium-tier Impeccable design within the existing desk.

### Brief

Keep the next conversation visible while reading a reply. Give the researcher one place to compare commissions, including those still being planned. Group tasks by household so the researcher can see who benefits, how the people connect to the root and what work is possible. Keep the researcher's priority independent of that distance.

| Choice | Interaction retained | Alternative set aside |
|---|---|---|
| A. Inbox with reading pane | Gmail's conversation history and Superlist's labels. Person labels open private profiles. The order label opens the commission. | Grouping the inbox by response or opening every thread on a separate page |
| A. Order register | A selectable list and an editable form, informed by Amie. One order brings together its questions and conversations. | Starting with stages or repeating an order under each question |
| B. Tasks by branch | Expand details under the selected row, following the disclosure pattern in Eimi. Keep nearby tasks visible. | A flat list or grouping first by relationship |

Use the desk's existing navigation, with Inbox in place of Correspondence, Orders next to it and Tasks by branch available from Worklist. Keep a direct route to the agent queue. The mock isolates the three affected views. On phones, a thread or order replaces its list and Back restores it. A task expands in place at every width.

Support English, Czech and French. Keep status text alongside color. Use buttons with expansion state, keyboard navigation, visible focus and reduced motion. Back restores the originating scope, search, filters, sorting, page, expanded branches, selected row, scroll and focus across nested profiles, orders and questions. If a change moves the row out of view, explain why and focus the nearest remaining result.

### Inbox

![Reading a quote alongside the inbox](2026-12-30-research-inbox/mock.png)

[Phone inbox](2026-12-30-research-inbox/mock-phone.png)

Use one thread per existing research request ID. Never merge by surname, recipient or subject. Read the corrected event history from the [request tracker](../../../engine/core/research.py). Show the recipient, subject, channel, latest dated activity, preview, status and linked people and order. The reading pane opens the newest entry and collapses earlier ones. Distinguish outgoing and incoming entries when the tracker records direction. Show a recorded summary as a summary. If text is missing, show the event and date without inventing a message.

Search across request IDs, subjects, providers, recorded text, person names and order references. Apply filters before paging and count distinct requests. Open Inbox project-wide by default. Follow a scoped overview count into the same set of requests the count used. Keep a way back to all mail, including unlinked threads.

| Tracker state | Inbox treatment |
|---|---|
| Ready to send or blocked | Show the draft or planned request, named dependencies and duplicate-source warnings. |
| Sent | Show Waiting and the follow-up date 30 days after sending. Switch to Overdue only after that date while unanswered. |
| Replied | Group replies under Reply needed for review. Show the recorded next step so the researcher can decide whether to write back. |
| Closed | Show Filed with the actual outcome, including refusals and requests that ended without a reply. |
| Unknown legacy status | Show Needs review and preserve the original value. |

Keep the tracker filters available, including statuses outside the mock's quick filters. Show recorded next steps and linked questions even without an assessment. A reply can concern only one question on a shared request. Keep the full thread accessible from each linked question without marking the others answered.

Edit people searches private profiles by name or ID, with dates and branch to distinguish namesakes. Store explicit labels separately from people reached through linked questions. Identify the source of each link. Removing a label leaves the question's participants and evidence intact. Show a thread once on each relevant private profile.

### Order register

![Order R-104 has two questions and two threads](2026-12-30-research-inbox/orders-1280.png)

[Phone order](2026-12-30-research-inbox/orders-390.png)

An order is a commission or archive request the researcher wants to manage. Start in Orders, on a question or in an unassigned thread. Prefill the originating context for review. A brief is enough to save a plan. Allow an undecided provider, several questions and no correspondence. Give each order a stable, project-local reference that survives edits and removal of other orders.

Show the brief, provider, quote and currency, due date, stage, people from linked questions, threads and results. Default the quote to euros as in the mock, with an editable currency. Store exact amounts. An absent quote differs from zero. The order deadline belongs to the commission. A thread can be overdue while the order is still within its deadline.

The researcher selects Planned, Quote received, In progress or Complete. Active covers the first three stages. Archive preserves the stage and Restore reinstates it. Search by reference, brief, provider or linked question. Keep completed and archived orders accessible. A result records what the provider returned. Completing an order never resolves a question, changes a family fact or treats a negative search as proof of exhaustion.

One question can have multiple orders. One order can collect multiple threads. A thread belongs to at most one order at a time. Show the previous reference before moving it. Link, move and unlink from either side. Preserve the thread's people, original question links, events and dates. Linking an order never rewrites a request or its dependencies. Show missing references explicitly if another worktree lacks the corresponding item.

### Tasks by branch

![Branch groups with priority and distance to the root](2026-12-30-research-inbox/branches-1280.png)

[Phone groups](2026-12-30-research-inbox/branches-390.png) · [Expanded task](2026-12-30-research-inbox/tasks-1280.png) · [Phone path](2026-12-30-research-inbox/tasks-390.png)

Each task represents an existing open research question. Use its recorded next step as the action when available. Otherwise show the question and indicate that the next step is missing. Include manual, waiting, unassessed and blocked work. Retain the full question history in Worklist. Opening an eligible task offers the existing separate action to add it to the agent queue.

Use the same branch IDs and memberships as the desk's branch report. Show each question once per matching branch, even when several participants match. Count distinct questions in the overall total and explain that groups can overlap. Keep named subgroups available through the branch filter. Keep people without a branch and questions without a person visible in separate groups. A surname alone never assigns membership.

Branch headers show the matching task count and the number marked High. Expand or collapse one household or all. Filter by direct line, other relatives or unlinked people. Within a branch, sort by manual priority by default. The optional Closest first sort puts known distances first. Break ties with the existing Worklist order and stable ID. Neither sorting nor changing priority reorders the queue. Show the same branch and relationship context on queued tasks while preserving their pickup order.

For several participants, name the closest person in the current group, show how many others are involved and offer each person's path in the detail. Show a possible connection separately even when another participant has a documented path. Every appearance of a shared question uses the same priority, assessment and queue membership.

### What a link means

Use the project's configured root person. A documented link is an accepted parent-child or couple relationship with a supporting record the private desk can show. Traverse in either direction and count each step once. Use the shortest documented path, with stable person and relationship IDs to break ties. The root has zero links. Mark paths through a couple explicitly. Use a kinship term only when the recorded roles and path justify it. Otherwise describe the steps.

Expand Records behind this path to see each step and its cited records with available confidence. Open a person or inspect a record without losing the task. For example, start at Mara, go to her mother Ruth, then Ruth's mother Ada, then Ada's father Elias and finally his son Leon. Those four links explain why the task lists Leon as Mara's great-uncle.

If a family path exists only through uncited accepted relationships, identify the citation gap and leave documented distance blank. Disputed or rejected links, witnesses, surname matches and other candidate connections never supply distance. Show a possible connection only with a recorded lead. Otherwise distinguish no known path, absent root, missing participant and unavailable data. Never substitute zero or a relevance score.

## Lifecycle

Only researchers with access to the private desk can change these records. Family visitors have no access. Keep the tracker responsible for request creation, correspondence corrections and closure.

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Order | New order or Plan order | Register and linked detail | Edit order, including results and stage | Archive, then remove an order with no linked threads | Restore archived orders. Explain which threads block removal. Removing an order drops its question associations only. Offer Undo. |
| Order and question link | Select questions in the form | Order and question | Change the selection | Deselect and save | Preserve both records and any request history. |
| Order and thread link | Link on either side or plan from a thread | Inbox and order | Move to a different order | Unlink on either side | Offer Undo. Keep archived links visible and restore an order before adding threads. |
| Person label | Edit people on a thread | Thread and profile | Change selected people | Deselect and save | Offer Undo. Correct inherited associations through their source. |
| Question priority | Choose a priority on a task | All appearances of the question | Change the selection | Choose Unset | Reuse the existing priority history. Keep assessment and pickup independent. |

## Storage, privacy and scale

Use the existing private SQLite store alongside the queue in the main checkout's work directory. Linked worktrees of one clone share desk records. Different projects and independent clones stay separate. Add tables for orders, question associations, unique thread assignments, person labels and reversible changes. Add them on first use without resetting the queue or its history. Start empty. Existing requests immediately populate Inbox without automatic orders or a data rewrite.

Use the existing private session and write checks. Validate referenced IDs against the current workspace, fields and expected revision before committing a change in one transaction. Keep a separate revision for order and label changes so they cannot invalidate an agent claim. Undo only the last applicable change and reject stale reversals. Preserve the user's draft on a conflict. Distinguish a failed save from a saved change whose refresh failed. Keep the last good view marked stale and offer a retry without repeating the write.

Keep the synchronized genealogy database read-only during desk edits. Build branch membership and root distance indexes once per snapshot. Use a breadth-first traversal from the root with predecessor links and fetch citations for the selected path on demand. Apply the private desk's visibility rules, including for a living root. The separate Connections report excludes living people. Do not change its filters. Page threads, branch groups, tasks and long histories on the server. Return details only on selection.

Keep text, amounts, identifiers and searches out of URLs, logs, public pages, exports and search indexes. Render correspondence as untrusted text. No action sends mail, contacts a provider, accepts a quote, places a paid order, grants access or starts an agent. The existing family-page link remains subject to visibility checks.

## Done when

- Corrected, cancelled, shared, blocked and unlinked requests reconcile with overview counts and filters. A sent request is waiting on day 30 and overdue on day 31. A reply ends that wait. Missing message text remains visibly missing.
- A researcher can plan an order for two questions before choosing a provider, edit all fields, link two threads, move one, undo, record results, archive, restore and remove an eligible order. Reload and a second linked worktree show the same state. A separate clone sees none of it. Concurrent edits preserve the losing draft.
- Opening an overdue thread, its order, a question and a private profile and then going back restores the original result. Returning from a task's correspondence restores collapsed households. Keyboard and phone tests cover the same paths in all three languages.
- Tests cover the root, direct and collateral relatives, marriage, multiple paths, missing citations, disputed links, a shared witness, overlapping branches, multiple participants and missing IDs. Leon has four documented links. Jules has no distance. A high-priority unlinked task stays visible without changing agent pickup.
- Run `node --test engine/web/scripts/desk.mjs` with at least 10,000 fictional profiles. Record startup time, request times and response sizes for the filtered inbox, order detail, branch list and expanded path. Verify bounded pages and no per-row graph traversal.
- The repository gate, browser and privacy tests pass. Checks confirm that existing assessments, queue claims and family data survive the upgrade. Verify both private projects read-only after rollout without sending correspondence or placing orders.
