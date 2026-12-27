# Access tickets (`engine access`)
FamilySearch, the Arkothèque portals and SOA Třeboň require a granted ticket before any request, even a page load. Matricula requires a ticket for an agent-driven browser and separate consent for each access layer. All threads and workspaces on the machine share the queue for a source or group.

## Before you assign or start work
`python -I -X utf8 -m engine access status [<source>]` shows how each source may be read:

| `policy` in `--json` | Meaning |
|---|---|
| `scripts_allowed` | engine tools may fetch it at the listed spacing (for some sources only certain pages) |
| `browser_only` | read it in a browser under a ticket |
| `consent_per_tool` | Each tool needs its own yes. Matricula also requires a browser ticket (`archives-at`) |
| `browser_needs_yes` | the user reads it in their own browser; an agent drives one only after the user's yes (`trawl.md`), and also under a ticket where the text says "with a ticket" (SOA Třeboň) |
| `manual_only` | no scripts, no `trawl`, no automated browser: the user opens it and gives you the citation or a screenshot. `take` refuses with the reason |

It also shows the shared queue. AD38, AD04 and AD83 are one queue (`arkotheque`), so a ticket for one blocks the other two: give all three to one thread.

## What an item is
`access take <source> --count N --use <use>`. Without `--use` it is `image`.

| Source | Use | 1 item | Gap between items | Gap between requests |
|---|---|---|---|---|
| familysearch | `image` | 1 film or record image | 20 s | 20 s |
| familysearch | `api` | 1 person or plan item, however many requests it takes | 4 s | 4 s |
| soa-trebon | `image` | 1 scan | 20 s | 20 s |
| matricula | `image` | 1 scan | 10 s | 10 s |
| ad38, ad04, ad83 | `image` | 1 view | 3 s (`fr arko fetch` uses 6 s) | 3 s |

Both FamilySearch uses share the queue, 10 items per ticket and 60 items per hour. `access take --help` prints this list from the registry. `access next <ticket>` sleeps the item gap of the ticket's own use, then counts one item; you space the requests within an item yourself. A ticket keeps its use: to change it, release it and take another.

## Releasing
- `access done <ticket> --used M` with the real number, also when you went over. The surplus is charged to the hourly budget and a warning is printed. Don't under-report, and don't burn the next ticket to correct the count.
- The pause before the next ticket (FamilySearch, Matricula and SOA Třeboň 2 minutes, Arkothèque 10) applies even after `--used 0`, so check what you can (tab, script, item list) before you take a ticket.

## SOA Třeboň: a ticket and the user's yes
A ticket is the lock and the budget. It is not the yes, and the yes is not a ticket; you need both. At most 15 scans per ticket and 120 per hour, and a ticket lives 15 minutes.

1. `engine page layers digi.ceskearchivy.cz --check browser` must exit 0. Otherwise follow `trawl.md`.
2. `engine access take soa-trebon --count N --owner <label> --wait 300`. While it exits 2, call it again with `--ticket <ticket>` at least every 5 minutes; after 10 minutes without a call you lose your place. Exit 3 means the portal is stopped.
3. Run the batch and stop at N scans or at `expires_at`.
4. `engine access done <ticket> --used M`. Without `--used` the full count is charged.

On a refusal ("Příliš mnoho požadavků", 403, 429) run `engine access block <ticket> "<reason>"` instead of `done`. It charges the full count, frees the lock and stops the portal, the `browser` layer included. `engine brake stop` doesn't release a ticket and holds only the reader layers unless you add `--layer browser`.

Don't run `engine brake book` for a batch that has a ticket: `take` already books it, so the batch would count twice and the ticket would wait out another pause. `brake book` counts towards the same hourly limit and waits the same 2 minutes between batches, but holds no lock while the batch runs, so every thread on this portal uses tickets.

## The FamilySearch browser helper
A workspace may provide a helper, `fs_prohlizec.js`, that runs in the signed-in tab as `window.fs`. Check `typeof fs.listek` after injecting it.

With `fs.listek`:
1. Take a ticket with `--json`. When `state` is `go`, evaluate `fs.listek({...})` in the tab with that JSON. Until then the helper refuses every call and sends nothing.
2. Use the matching ticket: `api` for tree, source and sync calls (`fs.zdroje`, `fs.syncCti`, snapshots, apply), `image` for `fs.film`, `fs.stahni` and `fs.snimek`. The helper refuses a ticket of the other use. One `fs.film` call is an item, and so is the account check (`/platform/users/current`), once per ticket. For image work, check the sign-in by the account menu in the tab, or under an `api` ticket before you take the `image` one.
3. The helper spaces the requests, counts the items and stops at the ticket's count or expiry, so don't run `access next` as well.
4. When the work is done, read `fs.syncStav().listek` and run its `done` command as it stands, in the shell at the workspace root. It holds the real count. Never pass a returned ticket to `fs.listek` again: the tab can't tell that `access done` ran.
5. Before the tab loads another page (reload, navigation, sign-in), evaluate `'pamet' in fs.syncStav() && !fs.syncStav().pamet`. On `true`, the tab keeps the count of the last ticket you passed, until it expires. On `false` (an older helper, or the tab's storage doesn't work), a load loses the count: release the ticket as in step 4 first, and take a new one after the load.
6. After a page load, inject the file and read `fs.syncStav().listek` before you pass anything.
   - It shows the ticket you are still working on (not one you returned): pass that ticket's JSON to `fs.listek({...})` again and go on; the count continues. `access take familysearch --count N --ticket <ticket> --json` prints the JSON again.
   - It is `null` or shows another ticket: the count is lost, so don't pass the old ticket, since the helper would count from 0. Unless you released it before the load, release it with `access done <ticket> --used M`, where M is every item sent on it (the ticket's `count` when unsure), and take a new one.
7. A stop after HTTP 403, 429 or 503 also survives a load in a helper that keeps the count, until that ticket expires; after that, the page has to load once more before a new ticket works. Don't try to clear it. A stop after 401 doesn't, because signing in loads the page.

Without `fs.listek`, take the same ticket first and run `access next <ticket>` before each item: it sleeps the gap, counts the item and refuses past the ticket's count. For a background snapshot or apply, run it once per planned item before you start the job. Release the ticket with `access done <ticket> --used M`.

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

A helper that checks a ticket before it runs calls `access take <source> --count N --ticket <ticket> --json`. It returns the ticket's own `count` and `use`, not the ones you pass, and exits 2 when the ticket is unknown, expired, still waiting or issued for another source. A different `--use` exits 1. Treat fields you don't know as additions.
