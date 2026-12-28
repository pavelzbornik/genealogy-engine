"""Build private sites with fresh books and deploy static sites to Netlify with the workspace's own account.

Credentials come from the workspace's .env (NETLIFY_AUTH_TOKEN, NETLIFY_SITE_ID). When that file exists both keys must
be in it (plain values or `op://` references resolved via `op run --env-file .env`), and no other NETLIFY_* variable
from the shell reaches the CLI, so two workspaces on one machine deploy to two Netlify accounts without `netlify login`
or `netlify switch`. When `.env` uses `op://` references, resolved values are read from `os.environ`, so do not export
`NETLIFY_AUTH_TOKEN` or `NETLIFY_SITE_ID` in the parent shell. The token goes to the CLI through the environment, never
on the command line.

build-static.mjs leaves a stamp (engine/web/.static-build.json) naming the workspace it built and the invite list its
gate holds. The deploy refuses a build of another workspace or a gate older than the invite list. It always uploads a
draft first, checks that a gated draft answers 401 with the invite login page to a visitor without a link, and only then
publishes that same deploy; a draft that fails the check is deleted.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from typing import Callable, Dict, List, Optional, Tuple

from . import invites
from .layout import folder
from .storage import read_json, write_json_atomic

NETLIFY_CLI = "netlify-cli@27.20.1"
REQUIRED = ("NETLIFY_AUTH_TOKEN", "NETLIFY_SITE_ID")
STAMP = ".static-build.json"
# In the gate's login page (engine/web/gate/login.template.html); a 401 without it is not our gate.
GATE_MARKER = '<meta name="genealogy-invite-gate" content="login">'
API = "https://api.netlify.com/api/v1"


class DeployError(RuntimeError):
    pass


def read_env(root) -> Dict[str, str]:
    """KEY=VALUE lines of <root>/.env; blank lines, # comments (also after an unquoted value) and `export ` work."""
    path = os.path.join(str(root), ".env")
    if not os.path.exists(path):
        return {}
    values: Dict[str, str] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key.startswith("export "):
                key = key[len("export "):].strip()
            value = value.strip()
            if value[:1] in ("'", '"') and value.find(value[0], 1) > 0:
                value = value[1:value.find(value[0], 1)]   # quoted; anything after the closing quote is a comment
            elif " #" in value:
                value = value.split(" #", 1)[0].rstrip()
            values[key] = value
    return values


def _env_would_be_committed(root) -> bool:
    """True when <root> is a git work tree with a .env that git tracks or does not ignore."""
    root = str(root)
    if not os.path.exists(os.path.join(root, ".env")) or shutil.which("git") is None:
        return False
    inside = subprocess.run(["git", "-C", root, "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True)
    if inside.returncode != 0:
        return False
    tracked = subprocess.run(["git", "-C", root, "ls-files", "--error-unmatch", ".env"], capture_output=True)
    ignored = subprocess.run(["git", "-C", root, "check-ignore", "-q", ".env"], capture_output=True)
    return tracked.returncode == 0 or ignored.returncode != 0


def _credentials(root) -> Dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("NETLIFY_")}
    env_path = os.path.join(str(root), ".env")
    has_env_file = os.path.exists(env_path)
    source = read_env(root) if has_env_file else dict(os.environ)
    missing = [k for k in REQUIRED if not source.get(k)]
    if missing:
        raise DeployError(f"missing {', '.join(missing)} in {env_path} "
                          "(token: Netlify > User settings > Applications > Personal access tokens; "
                          "site id: Project configuration > General).")
    resolved: Dict[str, str] = {}
    unresolved: List[str] = []
    for k in REQUIRED:
        val = source[k]
        if val.strip().startswith("op://"):
            env_val = os.environ.get(k, "") if has_env_file else ""
            if env_val and not env_val.strip().startswith("op://"):
                resolved[k] = env_val
            else:
                unresolved.append(k)
        else:
            resolved[k] = val
    if unresolved:
        raise DeployError(
            f"unresolved 1Password reference for {', '.join(unresolved)}; "
            "run the command under `op run --env-file .env -- ...`."
        )
    env.update(resolved)
    return env


def _checked_build(root: str, web_dir: str) -> Tuple[str, bool]:
    """Output folder of the last build:static and whether its gate is on; raises when it may not go out."""
    rebuild = f"run `npm run build:static` in {web_dir}"
    stamp = read_json(os.path.join(web_dir, STAMP), None)
    if not stamp:
        raise DeployError(f"no static build stamp in {web_dir}: {rebuild} first.")
    if os.path.realpath(stamp.get("root", "")) != os.path.realpath(root):
        raise DeployError(f"the static build in {web_dir} is of another workspace ({stamp.get('root')}): {rebuild} "
                          "from this workspace (check GENEALOGY_MEDIA_ROOT).")
    out = stamp.get("out_dir") or os.path.join(web_dir, "dist-static")
    if not os.path.exists(os.path.join(out, "index.html")):
        raise DeployError(f"no static build in {out}: {rebuild} first.")
    gated = (read_json(os.path.join(root, "project.json"), {}).get("site") or {}).get("auth_mode") == "netlify-invites"
    if not gated and stamp.get("gated"):
        raise DeployError("Site access settings changed. Rebuild before publishing.")
    if gated:
        gate = os.path.join(web_dir, "netlify", "edge-functions", "gate.js")
        if not (stamp.get("gated") and os.path.exists(gate) and os.path.exists(os.path.join(out, "login.html"))):
            raise DeployError(f"site.auth_mode is netlify-invites but the build has no invite gate: {rebuild}; "
                              "refusing to publish an open site.")
        try:
            current = invites.digest(e["hash"] for e in invites.load(root))
        except ValueError as e:
            raise DeployError(str(e))
        if stamp.get("invites_digest") != current:
            raise DeployError(f"the invite list changed since the last build, so the gate is stale: {rebuild}.")
    return out, gated


def _run(cmd: List[str], cwd: str, env: Dict[str, str]) -> Tuple[int, str]:
    res = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, text=True)
    return res.returncode, res.stdout


def _status(url: str) -> Tuple[int, str]:
    """HTTP status and body of a GET without cookies or redirects followed."""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    try:
        with urllib.request.build_opener(NoRedirect).open(urllib.request.Request(url, method="GET"), timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def _publish(site_id: str, deploy_id: str, token: str) -> str:
    """Make an uploaded draft the live deploy (Netlify API "restore deploy"; no new upload). Returns the site URL."""
    req = urllib.request.Request(
        f"{API}/sites/{site_id}/deploys/{deploy_id}/restore", method="POST",
        headers={"Authorization": f"Bearer {token}", "User-Agent": "genealogy-engine"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.loads(r.read().decode("utf-8") or "{}")
    return data.get("ssl_url") or data.get("url") or ""


def _discard(deploy_id: str, token: str) -> None:
    """Delete a draft that failed its gate check, so no open copy of the site stays online."""
    req = urllib.request.Request(f"{API}/deploys/{deploy_id}", method="DELETE",
                                 headers={"Authorization": f"Bearer {token}", "User-Agent": "genealogy-engine"})
    urllib.request.urlopen(req, timeout=60).close()


# Paths relative to web/. Preserve the sibling imports without copying the rest of the engine or workspace.
_BUILD_INPUTS = (
    "src", "gate", "scripts", "package.json", "package-lock.json", "tsconfig.json", "astro.config.mjs", "netlify.toml",
    "../ontology/glossary.json", "../ontology/year_spans.json", "../ontology/year_words.json",
)


def _build_library(root: Path, source: Path, stage: Path) -> List[str]:
    """Build the private site and a fresh catalog from one isolated database."""
    from .db import sync_db

    if stage.parent.resolve() == Path(folder(root, "work")).resolve():
        raise DeployError("The web project and ontology need an isolated staging directory.")
    project = read_json(root / "project.json", {})
    if not invites.load(root):
        raise DeployError("Add an invite before building the private site.")
    for name in _BUILD_INPUTS:
        src, dest = source / name, stage / name
        if src.is_dir():
            shutil.copytree(src, dest)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
    db = stage / "engine.sqlite"
    sync_db(str(root), db_path=str(db))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("NETLIFY_", "GENEALOGY_"))}
    env.update(GENEALOGY_ENGINE_DB=str(db), GENEALOGY_MEDIA_ROOT=str(root), GENEALOGY_STATIC_BOOKS="1")
    # The database is temporary. Give the build the private work folder, never a copy of the key to publish.
    env["GENEALOGY_PERSON_URL_KEY_DIR"] = folder(root, "work")
    npm = "npm.cmd" if os.name == "nt" else "npm"
    for cmd in ([npm, "ci", "--no-audit", "--no-fund"],
                ["uv", "run", "--script", str(source / "scripts/publish-books.py"), str(root),
                 "--database", str(db), "--force"],
                [npm, "run", "build:static"]):
        subprocess.run(cmd, cwd=stage, env=env, check=True)
    if project != read_json(root / "project.json", {}):
        raise DeployError("Project settings changed during the build. Run the deployment again.")
    return _bundle_books(stage, project)


def _files(item: dict) -> List[str]:
    """The files of a volume or a poster in the book catalog."""
    return [item["file"], *(item["images"] if "images" in item else (item["image"], item["list"]))]


def _bundle_books(stage: Path, project: dict) -> List[str]:
    """Copy only assets listed in the freshly rendered catalog, never its working files."""
    from .book_library import POSTER_SIZES

    library = stage / "books"
    out = stage / "dist-static"
    page = (out / "book/index.html").read_text(encoding="utf-8")
    catalog = read_json(library / "catalog.json", {})
    generation = catalog.get("id", "")
    if not re.fullmatch("[a-f0-9]{32}", generation):
        raise DeployError("Missing or invalid book catalog.")
    targets = [None] + [line["slug"] for line in project.get("lineages") or [] if line.get("slug")]
    editions = ["general"]
    if (project.get("living_policy") or {}).get("show_on_web") is True:
        editions.append("personal")
    volumes = catalog.get("volumes", [])
    if [(v["slug"], v["edition"]) for v in volumes] != [(s, e) for s in targets for e in editions]:
        raise DeployError("The book catalog does not match the site's families and editions.")
    # A tree may have too many names for a small sheet, so a poster may be missing, but never be one too many.
    posters = catalog.get("posters", [])
    choices = [(p["slug"], p["edition"], p["size"]) for p in posters]
    if len(set(choices)) != len(choices) or any(
            slug is None or slug not in targets or edition not in editions or size not in POSTER_SIZES
            for slug, edition, size in choices):
        raise DeployError("The posters do not match the site's families and editions.")
    dest = out / "books" / generation
    paths = []
    book, poster = r"[0-9]+(?:\.pdf|-[0-9]+\.jpg)", r"p[0-9]+(?:\.pdf|\.jpg|-list\.pdf)"
    for item, pattern in [*((v, book) for v in volumes), *((p, poster) for p in posters)]:
        if pattern == book and not item["images"]:
            raise DeployError("Missing book preview.")
        for name in _files(item):
            if not re.fullmatch(pattern, name) or f"{generation}/{name}" not in page:
                raise DeployError("Invalid book asset or missing library link.")
            src = library / generation / name
            if not src.is_file() or not src.stat().st_size:
                raise DeployError(f"Missing book asset {name}.")
            paths.append(f"books/{generation}/{name}")
    dest.mkdir(parents=True)
    for path in paths:
        name = Path(path).name
        shutil.copyfile(library / generation / name, dest / name)
    return paths


def _book_redirects(stage: Path, work: Path, history: Path) -> list:
    """Resolve old downloads by family and edition, as the SSR book endpoint does. Only the
    files just copied by _bundle_books can be targets. No family names go into the rules."""
    from .book_library import KEEP_LINKS, links

    current = read_json(stage / "books/catalog.json")
    if not current:
        return []
    generation = current["id"]
    # Each deployment builds in an empty directory. Keep production links independently
    # of the local library, whose catalog can change between two deployments.
    saved = read_json(history, [])
    local = read_json(work / "books/catalog.json", {})
    if not isinstance(saved, list) or not isinstance(local, dict):
        raise ValueError("Invalid book catalog or link history.")
    previous = dict(local.get("previous", {}))
    if local.get("id"):
        previous[local["id"]] = links(local)
    previous.update(saved)
    kinds = links(current)
    files = {Path(item["file"]).stem: _files(item) for item in [*current["volumes"], *current.get("posters", [])]}
    lines = []
    for old, entries in previous.items():
        if not re.fullmatch("[0-9a-f]{32}", old) or not isinstance(entries, dict):
            raise ValueError("Invalid book generation in link history.")
        if old == generation:
            continue
        for number, family in entries.items():
            if not re.fullmatch("p?[0-9]+", number) or not isinstance(family, list) or len(family) != 2:
                raise ValueError("Invalid book volume in link history.")
            matches = [now for now, kind in kinds.items() if kind == family]
            if len(matches) != 1:
                continue
            for name in files[matches[0]]:
                suffix = name.removeprefix(matches[0])
                lines.append(f"/books/{old}/{number}{suffix} /books/{generation}/{name} 302\n")
    with (stage / "dist-static/_redirects").open("a", encoding="utf-8", newline="\n") as out:
        out.writelines(lines)
    return [*saved, [generation, kinds]][-KEEP_LINKS:]


def deploy_netlify(root, web_dir, prod: bool = True, message: Optional[str] = None, **options) -> int:
    """Rebuild invite-only deployments, including drafts. Open sites keep their print build."""
    root = Path(root).resolve()
    options.update(prod=prod, message=message)
    project = read_json(root / "project.json", {})
    if (project.get("site") or {}).get("auth_mode") != "netlify-invites":
        return _upload_static(root, web_dir, **options)
    if _env_would_be_committed(root):
        raise DeployError(".env would be committed. Ignore it before deploying.")
    _credentials(root)  # Fail before a long build if the account is unavailable.
    work = Path(folder(str(root), "work"))
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="family-site-", dir=work) as directory:
        stage = Path(directory) / "web"
        stage.mkdir()
        history = work / "netlify-book-links.json"
        try:
            paths = _build_library(root, Path(web_dir).resolve(), stage)
            links = _book_redirects(stage, work, history)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError) as exc:
            raise DeployError(f"Book build failed before upload: {exc}") from exc
        result = _upload_static(root, stage, book_paths=paths, **options)
        if prod and result == 0 and links:
            write_json_atomic(history, links)
        return result


def _upload_static(root, web_dir, prod: bool = True, message: Optional[str] = None,
                   runner: Callable[[List[str], str, Dict[str, str]], Tuple[int, str]] = _run,
                   probe: Callable[[str], Tuple[int, str]] = _status,
                   publish: Callable[[str, str, str], str] = _publish,
                   discard: Callable[[str, str], None] = _discard,
                   book_paths: Optional[List[str]] = None) -> int:
    """Upload a draft, check its gate, then publish that same deploy (prod) or leave it as a draft.

    A production deploy is never uploaded with --prod: a draft whose gate fails the check never reaches the live URL.
    """
    root, web_dir = str(root), str(web_dir)
    if _env_would_be_committed(root):
        raise DeployError(".env holds the Netlify token but git would commit it: add `.env` to .gitignore "
                          "(and `git rm --cached .env` if it is already tracked).")
    env = _credentials(root)
    project = read_json(os.path.join(root, "project.json"), {})
    out, gated = _checked_build(root, web_dir)
    if not gated and (book_paths or os.path.exists(os.path.join(out, "books"))):
        raise DeployError("Refusing to publish private books without the invite gate.")
    print("Invite gate on." if gated else "WARNING: OPEN SITE, no invite gate (project.json site.auth_mode).")
    npx = "npx.cmd" if os.name == "nt" else "npx"
    cmd = [npx, "-y", NETLIFY_CLI, "deploy", "--no-build", "--json", "--dir", os.path.relpath(out, web_dir),
           "--site", env["NETLIFY_SITE_ID"]]
    if message:
        cmd += ["--message", message]
    code, stdout = runner(cmd, web_dir, env)
    if code != 0:
        return code
    try:
        result = json.loads(stdout[stdout.index("{"):stdout.rindex("}") + 1])
        deploy_id, deploy_url = result["deploy_id"], result["deploy_url"].rstrip("/")
    except (ValueError, KeyError, AttributeError):
        raise DeployError("netlify-cli did not print the deploy JSON, so the draft was not published. "
                          "Check the deploy in the Netlify UI.")
    print(f"Draft uploaded: {deploy_url}")
    if gated:
        def refuse(reason: str):
            try:
                discard(deploy_id, env["NETLIFY_AUTH_TOKEN"])
                gone = "The draft was deleted."
            except (OSError, ValueError) as e:
                gone = f"Deleting the draft failed ({e}): delete {deploy_url} in the Netlify UI now."
            return DeployError(f"{reason}, so the draft was not published. {gone}")
        for path in ["", *(book_paths or [])]:
            url = deploy_url + "/" + path
            try:
                status, body = probe(url)
            except (OSError, ValueError) as e:
                raise refuse(f"could not reach {url} ({e}): the gate is NOT verified")
            if status != 401 or GATE_MARKER not in body:
                raise refuse(f"the draft {url} answered {status} without a link, not 401 with the invite login "
                             "page: its gate does not work")
        if project != read_json(os.path.join(root, "project.json"), {}):
            raise refuse("Project settings changed during upload")
        try:
            _checked_build(root, web_dir)
        except DeployError as exc:
            raise refuse(str(exc)) from exc
        print("Checked: without a link the draft answers 401 with the invite login page.")
    if prod:
        try:
            live = publish(env["NETLIFY_SITE_ID"], deploy_id, env["NETLIFY_AUTH_TOKEN"])
        except (OSError, ValueError) as e:
            raise DeployError(f"publishing the checked draft failed ({e}); publish {deploy_url} in the Netlify UI.")
        print(f"Published: {live or deploy_url}")
    return 0
