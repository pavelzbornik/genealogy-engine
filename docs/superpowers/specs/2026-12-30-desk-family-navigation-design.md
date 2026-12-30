# Find a family and inspect the evidence for one person

A researcher follows the maternal line to Anna. Her marriage entry gives her birth date, but the original birth entry is missing. An index lists a couple with the same names two years later. The researcher needs to see which registers someone checked before choosing where to look next.

This revision changes how the [private explorer](2026-12-30-desk-family-explorer-design.md) opens and how the [private profile](2026-12-29-research-focus-design.md) explains evidence. The research overview remains the desk's home. No new database or family data edits are needed.

## Intended UI

### Brief

Medium tier in Impeccable. Keep the desk's typography, colors and controls. Give the researcher a short list of familiar families before asking for a branch. Keep the graph visible during inspection. A person should be able to trace a statement to a source, see what is uncertain and return to the same household.

The [interactive mockup](2026-12-30-desk-family-navigation/mock.html) uses fictional Czech examples. Its top switcher is for demonstration. The working desk keeps its own navigation and supports English, Czech and French. The illustrated register is fictional. Figures in the mock illustrate scale and do not measure performance.

### Prior art

The researcher chose A, an expanding family list. The [Family interaction](https://github.com/21ar/open-ui/blob/main/guides/shots/1367/DESIGN.md) keeps the surrounding choices visible. Apply that idea with an [inline disclosure](https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/) and a path to the root. Leave out the sheet animation. The two dependent fields in B and the replacement list in C hide neighboring branches or families.

![The family list with one family expanded](2026-12-30-desk-family-navigation/mock.png)

[Phone](2026-12-30-desk-family-navigation/mock-390.png) · [Graph](2026-12-30-desk-family-navigation/graph.png) · [Profile](2026-12-30-desk-family-navigation/profile.png)

### Two levels in the family list

Open Family groups across the whole database. Replace the long surname list and the combined family and branch menu with one searchable list. Opening a family reveals choices in place. It leaves the population unchanged until the researcher selects a branch or the whole family. Show the selected scope as a removable breadcrumb.

| Order | Contents | Selection |
| --- | --- | --- |
| Main families | Configured lineages in local alphabetical order, with side of family, relationship to the root, branch count and distinct people | Expand in place. Keep other families visible. |
| Other surnames A–Z | A letter index and paged search with recorded variants | Select a surname across places, preserving separate households. |
| Other groups | Missing and uncertain surnames, plus people outside configured branches | Show the reason for grouping. Preserve links to individuals with no place or relatives. |

Within each family offer All branches, Main line, named branches in local alphabetical order, small offshoots, unlinked families and unplaced people. Keep named parts at the same level with the parent branch for context. List unlinked branches separately even if they have names. Use a stable key to break ties. Show only useful groups and keep an explicit empty state if no lineages exist. Never let a large unknown group displace a main family.

Use [configured surname forms and anchors](../../../engine/core/branches.py) and [existing membership sets](../../../engine/core/desk_analytics.py). Never parse a translated label to recover a key. Search across family, branch, place within a branch label and surname aliases, ignoring case and accents. Show the parent of a matched branch. Preserve original spellings. Keep surname filtering available even for a name associated with a configured family. A shared spelling alone cannot establish kinship.

Count distinct people within each selection. Named parts can overlap a branch and people can belong to more than one family. Show the selected count against the database total. Keep the existing area, place, role and person search controls, map, branch comparison and surname index. All use the same filters. Changing family clears an incompatible branch. Clear all restores the whole database.

### Connection to the root

Resolve the configured anchor by person or pedigree number. Use the actual accepted parent chain for the configured ancestry where available. Show the people, relationship at each step and number of links with citations along that path. A solid line means the relationship has a linked record. A dashed line marks an accepted relationship without a citation. Name the missing citation in text. On a phone, let the researcher open the named path beneath the family. Distinguish an unavailable root, an unresolved anchor and a household with no accepted path.

The anchor path describes the family. It does not establish a path to every member. A witness, a disputed link or a name match remains a lead. Keep [documented task distance](../../../engine/core/desk_paths.py) restricted to fully cited paths. The selected family and distance never change manual priority.

### Evidence on people and branches

Show birth and death first in fixed positions. Add baptism, marriage, burial, census, residence and occupation where relevant. Use the same event controls on graph cards, in the detail pane and private profile, and beside people in search, tasks and quality findings. Each control has an event pictogram, a status symbol and a localized accessible name. Hover, focus or tap reveals the known fact, source, missing evidence and linked question. Selection updates the pane without moving the graph.

| State | Meaning | Example |
| --- | --- | --- |
| Green check | A linked record directly supports this person's event | A marriage entry names Anna as the bride. |
| Amber exclamation | Information exists, but direct evidence is missing | Her marriage entry reports her birth date. |
| Red cross | Both fact and record are missing for an expected event | A person known to have died has no death details or death record. |
| Grey dash | Applicability is unknown or the event is not expected | Death for a living person, or baptism without evidence it took place. |

Use event status, participant role, event evidence and record type together. A witness's appearance does not document their own marriage. A record link, filename or completed profile field alone is insufficient. Preserve uncertainty and conflicts beside the evidence. Keep relationship citations and individual field completeness independent of event indicators. For repeated events show each occurrence in the timeline and flag incomplete occurrences in the summary.

For branch coverage count each person once per event type. If several occurrences apply, use the least complete applicable status and show which occurrence needs attention. Use grey only when none applies or applicability is unknown. Show the supported count over the applicable population with a breakdown of all four states. Exclude grey from the denominator and show an unavailable rate for an empty denominator. Provide counts in text alongside the bars.

### Private profile and source viewer

Open a profile from the graph or a finding. Lead with identity, dates, places, names used and the family path. Show the relevant issue on entry. Keep the family-page link subject to existing visibility rules, retain FamilySearch status and keep queueing an explicit separate action. Back restores filters, selected person, open evidence, graph position, scroll and keyboard focus, including visits to relatives.

- **Life and family** pairs a timeline with relatives. Each event opens its evidence and each weak relationship explains what could establish it.
- **Records** shows [one source at a time](2026-12-30-desk-family-navigation/records.png). Group by record ID and retain every linked role. Different records with similar names stay distinct. Show title, date, place, archive, book and scan, plus an action to inspect the full source.
- **Questions and checks** shows the recorded next step and explains each issue in the interface language. State what is missing, why it matters and how to inspect the relevant evidence or search. Keep raw diagnostic fields in technical details.
- **Research** separates past work from source records.

Previous, Next, a position counter, a record selector, arrow keys and horizontal swipe control the viewer. Never autoplay. Allow zoom, pan and reset without accidentally changing slides. Keep the original transcription separate from translation and interpretation. Selecting a fact highlights its supporting words in the transcription. Highlight an image region only when a valid [stored mark](../../../engine/core/marks.py) identifies that passage on the displayed image. Label uncertain readings. If a link is ambiguous, leave it unhighlighted. Explain missing scans, transcriptions and annotations individually.

[Phone record viewer](2026-12-30-desk-family-navigation/records-390.png)

### Research history

The researcher approved the table in place of individually collapsed findings. Open Research with the current page of results visible. A warning about a search opens this view and focuses its row, even on a later page. The researcher can compare dates, coverage and outcomes without expanding anything.

![Research history with directly linked searches and possible mentions](2026-12-30-desk-family-navigation/history.png)

| Column | Visible without opening a row |
| --- | --- |
| Event and place | Event, location, historical period and enough names to distinguish the people involved. |
| Source and coverage | Archive, register or index, volume, pages or scans actually checked. A named link opens the relevant source. |
| Result and next step | The finding, limitations on what it establishes and any recorded next step. Put conflicting tree and source values side by side. |
| Logged | The research date, visually separate from historical dates. |

Use one row per distinct log entry for this person. Keep explicitly linked work first and possible mentions in a separately labeled group. Keep each group's order stable by log date then ID. At intermediate widths put the log date under the event. On a [phone](2026-12-30-desk-family-navigation/history-390.png), stack the same fields in reading order without horizontal scrolling. Keep column and group labels accessible. Only the full original note, source viewer and technical details require further action.

An explicit person link tells us who the work concerns. The result tells us what the researcher found. In the example, the index contains a marriage on 28 October 1938. The tree says 28 October 1936. Show both dates, identify their sources and keep the index entry tentative. Opening the tree citation selects the marriage fact on its record. Returning to Research restores the comparison. Never resolve a discrepancy or assign a mention automatically.

Use the [search log's person links and roles](../../../engine/core/desk_research.py) for the selected person only. Report a negative result for that person only when they were the explicit search target and the [coverage checks](../../../engine/core/history.py) support it. Limit the claim to the register or index and range checked. Distinguish incomplete or blocked access, undocumented coverage and an unreported outcome. Missing coverage tells us nothing about whether anyone searched.

Build localized summaries from recorded fields. Preserve original notes and source text in their original language. For an unstructured multi-person note, use a neutral title and only facts attributable to this person. If attribution is unclear, offer the complete note without extracting a claim. Keep technical codes, hashes, raw fields and filenames out of the summary.

## Data and privacy

Use the [existing SQLite snapshot](../../../engine/database/schema.py) and [private desk API](../../../engine/core/desk.py). Prepare family membership, event summaries and path lookups once per snapshot. Use accepted events, their participants and supporting records for event status. Read relationship evidence separately. A person may have an uncited parent link and a fully supported birth event.

Page large lists and fetch only the visible graph neighborhood. Group records by ID before paging. Fetch the selected person's record text, translations, marks and local image on demand. Use the private text and marks where available. Resolve media from a linked record on the server. Keep paths, personal data and search terms out of URLs and logs. Apply the existing session and no-store rules to media. Never fetch archive content automatically or add private material to the family site.

If a section fails to load, label it unavailable and offer retry. An unavailable source is distinct from a missing fact. After a refresh, restore selections by stable keys or explain which selection disappeared. Keep the last usable view marked stale if refresh fails.

## Lifecycle

This revision is read-only. Selections, zoom and open notes belong to the session. Back, Clear all and the zoom reset restore the relevant view. The desk creates no family groups, annotations, tasks or research decisions through these controls. Existing edits, manual assessments, order deadlines and queue actions keep their current behavior.

## Done when

- Open the database with no filters. Main families appear ahead of other surnames and unknown groups, even when unknown surnames have the most people. Expand a family without filtering, select a branch and clear it. Test no configured families, spelling variants, overlapping memberships and people without a known place.
- Combine a branch and geographic filters. The graph, map, branch comparison, index and person search agree on distinct matches. An unlinked namesake stays separate. Show an anchor path with two citations in three steps without giving it a fully documented task distance.
- Check the same person's event states in the graph, pane, profile, search, tasks and quality results. Test all four states, repeated events, a witness, a living person, a disputed relationship and an unavailable source. Reconcile branch counts with individual statuses.
- Follow a finding into a profile and visit a relative. Back restores the finding or graph, selection, zoom, focus and scroll. A warning opens the correct history row. FamilySearch status and permitted family-page links remain available.
- Show one slide for a record with multiple roles and separate slides for similarly titled records. Select a fact and verify the exact passage and matching mark. Test uncertain readings, missing media, unmarked images, missing transcription and unrelated annotations. Verify keyboard, swipe, zoom and direct selection without autoplay.
- Read the four example findings without expanding rows. Distinguish a negative search from unknown coverage and a found entry from a confirmed identity. Compare both marriage dates, follow the source, return and open the full multi-person note. No investigation changes genealogy, assessment or priority.
- Test desktop and phone layouts in English, Czech and French, including keyboard focus, touch and reduced motion. Verify that long notes, missing labels and narrow screens leave results readable.
- Exercise the full browser journey with at least 10,000 fictional profiles. Record startup, family filtering, graph, profile, record and history timings and response sizes. Verify bounded pages, on-demand scans, no automatic external requests and unchanged public visibility. Run the repository Python gate, web tests and privacy tests.
