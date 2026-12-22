"""Shared FIFO ticket queue for browser-based external sources.

State lives in brake's per-group JSON files under the same file locks so all
threads and workspaces on one machine share one ordered queue and hourly budget
per portal, without running a daemon.

A ticket is a lock: nothing is sent to the source without a granted one. What one item is, and how far apart items and
requests must be, depends on the ticket's use (`sources.TicketUse`); every use of a source shares its queue and budget.
"""
from __future__ import annotations

import os
import secrets
import time
from dataclasses import asdict, dataclass
from typing import Any, Callable, Dict, List, NoReturn, Optional, Tuple, Union

from . import brake, sources

WAITING_TIMEOUT_SEC = 600.0
POLL_INTERVAL_SEC = 5.0
MAX_WAIT_SEC = 540.0

MAX_USED = 1000   # `done(used=...)` above this is taken for a typo, since it would fill the hourly budget many times over

_ALL_ITEM_KEYS = ("browser_items", "browser_views", "arko_views", "fsfilm_frames")


class TicketError(ValueError):
    """Raised when a ticket is unknown, expired, not granted, or used up."""


@dataclass(frozen=True)
class Grant:
    ticket: str
    source: str
    owner: str
    count: int
    granted_at: float
    expires_at: float
    kind: str
    use: str
    unit: str            # 1 item = 1 <unit>
    item_gap: float
    request_gap: float

    def to_dict(self) -> Dict[str, Any]:
        return {"state": "go", **asdict(self)}


@dataclass(frozen=True)
class Waiting:
    ticket: str
    source: str
    owner: str
    count: int
    position: int
    estimated_at: float
    use: str
    unit: str
    item_gap: float
    request_gap: float
    group: Optional[str] = None
    group_members: Tuple[str, ...] = ()   # sources whose tickets wait in the same queue

    def to_dict(self) -> Dict[str, Any]:
        return {"state": "wait", **asdict(self)}


def _require_browser_source(source_ref: str) -> sources.Source:
    src = sources.source_for(source_ref)
    if src is None:
        raise ValueError(f"Unknown source: {source_ref!r}")
    if not src.automated_browser:
        raise ValueError(f"{src.name}: {sources.access_policy(src)[1]}. {src.ban_message or src.note}")
    if src.browser is None:
        raise ValueError(f"{src.name}: no browser policy declared in sources.py, so it takes no tickets "
                         f"({sources.access_policy(src)[1]})")
    return src


def _find_use(src: sources.Source, name: str) -> sources.TicketUse:
    assert src.browser is not None
    for use in src.browser.uses:
        if use.name == name:
            return use
    raise ValueError(f"{src.name}: unknown use {name!r}; choose from {', '.join(u.name for u in src.browser.uses)}")


def _entry_use(src: sources.Source, entry: Dict[str, Any]) -> sources.TicketUse:
    """The ticket's use. A ticket from an engine without uses, or with a use this engine doesn't know, counts as image."""
    try:
        return _find_use(src, str(entry.get("use", "image")))
    except ValueError:
        return _find_use(src, "image")


def _use_fields(use: sources.TicketUse) -> Dict[str, Any]:
    return {"use": use.name, "unit": use.unit, "item_gap": use.item_gap, "request_gap": use.request_gap}


def _grant(src: sources.Source, entry: Dict[str, Any]) -> Grant:
    assert src.browser is not None
    return Grant(
        ticket=entry["ticket"],
        source=src.name,
        owner=entry["owner"],
        count=int(entry["count"]),
        granted_at=float(entry["granted"]),
        expires_at=float(entry["expires"]),
        kind=src.browser.kind,
        **_use_fields(_entry_use(src, entry)),
    )


def describe_use(use: sources.TicketUse) -> str:
    return f"1 item = 1 {use.unit}, items at least {use.item_gap:g} s apart, requests at least {use.request_gap:g} s apart"


def describe_group(name: str, members: Tuple[str, ...]) -> str:
    return f"shared queue {name}: {', '.join(members)}"


def go_line(grant: Grant) -> str:
    use = sources.TicketUse(grant.use, grant.unit, grant.item_gap, grant.request_gap)
    return (f"go {grant.ticket} until {brake._fmt_time(grant.expires_at)}  "
            f"{grant.count} item{'' if grant.count == 1 else 's'} ({describe_use(use)})")


def wait_line(waiting: Waiting) -> str:
    line = f"wait {waiting.ticket} position {waiting.position}, about {brake._fmt_time(waiting.estimated_at)}"
    return line + (f"  {describe_group(waiting.group, waiting.group_members)}" if waiting.group else "")


def _source_from_ticket(ticket: str) -> Optional[sources.Source]:
    best: Optional[Tuple[int, sources.Source]] = None
    for src in sources.SOURCES.values():
        prefix = f"{src.name}-"
        if ticket.startswith(prefix) and len(ticket) > len(prefix):
            if best is None or len(prefix) > best[0]:
                best = (len(prefix), src)
    return best[1] if best is not None else None


def _read_state_budget(st: Dict[str, Any], t: float) -> Tuple[float, List[float], float]:
    cutoff = t - 3600.0
    items = max(([float(x) for x in st.get(k, []) if float(x) > cutoff] for k in _ALL_ITEM_KEYS), key=len)
    last_end = max(
        float(st.get("last_batch_end", 0.0)),
        float(st.get("browser_last_batch", 0.0)),
        float(st.get("arko_last_batch", 0.0)),
    )
    busy = max(float(st.get("browser_busy_until", 0.0)), float(st.get("fsfilm_next_batch", 0.0)))
    return last_end, items, busy


def _write_budget(
    st: Dict[str, Any],
    src: sources.Source,
    items: List[float],
    last_batch_end: float,
    busy_until: Optional[float] = None,
) -> None:
    st["browser_items"] = list(items)
    st["browser_views"] = list(items)
    st["last_batch_end"] = last_batch_end
    st["browser_last_batch"] = last_batch_end
    if busy_until is not None:
        st["browser_busy_until"] = busy_until
        if src.name == "familysearch":
            st["fsfilm_next_batch"] = busy_until
    if src.name == "ad38":
        st["arko_views"] = list(items)
        st["arko_last_batch"] = last_batch_end
    elif src.name == "familysearch":
        st["fsfilm_frames"] = list(items)


def _check_stopped(group_name: str, st: Dict[str, Any], t: float) -> None:
    stopped = st if float(st.get("stop", 0.0)) > t else brake._stop_elsewhere(group_name, t)
    if stopped:
        brake._announce(group_name, stopped)
        raise brake.Stopped(brake.EXIT_CODE)


def _other_folders_budget(
    group_name: str,
    t: float,
    batch_pause: float = 0.0,
) -> Tuple[float, List[float], float, bool, List[Dict[str, Any]]]:
    last_end = 0.0
    items: List[float] = []
    busy = 0.0
    other_has_granted = False
    other_queue: List[Dict[str, Any]] = []
    for path in brake._budget_paths(group_name):
        other = brake._load(path)
        o_last, o_items, o_busy = _read_state_budget(other, t)
        o_queue, o_hk_last = _housekeep(other, t)
        last_end = max(last_end, o_last, o_hk_last)
        items.extend(o_items)
        busy = max(busy, o_busy)
        for entry in o_queue:
            if entry.get("granted") is not None:
                other_has_granted = True
                busy = max(busy, float(entry.get("expires", 0.0)) + batch_pause)
            other_queue.append(entry)
    return last_end, items, busy, other_has_granted, other_queue


def _housekeep(st: Dict[str, Any], t: float) -> Tuple[List[Dict[str, Any]], float]:
    """Expire stale granted tickets and drop unpolled waiting tickets. Returns (queue, last_batch_end)."""
    last_end, _, _ = _read_state_budget(st, t)
    new_queue: List[Dict[str, Any]] = []
    for entry in st.get("queue", []):
        granted = entry.get("granted")
        if granted is not None:
            expires = float(entry.get("expires", 0.0))
            if t >= expires:
                last_end = max(last_end, expires)
                continue
            new_queue.append(entry)
        else:
            seen = float(entry.get("seen", entry.get("enqueued", 0.0)))
            if t - seen > WAITING_TIMEOUT_SEC:
                continue
            new_queue.append(entry)
    return new_queue, last_end


def _estimate_start(
    queue: List[Dict[str, Any]],
    target: Dict[str, Any],
    policy: sources.BrowserPolicy,
    recent_items: List[float],
    last_end: float,
    busy: float,
    t: float,
) -> float:
    recent = sorted(recent_items)
    est = max(t, last_end + policy.batch_pause, busy)
    for entry in queue:
        if entry is target:
            break
        if entry.get("granted") is not None:
            est = max(est, float(entry["expires"]) + policy.batch_pause)
        else:
            recent = [x for x in recent if x > est - 3600.0]
            cnt = int(entry["count"])
            if len(recent) + cnt > policy.per_hour:
                est = max(est, recent[len(recent) + cnt - policy.per_hour - 1] + 3600.0)
                recent = [x for x in recent if x > est - 3600.0]
            recent.extend([est] * cnt)
            est = est + policy.lease + policy.batch_pause
    recent = [x for x in recent if x > est - 3600.0]
    cnt = int(target["count"])
    if len(recent) + cnt > policy.per_hour:
        est = max(est, recent[len(recent) + cnt - policy.per_hour - 1] + 3600.0)
    return est


def _take_once(
    src: sources.Source,
    count: int,
    owner: str,
    ticket: Optional[str],
    t: float,
    use: Optional[str] = None,
) -> Union[Grant, Waiting]:
    policy = src.browser
    assert policy is not None
    group_name = sources.brake_key(src)
    path = brake._state_path(group_name)
    with brake._FileLock(path + ".lock"):
        st = brake._load(path)
        _check_stopped(group_name, st, t)
        queue, last_end = _housekeep(st, t)
        _, own_items, own_busy = _read_state_budget(st, t)
        other_last, other_items, other_busy, other_has_granted, other_queue = _other_folders_budget(
            group_name, t, policy.batch_pause
        )
        eff_last = max(last_end, other_last)
        eff_busy = max(own_busy, other_busy)
        all_items = sorted(own_items + other_items)

        entry: Optional[Dict[str, Any]] = None
        if ticket is not None:
            for item in queue:
                if item["ticket"] == ticket:
                    entry = item
                    break
            if entry is None:
                st["queue"] = queue
                _write_budget(st, src, own_items, last_end)
                brake._save(path, st)
                raise TicketError(f"Unknown or expired ticket: {ticket}")
            if use is not None and use != _entry_use(src, entry).name:
                raise ValueError(f"Ticket {ticket} was taken for the use {_entry_use(src, entry).name}, not {use}")
            entry["seen"] = t
        else:
            entry = {
                "ticket": f"{src.name}-{secrets.token_hex(4)}",
                "owner": owner,
                "count": count,
                "use": use or "image",
                "enqueued": t,
                "seen": t,
                "granted": None,
                "expires": None,
                "used": 0,
                "next_item": 0.0,
            }
            queue.append(entry)

        # Already granted?
        if entry.get("granted") is not None:
            st["queue"] = queue
            _write_budget(st, src, own_items, last_end)
            brake._save(path, st)
            return _grant(src, entry)

        # Can the head of the combined FIFO queue be granted right now?
        has_granted = other_has_granted or any(e.get("granted") is not None for e in queue)
        combined_waiting = sorted(
            [e for e in (queue + other_queue) if e.get("granted") is None],
            key=lambda e: (float(e.get("enqueued", 0.0)), str(e["ticket"])),
        )
        is_head = bool(combined_waiting and combined_waiting[0]["ticket"] == entry["ticket"])
        if (
            not has_granted
            and is_head
            and t >= max(eff_last + policy.batch_pause, eff_busy)
            and len(all_items) + int(entry["count"]) <= policy.per_hour
        ):
            entry["granted"] = t
            entry["expires"] = t + policy.lease
            entry["seen"] = t
            entry["used"] = 0
            entry["next_item"] = 0.0
            own_items = own_items + [t] * int(entry["count"])
            st["queue"] = queue
            _write_budget(st, src, own_items, last_end, busy_until=float(entry["expires"]) + policy.batch_pause)
            brake._save(path, st)
            return _grant(src, entry)

        pos = next(i + 1 for i, e in enumerate(combined_waiting) if e["ticket"] == entry["ticket"])
        combined_queue = [e for e in (queue + other_queue) if e.get("granted") is not None] + combined_waiting
        est = _estimate_start(combined_queue, entry, policy, all_items, eff_last, eff_busy, t)
        st["queue"] = queue
        _write_budget(st, src, own_items, last_end)
        brake._save(path, st)
        return Waiting(
            ticket=entry["ticket"],
            source=src.name,
            owner=entry["owner"],
            count=int(entry["count"]),
            position=pos,
            estimated_at=est,
            group=src.group,
            group_members=sources.group_members(src),
            **_use_fields(_entry_use(src, entry)),
        )


def take(
    source: str,
    count: int,
    owner: str = "",
    ticket: Optional[str] = None,
    wait: float = 0.0,
    *,
    use: Optional[str] = None,
    now: Optional[float] = None,
    sleep: Optional[Callable[[float], None]] = None,
) -> Union[Grant, Waiting]:
    """Request or poll an access ticket for `source`. `use` says what an item is (default "image"); a ticket keeps the
    use it was taken for."""
    src = _require_browser_source(source)
    policy = src.browser
    assert policy is not None
    if not 1 <= count <= policy.batch_max:
        raise ValueError(f"{src.name}: count must be between 1 and {policy.batch_max}")
    if use is not None:
        _find_use(src, use)
    if ticket is not None and _source_from_ticket(ticket) is not src:   # sources in one group share a queue
        raise TicketError(f"Ticket {ticket} was not issued for {src.name}")
    max_wait = min(max(float(wait), 0.0), MAX_WAIT_SEC)
    t_cur = time.time() if now is None else float(now)
    deadline = t_cur + max_wait
    sleep_fn = time.sleep if sleep is None else sleep

    res = _take_once(src, count, owner, ticket, t_cur, use)
    while isinstance(res, Waiting) and t_cur < deadline:
        step = min(POLL_INTERVAL_SEC, deadline - t_cur)
        sleep_fn(step)
        t_cur = (t_cur + step) if now is not None else time.time()
        res = _take_once(src, count, owner, res.ticket, t_cur)
    return res


def require_granted(
    ticket: str,
    source: str,
    count: Optional[int] = None,
    *,
    now: Optional[float] = None,
) -> Grant:
    """Verify that `ticket` is currently granted for `source` (and covers `count`).

    For `kind == "download"` policies, records dispatch under the lock so a single
    download ticket cannot be reused for a second batch.
    """
    src = _require_browser_source(source)
    policy = src.browser
    assert policy is not None
    if _source_from_ticket(ticket) is not src:   # sources in one group share a queue, so check the ticket's own source
        raise TicketError(f"Ticket {ticket} was not issued for {src.name}")
    t = time.time() if now is None else float(now)
    group_name = sources.brake_key(src)
    path = brake._state_path(group_name)
    with brake._FileLock(path + ".lock"):
        st = brake._load(path)
        _check_stopped(group_name, st, t)
        queue, last_end = _housekeep(st, t)
        _, own_items, _ = _read_state_budget(st, t)
        entry = next((e for e in queue if e["ticket"] == ticket), None)
        if entry is None:
            st["queue"] = queue
            _write_budget(st, src, own_items, last_end)
            brake._save(path, st)
            raise TicketError(f"Unknown or expired ticket: {ticket}")
        if entry.get("granted") is None:
            st["queue"] = queue
            _write_budget(st, src, own_items, last_end)
            brake._save(path, st)
            raise TicketError(f"Ticket {ticket} is still waiting in the queue")
        if count is not None and count > int(entry["count"]):
            st["queue"] = queue
            _write_budget(st, src, own_items, last_end)
            brake._save(path, st)
            raise ValueError(f"Ticket {ticket} covers {entry['count']} item(s), not {count}")
        if policy.kind == "download":
            if entry.get("dispatched"):
                st["queue"] = queue
                _write_budget(st, src, own_items, last_end)
                brake._save(path, st)
                raise TicketError(f"Ticket {ticket} was already dispatched for a download batch")
            entry["dispatched"] = t
            entry["seen"] = t
        st["queue"] = queue
        _write_budget(st, src, own_items, last_end)
        brake._save(path, st)
        return _grant(src, entry)


def next_item(
    ticket: str,
    *,
    now: Optional[float] = None,
    sleep: Optional[Callable[[float], None]] = None,
) -> int:
    """Advance a granted ticket by one item, sleeping for the `item_gap` of the ticket's use when needed."""
    src = _source_from_ticket(ticket)
    if src is None or src.browser is None:
        raise TicketError(f"Unknown ticket: {ticket}")
    group_name = sources.brake_key(src)
    path = brake._state_path(group_name)
    t = time.time() if now is None else float(now)
    sleep_fn = time.sleep if sleep is None else sleep

    while True:
        with brake._FileLock(path + ".lock"):
            st = brake._load(path)
            _check_stopped(group_name, st, t)
            queue, last_end = _housekeep(st, t)
            _, own_items, _ = _read_state_budget(st, t)
            entry = next((e for e in queue if e["ticket"] == ticket), None)
            if entry is None or entry.get("granted") is None:
                st["queue"] = queue
                _write_budget(st, src, own_items, last_end)
                brake._save(path, st)
                raise TicketError(f"Ticket {ticket} is unknown, expired, or not granted")
            if int(entry.get("used", 0)) >= int(entry["count"]):
                st["queue"] = queue
                _write_budget(st, src, own_items, last_end)
                brake._save(path, st)
                raise TicketError(f"Ticket {ticket} lease is used up ({entry['count']} items)")
            wait_sec = float(entry.get("next_item", 0.0)) - t
            if wait_sec <= 0.0:
                entry["used"] = int(entry.get("used", 0)) + 1
                entry["next_item"] = t + _entry_use(src, entry).item_gap
                entry["seen"] = t
                st["queue"] = queue
                _write_budget(st, src, own_items, last_end)
                brake._save(path, st)
                return int(entry["used"])
        sleep_fn(wait_sec)
        t = (t + wait_sec) if now is not None else time.time()


def _return_unused(items: List[float], granted_at: float, to_remove: int) -> List[float]:
    if to_remove <= 0:
        return items
    remaining = list(items)
    removed = 0
    for idx in range(len(remaining) - 1, -1, -1):
        if removed >= to_remove:
            break
        if remaining[idx] == granted_at:
            remaining.pop(idx)
            removed += 1
    while removed < to_remove and remaining:
        remaining.pop()
        removed += 1
    return remaining


def done(
    ticket: str,
    used: Optional[int] = None,
    *,
    now: Optional[float] = None,
    clamp: bool = False,
) -> int:
    """Release a ticket (granted or waiting); unused items return to the hourly budget.

    `used` above the ticket's count is charged in full, and the overrun (0 without one) is returned; `clamp` caps it at
    the count instead. The pause before the next ticket always applies, with `used=0` too: the engine can't see what a
    browser sent, so a waiver would let a retry loop skip it.
    """
    src = _source_from_ticket(ticket)
    if src is None or src.browser is None:
        raise TicketError(f"Unknown ticket: {ticket}")
    group_name = sources.brake_key(src)
    path = brake._state_path(group_name)
    t = time.time() if now is None else float(now)

    with brake._FileLock(path + ".lock"):
        st = brake._load(path)
        queue, last_end = _housekeep(st, t)
        _, own_items, _ = _read_state_budget(st, t)
        idx = next((i for i, e in enumerate(queue) if e["ticket"] == ticket), None)
        if idx is None:
            st["queue"] = queue
            _write_budget(st, src, own_items, last_end)
            brake._save(path, st)
            raise TicketError(f"Unknown or expired ticket: {ticket}")
        entry = queue.pop(idx)
        busy_reset: Optional[float] = None
        overrun = 0
        if entry.get("granted") is not None:
            count = int(entry["count"])
            if used is None:
                actual = int(entry.get("used", 0)) if src.browser.kind == "view" else count
            else:
                actual = int(used)
                if clamp and actual > count:
                    actual = count
            if actual < 0:
                raise ValueError("used must be 0 or more")
            if actual > MAX_USED:
                raise ValueError(f"used {actual} looks like a typo (more than {MAX_USED} items on one ticket)")
            overrun = max(0, actual - count)
            own_items = _return_unused(own_items, float(entry["granted"]), count - actual) + [t] * overrun
            last_end = max(last_end, t)
            busy_reset = t
        st["queue"] = queue
        _write_budget(st, src, own_items, last_end, busy_until=busy_reset)
        brake._save(path, st)
    return overrun


def block(source_or_ticket: str, reason: str, *, now: Optional[float] = None) -> NoReturn:
    """Release any matching ticket, then record a brake stop (exits with code 3)."""
    src = _source_from_ticket(source_or_ticket)
    if src is not None:
        try:
            done(source_or_ticket, now=now)
        except TicketError:
            pass
        host = src.hosts[0]
    else:
        resolved = sources.source_for(source_or_ticket)
        src = resolved
        host = resolved.hosts[0] if resolved is not None else sources.extract_host(source_or_ticket)
    # where the user's yes opens the browser layer, the refusal came from that browser, so the stop holds that layer too
    in_layers = src is not None and src.browser is not None and src.browser.needs_yes
    brake.stop_site(host, reason, layer="browser" if in_layers else "reader")
    raise ValueError(f"{source_or_ticket!r} is not a braked host and cannot be stopped")


def status(source: Optional[str] = None, *, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """Return status dicts for one source or all registered sources."""
    t = time.time() if now is None else float(now)
    if source is not None:
        src = sources.source_for(source)
        if src is None:
            raise ValueError(f"Unknown source: {source!r}")
        selected = [src]
    else:
        selected = list(sources.SOURCES.values())

    out: List[Dict[str, Any]] = []
    for src in selected:
        group_name = sources.brake_key(src)
        path = brake._state_path(group_name)
        st = brake._load(path)
        stopped = st if float(st.get("stop", 0.0)) > t else brake._stop_elsewhere(group_name, t)
        queue, last_end = _housekeep(st, t)
        _, own_items, _ = _read_state_budget(st, t)
        batch_pause = src.browser.batch_pause if src.browser is not None else 0.0
        other_last, other_items, _, _, other_queue = _other_folders_budget(group_name, t, batch_pause)
        last_end = max(last_end, other_last)
        total_items = len(own_items) + len(other_items)
        q_view = [
            {
                "ticket": e["ticket"],
                "owner": e["owner"],
                "count": int(e["count"]),
                "use": str(e.get("use", "image")),
                "state": "granted" if e.get("granted") is not None else "waiting",
                "expires_at": e.get("expires"),
                "used": int(e.get("used", 0)),
            }
            for e in (queue + other_queue)
        ]
        policy, policy_text = sources.access_policy(src)
        members = sources.group_members(src)
        out.append({
            "source": src.name,
            "hosts": list(src.hosts),
            "policy": policy,
            "policy_text": policy_text,
            "policy_reason": src.ban_message,
            "group": {"name": src.group, "members": list(members)} if src.group else None,
            "uses": [asdict(u) for u in src.browser.uses] if src.browser is not None else [],
            "script_gaps": [src.request_gap, src.image_gap] if src.request_gap is not None else None,
            "browser": ({k: v for k, v in asdict(src.browser).items() if k != "more_uses"}   # listed under "uses"
                        if src.browser is not None else None),
            "stopped": (
                {"until": float(stopped["stop"]), "reason": stopped.get("duvod", "")}
                if stopped
                else None
            ),
            "items_last_hour": total_items,
            "last_batch_end": last_end if last_end > 0 else None,
            "queue": q_view,
        })
    return out
