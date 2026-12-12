"""Deploy the static build (engine/web/dist-static) to Netlify with the workspace's own account.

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
import shutil
import subprocess
import urllib.error
import urllib.request
from typing import Callable, Dict, List, Optional, Tuple

from . import invites
from .storage import read_json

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


def deploy_netlify(root, web_dir, prod: bool = True, message: Optional[str] = None,
                   runner: Callable[[List[str], str, Dict[str, str]], Tuple[int, str]] = _run,
                   probe: Callable[[str], int] = _status,
                   publish: Callable[[str, str, str], str] = _publish,
                   discard: Callable[[str, str], None] = _discard) -> int:
    """Upload a draft, check its gate, then publish that same deploy (prod) or leave it as a draft.

    A production deploy is never uploaded with --prod: a draft whose gate fails the check never reaches the live URL.
    """
    root, web_dir = str(root), str(web_dir)
    if _env_would_be_committed(root):
        raise DeployError(".env holds the Netlify token but git would commit it: add `.env` to .gitignore "
                          "(and `git rm --cached .env` if it is already tracked).")
    env = _credentials(root)
    out, gated = _checked_build(root, web_dir)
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
        try:
            status, body = probe(deploy_url + "/")
        except (OSError, ValueError) as e:
            raise refuse(f"could not reach {deploy_url}/ ({e}): the gate is NOT verified")
        if status != 401 or GATE_MARKER not in body:
            raise refuse(f"the draft {deploy_url}/ answered {status} without a link, not 401 with the invite login "
                         "page: its gate does not work")
        print("Checked: without a link the draft answers 401 with the invite login page.")
    if prod:
        try:
            live = publish(env["NETLIFY_SITE_ID"], deploy_id, env["NETLIFY_AUTH_TOKEN"])
        except (OSError, ValueError) as e:
            raise DeployError(f"publishing the checked draft failed ({e}); publish {deploy_url} in the Netlify UI.")
        print(f"Published: {live or deploy_url}")
    return 0
