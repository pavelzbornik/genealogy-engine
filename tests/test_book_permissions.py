"""The publisher, catalog and direct downloads check the same permissions."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.core.book_library import _printed_pages, build_guard, guard_problem
from engine.core.db import connect_db, default_db_path
from engine.core.export_book import export_book
from privacy_family import create, withdraw


@pytest.fixture
def family(tmp_path):
    root = tmp_path / "family"
    create(root)
    return root


def check_download(family, guard, allowed):
    with closing(connect_db(default_db_path(str(family)), read_only=True)) as con:
        problem = guard_problem(con, family, guard)
        assert (problem is None) == allowed, problem
    if not shutil.which("node"):
        pytest.skip("Node is required to verify book downloads")
    books = family / "work/books"
    generation = "a" * 32
    folder = books / generation
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("0.pdf", "0-1.jpg", "p0.pdf", "p0.jpg", "p0-list.pdf"):
        (folder / name).write_bytes(b"book asset")
    (books / "catalog.json").write_text(json.dumps({
        "guard": guard, "id": generation,
        "volumes": [{"file": "0.pdf", "images": ["0-1.jpg"], "edition": "general", "slug": None}],
        "posters": [{"file": "p0.pdf", "image": "p0.jpg", "list": "p0-list.pdf",
                     "slug": "ashwell", "size": "a3", "edition": "general"}],
        "previous": {"b" * 32: {"1": [None, "general"], "p1": ["ashwell", "a3-general"]}},
    }), encoding="utf-8")
    script = """
        import {catalog, asset} from './engine/web/src/lib/bookLibrary.ts';
        const [file, root, generation] = process.argv.slice(1);
        const keys = ['0.pdf', '0-1.jpg', 'p0.pdf', 'p0.jpg', 'p0-list.pdf'];
        const current = keys.map(name => generation + '/' + name);
        const previous = keys.map(name => 'b'.repeat(32) + '/' + name.replace('0', '1'));
        console.log(JSON.stringify([catalog(file, root).length,
          ...[...current, ...previous].map(key => asset(key, file, root).status)]));
    """
    result = subprocess.check_output(["node", "--input-type=module", "-e", script, default_db_path(str(family)),
                                      str(family), generation], cwd=ROOT, timeout=30)
    assert json.loads(result) == ([1] + [200] * 10 if allowed else [0] + [404] * 10)


def test_book_guard_rejects_a_withdrawn_question(family):
    with closing(connect_db(default_db_path(str(family)), read_only=True)) as con:
        guard = build_guard(con, family, [])
    assert not re.search("Millwrights|Sealed|millrace", json.dumps(guard), re.I)
    check_download(family, guard, True)
    check_download(family, dict(guard, version=1), False)
    withdraw(family)
    check_download(family, guard, False)
    with closing(connect_db(default_db_path(str(family)), read_only=True)) as con:
        check_download(family, build_guard(con, family, []), True)


def test_a_place_map_becomes_restricted_evidence(family):
    with closing(connect_db(default_db_path(str(family)))) as con:
        con.execute("""UPDATE places SET maps_json='[{"img":"mill"}]' WHERE id='lane'""")
        con.commit()
        guard = build_guard(con, family, [family / "crops/mill.jpg"])
        assert not guard["records"] and not guard["facts"] and not guard["pages"]
        check_download(family, guard, True)
        con.execute("INSERT INTO records(id,kind,private,source_file) VALUES ('mill','baptism',1,'file')")
        con.execute("INSERT INTO event_evidence(event_id,record_id,source_file) VALUES ('christening','mill','file')")
        con.commit()
        check_download(family, guard, False)
        con.execute("DELETE FROM records WHERE id='mill'")  # The restricted event still cites the scan.
        con.commit()
        check_download(family, guard, False)
        check_download(family, build_guard(con, family, []), True)


def test_a_damaged_mark_hides_the_person_from_site_and_saved_books(family):
    with closing(connect_db(default_db_path(str(family)))) as con:
        guard = build_guard(con, family, [])
        con.execute("""UPDATE persons SET extra_json='["restricted_events"]' WHERE id='I2'""")
        con.commit()
        fresh = build_guard(con, family, [])
    check_download(family, fresh, True)
    script = """
        import {withDb} from './engine/web/src/lib/db.ts';
        console.log(JSON.stringify(withDb(db => db.prepare(
          "SELECT id FROM persons WHERE id IN ('I1','I2')").all(), process.argv[1])));
    """
    result = subprocess.check_output(["node", "--input-type=module", "-e", script, default_db_path(str(family))],
                                     cwd=ROOT, timeout=30)
    assert json.loads(result) == [{"id": "I1"}]
    check_download(family, guard, False)


@pytest.mark.parametrize("change", [
    "DELETE FROM research_items WHERE id='millcase'",
    "UPDATE research_items SET public_title='Another question' WHERE id='millcase'",
    "UPDATE research_items SET extra_json='{}' WHERE id='millcase'",
    "INSERT INTO research_item_persons VALUES ('millcase','I8','file')",
    "INSERT INTO research_item_persons VALUES ('millcase','missing','file')",
    "INSERT INTO event_evidence(event_id,record_id,source_file) VALUES ('christening','permitted','file')",
    "DELETE FROM records WHERE id='permitted'",
])
def test_saved_books_follow_changes_to_public_questions_and_evidence(family, change):
    with closing(connect_db(default_db_path(str(family)))) as con:
        con.execute("INSERT INTO records(id,kind,private,source_file) VALUES ('permitted','other',0,'file')")
        con.commit()
        guard = build_guard(con, family, [])
        assert "permitted" in guard["records"]
        check_download(family, guard, True)
        con.execute(change)
        con.commit()
        check_download(family, guard, False)
        check_download(family, build_guard(con, family, []), True)


@pytest.mark.parametrize("remove", [
    "DELETE FROM event_evidence WHERE record_id='independent'",
    "DELETE FROM events WHERE id='trade'",
])
def test_independent_proof_keeps_a_fact_until_it_is_removed(family, tmp_path, remove):
    with closing(connect_db(default_db_path(str(family)))) as con:
        con.execute("INSERT INTO records(id,kind,private,source_file) VALUES ('independent','other',0,'file')")
        con.execute("INSERT INTO event_evidence(event_id,record_id,source_file) VALUES ('trade','independent','file')")
        con.commit()
        guard = build_guard(con, family, [])
        assert "trade" in guard["facts"]
        path = tmp_path / "trade.html"
        for independent in (True, False):
            if not independent:
                con.execute(remove)
                con.commit()
            check_download(family, guard, independent)
            export_book(con, family, str(path), rendition="shared")
            text = path.read_text(encoding="utf-8")
            assert ("Sealedtrade" in text) == independent
            assert ("Milltown 76" in text) == independent


def test_malformed_research_metadata_is_not_an_empty_detail(family):
    with closing(connect_db(default_db_path(str(family)))) as con:
        con.execute("UPDATE research_items SET extra_json='{}' WHERE id='millcase'")
        con.commit()
        guard = build_guard(con, family, [])
        check_download(family, guard, True)
        con.execute("UPDATE research_items SET extra_json='[]' WHERE id='millcase'")
        con.commit()
        check_download(family, guard, False)


def test_closing_without_withdrawal_only_changes_new_books(family, tmp_path):
    with closing(connect_db(default_db_path(str(family)))) as con:
        guard = build_guard(con, family, [])
        con.execute("UPDATE research_items SET status='closed' WHERE id='millcase'")
        con.commit()
        check_download(family, guard, True)
        path = tmp_path / "closed.html"
        export_book(con, family, str(path), rendition="shared", profile="mobile")
        assert "Millwrights" not in path.read_text(encoding="utf-8")


def test_a_marked_parent_can_still_witness_another_birth(family):
    with closing(connect_db(default_db_path(str(family)))) as con:
        con.executescript("""
            INSERT INTO records(id,kind,private,source_file) VALUES ('other','birth',0,'file');
            INSERT INTO person_records(person_id,record_id,via) VALUES ('I3','other','legacy');
            INSERT INTO events(id,kind,source_file) VALUES ('another','birth','file');
            INSERT INTO event_participants(event_id,person_id,role,source_file)
              VALUES ('another','I3','witness','file'), ('another','I1','principal','file');
            INSERT INTO event_evidence(event_id,record_id,source_file) VALUES ('another','other','file');
        """)
        guard = build_guard(con, family, [])
        assert "other" in guard["records"]
        check_download(family, guard, True)
        con.execute("DELETE FROM event_evidence WHERE event_id='another'")
        con.commit()
        check_download(family, guard, False)


def test_parent_citation_can_disclose_a_restricted_birth(family):
    with closing(connect_db(default_db_path(str(family)))) as con:
        con.execute("INSERT INTO records(id,kind,private,source_file) VALUES ('parentage','birth',0,'file')")
        con.commit()
        guard = build_guard(con, family, [])
        check_download(family, guard, True)
        con.execute("INSERT INTO relationship_evidence(relationship_id, record_id, source_file) "
                    "SELECT id, 'parentage', 'file' FROM relationships WHERE kind='parent_child' AND to_person_id='I3'")
        con.commit()
        check_download(family, guard, False)


def test_new_restricted_record_on_an_already_printed_archive_page(family, tmp_path):
    with closing(connect_db(default_db_path(str(family)))) as con:
        page = "https://example.invalid/ledger"
        con.execute("INSERT INTO records(id,kind,title,url,private,source_file) "
                    "VALUES ('ledger','other','Mill ledger',?,0,'file')", (page,))
        con.execute("INSERT INTO person_records(person_id,record_id,via) VALUES ('I1','ledger','file')")
        con.commit()
        path = tmp_path / "ledger.html"
        for restricted in (False, True):
            if restricted:
                con.execute("UPDATE records SET url=? WHERE id='sealedbirth'", (page,))
                con.commit()
            export_book(con, family, str(path), rendition="shared")
            text = path.read_text(encoding="utf-8")
            assert "Mill ledger" in text
            assert (page in text) != restricted
            if not restricted:
                guard = build_guard(con, family, [], _printed_pages(text))
                assert page not in json.dumps(guard)
            check_download(family, guard, not restricted)
        check_download(family, build_guard(con, family, [], _printed_pages(text)), True)
