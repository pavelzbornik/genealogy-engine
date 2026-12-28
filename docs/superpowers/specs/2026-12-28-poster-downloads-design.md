# Posters on the book page

The engine can draw a whole lineage as a tree of dots on paper up to A0, but only from the command line. A family member who opens the site cannot get one. The book page gets a second block under the book: a poster of the chosen lineage, in four sizes, with or without the names of living people.

All people in this spec, the mock and the tests are invented.

## Intended UI

![Wide screen](2026-12-28-poster-downloads/mock.png)

On a phone the two columns stack: [mock-phone.png](2026-12-28-poster-downloads/mock-phone.png). The clickable [mock](2026-12-28-poster-downloads/mock.html).

Tier: low. The block uses the switches, the button and the beige stage of the book above it. `ui-prior-art` was skipped, because this extends an existing page with a pattern it already has.

**Brief**

- The poster belongs to the lineage chosen at the top. "All families" and a lineage that cannot be drawn have no block.
- Size is a switch of A3, A2, A1 and A0. The line under it gives the centimetres and what a name says on that size.
- "Living people" is a choice of its own, separate from the edition of the book. It starts at "Leave out". The switch is there only when `living_policy.show_on_web` is on. The note under it says who may get the file. When a lineage has only posters that name living people, "Leave out" is unavailable and nothing is offered until the reader chooses "Show names".
- The preview follows both choices.
- One button downloads the poster. A link below it downloads the A4 list of who is who.

## Behaviour

- The publisher draws the posters into the same set as the books. A set therefore changes, hides and is replaced as one.
- General posters leave out living people and their descendants. Personal ones name living people, and are made only when `living_policy.show_on_web` is on. Protected people are never named.
- A size on which the names do not fit is not offered. A general poster that would show a withheld name is not made, and the publisher says so without the name. The other downloads go on.
- A poster is taken over from the set online when nothing it is drawn from has changed and the books' rules for that hold.
- The guard also hides the set when a living person gets another protected event, because a personal poster prints birth years.
- Links from the last 20 sets lead to the same poster of the current one.
- The invite-only static site carries the same posters.
- Sets from before this change have no posters, and the page shows only the book.

## Done when

- `/book#<lineage>` shows the block as in the mock at 1280 and 390 px, and `/book` without a lineage does not.
- Each combination of size and living people downloads a PDF of that paper size, and the list downloads as A4.
- With `show_on_web` off, the catalog has no personal poster and the page has no switch for living people.
- Giving a living person a protected event hides the set, in the publisher's check and on the site.
- A second publication with unchanged people takes the posters over without drawing them.
- The invite-only bundle contains the listed posters and nothing else from the set, and refuses a personal poster when `show_on_web` is off.
- The full test suite passes, and so do `smoke:ssr` and the other web tests.

## Build

Each task: the test first, seen failing, then the code, then a commit.

1. Publisher and guard: `engine/core/book_library.py`, `tests/test_book_posters.py`, `tests/test_book_guard_merge.py`. Depends on: none.
2. Site library and page: `engine/web/src/lib/bookLibrary.ts`, `BookDownloads.astro`, `i18n/*`, `scripts/bookLibrary.test.mjs`, `scripts/smoke-ssr.mjs`. Depends on: 1.
3. Invite-only bundle and redirects: `engine/core/deploy.py`, `tests/test_invites_deploy.py`. Depends on: 1.
4. `docs/book-export.md`, `docs/couple-chart.md`, `built.png`. Depends on: 2, 3.
