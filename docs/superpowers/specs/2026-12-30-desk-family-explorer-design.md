# Explore families across the private research database

Two Vale households appear in Milltown registers. A witness appears in both. The researcher wants to inspect the families side by side in the same search, follow Ada's descendants, and find the missing citation for Mara's mother. The households may never turn out to be related.

Add **Family tree** to the [private research desk](2026-12-29-research-focus-design.md). The overview stays the home page. Open the tree across the whole database by default, including people outside the root family. A link from a person or branch opens the corresponding view in context.

## Intended UI

The researcher approved [this interactive mockup](2026-12-30-desk-family-explorer/mock.html) on 30 December 2026 after adding branch and geographic filters. It contains 5,240 fictional profiles, including 32 unplaced people. The repeated six-person households illustrate navigation. Real families vary in size, composition and evidence.

### Brief

This medium-tier Impeccable design extends the existing desk. A researcher starts with a surname and place, compares branches, then opens a local graph. Keep the tree visible while inspecting dates, relatives, evidence gaps and open questions. Reuse the public site's [family cards and layout](../../../engine/web/src/lib/familyTreeLayout.ts), [branch diagrams](../../../engine/web/src/lib/branchTree.ts) and [geographic view](../../../engine/web/src/components/FamilyMap.astro) as interaction references. Keep private data in the desk.

![Family groups and the shared filters](2026-12-30-desk-family-explorer/mock.png)

[Phone layout](2026-12-30-desk-family-explorer/mock-390.png) · [Combined filters](2026-12-30-desk-family-explorer/filtered-390.png)

### Four ways to explore one selection

| View | What it shows | Where selection leads |
| --- | --- | --- |
| Family groups, the default | One card per surname and place, with distinct people, household and evidence-gap counts. Preview up to four households, with earlier families higher when their dates permit. | Open a paged list of households, then the family graph. |
| [Branches](2026-12-30-desk-family-explorer/branches-728.png) | Named branches and subgroups from the desk, with counts of people, surnames, places and people with evidence gaps. Keep unlinked groups and people with no branch reachable. | Apply that branch to Family groups. |
| [Places](2026-12-30-desk-family-explorer/places-728.png) | A map and a matching area and town list. The example map is fictional. Use the project's recorded coordinates and area labels. | Select an area or town to inspect its family groups. |
| [Index](2026-12-30-desk-family-explorer/matrix-728.png) | Surnames down the rows, places across the columns. Each populated cell shows people and households. Shade cells by count and print the value. | Open the same household list as the group card. |

Keep filters visible across all four views. Combine surname, research branch, area, town or parish, and connection to place. Each active filter has a removable label. Clear all restores the database. Choosing an area clears an incompatible town. Search by person name, spelling variant, year, place or ID within the selection. Show dates, place and ID to distinguish namesakes. Offer a reset when nothing matches.

### What the counts mean

Count distinct person IDs throughout. A person can appear in several groups, places or branches. Never add those counts to obtain the total. Show the selected population against the database size and explain overlap. An evidence-gap count includes each person once if the desk reports a missing field or an accepted family link lacks a supporting record. Keep contradictions distinguishable on the private profile.

Use the existing branch memberships and stable keys from [desk analytics](../../../engine/core/desk_analytics.py). A shared surname or place cannot assign a branch. Keep unknown surnames and people outside configured branches accessible. Use recorded surname fields and project spelling rules. Preserve original names in results.

For each place association, retain the person, event, role and source. Use recorded residence and the person's own birth, baptism or marriage events for the corresponding filters. Include other recorded occasions such as a death under Any record. A witness appearance supports presence only. Witness only finds people whose recorded involvement at that place is limited to witnessing. Require the area, town and role to match the **same association**. A marriage in Eastbank and a residence in Milltown do not establish residence in Eastbank.

Use stable place IDs and recorded area or region metadata. Distinguish towns with the same name. Preserve places without coordinates in the list and flag them as unmapped. Offer unknown area and no known place separately. Keep people with missing geography available through search, branches and an explicit unplaced list, including people who have relatives.

![Select a region or town without losing the branch](2026-12-30-desk-family-explorer/places-728.png)

### Households and relatives

Within a group, show separate families even at one address. Build each family around a recorded parent or couple and their children. Use explicit accepted family relationships for membership. Keep distinct partner groups visible and identify missing parents. Use a recorded address and dates when available. Otherwise identify the family by names and years. A lone person remains selectable. Do not infer co-residence from a relationship, address match or witness entry. Show the count of distinct matches separately from relatives shown for context.

![The family graph and private details](2026-12-30-desk-family-explorer/graph-1280.png)

Selecting a card updates the detail pane and leaves the diagram in place. Show dates, place and role, close relatives, evidence and its gaps, open questions and their recorded status. Expand sources or open the existing private profile. Keep related people clickable. On a phone put details immediately below the graph. Use the desk's existing visibility checks for any family-page link.

Start with a few generations around the selected person. Offer earlier and later generations, pan, zoom, Fit tree and the next matching household. Collapse large sibling sets behind a count and let the researcher expand them in pages. Follow a relative outside the current drawing by loading the adjoining family. Show repeated ancestors once with a jump from each additional path, following the [public explorer's duplicate handling](2026-12-07-tree-implex-design.md). Make cycles safe.

Draw cited, accepted links as solid lines. Show accepted links without citations as dashed lines with a [text explanation](2026-12-30-desk-family-explorer/missing-390.png). They never add to documented root distance. Keep disputed and rejected links out of the family graph. Show recorded leads such as a shared witness in a separate panel with the supporting records. Label a jump outside the current filters. Back restores the previous selection.

Preserve filters, search, view, paging, household, person, expanded records, zoom, pan, scroll and focus across nested visits. If a refresh removed a selection, explain it and return to the nearest surviving result. Support English, Czech and French, keyboard navigation, visible focus, touch and reduced motion. Provide button equivalents for gestures and a text alternative to each map and graph.

## Data and scale

Read the existing SQLite snapshot. Build branch, place and family lookups once per refresh. Return aggregate counts, bounded pages and the selected neighborhood through the existing private desk API. Fetch records and profile details on demand. Page both axes of a large index and group nearby map markers. Never send the full tree to draw an overview. Keep the last good view on a failed refresh, mark it stale and offer retry.

Use the private session and the existing request and logging rules. Keep queries, coordinates, names and identifiers out of URLs and logs. Render the map locally without external tiles, geocoding or analytics. The public site's filtered graph cannot represent the entire private database. Do not publish private data through its endpoints, static files or search index.

## Lifecycle

This explorer is read-only. Filters and graph position belong to the current session. Clear all, Back and Fit tree reset the relevant view state. The explorer creates no persistent groups, relationships or tasks. Existing private profile actions retain their own controls and permissions.

## Done when

- Start from the whole database. Reach a person with no surname, branch, mapped place or relatives. Search for a namesake by year or ID.
- Apply River Valley, Mill line and Vale in any order. Family groups, Branches, Places, Index and person search agree on the distinct selection. Remove a single filter, then clear all. A zero-result combination offers recovery.
- Test overlapping branches, multiple addresses, same-named towns, unlocated places and a witness-only record. A residence in another place never satisfies a residence filter for this place. No location creates a kinship link.
- Open the Milltown household, follow Ada to Mara and inspect the uncited relationship. Follow the shared witness lead to a separate household and go back. Verify the same filters, selected person, open evidence and viewport.
- Exercise multiple partners, a repeated ancestor, a cycle, a large sibling set, missing dates and a removed selection. Verify private profile navigation on desktop and phone using keyboard and touch in all three languages.
- Exercise the browser workflow with at least 10,000 fictional profiles. Record startup, filter, map, graph and profile response times and sizes. Verify bounded pages and graph size, no external browser requests, and unchanged family-site visibility.
- Run the repository Python gate, web tests and privacy tests. Verify both private projects read-only after an authorized rollout.
