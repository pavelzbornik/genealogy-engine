"""INSEE Fichier des noms (2018 edition): births per surname, by département and decade, 1891–2000.

Download noms2008dep_txt.zip and noms2008nat_txt.zip from https://www.insee.fr/fr/statistiques/3536630.
Both are tab-separated, Latin-1, with a header row. The départemental file lists a name in a
département only with at least 30 births there over the period; the rest goes to the `XX` row.
The national file lists names with at least 30 births nationally, so it holds every name the
départemental file has; totals and decades come from it."""
import unicodedata

EDITION = "2018"
PERIOD = [1891, 2000]
DECADES = [str(y) for y in range(1891, 2000, 10)]


def _key(name):
    folded = unicodedata.normalize("NFKD", str(name).strip().upper())
    return "".join(c for c in folded if not unicodedata.combining(c))


def _rows(path, wanted):
    with open(path, encoding="latin-1", newline="") as fh:
        header = fh.readline().rstrip("\r\n").split("\t")
        width = len(header)
        for line in fh:
            cells = line.rstrip("\r\n").split("\t")
            if len(cells) == width and _key(cells[0]) in wanted:
                yield header, cells


def compute_fr(dep_path, nat_path, names):
    keys = {_key(n): n for n in names}
    by_name = {n: 0 for n in names}
    decades = dict.fromkeys(DECADES, 0)
    regions, pooled, dep_seen = {}, 0, set()
    for _, cells in _rows(dep_path, keys):
        counts = [int(c or 0) for c in cells[2:]]
        dep_seen.add(_key(cells[0]))
        if cells[1] == "XX":
            pooled += sum(counts)
        elif sum(counts):
            regions[cells[1]] = regions.get(cells[1], 0) + sum(counts)
    for _, cells in _rows(nat_path, keys):
        key = _key(cells[0])
        counts = [int(c or 0) for c in cells[1:]]
        by_name[keys[key]] += sum(counts)
        for d, c in zip(DECADES, counts):
            decades[d] += c
        if key not in dep_seen:
            pooled += sum(counts)
    total = sum(decades.values())
    return {
        "provider": "fr-insee", "edition": EDITION, "unit": "births", "period": PERIOD,
        "total": total, "by_name": by_name,
        "regions": dict(sorted(regions.items(), key=lambda kv: (-kv[1], kv[0]))),
        "pooled": pooled, "decades": decades if total else {},
    }


def provider(dep_path, nat_path):
    for path in (dep_path, nat_path):
        with open(path, "rb"):
            pass  # fail early with the OS error if a path is wrong
    return lambda names_by_line: {line: compute_fr(dep_path, nat_path, names) for line, names in names_by_line.items()}
