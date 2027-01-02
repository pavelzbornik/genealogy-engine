"""Check JSON from edits on fictional data, including previews and refused operations."""
import json
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from cli_contract import json_cli, run_cli
from engine.core.storage import CanonicalStore, write_json_atomic
from engine.core.writer import ValidationError
from test_record_apply_checks import _baptism, _workspace


# Operation that can refuse a request, and the fields a consumer reads.
# Brackets denote a list of objects. Asterisks denote a map keyed by ID.
CONTRACTS = {
    "record apply": ("apply_record_bundle", "record_id written_files sync affected_urls warnings"),
    "record show": ("show_record", "id kind volume_id"),
    "record update": ("update_record", "id file changed dry_run"),
    "record remove": ("remove_record", "id volume_id removed_events detached_events log_id"),
    "record verify": ("edits.set_verified", "id extraction_verified"),
    "record reading": ("edits.set_reading_status", "id reading_confidence reading_review warnings log_id"),
    "record cause": ("edits.set_cause_of_death", "id cause_of_death log_id"),
    "record media": ("record_media", "id media blockers dry_run"),
    "record boxes": ("set_boxes", "id sync"),
    "record coverage": ("extraction_coverage.record_coverage", "[check field text start end value]"),
    "mark add": ("marks.add_marks", "id added file dry_run"),
    "mark list": ("marks.list_marks", "id marks"),
    "mark edit": ("marks.edit_mark", "id mark changed dry_run"),
    "mark remove": ("marks.remove_mark", "id mark file dry_run"),
    "mark preview": ("marks.preview_marks", "id marks file"),
    "log add": ("append_search_log", "id file sync"),
    "log show": ("writer.show_search_log", "original current history"),
    "log fix": ("writer.change_search_log", "id action fields files dry_run"),
    "log cancel": ("writer.change_search_log", "id action fields files dry_run"),
    "log coverage": ("history.log_coverage", "[log_id date repository outcome checked access]"),
    "batch": ("batch.run_manifest", "ok dry_run steps message"),
    "case new": ("cases.create_case", "id subject anchors candidates tasks"),
    "case list": ("cases.list_cases", "cases"),
    "case show": ("cases.show_case", "id subject anchors candidates tasks"),
    "case candidate": ("cases.add_candidate", "id label status records"),
    "case record": ("cases.add_record", "record_id summary houses people"),
    "case task": ("cases.add_task", "id layer candidate_id description done"),
    "case done": ("cases.complete_task", "id done outcome"),
    "case status": ("cases.case_status", "id candidates current_layer next_tasks done_tasks total_tasks"),
    "case overlap": ("cases.case_overlap", "id subject candidates"),
    "case remove-candidate": ("cases.remove_candidate", "id action candidate_id blockers dry_run"),
    "research add": ("add_item", "id title"),
    "research item list": ("inspect_research", "*id title events"),
    "research item show": ("inspect_research", "id title events"),
    "research source list": ("inspect_research", "*id name"),
    "research source show": ("inspect_research", "id name"),
    "research status": ("research_status", "items requests overdue_requests"),
    "research stale": ("research.stale_items", "git items"),
    "research event": ("write_event", "id kind item_ids date recorded_at"),
    "research fix": ("write_event", "id corrects event"),
    "research request set": ("set_request", "id source_id item_ids"),
    "research request remove": ("remove_request", "removed"),
    "research mailto": ("build_links", "links"),
    "surname show": ("surnames.show", "[line names provider total origin]"),
    "surname index-kotik": ("adapters.cz.kotik.build", "unparsed_index_lines"),
    "surname lookup": ("adapters.cz.kotik.lookup", "[name page source status]"),
    "surname names": ("surnames.set_names", "lines file changed"),
    "surname origin": ("surnames.set_origin", "lines file changed"),
    "surname import kotik": ("surnames.import_book", "lines file changed evidence"),
    "surname clear-book": ("surnames.clear_book", "lines file changed dry_run"),
    "surname clear-stats": ("surnames.clear_stats", "lines file changed dry_run"),
    "surname remove": ("surnames.remove_entry", "lines file changed dry_run"),
    "registry list": ("inspect_registry", "[id]"),
    "registry show": ("inspect_registry", "id"),
    "registry upsert": ("upsert_registry", "id file changed"),
    "registry prefix-volumes": ("volume_prefixes.prefix_volumes",
                                "files prefixes changed left resolved_findings new_findings"),
    "registry remove": ("remove_registry", "id files dry_run log_id"),
    "registry merge": ("place_merge.merge_place", "keep_id drop_id files log_id"),
    "organization add": ("organizations.add_organization", "id file dry_run"),
    "organization list": ("organizations.list_organizations", "[id name kind]"),
    "organization show": ("organizations.show_organization", "id name kind"),
    "organization edit": ("organizations.edit_organization", "id changed file dry_run"),
    "organization remove": ("organizations.remove_organization", "id files force dry_run"),
    "organization merge": ("organizations.merge_organizations", "keep_id drop_id merged files dry_run"),
    "organization link-open-data": ("org_link.link_open_data_organizations", "dry_run refs_total created skipped"),
    "exception list": ("inspect_exception", "[id rule_id entity_ids]"),
    "exception show": ("inspect_exception", "id rule_id entity_ids"),
    "exception update": ("edit_exception", "id rule_id changed files dry_run"),
    "exception remove": ("edit_exception", "id rule_id removed files dry_run"),
    "relationship show": ("show_relationship", "id from_person_id to_person_id kind evidence"),
    "relationship retarget": ("retarget_relationship", "id person_ids record_ids files dry_run"),
    "relationship remove": ("remove_relationship", "id person_ids record_ids files dry_run"),
    "event show": ("reports.show_event", "id kind status participants evidence"),
    "event update": ("update_event", "id changed file dry_run"),
    "event remove": ("edit_graph_entry", "id action files person_ids record_ids"),
    "event supersede": ("edit_graph_entry", "id action files status person_ids record_ids"),
    "event merge": ("merge_events", "id merged added_participants warnings event dry_run"),
    "person merge-events": ("merge_events", "id merged added_participants warnings event dry_run"),
    "person show": ("reports.person_summary", "[id full_name sex external_ids legacy_ids recorded_forms]"),
    "person remove": ("edit_graph_entry", "id action files"),
    "person fs-id": ("set_fs_id", "id"),
    "person set-name": ("set_person_name", "id given_name surname full_name slug previous warnings"),
    "person sex": ("set_person_sex", "id sex previous"),
    "person note": ("set_person_note", "id notes previous"),
    "person side-note": ("edit_side_note", "anchor_id card persons old new dry_run"),
    "person living": ("set_person_living", "id living_override previous"),
    "person privacy": ("set_person_privacy", "id privacy previous"),
    "person unnamed-parent": ("set_unnamed_parent", "id role unnamed_parent previous"),
    "person name-variant": ("add_name_variant", "id name record_id"),
    "person link-record": ("link_person_record", "id record_id"),
    "person unlink-record": ("unlink_person_record", "id record_id removed"),
    "person correct-event": ("correct_person_event", "id changed file"),
    "person add-participant": ("add_event_participant", "id participant"),
    "person remove-participant": ("remove_event_participant", "id removed warnings log_id"),
    "person set-role": ("set_participant_role", "id person_id role previous"),
    "person set-occupation": ("set_participant_occupation", "id person_id role dry_run"),
    "person set-age": ("set_participant_age", "id person_id role age_text"),
    "person set-recorded": ("set_participant_recorded", "id person_id recorded"),
    "person add-evidence": ("add_event_evidence", "id evidence"),
    "person remove-evidence": ("remove_event_evidence", "id removed"),
    "person accept-conflict": ("accept_conflict", "person_id rule_id accepted removed"),
    "person merge": ("merge_person", "keep_id drop_id reason files"),
    "person rename-id": ("rename_person", "keep_id drop_id renamed files"),
    "merge list": ("merge_undo.list_merges", "[merge_id kind keep_id drop_id state]"),
    "merge compact": ("merge_compact.compact_merges", "dry_run proven converted skipped records"),
    "merge undo": ("merge_undo.undo_merge", "merge_id kind keep_id drop_id files"),
}
for actions, operation, keys in (
    ("update archive reopen remove", "change_case", ""),
    ("update-task reopen-task remove-task", "change_task", " task_id"),
    ("update-record detach", "change_record", " target record_id"),
):
    for action in actions.split():
        CONTRACTS["case " + action] = ("cases." + operation, "id action file blockers dry_run" + keys)
for action in ("archive", "reopen"):
    CONTRACTS["research item " + action] = ("research.change_item_status", "id kind item_ids date recorded_at")
for action in ("item update", "item remove", "source set", "source remove"):
    field = "blockers" if action.endswith("remove") else "changed"
    CONTRACTS["research " + action] = ("edit_research", "id files dry_run " + field)
for action in ("add", "update", "add-evidence", "remove-evidence"):
    CONTRACTS["relationship " + action] = ("edit_relationship", "id person_ids record_ids files action changed")
for provider in ("fr-insee", "cz-mvcr"):
    CONTRACTS["surname import " + provider] = ("surnames.import_stats", "lines file changed summary")

RESPONSES = {route: "0 JSON " + keys.replace("*", "map by ID of ") + ". 2 on refusal."
             for route, (_, keys) in CONTRACTS.items()}
RESPONSES["record coverage"] = "--json [check field text start end value]. 0 clean, 1 findings, 2 error."
RESPONSES["log coverage"] = "0, --json [log_id date repository outcome checked access]."
RESPONSES["person show"] = "0, --json [id full_name sex external_ids legacy_ids recorded_forms]. 2 on error."
RESPONSES["batch"] = "0 success or 2 failed step, JSON ok dry_run steps message. 2 for invalid input."
RESPONSES["record media"] = "0 JSON id media blockers dry_run or on save record_id full preview contrast crop. 2 on refusal."
RESPONSES["record show"] = "0 JSON record or --media id media blockers dry_run. 2 on refusal."
RESPONSES["record boxes"] = ("0 JSON id and sync result. --clear returns id file changed dry_run, "
                             "plus log_id and sync result if written. 2 on refusal.")
for route in ("surname clear-book", "surname clear-stats", "surname remove"):
    RESPONSES[route] = "0 JSON lines file changed, plus dry_run on preview or sync or sync_error on write. 2 on refusal."
RESPONSES["surname show"] = "0 JSON [line names provider total origin] or one line's entry. 2 on refusal."
RESPONSES["surname lookup"] = "0 JSON [name page source status] or --source it name ganino antenati_italiani map. 2 on refusal."
RESPONSES["person fs-id"] = "0 JSON id, or updated and count for assignments and --batch. 2 on refusal."
RESPONSES["registry remove"] = "0 JSON id log_id, also files dry_run for previews. 2 on refusal."
RESPONSES["relationship remove"] = "0 JSON id removed reopened log_id or preview id person_ids record_ids files dry_run. 2 on refusal."
RESPONSES["relationship retarget"] = ("0 JSON id previous from_person_id to_person_id evidence warnings or preview "
                                     "id person_ids record_ids files dry_run. 2 on refusal.")
for route in ("person merge", "person rename-id", "registry merge"):
    RESPONSES[route] = "0 JSON keep_id drop_id reason files, also merge_id after writing. 2 on refusal."
for route in ("person merge-events", "event merge"):
    RESPONSES[route] = "0 JSON id merged added_participants warnings, also event dry_run for previews. 2 on refusal."
for route in ("research item archive", "research item reopen"):
    RESPONSES[route] = "0 JSON id kind item_ids date recorded_at or preview kind item_ids dry_run files. 2 on refusal."


def check(root, route, *args, code=0):
    """Run the operation, then repeat with a refusal at the same dispatch boundary."""
    operation, keys = CONTRACTS[route]
    prefix = "engine.__main__." if "." not in operation else "engine.core."
    target = ("engine." if operation.startswith("adapters.") else prefix) + operation
    argv = [*route.split(), *args]
    result = json_cli(root, argv, code)
    if keys.startswith("["):
        assert isinstance(result, list) and result, route
        rows = result
    elif keys.startswith("*"):
        assert isinstance(result, dict) and result, route
        rows = result.values()
    else:
        rows = [result]
    for row in rows:
        assert isinstance(row, dict) and set(keys.strip("[]*").split()) <= row.keys(), (route, row)
    preview = "--dry-run" in args or route in ("organization link-open-data", "merge compact")
    if "dry_run" in keys or (preview and route not in ("person merge", "person rename-id")):
        assert result["dry_run"] is preview
    if "action" in keys and route.startswith(("case ", "relationship ", "event ")):
        assert result["action"] == route.split()[-1]
    if route == "log coverage":  # No operation-specific refusal. A lock timeout still exits 2.
        error = TimeoutError("busy")
    elif route == "record apply":
        error = ValidationError([{"message": "busy"}])
    else:
        error = ValueError("busy")
    with patch(target, side_effect=error) as refused, redirect_stderr(StringIO()) as stderr:
        assert run_cli(root, argv, code=2) == ""
        refused.assert_called_once()
        assert "busy" in stderr.getvalue(), route
    return result


def entry(root, data):
    path = Path(root) / "input.json"
    write_json_atomic(str(path), data)
    return str(path)


def test_case(tmp_path):
    root = tmp_path
    assert check(root, "case new", "C", "--subject", "Twins")["subject"] == "Twins"
    assert check(root, "case list") == {"cases": ["C"]}
    check(root, "case update", "C", '{"notes":"Compare"}')
    assert check(root, "case show", "C")["notes"] == "Compare"
    assert check(root, "case candidate", "C", "A")["status"] == "open"
    check(root, "case record", "C", "A", "B")
    check(root, "case update-record", "C", "A", "B", '{"summary":"Birth"}')
    check(root, "case detach", "C", "A", "B", "--dry-run")
    assert check(root, "case task", "C", "A", "--layer", "1", "--desc", "Read")["done"] is False
    check(root, "case update-task", "C", "t1", '{"layer":2}')
    assert check(root, "case done", "C", "t1")["done"] is True
    check(root, "case reopen-task", "C", "t1")
    assert check(root, "case status", "C")["current_layer"] == 2
    assert check(root, "case overlap", "C")["candidates"]["A"]["score"] == 0
    check(root, "case remove-task", "C", "t1", "--dry-run")
    assert check(root, "case remove-candidate", "C", "A", "--dry-run")["blockers"]
    check(root, "case archive", "C")
    check(root, "case reopen", "C")
    assert check(root, "case remove", "C", "--dry-run")["blockers"]


def test_record_and_marks(tmp_path):
    from test_coverage_warnings import _bundle
    from engine.core.layout import folder

    root = _workspace(tmp_path)
    baptism = _baptism("R", {"id": "P", "full_name": "Ann Reed", "sex": "F"})
    assert check(root, "record apply", entry(root, baptism))["record_id"] == "R"
    assert check(root, "record show", "R")["kind"] == "baptism"
    assert check(root, "record update", "R", '{"summary":"Birth"}', "--dry-run")["changed"] == ["summary"]
    check(root, "record boxes", "R", '{"boxes":[[0,0,1,1]]}')
    clear = ["record", "boxes", "R", "--clear"]
    preview = json_cli(root, clear + ["--dry-run"])
    assert preview["dry_run"] is True and "boxes" in preview["changed"] and "sync" not in preview
    # Keep destructive writes behind doubles, including the removal log.
    with patch("engine.core.edits.write_json_atomic") as save, patch(
        "engine.core.edits._append_removal_log", return_value="L"
    ):
        cleared = json_cli(root, clear)
        assert "boxes" not in save.call_args.args[1]["R"]
        assert cleared["log_id"] == "L" and cleared["sync"] and cleared["dry_run"] is False
        assert cleared["file"] == preview["file"] and cleared["changed"] == preview["changed"]
    assert check(root, "record reading", "R", "--confidence", "clear")["reading_confidence"] == "clear"
    assert check(root, "record verify", "R")["extraction_verified"]
    findings = check(root, "record coverage", entry(root, _bundle()), "--json", code=1)
    assert any(item["check"] == "age" and item["value"] == "30 year" for item in findings)
    assert json_cli(root, ["record", "coverage", "R", "--json"]) == []
    media = check(root, "record media", "R")
    assert media == json_cli(root, ["record", "show", "R", "--media"]) and media["media"] == []
    assert run_cli(root, ["record", "media", "R", "--contrast"], 2) == ""
    image = tmp_path / "input.jpg"
    image.touch()
    from engine.adapters.common import crop
    with patch.object(crop, "magick", return_value="magick"), patch.object(crop, "subprocess"):
        saved = json_cli(root, ["record", "media", str(image), "R"])
    assert saved["record_id"] == "R" and saved["contrast"] is False and saved["crop"] is None
    assert Path(saved["full"]).name == Path(saved["preview"]).name == "R.jpg"
    check(root, "record remove", "R", "--cascade", "--dry-run")
    scan = Path(folder(root, "sources")) / "R.jpg"
    scan.parent.mkdir(parents=True, exist_ok=True)
    scan.touch()
    assert check(root, "mark add", "record", "R", "--box", "0,0,1,1", "--text", "Anne")["added"] == ["m1"]
    assert check(root, "mark edit", "record", "R", "m1", "--text", "Ann")["changed"] == ["text"]
    assert check(root, "mark list", "record", "R")["marks"][0]["text"] == "Ann"
    assert check(root, "mark preview", "record", "R", "-o", str(tmp_path / "marks.html"))["marks"] == 1
    check(root, "mark remove", "record", "R", "m1", "--dry-run")


def test_log_and_batch(tmp_path):
    root = _workspace(tmp_path)
    row = {"id": "first", "text": "No entry", "date": "2000-02-01",
           "coverage": [{"repository": "Hill", "checked": "index", "access": "browser"}]}
    check(root, "log add", entry(root, row), "--outcome", "not_found", "--person", "I1:searched")
    check(root, "log fix", "first", '{"text":"Found"}', "--reason", "Reread")
    assert check(root, "log show", "first")["current"]["text"] == "Found"
    assert check(root, "log coverage", "--json")[0]["log_id"] == "first"
    check(root, "log cancel", "first", "--reason", "Duplicate", "--dry-run")
    step = {"op": "person name-variant", "person_id": "I1", "name": "J. Hill"}
    report = check(root, "batch", entry(root, [step]), "--dry-run")
    assert report["ok"] is True and report["steps"][0]["status"] == "rehearsed"
    failed = json_cli(root, ["batch", entry(root, [dict(step, person_id="missing")]), "--dry-run"], 2)
    assert failed["ok"] is False and failed["steps"][0]["status"] == "failed"


def test_research(tmp_path):
    root = _workspace(tmp_path)
    check(root, "research source set", "S", '{"name":"Test library"}')
    assert check(root, "research source list")["S"] == check(root, "research source show", "S")
    check(root, "research source remove", "S", "--dry-run")
    check(root, "research add", entry(root, {"id": "Q", "title": "Date"}))
    check(root, "research item update", "Q", '{"title":"When?"}')
    assert check(root, "research item list")["Q"] == check(root, "research item show", "Q")
    check(root, "research item archive", "Q")
    preview = json_cli(root, ["research", "item", "reopen", "Q", "--dry-run"])
    assert preview["dry_run"] is True and preview["files"] and preview["item_ids"] == ["Q"]
    check(root, "research item reopen", "Q")
    check(root, "research item remove", "Q", "--dry-run")
    request = check(root, "research request set", "R", entry(root, {"source_id": "S", "item_ids": ["Q"]}))
    with patch("engine.core.research.write_json_atomic") as save:
        assert check(root, "research request remove", "R")["removed"] == request
        assert "R" not in save.call_args.args[1]
    event = check(root, "research event", entry(root, {"kind": "zalozeni", "item_ids": ["Q"]}))
    fixed = check(root, "research fix", event["id"], entry(root, {"date": "2001-02-03"}))
    assert fixed["corrects"] == event["id"] and fixed["event"]["date"] == "2001-02-03"
    assert check(root, "research status")["items"]["Q"]["title"] == "When?"
    with patch("engine.core.research._first_commits", return_value=None):
        assert check(root, "research stale")["git"] is False
    draft = tmp_path / "draft.txt"
    draft.write_text("To: test@example.org\nSubject: Date\n\nWhen?", encoding="utf-8")
    assert check(root, "research mailto", str(draft))["links"][0]["url"].startswith("mailto:test@example.org?")


def test_registry_and_organizations(tmp_path):
    root = _workspace(tmp_path)
    place = {"name": "X", "country": "FR", "jurisdictions": []}
    check(root, "registry upsert", "places", "pl_y", json.dumps(place))
    assert check(root, "registry show", "places", "pl_y") in check(root, "registry list", "places")
    check(root, "registry merge", "places", "pl_x", "pl_y", "--reason", "Same", "--dry-run")
    check(root, "registry remove", "places", "pl_y", "--dry-run")
    check(root, "registry prefix-volumes", "--dry-run")
    for key in ("mill", "works"):
        check(root, "organization add", key, json.dumps({"name": "Hill " + key, "kind": "factory"}))
    check(root, "organization edit", "mill", '{"name":"Hill Mill Company"}')
    assert check(root, "organization show", "mill") in check(root, "organization list")
    check(root, "organization merge", "mill", "works", "--reason", "Same", "--dry-run")
    check(root, "organization remove", "works", "--reason", "Duplicate", "--dry-run")
    assert check(root, "organization link-open-data", entry(root, []))["refs_total"] == 0


def test_surname(tmp_path):
    from engine.adapters.cz import mvcr_names
    import test_surnames as names

    root = names._workspace(tmp_path)
    line = "fontanel"
    check(root, "surname names", line, "Fontanel")
    check(root, "surname origin", line, "--text", "A spring", "--source", "Dictionary")
    assert check(root, "surname show")[0]["origin"] is True
    assert json_cli(root, ["surname", "show", line])["names"] == ["FONTANEL"]
    dep, nat = names._insee_files(tmp_path)
    check(root, "surname import fr-insee", "--dep", dep, "--nat", nat)
    with patch.object(mvcr_names, "provider", return_value=lambda lines: mvcr_names.compute_cz(
        names._obec_sheets(), names._dnar_sheets(), lines, names.ORP_MAP
    )):
        check(root, "surname import cz-mvcr", "--obec", "o.xls", "--dnar", "d.xls", "--dry-run")
    book = str(tmp_path / "dictionary.sqlite")
    pages = [[] for _ in range(299)]
    pages[139], pages[189] = ["Fontanel (spring)."], ["Fontanel 135."]
    with patch("engine.adapters.cz.kotik.read_book", return_value=(pages, {})):
        check(root, "surname index-kotik", str(tmp_path), "--book", book)
    assert check(root, "surname lookup", "Fontanel", "--book", book)[0]["page"] == 135
    lookup = json_cli(root, ["surname", "lookup", "Fontanel", "--source", "it", "--directory", str(tmp_path)])
    assert lookup["ganino"]["status"] == lookup["antenati_italiani"]["status"] == "not_loaded"
    assert lookup["map"]["status"] == "link_only"
    assert check(root, "surname import kotik", "--line", line, "--book", book)["evidence"][line]["matches"]
    for action in ("clear-stats", "clear-book", "remove"):
        preview = check(root, "surname " + action, line, "--dry-run")
        with patch("engine.core.surnames.write_json_atomic") as save:
            written = json_cli(root, ["surname", action, line])
            save.assert_called_once()
            assert written["sync"] and "dry_run" not in written
            assert written["lines"] == [line] and written["changed"] == preview["changed"]


def test_relationship(tmp_path):
    import test_relationship_edit as links

    root = links._workspace(tmp_path)
    check(root, "relationship add", json.dumps(links._couple()))
    assert check(root, "relationship show", "rel_pair")["status"] == "accepted"
    check(root, "relationship update", "rel_pair", '{"notes":"Checked"}', "--reason", "Reread")
    check(root, "relationship add-evidence", "rel_pair", '{"record_id":"rec_bap","confidence":"prob"}')
    check(root, "relationship remove-evidence", "rel_pair", "rec_bap", "--reason", "Wrong", "--dry-run")
    check(root, "relationship retarget", "rel_mar_kid", "--from", "P_ruth", "--reason", "Mother", "--dry-run")
    check(root, "relationship remove", "rel_pair", "--reason", "Wrong", "--dry-run")
    assert check(root, "record cause", "rec_old", "--status", "blank")["cause_of_death"]["status"] == "blank"


def test_person(tmp_path):
    from test_record_lifecycle import _seed
    from test_person_side_note import _put

    root, _ = _seed(tmp_path)
    check(root, "person fs-id", "P1", "ABCD-123")
    assignments = json_cli(root, ["person", "fs-id", "--batch", entry(root, {"P1": "ABCD-123"})])
    assert assignments["updated"] == [{"id": "P1", "fs_id": "ABCD-123"}] and assignments["count"] == 1
    assert run_cli(root, ["person", "fs-id", "P1", "P1=ABCD-123"], 2) == ""
    check(root, "person set-name", "P1", "--given", "Ann")
    check(root, "person name-variant", "P1", "Anna Reed")
    check(root, "person sex", "P1", "F")
    check(root, "person note", "P1", "Checked")
    person = check(root, "person show", "P1", "--json")[0]
    assert person["familysearch_id"] == "ABCD-123" and person["given_name"] == "Ann"
    assert person["notes"] == "Checked" and person["sex"] == "F"
    assert check(root, "person living", "P1", "false")["living_override"] is False
    assert check(root, "person privacy", "P1", "restricted", "--dry-run")["previous"] == "default"
    check(root, "person unnamed-parent", "P1", "mother", "--record", "rec_1")
    check(root, "person link-record", "I1", "rec_1")
    with patch("engine.core.edits.write_json_atomic"):
        assert check(root, "person unlink-record", "I1", "rec_1")["removed"] == 1
    _put(root, "P1", side_notes=[{"name": "Mill", "text": "Elm", "linked": []}])
    check(root, "person side-note", "P1", "--old", "Elm", "--new", "Oak", "--reason", "Scan", "--dry-run")
    _put(root, "unused")
    check(root, "person remove", "unused", "--reason", "Duplicate", "--dry-run")


def test_event(tmp_path):
    from test_event_evidence import _workspace as events

    root = events(tmp_path)
    assert check(root, "event show", "ev_b")["status"] == "accepted"
    check(root, "event update", "ev_b", '{"detail":"Morning"}', "--dry-run")
    check(root, "event remove", "ev_b", "--reason", "Duplicate", "--dry-run")
    check(root, "event supersede", "ev_b", "--reason", "Duplicate", "--dry-run")
    check(root, "person correct-event", "I1", "ev_b", '{"detail":"Morning"}')
    citation = check(root, "person add-evidence", "I1", "ev_b", '{"record_id":"rec_fam","confidence":"fam"}')
    assert citation["evidence"]["note"] == ""
    with patch("engine.core.edits.write_json_atomic"):
        assert check(root, "person remove-evidence", "I1", "ev_b", "rec_fam")["removed"] == "rec_fam"
    check(root, "person add-participant", "ev_b", '{"new_person":{"id":"P","full_name":"Ian Hill","sex":"M"},"role":"mentioned"}')
    check(root, "person set-occupation", "ev_b", "P", "Baker")
    check(root, "person set-recorded", "ev_b", "P", '{"given":"Jan"}')
    assert check(root, "person set-age", "ev_b", "P", "40")["age_text"] == "40"
    check(root, "person set-role", "ev_b", "P", "father", "--reason", "Baptism")
    removed = {"person_id": "P", "role": "father"}
    with patch("engine.core.edits.write_json_atomic"), patch("engine.core.edits._participant_log", return_value="L"):
        assert check(root, "person remove-participant", "ev_b", "P", "--reason", "Wrong")["removed"] == removed


def test_exceptions(tmp_path):
    root = _workspace(tmp_path)
    write_json_atomic(CanonicalStore(root).exceptions_path(),
                      [{"id": "E", "rule_id": "baptism_before_birth", "entity_ids": ["I1"], "reason": "Checked"}])
    assert check(root, "exception list") == [check(root, "exception show", "E")]
    check(root, "exception update", "E", '{"reason":"Verified"}', "--dry-run")
    check(root, "exception remove", "E", "--reason", "Wrong", "--dry-run")


def test_accept_conflict(tmp_path):
    from test_consistency import _person_ws, _three_readings

    root = _person_ws(tmp_path)
    _three_readings(root)
    accepted = check(root, "person accept-conflict", "P_a", "birth_surname", "--reason", "Verified")
    assert accepted["rule_id"] == "cross_record_birth_surname" and len(accepted["accepted"]) == 1


def test_event_merge_aliases(tmp_path):
    from test_event_merge import _two_reports

    root = _two_reports(tmp_path)
    args = ("ev_a", "ev_b", "--reason", "Same wedding", "--dry-run")
    assert check(root, "event merge", *args) == check(root, "person merge-events", *args)


def test_merge_previews(tmp_path):
    from test_merge_undo import _people

    store = _people(tmp_path)
    root = store.root
    check(root, "person merge", "keep", "drop", "--reason", "Same", "--dry-run")
    assert check(root, "person rename-id", "drop", "new", "--reason", "Spelling", "--dry-run")["renamed"] is True
    record = {"version": 2, "kind": "person", "keep_id": "keep", "drop_id": "old", "changes": {},
              "resolved": {"findings": [], "problems": []}}
    write_json_atomic(str(tmp_path / "data" / "merges" / "M.json"), record)
    assert check(root, "merge list")[0]["merge_id"] == "M"
    with patch("engine.core.merge_compact._git", side_effect=ValueError):
        assert check(root, "merge compact")["current"] == 1
    check(root, "merge undo", "M", "--dry-run")
