# What we checked, on the profile

Relatives ask "did you look in the next parish?", and researchers repeat searches. The log links each search to people, but only the separate log page shows it. A profile says nothing.

A new section on the profile shows which sources were searched for this person, which years were covered, and what came of it.

## Intended UI

The user approved these mocks on 2026-12-28, with a different place on the page. The left half of each image is today's page.

![Desktop](2026-12-28-what-we-checked/mock-desktop.png)

![Phone](2026-12-28-what-we-checked/mock-phone.png)

Source: [mock.html](2026-12-28-what-we-checked/mock.html). Tier: low, one new section in the profile's own style.

Brief: a relative sees in a few seconds where the family has looked for this person, and where not.

### As built

![Built, desktop](2026-12-28-what-we-checked/built-desktop.png)

![Built, phone](2026-12-28-what-we-checked/built-phone.png)

![Built, entries without a purpose](2026-12-28-what-we-checked/built-no-purpose.png)

### What differs from the mocks

1. **Place, decided by the user.** The section comes near the end, after the register entries and before the person's research section. In "What we're missing" at the top, the lines for birth, marriage and death get a short link down to it.
2. **No "Who were his parents?" paragraph.** The engine can't write that reasoning, and the profile already has "Why we know these are his parents".
3. **No "Next" box.** The next step is private working text.
4. **No remarks such as "his home parish" or "Six pages are too faded".** The first is stored nowhere. The second can name people, so the site says "some pages missing or unreadable".
5. **A request that waits for an answer has a line without a bar,** because a request stores no years. It appears only when its research question is public, with the name of the source and the date it was sent.

## Two additions to the log

A coverage item in the log says which source a search used. This change adds two things:

| Field | Value | Meaning |
|---|---|---|
| `purpose` | a list of `birth`, `marriage`, `death`, `parents`, `other` | What the search was for. Baptism counts as birth, burial as death. |
| `checked` | new value `compiled`, beside `register`, `index` and `catalog` | Only other researchers' notes or trees were read |

- `purpose` is optional. An empty list, a repeated value or an unknown one is refused.
- `checked` already tells register pages from an index, so it needs no second field. The rule that `not_found` needs a register or an index stays, so `compiled` alone can't support it.
- `nearby-parishes` ignores `compiled` items. Otherwise it would report a book as partly read that nobody opened.
- `log coverage` prints the purpose.
- Nothing fills these in from free text.

**Older entries** have no purpose. They stand under "Other searches", with their years and result but without the yellow band. An entry without any coverage has no bar. It counts in "All 5 searches about Josiah, with dates", which leads to the log page. `log fix` can add a purpose to an old entry. Nearly all entries in real workspaces are like this at first. When no search of a person has a purpose, the section shows its lines without group headings, so nobody reads "Other searches" above the only list there is.

## The section

- Searches stand in groups: birth and baptism, marriage, death and burial, parents, other searches. A group without searches is left out, and so is the whole section.
- Only searches that name this person by ID as the one searched for are shown. A match by name alone is not enough.
- Each line is one source and one way of reading it, with a bar for the years. Several searches of the same source share a line.

| Bar | When |
|---|---|
| filled | register pages were read |
| striped | register pages were read, but the entry records gaps or an outcome of `limited` |
| light | index only |
| dotted outline | catalogue or other researchers' notes only |

- The words beside the bar repeat its meaning: "Not there", "Unsure", "Not in the index", "Found", "Notes by others only". The legend lists the kinds that occur.
- An entry with several sources has one outcome for all. Unless that is `not_found`, its lines say "See the log" instead of guessing which source had it.
- The yellow band shows the likely birth years in the birth and parents groups. Marriage and death have a band only when the year is recorded.
- Years that can't be read as numbers stand as text without a bar.
- On a phone the bar stands under the source, as in the mock. Screen readers get each line as a sentence, and the bars are hidden from them.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Purpose of a search | `log add`, `batch` | `log show`, `log coverage`, profile | `log fix` | `log fix`, `log cancel` | `coverage` is replaced as a whole list, as today |

## Privacy

- A living or restricted person has no such section.
- A search that is also linked to a living person is left out, and it doesn't count in the total.
- Searches whose text or coverage names a restricted person are hidden by the site's filter.
- The section never shows the log text, query, control search, gaps, notes, item titles or request text, because these can name people.
- A person with a restricted birth has no birth or parents group and no band. The same goes for marriage and death.

## Done when

- On an invented person with a read register, one with gaps, an index, notes by others and an open request, the desktop and phone sections match the mocks apart from the points above.
- Tests cover an old entry without purpose, an entry without coverage, several sources in one entry, each privacy rule, and each refused `purpose`.
- `nearby-parishes` lists a book with only a `compiled` item as not searched.
- The links in "What we're missing" lead to the right group, and appear only when it exists.
- The section reads correctly in black and white, by keyboard, at 390 px width, and in Czech, French and English.
- `built-*.png` stand beside the mocks, and `docs/research-tracking.md` describes the additions.
- `uvx --from pytest pytest -q` and the web tests pass.

## Build

Two PRs, because `engine/web/` waits for another change.

1. **The log fields.** `engine/core/history.py`, `engine/core/spatial.py`, the help of `log add`, `tests/test_log_pages_checked.py`, `docs/research-tracking.md`. Depends on: #331.
2. **The section on the profile.** Depends on: 1, and the living-people fix on `main`.
