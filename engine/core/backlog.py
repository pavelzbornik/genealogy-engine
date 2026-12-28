"""Unified prioritized agent work queue (`engine report backlog`).

Combines findings from the reasoner, quality audit, handoff report (overdue
requests and active research threads), doubtful parent links, disputed vital events, legacy backfill
records, and FamilySearch sync gaps (strictly non-living persons) into five
priority tiers (P0..P4) with JSON snapshot/diff support.
"""
from __future__ import annotations

import datetime
import shlex
import sqlite3
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Tuple

from .audit import run_audit
from .fs_bridge import fs_id_duplicates
from .reasoner import run_reasoner
from .reports import handoff_report, link_text, weak_links_report

TIERS: Tuple[str, ...] = ("P0", "P1", "P2", "P3", "P4")

TIER_LABELS: Dict[str, Dict[str, str]] = {
    "en": {
        "P0": "Critical data errors",
        "P1": "Direct ancestors, conflicts, and key links",
        "P2": "Maps, parishes, FS sync (documented), active threads, and waiting requests",
        "P3": "Missing transcriptions, scans, FS sync (other), and side duplicates",
        "P4": "Incremental extraction of older records",
    },
    "cs": {
        "P0": "Kritické chyby dat",
        "P1": "Přímí předci, rozpory a klíčové vazby",
        "P2": "Mapy, farnosti, FS (doložení), vlákna a čekající žádosti",
        "P3": "Chybějící přepisy, snímky, FS (ostatní) a boční dvojníci",
        "P4": "Postupné dovytěžování starších zápisů",
    },
}

_CRITICAL_SOFT_RULES = frozenset({
    "baptism_before_birth",
    "burial_before_death",
    "place_country_mismatch",
})

_MEDIA_CODES = frozenset({
    "missing_transcription",
    "missing_translation",
    "missing_scan",
    "missing_crop",
})


def _labels_for(locale: str) -> Dict[str, str]:
    lang = (locale or "en").split("-")[0].split("_")[0].lower()
    return TIER_LABELS.get(lang, TIER_LABELS["en"])


def build_backlog(
    con: sqlite3.Connection,
    root: str,
    *,
    today: Optional[str] = None,
    connections: bool = False,
) -> Dict[str, Any]:
    """Build a structured, prioritized backlog across all engine diagnostics."""
    items: List[Dict[str, Any]] = []
    eligible = {}
    if connections:
        from .connection_index import person_scope
        eligible, _ = person_scope(con)

    def add(
        tier: str,
        kind: str,
        key: str,
        summary: str,
        count: int = 1,
        refs: Optional[List[str]] = None,
        people: Optional[List[str]] = None,
    ) -> None:
        items.append({
            "tier": tier,
            "kind": kind,
            "key": key,
            "summary": summary,
            "count": count,
            "refs": list(refs) if refs else [],
        })
        if eligible and people:
            queries = [["connections", "person", p, "--json"] for p in people if p in eligible]
            if queries:
                items[-1]["next_queries"] = queries

    direct_anc_ids = {
        r[0]
        for r in con.execute("SELECT person_id FROM person_computed WHERE is_direct_ancestor = 1")
    }
    person_names = {r[0]: r[1] for r in con.execute("SELECT id, full_name FROM persons")}
    rec_vol = {r[0]: (r[1] or "?") for r in con.execute("SELECT id, volume_id FROM records")}
    vol_titles = {r[0]: (r[1] or r[0]) for r in con.execute("SELECT id, title FROM volumes")}

    # 1. Duplicate FamilySearch IDs -> P0
    for dup in fs_id_duplicates(con):
        fsid = dup.get("fs_id") or dup.get("familysearch_id") or "?"
        pids = dup.get("person_ids") or []
        add(
            "P0",
            "duplicate_fs_id",
            f"fs:{fsid}",
            f"Duplicate FamilySearch ID {fsid}: {', '.join(pids)}",
            refs=pids,
            people=pids,
        )

    # 2. Reasoner findings -> P0 (hard), P1 (critical soft), P2 (other soft + grouped jurisdiction)
    res = run_reasoner(con, write_results=False, only_main_component=True)
    for f in res["hard"]:
        eids = f.get("entity_ids") or []
        add(
            "P0",
            f"hard:{f['rule_id']}",
            f"hard:{f['rule_id']}:{','.join(eids)}",
            f["message"],
            refs=eids,
        )

    jm_groups: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    soft_other: List[Dict[str, Any]] = []
    for f in res["soft"]:
        rule = f["rule_id"]
        eids = f.get("entity_ids") or []
        if rule == "jurisdiction_mismatch":
            pl = next((e for e in eids if e.startswith("pl_")), "?")
            msg = f["message"]
            vol = msg.split("cites volume ", 1)[1].split(" ", 1)[0] if "cites volume " in msg else "?"
            jm_groups[(pl, vol)].append(eids[0] if eids else "?")
        elif rule in _CRITICAL_SOFT_RULES:
            add(
                "P1",
                f"soft:{rule}",
                f"soft:{rule}:{','.join(eids)}",
                f["message"],
                refs=eids,
            )
        else:
            soft_other.append(f)

    # 3. Handoff: waiting requests (>30d) and active threads with next_step -> P2
    handoff = handoff_report(con, root, today=today)

    # Doubtful parent links on the direct line -> P1. Those without any evidence can be many, so they are one P2 item.
    try:
        weak = weak_links_report(con)
    except ValueError:   # no root person, so no direct line
        weak = {"links": [], "no_evidence": []}
    for link in weak["links"]:
        behind = link["ancestors_behind"]
        depend = "1 ancestor depends on it" if behind == 1 else f"{behind} ancestors depend on it"
        add(
            "P1",
            "weak_parent_link",
            f"weak_link:{link['relationship_id']}",
            f"Weak parent link ({link['confidence']}), {depend}: {link_text(link)}",
            refs=[link["child"]["id"], link["parent"]["id"], link["relationship_id"]],
            people=[link["child"]["id"], link["parent"]["id"]],
        )
    if weak["no_evidence"]:
        add(
            "P2",
            "weak_parent_link",
            "weak_link:no_evidence",
            f"Parent links on the direct line without evidence: {len(weak['no_evidence'])}",
            count=len(weak["no_evidence"]),
            refs=[link["relationship_id"] for link in weak["no_evidence"][:20]],
            people=sorted({link[end]["id"] for link in weak["no_evidence"][:20] for end in ("child", "parent")}),
        )

    # 4. Disputed vital events -> P1
    disp_rows = con.execute(
        """
        SELECT e.id, e.kind, e.date_iso, e.conflict_note, ep.person_id
        FROM events e
        JOIN event_participants ep ON ep.event_id = e.id
        JOIN person_computed pc ON pc.person_id = ep.person_id
        WHERE e.status = 'disputed'
          AND pc.in_main_component = 1
          AND ep.role IN ('principal', 'subject', 'child')
          AND e.kind IN ('birth', 'baptism', 'death', 'burial')
        ORDER BY pc.is_direct_ancestor DESC, e.id
        """
    ).fetchall()
    for r in disp_rows:
        pid = r["person_id"]
        nm = person_names.get(pid, pid)
        note = (r["conflict_note"] or "").strip()[:110]
        note_part = f": {note}" if note else ""
        add(
            "P1",
            "disputed_vital_event",
            f"disp:{r['id']}",
            f"Disputed {r['kind']} {r['date_iso'] or '?'} for {nm} ({pid}){note_part}",
            refs=[pid, r["id"]],
            people=[pid],
        )

    # 5. FamilySearch sync backlog (strictly non-living persons in main component!)
    fs_missing = con.execute(
        """
        SELECT pc.person_id, p.full_name, pc.is_direct_ancestor,
               pc.primary_kekule, pc.derived_status, pc.birth_year
        FROM person_computed pc
        JOIN persons p ON p.id = pc.person_id
        WHERE pc.in_main_component = 1
          AND pc.is_living = 0
          AND (p.familysearch_id IS NULL OR p.familysearch_id = '')
        ORDER BY pc.is_direct_ancestor DESC,
                 pc.primary_kekule IS NULL, pc.primary_kekule,
                 pc.birth_year IS NULL, pc.birth_year,
                 pc.person_id
        """
    ).fetchall()
    fs_doc_ids: List[str] = []
    fs_other_ids: List[str] = []
    for r in fs_missing:
        if r["is_direct_ancestor"]:
            kstr = f"K{r['primary_kekule']} " if r["primary_kekule"] else ""
            bstr = f" (* {r['birth_year']})" if r["birth_year"] else ""
            add(
                "P1",
                "fs_missing_direct_ancestor",
                f"fs_anc:{r['person_id']}",
                f"Direct ancestor without FS ID: {kstr}{r['full_name']} ({r['person_id']}){bstr} [{r['derived_status']}]",
                refs=[r["person_id"]],
                people=[r["person_id"]],
            )
        elif r["derived_status"] == "doc":
            fs_doc_ids.append(r["person_id"])
        else:
            fs_other_ids.append(r["person_id"])

    # 6. Full quality audit (main-only)
    aud = run_audit(con, root, main_only=True)
    extraction_by_code: Counter = Counter()
    media_by_code_vol: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    p2_audit: List[Tuple[str, str, str, List[str]]] = []
    p3_dups: List[Tuple[str, str, List[str]]] = []

    for f in aud["findings"]:
        sev = f["severity"]
        cat = f["category"]
        code = f["code"]
        eids = f.get("entity_ids") or []
        if sev == "error":
            if code == "duplicate_familysearch_id":
                continue  # already emitted above as duplicate_fs_id
            add("P0", f"audit_error:{cat}/{code}", f"err:{code}:{','.join(eids)}", f["message"], refs=eids)
            continue
        if sev == "info":
            continue
        if code == "ancestor_without_record":
            pid = eids[0] if eids else "?"
            add(
                "P1",
                code,
                f"anc:{pid}",
                f"Documented direct ancestor without record: {person_names.get(pid, pid)} ({pid})",
                refs=eids,
                people=[pid],
            )
        elif code == "conflicting_parent":
            add("P1", code, f"parent:{','.join(eids)}", f["message"], refs=eids, people=eids[:2])
        elif code == "missing_coordinates":
            add("P1", code, f"place_coord:{','.join(eids)}", f["message"], refs=eids)
        elif code == "candidate_duplicate":
            is_anc = any(e in direct_anc_ids for e in eids)
            label = " x ".join(f"{person_names.get(e, e)} ({e})" for e in eids)
            if is_anc:
                add("P1", "duplicate_direct_ancestor", f"dup:{','.join(eids)}", f"Possible duplicate: {label}", refs=eids, people=eids)
            else:
                p3_dups.append((f"dup:{','.join(eids)}", f"Possible duplicate: {label}", eids))
        elif code == "address_far_from_place":
            p2_audit.append((code, f"addr_far:{','.join(eids)}", f["message"], eids))
        elif code == "address_without_coordinates":
            aid = eids[0] if eids else f["message"]
            p2_audit.append((code, f"addr_coord:{','.join(eids)}", f"Address without coordinates: {aid}", eids))
        elif code == "missing_url":
            p2_audit.append((code, f"url:{','.join(eids)}", f["message"], eids))
        elif code in _MEDIA_CODES:
            rid = eids[0] if eids else "?"
            vol = rec_vol.get(rid, "?")
            media_by_code_vol[(code, vol)].append(rid)
        elif cat == "extraction" or code == "address_without_evidence":
            extraction_by_code[code] += 1

    # Emit P2 items in deterministic priority order
    for f in soft_other:
        eids = f.get("entity_ids") or []
        add("P2", f"soft:{f['rule_id']}", f"soft:{f['rule_id']}:{','.join(eids)}", f["message"], refs=eids)
    for code, key, msg, eids in p2_audit:
        add("P2", code, key, msg, refs=eids)
    for (pl, vol), eids in sorted(jm_groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        add(
            "P2",
            "jurisdiction_mismatch",
            f"jm:{pl}:{vol}",
            f"Parish mismatch: {pl} x {vol} ({len(eids)} events)",
            count=len(eids),
            refs=[pl, vol],
        )
    for rq in handoff.get("overdue_requests") or []:
        item_ids = ", ".join(rq.get("item_ids") or [])
        suffix = f", items: {item_ids}" if item_ids else ""
        add(
            "P2",
            "overdue_request",
            f"req:{rq['id']}",
            f"Awaiting reply (>30d): {rq['id']} -> {rq['source_id']} (sent {rq['sent_date']}{suffix})",
            refs=[rq["id"]],
        )
    for item in handoff.get("in_progress") or []:
        if item.get("next_step"):
            add(
                "P2",
                "research_next_step",
                f"res:{item['id']}",
                f"{item['id']}: {item['title']} -> {item['next_step'][:120]}",
                refs=[item["id"]],
            )
    if fs_doc_ids:
        add(
            "P2",
            "fs_missing_documented",
            "fs:documented",
            f"Documented non-living persons in main component without FS ID: {len(fs_doc_ids)}",
            count=len(fs_doc_ids),
            refs=fs_doc_ids[:20],
            people=fs_doc_ids[:20],
        )

    # Emit P3 items: media grouped by volume, side duplicates, legacy backfill, other FS missing
    for (code, vol), rids in sorted(media_by_code_vol.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        vtitle = vol_titles.get(vol, vol)
        add(
            "P3",
            code,
            f"media:{code}:{vol}",
            f"{code}: {vol} ({vtitle}) — {len(rids)} records",
            count=len(rids),
            refs=rids[:10],
        )
    for key, msg, eids in p3_dups:
        add("P3", "duplicate_side", key, msg, refs=eids, people=eids)

    bf_cnt = con.execute(
        "SELECT COUNT(*) FROM records WHERE extraction_state = 'legacy_backfill'"
    ).fetchone()[0]
    if bf_cnt:
        add(
            "P3",
            "legacy_backfill",
            "bf:all",
            f"Legacy records awaiting backfill/linking: {bf_cnt}",
            count=bf_cnt,
        )
    if fs_other_ids:
        add(
            "P3",
            "fs_missing_other",
            "fs:other",
            f"Other non-living persons in main component without FS ID (mh/prob/fam): {len(fs_other_ids)}",
            count=len(fs_other_ids),
            refs=fs_other_ids[:20],
            people=fs_other_ids[:20],
        )

    # Emit P4 items: bulk extraction codes
    for code, cnt in extraction_by_code.most_common():
        add("P4", code, f"ext:{code}", f"Bulk extraction ({code}): {cnt} items", count=cnt)

    summary: Dict[str, Any] = {}
    en_labels = TIER_LABELS["en"]
    for t in TIERS:
        t_items = [x for x in items if x["tier"] == t]
        by_kind: Counter = Counter()
        for x in t_items:
            by_kind[x["kind"]] += x["count"]
        summary[t] = {
            "label": en_labels[t],
            "groups": len(t_items),
            "total_units": sum(x["count"] for x in t_items),
            "by_kind": dict(by_kind.most_common()),
        }

    return {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "summary": summary,
        "items": items,
    }


def format_backlog(
    data: Dict[str, Any],
    *,
    tier: Optional[str] = None,
    kind: Optional[str] = None,
    limit: int = 10,
    locale: str = "en",
) -> str:
    """Format a backlog payload as human-readable plain text."""
    lang = (locale or "en").split("-")[0].split("_")[0].lower()
    is_cs = lang == "cs"
    labels = _labels_for(locale)
    tiers = (tier,) if tier else TIERS

    lines: List[str] = [
        "=== BACKLOG PRÁCE PRO AGENTA ===" if is_cs else "=== AGENT WORK BACKLOG ==="
    ]
    matched_any = False
    for t in tiers:
        t_items = [
            x for x in data.get("items") or []
            if x["tier"] == t and (not kind or x["kind"] == kind)
        ]
        if kind and not t_items:
            continue
        matched_any = True
        s = data["summary"][t]
        label = labels[t]
        if kind:
            units = sum(x["count"] for x in t_items)
            if is_cs:
                lines.append(f"\n[{t}] {label} (filtr kind={kind}) — {len(t_items)} položek ({units} výskytů)")
            else:
                lines.append(f"\n[{t}] {label} (filter kind={kind}) — {len(t_items)} items ({units} units)")
        else:
            if is_cs:
                lines.append(f"\n[{t}] {label} — {s['groups']} položek ({s['total_units']} výskytů)")
            else:
                lines.append(f"\n[{t}] {label} — {s['groups']} items ({s['total_units']} units)")
            if s.get("by_kind"):
                breakdown = ", ".join(f"{k}: {v}" for k, v in s["by_kind"].items())
                lines.append(f"  {'Rozpad' if is_cs else 'Breakdown'}: {breakdown}")
        for x in t_items[:limit]:
            lines.append(f"  - {x['summary']}")
            lines.extend("    engine " + shlex.join(q) for q in x.get("next_queries", []))
        if len(t_items) > limit:
            rem = len(t_items) - limit
            if is_cs:
                lines.append(f"  … a dalších {rem} položek v {t}")
            else:
                lines.append(f"  ... and {rem} more items in {t}")

    if kind and not matched_any:
        lines.append(f"\n{'Žádné položky pro' if is_cs else 'No items matching'} kind={kind}.")
    return "\n".join(lines)


def diff_backlog(prev: Dict[str, Any], curr: Dict[str, Any]) -> Dict[str, Any]:
    """Compute tier and per-kind deltas between two backlog snapshots."""
    tiers_out: Dict[str, Any] = {}
    for t in TIERS:
        ps = prev.get("summary", {}).get(t) or {}
        cs = curr.get("summary", {}).get(t) or {}
        p_units = int(ps.get("total_units") or 0)
        c_units = int(cs.get("total_units") or 0)
        p_kinds = ps.get("by_kind") or {}
        c_kinds = cs.get("by_kind") or {}
        kind_deltas: Dict[str, int] = {}
        for k in sorted(set(p_kinds) | set(c_kinds)):
            d = int(c_kinds.get(k) or 0) - int(p_kinds.get(k) or 0)
            if d != 0:
                kind_deltas[k] = d
        tiers_out[t] = {
            "before": p_units,
            "after": c_units,
            "delta": c_units - p_units,
            "by_kind_delta": kind_deltas,
        }

    prev_keys = {x["key"] for x in prev.get("items") or []}
    curr_keys = {x["key"] for x in curr.get("items") or []}
    return {
        "tiers": tiers_out,
        "resolved_keys": sorted(prev_keys - curr_keys),
        "added_keys": sorted(curr_keys - prev_keys),
    }


def format_backlog_diff(diff: Dict[str, Any], *, locale: str = "en") -> str:
    """Format a backlog diff payload as plain text."""
    lang = (locale or "en").split("-")[0].split("_")[0].lower()
    is_cs = lang == "cs"
    lines = ["=== ROZDÍL BACKLOGU ===" if is_cs else "=== BACKLOG DIFF ==="]
    for t in TIERS:
        info = diff["tiers"][t]
        delta = info["delta"]
        sign = "+" if delta > 0 else ""
        lines.append(f"  {t}: {info['before']} -> {info['after']} ({sign}{delta})")
        if info["by_kind_delta"]:
            parts = [
                f"{k}: {'+' if d > 0 else ''}{d}"
                for k, d in info["by_kind_delta"].items()
            ]
            lines.append(f"      {', '.join(parts)}")
    resolved = diff.get("resolved_keys") or []
    added = diff.get("added_keys") or []
    if is_cs:
        lines.append(f"  Vyřešeno skupin: {len(resolved)}, přibylo skupin: {len(added)}")
    else:
        lines.append(f"  Resolved groups: {len(resolved)}, added groups: {len(added)}")
    return "\n".join(lines)
