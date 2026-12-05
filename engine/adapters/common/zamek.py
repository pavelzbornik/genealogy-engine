"""Lock for concurrent rewrites of a whole data/*.json file (mista, fary, svazky).

Several threads run on a project at once (over ten on 20 Nov 2026). A tool that reads a file, changes it and rewrites
all of it would otherwise overwrite the others' changes or corrupt the file. `uprav_json` holds the lock <file>.lock
(the same one `zapis.py` uses) from the read to the rewrite and writes through a temp file named with the process id.

    zamek.uprav_json(path, lambda d: d.update({key: record}))

A tool that waits a long time on the network between reading and writing (mista.py) reads the file without the lock
and carries its changes over only at write time: `uprav_json(path, prenes_zmeny(original, new))`, which writes only
the added, changed and deleted keys.
"""
import contextlib, copy, json, os, time

CEKAT_S = 120   # a lock older than 2 minutes was left behind by a crashed process


@contextlib.contextmanager
def zamceno(path):
    zamek = path + ".lock"
    for _ in range(CEKAT_S * 10):
        try:
            os.close(os.open(zamek, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except (FileExistsError, PermissionError):
            try:
                if time.time() - os.path.getmtime(zamek) > CEKAT_S:
                    os.remove(zamek)
                    continue
            except OSError:
                pass
            time.sleep(0.1)
    else:
        raise SystemExit(f"Another write has held {zamek} for over 2 minutes. Check that it is not running, then delete the lock.")
    try:
        yield
    finally:
        os.remove(zamek)


def zapis_text(path, text):
    """Write the whole file at once through its own temp file (no lock; call it under `zamceno`)."""
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    for pokus in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:   # OneDrive locks the file briefly while it syncs it
            if pokus == 9:
                raise
            time.sleep(0.5)


def vychozi(d):
    return json.dumps(d, ensure_ascii=False, indent=1)


def uprav_json(path, zmena, serializuj=vychozi):
    """Read path under the lock, call zmena(d) (which changes d in place) and rewrite the file. Return the changed dict."""
    with zamceno(path):
        d = json.load(open(path, encoding="utf-8-sig")) if os.path.exists(path) else {}
        zmena(d)
        zapis_text(path, serializuj(d))
        return d


def prenes_zmeny(puvodni, nove):
    """Change for uprav_json: write to disk only the keys added, changed or deleted relative to `puvodni`."""
    puvodni = copy.deepcopy(puvodni)

    def zmena(d):
        for k, v in nove.items():
            if k not in puvodni or puvodni[k] != v:
                d[k] = v
        for k in puvodni:
            if k not in nove:
                d.pop(k, None)
    return zmena
