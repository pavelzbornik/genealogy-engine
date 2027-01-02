"""Add the missing prefix to volume IDs that registry entries stored before the volumes got one (5721 -> north_5721)."""
import copy
import os
from collections import Counter

from .edits import REGISTRIES, _sync_result
from .storage import CanonicalStore, read_json, workspace_lock, write_json_atomic
from .write_checks import check_changes


def _replace_volume_ids(obj, replace):
    """Pass every `*volume_id` and `*volume_ids` value through `replace`, in place, at any depth."""
    if isinstance(obj, list):
        for item in obj:
            _replace_volume_ids(item, replace)
    elif isinstance(obj, dict):
        for field, value in obj.items():
            if ("_" + field).endswith("_volume_id") and value not in (None, "") and not isinstance(value, (dict, list)):
                obj[field] = replace(value)
            elif ("_" + field).endswith("_volume_ids") and isinstance(value, list):
                kept = []
                for old in value:
                    new = replace(old)
                    if new == old or (new not in value and new not in kept):
                        kept.append(new)
                obj[field] = kept
            else:
                _replace_volume_ids(value, replace)


def prefix_volumes(root, prefixes=(), *, dry_run=False, allow_soft=False, db_path=None):
    """Replace an unknown ID when exactly one volume is called `<prefix>_<ID>`. List the others and leave them alone."""
    store = CanonicalStore(root)
    with workspace_lock(root):
        volumes = read_json(store.volumes_path(), {})
        by_number = {}
        for vid in volumes:
            prefix, sep, number = vid.partition("_")
            if sep and prefix and number and (not prefixes or prefix in prefixes):
                by_number.setdefault(number, []).append(vid)
        changes, changed, left = {}, [], []
        for kind in REGISTRIES:
            path = getattr(store, kind + "_path")()
            data = read_json(path, {})
            original = copy.deepcopy(data)
            rows = data.items() if isinstance(data, dict) else (
                (row.get("id"), row) for row in data if isinstance(row, dict))
            for key, row in rows:
                def replace(value):
                    if isinstance(value, str) and value in volumes:
                        return value
                    matches = sorted(by_number.get(value, ())) if isinstance(value, str) else []
                    entry = {"registry": kind, "id": key}
                    if len(matches) != 1:
                        left.append(dict(entry, volume_id=value, matches=matches))
                        return value
                    changed.append(dict(entry, **{"from": value, "to": matches[0],
                                                  "title": volumes[matches[0]].get("title")}))
                    return matches[0]
                _replace_volume_ids(row, replace)
            if data != original:
                changes[path] = data
        diff = {"added": [], "resolved": []}
        if changes:
            check_changes(root, changes, db_path=db_path, allow_soft=True, diff=diff)
        new_soft = [f for f in diff["added"] if f["severity"] == "soft"]
        if new_soft and not (dry_run or allow_soft):
            raise ValueError("New soft violations: " + "; ".join(f["message"] for f in new_soft)
                             + " (pass --allow-soft after checking them)")
        plan = {"files": sorted(os.path.relpath(path, root).replace("\\", "/") for path in changes),
                "prefixes": dict(Counter(c["to"].partition("_")[0] for c in changed)),
                "changed": changed, "left": left, "resolved_findings": diff["resolved"],
                "new_findings": [{key: f[key] for key in ("severity", "rule_id", "entity_ids", "message")}
                                 for f in diff["added"]]}
        if dry_run:
            return dict(plan, dry_run=True)
        written = []
        for path, data in changes.items():
            try:
                write_json_atomic(path, data)
            except OSError as exc:
                raise OSError(f"{exc}. Written before the failure: {', '.join(written) or 'nothing'}. "
                              "Run the command again to finish.") from exc
            written.append(os.path.relpath(path, root).replace("\\", "/"))
        return dict(plan, **(_sync_result(root, db_path) if changes else {}))
