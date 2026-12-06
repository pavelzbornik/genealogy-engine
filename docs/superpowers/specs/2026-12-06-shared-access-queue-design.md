# Shared access to external sources

Several research threads on one machine share one IP address. On 5 December 2026 two threads each pulled about 150 AD38 Isère views in 20 minutes, and the portal's firewall blocked the address for more than 8 hours. Scripted HTTP already goes through `brake`, which books each request a slot under a file lock, so threads take turns in the order they ask. Browser sources don't get that. `fr arko js` books a batch with its own `reserve_batch`, and the `feat/fr-fsfilm-fallback` branch adds a second copy. When the portal is busy, each copy answers "next batch from 14:20" and the agent tries again later. Nothing is ordered, and one thread can keep winning the slot while another never gets it.

This change adds one registry that describes every external source and a ticket queue that browser sources share. It also adds a check for a workspace `.env` that may hold only 1Password references.

## Decisions

These were settled with the user on 6 December 2026:

- **No daemon.** The queue lives in brake's state folder under the existing file locks. A daemon would only add pushed wake-ups. It would also cost a systemd unit, version skew between workspaces (each vendors its own engine), a single point of failure, and it wouldn't run on the Windows machines. A waiting thread polls with `--wait` instead.
- **Browser sources take part by ticket.** The agent, not the engine, runs the fetch in its preview tab, and the FamilySearch session lives in the user's browser, so a broker can't own the tab. The agent asks for a ticket before a batch and releases it afterwards.
- **FamilySearch is view-only.** Its terms of use (updated 2023-09-01) say that without prior written permission users won't "use any software, technology, or device to perform a bulk download, to scrape content", or "circumvent any of the controls or usage rules". So the layer gives FamilySearch a *viewing lease*: one thread at a time, frames read one by one at reading pace in the viewer, and no scripted downloader. FamilySearch sign-in stays manual in the browser. The engine never automates it.
- **Scope.** This PR covers the registry, the browser queue and `engine access status`. Scripted HTTP keeps brake's per-request slots, which are already FIFO. Long scripted jobs don't take tickets.
- **Credentials.** Generic `.env` support with `op://` references only, plus credential slots for Czech archive reader accounts (see "Credentials").

This supersedes open PR #39 (`feat/slusne-portal-lease`, `brake book`). That branch predates the English renames and conflicts with `main`. This spec carries over its useful parts: one budget across every state folder, the `arko_views`/`arko_last_batch` mirror for older engine copies, and the stricter 30-views-per-hour AD38 limit. Closing #39 is the user's call.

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

- Every `LIMITS`, `BANNED` and `BAN_TEXT` entry in `brake.py` moves into `SOURCES`, with its comment kept as the `note`. brake builds the three dicts from the registry at import time. They keep their names and contents, so callers, tests and the Czech aliases behave the same. A test compares the built dicts with a frozen copy of today's values.
- A source may have script rules, a browser policy, or both (AD38 has a 6 s script gap and a browser policy).
- Browser policies at the start:

| Source | Hosts | kind | batch_max | per_hour | batch_pause | item_gap | lease |
|---|---|---|---|---|---|---|---|
| `ad38` | `archives-isere.fr` | download | 20 | 30 | 600 s | 3 s | 15 min |
| `arkotheque` (any other Arkothèque portal used by `fr arko`) | none by default; `fr arko` registers the viewer's host on first use with these limits | download | 20 | 30 | 600 s | 3 s | 15 min |
| `familysearch` | `familysearch.org` | view | 10 | 60 | 120 s | 20 s | 30 min |

  `fr arko js` refuses a host that is neither `archives-isere.fr` nor already registered, unless `--portal-host-ok` confirms that the host is an Arkothèque viewer. The page script checks for the viewer endpoint anyway.

## The ticket queue: `engine/adapters/common/access.py`

The queue state sits in brake's existing per-group JSON (`<group>.json`) and is changed only under that file's lock:

```json
{"queue": [{"ticket": "ad38-7f3a", "owner": "famille-bataillon", "count": 20,
            "enqueued": 1765000000.0, "seen": 1765000030.0,
            "granted": null, "expires": null, "used": 0, "next_item": 0}],
 "browser_items": [1765000100.0, "..."], "last_batch_end": 1765000500.0}
```

New keys are English. The engine also writes `arko_views` and `arko_last_batch` for `ad38` and reads them back, so a workspace still on an older vendored engine and a new one share one budget. It reads `browser_items` from every state folder `_other_state_dirs` lists, as brake already does for stops.

**Grant rule**, checked under the lock on every `take`, poll, `next` and `done`:

1. A stopped source (in any state folder) refuses with exit 3 and drops nothing from the queue.
2. Expire a granted ticket past `expires`. Its batch counts as ended at expiry. Drop a waiting ticket not seen for 10 minutes: a thread polls at least that often, so a missing poll means the thread is gone.
3. Only the head of the queue can be granted, and only while no other ticket is granted. Grant it when at least `batch_pause` has passed since `last_batch_end` and the last hour's items plus `count` fit `per_hour`. A granted ticket books its `count` items in `browser_items` at once, and `expires = now + lease`.
4. Otherwise the reply gives the position and an estimated start, worked out from the pause, the hourly budget and the leases ahead in the queue.

**API**

```python
def take(source: str, count: int, owner: str, ticket: str | None = None, wait: float = 0) -> Grant | Waiting
def next_item(ticket: str) -> int            # view sources: sleeps until item_gap has passed, returns the item number (1-based)
def done(ticket: str, used: int | None = None) -> None   # ends the batch; unused items go back to the hourly budget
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

- **`fr arko js`**: takes a ticket for the viewer's source and prints the ticket next to the script. With `--ticket T` it uses a ticket the agent already holds. Without one it calls `take(wait=0)`: `go` prints the script as it does today, and `wait` prints the position and exits 2 instead of today's error. A stop exits 3 (today it exits 2). `arko.reserve_batch` stays as a thin wrapper over `take` + grant for scripts that import it, with a `DeprecationWarning`.
- **`fr arko collect`**: gains `--ticket T`, and calls `done(T, used=len(copied))` after filing. `fr arko stop` calls `access.block`.
- **FamilySearch**: the agent runs `access take familysearch --count N`, then for each frame `access next <ticket>`, opens that frame in the viewer and reads it, and finishes with `access done <ticket>`. No page script fetches images. The `feat/fr-fsfilm-fallback` branch (no PR yet) has a scripted downloader that this rules out. Reworking that branch goes to a follow-up T3 thread, not this PR.
- **Other browser work** (a hand-written download in a tab, Playwright) goes through `access take` for a source that has a browser policy. `archives-fr` and `genealogy-core` say so.

## Stops shared across folders and old files

Carried from #39: a stop or refusal stored in an old per-host file (`<host>.json`, from before the host had a `LIMITS` entry) stops the host's whole group and counts towards longer stops. `brake unblock` clears it. Only hosts that map to the group count, so `www.example.org` never stops `example.org`.

## Credentials

- A workspace `.env` holds one `NAME=value` per line. Every value must be an `op://vault/item/field` reference or empty. Run engine commands that need a credential as `op run --env-file .env -- python -I -X utf8 -m engine …`. The engine never runs `op` itself and never takes a secret as an argument.
- `engine/adapters/common/credentials.py`:
  - `get(source, field) -> str` reads `GENEALOGY_<SOURCE>_<FIELD>` from the environment, and only for names listed in that source's `credentials`. An unresolved value (still `op://…`) raises `CredentialError("… run the command under op run --env-file .env")`. So does a missing one. The error names the variable, never the value.
  - `check_env(path)` reads the file without exporting it and lists the keys whose value is not `op://…` or empty. `access check-env` prints those key names and exits 2. It never prints a value.
- `init` adds `.env` to the scaffolded `.gitignore` and writes `.env.example` with the slots as commented `op://` placeholders. `migrate` doesn't touch an existing `.env`.
- Slots at the start: Czech archive reader accounts, as `GENEALOGY_<SOURCE>_USER` and `_PASSWORD` for the sources the user names when reviewing this spec. No engine code reads them yet, because those portals refuse scripts or have no scripted login. The slot records which 1Password item belongs to which source, for a later adapter. FamilySearch gets no slot: its sign-in stays manual.

## Skills and docs

- `archives-fr`: the AD38 section uses `access take` / `done` and the 30-per-hour limit. A FamilySearch section covers the viewing lease and the terms of use.
- `genealogy-core`: one paragraph. Browser downloads and FamilySearch viewing go through `access take`, `access status` shows who holds what, and credentials come from `.env` through `op run`.
- `brake.py` docstring: points to `access` for browser sources.
- `README.md`: one line for `engine access`.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Ticket | `access take` (also `fr arko js`) | `access status` | no: a ticket is cheap; `done` it and take a new one with another count | `access done`, `fr arko collect --ticket`, `access block`; expiry and the 10-minute poll timeout remove tickets of dead threads | No undo: items a granted ticket used stay in the hourly budget, because the portal saw them. |
| Stop | `access block`, `fr arko stop`, `brake stop`, brake's automatic stops | `access status`, `brake status` | no | `brake unblock`, or it expires | Unchanged from brake. Lift a stop only when its cause is known. |
| `.env` slot | the user, in the workspace `.env` | `access check-env` (key names only) | the user's editor | the user | The engine never writes `.env`; `init` writes only `.env.example`. |

## Out of scope

- A daemon, a socket API or pushed wake-ups.
- Tickets for scripted bulk jobs.
- Automated sign-in to any portal, and any CAPTCHA or anti-bot workaround.
- Reworking `feat/fr-fsfilm-fallback` (follow-up thread).

## Done when

- `uv run --no-project --with pytest python -m pytest -q` passes, with at least the 1065 tests of `main` plus the new ones (at `main` the count is lower, since the fsfilm branch isn't merged).
- `brake.LIMITS`, `brake.BANNED` and `brake.BAN_TEXT` match the frozen copy of today's values, except AD38's browser limit, which lives only in the registry.
- Two processes call `access take ad38 --count 20` one after the other. The first gets `go` (exit 0), the second `wait … position 1` (exit 2). After `done` on the first ticket and the 600 s pause (simulated clock), the second ticket's poll returns `go`.
- A third thread that joins later never overtakes the second (FIFO test with three tickets).
- A granted ticket not released within its lease expires. A waiting ticket not polled for 10 minutes is dropped.
- `access take ad38` exits 3 while AD38 is stopped in either state folder, including the old per-host file case.
- An old-format state (`arko_views`, `arko_last_batch` only) counts towards the new budget, and a new grant updates both keys.
- `fr arko js` without `--ticket` prints the script on `go` and exits 2 with a position on `wait`. `fr arko collect --ticket T` releases T.
- `access next` on a FamilySearch ticket refuses an eleventh item and waits `item_gap` between items (simulated clock).
- `access check-env` on a `.env` with one plain value prints that key's name and not the value, and exits 2. `credentials.get` on an unresolved `op://` value raises without the value in the message.
- `init` writes `.env` into `.gitignore` and creates `.env.example`.
- The Czech alias tests (`test_slusne_english_names.py`, `test_common_english_names.py`, `test_module_shims.py`) pass unchanged.
