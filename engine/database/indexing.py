"""Write working text and refresh the separate visitor search corpus."""
from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any, Dict, List


# Let unicode61 remove accents, preserving letters that ASCII encoding would drop.
_SEARCH_LETTERS = str.maketrans({"ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "ß": "ss", "ẞ": "SS"})


def fold_search(text):
    return (text or "").translate(_SEARCH_LETTERS)


def index_text(con, kind, key, path, title, body):
    # Keep display text out of ranking. Only ß changes length in the indexed copy.
    body = body or ""
    folded = fold_search(body)
    con.execute("INSERT INTO search_fts VALUES (?,?,?,?,?,?,?)",
                (kind, key, path, title, folded, body if folded != body else None, fold_search(title)))


_VISITOR_COLUMNS = "entity_type, entity_id, title, body, original, title_terms"
_VISITOR_KINDS = frozenset({"persons", "organizations", "events", "relationships", "records", "volumes", "project",
                            "story", "research"})


def refresh_visitor_search(con, kinds):
    """Update the visitors' search index, writing only the rows that differ.

    Indexing the text again is the slow part, and one changed record can hide or show any other row. So the rows are
    worked out in a plain table and then compared with the index. Log entries stay as `logs.sync_logs` left them.
    """
    if not kinds & _VISITOR_KINDS:
        return
    con.execute(f"CREATE TEMP TABLE visitor_new AS SELECT {_VISITOR_COLUMNS} FROM visitor_fts WHERE entity_type <> 'log'")
    try:
        con.execute("CREATE INDEX temp.visitor_new_id ON visitor_new(entity_type, entity_id)")
        _build_visitor_search(con, kinds)
        missing = Counter(tuple(row) for row in con.execute(f"SELECT {_VISITOR_COLUMNS} FROM visitor_new"))
        stale = []
        for rowid, *row in con.execute(
                f"SELECT rowid, {_VISITOR_COLUMNS} FROM visitor_fts WHERE entity_type <> 'log'"):
            if missing[tuple(row)] > 0:
                missing[tuple(row)] -= 1
            else:
                stale.append((rowid,))
        con.executemany("DELETE FROM visitor_fts WHERE rowid = ?", stale)
        con.executemany("INSERT INTO visitor_fts VALUES (?,?,?,?,?,?)", list(missing.elements()))
    finally:
        con.execute("DROP TABLE IF EXISTS temp.visitor_new")


def _build_visitor_search(con, kinds):
    """Bring the plain table `visitor_new` up to date with the changed kinds."""
    # FTS5 rank uses corpus-wide statistics. Keep working text out of the corpus entirely.
    # logs.sync_logs copies the log entries it writes.
    from ..core.organizations import sensitive_organization_policy
    from ..core.restricted import hidden_ids

    restricted = hidden_ids(con)
    # Relatives and records decide who counts as living, and the project whether the site shows them.
    who_shows = {"persons", "events", "relationships", "records", "volumes", "project"}

    def leave_out(entity_type, ids):
        con.executemany("DELETE FROM visitor_new WHERE entity_type = ? AND entity_id = ?", [(entity_type, i) for i in ids])

    proj_row = con.execute("SELECT value FROM _meta WHERE key = 'project_json'").fetchone()
    proj = json.loads(proj_row[0]) if proj_row and proj_row[0] else {}
    lp = proj.get("living_policy") if isinstance(proj, dict) and isinstance(proj.get("living_policy"), dict) else {}
    show_on_web = lp.get("show_on_web") is True
    sens_policy = sensitive_organization_policy(lp)
    hidden_cats = sorted(k for k, v in sens_policy.items() if v != "show")

    if kinds & who_shows:  # an event decides which notes give a restricted year
        con.execute("DELETE FROM visitor_new WHERE entity_type = 'person'")
        con.execute(
            "INSERT INTO visitor_new SELECT entity_type, entity_id, title, body, original, title_terms "
            "FROM search_fts WHERE entity_type = 'person'",
        )
        if restricted:
            leave_out("person", restricted.persons)
            con.executemany("UPDATE visitor_new SET body = title_terms, original = NULL WHERE entity_type = 'person' AND entity_id = ?",
                            [(pid,) for pid in restricted.quiet_persons])

    # A relationship can change who counts as living.
    if kinds & {"organizations", "events", "persons", "relationships", "records", "volumes", "project"}:
        hidden_cat_sql = (
            "o.sensitive_category IN (" + ",".join("?" for _ in hidden_cats) + ")"
            if hidden_cats else "0"
        )
        # Refresh records: omit records that back any hidden living sensitive-org event
        # and have no deceased participant on any non-superseded event citing them,
        # EXCEPT election candidacy records whose party facts live in structured extra_json
        # (their stored title/body is neutral, so the candidacy itself stays searchable).
        from ..core.election_party import (
            extract_election_party,
            format_election_party_summary,
            format_election_party_title,
        )
        ep_records: Dict[str, Dict[str, Any]] = {}
        for rid_ep, exj_ep in con.execute("SELECT id, extra_json FROM records WHERE extra_json LIKE '%election_party%'"):
            ep_obj = extract_election_party(exj_ep)
            if ep_obj is not None:
                ep_records[rid_ep] = ep_obj

        ep_id_sql = (
            "f.entity_id IN (" + ",".join("?" for _ in ep_records) + ")"
            if ep_records else "0"
        )
        con.execute("DELETE FROM visitor_new WHERE entity_type = 'record'")
        con.execute(
            f"""INSERT INTO visitor_new
                SELECT f.entity_type, f.entity_id, f.title, f.body, f.original, f.title_terms
                FROM search_fts f
                WHERE f.entity_type = 'record'
                  AND NOT (
                    EXISTS (
                      SELECT 1 FROM event_evidence ee
                      JOIN events e ON e.id = ee.event_id
                      JOIN organizations o ON o.id = e.organization_id
                      WHERE ee.record_id = f.entity_id AND e.status <> 'superseded'
                        AND ({hidden_cat_sql})
                        AND NOT (({ep_id_sql}) AND lower(trim(COALESCE(o.sensitive_category, ''))) = 'party')
                        AND EXISTS (
                          SELECT 1 FROM event_participants ep
                          LEFT JOIN person_computed pc ON pc.person_id = ep.person_id
                          WHERE ep.event_id = e.id AND COALESCE(pc.is_living, 1) = 1
                        )
                        AND NOT EXISTS (
                          SELECT 1 FROM event_participants ep
                          LEFT JOIN person_computed pc ON pc.person_id = ep.person_id
                          WHERE ep.event_id = e.id AND COALESCE(pc.is_living, 1) = 0
                        )
                    )
                    AND NOT EXISTS (
                      SELECT 1 FROM event_evidence ee
                      JOIN events e ON e.id = ee.event_id
                      JOIN event_participants ep ON ep.event_id = e.id
                      LEFT JOIN person_computed pc ON pc.person_id = ep.person_id
                      WHERE ee.record_id = f.entity_id AND e.status <> 'superseded'
                        AND COALESCE(pc.is_living, 1) = 0
                    )
                  )""",
            hidden_cats + list(ep_records.keys()),
        )
        # Enrich the rows of visible election_party records (when party is shown, or a participant is deceased).
        party_hidden = "party" in hidden_cats
        for rid_ep, ep_obj in ep_records.items():
            if party_hidden:
                has_dead = con.execute(
                    """SELECT 1 FROM event_evidence ee
                       JOIN events e ON e.id = ee.event_id
                       JOIN event_participants ep ON ep.event_id = e.id
                       LEFT JOIN person_computed pc ON pc.person_id = ep.person_id
                       WHERE ee.record_id = ? AND e.status <> 'superseded'
                         AND COALESCE(pc.is_living, 1) = 0
                       LIMIT 1""",
                    (rid_ep,),
                ).fetchone()
                if not has_dead:
                    continue
            row_fts = con.execute(
                "SELECT title, body, original FROM visitor_new WHERE entity_type='record' AND entity_id=?",
                (rid_ep,),
            ).fetchone()
            if not row_fts:
                continue
            new_title = format_election_party_title(row_fts[0] or "", ep_obj)
            orig_body = row_fts[2] if row_fts[2] is not None else (row_fts[1] or "")
            new_body = format_election_party_summary(orig_body, ep_obj)
            folded_body = fold_search(new_body)
            con.execute("DELETE FROM visitor_new WHERE entity_type='record' AND entity_id=?", (rid_ep,))
            con.execute(
                "INSERT INTO visitor_new VALUES ('record', ?, ?, ?, ?, ?)",
                (rid_ep, new_title, folded_body, new_body if folded_body != new_body else None, fold_search(new_title)),
            )

        # Refresh organizations: omit organisations referenced exclusively by hidden living/private roles.
        con.execute("DELETE FROM visitor_new WHERE entity_type = 'organization'")
        if show_on_web:
            # When living people are shown on web, only hidden sensitive categories hide living members.
            con.execute(
                f"""INSERT INTO visitor_new
                    SELECT f.entity_type, f.entity_id, f.title, f.body, f.original, f.title_terms
                    FROM search_fts f
                    JOIN organizations o ON o.id = f.entity_id
                    WHERE f.entity_type = 'organization'
                      AND (
                        NOT EXISTS (
                          SELECT 1 FROM events e WHERE e.organization_id = f.entity_id AND e.status <> 'superseded'
                        )
                        OR NOT ({hidden_cat_sql})
                        OR EXISTS (
                          SELECT 1
                          FROM events e
                          JOIN event_participants ep ON ep.event_id = e.id
                          JOIN persons p ON p.id = ep.person_id
                          LEFT JOIN person_computed pc ON pc.person_id = p.id
                          WHERE e.organization_id = f.entity_id
                            AND e.status <> 'superseded'
                            AND COALESCE(pc.is_living, 1) = 0
                            AND COALESCE(NULLIF(LOWER(TRIM(p.privacy)), ''), 'default') = 'default'
                        )
                        OR EXISTS (
                          SELECT 1 FROM events e
                          WHERE e.organization_id = f.entity_id AND e.status <> 'superseded'
                            AND NOT EXISTS (SELECT 1 FROM event_participants ep WHERE ep.event_id = e.id)
                        )
                      )""",
                hidden_cats,
            )
        else:
            # When show_on_web is false, omit organisations referenced exclusively by living/private persons or private records.
            con.execute(
                """INSERT INTO visitor_new
                   SELECT f.entity_type, f.entity_id, f.title, f.body, f.original, f.title_terms
                   FROM search_fts f
                   WHERE f.entity_type = 'organization'
                     AND (
                       NOT EXISTS (
                         SELECT 1 FROM events e WHERE e.organization_id = f.entity_id AND e.status <> 'superseded'
                       )
                       OR EXISTS (
                         SELECT 1
                         FROM events e
                         JOIN event_participants ep ON ep.event_id = e.id
                         JOIN persons p ON p.id = ep.person_id
                         LEFT JOIN person_computed pc ON pc.person_id = p.id
                         WHERE e.organization_id = f.entity_id
                           AND e.status <> 'superseded'
                           AND COALESCE(pc.is_living, 1) = 0
                           AND COALESCE(NULLIF(LOWER(TRIM(p.privacy)), ''), 'default') = 'default'
                           AND (
                             NOT EXISTS (SELECT 1 FROM event_evidence ee WHERE ee.event_id = e.id AND ee.record_id IS NOT NULL)
                             OR EXISTS (
                               SELECT 1 FROM event_evidence ee JOIN records r ON r.id = ee.record_id
                               WHERE ee.event_id = e.id AND COALESCE(r.private, 0) = 0
                             )
                           )
                       )
                     )"""
            )
        # Before the news, which drop an item that links to a record or organisation left out here.
        if restricted:
            leave_out("record", restricted.records | restricted.blank_records)
            leave_out("organization", restricted.organizations)
    if kinds & {"story", "organizations", "events", "persons", "relationships", "records", "volumes", "project"}:
        con.execute("DELETE FROM visitor_new WHERE entity_type = 'story'")
        con.execute(
            "INSERT INTO visitor_new SELECT entity_type, entity_id, title, body, original, title_terms "
            "FROM search_fts WHERE entity_type = 'story' AND entity_id NOT IN ('data/novinky.md', 'data/news.md')"
        )
        news_rows = con.execute(
            "SELECT path, title, body FROM stories WHERE path IN ('data/novinky.md', 'data/news.md')"
        ).fetchall()
        if news_rows:
            hidden_rids = {
                r[0] for r in con.execute(
                    "SELECT id FROM records WHERE COALESCE(private, 0) = 0 AND id NOT IN "
                    "(SELECT entity_id FROM visitor_new WHERE entity_type = 'record')"
                )
            }
            hidden_org_slugs = set()
            for oid, slug in con.execute(
                "SELECT id, slug FROM organizations WHERE id NOT IN "
                "(SELECT entity_id FROM visitor_new WHERE entity_type = 'organization')"
            ):
                if oid:
                    hidden_org_slugs.add(oid)
                    if oid.startswith("org_"):
                        hidden_org_slugs.add(oid[4:])
                if slug:
                    hidden_org_slugs.add(slug)
            url_pol = proj.get("url_policy") if isinstance(proj, dict) and isinstance(proj.get("url_policy"), dict) else {}
            rec_prefs = sorted({url_pol.get("record_prefix") or "/zdroj/", "/zdroj/", "/acte/", "/source/", "/record/"})
            org_prefs = sorted({url_pol.get("organization_prefix") or "/organizace/", "/organizace/", "/organisation/", "/organization/"})
            rec_link_re = re.compile(r"\((?:" + "|".join(re.escape(p) for p in rec_prefs) + r")([^/)]+)/?\)")
            org_link_re = re.compile(r"\((?:" + "|".join(re.escape(p) for p in org_prefs) + r")([^/)]+)/?\)")

            def _news_block_hidden(block: str) -> bool:
                if any(m.group(1) in hidden_rids for m in rec_link_re.finditer(block)):
                    return True
                if any(m.group(1) in hidden_org_slugs for m in org_link_re.finditer(block)):
                    return True
                return False

            for npath, ntitle, nbody in news_rows:
                raw_text = (nbody or "").lstrip("\ufeff").replace("\r\n", "\n")
                out_lines: List[str] = []
                cur_item: List[str] = []

                def _flush_news():
                    if not cur_item:
                        return
                    joined = "\n".join(cur_item)
                    cur_item.clear()
                    if not _news_block_hidden(joined):
                        out_lines.append(joined)

                for line in raw_text.split("\n"):
                    s = line.strip()
                    if not s or s.startswith("# ") or s.startswith("## "):
                        _flush_news()
                        out_lines.append(line)
                    elif re.match(r"^[-*]\s+", s):
                        _flush_news()
                        cur_item.append(line)
                    else:
                        cur_item.append(line)
                _flush_news()
                filtered_body = "\n".join(out_lines)
                folded_body = fold_search(filtered_body)
                con.execute(
                    "INSERT INTO visitor_new VALUES (?,?,?,?,?,?)",
                    (
                        "story",
                        npath,
                        ntitle or npath,
                        folded_body,
                        filtered_body if folded_body != filtered_body else None,
                        fold_search(ntitle or npath),
                    ),
                )
    if kinds & ({"research"} | who_shows):
        con.execute("DELETE FROM visitor_new WHERE entity_type = 'research'")
        # Read the final rows after legacy duplicate IDs have been resolved.
        for key, title, raw in con.execute(
            "SELECT id, public_title, extra_json FROM research_items WHERE public_flag = 1 ORDER BY id"
        ):
            extra = json.loads(raw)
            step = extra.get("public_remaining") if isinstance(extra, dict) else None
            body = title + (" " + step if isinstance(step, str) and step.strip() else "")
            folded = fold_search(body)
            con.execute("INSERT INTO visitor_new VALUES ('research', ?, ?, ?, ?, ?)",
                        (key, title, folded, body if folded != body else None, fold_search(title)))
        if restricted:
            leave_out("research", restricted.research_items)
