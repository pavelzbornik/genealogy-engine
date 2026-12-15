"""MV ČR "Četnost jmen a příjmení" (January 2017): residents per surname, by office and year of birth.

The ministry release has two workbooks used here, each split over several sheets with a header row:
četnost-příjmení-obec.xls (one column per MV office code; column 0 = no locality, 3000 = total,
1–14 = regional sums) and četnost-příjmení-dnar.xls (one column per year of birth; column 0 = born
before the first listed year, 3000 = total). Male and female forms are separate rows.

MV office codes are mapped to RÚIAN ORP codes by engine/adapters/cz/mvcr_orp_map.json, built by
engine/web/scripts/build-surname-geo.py; the 22 Prague districts all map to Prague."""
import json
import os

EDITION = "2017"
MAP_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mvcr_orp_map.json")
_NEEDS_XLRD = ("cz-mvcr reads .xls files and needs xlrd, which the engine does not install; "
               "run with: uv run --with xlrd --no-project python <cli.py> surname import cz-mvcr …")


def _code(cell):
    try:
        return str(int(float(cell)))
    except (TypeError, ValueError):
        return None


def _matches(sheets, wanted):
    """Yield (header codes, row) for rows whose first cell is a wanted name, sheet by sheet."""
    for rows in sheets:
        codes = None
        for row in rows:
            if codes is None:
                codes = [_code(c) for c in row]
                continue
            if row and str(row[0]).strip().upper() in wanted:
                yield codes, row


def compute_cz(obec_sheets, dnar_sheets, names_by_line, orp_map):
    """Figures for each lineage. The sheets are iterables of rows; each sheet starts with its header."""
    wanted = {}
    for line, names in names_by_line.items():
        for name in names:
            wanted.setdefault(str(name).strip().upper(), []).append(line)
    per_name = {n: {"total": 0, "regions": {}, "pooled": 0, "decades": {}} for n in wanted}
    for codes, row in _matches(obec_sheets, wanted):
        acc = per_name[str(row[0]).strip().upper()]
        for code, value in zip(codes[1:], row[1:]):
            n = int(value or 0)
            if not n:
                continue
            if code == "0":
                acc["pooled"] += n
            elif code == "3000":
                acc["total"] += n
            elif code in orp_map:
                acc["regions"][orp_map[code]] = acc["regions"].get(orp_map[code], 0) + n
    first = last = None
    for codes, row in _matches(dnar_sheets, wanted):
        years = [int(c) for c in codes[1:] if c not in (None, "0", "3000")]
        first = min(years) // 10 * 10 if first is None else min(first, min(years) // 10 * 10)
        last = max(years) // 10 * 10 if last is None else max(last, max(years) // 10 * 10)
        acc = per_name[str(row[0]).strip().upper()]["decades"]
        for code, value in zip(codes[1:], row[1:]):
            n = int(value or 0)
            if not n or code in (None, "3000"):
                continue
            decade = str(min(years) // 10 * 10 if code == "0" else int(code) // 10 * 10)
            acc[decade] = acc.get(decade, 0) + n
    out = {}
    for line, names in names_by_line.items():
        keys = list(dict.fromkeys(str(n).strip().upper() for n in names))
        regions, decades, pooled = {}, {}, 0
        for k in keys:
            pooled += per_name[k]["pooled"]
            for code, n in per_name[k]["regions"].items():
                regions[code] = regions.get(code, 0) + n
            for d, n in per_name[k]["decades"].items():
                decades[d] = decades.get(d, 0) + n
        total = sum(per_name[k]["total"] for k in keys)
        if total and first is not None:
            decades = {str(d): decades.get(str(d), 0) for d in range(first, last + 10, 10)}
        out[line] = {
            "provider": "cz-mvcr", "edition": EDITION, "unit": "residents", "period": [2017, 2017],
            "total": total, "by_name": {k: per_name[k]["total"] for k in keys},
            "regions": dict(sorted(regions.items(), key=lambda kv: (-kv[1], kv[0]))),
            "pooled": pooled, "decades": decades if total else {},
        }
    return out


def _xls_sheets(path):
    import xlrd

    book = xlrd.open_workbook(path, on_demand=True)
    for name in book.sheet_names():
        sheet = book.sheet_by_name(name)
        yield (sheet.row_values(i) for i in range(sheet.nrows))
        book.unload_sheet(name)


def provider(obec_path, dnar_path):
    try:
        import xlrd  # noqa: F401
    except ImportError as exc:
        raise ValueError(_NEEDS_XLRD) from exc
    for path in (obec_path, dnar_path):
        with open(path, "rb"):
            pass  # fail early with the OS error if a path is wrong
    with open(MAP_PATH, encoding="utf-8") as fh:
        orp_map = json.load(fh)
    return lambda names_by_line: compute_cz(_xls_sheets(obec_path), _xls_sheets(dnar_path), names_by_line, orp_map)
