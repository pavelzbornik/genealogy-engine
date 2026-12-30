"""Volume privacy controls both reader facts and the stillbirth exception to living privacy."""
import json
from contextlib import closing
from pathlib import Path

import pytest

from test_unnamed_parent import _workspace
from engine.core import db, reasoner
from engine.core.storage import CanonicalStore, read_json, write_json_atomic
from engine.core.writer import apply_record_bundle
from engine.database import schema


PUBLIC = (0, 0, {"name_status": "never_named", "birth_outcome": "stillborn"})
PRIVATE = (1, 1, {})


def _family(tmp_path, private=False):
    root = _workspace(tmp_path)
    if private:
        _set_volume(root, "private")
    apply_record_bundle(root, {
        "record": {"id": "proof", "volume_id": "vol_x", "kind": "birth", "date": "2018-05-04",
                   "title": "Birth", "summary": "The child was stillborn and never named."},
        "new_persons": [{"id": "child", "surname": "Reed", "sex": "F",
                         "name_status": {"kind": "never_named", "record_id": "proof"}}],
        "events": [{"id": "birth", "kind": "birth", "date": "2018-05-04", "place_id": "pl_x",
                    "birth_outcome": {"kind": "stillborn", "record_id": "proof"},
                    "participants": [{"person_id": "child", "role": "principal"}]}],
    })
    return root


def _set_volume(root, state):
    path = CanonicalStore(root).volumes_path()
    if state == "deleted":
        Path(path).unlink()
    else:
        volumes = read_json(path)
        volumes["vol_x"]["private"] = state == "private"
        write_json_atomic(path, volumes)


def _projection(path):
    with closing(db.connect_db(path, read_only=True)) as con:
        generation = con.execute("PRAGMA user_version").fetchone()[0]
        private, living, facts = con.execute("""
            SELECT r.private, c.is_living, c.reader_facts_json
            FROM person_computed c JOIN person_records pr ON pr.person_id=c.person_id
            JOIN records r ON r.id=pr.record_id WHERE c.person_id='child' AND r.id='proof'
        """).fetchone()
        return generation, (private, living, json.loads(facts))


def _check_sync(root, expected, *, changed=0, deleted=0, rebuild=False):
    path = db.default_db_path(root)
    before, _ = _projection(path)
    result = db.sync_db(root)
    generation, actual = _projection(path)
    assert generation > 0 and generation != before
    fresh = str(Path(root) / "fresh.sqlite")
    db.sync_db(root, fresh, force=True)
    assert actual == _projection(fresh)[1] == expected
    assert result["full_rebuild"] is rebuild
    if not rebuild:
        assert (result["changed_files"], result["deleted_files"]) == (changed, deleted)
    # A second ordinary sync must leave the repaired generation alone.
    again = db.sync_db(root)
    assert not again["full_rebuild"] and again["changed_files"] == again["deleted_files"] == 0
    assert _projection(path) == (generation, expected)


def test_withdraw_and_restore_volume(tmp_path):
    root = _family(tmp_path)
    assert _projection(db.default_db_path(root))[1] == PUBLIC
    _set_volume(root, "private")
    _check_sync(root, PRIVATE, changed=1)
    _set_volume(root, "public")
    _check_sync(root, PUBLIC, changed=1)


def test_delete_volume_file(tmp_path):
    root = _family(tmp_path)
    _set_volume(root, "deleted")
    _check_sync(root, PRIVATE, deleted=1)


def _legacy_projection(tmp_path, monkeypatch, state):
    # Reproduce 1.3.42, which committed the new record privacy and manifest
    # without recomputing the child's reader facts or living status.
    with monkeypatch.context() as patch:
        patch.setattr(schema, "SCHEMA_VERSION", "1.3.42")
        root = _family(tmp_path, private=state == "public")
        _set_volume(root, state)
        patch.setattr(db, "_recompute_derived", lambda con, ont: None)
        db.sync_db(root)
    generation, stale = _projection(db.default_db_path(root))
    expected, old = (PUBLIC, PRIVATE) if state == "public" else (PRIVATE, PUBLIC)
    assert generation > 0 and stale == (expected[0], *old[1:])
    return root, expected


@pytest.mark.parametrize("state", ["private", "public", "deleted"])
def test_upgrade_clean_manifest(tmp_path, monkeypatch, state):
    root, expected = _legacy_projection(tmp_path, monkeypatch, state)
    _check_sync(root, expected, rebuild=True)


def test_failed_upgrade_stays_pending(tmp_path, monkeypatch):
    root, expected = _legacy_projection(tmp_path, monkeypatch, "private")
    path = db.default_db_path(root)
    before, stale = _projection(path)

    def interrupt(con, **kwargs):
        assert _projection(path) == (~before, stale)
        raise RuntimeError("interrupted upgrade")

    with monkeypatch.context() as patch:
        patch.setattr(reasoner, "run_reasoner", interrupt)
        with pytest.raises(RuntimeError, match="interrupted upgrade"):
            db.sync_db(root)
    assert _projection(path) == (~before, stale)
    with closing(db.connect_db(path, read_only=True)) as con:
        assert con.execute("SELECT value FROM _meta WHERE key='schema_version'").fetchone()[0] == "1.3.42"
    _check_sync(root, expected, rebuild=True)
