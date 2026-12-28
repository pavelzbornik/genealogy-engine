"""Personal invite links (engine invites) and the Netlify deploy (engine deploy netlify)."""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.__main__ import main
from engine.core import deploy, invites


def _ws(tmp_path, site=None, legacy=None):
    (tmp_path / "data").mkdir()
    (tmp_path / "project.json").write_text(json.dumps({"name": "T", "locale": "fr", "site": site or {}}), encoding="utf-8")
    if legacy is not None:
        (tmp_path / "data" / "pozvanky.json").write_text(json.dumps(legacy), encoding="utf-8")
    return tmp_path


def _sha(key):
    return hashlib.sha256(key.encode()).hexdigest()


# --- invites -----------------------------------------------------------------------------------------------------

def test_add_stores_only_the_hash(tmp_path):
    ws = _ws(tmp_path)
    entry, key = invites.add(ws, "Tante Anne", "2026-12-07")
    assert entry == {"id": "p1", "name": "Tante Anne", "hash": _sha(key), "created": "2026-12-07"}
    raw = (ws / "data" / "invites.json").read_text(encoding="utf-8")
    assert key not in raw
    assert json.loads(raw) == [entry]
    assert invites.add(ws, "B", "2026-12-07")[0]["id"] == "p2"


def test_rename_renew_revoke(tmp_path):
    ws = _ws(tmp_path)
    invites.add(ws, "A", "2026-12-01")
    old = invites.load(ws)[0]["hash"]
    assert invites.rename(ws, "p1", "Anne")["name"] == "Anne"
    entry, key = invites.renew(ws, "p1", "2026-12-07")
    assert entry["hash"] == _sha(key) != old and entry["created"] == "2026-12-07"
    assert invites.revoke(ws, "p1")["name"] == "Anne"
    assert invites.load(ws) == []


@pytest.mark.parametrize("call", [lambda ws: invites.rename(ws, "p9", "X"), lambda ws: invites.renew(ws, "p9", "d"),
                                  lambda ws: invites.revoke(ws, "p9"), lambda ws: invites.add(ws, "  ", "d")])
def test_bad_input_raises(tmp_path, call):
    with pytest.raises(ValueError):
        call(_ws(tmp_path))


def test_legacy_czech_file_keeps_its_keys(tmp_path):
    ws = _ws(tmp_path, legacy=[{"id": "p3", "jmeno": "Jana", "otisk": "aa", "vytvoreno": "2026-11-04"}])
    assert invites.load(ws) == [{"id": "p3", "name": "Jana", "hash": "aa", "created": "2026-11-04"}]
    invites.add(ws, "Petr", "2026-12-07")
    saved = json.loads((ws / "data" / "pozvanky.json").read_text(encoding="utf-8"))
    assert [s["jmeno"] for s in saved] == ["Jana", "Petr"] and saved[1]["id"] == "p4"
    assert not (ws / "data" / "invites.json").exists()


def test_cli_add_prints_link_once(tmp_path, capsys):
    ws = _ws(tmp_path, site={"url": "https://fam.netlify.app/"})
    assert main(["--root", str(ws), "invites", "add", "Anne"]) == 0
    out = capsys.readouterr().out
    key = out.split("?k=")[1].split()[0]
    assert "https://fam.netlify.app/?k=" in out and invites.load(ws)[0]["hash"] == _sha(key)
    assert main(["--root", str(ws), "invites", "list"]) == 0
    listed = capsys.readouterr().out
    assert "Anne" in listed and key not in listed


def test_cli_unknown_id_fails(tmp_path, capsys):
    assert main(["--root", str(_ws(tmp_path)), "invites", "revoke", "p7"]) == 1
    assert "p7" in capsys.readouterr().err


# --- deploy ------------------------------------------------------------------------------------------------------

def test_read_env_file(tmp_path):
    (tmp_path / ".env").write_text("# comment\nexport NETLIFY_AUTH_TOKEN='tok'\nNETLIFY_SITE_ID=\"abc\"\n\nOTHER = x\n",
                                   encoding="utf-8")
    assert deploy.read_env(tmp_path) == {"NETLIFY_AUTH_TOKEN": "tok", "NETLIFY_SITE_ID": "abc", "OTHER": "x"}
    assert deploy.read_env(tmp_path / "missing") == {}


def _built(tmp_path, site=None, env="NETLIFY_AUTH_TOKEN=tok\nNETLIFY_SITE_ID=site-1\n", gate=True):
    (tmp_path / "ws").mkdir()
    ws = _ws(tmp_path / "ws", site=site)
    if env is not None:
        (ws / ".env").write_text(env, encoding="utf-8")
    web = tmp_path / "web"
    (web / "dist-static").mkdir(parents=True)
    (web / "dist-static" / "index.html").write_text("x", encoding="utf-8")
    if gate:
        (web / "netlify" / "edge-functions").mkdir(parents=True)
        (web / "netlify" / "edge-functions" / "gate.js").write_text("x", encoding="utf-8")
        (web / "dist-static" / "login.html").write_text("x", encoding="utf-8")
    _stamp(ws, web, gated=(site or {}).get("auth_mode") == "netlify-invites" and gate)
    return ws, web


class _Runner:
    def __init__(self):
        self.calls = []

    def __call__(self, cmd, cwd, env):
        self.calls.append((cmd, cwd, env))
        return 0, json.dumps({"deploy_id": "abc", "deploy_url": "https://abc--fam.netlify.app"})


class _Publish:
    def __init__(self):
        self.calls = []

    def __call__(self, site_id, deploy_id, token):
        self.calls.append((site_id, deploy_id, token))
        return "https://fam.netlify.app"


class _Discard:
    def __init__(self):
        self.calls = []

    def __call__(self, deploy_id, token):
        self.calls.append((deploy_id, token))


def test_deploy_uses_workspace_env_not_the_shell(tmp_path, monkeypatch):
    monkeypatch.setenv("NETLIFY_AUTH_TOKEN", "other-account")
    monkeypatch.setenv("NETLIFY_SITE_ID", "other-site")
    ws, web = _gated(tmp_path)
    run, publish = _Runner(), _Publish()
    assert deploy._upload_static(ws, web, prod=True, runner=run, probe=_Probe(), publish=publish) == 0
    (cmd, cwd, env), = run.calls
    assert env["NETLIFY_AUTH_TOKEN"] == "tok" and env["NETLIFY_SITE_ID"] == "site-1"
    assert "tok" not in " ".join(cmd), "the token must not reach the command line"
    assert cmd[cmd.index("--site") + 1] == "site-1" and cmd[cmd.index("--dir") + 1] == "dist-static"
    assert "--prod" not in cmd, "upload a draft first, publish only after the gate check"
    assert "--no-build" in cmd and str(cwd) == str(web)
    assert publish.calls == [("site-1", "abc", "tok")]
    assert any(c.startswith("netlify-cli@") and c[len("netlify-cli@"):][0].isdigit() for c in cmd)


def test_draft_deploy_is_not_published(tmp_path):
    ws, web = _built(tmp_path, site={})
    run, publish = _Runner(), _Publish()
    assert deploy._upload_static(ws, web, prod=False, runner=run, publish=publish) == 0
    assert "--prod" not in run.calls[0][0] and publish.calls == []


@pytest.mark.parametrize("env", [None, "NETLIFY_SITE_ID=s\n", "NETLIFY_AUTH_TOKEN=t\n"])
def test_deploy_refuses_without_credentials(tmp_path, monkeypatch, env):
    monkeypatch.delenv("NETLIFY_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("NETLIFY_SITE_ID", raising=False)
    ws, web = _built(tmp_path, env=env)
    with pytest.raises(deploy.DeployError, match="NETLIFY_"):
        deploy._upload_static(ws, web, runner=_Runner())


def test_deploy_refuses_a_gated_site_without_gate(tmp_path):
    ws, web = _built(tmp_path, site={"auth_mode": "netlify-invites"}, gate=False)
    with pytest.raises(deploy.DeployError, match="gate"):
        deploy._upload_static(ws, web, runner=_Runner())


def test_deploy_refuses_without_build(tmp_path):
    ws, web = _built(tmp_path)
    (web / "dist-static" / "index.html").unlink()
    with pytest.raises(deploy.DeployError, match="build:static"):
        deploy._upload_static(ws, web, runner=_Runner())


def test_deploy_refuses_an_env_file_git_would_commit(tmp_path):
    import subprocess
    ws, web = _built(tmp_path)
    subprocess.run(["git", "init", "-q", str(ws)], check=True)
    with pytest.raises(deploy.DeployError, match=".gitignore"):
        deploy._upload_static(ws, web, runner=_Runner())
    (ws / ".gitignore").write_text(".env\n", encoding="utf-8")
    assert deploy._upload_static(ws, web, runner=_Runner(), publish=_Publish()) == 0


# --- review round 1 ----------------------------------------------------------------------------------------------

def test_empty_scaffold_invites_file_defers_to_legacy(tmp_path):
    ws = _ws(tmp_path, legacy=[{"id": "p1", "jmeno": "Jana", "otisk": "aa", "vytvoreno": "d"}])
    (ws / "data" / "invites.json").write_text("[]", encoding="utf-8")
    assert [e["hash"] for e in invites.load(ws)] == ["aa"]
    invites.revoke(ws, "p1")
    assert json.loads((ws / "data" / "pozvanky.json").read_text(encoding="utf-8")) == []


def test_two_filled_invite_files_are_refused(tmp_path):
    ws = _ws(tmp_path, legacy=[{"id": "p1", "jmeno": "Jana", "otisk": "aa", "vytvoreno": "d"}])
    (ws / "data" / "invites.json").write_text('[{"id": "p1", "name": "A", "hash": "bb", "created": "d"}]', encoding="utf-8")
    with pytest.raises(ValueError, match="both"):
        invites.load(ws)


def _stamp(ws, web, gated=True, root=None, hashes=None):
    hashes = [e["hash"] for e in invites.load(ws)] if hashes is None else hashes
    (web / ".static-build.json").write_text(json.dumps({
        "root": str(root or ws), "out_dir": str(web / "dist-static"), "gated": gated,
        "invites_digest": invites.digest(hashes)}), encoding="utf-8")


class _Probe:
    def __init__(self, status=401, body=None):
        self.status, self.urls = status, []
        self.body = deploy.GATE_MARKER if body is None else body

    def __call__(self, url):
        self.urls.append(url)
        return self.status, self.body


def _gated(tmp_path, **kw):
    ws, web = _built(tmp_path, site={"auth_mode": "netlify-invites"}, **kw)
    invites.add(ws, "A", "d")
    _stamp(ws, web)
    return ws, web


def test_deploy_refuses_a_stale_gate_after_revoke(tmp_path):
    ws, web = _gated(tmp_path)
    invites.revoke(ws, "p1")
    invites.add(ws, "B", "d")
    with pytest.raises(deploy.DeployError, match="build:static"):
        deploy._upload_static(ws, web, runner=_Runner(), probe=_Probe())


def test_deploy_refuses_a_build_of_another_workspace(tmp_path):
    ws, web = _gated(tmp_path)
    _stamp(ws, web, root=tmp_path / "other")
    with pytest.raises(deploy.DeployError, match="another workspace"):
        deploy._upload_static(ws, web, runner=_Runner(), probe=_Probe())


def test_deploy_refuses_without_build_stamp(tmp_path):
    ws, web = _gated(tmp_path)
    (web / ".static-build.json").unlink()
    with pytest.raises(deploy.DeployError, match="build:static"):
        deploy._upload_static(ws, web, runner=_Runner(), probe=_Probe())


def test_partial_env_file_does_not_borrow_from_the_shell(tmp_path, monkeypatch):
    monkeypatch.setenv("NETLIFY_AUTH_TOKEN", "other-account")
    ws, web = _gated(tmp_path, env="NETLIFY_SITE_ID=site-1\n")
    with pytest.raises(deploy.DeployError, match="NETLIFY_AUTH_TOKEN"):
        deploy._upload_static(ws, web, runner=_Runner(), probe=_Probe())


def test_inherited_netlify_vars_do_not_reach_the_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("NETLIFY_API_URL", "https://elsewhere")
    ws, web = _gated(tmp_path)
    run = _Runner()
    deploy._upload_static(ws, web, runner=run, probe=_Probe(), publish=_Publish())
    env = run.calls[0][2]
    assert "NETLIFY_API_URL" not in env and env["NETLIFY_AUTH_TOKEN"] == "tok"


def test_gated_deploy_checks_the_gate_is_live(tmp_path):
    ws, web = _gated(tmp_path)
    probe = _Probe(401)
    assert deploy._upload_static(ws, web, runner=_Runner(), probe=probe, publish=_Publish()) == 0
    assert probe.urls == ["https://abc--fam.netlify.app/"]


def test_open_draft_is_never_published_and_is_deleted(tmp_path):
    ws, web = _gated(tmp_path)
    publish, discard = _Publish(), _Discard()
    with pytest.raises(deploy.DeployError, match="not published"):
        deploy._upload_static(ws, web, runner=_Runner(), probe=_Probe(200), publish=publish, discard=discard)
    assert publish.calls == [] and discard.calls == [("abc", "tok")]


def test_a_401_that_is_not_the_gate_login_page_fails(tmp_path):
    ws, web = _gated(tmp_path)
    publish, discard = _Publish(), _Discard()
    with pytest.raises(deploy.DeployError, match="not published"):
        deploy._upload_static(ws, web, runner=_Runner(), probe=_Probe(401, "Password protected"), publish=publish,
                              discard=discard)
    assert publish.calls == [] and discard.calls == [("abc", "tok")]


def test_gated_draft_mode_still_checks_the_gate(tmp_path):
    ws, web = _gated(tmp_path)
    with pytest.raises(deploy.DeployError, match="not published"):
        deploy._upload_static(ws, web, prod=False, runner=_Runner(), probe=_Probe(200), discard=_Discard())


def test_failed_publish_is_reported(tmp_path):
    ws, web = _gated(tmp_path)

    def publish(site_id, deploy_id, token):
        raise OSError("503")
    with pytest.raises(deploy.DeployError, match="publish https://abc--fam.netlify.app in the Netlify UI"):
        deploy._upload_static(ws, web, runner=_Runner(), probe=_Probe(), publish=publish)


def test_unreachable_draft_is_not_published(tmp_path):
    import urllib.error
    ws, web = _gated(tmp_path)

    def probe(url):
        raise urllib.error.URLError("dns")
    publish = _Publish()
    with pytest.raises(deploy.DeployError, match="NOT verified"):
        deploy._upload_static(ws, web, runner=_Runner(), probe=probe, publish=publish, discard=_Discard())
    assert publish.calls == []


def test_unreadable_cli_output_is_not_published(tmp_path):
    ws, web = _gated(tmp_path)
    publish = _Publish()
    with pytest.raises(deploy.DeployError, match="not published"):
        deploy._upload_static(ws, web, runner=lambda c, w, e: (0, "{oops"), probe=_Probe(), publish=publish)
    assert publish.calls == []


def test_env_inline_comment_is_dropped(tmp_path):
    (tmp_path / ".env").write_text("NETLIFY_SITE_ID=abc # site of the second account\nQ='a # b'\nR=\"r\" # note\n",
                                   encoding="utf-8")
    assert deploy.read_env(tmp_path) == {"NETLIFY_SITE_ID": "abc", "Q": "a # b", "R": "r"}


def test_deploy_uses_resolved_env_when_dotenv_has_op_references(tmp_path, monkeypatch):
    monkeypatch.setenv("NETLIFY_AUTH_TOKEN", "resolved-tok")
    monkeypatch.setenv("NETLIFY_SITE_ID", "resolved-site")
    ws, web = _gated(
        tmp_path,
        env="NETLIFY_AUTH_TOKEN=op://Vault/Netlify/token\nNETLIFY_SITE_ID=op://Vault/Netlify/site_id\n",
    )
    run, publish = _Runner(), _Publish()
    assert deploy._upload_static(ws, web, prod=True, runner=run, probe=_Probe(), publish=publish) == 0
    (cmd, _, env), = run.calls
    assert env["NETLIFY_AUTH_TOKEN"] == "resolved-tok"
    assert env["NETLIFY_SITE_ID"] == "resolved-site"
    assert cmd[cmd.index("--site") + 1] == "resolved-site"
    assert publish.calls == [("resolved-site", "abc", "resolved-tok")]


def test_deploy_refuses_unresolved_op_reference_without_leaking_ref(tmp_path, monkeypatch):
    monkeypatch.delenv("NETLIFY_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("NETLIFY_SITE_ID", "site-1")
    secret_ref = "op://PrivateVault/SecretNetlifyItem/credential"
    ws, web = _gated(
        tmp_path,
        env=f"NETLIFY_AUTH_TOKEN={secret_ref}\nNETLIFY_SITE_ID=site-1\n",
    )
    with pytest.raises(deploy.DeployError) as exc:
        deploy._upload_static(ws, web, runner=_Runner(), probe=_Probe(), publish=_Publish())
    msg = str(exc.value)
    assert "NETLIFY_AUTH_TOKEN" in msg
    assert "op run" in msg
    assert secret_ref not in msg


def test_deploy_refuses_unresolved_op_reference_in_shell_without_dotenv(tmp_path, monkeypatch):
    secret_ref = "op://PrivateVault/SecretNetlifyItem/credential"
    monkeypatch.setenv("NETLIFY_AUTH_TOKEN", secret_ref)
    monkeypatch.setenv("NETLIFY_SITE_ID", "site-1")
    ws, web = _gated(tmp_path, env=None)
    with pytest.raises(deploy.DeployError) as exc:
        deploy._upload_static(ws, web, runner=_Runner(), probe=_Probe(), publish=_Publish())
    msg = str(exc.value)
    assert "NETLIFY_AUTH_TOKEN" in msg
    assert secret_ref not in msg


def test_invite_deploy_rebuilds_every_time_and_probes_book_files(tmp_path, monkeypatch):
    ws, web = _gated(tmp_path)
    builds = []

    def build(root, source, stage):
        builds.append(stage)
        assert not stage.joinpath("dist-static").exists()
        shutil.copytree(web, stage, dirs_exist_ok=True)
        _stamp(ws, stage)
        return ["books/vol/0.pdf", "books/vol/0-1.jpg"]

    monkeypatch.setattr(deploy, "_build_library", build)
    for prod in (False, True):
        probe, publish = _Probe(), _Publish()
        assert deploy.deploy_netlify(ws, web, prod=prod, runner=_Runner(), probe=probe, publish=publish) == 0
        assert [url.split(".app/")[1] for url in probe.urls] == ["", "books/vol/0.pdf", "books/vol/0-1.jpg"]
        assert bool(publish.calls) == prod
    assert len(set(builds)) == 2 and not any(stage.exists() for stage in builds)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_invite_deploys_keep_public_addresses_and_never_publish_the_key(tmp_path, monkeypatch):
    import os
    import subprocess
    from engine.core.layout import folder
    from engine.core.storage import CanonicalStore, write_json_atomic

    ws, _ = _gated(tmp_path, env=None)
    store = CanonicalStore(str(ws))
    pid = "brook_jon_1947"
    store.save_project(dict(store.load_project(), layout="english", root_person_id=pid))
    write_json_atomic(store.person_shard_path(pid), {
        pid: {"id": pid, "full_name": "Jon Brook", "restricted_events": ["birth"], "living_override": False}})
    run = subprocess.run
    addresses = []

    def build(cmd, *, cwd, env, check):
        if cmd[-1] != "build:static":
            return
        # Use the staged site's actual URL lookup, without installing npm packages or contacting a host.
        code = """import { listStaticSlugs } from './src/lib/db.ts';
          console.log(listStaticSlugs().ancestors[0]);"""
        slug = run(["node", "--input-type=module", "-e", code], cwd=cwd, env=env, check=check,
                   stdout=subprocess.PIPE, text=True).stdout.strip()
        assert slug.startswith("person-") and "brook" not in slug
        out = cwd / "dist-static"
        out.mkdir()
        (out / "index.html").write_text(slug, encoding="utf-8")

    def upload(root, stage, **options):
        out = stage / "dist-static"
        assert not list(out.rglob(".person-url-key*"))
        addresses.append((out / "index.html").read_text(encoding="utf-8"))
        return 0

    monkeypatch.setattr(deploy, "_credentials", lambda root: {})
    monkeypatch.setattr(deploy, "_bundle_books", lambda stage, project: [])
    monkeypatch.setattr(deploy, "_upload_static", upload)
    monkeypatch.setattr(deploy.subprocess, "run", build)
    for _ in range(2):
        assert deploy.deploy_netlify(ws, ROOT / "engine/web", prod=False) == 0
    assert addresses[0] == addresses[1]
    key = Path(folder(ws, "work")) / ".person-url-key"
    assert key.stat().st_size == 32
    if os.name != "nt":
        assert key.stat().st_mode & 0o777 == 0o600


def test_failed_book_build_never_uploads_previous_bundle(tmp_path, monkeypatch):
    ws, web = _gated(tmp_path)
    run = _Runner()

    def fail(*args):
        raise deploy.DeployError("book generation failed")

    monkeypatch.setattr(deploy, "_build_library", fail)
    with pytest.raises(deploy.DeployError, match="generation failed"):
        deploy.deploy_netlify(ws, web, runner=run)
    assert not run.calls


def test_open_site_keeps_print_build_and_refuses_leftover_books(tmp_path):
    ws, web = _built(tmp_path, site={})
    run = _Runner()
    assert deploy.deploy_netlify(ws, web, prod=False, runner=run) == 0
    (web / "dist-static/books").mkdir()
    with pytest.raises(deploy.DeployError, match="books"):
        deploy.deploy_netlify(ws, web, prod=False, runner=run)
    assert len(run.calls) == 1


def test_exposed_draft_pdf_blocks_publication(tmp_path):
    ws, web = _gated(tmp_path)
    discard, publish = _Discard(), _Publish()
    with pytest.raises(deploy.DeployError, match="not published"):
        deploy._upload_static(ws, web, runner=_Runner(), publish=publish, discard=discard,
                              probe=lambda url: (200, "") if url.endswith(".pdf") else (401, deploy.GATE_MARKER),
                              book_paths=["books/vol/0.pdf"])
    assert discard.calls and not publish.calls


def test_bundle_copies_only_complete_catalog_assets(tmp_path):
    generation = "a" * 32
    library = tmp_path / "books"
    files = library / generation
    files.mkdir(parents=True)
    (files / "0.pdf").write_bytes(b"pdf")
    (files / "0.html").write_bytes(b"private")
    page = tmp_path / "dist-static/book"
    page.mkdir(parents=True)
    (page / "index.html").write_text(f"{generation}/0.pdf {generation}/0-1.jpg")
    volume = dict(slug=None, edition="general", file="0.pdf", images=["0-1.jpg"])
    (library / "catalog.json").write_text(json.dumps(dict(id=generation, volumes=[volume])))
    with pytest.raises(deploy.DeployError, match="families"):
        deploy._bundle_books(tmp_path, {"lineages": [{"slug": "mills"}]})
    with pytest.raises(deploy.DeployError, match="Missing book asset"):
        deploy._bundle_books(tmp_path, {})
    (files / "0-1.jpg").write_bytes(b"preview")
    (files / "0.pdf").write_bytes(b"")
    with pytest.raises(deploy.DeployError, match="book asset"):
        deploy._bundle_books(tmp_path, {})
    (files / "0.pdf").write_bytes(b"pdf")
    paths = deploy._bundle_books(tmp_path, {})
    assert set(paths) == {f"books/{generation}/0.pdf", f"books/{generation}/0-1.jpg"}
    assert sorted(p.name for p in (page.parent / "books" / generation).iterdir()) == ["0-1.jpg", "0.pdf"]


def test_bundle_copies_the_posters_that_the_catalog_lists(tmp_path):
    generation = "a" * 32
    library = tmp_path / "books"
    files = library / generation
    files.mkdir(parents=True)
    page = tmp_path / "dist-static/book/index.html"
    page.parent.mkdir(parents=True)
    line = {"lineages": [{"slug": "mills"}]}
    volumes = [dict(slug=slug, edition="general", file=f"{i}.pdf", images=[f"{i}-1.jpg"]) for i, slug in enumerate((None, "mills"))]
    poster = dict(slug="mills", edition="general", size="a3", file="p0.pdf", image="p0.jpg", list="p0-list.pdf")
    books = ["0.pdf", "0-1.jpg", "1.pdf", "1-1.jpg"]
    names = [*books, "p0.pdf", "p0.jpg", "p0-list.pdf"]
    for name in [*names, "p1.pdf", "p0.html"]:
        (files / name).write_bytes(b"file")
    page.write_text(" ".join(f"{generation}/{name}" for name in names))

    def bundle(*posters, project=line):
        (library / "catalog.json").write_text(json.dumps(dict(id=generation, volumes=volumes, posters=posters)))
        shutil.rmtree(tmp_path / "dist-static/books", ignore_errors=True)
        paths = deploy._bundle_books(tmp_path, project)
        assert {f"books/{generation}/{p.name}" for p in (tmp_path / "dist-static/books" / generation).iterdir()} == set(paths)
        return sorted(Path(p).name for p in paths)

    assert bundle(poster) == sorted(names)
    assert bundle() == sorted(books)
    for change in ({"edition": "personal"}, {"slug": "other"}, {"slug": None}, {"size": "a9"}):
        with pytest.raises(deploy.DeployError, match="poster"):
            bundle({**poster, **change})
    with pytest.raises(deploy.DeployError, match="poster"):
        bundle(poster, poster)
    for change in ({"list": "p0.html"}, {"image": "../p0.jpg"}, {"file": "p1.pdf"}):
        with pytest.raises(deploy.DeployError, match="Invalid book asset"):
            bundle({**poster, **change})
    (files / "p0-list.pdf").write_bytes(b"")
    with pytest.raises(deploy.DeployError, match="Missing book asset"):
        bundle(poster)


def test_poster_links_follow_the_poster_across_deploys(tmp_path):
    old, new = "a" * 32, "b" * 32
    (tmp_path / "books").mkdir()
    (tmp_path / "dist-static").mkdir()
    poster = dict(slug="mills", edition="personal", size="a2", file="p5.pdf", image="p5.jpg", list="p5-list.pdf")
    (tmp_path / "books/catalog.json").write_text(json.dumps(dict(id=new, volumes=[], posters=[poster])))
    history = tmp_path / "links.json"
    history.write_text(json.dumps([[old, {"p1": ["mills", "a2-personal"], "p2": ["mills", "a2-general"]}]]))
    links = deploy._book_redirects(tmp_path, tmp_path / "work", history)
    assert (tmp_path / "dist-static/_redirects").read_text().splitlines() == [
        f"/books/{old}/p1{suffix} /books/{new}/p5{suffix} 302" for suffix in (".pdf", ".jpg", "-list.pdf")]
    assert links[-1] == [new, {"p5": ["mills", "a2-personal"]}]


def test_revoke_during_draft_check_stops_publication(tmp_path):
    ws, web = _gated(tmp_path)
    publish, discard = _Publish(), _Discard()

    def revoke(url):
        invites.revoke(ws, "p1")
        return 401, deploy.GATE_MARKER

    with pytest.raises(deploy.DeployError, match="not published"):
        deploy._upload_static(ws, web, runner=_Runner(), probe=revoke, publish=publish, discard=discard)
    assert discard.calls and not publish.calls


@pytest.mark.parametrize("file,data", [("books/catalog.json", {"id": "a" * 32, "volumes": [{}]}),
                                       ("netlify-book-links.json", [["b" * 32, None]])])
def test_malformed_book_history_stops_before_upload(tmp_path, monkeypatch, file, data):
    ws, web = _gated(tmp_path)
    bad = Path(deploy.folder(str(ws), "work")) / file
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_text(json.dumps(data))

    def build(root, source, stage):
        (stage / "books").mkdir()
        (stage / "books/catalog.json").write_text(json.dumps({"id": "c" * 32, "volumes": []}))
        return []

    monkeypatch.setattr(deploy, "_build_library", build)
    run = _Runner()
    with pytest.raises(deploy.DeployError, match="before upload"):
        deploy.deploy_netlify(ws, web, runner=run)
    assert not run.calls


def test_book_links_follow_the_volume_across_deploys(tmp_path, monkeypatch):
    ws, web = _gated(tmp_path)
    work = Path(deploy.folder(str(ws), "work"))
    (work / "books").mkdir(parents=True, exist_ok=True)
    old, older, first, second = [c * 32 for c in "abcd"]
    previous = {older: {"4": [None, "general"], "5": [None, "personal"], "6": ["gone", "general"]}}
    (work / "books/catalog.json").write_text(json.dumps({
        "id": old, "volumes": [{"slug": None, "edition": "general"}], "previous": previous}))
    generations = iter(["e" * 32, "f" * 32, first, second])
    rules = []

    def build(root, source, stage):
        generation = next(generations)
        shutil.copytree(web, stage, dirs_exist_ok=True)
        _stamp(ws, stage)
        files = stage / "books" / generation
        files.mkdir(parents=True)
        page = stage / "dist-static/book"
        page.mkdir()
        (page / "index.html").write_text(f"{generation}/0.pdf {generation}/0-1.jpg")
        for name in ("0.pdf", "0-1.jpg"):
            (files / name).write_bytes(b"book")
        volume = dict(slug=None, edition="general", file="0.pdf", images=["0-1.jpg"])
        (files.parent / "catalog.json").write_text(json.dumps(dict(id=generation, volumes=[volume])))
        (page.parent / "_redirects").write_text("/existing /current 200\n")
        return deploy._bundle_books(stage, {})

    def run(cmd, cwd, env):
        rules.append((Path(cwd) / "dist-static/_redirects").read_text().splitlines())
        return _Runner()(cmd, cwd, env)

    monkeypatch.setattr(deploy, "_build_library", build)
    assert deploy.deploy_netlify(ws, web, runner=lambda *_: (1, "")) == 1
    assert deploy.deploy_netlify(ws, web, prod=False, runner=run, probe=_Probe()) == 0
    assert not (work / "netlify-book-links.json").exists()
    for generation in (first, second):
        assert deploy.deploy_netlify(ws, web, runner=run, probe=_Probe(), publish=_Publish()) == 0
        expected = ["/existing /current 200"]
        for source, number in [(old, 0), (older, 4)] + ([(first, 0)] if generation == second else []):
            for suffix in (".pdf", "-1.jpg"):
                expected.append(f"/books/{source}/{number}{suffix} /books/{generation}/0{suffix} 302")
        assert sorted(rules[-1]) == sorted(expected)


def test_visibility_change_during_upload_blocks_personal_books(tmp_path):
    ws, web = _gated(tmp_path)
    publish, discard = _Publish(), _Discard()

    def restrict(url):
        project = json.loads((ws / "project.json").read_text())
        project["living_policy"] = {"show_on_web": False}
        (ws / "project.json").write_text(json.dumps(project))
        return 401, deploy.GATE_MARKER

    with pytest.raises(deploy.DeployError, match="not published"):
        deploy._upload_static(ws, web, runner=_Runner(), probe=restrict, publish=publish, discard=discard,
                              book_paths=["books/vol/0.pdf"])
    assert discard.calls and not publish.calls
