"""Lock for concurrent rewrites of a whole data/*.json file (mista, fary, svazky).

Several threads run on a project at once (over ten on 20 Nov 2026). A tool that reads a file, changes it and rewrites
all of it would otherwise overwrite the others' changes or corrupt the file. `update_json` holds the lock <file>.lock
(the same one `zapis.py` uses) from the read to the rewrite and writes through a temp file named with the process id.

    zamek.update_json(path, lambda d: d.update({key: record}))

A tool that waits a long time on the network between reading and writing (mista.py) reads the file without the lock
and carries its changes over only at write time: `update_json(path, carry_changes(original, new))`, which writes only
the added, changed and deleted keys.
"""
import contextlib, copy, functools, json, os, time


def _old_kwargs(**renamed):
    """Accept the Czech keyword names of a renamed function for one release, with a DeprecationWarning."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            for old, new in renamed.items():
                if old in k:
                    import warnings
                    warnings.warn(f"zamek.{fn.__name__}({old}=) is deprecated, use {new}=", DeprecationWarning, stacklevel=2)
                    if new in k:
                        raise TypeError(f"{fn.__name__}() got both {old}= and {new}=")
                    k[new] = k.pop(old)
            return fn(*a, **k)
        return inner
    return wrap

STALE_LOCK_S = 120   # a lock older than 2 minutes was left behind by a crashed process


@contextlib.contextmanager
def locked(path):
    lock_path = path + ".lock"
    for _ in range(STALE_LOCK_S * 10):
        try:
            os.close(os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except (FileExistsError, PermissionError):
            try:
                if time.time() - os.path.getmtime(lock_path) > STALE_LOCK_S:
                    os.remove(lock_path)
                    continue
            except OSError:
                pass
            time.sleep(0.1)
    else:
        raise SystemExit(f"Another write has held {lock_path} for over 2 minutes. Check that it is not running, then delete the lock.")
    try:
        yield
    finally:
        os.remove(lock_path)


def write_text(path, text):
    """Write the whole file at once through its own temp file (no lock; call it under `locked`)."""
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    for attempt in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:   # OneDrive locks the file briefly while it syncs it
            if attempt == 9:
                raise
            time.sleep(0.5)


def default_dumps(d):
    return json.dumps(d, ensure_ascii=False, indent=1)


@_old_kwargs(serializuj="serialize")
def update_json(path, change, serialize=default_dumps):
    """Read path under the lock, call change(d) (which changes d in place) and rewrite the file. Return the changed dict."""
    with locked(path):
        d = json.load(open(path, encoding="utf-8-sig")) if os.path.exists(path) else {}
        change(d)
        write_text(path, serialize(d))
        return d


@_old_kwargs(puvodni="original", nove="new")
def carry_changes(original, new):
    """Change for update_json: write to disk only the keys added, changed or deleted relative to `original`."""
    original = copy.deepcopy(original)

    def change(d):
        for k, v in new.items():
            if k not in original or original[k] != v:
                d[k] = v
        for k in original:
            if k not in new:
                d.pop(k, None)
    return change


# --- Czech names kept for one release ------------------------------------------------------------------------------
_DEPRECATED = {
    "CEKAT_S": "STALE_LOCK_S", "zamceno": "locked", "zapis_text": "write_text", "vychozi": "default_dumps",
    "uprav_json": "update_json", "prenes_zmeny": "carry_changes",
}


def __getattr__(name):
    """Old Czech names still resolve, with a DeprecationWarning, so open PRs and workspace scripts keep working."""
    new = _DEPRECATED.get(name)
    if new is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import warnings
    warnings.warn(f"zamek.{name} is deprecated, use zamek.{new}", DeprecationWarning, stacklevel=2)
    return globals()[new]
