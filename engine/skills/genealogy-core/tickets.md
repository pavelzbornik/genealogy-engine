# Access tickets (`engine access`)
Browser sources with a budget (FamilySearch, the Arkothèque portals) share one queue per source, or per group of sources, across every thread and workspace on the machine. A ticket is a lock: send nothing to the source, not even a page load, without a granted one.

## Before you assign or start work
`python -I -X utf8 -m engine access status [<source>]` shows how each source may be read:

| `policy` in `--json` | Meaning |
|---|---|
| `scripts_allowed` | engine tools may fetch it at the listed spacing (for some sources only certain pages) |
| `browser_only` | read it in a browser under a ticket |
| `browser_needs_yes` | the user reads it in their own browser; an agent drives one only after the user's yes (`trawl.md`) |
| `manual_only` | no scripts, no `trawl`, no automated browser: the user opens it and gives you the citation or a screenshot. `take` refuses with the reason |

It also shows the shared queue. AD38, AD04 and AD83 are one queue (`arkotheque`), so a ticket for one blocks the other two: give all three to one thread.

## What an item is
`access take <source> --count N --use <use>`. Without `--use` it is `image`.

| Source | Use | 1 item | Gap between items | Gap between requests |
|---|---|---|---|---|
| familysearch | `image` | 1 film or record image | 20 s | 20 s |
| familysearch | `api` | 1 person or plan item, however many requests it takes | 4 s | 4 s |
| ad38, ad04, ad83 | `image` | 1 view | 3 s (`fr arko fetch` uses 6 s) | 3 s |

Both FamilySearch uses share the queue, 10 items per ticket and 60 items per hour. `access take --help` prints this list from the registry. `access next <ticket>` sleeps the item gap of the ticket's own use, then counts one item; you space the requests within an item yourself. A ticket keeps its use: to change it, release it and take another.

## Releasing
- `access done <ticket> --used M` with the real number, also when you went over. The surplus is charged to the hourly budget and a warning is printed. Don't under-report, and don't burn the next ticket to correct the count.
- `access done <ticket> --nothing-sent` only when no request at all reached the site: no page load, no failed fetch, no sign-in check. It waives the pause before the next ticket. It is refused after `access next`, and after `fr arko js` or `fetch` used the ticket. `--used 0` keeps the pause.

## `access take --json`
| Field | Meaning |
|---|---|
| `state` | `go` (granted, exit 0) or `wait` (exit 2) |
| `ticket` | ticket ID for `next`, `done` and `take --ticket` |
| `source`, `owner` | registry name of the source; caller label |
| `use`, `unit` | the use, and what one item is |
| `count` | items the ticket covers |
| `item_gap`, `request_gap` | minimum seconds between items and between requests |
| `granted_at`, `expires_at` | only with `go`: Unix times; the ticket is dead from `expires_at` on |
| `kind` | only with `go`: `view` or `download` |
| `position`, `estimated_at` | only with `wait`: place in the queue; estimated Unix time of the grant |
| `group`, `group_members` | only with `wait`: the shared queue and its sources (`null` and `[]` without one) |

A helper that checks a ticket before it runs calls `access take <source> --count N --ticket <ticket> --json`. It returns the ticket's own `count` and `use`, not the ones you pass, and exits 2 when the ticket is unknown, expired or still waiting. A different `--use` exits 1. Treat fields you don't know as additions.
