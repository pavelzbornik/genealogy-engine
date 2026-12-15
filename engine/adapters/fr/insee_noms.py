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


def _unique(names):
    """The names once each, by folded spelling, keeping the first spelling given."""
    seen = {}
    for n in names:
        seen.setdefault(_key(n), n)
    return seen


def compute_fr_lines(dep_path, nat_path, names_by_line):
    """Figures for each lineage, reading each file once."""
    wanted = {k for names in names_by_line.values() for k in _unique(names)}
    dep = {}  # key -> list of (département, births)
    for _, cells in _rows(dep_path, wanted):
        dep.setdefault(_key(cells[0]), []).append((cells[1], sum(int(c or 0) for c in cells[2:])))
    nat = {}  # key -> births per decade
    for _, cells in _rows(nat_path, wanted):
        counts = [int(c or 0) for c in cells[1:]]
        prev = nat.get(_key(cells[0]), [0] * len(counts))
        nat[_key(cells[0])] = [a + b for a, b in zip(prev, counts)]
    return {line: _stats(_unique(names), dep, nat) for line, names in names_by_line.items()}


def _stats(keys, dep, nat):
    by_name = {n: 0 for n in keys.values()}
    decades = dict.fromkeys(DECADES, 0)
    regions, pooled = {}, 0
    for key, name in keys.items():
        for code, births in dep.get(key, []):
            if code == "XX":
                pooled += births
            elif births:
                regions[code] = regions.get(code, 0) + births
        counts = nat.get(key, [])
        by_name[name] += sum(counts)
        for d, c in zip(DECADES, counts):
            decades[d] += c
        if key not in dep:
            pooled += sum(counts)
    total = sum(decades.values())
    return {
        "provider": "fr-insee", "edition": EDITION, "unit": "births", "period": PERIOD,
        "total": total, "by_name": by_name,
        "regions": dict(sorted(regions.items(), key=lambda kv: (-kv[1], kv[0]))),
        "pooled": pooled, "decades": decades if total else {},
    }


def compute_fr(dep_path, nat_path, names):
    return compute_fr_lines(dep_path, nat_path, {None: names})[None]


def provider(dep_path, nat_path):
    for path in (dep_path, nat_path):
        with open(path, "rb"):
            pass  # fail early with the OS error if a path is wrong
    return lambda names_by_line: compute_fr_lines(dep_path, nat_path, names_by_line)
