# Shared access to external sources

Several research threads on one machine share one IP address. On 5 December 2026 two threads each pulled about 150 AD38 Isère views in 20 minutes, and the portal's firewall blocked the address for more than 8 hours. Scripted HTTP already goes through `brake`, which books each request a slot under a file lock, so threads take turns in the order they ask.

PR #39 (`brake.book_views`, `BROWSER_LIMITS`, cross-folder stops and old per-host file stops) and PRs #41/#44 (`fr fsfilm`) have since merged onto `main`. Browser sources now share one hourly budget per portal, but `brake.book_views` is still a stateless check ("try again later"): nothing is ordered, one thread can keep winning the next slot while another starves, unused views aren't returned, and `fr fsfilm` currently ships a scripted bulk downloader (`downloader_js`) that conflicts with FamilySearch's terms of use.

This change adds one registry that describes every external source, a fair FIFO ticket queue that browser sources share, a rework of `fr fsfilm` to a FamilySearch view-only lease, and a check for a workspace `.env` that may hold only 1Password references.

## Decisions

Settled with the user on 6 December 2026 and refreshed on 10 December 2026 after PRs #39–#66 merged:

- **No daemon.** The queue lives in brake's state folder under the existing file locks. A daemon would only add pushed wake-ups. It would also cost a systemd unit, version skew between workspaces (each vendors its own engine), a single point of failure, and it wouldn't run on the Windows machines. A waiting thread polls with `--wait` instead.
- **Browser sources take part by ticket.** The agent, not the engine, runs the fetch in its preview tab, and the FamilySearch session lives in the user's browser, so a broker can't own the tab. The agent asks for a ticket before a batch and releases it afterwards.
- **FamilySearch is view-only.** Its terms of use (updated 2023-09-01) say that without prior written permission users won't "use any software, technology, or device to perform a bulk download, to scrape content", or "circumvent any of the controls or usage rules". So the layer gives FamilySearch a *viewing lease*: one thread at a time, frames read one by one at reading pace in the viewer, and no scripted downloader. FamilySearch sign-in stays manual in the browser. The engine never automates it. `fr fsfilm` is reworked in this PR to drop `downloader_js` / `status_js` while keeping single-film lookup (`list-js`) and filing (`collect`).
- **Unlisted Arkothèque portals stay refused.** Keeping PR #39's stricter rule: `fr arko js` refuses any Arkothèque portal not declared in `sources.py` (no runtime host registration flag). New portals are added to `sources.py` in an engine PR.
- **Scope.** This PR covers the registry, the browser ticket queue, `engine access`, migrating `fr arko` and `fr fsfilm`, and generic `.env` (`op://`) support. Scripted HTTP keeps brake's per-request slots, which are already FIFO. Long scripted jobs don't take tickets.
- **Credentials.** Generic `.env` support with `op://` references only. No account slots until an adapter needs one (see "Credentials").

## The registry: `engine/adapters/common/sources.py`

```python
@dataclass(frozen=True)
class BrowserPolicy:
    kind: str            # "download" (the page script saves files) or "view" (the agent reads frames in the viewer)
    batch_max: int       # items per ticket
    per_hour: int        # items per rolling hour, all threads together
    batch_pause: float   # seconds after a batch ends before the next ticket is granted
    item_gap: float      # minimum seconds between items inside a batch
    lease: float         # seconds a granted ticket lives without `done`

@dataclass(frozen=True)
class Source:
    name: str                       # "ad38", "familysearch", "mza" ...; the CLI name
    hosts: tuple[str, ...]          # host-name suffixes; hosts[0] is brake's group (state file name)
    request_gap: float | None = None   # None: brake's default
    image_gap: float | None = None
    script_paths: re.Pattern | None = None   # with ban_message: paths scripts may use (brake BANNED)
    ban_message: str | None = None
    block_text: re.Pattern | None = None     # block-page text (brake BAN_TEXT)
    block_sizes: tuple[int, ...] = ()        # block-page byte sizes (AD38: 654)
    browser: BrowserPolicy | None = None
    credentials: tuple[str, ...] = ()        # env var names this source may read (see Credentials)
    note: str = ""

SOURCES: dict[str, Source]
def source_for(name_or_host_or_url: str) -> Source | None
```

- Every `LIMITS`, `BROWSER_LIMITS`, `BANNED` and `BAN_TEXT` entry in `brake.py` (including the AS Torino, AD69 Rhône, Mémoire des hommes and FamilySearch entries added since 6 December) moves into `SOURCES`, with its comment kept as the `note`. `brake` builds all four dicts from the registry at import time. They keep their names and contents, so callers, tests and the Czech aliases behave the same. A test compares the built dicts with a frozen copy of `main`'s values (except `BROWSER_LIMITS["familysearch.org"]`, which tightens from `(120, 0)` to `(60, 120)` under the view-only policy).
- A source may have script rules, a browser policy, or both (AD38 has a 6 s script gap and a browser policy; FamilySearch bans all script paths and has a browser view policy).
- Browser policies at the start:

| Source | Hosts | kind | batch_max | per_hour | batch_pause | item_gap | lease |
|---|---|---|---|---|---|---|---|
| `ad38` | `archives-isere.fr` | download | 20 | 30 | 600 s | 3 s | 15 min |
| `familysearch` | `familysearch.org` | view | 10 | 60 | 120 s | 20 s | 30 min |

## The ticket queue: `engine/adapters/common/access.py`

The queue state sits in brake's existing per-group JSON (`<group>.json`) and is changed only under that file's lock:

```json
{"queue": [{"ticket": "ad38-7f3a", "owner": "famille-bataillon", "count": 20,
            "enqueued": 1765000000.0, "seen": 1765000030.0,
            "granted": null, "expires": null, "used": 0, "next_item": 0}],
 "browser_items": [1765000100.0, "..."], "last_batch_end": 1765000500.0}
```

New keys are English. To stay compatible with `brake.book_views` (`brake book`) and any workspace still on an older vendored engine, the queue reads the longest last-hour list across `browser_items`, `browser_views`, `arko_views` and `fsfilm_frames`, reads `last_batch_end` alongside `browser_last_batch`, `arko_last_batch`, `browser_busy_until` and `fsfilm_next_batch`, and mirrors updates back to `browser_views` / `browser_last_batch` (plus `arko_views` / `arko_last_batch` for `ad38` and `fsfilm_frames` for `familysearch`). It reads other state folders via `_other_state_dirs`, as `brake` already does for stops and `book_views`.

`brake.book_views` and `brake book` remain as backwards-compatible entry points sharing the same budget.

**Grant rule**, checked under the lock on every `take`, poll, `next` and `done`:

1. A stopped source (in any state folder or old per-host file, already handled by `brake`) refuses with exit 3 (`brake.Stopped`) and drops nothing from the queue.
2. Expire a granted ticket past `expires`. Its batch counts as ended at expiry. Drop a waiting ticket not seen for 10 minutes: a thread polls at least that often, so a missing poll means the thread is gone.
3. Only the head of the queue can be granted, and only while no other ticket is granted. Grant it when at least `batch_pause` has passed since `last_batch_end` (and `browser_busy_until` / `fsfilm_next_batch` from legacy callers) and the last hour's items plus `count` fit `per_hour`. A granted ticket books its `count` items in `browser_items` at once, and `expires = now + lease`.
4. Otherwise the reply gives the position and an estimated start, worked out from the pause, the hourly budget and the leases ahead in the queue.

**API**

```python
def take(source: str, count: int, owner: str, ticket: str | None = None, wait: float = 0) -> Grant | Waiting
def next_item(ticket: str) -> int            # view sources: sleeps until item_gap has passed, returns the item number (1-based)
def done(ticket: str, used: int | None = None) -> None   # ends the batch; unused items go back to the hourly budget (view tickets default to tracked used)
def block(source_or_ticket: str, reason: str) -> NoReturn   # releases the ticket, then brake.stop_site (SystemExit 3)
def status(source: str | None = None) -> list[dict]
```

`take` with `wait > 0` polls every 5 s up to `wait` seconds (capped at 540 s so a tool call doesn't time out) and returns the last answer. Calling `take` again with the same `ticket` is a poll: it refreshes `seen` and never joins the queue a second time. `count` outside `1..batch_max` raises `ValueError`.

**CLI: `engine access …`**

| Command | Output | Exit |
|---|---|---|
| `access status [source] [--json]` | per source: script gaps, browser policy, stop, queue (ticket, owner, count, state), items in the last hour | 0 |
| `access take <source> --count N [--owner X] [--ticket T] [--wait SEC] [--json]` | `go <ticket> until <time>`, or `wait <ticket> position P, about <time>` | 0 go, 2 wait, 3 stopped, 1 usage |
| `access next <ticket>` | item number | 0, 2 when the lease is used up or expired |
| `access done <ticket> [--used N]` | nothing | 0, 2 unknown ticket |
| `access block <source\|ticket> <reason>` | brake's stop message | 3 |
| `access check-env [path]` | `ok`, or the names of the bad keys | 0, 2 |

`--owner` defaults to the workspace folder name. `access unblock` isn't added. Lifting a stop stays with `brake unblock`, used only when the cause is known.

## Callers

- **`fr arko js`**: takes a ticket for the viewer's source and prints the ticket next to the script. Refuses any host without a browser policy in `sources.py` (same rule as `main`). With `--ticket T` it uses a ticket the agent already holds. Without one it calls `take(wait=0)`: `go` prints the script as it does today, and `wait` prints the position and exits 2. A stop exits 3. `arko.reserve_batch` stays as a thin wrapper over `take` + grant for scripts that import it, with a `DeprecationWarning`.
- **`fr arko collect`**: gains `--ticket T`, and calls `done(T, used=len(copied))` after filing. `fr arko stop` calls `access.block`.
- **`fr fsfilm` (reworked to view-only)**:
  - Drops `downloader_js`, `status_js`, `reserve_batch`, and the `fr fsfilm js` / `fr fsfilm status-js` CLI subcommands.
  - Keeps `film_list_js` (`fr fsfilm list-js`, single-call film lookup, exits 3 if stopped), `image_url` / `ark_id` / `normalize_dgs`, `collect_frames` (`fr fsfilm collect [--ticket T]`, filing manually saved frames by JPEG COM marker and releasing the ticket if passed), and `fr fsfilm stop` → `access.block`.
  - Viewing flow: the agent runs `access take familysearch --count N`, then for each frame `access next <ticket>`, opens that frame in the viewer and reads it, and finishes with `access done <ticket> [--used M]` (or `fr fsfilm collect --ticket <ticket>`).
- **Other browser work** (a hand-written download in a tab, Playwright) goes through `access take` for a source that has a browser policy (or `brake book` for legacy callers). `archives-fr` and `genealogy-core` say so.

## Credentials

- A workspace `.env` holds one `NAME=value` per line. Every value must be an `op://vault/item/field` reference or empty. Run engine commands that need a credential as `op run --env-file .env -- python -I -X utf8 -m engine …`. The engine never runs `op` itself and never takes a secret as an argument.
- `engine/adapters/common/credentials.py`:
  - `get(source, field) -> str` reads `GENEALOGY_<SOURCE>_<FIELD>` from the environment, and only for names listed in that source's `credentials`. An unresolved value (still `op://…`) raises `CredentialError("… run the command under op run --env-file .env")`. So does a missing one. The error names the variable, never the value.
  - `check_env(path)` reads the file without exporting it and lists the keys whose value is not `op://…` or empty. `access check-env` prints those key names and exits 2. It never prints a value.
- `init` adds `.env` to the scaffolded `.gitignore` and writes `.env.example` with the slots as commented `op://` placeholders. `migrate` doesn't touch an existing `.env`.
- No source has a slot yet (decided on review, 6 December 2026). No engine code needs a login today, and the Czech reader accounts belong to portals that refuse scripts. A slot is added with the first adapter that reads one, as `GENEALOGY_<SOURCE>_USER` / `_PASSWORD`, and `.env.example` lists only the slots the registry declares. FamilySearch gets no slot: its sign-in stays manual.

## Skills and docs

- `archives-fr`: the AD38 section uses `access take` / `fr arko js --ticket` / `collect --ticket` and the 30-per-hour limit. The FamilySearch section replaces the `fr fsfilm js` bulk-download steps with the viewing lease (`access take familysearch`, `access next`, `access done` / `fr fsfilm collect --ticket`) and quotes the terms of use.
- `genealogy-core`: brief update (keeping PR #62's trimmed style) pointing browser work to `access take` / `access status` and credentials to `.env` via `op run`.
- `brake.py` docstring: points to `access` for browser sources.
- `README.md`: one line for `engine access`.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Ticket | `access take` (also `fr arko js`) | `access status` | no: a ticket is cheap; `done` it and take a new one with another count | `access done`, `fr arko collect --ticket`, `fr fsfilm collect --ticket`, `access block`; expiry and the 10-minute poll timeout remove tickets of dead threads | No undo: items a granted ticket used stay in the hourly budget, because the portal saw them. |
| Stop | `access block`, `fr arko stop`, `fr fsfilm stop`, `brake stop`, brake's automatic stops | `access status`, `brake status` | no | `brake unblock`, or it expires | Unchanged from brake. Lift a stop only when its cause is known. |
| `.env` slot | the user, in the workspace `.env` | `access check-env` (key names only) | the user's editor | the user | The engine never writes `.env`; `init` writes only `.env.example`. |

## Out of scope

- A daemon, a socket API or pushed wake-ups.
- Tickets for scripted bulk jobs.
- Automated sign-in to any portal, automated CAPTCHA solving, and anti-bot evasion. A user may complete a visible challenge manually and return the same browser tab for ordinary browsing.

## Done when

- `uv run --no-project --with pytest python -m pytest -q` passes (1,486 baseline tests on `main`, adjusted for the removed `fr fsfilm js` tests, plus the new ones).
- `brake.LIMITS`, `brake.BROWSER_LIMITS`, `brake.BANNED` and `brake.BAN_TEXT` match `main`'s frozen values, except `BROWSER_LIMITS["familysearch.org"]` which moves to `(60, 120)`.
- Two processes call `access take ad38 --count 20` one after the other. The first gets `go` (exit 0), the second `wait … position 1` (exit 2). After `done` on the first ticket and the 600 s pause (simulated clock), the second ticket's poll returns `go`.
- A third thread that joins later never overtakes the second (FIFO test with three tickets).
- A granted ticket not released within its lease expires. A waiting ticket not polled for 10 minutes is dropped.
- `access take ad38` exits 3 while AD38 is stopped in either state folder, including the old per-host file case.
- Legacy state (`browser_views`, `arko_views`, `fsfilm_frames`, `browser_last_batch`, `arko_last_batch`, `browser_busy_until`, `fsfilm_next_batch`) counts towards the queue budget, and a new grant mirrors to the legacy keys.
- `fr arko js` without `--ticket` prints the script on `go` and exits 2 with a position on `wait`, and refuses unlisted Arkothèque portals. `fr arko collect --ticket T` releases T.
- `fr fsfilm` has no `js` / `status-js` / `downloader_js`; `list-js` and `collect [--ticket T]` work; `access next` on a FamilySearch ticket refuses an eleventh item and waits `item_gap` between items (simulated clock).
- `access check-env` on a `.env` with one plain value prints that key's name and not the value, and exits 2. `credentials.get` on an unresolved `op://` value raises without the value in the message.
- `init` writes `.env` into `.gitignore` and creates `.env.example`.
- The Czech alias tests (`test_slusne_english_names.py`, `test_common_english_names.py`, `test_module_shims.py`) and `test_skills_sync.py` pass.
