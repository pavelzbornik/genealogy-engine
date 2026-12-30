"""See docs/packaging.md for the wheel check."""
import json
import os
import secrets
import subprocess
import sys
import threading
from http.client import HTTPConnection
from importlib import metadata
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def output(*args):
    return subprocess.check_output(args, encoding="utf-8").strip()


def check_desk(engine_dir):
    from engine.core.desk_server import server

    with server(None, secrets.token_urlsafe()) as desk:
        thread = threading.Thread(target=desk.serve_forever)
        thread.start()
        try:
            for name in ("index.html", "desk.js", "profile.js", "evidence.js", "tree.js", "labels.js", "desk.css"):
                client = HTTPConnection(*desk.server_address, timeout=5)
                client.request("GET", "/" if name == "index.html" else "/" + name)
                response = client.getresponse()
                assert response.status == 200, name
                assert response.read() == (engine_dir / "desk" / name).read_bytes()
                client.close()
        finally:
            desk.shutdown()
            thread.join()


def check_install(version, python):
    import engine

    assert ".".join(map(str, sys.version_info[:2])) == python
    directory = Path(engine.__file__).parent
    assert directory.is_relative_to(Path(sys.prefix))
    dist = metadata.distribution("genealogy-engine")
    assert dist.version == engine.__version__ == version
    assert dist.metadata["Requires-Python"] == ">=3.9"
    assert not dist.requires
    cli = Path(sys.executable).with_name("genealogy-engine.exe" if os.name == "nt" else "genealogy-engine")
    assert output(cli, "--version") == f"genealogy-engine {version}"
    assert output(sys.executable, "-I", "-m", "engine", "--version") == f"genealogy-engine {version}"
    check_desk(directory)

    tree = Path("tree")
    output(cli, "init", tree, "--id", "sample", "--name", "Sample", "--locale", "fr",
           "--root-name", "Iris Meadow", "--root-sex", "F", "--root-birth-year", "1840")
    assert (tree / "work/engine.sqlite").is_file()
    managed = tree / ".agents/skills"
    marker = managed / ".engine_managed.json"
    assert "archives-fr" in json.loads(marker.read_text(encoding="utf-8"))["managed_skills"]
    skills = directory / "skills"
    manifest = json.loads((skills / "manifest.json").read_text(encoding="utf-8"))["skills"]
    output(cli, "--root", tree, "skills", "sync", "--adapters", *sorted({s["group"] for s in manifest}))
    names = sorted(s["name"] for s in manifest)
    assert json.loads(marker.read_text(encoding="utf-8"))["managed_skills"] == names
    for name in names:
        pointer = tree / ".claude/skills" / name / "SKILL.md"
        assert f".agents/skills/{name}/SKILL.md" in pointer.read_text(encoding="utf-8")
        for path in (skills / name).rglob("*"):
            if path.is_file():
                assert (managed / path.relative_to(skills)).read_bytes() == path.read_bytes()

    output(cli, "--root", tree, "export", "gedcom", "-o", "tree.ged")
    assert "Iris /Meadow/" in Path("tree.ged").read_text(encoding="utf-8")
    output(cli, "--root", tree, "export", "chart", "fan", "I1", "-o", "fan.html")
    assert "Meadow" in Path("fan.html").read_text(encoding="utf-8")
    # Surname books share two sets of boundaries with the optional website.
    project = tree / "project.json"
    config = json.loads(project.read_text(encoding="utf-8"))
    config["lineages"] = [{"slug": "meadow", "name": "Meadow", "forms": ["Meadow"]}]
    project.write_text(json.dumps(config), encoding="utf-8")
    for provider, code in (("cz-mvcr", "3107"), ("fr-insee", "75")):
        stats = {"provider": provider, "total": 42, "regions": {code: 42}}
        data = json.dumps({"meadow": {"stats": stats}})
        (tree / "data/surnames.json").write_text(data, encoding="utf-8")
        book = Path(provider + ".html")
        output(cli, "--root", tree, "export", "book", "--scope", "surname", "--target", "meadow", "-o", book)
        assert 'class="atlas-svg"' in book.read_text(encoding="utf-8"), provider
    print(f"Passed on Python {sys.version.split()[0]} with genealogy-engine {version}", flush=True)


def check_builds(tmp):
    checkout = tmp / "checkout"
    output("git", "checkout-index", "--all", f"--prefix={checkout}/")
    files = output("git", "ls-files", "-z", "engine", ":!engine/web", ":!engine/adapters/fr/coverage.md")
    expected = set(files.rstrip("\0").split("\0"))
    expected.update({"engine/web/src/data/geo/cz-orp.json", "engine/web/src/data/geo/fr-departements.json"})
    standalone = tmp / "standalone"
    source = (sys.executable, "-I", checkout / "cli.py", "--root", checkout)
    version = output(*source, "--version").split()[1]
    output(*source, "export", "engine-package", standalone)
    os.environ.pop("PYTHONPATH", None)
    os.environ.pop("PYTHONHOME", None)
    for root in (checkout, standalone):
        print(f"Building {root.name}", flush=True)
        output("uv", "build", "--wheel", "--quiet", "--out-dir", root / "dist", root)
        wheel, = (root / "dist").glob("*.whl")
        with ZipFile(wheel) as archive:
            actual = {name for name in archive.namelist() if name.startswith("engine/")}
            assert actual == expected, actual ^ expected
            for name in expected:
                assert archive.read(name) == (checkout / name).read_bytes(), name
        for python in ("3.9", "3.14"):
            work = tmp / f"{root.name}-{python}"
            work.mkdir()
            env = work / "venv"
            output("uv", "venv", "--quiet", "--python", python, env)
            exe = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            output("uv", "pip", "install", "--quiet", "--python", exe, "--no-deps", wheel)
            subprocess.run([exe, "-I", __file__, version, python], cwd=work, check=True)


if __name__ == "__main__":
    if len(sys.argv) == 3:
        check_install(*sys.argv[1:])
    else:
        with TemporaryDirectory() as tmp:
            check_builds(Path(tmp))
