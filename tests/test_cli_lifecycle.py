"""Contract for the public parser. Every new leaf needs a classification, regardless of its verb."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import __main__ as cli


# Create, inspect, correct, remove. Multiple routes in one cell are all required.
LIFECYCLE = {
    "Desk assessment": ("desk assess", "desk state", "desk assess", "desk withdraw"),
    "Desk pickup": ("desk claim", "desk state", "desk result,desk correct", "desk release"),
    "Surname names": ("surname names", "surname show", "surname names", "surname names --clear,surname remove"),
    "Surname origin": ("surname origin", "surname show", "surname origin", "surname origin --clear,surname remove"),
    "Surname evidence": ("surname import kotik", "surname show", "surname import kotik", "surname clear-book,surname remove"),
    "Surname figures": ("surname import fr-insee,surname import cz-mvcr", "surname show",
                        "surname import fr-insee,surname import cz-mvcr", "surname clear-stats,surname remove"),
    "Record": ("record apply", "record show,report record", "record update", "record remove"),
    "Registry entry": ("registry upsert", "registry list,registry show", "registry upsert --unset,registry merge,registry prefix-volumes", "registry remove"),
    "Organization": ("organization add", "organization list,organization show", "organization edit,organization edit --unset,organization merge", "organization remove"),
    "Person": ("record apply,person add-participant", "person show", "person set-name,person merge,person rename-id,person sex", "person remove"),
    "Event": ("record apply", "event show", "event update,event supersede,event merge,person correct-event,person merge-events", "event remove"),
    "Relationship": ("relationship add,record apply", "relationship show", "relationship update,relationship retarget", "relationship remove"),
    "Relationship citation": ("relationship add-evidence", "relationship show", "relationship add-evidence", "relationship remove-evidence"),
    "Merge": ("person merge,person rename-id,registry merge", "merge list", "merge undo", "merge undo"),
    "Search entry": ("log add", "log show,report log", "log fix", "log cancel"),
    "Participant": ("person add-participant", "event show", "person set-role,person set-age,person set-recorded,person set-occupation", "person remove-participant"),
    "Event citation": ("person add-evidence", "event show", "person add-evidence", "person remove-evidence"),
    "Highlight": ("record boxes", "record show", "record boxes", "record boxes --clear"),
    "Mark": ("mark add", "mark list,mark preview", "mark edit", "mark remove"),
    "Scan and preview": ("record media", "record show --media", "record media", "record media --remove"),
    "Exception": ("record apply,person accept-conflict", "exception list,exception show", "exception update", "exception remove,person accept-conflict --remove"),
    "Research item": ("research add", "research item list,research item show", "research item update,research item reopen", "research item archive,research item remove"),
    "Research source": ("research source set", "research source list,research source show", "research source set", "research source remove"),
    "Case": ("case new", "case list,case show,case status", "case update,case archive,case reopen", "case remove"),
    "Candidate": ("case candidate", "case show", "case candidate --status", "case remove-candidate"),
    "Attachment": ("case record", "case show", "case update-record --occurrence", "case detach --occurrence"),
    "Task": ("case task", "case show,case status", "case update-task,case done,case reopen-task", "case remove-task"),
    "Invite": ("invites add", "invites list", "invites rename,invites renew", "invites revoke"),
    "Request": ("research request set", "research status", "research request set", "research request remove"),
    "Research event": ("research event", "research status", "research fix", "research fix"),
    "Legacy link": ("person link-record", "report person --json", "person unlink-record,person link-record", "person unlink-record"),
    "Name variant": ("person name-variant", "person show", "person name-variant", "person name-variant --remove"),
}
# The legacy migration creates the cards; the engine only corrects their text and title.
LIFECYCLE["SIDE card text"] = ("person side-note", "person show", "person side-note", "person side-note")
for setter in ("reading", "cause", "verify"):
    route = "record " + setter
    LIFECYCLE[route] = (route, "record show", route, route + " --clear")
for setter in ("unnamed-parent", "note", "fs-id", "living", "privacy"):
    route = "person " + setter
    view = "report person --json" if setter in ("living", "privacy", "unnamed-parent") else "person show"
    LIFECYCLE[route] = (route, view, route, route if setter in ("fs-id", "living", "privacy") else route + " --clear")

# These paths don't create an independently managed genealogy entry.
OTHER = {
    "Queries and generated reports": (
        'desk serve',
        'audit',
        'search',
        'web-check',
        'surname lookup',
        'extraction eval',
        'record coverage',
        'log coverage',
        'case overlap',
        'connections person|record|witness|between|branch|house|place|organization|scan|gaps|explain|compare',
        'research mailto',
        'research stale',
        'ontology describe',
        'date',
        'upstream check',
        'coverage',
        'nearby-parishes',
        'ideas',
        'fs-local',
        'sql',
        'consistency export',
        'fr coverage|sources|explain|emigration|property|succession',
        'fr insee status|search|match',
        'cz coverage|sources|explain|emigration|property|succession|residence',
        'it coverage|sources|explain|emigration|property|succession|residence|military',
        'at coverage|sources|explain|emigration|property|succession|residence',
        'cz index search|match',
        'it index search|match',
        'at index search|match',
        'open-data status|search',
        'report volume|place|line|missing|status|conflicts|missing-parents|uncertain|handoff|backlog|branches|weak-links|line-ends',
    ),
    "Workspace setup, bulk conversion and maintenance use their own file or Git workflows": (
        'sync',
        'book migrate',
        'surname index-kotik',
        'check',
        'batch',
        'consistency import',
        'export gedcom|engine-package|book',
        'publish',
        'export chart couple',
        'export chart descendants',
        'export chart lifelines',
        'export chart hourglass',
        'export chart descendant-fan',
        'export chart fan',
        'export chart branch-tree',
        'export chart bowtie|family-bowtie|pedigree',
        'import gedcom',
        'init',
        'migrate',
        'merge compact',
        'merge-driver install|json|jsonl|news',
        'hook install|uninstall|check',
        'backfill',
        'backfill-ages',
        'backfill-page-text',
        'organization link-open-data',
        'spatial bootstrap',
        'skills list|sync|check',
    ),
    "The private INSEE index lives outside canonical data and rebuilds from local files": ("fr insee import|clear",),
    "External services, downloads, caches and access leases depend on live state": (
        'deploy netlify',
        'brake',
        'access status|take|next|done|block|check-env',
        'signin status|start|report',
        'page setup|read|override|gate|load-check|robots|layers',
        'browser setup|status',
        'downloads list|ingest',
        'fr td|military|classe|mairie|iiif|geneanet-diff|geocode|cgd',
        'fr ligeo search|record|views',
        'fr arko js|status-js|stop|collect|fetch',
        'fr fsfilm list-js|stop|collect',
        'fr mdh list|fetch|search',
        'fr geneabank refresh|status|search',
        'it holdings|iiif|inventory|rubrica|window',
        'spatial geocode',
        'spatial index status|update|clear',
    ),
}


def leaves(parser, prefix=""):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                yield from leaves(child, (prefix + " " + name).strip())
            return
    yield prefix, parser


def test_creation_paths_have_lifecycle():
    routes = dict(leaves(cli.build_parser()))
    spec = (ROOT / "docs/superpowers/specs/2026-12-15-cli-lifecycle-design.md").read_text(encoding="utf-8")
    rows = {line.split("|")[1].strip() for line in spec.splitlines() if line.startswith("| ")}
    assert rows - {"Thing"} <= LIFECYCLE.keys()
    classified = set()
    for thing, cells in LIFECYCLE.items():
        assert len(cells) == 4 and all(cells), thing
        for cell in cells:
            for command in cell.split(","):
                route, _, option = command.partition(" --")
                classified.add(route)
                assert route in routes, (thing, route)
                if option:
                    assert "--" + option in routes[route]._option_string_actions, command
    for reason, commands in OTHER.items():
        assert reason.strip()
        for command in commands:
            prefix, _, names = command.rpartition(" ")
            classified.update((prefix + " " + name).strip() for name in names.split("|"))
    assert routes.keys() == classified
    assert "excluded" in routes["case candidate"]._option_string_actions["--status"].choices
    for route in ("person add-evidence", "relationship add-evidence"):
        assert "replace" in routes[route].format_help()


def test_lifecycle_help():
    parser = cli.build_parser()
    routes = dict(leaves(parser))
    for group, actions in {"person": ("link-record", "merge"), "research": ("fix", "status"),
                           "registry": ("upsert",)}.items():
        sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction)).choices[group]
        commands = next(a for a in sub._actions if isinstance(a, argparse._SubParsersAction))
        described = {a.dest for a in commands._choices_actions if a.help}
        assert set(actions) <= described
    for route, leaf in routes.items():
        if route.startswith(("relationship ", "surname ")):
            for flag, action in leaf._option_string_actions.items():
                assert action.help, (route, flag)


def test_batch_write_coverage():
    from engine.core.batch import OPS, EXCLUSIONS

    writes = {command.split(" --")[0] for create, _, edit, remove in LIFECYCLE.values()
              for cell in (create, edit, remove) for command in cell.split(",")}
    assert writes == set(OPS) | set(EXCLUSIONS)
    assert set(OPS).isdisjoint(EXCLUSIONS)
    assert all(reason.strip() for reason in EXCLUSIONS.values())
    help_text = dict(leaves(cli.build_parser()))["batch"].format_help()
    for op in OPS:
        assert op in help_text


def test_write_options_reach_batch():
    from engine.core.batch import OPS

    routes = dict(leaves(cli.build_parser()))
    # These options have a different manifest spelling or representation.
    aliases = {
        "surname origin": {"source": "sources"},
        "surname import kotik": {"line": "lines"},
        "surname import fr-insee": {"line": "lines"},
        "surname import cz-mvcr": {"line": "lines"},
        "person fs-id": {"batch": "assignments"},
        "person name-variant": {"record": "record_id"},
        "person unnamed-parent": {"record": "record_id"},
        "person note": {"clear": "text"},
        "person set-age": {"clear": "age_text"},
        "person set-occupation": {"clear": "occupation"},
        "log add": {"person": "persons"},
        "case record": {"house": "houses"},
        "case task": {"desc": "description"},
        "relationship retarget": {"from_person": "from_person_id", "to_person": "to_person_id",
                                   "confidence": "evidence", "note": "evidence"},
    }
    for op, (required, optional) in OPS.items():
        fields = set(required + optional)
        for action in routes[op]._actions:
            if not action.option_strings or action.dest in ("help", "dry_run"):
                continue
            if op == "record media" and action.dest in ("remove", "reason"):
                continue  # Removing files needs the workspace Git index.
            assert aliases.get(op, {}).get(action.dest, action.dest) in fields, (op, action.dest)


def test_lifecycle_flags():
    routes = dict(leaves(cli.build_parser()))
    for flag, commands in {
        "--reason": ("person side-note", "relationship retarget", "relationship update", "relationship remove",
                     "relationship add-evidence", "relationship remove-evidence", "person merge", "person remove",
                     "person remove-participant", "event remove", "event supersede", "event merge", "log fix",
                     "log cancel", "exception remove", "record remove", "registry remove", "record media",
                     "organization merge", "organization remove"),
        "--dry-run": ("person side-note", "record update", "record remove", "record boxes", "record media", "person remove",
                      "mark add", "mark edit", "mark remove", "registry upsert", "registry remove", "registry merge", "person merge", "event update",
                      "event remove", "event supersede", "event merge", "exception update", "exception remove",
                      "log fix", "log cancel", "case remove", "case detach", "case remove-task",
                      "case remove-candidate", "research item remove", "research source remove", "batch",
                      "surname names", "surname origin", "surname import fr-insee", "surname import cz-mvcr",
                      "surname clear-stats", "surname remove",
                      "organization add", "organization edit", "organization merge", "organization remove"),
        "--source": ("surname origin",),
        "--text": ("surname origin",),
        "--line": ("surname import fr-insee", "surname import cz-mvcr"),
        "--dep": ("surname import fr-insee",),
        "--nat": ("surname import fr-insee",),
        "--obec": ("surname import cz-mvcr",),
        "--dnar": ("surname import cz-mvcr",),
        "--allow-soft": ("relationship add", "relationship update", "relationship retarget", "relationship remove",
                         "relationship add-evidence", "relationship remove-evidence", "event update", "batch"),
        "--role": ("person set-age", "person set-occupation", "person remove-participant"),
        "--clear": ("person set-age", "person set-occupation"),
        "--from-role": ("person set-role",),
        "--keep-media": ("record remove",),
        "--cascade": ("record remove",),
        "--same-attempt": ("log add",),
    }.items():
        for command in commands:
            assert flag in routes[command]._option_string_actions, (command, flag)


def test_public_reference():
    from cli_reference import reference

    expected = (ROOT / "docs/cli-reference.md").read_text(encoding="utf-8")
    assert expected.splitlines() == reference().splitlines()


def test_usage_errors_on_every_route(capsys):
    import pytest
    from cli_reference import required_args

    parser = cli.build_parser()
    groups = set()
    for route, leaf in leaves(parser):
        names = route.split()
        groups.update(tuple(names[:i]) for i in range(len(names)))
        assert {"-h", "--help"} <= leaf._option_string_actions.keys(), route
        # A missing operand exercises required arguments. On routes without
        # any, put the unknown flag first, before even a REMAINDER argument.
        if not list(required_args(leaf)):
            names.append("--unknown-option")
        with pytest.raises(SystemExit) as exc:
            parser.parse_args(names)
        out, err = capsys.readouterr()
        assert exc.value.code == 2 and err and not out, route
    for group in sorted(groups):
        with pytest.raises(SystemExit) as exc:
            parser.parse_args(group)
        out, err = capsys.readouterr()
        assert exc.value.code == 2 and err and not out, group
