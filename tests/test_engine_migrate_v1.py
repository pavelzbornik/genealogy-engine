"""v1 migration helpers: legacy vital facts and legacy website slugs."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.migrate_v1 import _legacy_pid_slug, preserve_legacy_vital


def test_migration_retains_matching_gedcom_vital_as_superseded():
    strong = {("I1", "birth"): {"1900-1-2"}}
    original = {"kind": "birth", "date": {"year": 1900, "month": 1, "day": 2}, "place_id": "lhota"}
    event = preserve_legacy_vital(original, "gedcom", "I1", strong)
    assert event["status"] == "superseded"
    assert event["place_id"] == "lhota" and event["date"] == original["date"]


# Legacy slugs from the old site.json must belong to the same person.
SITE = {"p2760": ("marie-svobodova-1799", "Marie Svobodová")}


def test_pid_slug_used_when_name_matches():
    assert _legacy_pid_slug("p2760", "Marie Svobodová", SITE) == "marie-svobodova-1799"


def test_pid_slug_ignored_when_site_json_is_older_than_the_pids():
    # The legacy database numbered pids by position, so after new persons a stale site.json maps p2760 elsewhere.
    assert _legacy_pid_slug("p2760", "Josef Dvořák", SITE) is None


def test_pid_slug_tolerates_diacritics_and_spacing():
    assert _legacy_pid_slug("p2760", "Marie  Svobodova", SITE) == "marie-svobodova-1799"


def test_unknown_pid_has_no_slug():
    assert _legacy_pid_slug("p1", "Marie Svobodová", SITE) is None
    assert _legacy_pid_slug(None, "Marie Svobodová", SITE) is None
