"""Offline search of the Mémoire des hommes name databases (Ministère des Armées).

Mémoire des hommes publishes every name database (WWI and WWII military deaths, war graves, victims of German
repression, WWII civilian victims ...) as free CSV files on
https://www.memoiredeshommes.defense.gouv.fr/conflits-operations/telechargement-des-bases. The old
www.memoiredeshommes.sga.defense.gouv.fr host has a broken TLS chain and returns 403, so only the new host is used.

`fetch_bases` downloads each base once through the shared brake (`common/brake.py`) into a local cache. Some links
serve a zip of CSV files, others a bare CSV. `search` then reads the cached files offline, so a search sends no request.
Three header formats exist: a flat one (`nom;prenom;...`), the same with `fiche_nom;fiche_prenom` in the "annotation"
files of the WWI deaths base, and a block one (`bloc_etat_civil.nom;...`). A downloaded CSV without one of these name
columns is refused, so no file is skipped without notice.

The download page builds its list of links with JavaScript, so `BASES` holds the list as read on 7 December 2026
(page last updated 21 January 2026). When the site adds or moves a base, update `BASES`.
"""
from __future__ import annotations

import contextlib
import csv
import datetime as dt
import os
import re
import shutil
import sqlite3
import unicodedata
import urllib.request
import zipfile
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

HOST = "www.memoiredeshommes.defense.gouv.fr"
PAGE_URL = f"https://{HOST}/conflits-operations/telechargement-des-bases"
USER_AGENT = "genealogy-engine/1.0 (+https://github.com/pavelzbornik/genealogy-engine)"
REPOSITORY = "Mémoire des hommes"


def _dl(*pairs: str) -> List[str]:
    return [f"https://{HOST}/_recherche-images/download/{p}/0" for p in pairs]


# key -> (title on the download page, download links)
BASES: Dict[str, Tuple[str, List[str]]] = {
    "mpf-14-18": ("Morts pour la France de la Première Guerre mondiale",
                  _dl("38333/fichier/1461", "38333/fichier/1462", "38333/fichier/1463", "38333/fichier/1464")),
    "fusilles-14-18": ("Fusillés de la Première Guerre mondiale", _dl("38320/fichier/1448")),
    "aeronautique-14-18": ("Personnels de l'aéronautique militaire", _dl("38332/fichier/1460")),
    "deportes-14-18": ("Base des déportés-internés politiques ou résistants (1914-1918)", _dl("6815431/fichier/14461644")),
    "militaires-39-45": ("Militaires décédés pendant la Seconde Guerre mondiale", _dl("38328/fichier/1456")),
    "repression-allemande": ("Victimes de la répression allemande", _dl("38334/fichier/1465")),
    "victimes-civiles-39-45": ("Victimes civiles (1939-1945)", _dl("38340/fichier/14461643")),
    "deportes-resistants": ("Déportés-résistants", _dl("38341/fichier/1471")),
    "mont-valerien": ("Fusillés du Mont-Valérien", _dl("38329/fichier/1457")),
    "resistance-titres": ("Titres, homologations et services pour faits de résistance", _dl("38319/fichier/1447")),
    "medailles-resistance": ("Médaillés de la résistance", _dl("38323/fichier/1451")),
    "evse-39-45": ("Engagés volontaires étrangers pendant la Seconde Guerre mondiale", _dl("38321/fichier/1449")),
    "incorpores-de-force": ("Alsaciens-Mosellans incorporés de force", _dl("38324/fichier/1452")),
    "fafl": ("Forces Aériennes Françaises Libres", _dl("38335/fichier/1466")),
    "sepultures": ("Sépultures de guerre", _dl("38322/fichier/1450")),
    "registres-matricules": ("Registres de contrôles et registres matricules", _dl("38337/fichier/1468")),
    "colonies": ("Base des engagés et appelés des anciennes colonies françaises", _dl("38342/fichier/1472")),
    "bretagne-sud": ("Inscription maritime des sept quartiers de Bretagne-sud", _dl("6815433/fichier/14461645")),
    "indochine": ("Morts pour la France de la Guerre d'Indochine", _dl("38330/fichier/1458")),
    "coree": ("Militaires décédés pendant la Guerre de Corée", _dl("38327/fichier/1455")),
    "algerie": ("Morts pour la France de la Guerre d'Algérie, et des combats du Maroc et de la Tunisie",
                _dl("38331/fichier/1459")),
    "algerie-disparus": ("Militaires français portés disparus durant la Guerre d'Algérie", _dl("38339/fichier/1470")),
    "algerie-civils-disparus": ("Victimes civiles disparues durant la guerre d'Algérie", _dl("38338/fichier/1469")),
    "opex": ("Militaires décédés en opérations extérieures", _dl("38325/fichier/1453")),
    "toe": ("Militaires décédés sur les théâtres d'opérations extérieurs", _dl("38326/fichier/1454")),
    "service-nation": ("Morts pour le service de la Nation", _dl("38318/fichier/1446")),
}

FIELDS = ("base", "surname", "given", "birth_date", "birth_year", "birth_place", "birth_dept", "death_date",
          "death_place", "class", "number", "bureau", "unit", "conflict", "mention", "source", "link")

# Output field -> column of the flat format
_FLAT = {"surname": "nom", "given": "prenom", "conflict": "id_conflit_intitule",
         "birth_date": "naissance_jour_mois_annee", "birth_place": "id_naissance_lieu_intitule",
         "birth_dept": "id_naissance_departement_intitule", "death_date": "deces_jour_mois_annee",
         "death_place": "id_deces_lieu_intitule", "class": "classe", "number": "recrutement_matricule",
         "bureau": "id_recrutement_bureau_intitule", "unit": "id_unite_intitule",
         "mention": "id_mention_intitule", "link": "lien_ark_fiche"}
# The "annotation" files of mpf-14-18 use the flat columns with fiche_nom and fiche_prenom for the names.
_FICHE = dict(_FLAT, surname="fiche_nom", given="fiche_prenom")
# Output field -> column of the block format (dates are split into year, month and day columns). This format has no
# link to the person's page; `source` names the archive that holds the file.
_BLOC = {"surname": "bloc_etat_civil.nom", "given": "bloc_etat_civil.prenom",
         "conflict": "bloc_etat_civil.liaison_liste_conflit:titre",
         "birth_place": "bloc_lieu.liaison_liste_lieu_naissance:titre",
         "birth_dept": "bloc_lieu.liaison_liste_departement_naissance:titre",
         "death_place": "bloc_deces.liaison_liste_lieu_deces:titre", "class": "bloc_recrutement.classe",
         "number": "bloc_recrutement.matricule_recrutement",
         "bureau": "bloc_recrutement.liaison_liste_recrutement_bureau:titre",
         "unit": "bloc_unite.liaison_liste_unite:titre",
         "mention": "bloc_etat_civil.liaison_liste_mention:titre", "source": "bloc_cote_source.sources"}
_BLOC_DATES = {"birth_date": "bloc_date.date_naissance", "death_date": "bloc_date.date_deces_1"}


def default_cache_dir() -> str:
    from ..it.inventory import CACHE_DIR
    return os.path.join(CACHE_DIR, "mdh")


def normalize_name(name: str) -> str:
    """Upper-case ASCII letters and digits only: accents, case, hyphens, spaces and apostrophes fold away."""
    folded = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().upper()
    return "".join(c for c in folded if c.isalnum())


def _copy_checked(src: Any, dst: Any, expected: Optional[int]) -> int:
    """Copy src to dst; raise when fewer bytes came than Content-Length said (urllib does not raise on a cut-off body)."""
    n = 0
    while True:
        chunk = src.read(1 << 20)
        if not chunk:
            break
        dst.write(chunk)
        n += len(chunk)
    if expected is not None and n != expected:
        raise OSError(f"download cut off: {n} of {expected} bytes")
    return n


def _http_fetch(url: str, dest: str) -> None:
    from ..common import brake  # noqa: F401 – import patches http.client with the shared brake
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        length = (r.headers.get("Content-Length") or "").strip()
        _copy_checked(r, f, int(length) if length.isdigit() else None)


def _name_columns(header: List[str]) -> List[int]:
    return [i for i, h in enumerate(header) if h.strip() in ("nom", "nom_autre", "fiche_nom")
            or h.strip().endswith((".nom", ".nom_autre"))]


def _has_name_column(path: str) -> bool:
    csv.field_size_limit(2 ** 31 - 1)
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
        try:
            header = next(csv.reader(fh, delimiter=";"), None)
        except csv.Error:
            return False
    return bool(header and _name_columns(header))


@contextlib.contextmanager
def _base_lock(folder: str) -> Iterator[None]:
    """Exclusive lock on one base's folder, held for the whole fetch so two sessions never download it twice.

    Not brake._FileLock: that one also holds a process-wide thread lock that the brake itself takes during the
    download, which would deadlock.
    """
    with open(os.path.join(folder, ".lock"), "a+b") as f:
        if os.name == "nt":
            import msvcrt
            while True:
                try:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    pass
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _not_a_base(url: str, why: str) -> ValueError:
    return ValueError(f"{url} is not a Mémoire des hommes name database ({why}); nothing was kept. The download may "
                      "have been cut off, or the link may have moved: check the download page and BASES in fr/mdh.py")


def _stage(payload: str, staging: str, n: int, url: str) -> List[str]:
    """Check the payload and put its CSV files in `staging` under their final names.

    A zip's CSV members become <n>-<member index>-<basename> (member paths are ignored, macOS resource forks skipped);
    a bare CSV becomes <n>.csv. Every CSV must have a name column.
    """
    os.makedirs(staging)
    staged = []
    if zipfile.is_zipfile(payload):
        try:
            with zipfile.ZipFile(payload) as z:
                for i, info in enumerate(z.infolist()):
                    name = os.path.basename(info.filename.replace("\\", "/"))
                    if info.is_dir() or not name.lower().endswith(".csv") or name.startswith("._") \
                            or "__MACOSX" in info.filename:
                        continue
                    dest = os.path.join(staging, f"{n}-{i}-{name}")
                    with z.open(info) as src, open(dest, "wb") as f:
                        shutil.copyfileobj(src, f, 1 << 20)
                    staged.append(dest)
        except (zipfile.BadZipFile, OSError, EOFError) as exc:
            raise _not_a_base(url, f"damaged zip: {exc}")
        if not staged:
            raise _not_a_base(url, "zip without CSV files")
    else:
        dest = os.path.join(staging, f"{n}.csv")
        os.replace(payload, dest)
        staged.append(dest)
    bad = [os.path.basename(p) for p in staged if not _has_name_column(p)]
    if bad:
        raise _not_a_base(url, "no nom column in " + ", ".join(bad))
    return staged


def fetch_bases(
    cache_dir: str,
    keys: Optional[Sequence[str]] = None,
    *,
    bases: Optional[Dict[str, Tuple[str, List[str]]]] = None,
    fetch: Optional[Callable[[str, str], None]] = None,
) -> List[Dict[str, Any]]:
    """Download each link of each base once into <cache_dir>/<key>/; a link already on disk is skipped.

    A link counts as on disk only after its payload was checked (a zip or a CSV with a name column) and its CSV files
    were moved in; then its `.<n>.done` marker is written. A failed link raises and leaves no file behind.
    """
    bases = BASES if bases is None else bases
    fetch = fetch or _http_fetch
    keys = list(keys or bases)
    unknown = [k for k in keys if k not in bases]
    if unknown:
        raise ValueError(f"unknown base(s): {', '.join(unknown)}; `fr mdh list` shows the keys")
    report = []
    for key in keys:
        folder = os.path.join(cache_dir, key)
        os.makedirs(folder, exist_ok=True)
        done = 0
        with _base_lock(folder):
            for entry in os.listdir(folder):   # leftovers of a run that was killed; nobody else holds the lock
                if entry.startswith(".") and (".part." in entry or ".staging." in entry):
                    path = os.path.join(folder, entry)
                    shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
            for n, url in enumerate(bases[key][1], 1):
                marker = os.path.join(folder, f".{n}.done")
                if os.path.isfile(marker):
                    continue
                tmp = os.path.join(folder, f".{n}.part.{os.getpid()}")
                staging = os.path.join(folder, f".{n}.staging.{os.getpid()}")
                try:
                    fetch(url, tmp)
                    staged = _stage(tmp, staging, n, url)
                    for old in os.listdir(folder):   # files of an earlier, unfinished try of this link
                        if old == f"{n}.csv" or old.startswith(f"{n}-"):
                            os.remove(os.path.join(folder, old))
                    for path in staged:
                        os.replace(path, os.path.join(folder, os.path.basename(path)))
                finally:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                    shutil.rmtree(staging, ignore_errors=True)
                with open(marker, "w", encoding="utf-8", newline="\n") as f:
                    f.write(f"{url}\n{dt.date.today().isoformat()}\n")
                done += 1
        report.append({"key": key, "title": bases[key][0], "downloaded": done, "folder": folder})
    return report


def _cell(row: List[str], idx: Dict[str, int], col: str) -> str:
    i = idx.get(col)
    return row[i].strip() if i is not None and i < len(row) else ""


def _bloc_date(row: List[str], idx: Dict[str, int], col: str) -> str:
    y, m, d = (_cell(row, idx, f"{col}:{p}Debut") for p in ("annee", "mois", "jour"))
    if not y:
        return ""
    if m and d and m.isdigit() and d.isdigit():
        return f"{y}-{int(m):02d}-{int(d):02d}"
    return f"{y}-{int(m):02d}" if m.isdigit() else y


def _year(date: str) -> str:
    m = re.search(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)", date)
    return m.group(1) if m else ""


def _words(text: str) -> List[str]:
    folded = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().upper()
    return re.findall(r"[A-Z0-9]+", folded)


def _has_words(text: str, words: List[str]) -> bool:
    """True when `words` occur in `text` as consecutive whole words, so "Ain" never matches "Saint-Fictif"."""
    have = _words(text)
    return any(have[i:i + len(words)] == words for i in range(len(have) - len(words) + 1))


def _rows(path: str) -> Iterator[Tuple[Dict[str, str], List[str]]]:
    """Each row as an output record, plus the normalized names it can match on (nom and nom_autre)."""
    csv.field_size_limit(2 ** 31 - 1)   # some cells (sources, notes) exceed the 128 KiB default
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
        rd = csv.reader(fh, delimiter=";")
        header = next(rd, None)
        if not header:
            return
        idx = {h.strip(): i for i, h in enumerate(header)}
        name_cols = _name_columns(header)
        if not name_cols:
            return
        flat = "nom" in idx or "fiche_nom" in idx
        cols = _FLAT if "nom" in idx else _FICHE if flat else _BLOC
        for row in rd:
            names = [n for n in (normalize_name(row[i]) for i in name_cols if i < len(row)) if n]
            if not names:
                continue
            rec = {f: _cell(row, idx, c) for f, c in cols.items()}
            if not flat:
                for f, c in _BLOC_DATES.items():
                    rec[f] = _bloc_date(row, idx, c)
            rec["birth_year"] = _year(rec.get("birth_date", ""))
            yield rec, names


def _complete(cache_dir: str, key: str) -> bool:
    """Every link of a known base has its done marker; a folder for a key not in BASES counts once it holds a CSV."""
    folder = os.path.join(cache_dir, key)
    if key not in BASES:
        return bool(_csv_files(folder))
    return all(os.path.isfile(os.path.join(folder, f".{n}.done")) for n in range(1, len(BASES[key][1]) + 1))


def _base_folders(cache_dir: str) -> List[str]:
    if not os.path.isdir(cache_dir):
        return []
    return sorted(k for k in os.listdir(cache_dir) if os.path.isdir(os.path.join(cache_dir, k)))


def cached_bases(cache_dir: str) -> List[str]:
    """Bases whose download finished."""
    return [k for k in _base_folders(cache_dir) if _complete(cache_dir, k)]


def _csv_files(folder: str) -> List[str]:
    return sorted(os.path.join(folder, f) for f in os.listdir(folder)
                  if f.lower().endswith(".csv") and not f.startswith((".", "._")))


def _blank(value: str) -> bool:
    return not value or not value.strip("0-/ ")   # empty, or a null date such as 0000-00-00


def _merge(into: Dict[str, str], other: Dict[str, str]) -> None:
    """Fill blank fields of `into` from `other`; when both hold different values, keep both, joined by " | "."""
    for f in FIELDS:
        a, b = into.get(f, ""), other.get(f, "")
        if _blank(b) or b in a.split(" | "):
            continue
        into[f] = b if _blank(a) else f"{a} | {b}"


def search(
    cache_dir: str,
    surnames: Iterable[str],
    *,
    bases: Optional[Sequence[str]] = None,
    place: str = "",
    born_from: Optional[int] = None,
    born_to: Optional[int] = None,
) -> Dict[str, Any]:
    """Rows whose surname (nom or nom_autre) equals one of `surnames` after normalization.

    The words of `place` must occur, as whole words, in the birthplace or the birth department. A row without a birth
    year passes the year filter, so a missing year never hides a candidate.
    """
    wanted = sorted({normalize_name(s) for s in surnames} - {""})
    place_w = _words(place)
    finished = [k for k in cached_bases(cache_dir) if not bases or k in bases]
    incomplete = [k for k in _base_folders(cache_dir) if k not in finished and (not bases or k in bases)
                  and not _complete(cache_dir, k)]
    # a CSV without a name column can't be searched, so its base must not be claimed as covered
    unreadable = [k for k in finished
                  if not all(_has_name_column(p) for p in _csv_files(os.path.join(cache_dir, k)))]
    searched = [k for k in finished if k not in unreadable]
    hits: List[Dict[str, str]] = []
    if not wanted:
        return {"surnames": [], "searched": [], "incomplete": incomplete, "unreadable": unreadable, "hits": [],
                "coverage": []}
    wanted_set = set(wanted)
    seen: Dict[Any, Dict[str, str]] = {}
    for key in searched:
        for path in _csv_files(os.path.join(cache_dir, key)):
            for rec, names in _rows(path):
                if not wanted_set.intersection(names):
                    continue
                if place_w and not _has_words(rec["birth_place"], place_w) \
                        and not _has_words(rec["birth_dept"], place_w):
                    continue
                year = int(rec["birth_year"]) if rec["birth_year"] else None
                if year is not None and ((born_from is not None and year < born_from)
                                         or (born_to is not None and year > born_to)):
                    continue
                hit = dict({f: "" for f in FIELDS}, **rec, base=key)
                # the main file and each annotation row repeat a person, with part of the fields: merge by link
                row_key = (key, hit["link"]) if hit["link"] else tuple(hit[f] for f in FIELDS)
                if row_key in seen:
                    _merge(seen[row_key], hit)
                else:
                    seen[row_key] = hit
                    hits.append(hit)
    note = "offline search of the downloaded CSV for " + ", ".join(wanted)
    if place:
        note += f"; born in {place}"
    if born_from is not None or born_to is not None:
        note += f"; born {'' if born_from is None else born_from}-{'' if born_to is None else born_to}"
    coverage = []
    for key in searched:
        n = sum(1 for h in hits if h["base"] == key)
        coverage.append({"repository": REPOSITORY, "collection": BASES.get(key, (key, []))[0], "checked": "index",
                         "access": "script", "url": PAGE_URL, "note": f"{note}; {n} hit(s)"})
    return {"surnames": wanted, "searched": searched, "incomplete": incomplete, "unreadable": unreadable, "hits": hits,
            "coverage": coverage}


def family_surnames(db_path: str) -> List[str]:
    """Distinct surnames and maiden surnames of the people in the main family component."""
    con = sqlite3.connect(db_path)
    try:
        rows = con.execute("""SELECT p.surname, p.maiden_surname FROM persons p
                              JOIN person_computed pc ON pc.person_id = p.id
                              WHERE pc.in_main_component = 1""").fetchall()
    finally:
        con.close()
    seen: Dict[str, str] = {}
    for row in rows:
        for name in row:
            if name and normalize_name(name):
                seen.setdefault(normalize_name(name), name.strip())
    return sorted(seen.values(), key=normalize_name)


def format_search(res: Dict[str, Any]) -> str:
    lines = ["\t".join(FIELDS)]
    lines += ["\t".join(h.get(f, "").replace("\t", " ") for f in FIELDS) for h in res["hits"]]
    lines.append(f"# {len(res['hits'])} hit(s) for {len(res['surnames'])} surname(s) in {len(res['searched'])} base(s)")
    if res.get("unreadable"):
        lines.append(f"# not searched, a CSV has no name column (delete the folder and fetch again): {', '.join(res['unreadable'])}")
    if res.get("incomplete"):
        lines.append(f"# not searched, download unfinished (rerun `fr mdh fetch`): {', '.join(res['incomplete'])}")
    if res["coverage"]:
        import json
        lines.append("\ncoverage (for `log add`):")
        lines.append(json.dumps(res["coverage"], ensure_ascii=False, indent=1))
    return "\n".join(lines) + "\n"
