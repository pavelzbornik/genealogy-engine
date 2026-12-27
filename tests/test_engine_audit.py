"""Audit checks: graph, duplicates, godparents, references, research/content, links and the web crawler."""
from __future__ import annotations

import http.server
import json
import sqlite3
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core.audit import (
    check_cardinality_and_conflicts,
    check_duplicates,
    check_links,
    check_recurring_godparents,
    check_references_and_media,
    check_research_and_content,
)
from engine.core.db import SCHEMA_SQL


def _memory_db():
    con = sqlite3.connect(":memory:")
    con.executescript(SCHEMA_SQL)
    return con


def test_graph_reports_generic_parent_overflow_and_implex():
    con = _memory_db()
    for i in range(3):
        con.execute(
            "INSERT INTO relationships (id,kind,from_person_id,to_person_id,role,source_file) "
            "VALUES (?, 'parent_child', ?, 'child', '', '')",
            (str(i), str(i)),
        )
    con.execute("INSERT INTO person_computed (person_id,all_kekules_json) VALUES ('ancestor','[4,6]')")
    findings = check_cardinality_and_conflicts(con)
    assert {f.code for f in findings} >= {"too_many_parents", "implex"}


def test_graph_reports_disputed_and_duplicate_links_without_counting_same_parent_twice():
    con = _memory_db()
    for ident, parent, status in [("1", "a", "accepted"), ("2", "a", "accepted"),
                                  ("3", "b", "accepted"), ("4", "c", "disputed")]:
        con.execute(
            "INSERT INTO relationships (id,kind,from_person_id,to_person_id,role,status,source_file) "
            "VALUES (?, 'parent_child', ?, 'child', '', ?, '')",
            (ident, parent, status),
        )
    codes = {f.code for f in check_cardinality_and_conflicts(con)}
    assert "too_many_parents" not in codes
    assert {"conflicting_parent", "duplicate_relationship"} <= codes


def test_empty_graph_has_no_findings():
    assert check_cardinality_and_conflicts(_memory_db()) == []


def test_duplicates_match_names_and_dates_but_skip_linked_people():
    con = _memory_db()
    for pid, given, surname, year, fs in [("a", "Jan", "Novák", 1800, "FS-1"),
                                          ("b", "Jan", "Novak", 1802, "FS-1"),
                                          ("c", "Josef", "Novák", 1801, None),
                                          ("d", "Jan", "Novák", 1800, None)]:
        con.execute(
            "INSERT INTO persons (id,given_name,surname,familysearch_id,source_file) VALUES (?,?,?,?,?)",
            (pid, given, surname, fs, ""),
        )
        con.execute("INSERT INTO person_computed (person_id,birth_year) VALUES (?,?)", (pid, year))
    con.execute(
        "INSERT INTO relationships (id,kind,from_person_id,to_person_id,role,source_file) "
        "VALUES ('r','parent_child','a','d','','')"
    )
    findings = check_duplicates(con)
    assert any(f.code == "candidate_duplicate" and f.entity_ids == ["a", "b"] for f in findings)
    assert not any(f.code == "candidate_duplicate" and f.entity_ids == ["a", "d"] for f in findings)
    assert not any(f.code == "candidate_duplicate" and "c" in f.entity_ids for f in findings)
    assert any(f.code == "duplicate_familysearch_id" and set(f.entity_ids) == {"a", "b"} for f in findings)


def test_two_persons_with_one_page_address_are_an_error():
    con = _memory_db()
    for ident, slug in [("a", "jan-novak"), ("b", "jan-novak"), ("c", "jan-novak-2"), ("d", None), ("e", None),
                        ("f", ""), ("g", ""), ("petr-maly", "petr-maly"), ("h", "c")]:
        con.execute("INSERT INTO persons (id, slug, full_name, source_file) VALUES (?, ?, ?, 't')", (ident, slug, ident))
    findings = [f for f in check_duplicates(con) if f.code == "duplicate_person_slug"]
    assert [(f.severity, f.entity_ids) for f in findings] == [("error", ["c", "h"]), ("error", ["a", "b"])]


def test_missing_references_and_record_media_are_reported(tmp_path):
    con = _memory_db()
    con.execute("INSERT INTO records (id,volume_id,source_file) VALUES ('r','missing','')")
    con.execute("INSERT INTO person_records (person_id,record_id,via) VALUES ('missing','r','test')")
    findings = check_references_and_media(con, tmp_path)
    assert {"missing_volume", "missing_person", "missing_url", "missing_crop",
            "missing_scan", "missing_transcription", "missing_translation"} <= {f.code for f in findings}


def test_recurring_godparents_from_transcriptions_and_participants():
    con = _memory_db()
    # The godparent parser reads the Czech role labels used in transcriptions.
    con.execute("INSERT INTO records (id, orig_text, source_file) VALUES ('r1', '[Kmotr] Jan Novák, farmer', 't')")
    con.execute("INSERT INTO records (id, orig_text, source_file) VALUES ('r2', '[Kmotři] Jan Novak a Marie Malá, Horní Lhota', 't')")
    con.execute("INSERT INTO records (id, orig_text, source_file) VALUES ('r3', '[Svědek] Petr Král', 't')")
    con.execute("INSERT INTO persons (id, full_name, source_file) VALUES ('gp1', 'Petr Král', 't')")
    con.execute("INSERT INTO events (id, kind, source_file) VALUES ('e1', 'marriage', 't')")
    con.execute("INSERT INTO event_participants (event_id, person_id, role, source_file) VALUES ('e1', 'gp1', 'witness', 't')")
    con.execute("INSERT INTO event_evidence (event_id, record_id, source_file) VALUES ('e1', 'r2', 't')")
    msgs = [f.message for f in check_recurring_godparents(con)]
    assert any("Jan Novák" in m and "2 records" in m for m in msgs)
    assert any("Petr Král" in m and "2 records" in m for m in msgs)
    assert not any("Marie Malá" in m for m in msgs)


def test_research_content_historical_events_and_sensitive_text(tmp_path):
    con = _memory_db()
    proj = {
        "lineages": [
            {"slug": "novakovi", "name": "Novákovi", "legacy_k": 8},
            {"slug": "novakovi", "name": "Novákovi", "legacy_k": 8},
        ],
        "citlive_schvaleno": ["povolený dluh v kronice"],
    }
    con.execute("INSERT INTO _meta (key, value) VALUES ('project_json', ?)", (json.dumps(proj),))
    con.execute("INSERT INTO research_items (id, title, status, source_file) VALUES ('ri1', '', 'bad_status', 't')")
    con.execute(
        "INSERT INTO research_events (id, item_ids_json, event_date, source_file) "
        "VALUES ('re1', '[\"ri1\"]', 'not-a-date', 't')"
    )
    # The sensitive-text scanner matches Czech terms (rozvod = divorce, dluh = debt, nemanželské = illegitimate).
    con.execute("INSERT INTO stories (path, title, body, source_file) VALUES ('data/stories/unknown.md', 'Title', 'Text o rozvodu.', 't')")
    con.execute("INSERT INTO persons (id, full_name, notes, source_file) VALUES ('p1', 'Living Person', 'Měl rozvod roku 1990.', 't')")
    con.execute("INSERT INTO person_computed (person_id, birth_year, is_living) VALUES ('p1', 1960, 1)")
    # A negated term and an approved phrase are not reported.
    con.execute(
        "INSERT INTO persons (id, full_name, notes, source_file) "
        "VALUES ('p2', 'Negated', 'Nikdy neměl dluh a povolený dluh v kronice.', 't')"
    )
    con.execute("INSERT INTO person_computed (person_id, birth_year, is_living) VALUES ('p2', 1960, 1)")
    # Old ancestors are out of the scan's range.
    con.execute("INSERT INTO persons (id, full_name, notes, source_file) VALUES ('p3', 'Ancestor 1700', 'Nemanželské dítě 1700.', 't')")
    con.execute(
        "INSERT INTO person_computed (person_id, primary_kekule, is_direct_ancestor, derived_status, birth_year) "
        "VALUES ('p3', 64, 1, 'doc', 1700)"
    )
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / "udalosti.json").write_text(
        json.dumps([{"nazev": "War", "od": 1918, "do": 1914, "druh": "unknown", "veta": "  ", "rody": ["other"]}]),
        encoding="utf-8",
    )
    findings = check_research_and_content(con, tmp_path)
    codes = {f.code for f in findings}
    assert {
        "research_missing_title",
        "research_invalid_status",
        "research_invalid_date",
        "duplicate_lineage_slug",
        "duplicate_lineage_name",
        "story_unknown_lineage",
        "deep_lineage_without_story",
        "udalost_invalid_range",
        "udalost_invalid_kind",
        "udalost_empty_veta",
        "udalost_unknown_rod",
        "sensitive_text",
    } <= codes
    sensitive_ids = {f.entity_ids[0] for f in findings if f.code == "sensitive_text"}
    assert "p1" in sensitive_ids and "data/stories/unknown.md" in sensitive_ids
    assert "p2" not in sensitive_ids and "p3" not in sensitive_ids


def test_audit_cli_sections_strict_and_clean_fixture(tmp_path, capsys):
    db_path = tmp_path / "engine.sqlite"
    con = sqlite3.connect(str(db_path))
    con.executescript(SCHEMA_SQL)
    con.execute("INSERT INTO persons (id, full_name, source_file) VALUES ('p1', 'Jan Novák', 't')")
    con.execute("INSERT INTO person_computed (person_id, in_main_component) VALUES ('p1', 1)")
    con.execute("INSERT INTO documents (id, caption, source_file) VALUES ('doc1', '', 't')")
    con.commit()
    con.close()

    before = db_path.read_bytes()
    # Warnings only: exit 0 normally, exit 1 with --strict.
    rc_normal = main(["--root", str(tmp_path), "--db", str(db_path), "audit", "--no-sync", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert rc_normal == 0
    assert payload["summary"]["error"] == 0
    assert payload["summary"]["warning"] >= 2
    assert db_path.read_bytes() == before

    rc_strict = main(["--root", str(tmp_path), "--db", str(db_path), "audit", "--no-sync", "--strict", "--section", "media"])
    capsys.readouterr()
    assert rc_strict == 1

    rc_clean = main(["--root", str(tmp_path), "--db", str(db_path), "audit", "--no-sync", "--strict", "--section", "graph"])
    capsys.readouterr()
    assert rc_clean == 0


def test_audit_links_detects_broken_person_url_with_suggestion(tmp_path):
    con = _memory_db()
    con.execute("INSERT INTO persons (id, slug, full_name, source_file) VALUES ('I900001', 'jan-novak', 'Jan Novák', 't')")
    con.execute("INSERT INTO records (id, source_file) VALUES ('rec1', 't')")
    con.execute(
        "INSERT INTO stories (path, title, body, source_file) VALUES ('data/news.md', 'News', "
        "'See [Jan](/relative/jan-novak-1956/), [valid](/record/rec1/) and [ok](/news/).', 't')"
    )
    findings = check_links(con, tmp_path)
    assert len(findings) == 1
    assert findings[0].code == "broken_internal_link"
    assert "/relative/jan-novak-1956/" in findings[0].message
    assert "/relative/jan-novak/" in findings[0].message


def _html_handler(pages):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path in pages:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(pages[self.path])
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *args):
            pass

    return Handler


def test_web_check_crawls_and_compares_local_http_servers(capsys):
    legacy = _html_handler({
        "/": b"<a href='/news/'>News</a><a href='/relative/jan-novak-1956/'>J</a>",
        "/news/": b"<a href='/relative/jan-novak-1956/'>J</a>",
        "/relative/jan-novak-1956/": b"<h1>Jan</h1>",
    })
    new = _html_handler({
        "/": b"<a href='/news/'>News</a>",
        "/news/": b"<a href='/relative/jan-novak-1956/'>J</a>",
    })
    srv_leg = http.server.ThreadingHTTPServer(("127.0.0.1", 0), legacy)
    srv_new = http.server.ThreadingHTTPServer(("127.0.0.1", 0), new)
    threading.Thread(target=srv_leg.serve_forever, daemon=True).start()
    threading.Thread(target=srv_new.serve_forever, daemon=True).start()
    try:
        new_url = f"http://127.0.0.1:{srv_new.server_port}/"
        leg_url = f"http://127.0.0.1:{srv_leg.server_port}/"
        rc = main(["web-check", new_url, "--compare", leg_url, "--seed", "/", "--json"])
        payload = json.loads(capsys.readouterr().out)
        assert rc == 1
        assert any(x["path"] == "/relative/jan-novak-1956/" for x in payload["missing_on_new"])
        assert any(
            x["path"] == "/relative/jan-novak-1956/" and "/news/" in x["sources"] for x in payload["new_broken"]
        )
    finally:
        srv_leg.shutdown()
        srv_new.shutdown()


def test_audit_links_uses_the_web_address_slug_and_flags_unreachable_address_pages(tmp_path):
    con = _memory_db()
    con.execute("INSERT INTO _meta VALUES ('project_json', '{\"url_policy\": {\"house_prefix\": \"/maison/\"}}')")
    rows = [("addr_le_touvet_la_frette", "{}"),
            # Its stored slug is the derived slug of the address above, so that page shows this one.
            ("addr_le_touvet_ruche", '{"slug": "le_touvet_la-frette"}')]
    for aid, extra in rows:
        con.execute("INSERT INTO addresses (id, place_id, extra_json, source_file) VALUES (?, 'pl', ?, 't')",
                    (aid, extra))
    con.execute(
        "INSERT INTO stories (path, title, body, source_file) VALUES ('data/news.md', 'News', "
        "'[web form](/maison/addr_le_touvet_la_frette/) [all dashes](/maison/le-touvet-la-frette/)', 't')"
    )
    findings = check_links(con, tmp_path)
    broken = [f.entity_ids[1] for f in findings if f.code == "broken_internal_link"]
    # The web derives le_touvet_la-frette; the all-dashes form was never a page.
    assert broken == ["/maison/le-touvet-la-frette/"]
    unreachable = [f for f in findings if f.code == "address_page_unreachable"]
    assert [f.entity_ids for f in unreachable] == [["addr_le_touvet_la_frette", "/maison/le_touvet_la-frette/"]]
    assert "addr_le_touvet_ruche" in unreachable[0].message


def test_address_slug_matches_the_web():
    from engine.core.audit import address_slug
    assert address_slug("addr_le_touvet_la_frette", {}) == "le_touvet_la-frette"
    assert address_slug("addr_lyon", None) == "lyon"
    assert address_slug("addr_x_y", {"slug": "maison-y"}) == "maison-y"


def test_web_check_quotes_non_ascii_links(capsys):
    quoted = "/parent/ad38_fran%C3%A7ois_bourne/"
    site = _html_handler({
        "/": "<a href='/parent/ad38_françois_bourne/'>F</a><a href='/parent/caf%C3%A9/'>C</a>".encode("utf-8"),
        quoted: b"<h1>F</h1>",
        "/parent/caf%C3%A9/": b"<h1>C</h1>",
    })
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        rc = main(["web-check", f"http://127.0.0.1:{srv.server_port}/", "--json"])
        payload = json.loads(capsys.readouterr().out)
        assert payload["broken"] == []
        assert rc == 0
        # An already quoted link is not quoted twice.
        assert sorted(payload["visited_paths"]) == ["/", quoted, "/parent/caf%C3%A9/"]
    finally:
        srv.shutdown()


def test_extraction_audit_flags_complete_records_missing_named_roles():
    from engine.core.audit import check_extraction
    con = _memory_db()
    con.execute("INSERT INTO _meta VALUES ('project_json', '{\"adapters\": [\"fr\"]}')")
    con.execute("INSERT INTO volumes (id, portal, source_file) VALUES ('v', 'iiif', 't'), ('fam', 'family', 't')")
    rows = [
        # Godparents and the priest named, only the child extracted.
        ("r1", "v", "baptism", "complete", "Le 2 mars a été baptisé Jean; parrain Pierre Roux, marraine Marie. "
                                           "Guerraz curé"),
        # Everything named is extracted.
        ("r2", "v", "baptism", "complete", "Baptisé Paul, parrain Louis Bard, Guerraz curé"),
        # Not marked complete: the gap is known.
        ("r3", "v", "baptism", "partial", "parrain Pierre Roux"),
        # Latin witnesses, none extracted.
        ("r4", "v", "marriage", "complete", "Praesentibus testibus Petro et Joanne"),
        # Family testimony is not an act.
        ("r5", "fam", "interview", "complete", "Her parrain was Pierre."),
    ]
    for rid, vol, kind, state, text in rows:
        con.execute("INSERT INTO records (id, volume_id, kind, extraction_state, orig_text, source_file) "
                    "VALUES (?, ?, ?, ?, ?, 't')", (rid, vol, kind, state, text))
    parts = [("e1", "r1", "J", "principal"),
             ("e2", "r2", "P", "principal"), ("e2", "r2", "L", "godparent"), ("e2", "r2", "G", "officiant"),
             ("e4", "r4", "A", "groom"), ("e4", "r4", "B", "bride")]
    for eid, rid, pid, role in parts:
        con.execute("INSERT OR IGNORE INTO events (id, kind, source_file) VALUES (?, 'baptism', 't')", (eid,))
        con.execute("INSERT OR IGNORE INTO event_evidence (event_id, record_id, source_file) VALUES (?, ?, 't')",
                    (eid, rid))
        con.execute("INSERT INTO event_participants (event_id, person_id, role, source_file) VALUES (?, ?, ?, 't')",
                    (eid, pid, role))
    found = sorted((f.entity_ids[0], f.entity_ids[1]) for f in check_extraction(con)
                   if f.code == "extraction_incomplete")
    assert found == [("r1", "godparent"), ("r1", "officiant"), ("r4", "witness")]


def test_extraction_audit_flags_address_mentions_left_unlinked():
    from engine.core.audit import check_extraction
    con = _memory_db()
    con.execute("INSERT INTO _meta VALUES ('project_json', '{\"adapters\": [\"fr\"]}')")
    con.execute("INSERT INTO volumes (id, portal, source_file) VALUES ('v', 'iiif', 't')")
    con.execute("INSERT INTO addresses (id, place_id, kind, label, extra_json, source_file) VALUES "
                "('addr_ruche', 'pl_g', 'hamlet', 'Ruche', '{\"aliases\": [\"Ruchet\"]}', 't')")
    rows = [
        # A hamlet named, no address and no reason.
        ("r1", "baptism", "complete", "habitans de Solliere hameau de cette paroisse"),
        # A registered hamlet named, the event gives a reason instead of linking it.
        ("r2", "baptism", "complete", "habitans du Ruchet, hameau de cette paroisse"),
        # Linked.
        ("r3", "baptism", "complete", "habitans de Ruche hameau de cette paroisse"),
        # Unlinked, with a reason, and no registered hamlet named.
        ("r4", "death", "complete", "domicilié au bourg de Saint-Exemple"),
        # Not marked complete.
        ("r5", "baptism", "partial", "domicilié au lieu de la Loire"),
    ]
    for rid, kind, state, text in rows:
        con.execute("INSERT INTO records (id, volume_id, kind, extraction_state, orig_text, source_file) "
                    "VALUES (?, 'v', ?, ?, ?, 't')", (rid, kind, state, text))
    events = [("e1", "r1", "pl_g", None, ""), ("e2", "r2", "pl_g", None, "non identifié"),
              ("e3", "r3", "pl_g", "addr_ruche", ""), ("e4", "r4", "pl_c", None, "Au bourg, sans adresse."),
              ("e5", "r5", "pl_c", None, "")]
    for eid, rid, place, addr, why in events:
        con.execute("INSERT INTO events (id, kind, place_id, address_id, address_unresolved, source_file) "
                    "VALUES (?, 'baptism', ?, ?, ?, 't')", (eid, place, addr, why))
        con.execute("INSERT INTO event_evidence (event_id, record_id, source_file) VALUES (?, ?, 't')", (eid, rid))
    found = sorted((f.code, f.entity_ids[0]) for f in check_extraction(con) if f.code.startswith("address"))
    assert found == [("address_not_linked", "r2"), ("address_not_recorded", "r1")]
    assert any("addr_ruche" in f.message for f in check_extraction(con) if f.code == "address_not_linked")


def test_extraction_audit_distinguishes_ancestor_numbers_from_addresses():
    from engine.core.audit import check_extraction
    con = _memory_db()
    con.execute("INSERT INTO _meta VALUES ('project_json', '{\"adapters\": [\"cz\"]}')")
    con.execute("INSERT INTO volumes (id, portal, source_file) VALUES ('v', 'x', 't')")
    con.execute("INSERT INTO places (id, name, source_file) VALUES ('p', 'Lhota', 't')")
    con.execute("INSERT INTO addresses (id, place_id, label, source_file) VALUES "
                "('a', 'p', 'č. 1661', 't'), ('b', 'p', 'č. 10', 't'), "
                "('c', 'p', 'č. 1660', 't')")
    ancestor = "Sourozenec Anny Nové (č. 1661), dítě kováře Jana Nového (č. 3322) a Evy (č. 3323)."
    spouse = " Kmotry byli Novákovi z Lhoty (Jan a Eva jsou rodiče Petra Nováka, č. 1660 – budoucího Annina manžela)."
    rows = [('r1', ancestor), ('r2', ancestor + ' Lhota č. 10.'),
            ('r3', 'Lhota č. 1661.'), ('r4', 'Anna (č. 1661).'),
            ('r5', ancestor + ' Dům čp. 10.'),
            ('r6', ancestor.replace('3323', '3324')), ('r7', ancestor + spouse),
            ('r8', ancestor + spouse + ' Lhota č. 10.'),
            ('r9', ancestor + spouse.replace('1660', '1658')),
            ('r10', ancestor + ' Lhota č. 1660 – budoucího manžela.'),
            ('r11', ancestor + spouse + ' Lhota č. 1660.')]
    for rid, summary in rows:
        con.execute("INSERT INTO records (id, volume_id, kind, summary, source_file) VALUES (?, 'v', 'other', ?, 't')", (rid, summary))
        con.execute("INSERT INTO events (id, kind, place_id, source_file) VALUES (?, 'other', 'p', 't')", (rid,))
        con.execute("INSERT INTO event_evidence (event_id, record_id, source_file) VALUES (?, ?, 't')", (rid, rid))
    found = {(f.code, f.entity_ids[0], tuple(f.entity_ids[1:])) for f in check_extraction(con) if f.code.startswith('address_')}
    assert found == {('address_not_recorded', rid, ()) for rid in ('r2', 'r3', 'r4', 'r5', 'r6', 'r8', 'r9', 'r10', 'r11')} | {
        ('address_not_linked', 'r2', ('b',)), ('address_not_linked', 'r3', ('a',)),
        ('address_not_linked', 'r4', ('a',)), ('address_not_linked', 'r6', ('a',)),
        ('address_not_linked', 'r8', ('b',)), ('address_not_linked', 'r10', ('c',)),
        ('address_not_linked', 'r11', ('c',))}


def test_extraction_audit_links_houses_to_the_place_named_with_them():
    from engine.core.audit import check_extraction
    con = _memory_db()
    con.execute("INSERT INTO _meta VALUES ('project_json', '{\"adapters\": [\"cz\"]}')")
    con.execute("INSERT INTO volumes (id, portal, source_file) VALUES ('v', 'x', 't')")
    con.execute("INSERT INTO places (id, name, source_file) VALUES ('pl_lhota', 'Lhota', 't'), "
                "('pl_hlina', 'Velká Hlína', 't')")
    con.execute("INSERT INTO addresses (id, place_id, kind, label, extra_json, source_file) VALUES "
                "('addr_lhota_25', 'pl_lhota', 'house', 'čp. 25', '{}', 't'), "
                "('addr_hlina_25', 'pl_hlina', 'house', 'čp. 25', '{}', 't')")
    con.execute("INSERT INTO records (id, volume_id, kind, extraction_state, orig_text, source_file) "
                "VALUES ('r1', 'v', 'baptism', 'complete', 'matka dcera chalupníka z Velké Hlíny čp. 25', 't')")
    con.execute("INSERT INTO events (id, kind, place_id, address_unresolved, source_file) "
                "VALUES ('e1', 'baptism', 'pl_lhota', 'nezapsáno', 't')")
    con.execute("INSERT INTO event_evidence (event_id, record_id, source_file) VALUES ('e1', 'r1', 't')")
    found = [f.entity_ids for f in check_extraction(con) if f.code == "address_not_linked"]
    assert found == [["r1", "addr_hlina_25"]]


def test_record_apply_address_warnings_use_the_place_named_with_the_house():
    from engine.core.writer import address_warnings
    addresses = {"addr_lhota_25": {"place_id": "pl_lhota", "label": "čp. 25"},
                 "addr_hlina_25": {"place_id": "pl_hlina", "label": "čp. 25"}}
    places = {"pl_lhota": {"name": "Lhota"}, "pl_hlina": {"name": "Velká Hlína"}}
    bundle = {"events": [{"place_id": "pl_lhota"}]}
    rec = {"id": "r1", "summary": "matka z Velké Hlíny čp. 25"}
    warned = address_warnings(bundle, rec, addresses, places=places)
    assert len(warned) == 1 and "addr_hlina_25" in warned[0]
    # Without the place registry, only the event's place counts, as before.
    assert "addr_lhota_25" in address_warnings(bundle, rec, addresses)[0]


def test_named_addresses_match_whole_names_only():
    from engine.core.extraction import named_addresses
    addrs = [("a_villard", "le Villard", []), ("a_frette", "La Frette", []), ("a_mercier", "le Mercier", [])]
    text = "décédée au Villard Étienne; domicilié à Villard-Bozon; de la Haute-Frette; Mercieres"
    assert named_addresses(text, addrs) == [("a_villard", "le Villard")]



def test_named_addresses_prefer_the_longest_name_and_count_linked_addresses():
    from engine.core.extraction import named_addresses
    addrs = [("a_frette", "la Frette", []), ("a_haute", "la Haute Frette", [])]
    text = "habitant à la haute Frette"
    assert named_addresses(text, addrs) == [("a_haute", "la Haute Frette")]
    # The longer name already linked still hides the shorter one.
    assert named_addresses(text, addrs, linked={"a_haute"}) == []
    # Elsewhere in the text, the shorter name still counts.
    assert named_addresses(text + "; parrain de la Frette", addrs, linked={"a_haute"}) == [("a_frette", "la Frette")]
    # Two places sharing a house number (e.g. Lhota čp. 81 and Písek čp. 81) must not warn once one is linked.
    shared = [("addr_lhota_81", "čp. 81", []), ("addr_pisek_81", "čp. 81", [])]
    assert named_addresses("Lhota čp. 81, civilní sňatek v Písku", shared, linked={"addr_lhota_81"}) == []
    # A different unlinked house number elsewhere in the text still warns.
    shared_plus = shared + [("addr_pisek_12", "čp. 12", [])]
    assert named_addresses("Lhota čp. 81, Písek čp. 12", shared_plus, linked={"addr_lhota_81"}) == [
        ("addr_pisek_12", "čp. 12")
    ]


def test_named_addresses_respect_number_boundaries():
    from engine.core.extraction import named_addresses
    addrs = [("a_1", "čp. 1", []), ("a_18", "čp. 18", [])]
    assert named_addresses("Lhota čp. 18", addrs) == [("a_18", "čp. 18")]
    assert named_addresses("Lhota čp. 1, kmotr z Lhoty", addrs) == [("a_1", "čp. 1")]
    assert named_addresses("Lhota čp. 21", addrs) == []
    # Without a registered čp. 18 to hide it, čp. 1 still must not match inside čp. 18 or 21.
    assert named_addresses("Lhota čp. 18 a čp. 21", addrs[:1]) == []


def test_named_addresses_use_the_place_named_next_to_the_number():
    from engine.core.extraction import named_addresses, place_name_patterns
    places = {"pl_lhota": {"name": "Lhota"}, "pl_hlina": {"name": "Velká Hlína"},
              "pl_pisek": {"name": "Písek", "declension_re": "Pís(?:ek|ku|kem)"}}
    addrs = [("a_lhota", "čp. 25", [], "pl_lhota"), ("a_hlina", "čp. 25", [], "pl_hlina"),
             ("a_lhota_3", "čp. 3", [], "pl_lhota")]

    def found(text, linked=()):
        return named_addresses(text, addrs, linked, places=place_name_patterns(places), home={"pl_lhota"})

    # A place written before the number, or after it with a preposition, picks that place's house.
    assert found("dcera chalupníka z Velké Hlíny čp. 25") == [("a_hlina", "čp. 25")]
    assert found("Velká Hlína čp. 25") == [("a_hlina", "čp. 25")]
    assert found("chalupník čp. 25 ve Velké Hlíně") == [("a_hlina", "čp. 25")]
    # A known place without that house matches nothing, not the event's own house.
    assert found("z Písku čp. 25") == []
    # No place named next to the number: the event's places, as before.
    assert found("chalupník čp. 25") == [("a_lhota", "čp. 25")]
    assert found("z Kocourkova čp. 25") == [("a_lhota", "čp. 25")]
    assert found("Lhota čp. 25, matka z Velké Hlíny čp. 25", linked={"a_lhota"}) == [("a_hlina", "čp. 25")]
    assert found("Lhota čp. 3, Písek čp. 3") == [("a_lhota_3", "čp. 3")]
    # A qualified name written short, shared by two places: the event's own place wins.
    places2 = {"pl_alb_v": {"name": "Albrechtice nad Vltavou"}, "pl_alb_b": {"name": "Albrechtice"}}
    addrs2 = [("a_v18", "čp. 18", [], "pl_alb_v"), ("a_b18", "čp. 18", [], "pl_alb_b")]
    assert named_addresses("dcera Josefa z Albrechtic čp. 18", addrs2, places=place_name_patterns(places2),
                           home={"pl_alb_v"}) == [("a_v18", "čp. 18")]
    # The full name of another place beats the event place's short form, on either side of the number.
    places3 = {"pl_uj_b": {"name": "Újezd u Brna"}, "pl_uj_l": {"name": "Újezd nad Lesy"}}
    addrs3 = [("a_b25", "čp. 25", [], "pl_uj_b"), ("a_l25", "čp. 25", [], "pl_uj_l")]
    for text in ("syn Jana, čp. 25 v Újezdě nad Lesy", "syn Jana z Újezda nad Lesy čp. 25"):
        assert named_addresses(text, addrs3, places=place_name_patterns(places3), home={"pl_uj_b"}) == [("a_l25", "čp. 25")]


def test_named_addresses_skip_person_titles_and_departements():
    from engine.core.extraction import named_addresses
    from engine.core.ontology import load_ontology
    ont = load_ontology(["fr"])
    addrs = [("a_fayet", "le Fayet", []), ("a_loire", "la Loire", []), ("a_chirat", "le Chirat", [])]
    assert named_addresses("présence de monsieur du Fayet", addrs, ont=ont) == []
    assert named_addresses("par devant maître Chirat", addrs, ont=ont) == []
    assert named_addresses("le sieur Fayet et Mre Loire", addrs, ont=ont) == []
    assert named_addresses("né à Feurs, département de la Loire", addrs, ont=ont) == []
    assert named_addresses("Feurs Loire département", addrs, ont=ont) == []
    # A parish or commune of that name, and the maire signing.
    assert named_addresses("dans la paroisse de Fayet; commune du Chirat", addrs, ont=ont) == []
    assert named_addresses("acte reçu par Loire, maire. Ce que dessus par moi Loire. Signé Loire maire",
                           addrs, ont=ont) == []
    # A skipped mention does not hide a real one later; the skip words stay on one line and on whole words.
    assert named_addresses("monsieur du Fayet, demeurant au Fayet", addrs, ont=ont) == [("a_fayet", "le Fayet")]
    assert named_addresses("chapelle Notre-Dame du Fayet", addrs, ont=ont) == [("a_fayet", "le Fayet")]
    assert named_addresses("Baptême par le curé\nFayet", addrs, ont=ont) == [("a_fayet", "le Fayet")]
    assert named_addresses("demeurant au Fayet, département de l'Isère", addrs, ont=ont) == [("a_fayet", "le Fayet")]
    # Only the word right before counts: a surname after a given name is left to exceptions.
    assert named_addresses("honneste Jean Chirat demeurant au Fayet", addrs, ont=ont) == [
        ("a_fayet", "le Fayet"), ("a_chirat", "le Chirat")]
    # Without an ontology nothing is skipped.
    assert named_addresses("présence de monsieur du Fayet", addrs) == [("a_fayet", "le Fayet")]


def test_extraction_audit_honours_address_not_linked_exceptions():
    from engine.core.audit import check_extraction
    con = _memory_db()
    con.execute("INSERT INTO _meta VALUES ('project_json', '{\"adapters\": [\"fr\"]}')")
    con.execute("INSERT INTO volumes (id, portal, source_file) VALUES ('v', 'iiif', 't')")
    con.executemany("INSERT INTO addresses (id, place_id, kind, label, source_file) VALUES (?, 'pl_g', 'hamlet', ?, 't')",
                    [("addr_mercier", "le Mercier"), ("addr_ruche", "Ruche")])
    con.execute("INSERT INTO records (id, volume_id, kind, extraction_state, orig_text, source_file) "
                "VALUES ('r1', 'v', 'baptism', 'complete', 'parrain Jean Mercier habitant a Ruche', 't')")
    con.execute("INSERT INTO events (id, kind, place_id, address_unresolved, source_file) "
                "VALUES ('e1', 'baptism', 'pl_g', 'non identifié', 't')")
    con.execute("INSERT INTO event_evidence (event_id, record_id, source_file) VALUES ('e1', 'r1', 't')")
    con.execute("INSERT INTO exceptions (id, rule_id, entity_ids_json, reason, source_file) VALUES "
                "('exc_1', 'address_not_linked', '[\"addr_mercier\", \"r1\"]', 'Mercier is a surname.', 't')")
    found = [f.entity_ids for f in check_extraction(con) if f.code == "address_not_linked"]
    assert found == [["r1", "addr_ruche"]]

def test_references_audit_flags_addresses_without_coordinates_or_far_from_their_place(tmp_path):
    from engine.core.audit import check_references_and_media
    con = _memory_db()
    con.execute("INSERT INTO places (id, name, lat, lon, source_file) VALUES ('pl_g', 'Goncelin', 45.34, 5.98, 't')")
    con.executemany("INSERT INTO addresses (id, place_id, kind, label, lat, lon, source_file) "
                    "VALUES (?, 'pl_g', 'hamlet', ?, ?, ?, 't')", [
                        ("addr_ok", "Ruche", 45.327, 5.97),
                        ("addr_none", "Crestets", None, None),
                        ("addr_far", "Lyon", 45.76, 4.83),
                    ])
    found = sorted((f.code, f.entity_ids[0]) for f in check_references_and_media(
        con, tmp_path, include_media=False) if f.code.startswith("address_"))
    assert found == [("address_far_from_place", "addr_far"), ("address_without_coordinates", "addr_none")]


def test_media_audit_skips_same_language_translations_and_scanless_sources(tmp_path):
    con = _memory_db()
    con.execute("INSERT INTO _meta VALUES ('project_json', '{\"locale\": \"fr\"}')")
    con.executemany("INSERT INTO volumes (id, portal, extra_json, source_file) VALUES (?, ?, ?, 't')", [
        ("ad38", "archivesenligne1.archives-isere.fr", '{"kind": "parish_register"}'),
        ("fam", "", '{"kind": "family_document"}'),
        ("fs", "", '{"kind": "external_tree"}'),
        ("insee", "", '{"kind": "index"}'),
        ("fam2", "family", "{}"),
    ])
    rows = [("r_fr", "ad38", "fr", "https://x"), ("r_la", "ad38", "la", "https://x"),
            ("r_fam", "fam", "fr", ""), ("r_fs", "fs", "fr", "https://fs"), ("r_insee", "insee", "fr", "https://i"),
            ("r_fam2", "fam2", "fr", "")]
    for rid, vol, lang, url in rows:
        con.execute("INSERT INTO records (id, volume_id, orig_lang, orig_text, url, source_file) "
                    "VALUES (?, ?, ?, 'texte', ?, 't')", (rid, vol, lang, url))
    found = {(f.code, f.entity_ids[0]) for f in check_references_and_media(con, tmp_path, include_references=False)}
    # A French record in a French workspace needs no translation; Latin does.
    assert ("missing_translation", "r_la") in found
    assert ("missing_translation", "r_fr") not in found
    # Archive registers still need their scan and crop; family, tree and index sources have none.
    assert {("missing_crop", "r_fr"), ("missing_scan", "r_fr")} <= found
    scanless = {"r_fam", "r_fs", "r_insee", "r_fam2"}
    assert not {(c, r) for c, r in found if r in scanless and c in ("missing_crop", "missing_scan", "missing_url")}


def test_audit_flags_technical_jargon_in_public_news(tmp_path):
    from engine.core.audit import run_audit
    from engine.core.db import connect_db, default_db_path, sync_db
    from engine.core.storage import CanonicalStore
    store = CanonicalStore(str(tmp_path))
    store.save_project({"id": "demo", "name": "Demo", "locale": "cs", "root_person_id": "I1"})
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / "novinky.md").write_text(
        "## 9. prosince 2026\n\n<!-- scope:close -->\nDoplnili jsme zápis přes record apply v data/records/x.json.\n",
        encoding="utf-8",
    )
    sync_db(str(tmp_path))
    con = connect_db(default_db_path(str(tmp_path)), read_only=True)
    try:
        res = run_audit(con, str(tmp_path), sections=("content",))
    finally:
        con.close()
    codes = [f["code"] for f in res["findings"]]
    assert "news_technical_jargon" in codes

    # Clean news (jargon only inside HTML comment) -> no warning
    (tmp_path / "data" / "novinky.md").write_text(
        "## 9. prosince 2026\n\n<!-- data/records/x.json -->\nNašli jsme křest Jana Nováka v Lhotě roku 1842.\n",
        encoding="utf-8",
    )
    sync_db(str(tmp_path))
    con = connect_db(default_db_path(str(tmp_path)), read_only=True)
    try:
        res2 = run_audit(con, str(tmp_path), sections=("content",))
    finally:
        con.close()
    assert not any(f["code"] == "news_technical_jargon" for f in res2["findings"])


def test_audit_flags_incomplete_primary_name_when_variant_is_fuller(tmp_path):
    from engine.core.audit import check_incomplete_names, run_audit

    con = _memory_db()
    rows = [
        # True positives (patterns seen in real workspaces)
        ("I976884", "Maria", "Anna", "Maria Anna", [{"name": "Anna Maria Krause"}], 1),
        ("I977013", "", "Georg", "Georg", [{"name": "Georg Krause"}], 1),
        ("K397", "Katharina", "Katharina", "Katharina Katharina", [{"name": "Katharina Korbel"}], 1),
        ("P_NOSUR", "František", "", "František", [{"name": "František Valenta"}], 1),
        ("I977177", "", "Alžběta", "Alžběta", [{"name": "Alžběta Kalcová"}], 1),
        ("P_QMARK", "Jan", "?", "Jan ?", [{"name": "Jan Novák"}], 1),
        ("P_SPLIT_ORD", "Jean", "Baptiste", "Jean Baptiste", ["Jean Baptiste Dupont"], 0),
        ("P_SPLIT_SAME", "Maria", "Anna", "Maria Anna", [{"name": "Maria Anna Wachtelová"}], 1),
        # True negatives (must NOT be flagged)
        ("OK_SIMPLE", "Jan", "Novák", "Jan Novák", [{"name": "Johann Novak"}], 1),
        ("OK_MIDDLE", "Jan", "Novák", "Jan Novák", [{"name": "Jan Nepomuk Novák"}], 1),
        ("OK_SUFFIX", "Jan", "Novák", "Jan Novák", [{"name": "Jan Novák ml."}], 1),
        ("OK_MAIDEN", "Marie", "Nováková", "Marie Nováková", [{"name": "Marie Nováková roz. Malá"}], 1),
        ("OK_ALIAS", "Jan", "Novák", "Jan Novák", [{"name": "Jan Novák řečený Veselý"}], 1),
        ("OK_ALIAS_ZVANY", "Jan", "Frolík", "Jan Frolík", [{"name": "Jan Frolík zvaný Strobl"}], 1),
        ("OK_ALIAS_ZVANA", "Anna", "Frolíková", "Anna Frolíková", [{"name": "Anna Frolíková zvaná Strobl"}], 1),
        ("OK_ALIAS_RECTE", "Josef", "Frolík", "Josef Frolík", [{"name": "Josef Frolík recte Strobl"}], 1),
        ("OK_DOUBLE_SURNAME", "Pavel", "Novotný", "Pavel Novotný", [{"name": "Pavel Novotný Hrubý"}], 1),
        ("OK_MULTI_SURNAME_NO_GIVEN", "", "Bonaymé dit Vallet", "Bonaymé dit Vallet", [{"name": "Boneymez Valet"}], 1),
        ("OK_PAREN", "Jan", "Novák", "Jan Novák", [{"name": "Jan Novák (1750)"}], 1),
        ("OK_ONLY_GIVEN_VAR", "František", "", "František", [{"name": "František"}, {"name": "Franta"}], 1),
        ("OK_DUP_VAR", "Katharina", "Katharina", "Katharina Katharina", [{"name": "Katharina Katharina"}], 1),
        ("OK_NO_VARS", "Anna", "", "Anna", [], 1),
    ]
    for pid, given, surname, full, variants, in_main in rows:
        con.execute(
            "INSERT INTO persons (id, given_name, surname, full_name, name_variants_json, source_file) "
            "VALUES (?, ?, ?, ?, ?, '')",
            (pid, given, surname, full, json.dumps(variants, ensure_ascii=False)),
        )
        con.execute("INSERT INTO person_computed (person_id, in_main_component) VALUES (?, ?)", (pid, in_main))

    findings = check_incomplete_names(con)
    flagged = {f.entity_ids[0] for f in findings}
    assert flagged == {"I976884", "I977013", "K397", "P_NOSUR", "I977177", "P_QMARK", "P_SPLIT_ORD", "P_SPLIT_SAME"}
    assert all(f.category == "content" and f.severity == "warning" and f.code == "incomplete_primary_name" for f in findings)
    assert all("person set-name" in f.message for f in findings)

    # main_only=True excludes P_SPLIT_ORD (in_main_component=0)
    main_flagged = {f.entity_ids[0] for f in check_incomplete_names(con, main_only=True)}
    assert "P_SPLIT_ORD" not in main_flagged
    assert "I976884" in main_flagged

    # Wired into run_audit under "content" section
    res = run_audit(con, str(tmp_path), sections=("content",), main_only=True)
    res_ids = {f["entity_ids"][0] for f in res["findings"] if f["code"] == "incomplete_primary_name"}
    assert res_ids == main_flagged


def test_extraction_lists_baptisms_dated_with_the_birth_day():
    """Issue #109: read-only list of baptism events that carry the birth day of a born/baptised pair."""
    from engine.core.audit import check_baptism_birth_day

    con = _memory_db()
    con.execute("INSERT INTO records (id, kind, orig_text, source_file) VALUES "
                "('r1', 'baptism', '[1857] Februarii 6. / 7.', ''), ('r2', 'baptism', '20/21. Julii', ''), "
                "('r3', 'baptism', 'Augusti 5. | č. 1362/47', '')")
    for eid, iso, orig, rec in (("e1", "1857-02-06", "6. 2. 1857 (narozen), 7. 2. 1857 (pokřtěn)", "r1"),
                                ("e2", "1824-07-20", "20. 7. 1824", "r2"),
                                ("e2ok", "1824-07-21", "21. 7. 1824", "r2"),
                                ("e3", "1834-08-05", "5. 8. 1834", "r3")):
        con.execute("INSERT INTO events (id, kind, status, date_iso, orig_date, source_file) "
                    "VALUES (?, 'baptism', 'accepted', ?, ?, '')", (eid, iso, orig))
        con.execute("INSERT INTO event_evidence (event_id, record_id, confidence, source_file) VALUES (?, ?, 'doc', '')", (eid, rec))
    findings = check_baptism_birth_day(con)
    assert [(f.code, f.entity_ids) for f in findings] == [
        ("baptism_dated_birth_day", ["e1", "1857-02-07"]),
        ("baptism_dated_birth_day", ["e2", "1824-07-21"]),
    ]


def test_baptism_check_reads_the_labelled_pair_in_the_record_date():
    """Review of #109: the labelled pair may be only in the linked record's date text."""
    from engine.core.audit import check_baptism_birth_day

    con = _memory_db()
    con.execute("INSERT INTO records (id, kind, date_text, orig_text, source_file) VALUES "
                "('r1', 'baptism', '6. 2. 1857 (narozen), 7. 2. 1857 (pokřtěn)', 'Jan', '')")
    con.execute("INSERT INTO events (id, kind, status, date_iso, orig_date, source_file) "
                "VALUES ('e1', 'baptism', 'accepted', '1857-02-06', '6. 2. 1857', '')")
    con.execute("INSERT INTO event_evidence (event_id, record_id, confidence, source_file) VALUES ('e1', 'r1', 'doc', '')")
    assert [f.entity_ids for f in check_baptism_birth_day(con)] == [["e1", "1857-02-07"]]
