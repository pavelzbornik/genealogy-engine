# Research privacy and current status on the family website

A visitor who can open a profile may read only research that the author chose to publish. The same rule applies to relatives, direct ancestors, lineage profiles, the research page, search and counters. Site access by invitation gives no extra research privileges. Researchers keep full working details and history in the CLI.

## Intended UI

[Approved HTML mock](2026-12-15-research-privacy/mock.html)

![Profile with two public questions, an archived question and the empty research page](2026-12-15-research-privacy/mock.png)

Impeccable low tier, reading mode. Keep the current responsive layouts, typography, status chips, filters and translations. The labels above the mock examples identify the examples only. Use fictional data for screenshots.

- A visitor sees a question only when the item has an explicit boolean `public: true` and a string `public_title` that contains non-whitespace text. Apply this before generating any visitor payload. Missing or malformed values hide the item. Existing records stay unchanged.
- Show the public title and current localized status. Show a next step only from a nonblank `extra.public_remaining`. A missing public title hides the entire item, even if the working title is present.
- When no visible questions remain, omit the profile section unless it contains independent visible notes. Keep the existing empty research page. Show no placeholder, hidden count or hint that private items exist.
- Closed public items remain available in the research history. They do not contribute to open counts. Reopening restores their current status. Keep the private research tracker distinct from visitor views.

## Delivery order

Ship five sequential PRs. Each starts from the previous verified rollout. Write failing tests for each change before the fix. PR 5 extends these tests across surfaces.

1. **Profile visibility.** Apply one eligibility rule to all routes using the shared person profile. Ensure that notes claimed by a hidden research item cannot reappear as standalone questions or other profile cards. Preserve unrelated notes. Exclude hidden rows and their identifiers from the returned profile. Check malformed flags at ingestion and invalidate stale derived data if needed. Enforce the title requirement immediately on profiles.
2. **Public wording.** Share a visitor-safe selection of fields across profiles and the research page, including its embedded JSON. Use public steps and public event text only. Keep working titles, internal next steps, free-text reasons, raw notes, request drafts and contact details out of visitor data. Do not display internal item IDs in profile cards. Preserve existing links for eligible items and public source labels where supported. Omit unpublished details, including event descriptions without approved text. Keep authoring data intact and update documentation that describes the working-title fallback.
3. **Status parity.** Reuse the CLI research event calculation during SQLite sync. Keep original input and audit history. Account for corrections, cancellation, ordering, archive, reopen, sent requests and replies. Update effective item and applicable source status on changes to any contributing file, including deletion. Preserve legacy behavior when no event applies. Sync must handle existing databases. Compare CLI output with profiles and the research page after full and incremental sync.
4. **Search, static output and counters.** Audit and correct every visitor research read path. Keep private CLI search intact. Use public-only research text for server search, including typed queries, unfiltered queries, ranking, snippets and limits. Filtering the title after matching private text would still disclose matches. Preserve search for other entity types. Count only eligible open items on the homepage and in research totals. Check static HTML, embedded data, Pagefind and stale artifacts on a rebuild after privacy changes. Document how to rebuild existing publications. Do not publish external static sites as part of this work.
5. **Regression coverage.** Exercise the full path with fictional data, distinctive private strings and positive public controls. Include server-rendered and static routes, Pagefind queries and publication changes. Verify that unrelated notes and private CLI access survive. Make these checks reproducible without a private workspace. Record the test commands and any required web dependencies in the repository.

## Verification and release

For each PR run the relevant focused tests, `uvx --from pytest pytest -q` and `npm test` in `engine/web`. Use a fictional workspace for web integration tests. Capture the implemented states against the approved mock. Keep public commits and review material free of private workspace information. Use cross-family review on the final head, then follow AGENTS.md for merge, deployment, rollout verification and rebasing other open PRs.

## Done when

- Both privacy controls are mandatory. Private items with a public title and public items with missing, empty or whitespace-only public titles produce no visitor cards, matches, identifiers, snippets, counts or serialized research data.
- A public item with distinct working and public text displays and matches only its public wording. An omitted public next step leaves no next-step line. Queries for unique internal terms return no research match. The CLI still finds the original working text.
- A private linked note cannot reappear through a fallback. Independent public content stays visible. Changing a published item to private removes it from rebuilt pages and search indexes.
- The CLI and website agree on status after archive, reopen, correction and cancellation. The open count drops on closure and rises on reopening. Full and incremental sync agree.
- All five PRs have tests and final-head reviews. Each permitted rollout ends with `ALL DONE` and no skips or failures. A high-risk verdict or rollback warning goes to the maintainer before merge.
