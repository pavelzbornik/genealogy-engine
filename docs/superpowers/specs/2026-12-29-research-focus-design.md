# Research status and private person profiles

A returning researcher needs to know where a search can continue, what depends on an archive and which conclusions need another look. Today a project can have dozens of recorded next steps and no assessed questions. The desk then looks idle. A warning can name a person without offering a way to inspect their evidence.

This design extends the [private research dashboard](2026-12-28-researcher-workspace-design.md). It changes the starting screen, adds a private profile and lets a researcher record an assessment in the browser. The existing rules for scope, evidence, privacy and agent pickup still apply.

## Intended UI

The researcher approved the medium tier Impeccable mock. The new profile uses the desk's existing typography, colors and controls. The examples below are fictional. The mock shows selected rows and keeps changes in memory until reload.

[Interactive mock](2026-12-29-research-focus/mock.html) · [Phone overview](2026-12-29-research-focus/mock-phone.png) · [Phone profile](2026-12-29-research-focus/profile-phone.png)

![Whole database with recorded next steps and overdue archive requests](2026-12-29-research-focus/mock.png)

![Private profile with the disputed relationship, sources, relatives and assessment](2026-12-29-research-focus/profile.png)

### Brief

- Start with the whole database. Show the scale of the research, how many questions have a recorded next step and where the evidence runs out. Include people outside the main tree.
- Put actual questions beneath the summary. A researcher can open a person directly or switch to Worklist to review several cases without leaving the list. Branches compares coverage across family groups.
- Open the selected finding first on the private profile. Keep the relevant facts, source references, other issues and related people within reach. Back returns to the exact result.
- Let the researcher decide what an agent can do. Saving a decision, setting a priority and assigning a task are separate choices.
- Keep the first result visible on a typical phone. Collapse secondary navigation under More, give the selected person the full width and keep the active filter visible. Use text alongside color. Support keyboard navigation and the desk's English, Czech and French labels.

## What the overview counts

Show the snapshot time, distinct people, events, records and people in unlinked groups. Keep the existing scope controls for connection, surname group and branch. Show the selected population against the project total. Hide project-wide event and record totals in a narrower selection. Count each person, question and letter once within the selection even when several links match.

| Measure | Meaning and destination |
|---|---|
| Next steps | Open questions with a nonblank recorded next step after corrections and reopenings. Open the matching list with the step, question, people, progress and priority. Show source-specific steps in the evidence. |
| No plan | The remaining open questions. Show the question and any available evidence. A blank step tells us nothing about whether more records exist. |
| Archive follow-ups | Count distinct requests by their recorded status. Overdue is a subset of sent requests. Show the recipient, sent date, due date, reply and next action when known. |
| Overdue questions | Count distinct open questions linked to at least one overdue request. One letter can cover several questions. Keep unlinked requests in Archives. |
| Conflicts | Open questions linked to conflicting evidence. This filter can overlap both next-step groups. Keep separate totals for rule findings and distinct affected people. |
| Assessment | Show current decisions, questions awaiting review and any blocked or stale decisions. Each count opens its matching questions. An empty agent queue says nothing about the remaining options. |

Show recorded progress even without an assessment. A sent request can coexist with an accessible second source. Keep a recorded wait visible without inferring that all work must stop. Show unanswered, answered, closed and reviewed exhausted questions separately. Never interpret a missing source, a failed search or a zero count as proof that no search remains.

Use the researcher's priority when set. Break ties by overdue date, then recent activity and a stable ID. Leave priority unset until the researcher chooses it. Do not bias the whole database toward direct ancestors. Keep questions without a person visible under Unassigned. They open question detail directly.

The overview shows correspondence linked to the selection. The full archive register and agent queue stay project wide and say so. Keep access to researchers, identity cases, search history and closed questions through Worklist and Activity. Empty sections explain what is missing in one line.

## From a finding to a person

Open a private profile from people search, questions, correspondence, activity, branch results, completeness gaps, weak links, line ends, audit and ontology findings, and FamilySearch rows. Search by name, ID or place. Show years, place and branch to distinguish namesakes. Use explicit links to identify the people involved in an event, relationship or question. Offer each participant when there are several. Keep unresolved findings inspectable without guessing a person from a name.

For example, opening Ada Vale from Overdue shows the request for her baptism entry. Her marriage record calls Elias her father, while a household register calls her his niece. The profile keeps the relationship uncertain. The researcher can inspect both records, open Elias and return to Ada, then return to the same overdue row.

Show the originating finding, dates with their recorded precision, places, family links and confidence, evidence, other checks, related questions and archive history. Explain which facts triggered a rule. Keep technical fields behind a disclosure. Page long histories. A person with no active question still has a useful profile. Offer assessment only on a specific open question.

Worklist keeps the selected question next to its detail on wide screens. On a phone, use a compact selector and one detail view. Preserve scope, filters, search text, sort, page, selected person, scroll and keyboard focus through nested navigation. If a change removes the original row, explain why and focus the nearest remaining result. Avoid a tab stop for every table cell.

The family page opens separately when the workspace has a configured family-site address and the site's visibility policy allows that person. Use the existing profile route, including project prefixes, slugs and legacy IDs. Hide the link with an explanation if the destination or visibility is uncertain. Send no research context, private query parameters or referrer to the family site. The preview simulates this destination. Private findings stay in the desk.

## Assessment and priority

Use the existing assessment history and source checks. Display the proposed source, previous searches and any access restriction before saving. Keep the researcher's decision visible if the source later becomes unavailable. Exclude stale and blocked work from eligible tasks and explain what must change.

| Decision | Required evidence |
|---|---|
| Unassessed | A researcher can set priority alone. Withdrawing an existing decision records the reason and keeps priority. |
| AI can continue | Choose a linked source and give instructions. Offer Add to agent queue only while the evidence is current and the existing access checks allow that search. |
| Manual work | Identify the source and explain what needs a person. |
| Waiting for reply | Link a sent request and record the reason. Keep alternative sources visible. |
| Options exhausted | Cite the searches, explain why the known routes ended and state what would reopen the question. Reject incomplete evidence and outstanding requests. |

Save changes in the private SQLite store shared by worktrees of one clone. Keep priority independent of the assessment and task revision. A priority-only edit must leave a valid queued task intact. Bind an assessment to the evidence the researcher viewed. The server verifies the current evidence and queue revision before writing. A concurrent change prompts a refresh and preserves the draft for review. A failed save must leave both fields unchanged.

Adding a task is explicit. Confirm it in place with Undo. Replacing or withdrawing an assessment makes affected queued work require review. Keep the existing pickup, release and result history, including who claimed a task and when. Recheck access at pickup. No browser action starts an agent, sends correspondence, grants archive access or changes the family tree.

## Lifecycle

Only authenticated researchers can make these changes in the desk. Family visitors have no access. The existing CLI remains available.

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Question assessment | Profile, question or Worklist | Question and history | Save a replacement with revised fields | Withdraw with a reason | Keep earlier decisions and flag dependent tasks for review. |
| Question priority | Choose High, Normal or Low on the question | Overview, Worklist and profile | Change the selection | Choose Unset | Keep the question, assessment and queue order. |
| Agent task | Add an eligible question | Queue, question and pickup history | Edit instructions and reorder pending work | Remove a pending task and offer Undo | Prevent duplicates. Keep claimed tasks under the existing release and result rules. |

Profiles, links, source facts, findings and archive records are read-only here. Corrections continue through the existing research tools.

## Reliability and scale

- Retain the current SQLite snapshot and server paging. Index records by person and question once per snapshot. Return summaries and visible rows, then fetch the selected detail on demand. Keep private IDs and search text out of browser URLs. Preserve the private session and existing login and logout flow.
- Compare branches by population, open questions, next steps, field coverage and findings. Keep denominators visible. Empty selections have no percentage. Show possible connections only where the evidence records one.
- Preserve valid ontology findings when a regional rule set is absent. Name missing rules and label the result partial. A failed run or malformed output leaves counts unavailable. Keep accepted exceptions, ordinary audit findings and rule warnings distinct.
- Compare work dates chronologically across supported local and ISO formats. Preserve original precision and keep unknown dates separate. Use the same ordering for Activity, researcher summaries and latest updates.
- Show FamilySearch coverage for deceased people in scope. Separate missing and duplicate IDs, linked profiles with missing snapshots and complete local coverage. Show the last recorded project sync when known. Missing or unreadable snapshots mean unknown coverage. Never infer current remote state or contact FamilySearch.
- Keep the last good snapshot on refresh failure and mark it stale. Explain errors next to the affected action. Offer to reopen an expired session without replaying writes. Preserve the existing separation between the desk, family pages, search indexes and exports.

## Done when

- A fixture with no assessments still shows recorded next steps, missing plans, waiting requests and overdue work. The next-step and no-plan counts sum to all open questions. Shared letters, overlapping branches and unassigned questions reconcile with their lists.
- A researcher can follow a warning through Ada to Elias and return to the original filtered row. People search distinguishes namesakes. A missing person link leaves the evidence visible. Restricted or unconfigured family pages have no outgoing link.
- A priority-only save, assessment, edit, withdrawal and explicit queue addition survive reload across linked worktrees. Tests cover stale evidence, concurrent saves, blocked access, duplicate tasks, undo and pickup. No assessment alone creates a task.
- Valid partial checks retain their findings. Failed checks show unavailable counts. Mixed date formats sort correctly. Missing FamilySearch snapshots show unknown coverage. The tests make no remote archive requests.
- Desktop and phone browser tests cover the approved paths, branch selection, empty results, long histories, keyboard focus, session recovery and all three interface languages. At 390 by 844 pixels the first overview result is visible without scrolling.
- Run `node --test engine/web/scripts/desk.mjs` with at least 10,000 fictional profiles. Record startup time, request times and response sizes for overview, branch filtering, people search, a private profile and FamilySearch. Retain the existing size checks on paged responses.
- The repository gate, browser tests and privacy checks pass. No private research appears on the family site or in exported content. Check both configured workspaces read-only after rollout.
