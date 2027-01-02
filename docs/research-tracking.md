# Research tracking, search logs, and disambiguation cases

This guide covers session handoffs, weak parent links, line ends, outbound requests, research items and sources, visitor privacy testing, the coverage worklist, search logs and their corrections, and homonymous-couple cases.

## Follow connections in local records

When a line stalls, look for a witness or godparent who appears with another family. Use exact IDs from the workspace. These fictional examples start with Ada Fern. One of her godparents also appears as Bram Pool's mother. Check the original acts and the search log before proposing a relationship.

```bash
genealogy-engine connections person ada --json
genealogy-engine connections record fern_42
genealogy-engine connections witness iris
genealogy-engine connections between ada bram
genealogy-engine report record brook_17 --connections
genealogy-engine connections house east --from-year 1870 --to-year 1890
genealogy-engine connections place fern --to-year 1885
genealogy-engine connections organization guild --from-year 1880
genealogy-engine connections branch first away
genealogy-engine connections scan --limit 5
```

Start with a branch or scan when you have no candidate. Families follow accepted parent and couple links. Discovery ranks pairs by the number of people connecting them. Ties share a count. A witness who appears with more than three families goes on a separate list. Repeat discovery with `--frequent-only` to page through it or `--expand iris` to include one witness. Repeat `--expand` for several. Direct comparisons include everyone eligible. An existing family path gives `already_connected`.

The record query follows each participant to other acts. The witness query groups appearances by the subjects' families. House, place and organization group observations by the participants' families. A visit implies neither residence nor membership. Year bounds include overlapping intervals and omit undated events with a count. An unbounded search puts undated events last.

Use `--limit` (default 20, maximum 100) and the returned `next_offset` as `--offset`. Groups preview the first five appearances by date. They may all concern one family. In JSON, `via` lists connecting people on this page and `connections` counts them across the group. Repeat the same query and filters with `--evidence GROUP` to page through the rest. Use `--expand` only for witnesses on this search's frequent list. Start again after a correction.

The CLI refreshes the projection unless you pass `--no-sync`. In Python, call `engine.core.connections.query(con, "between", ["ada", "bram"], limit=5)` on a synchronized engine connection. The result matches CLI JSON. Invalid queries raise `ValueError`.

Add `--connections` to `report person`, `report record`, `report branches`, `report handoff` or `report backlog` for suggested commands. In JSON, `next_queries` holds argument lists. Review each command before running it. The reports retain their own privacy rules. Connections excludes living and restricted people even when the website shows living people. Undated people can be misclassified. Keep the output private.

Copy a suggested note into the usual research workflow only after checking its citations. Separate uncited tree links from what an act says. A second citation may point to a copy. Connections never changes the tree, creates tasks or contacts anyone.

### Check missing parents and namesakes

Start with a person whose parents are unknown. A child's baptism may say who the child's father was and also name his parents. Check which adult the clause describes before following names into another generation.

```bash
genealogy-engine connections gaps --json
genealogy-engine connections gaps --person bram --json
genealogy-engine connections gaps --record fern_42 --json
genealogy-engine connections explain ada bram --json
genealogy-engine connections compare bram --candidate leon_a --candidate leon_b --role father --json
```

`gaps` lists explicit birth and baptism participants, then checks parent clauses in those acts and in marriages, deaths and burials. Give one filter or neither. Look at both the event kind and the citing record kind. An agent may have dated a birth from a marriage. Check straightforward omissions first, then conflicting links and ambiguous names. A linked parent or other documented children can raise a finding within its group. The number of people a link might connect breaks ties.

The reader recognizes a limited set of Czech, French, Italian, German, Latin and English phrases. It looks for a participant's full name immediately before the phrase. It can miss inflected names and intervening words. Check `gaps --record` for pointers with no clear speaker, including widow clauses, French `mariée avec` and Czech baptisms where mother and child share a given name.

`gaps` checks each name against accepted links before suggesting namesakes. Two mentions need two distinct links. In French, a given name alone can account for a linked parent. It never supplies a candidate ID. The reader recognizes `d'` and `d’`, status words such as `feu`, `défunte` and `vivant`, and the birth surname after `née`. In Czech, it recognizes some case endings, given-name variants and the maiden-name markers `rozené` and `roz.`. It skips familiar titles and occupations such as `zemřelého sedláka` before a name and ignores an occupation alone.

With both parents linked, `uncertain_reading` asks you to check an incomplete name, a possible spelling variant or a surname missing from the profile. For example, check Ella Fenn against Ella Fern. The reader compares surname prefixes and spelling similarity only when the given names agree. It never uses similarity to select a profile.

When the surname agrees, a French given-name variant such as Madeleine for Magdeleine or part of a hyphenated name such as Baptiste for Jean-Baptiste also calls for a reading check. The reader flags Marie and Marianna, or Franka and Franz, as ambiguous only in those spellings. Inflected forms can still trigger a conflict. These comparisons never supply candidate IDs.

When one French name matches a linked parent, check a possible variant of the other parent's given name even if the act gives only one part of a hyphenated surname. For example, Magdeleine Rivière could refer to Madeleine Lenoir-Rivière. If the spelling in the act matches a sibling with the same two accepted parents, `gaps` leaves that sibling off the list of candidates for this reading. It keeps other exact matches and checks explicit participants separately.

In Czech, `a geho Manzielky` and `a jeho manželky` can introduce the second parent. In a marriage, the span can end before the bride's name in a phrase such as `s Kateřinou dcerou Josefa`.

For names without profiles, the reader looks for two capitalized words at a clause boundary. Two complete names can contradict the links. A single name needs a given name or surname in common with a link, as in Elise Fern or Ella Bois. In Czech, `Anny Dvořákové` can contradict a link to Alžběta Dvořáková even before `z` or `ze` and a capitalized place name. When the given name agrees and the surname has a recognized case ending, the link takes precedence over a namesake who matches the inflected spelling. Check the spans in the act, since a group marked `different_parent` can contain both a weak reading and a conflict.

Each list inside `matches` holds the remaining candidates for one name. An empty list can mean an existing link accounts for that name or the reader found no profile. A match alone cannot assign a father or mother. Inspect `field` at the zero-based character range `[start, end)` in `span`, including line breaks. Translations count toward the same record. Check `copy_of` when the record identifies another eligible act as its source. Notes can point to an act, house or death date. They supply no proof.

When the act leaves the role open, `gaps` counts the missing parent links. It never uses sex or name order to assign a role. Check the original wording even when only one link is missing. For death hints, use a separate label such as `Death: 1901`. The reader skips narrative phrases such as “she died” because a note can describe several people.

`explain` follows accepted relationships in either direction. A second path appears if its weakest step has better evidence. Each link uses its strongest eligible citation. Uncited links come last. Check `weakest` and `shared_records` before relying on a path. For disconnected families the command can show a witness or godparent through one or two cited events. This establishes a social connection only.

`compare` takes two to ten different candidate IDs. Omit `--role` to compare identities, or choose `father` or `mother` to check a proposed parent. Read the support, differences, conflicts and unknowns for each candidate. Two siblings may share a name and both parents. A dated burial before a marriage can help distinguish them. Check the suggested act or search window and review any earlier attempts. The command only reads decisions tied to exact IDs in the projection. A disputed or superseded relationship alone conveys no rejection. Saved case labels remain separate.

For a proposed parent, check the eligible birth events on both sides. A baptism can follow birth by years. It sets an upper bound on the birth year, even when the profile displays that year as the birth year. If only some possible ages fit the role, `lifespan` appears under `unknowns`. A death or burial can shorten the marriage search window or point you back to a cited vital act.

Each group previews five observations. Keep the scope, candidates and role when paging with `--evidence`. The Python equivalents use the same synchronized connection.

```python
query(con, "gaps", [], person="bram")
query(con, "explain", ["ada", "bram"])
query(con, "compare", ["bram"], candidate=["leon_a", "leon_b"], role="father")
```

## Private research dashboard

Start one local dashboard per workspace. Store a random password of at least 20 characters in 1Password. Replace the example item reference with yours. Run this from an environment with the engine installed and `GENEALOGY_ENGINE_DB` unset.

```bash
GENEALOGY_DESK_KEY='op://Private/Genealogy desk/password' op run -- genealogy-engine --root ./my-family-tree desk serve
```

Open the printed loopback address and fill in the password from 1Password. The session lasts eight hours or until sign-out. Reloading asks for the password again. To use an SSH tunnel, set `desk serve --port 8765` and forward the same port on both ends. Open `http://127.0.0.1:8765` on your machine. Keep the port private. A family invite cannot open this app.

The overview separates questions with a recorded next step from those that need a plan. **Overdue** counts questions linked to late requests. **Inbox** counts the requests themselves. One letter can cover several questions. A partial ontology result lists the regional rules that did not run. You can still inspect the findings from completed checks.

Open a finding or use **People** to search by name, ID or place. The private profile shows related people, evidence and questions. Back restores the list and its filters. To enable **View family page**, set `GENEALOGY_DESK_FAMILY_ORIGIN` in the local service environment to the family site's origin, including its scheme and any port. Leave it unset to hide links. The desk uses the profile path from the projection and omits links to people the site hides.

The overview starts with everyone, including unconnected families and people mentioned only as witnesses. Use **Compare groups** to group by connection, surname or branch. Choose a group name to narrow the selection. Choose a percentage for the missing profiles or a flag count for the underlying findings. A surname can overlap another group. The totals count each person and question once. **Clear scope** restores the whole database.

**Refresh** syncs the local projection, checks the full population and reads local FamilySearch snapshots. The last project sync date comes from recorded sync entries. Linked IDs, duplicate IDs and coverage of the available snapshot channels are separate measures. Only deceased profiles qualify. The dashboard never signs in to FamilySearch, checks for remote changes or uploads data.

An open question can still have a lead while a letter is pending. A confirmed, permitted route takes priority. An unreviewed route stays under **Not assessed**. A blank field, a failed search or an exhausted source alone cannot exhaust a question. The correspondence register and queue cover the entire project. Overview letters follow the selection.

### Read a private profile

**Life and family** pairs the timeline with relatives. Select an event icon to see its evidence. A green check means a record directly supports that person's event. A baptism register can support an explicitly cited birth event, and a burial register can support a cited death. A trade recorded for a participant can use the document for that event. A witness at a wedding does not get credit for a marriage. A relationship counts as cited only if the linked record exists. An amber exclamation means information exists without direct support. A red cross means both the expected fact and its record are missing. A grey dash means the event may not apply. In branch coverage, each person counts once per event type. If someone married twice and only one marriage has direct support, the marriage count includes that person once in amber. Grey entries stay outside the rate.

**Records** loads one local source at a time. Use the selector, arrow keys or a horizontal swipe to change records. At higher zoom, scroll the image to inspect the writing. Select a fact or passage to locate its words in the transcription. An outline on the image requires a matching annotation.

**Questions and checks** keeps the next step, assessment and queue controls together. Follow a search warning to its row in **Research**. Compare the period and pages checked with the result and the date someone logged it. Possible mentions stay separate. A missing search range leaves the question open. A negative result applies only to the material checked for the named search target. Open the full note for context or a cited record to compare dates.

### Explore families and places

Open **Family tree** to browse the whole database. **Show in tree** on a profile starts at that person. From **Branches**, select a branch name and choose **Show in tree** to start with its members.

**Family groups** starts with the main families in alphabetical order. Expand a family to see its branches and the path from the root person to the family ancestor. Expanding leaves the selection unchanged. Choose **Whole family** or a branch to narrow the results. Search by family, branch name or surname variant. **Other surnames A–Z** lists the remaining names. Search for a main family's surname here to find everyone with that name across branches. **Other groups** includes people with missing or uncertain surnames and people outside the configured families.

Open a surname and place card to choose a household. The household list uses accepted parent and partner links. A single person can appear as a child in one family and a parent in another. Shared names and addresses alone never join households.

Combine a family branch, surname, area, town or parish and connection to place. For example, choose **Residence** and a town to find household members on residence and census records there. **Witness only** excludes people with other roles in the selected town, parish or area. Without a geographic filter, the check applies to each town separately. A parish matches a town through its recorded jurisdiction for the event year. An undated event qualifies only when that assignment has no date limits. Search within the selection by name, spelling variant, year, place or ID. Clear a single label or choose **Clear all**.

The four views keep the same selection. **Branches** shows each branch and subgroup that contains a match. **Index** compares surname and place counts. One person can appear in several cells. The total counts each person once. **Places** plots recorded coordinates locally. Select a cluster to list its towns. Locations without coordinates remain in the list. **No known place** finds people without a recorded location.

Select someone on the diagram to see relatives, records, missing evidence and open questions. A solid line means an accepted relationship has a supporting record. A dashed line marks a missing citation. Check **People in this view** for the same links in text. A shared witness or godparent can lead to another household. Follow the lead, then use **Back** to return to the same selection.

Drag to pan, use the zoom buttons or choose **Fit tree** to see the loaded generations. Follow a relative to load the next household. **Open private profile** shows the full evidence and checks. Browsing the tree never edits records or changes the public family site.

### Follow a request and plan a commission

Open **Inbox** to read the corrected history of a request. The list includes drafts, replies and closed requests. Waiting includes all sent requests that still await a reply. Overdue narrows them to those sent more than 30 days ago. Check the recorded next step before replying. A reply can concern just one of several questions.

Use **Edit people** to put a conversation on a private profile. Removing a label leaves any link through a research question intact. Use **Link order** or **Change order** to attach, move or detach the thread. Each thread belongs to at most one order.

Open **Research orders** and choose **New order**, or start on a thread or question with **Plan an order**. Save a brief before you choose a provider. You can add questions, link more conversations and edit the quote, currency, due date, stage and results later. Order numbers stay fixed and can have gaps. The order deadline and the inbox follow-up date are independent. These controls never send a request, accept a quote or mark a question answered.

Archive an order to keep its history out of the active list. Restore it from Archived, or unlink its conversations before removing it. Use **Undo** immediately after a change to reverse it. Orders and labels share the private desk database across linked worktrees. A concurrent change can require you to review the latest version before saving your draft.

### Review tasks by branch

Open **Tasks by branch** and choose **All branches** to narrow the list. **Root and ancestors** includes the root person and follows only parent links upward. An open question can appear in several households. The overall count includes it once. Sort within each branch by your priority or by distance to the root person. Neither sort changes agent pickup.

Expand a task and open **Records behind this path**. Each step on the shortest documented path follows an accepted parent-child or couple relationship with a cited record. Missing citations leave distance unknown. A shared witness or godparent can suggest a search but supplies no family link. Select **Assessment** to review the full question. For eligible work, edit the instruction and choose **Add to next session** on the task itself.

### Assess and assign a search

Link a source to the research question first. Use `kind: "local"` without a URL only for material already available locally. For an online source use its registered URL. The engine checks its access policy, path and current availability. An assessment grants no consent, ticket or right to contact an archive.

In **Worklist** or on the private profile, select a question. Set its priority and save. To mark a search as suitable for AI, choose a linked source and give instructions. For manual work, name the source or office and give a reason. Waiting needs a sent request. To mark all known options exhausted, cite the searches and describe what would reopen the question. Use **Withdraw assessment** with a reason to clear the decision. Set priority to **Unset** to clear it.

**Save assessment** leaves the task list alone. Use **Add to next session** to queue eligible work. If evidence changes, refresh the desk and review the question again. A new priority alone leaves the task eligible and in the same position.

To use the CLI, save an assessment in a private working file, for example `work/assessment.json` in the workspace.

```json
{
  "item_id": "Q1", "actor": "Researcher", "status": "ai", "source": "S1",
  "instruction": "Compare images 7 to 9 of the local duplicate. Stop if the surname is unclear.",
  "references": ["Register B, 1890", "log-17"]
}
```

Run `genealogy-engine desk assess work/assessment.json` in that workspace. The engine records the UTC date unless you supply `date` as YYYY-MM-DD. A new assessment replaces the previous one. Changes to the evidence require another assessment. Review the search in the dashboard and edit the instruction before adding it to **Next session**. Reorder, edit or remove queued work there. Undo restores the previous queue until another change or pickup attempt. If the assessment changed, remove the old task and queue the reviewed proposal again.

| Assessment | What to include |
|---|---|
| `ai` | Linked source ID and a bounded instruction with a stopping point |
| `manual` | Source and reason a person must act |
| `waiting` | Source of a dated sent request and reason no other route is ready |
| `exhausted` | Linked source, references, reason covering the known options and `reopen` condition |
| `unknown` | Reason for uncertainty |

### Agent handoff and recovery

`report handoff` and `desk state` read the queue. Only a claim reserves work. Each command below takes a private JSON file or an inline object. Keep private text in files outside version control. The agent should read the current research log and the applicable archive rules before acting. A task never starts a search or sends a letter on its own.

| Command | JSON fields |
|---|---|
| `desk claim` | `session`. Use the returned `claimed` task only. A null result means no task was eligible. Inspect blocked reasons before retrying. |
| `desk result` | `item_id`, current `claim_id`, `result`, nonempty `references` to logs or records, optional `uncertainty` and `remaining`. Record the evidence in the tracker first. |
| `desk release` | `item_id`, `claim_id`, `actor` and `reason`. Check the log before returning interrupted work. The UI also offers this action. |
| `desk correct` | `target` revision of a pickup, result or release, `actor` and `reason`. The original entry stays in history. |
| `desk withdraw` | `item_id`, `actor` and `reason` to withdraw the current assessment. |

Linked worktrees share `work/desk.sqlite3` in the main checkout (`pracovni/desk.sqlite3` for older layouts). Separate clones have separate queues. Rebuilding the projection leaves this file alone. Keep it out of Git and public backups. Stop the dashboard and agent writers before copying it to private storage, or use SQLite's backup API. To restore, stop all writers, preserve the current file, replace it with the backup and restrict access to the owner. Reconcile claims against the log before resuming.

## Handoff, requests, and highlights

```bash
# What the next session needs: open research threads, overdue requests, requests ready to send, recent log, content warnings
python -I -X utf8 -m engine --root ./my-family-tree report handoff

# Plan a request to an archive or office (channel, and the requests whose reply it waits for), then turn its draft into email links
python -I -X utf8 -m engine --root ./my-family-tree research request set <request_id> work/request.json
python -I -X utf8 -m engine --root ./my-family-tree research mailto work/requests/<draft>.md --request <request_id>

# Suggest highlights (fun facts) from the direct line, to check in the records and write up for the website
python -I -X utf8 -m engine --root ./my-family-tree ideas
```

## Weak parent links

One wrong parent sends all research above it into another family. A person's evidence status does not show this, because it is the best evidence of any of their events and links. `report weak-links` looks at the links themselves:

```bash
genealogy-engine report weak-links
genealogy-engine report weak-links --json --limit 5
```

It walks up from the root person and lists each accepted father or mother link whose best evidence is `prob`, `fam` or `mh`. The link with the most ancestors depending on it comes first, so check that one before you search above it. An ancestor depends on a link when it lies above the link and no other fully documented route reaches it. An ancestor behind two doubtful routes counts under both. The first line of the report says how many ancestors are reached through documented links only.

- Links with no evidence are listed apart. They often need a citation more than research.
- A link between two living people that rests on family knowledge (`fam`) or has no evidence counts as sound. The report gives only the number of such links.
- Adoptive links are not on the line. A disputed parent is a note under the accepted link.

The text shows 20 links per list, or as many as `--limit` says. `--json` gives all of them without `--limit`, and the totals always cover everything. Like the other working reports, this one can name living people, so don't publish its output.

`report backlog` has each doubtful link as a P1 item of kind `weak_parent_link`. The links without evidence are one P2 item with their count.

## Line ends

`report line-ends` says where each line stops and whether anyone is working on it. It takes `--json`.

```bash
genealogy-engine report line-ends
```

It lists each deceased person on the direct line without an accepted father or mother. An adoptive or disputed parent does not fill the place. Each entry shows:

- which parent is missing, and whether `person unnamed-parent` marks them as never named, with the record;
- the weakest link between this person and the root person. When it is doubtful, check that link before you search for the parents;
- every research item linked to the person, with its status, closing reason and next step;
- the number of logged searches and the latest one. Searches that match only the name are counted apart, and `--json` lists them all.

Ends without a research item come first, then those with an open item, then those with only closed items. Ends where the records never name the missing parents come last, because they need no item. The report cannot tell whether an item or a search was about the parents, so read them before you start. Living people with a missing parent are only counted.

The profile page shows both to visitors. Under "Ancestors", the line between a child and a parent is solid, dashed or dotted by the evidence of that link, and people behind an uncertain step have a dashed card. A line that stops gives a short reason, for example "Last search 1838–1846: not found". [How well each step is known](couple-chart.md#how-well-each-step-is-known) explains the patterns and reasons, which the pedigree poster shares. The next `sync` updates the page.

The page never shows titles, next steps or log texts. A research item gives a reason only when it is published with a public title. A reason that rests on a search the site hides is left out, and so are those of people with a restricted birth. A step to a hidden person is a plain grey line.

## Research items and sources

Save `{"id":"Q1","title":"Find the mill register","extra":{"sources":[{"id":"S1"}]}}` in `work/item.json`. These commands create the archive and question, then preview a correction:

```bash
python -I -X utf8 -m engine --root ./my-family-tree research source set S1 '{"name":"Milltown Archive"}'
python -I -X utf8 -m engine --root ./my-family-tree research add work/item.json
python -I -X utf8 -m engine --root ./my-family-tree research item show Q1
python -I -X utf8 -m engine --root ./my-family-tree research item update Q1 '{"title":"Find the 1890 mill register"}' --dry-run
python -I -X utf8 -m engine --root ./my-family-tree research source remove S1 --dry-run
```

Both `research item` and `research source` support `list`, `show ID`, and `remove ID`. The last preview names `Q1` as a blocker. Only unused entries can be removed. Requests, item links, and every event version count, including corrections and cancellations.

Give `item update ID` or `source set ID` a JSON file or an inline object. Omitted fields stay, lists replace the whole list, and `null` clears optional fields. Items require a title. You can edit `public`, `public_title`, `person_ids`, `next_step`, `reason`, `extra.public_remaining`, and `extra.sources` (each with an ID and optional status and next step). An ID in `extra.sources` or `source_ids` names a research source, a record or a volume, and both `research add` and `item update` refuse any other ID. Both also refuse fields other than `id`, `status` and `next_step` in an `extra.sources` entry. An unknown ID that an item already stores does not block edits to that item. An entry that is not an object with an ID, such as the plain text `"S1"`, does: replace `extra.sources` in the same update. Until then `research status` and `research item show|list` name the bad entries in the item's `source_errors`, and `check` reports them as soft `research_source_shape` findings. Sources require a name and can include `kind`, `url`, `contacts`, and `internal`.

Check public wording before publishing. Profiles and the research page show a question only with `public: true` and a nonblank `public_title`. They show a next step only from nonblank `extra.public_remaining`. The working title and next step stay in the tracker. Source edits recheck public text against contact names.

Visitor search uses the public title and public next step. CLI search keeps the working text. Server, CLI, and static Pagefind searches accept `ł`, `ø`, and `ß` or their equivalents `l`, `o`, and `ss`. Static search requires every query word to match a full word or the beginning of a longer word on the same page. For example, `Soren` finds `Søren` and `Sorenson` and excludes pages that only contain "so". Titles and snippets retain the original spelling. Only published questions that are still open count toward the homepage total.

After upgrading or withdrawing a question, run `genealogy-engine sync` in the workspace to refresh both search indexes. For a static site, run `npm ci` in `engine/web` if dependencies are missing, then run `npm run build:static` there. Check the rebuilt pages and Pagefind results before replacing the entire published bundle. Copying only changed pages can leave old search fragments online. A local rebuild leaves the hosted copy unchanged.

Use `research item archive Q1` to defer a question and `research item reopen Q1` to resume it. These append `uzavreni` with reason `odlozeno` and `znovuotevreni` respectively. Requests stay intact. Item inspection shows current status and steps derived from events. Use `research fix` to correct an event that overrides stored metadata. All writes under `item` and `source` accept `--dry-run`.

An item's status comes from its events in `events.jsonl`. The `status` field in `items.json` is only the default for an item with no events yet (`k_provereni` for `research add`, or a status kept by migration), and no command updates it later. Read the current status from `research status`, `research item show|list`, `report handoff` or the `research_items` table after `sync`, never from `items.json`.

The engine, desk, and website accept both the legacy Czech terms and English equivalents for research tracker data:

| Field | Czech | English |
| --- | --- | --- |
| Item status | `otevreno`, `k_provereni`, `probiha`, `cekame`, `uzavreno` | `open`, `to_verify`, `in_progress`, `waiting`, `closed` |
| Closure reason | `vyreseno`, `vyloucena`, `vycerpano`, `odlozeno` | `resolved`, `ruled_out`, `exhausted`, `deferred` |
| Event kind | `zalozeni`, `koncept`, `odeslani`, `odpoved`, `konec_zadosti`, `pokus`, `vycerpano_u_zdroje`, `uzavreni`, `znovuotevreni`, `dalsi_krok` | `created`, `draft`, `sent`, `reply`, `request_closed`, `attempt`, `source_exhausted`, `closure`, `reopened`, `next_step` |
| Request status / result | `koncept`, `odeslano`, `odpoved`, `vyrizeno`, `zamitnuto`, `bez_odpovedi`, `zruseno` | `draft`, `sent`, `reply`, `fulfilled`, `rejected`, `no_reply`, `cancelled` |
| Source kind | `archiv`, `matrika`, `zahranicni`, `badatel`, `ostatni` | `archive`, `register`, `foreign`, `researcher`, `other` |

`record apply` does not touch research items. When an act read through another archive or town answers an open question, the item stays open until someone closes it. At the end of a session, run `research stale`. It lists each open item whose people gained accepted events with `doc` evidence after the item last changed, with the date of the item's last event and those events and records. It never closes an item. Only events the item asks about count. The kinds come from the item's id, title and public title, by keywords in French, Czech, Italian and English (décès, úmrtí, decesso, death and so on for death and burial; likewise marriage and banns, birth and baptism, census and residence, military, succession and property, legitimation), and the item's person must be the subject of the event (`principal`, `groom`, `bride`, `resident`, or `spouse` on a marriage, banns, census or residence), not a witness, officiant, parent or someone mentioned. Items whose kinds cannot be told match any kind, are marked `"match": "broad"` and come last. Within each group, `"strength": "strong"` items come first: one of their events cites a doc record first committed after the item last changed (`record_new`). `"event"` items only gained a new event id from an act already in the workspace. Each event carries a `why` line naming the event kind, person, role and records. `research stale --all` lists every newer doc event of every linked person, whatever its kind or role, as before. Read the listed acts and close the item with `research event` (`kind: "uzavreni"`) or record the next step. Records and events carry no time of their own, so the check compares the commits that first added each id. A doc event counts from the newest of its own id and its doc records, so an imported event that a newly read act documents shows up too. Anything not yet committed counts as new, and ids added in the same commit as the item's last change count as already seen. Outside a git work tree it lists every matching doc event (`"git": false`).

### Testing visitor research privacy

Run these checks from the repository root with Python 3.9 or later (`python3`), Node.js 22.23.4 or later with native TypeScript support, and npm. The browser test needs Playwright's Chromium headless shell. On Linux, add `--with-deps` to the install command if the system libraries are missing.

```bash
cd engine/web
npm ci
PLAYWRIGHT_SKIP_BROWSER_GC=1 npx playwright install chromium
npm test
npm run test:privacy
```

`npm test` runs the fast web tests. The separate privacy test creates a fictional family in a temporary directory, starts the local SSR server, and builds the static site twice. It queries Pagefind in Chromium before and after withdrawing both questions, checks that the independent note survives, and confirms the CLI can still find the working titles. It needs no family workspace and publishes nothing.

The same command runs `scripts/livingPrivacy.mjs`. It builds the site of a fictional family with living people, live and static, with `living_policy.show_on_web` off and on. It reads every page and file, the Pagefind index included, and fails when a name, date, place or address of a living person appears while the setting is off.

## The coverage worklist

`coverage` lists every deceased person of the connected family with the steps still to do: 1 find the FamilySearch ID, 2 read the attached sources and hints, 3 read a census, 4 find the baptism, 5 no lead yet.

```bash
genealogy-engine coverage --markdown --step 3 --place "Upper Hill" --place "Lower Brook"
genealogy-engine coverage --by archive --step 4
genealogy-engine coverage --json > work/coverage.json
```

Ask for several places in one call by repeating `--place`. Each call reads the whole family again, so a loop over places takes many times longer. With `--json`, `place_totals` counts the rows of each place.

Step 2 needs the FamilySearch snapshots in `work/fs_sync/`. Git ignores that folder, so a new worktree has none. In a worktree, `coverage` therefore reads the snapshots of the main checkout together with the worktree's own. It copies nothing and names the folders on stderr. A person counts as read when any snapshot has them, so the order of the files does not matter, and a linked or copied file counts once. `--snapshots` reads only the files you name. With no snapshot anywhere, every output says that step 2 is unknown: `snapshots.step_2` is `"unknown"`, `by_step` has null for step 2, and `krok` names a later open step when there is one. The IDs read from the snapshots are cached in `coverage-snapshots.json` beside the database. The cache follows new, changed and removed files, and you can delete it at any time.

`--by archive` splits the filtered worklist so that each archive can have one owner. It works as text, `--markdown` and `--json` (which adds every place and the person IDs), and gives the number of people, their places and the lowest ancestor number. Each person counts once, under their birthplace, or else the place of death, residence or any other event. The archive of a place is the portal with most volumes catalogued for it, then the portal of its parish. `other_archives` lists the other portals the place needs. A place with neither is listed under its country and region, which name no archive, and the rest under "unknown". To move a place out of those groups, add its volumes or its parish to the registry. The names match `access status` when the engine knows the portal.

Every row of `coverage --json` has the same keys, with null where there is no value. `coverage --help` describes them. The Czech keys (`popis`, `krok`, `zaznamy` and others) stay beside the English ones (`step_text`, `step`, `record_count`) until all workspaces have moved.

## Saying what a search read

A `coverage` item in a log entry names the source (`repository`, `collection`, `ref`, `years`), what was read (`checked`) and how the source can be reached (`access`). `checked` is `register` for the pages themselves, `index`, `catalog`, or `compiled` when only other researchers' notes or trees were read. A `compiled` item cannot support the outcome `not_found`, and `nearby-parishes` does not count it as a search of the book.

These optional fields say what the search was for, what was read and whether the search can be trusted:

| Field | Value | Meaning |
|---|---|---|
| `purpose` | list of `birth`, `marriage`, `death`, `parents`, `other` | What the search was for. A baptism counts as birth, a burial as death |
| `years` | text | The years covered. Ranges can be written `1850-1890`, `1865-70`, `January 1714 to December 1732`, `leden 1688 – květen 1690`, `janvier 1793 à mai 1802` or `Januar 1801 bis März 1805`. Several are separated by commas. Words without a year, such as `toutes`, are kept as they are |
| `pages` | text | Scans, images, pages or folios that were read, such as `images 12-48, 60` |
| `gaps` | text | What is missing or unreadable, such as `images 30-31 torn` |
| `query` | text | The search as typed, with its filters |
| `control` | `{"query": "...", "found": true}` | A search for an entry known to be in the index, and whether it came up |
| `results` | whole number | How many results the site reported |
| `result_limit` | whole number, 1 or more | The most results the site shows for one search |
| `rows_reviewed` | whole number | How many results were read |

```json
{"text": "Looked for the baptism of Anna Miller", "coverage": [
  {"repository": "Milltown Archive", "collection": "Baptisms index", "years": "1840-1860", "checked": "index", "access": "browser",
   "purpose": ["birth"], "query": "surname Carver", "control": {"query": "Anna Miller 1850", "found": true},
   "results": 40, "result_limit": 100, "rows_reviewed": 40}]}
```

`log add`, `log fix` and `batch` refuse the outcome `not_found` when an item has a control search that found nothing, when fewer rows were reviewed than there are results, or when the reviewed rows reached the limit and no total is given. Log such a search as `limited`, or give the incomplete source its own entry. Entries stored earlier stay as they are.

`log add` refuses unknown top-level fields, as `log fix` does.

Entries without a `purpose` stay valid and are never given one from their text. Add it with `log fix` when you know it.

`log coverage` prints these fields under each source. The website's log shows only the collection and its pages, because a query, a control or a gap can name people. The profile of a person who has died shows a section "What we checked" with the source, repository, years, way of reading and result of each search that has them in `persons` with the role `searched` and an ID. It leaves out a search that also names someone living. A request that waits for an answer appears there when its question is public and lists the source. `report volume --scan` reads the entry's own `scans` and `volume_id`, so set those too when the search read one catalogued volume.

## Correcting search logs

Use the ID from `log add` or `report log`. If you checked only part of the index, change the outcome to `limited` so coverage lists the census year as missing again.

```bash
genealogy-engine log show log_17
genealogy-engine log fix log_17 '{"outcome":"limited"}' --reason "Index ends at page 8" --dry-run
genealogy-engine log fix log_17 work/correction.json --reason "Index ends at page 8"
genealogy-engine log cancel log_19 --reason "Duplicate entry" --dry-run
```

Pass the same JSON inline or in a file. Omitted fields stay, including fields inside `census`. Arrays such as `persons` and `coverage` replace the whole list. Use JSON `null` to clear an optional field. The complete entry must pass validation. If a legacy reference is invalid, correct it in the same patch. Check the preview and omit `--dry-run` to append the change to this month's log.

Older entries know only `register`, `index` and `catalog`. When one says `register` but only other researchers' notes or trees were read, the profile shows "pages read". Nobody can tell from the entry, so correct it by hand. Copy the `coverage` list from `log show`, set `checked` to `compiled` and give the whole list back. The outcome `not_found` needs a search of the records themselves, so change it to `limited` in the same patch:

```bash
genealogy-engine log fix log_17 '{"outcome":"limited","coverage":[{"repository":"Milltown Archive","collection":"Miller pedigree","years":"1700-1750","checked":"compiled","access":"browser"}]}' --reason "Only a pedigree was read" --dry-run
```

`log show` returns the original entry, its correction history, and the current entry. After cancellation the current entry is null and the ID stays reserved. Reports, search, and coverage use only current entries. Audit entries and FamilySearch sync markers are read-only. Use `log add --same-attempt <id>` to group related searches for counting. Each entry keeps its own ID and outcome.

## Cases for couples with the same names

Use `case list` to find a case and `case show` to see its notes, anchors, candidates, attached records, and tasks, including completed outcomes. Run these examples from the engine checkout:

```bash
python -m engine --root ./my-family-tree case new mill --subject "Two couples at the mill"
python -m engine --root ./my-family-tree case update mill '{"notes":"Compare witnesses"}'
python -m engine --root ./my-family-tree case candidate mill west --label "West bank"
python -m engine --root ./my-family-tree case record mill west r1 --house 7
python -m engine --root ./my-family-tree case update-record mill west r1 '{"houses":["17"]}'
python -m engine --root ./my-family-tree case task mill west --layer 1 --desc "Find marriage"
python -m engine --root ./my-family-tree case update-task mill t1 '{"description":"Check marriage index"}'
python -m engine --root ./my-family-tree case done mill t1 --outcome "Index missing"
python -m engine --root ./my-family-tree case reopen-task mill t1
python -m engine --root ./my-family-tree case show mill
python -m engine --root ./my-family-tree case detach mill west r1 --dry-run
```

Updates take a JSON object or file. Omitted fields stay unchanged. Edit a case's `subject` and `notes`, an attachment's `summary`, `houses`, and `people` (objects with `name` and optional `role`), or a task's `description`, `layer` (1 to 3), `candidate_id`, and `outcome`. Use `null` to clear notes, attachment details, or an outcome. Reopening a task keeps its outcome.

Attach a record ID once per target (`anchor` or a candidate ID). For older duplicates, add `--occurrence 2` to `update-record` or `detach` for the second matching ID on that target in the current `show` order. Check the order again after detaching. Neither command changes the source record.

Run `case candidate mill west --status excluded --reason "Different parents"` to retain evidence and skip that candidate's tasks. Use `--status open` to resume or `confirmed` for a match. `case archive mill` pauses the whole queue. After `case reopen mill`, `case status mill` shows the earliest unfinished layer for open candidates.

Preview updates, archive, reopen, detach, and removals with `--dry-run`. `case remove-task mill t1` deletes its outcome too. Task IDs stay fixed and new tasks get fresh IDs. `case remove-candidate mill west` requires no attached records or tasks, even completed ones. `case remove mill` deletes the case including its notes only when no anchors, candidates, or tasks remain.
