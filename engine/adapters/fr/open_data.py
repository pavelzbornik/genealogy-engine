"""Clean-room read-only French open-data adapter.

Default sources (always enabled when present in ``data_dir``):
  - INSEE Fichier des décès (Parquet + mandatory opposition CSV via ``insee.py``)
  - Base Léonore (Légion d'honneur CSV via ``leonore.py``)
  - Mémoire des hommes (local CSV cache via ``mdh.py``)
  - INSEE Fichier des noms (surname counts via ``insee_noms.py``)
  - INSEE COG (historical/current commune lookup via ``cog.py``)

Optional opt-in sources (OFF by default):
  - ``include_sirene=True``: INSEE Sirene (strictly ``statutDiffusion == 'O'``, zero home street addresses)
  - ``include_elus=True``: RNE Élus (zero political party / nuance stored)
"""
from __future__ import annotations

import csv
import datetime
import hashlib
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import insee as fr_insee
from . import insee_noms as fr_insee_noms
from . import leonore as fr_leonore
from . import mdh as fr_mdh
from .cog import FrCogProvider

FR_BIG_CITIES = frozenset({
    "paris", "lyon", "marseille", "toulouse", "nice",
    "nantes", "strasbourg", "montpellier", "bordeaux", "lille",
})

FR_VOLUMES = {
    "insee_deces": {
        "id": "insee_deces",
        "archive": "INSEE",
        "portal": "data.gouv.fr",
        "title": "Fichier des personnes décédées (INSEE)",
        "url": "https://www.data.gouv.fr/datasets/fichier-des-personnes-decedees",
    },
    "leonore": {
        "id": "base_leonore",
        "archive": "Archives nationales (Base Léonore)",
        "portal": "leonore.archives-nationales.culture.gouv.fr",
        "title": "Base Léonore – dossiers de la Légion d'honneur",
        "url": "https://www.leonore.archives-nationales.culture.gouv.fr/",
    },
    "mdh": {
        "id": "mdh_mpf_14_18",
        "archive": "Ministère des Armées (Mémoire des hommes)",
        "portal": "memoiredeshommes.defense.gouv.fr",
        "title": "Mémoire des hommes – bases nominatives",
        "url": "https://www.memoiredeshommes.defense.gouv.fr/",
    },
    "sirene": {
        "id": "insee_sirene",
        "archive": "INSEE (Sirene)",
        "portal": "annuaire-entreprises.data.gouv.fr",
        "title": "Répertoire Sirene des entreprises",
        "url": "https://annuaire-entreprises.data.gouv.fr/",
    },
    "rne_elus": {
        "id": "mi_rne_elus",
        "archive": "Ministère de l'Intérieur (RNE)",
        "portal": "data.gouv.fr",
        "title": "Répertoire national des élus (RNE)",
        "url": "https://www.data.gouv.fr/datasets/repertoire-national-des-elus-1",
    },
}

_SOLE_TRADER_CJ_PREFIX = "1"  # INSEE catégorie juridique 1000 = Entrepreneur individuel


def norm_fr_surname(name: str) -> str:
    folded = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().upper()
    return "".join(ch for ch in folded if ch.isalnum())


def _pick_first(folder: Path, pattern: str) -> Optional[Path]:
    if not folder.is_dir():
        return None
    hits = sorted(folder.glob(pattern))
    return hits[-1] if hits else None


def _iso_from_any(raw: Any) -> Tuple[Optional[str], Optional[int]]:
    s = str(raw or "").strip()
    if not s:
        return None, None
    m = re.match(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$", s[:10])
    if m:
        y = int(m.group(1))
        if 1700 <= y <= 2100:
            mo = int(m.group(2)) if m.group(2) else 0
            dy = int(m.group(3)) if m.group(3) else 0
            if mo and dy:
                try:
                    datetime.date(y, mo, dy)
                except ValueError:
                    return None, None
                return f"{y:04d}-{mo:02d}-{dy:02d}", y
            if m.group(2):
                if 1 <= mo <= 12:
                    return f"{y:04d}-{mo:02d}", y
                return None, None
            return f"{y:04d}", y
    m2 = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", s)
    if m2:
        d, mo, y = int(m2.group(1)), int(m2.group(2)), int(m2.group(3))
        if 1700 <= y <= 2100:
            if mo and d:
                try:
                    datetime.date(y, mo, d)
                except ValueError:
                    return None, None
                return f"{y:04d}-{mo:02d}-{d:02d}", y
            if 1 <= mo <= 12:
                return f"{y:04d}-{mo:02d}", y
            return f"{y:04d}", y
    return None, None


def _stable_fr_id(prefix: str, *parts: Any) -> str:
    key = "|".join(str(p or "").strip() for p in parts)
    return f"{prefix}_{hashlib.sha1(key.encode('utf-8')).hexdigest()[:12]}"


def _default_rne_role(filename: str) -> str:
    low = filename.lower()
    if "maires" in low:
        return "Maire"
    if "epci" in low:
        return "Conseiller communautaire"
    if "departement" in low:
        return "Conseiller départemental"
    if "region" in low:
        return "Conseiller régional"
    if "depute" in low:
        return "Député"
    if "senat" in low:
        return "Sénateur"
    if "europe" in low:
        return "Député européen"
    if "municip" in low:
        return "Conseiller municipal"
    return "Élu"


def fr_cache_status(data_dir: Path | str) -> Dict[str, Any]:
    """Inspect local French open-data cache availability without modifying anything."""
    base = Path(data_dir).expanduser().resolve()
    deces_pq = base / "insee_deces" / "deces.parquet"
    opp_csv = _pick_first(base / "insee_deces", "fichier-opposition-deces-*.csv")
    leonore_csv = base / "leonore" / "base_leonore.csv"
    mdh_dir = base / "mdh"
    cog_dir = base / "cog"
    sirene_ul = base / "sirene" / "StockUniteLegale.parquet"
    sirene_etab = base / "sirene" / "StockEtablissement.parquet"
    rne_dir = base / "rne_elus"
    noms_dep = _pick_first(base / "insee_noms", "noms*dep*.txt") or _pick_first(base / "insee_noms", "noms*d*p*.txt")
    noms_nat = _pick_first(base / "insee_noms", "noms*nat*.txt")

    try:
        import duckdb  # type: ignore[import-not-found]  # noqa: F401
        has_duckdb = True
    except ImportError:
        has_duckdb = False
    try:
        import pyarrow  # type: ignore[import-not-found]  # noqa: F401
        has_pyarrow = True
    except ImportError:
        has_pyarrow = False

    return {
        "country": "FR",
        "data_dir": str(base),
        "duckdb_installed": has_duckdb,
        "pyarrow_installed": has_pyarrow,
        "datasets": {
            "insee_deces": {
                "available": deces_pq.is_file(),
                "path": str(deces_pq),
                "opposition_csv": str(opp_csv) if opp_csv else None,
            },
            "leonore": {"available": leonore_csv.is_file(), "path": str(leonore_csv)},
            "mdh": {
                "available": mdh_dir.is_dir() and any(mdh_dir.rglob("*.csv")),
                "path": str(mdh_dir),
            },
            "cog": {
                "available": cog_dir.is_dir() and bool(_pick_first(cog_dir, "v_commune_*.csv")),
                "path": str(cog_dir),
            },
            "insee_noms": {
                "available": bool(noms_dep and noms_nat),
                "dep_path": str(noms_dep) if noms_dep else None,
                "nat_path": str(noms_nat) if noms_nat else None,
            },
            "sirene": {
                "available": sirene_ul.is_file(),
                "opt_in": True,
                "path": str(sirene_ul),
                "etablissement_path": str(sirene_etab) if sirene_etab.is_file() else None,
            },
            "rne_elus": {
                "available": rne_dir.is_dir() and any(rne_dir.glob("elus-*.csv")),
                "opt_in": True,
                "path": str(rne_dir),
            },
        },
    }


def load_fr_surname_counts(data_dir: Path | str, surnames: Iterable[str]) -> Dict[str, int]:
    """Return national birth counts (1891–2000) per surname using ``insee_noms`` when cached."""
    base = Path(data_dir).expanduser().resolve()
    noms_dir = base / "insee_noms"
    dep = _pick_first(noms_dir, "noms*dep*.txt") or _pick_first(noms_dir, "noms*d*p*.txt")
    nat = _pick_first(noms_dir, "noms*nat*.txt")
    if not dep or not nat:
        return {}
    names = [s for s in surnames if s and s.strip()]
    if not names:
        return {}
    stats = fr_insee_noms.compute_fr(str(dep), str(nat), names)
    return {k: int(v) for k, v in (stats.get("by_name") or {}).items()}


def _search_sirene(
    sirene_dir: Path,
    wanted: Set[str],
    cog_provider: Optional[FrCogProvider] = None,
    cog_index_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Search INSEE Sirene Parquet files strictly for statutDiffusion == 'O' (zero home street addresses)."""
    ul_path = sirene_dir / "StockUniteLegale.parquet"
    etab_path = sirene_dir / "StockEtablissement.parquet"
    if not ul_path.is_file():
        return {"entries": [], "excluded_non_diffusible": 0}
    try:
        import duckdb  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Searching Sirene Parquet files requires optional package 'duckdb'."
        ) from exc

    con = duckdb.connect(":memory:")
    entries: List[Dict[str, Any]] = []
    excluded_non_diffusible = 0
    try:
        wanted_list = sorted(wanted)
        ph = ",".join("?" for _ in wanted_list)
        # Inspect both diffusible and non-diffusible counts so we explicitly report opt-out exclusions
        sql = f"""
            SELECT siren, statutDiffusionUniteLegale, categorieJuridiqueUniteLegale,
                   dateCreationUniteLegale, sexeUniteLegale,
                   prenom1UniteLegale, prenomUsuelUniteLegale,
                   nomUniteLegale, nomUsageUniteLegale, denominationUniteLegale,
                   activitePrincipaleUniteLegale
            FROM read_parquet(?)
            WHERE regexp_replace(upper(strip_accents(trim(coalesce(nomUniteLegale, '')))), '[^A-Z0-9]', '', 'g') IN ({ph})
               OR regexp_replace(upper(strip_accents(trim(coalesce(nomUsageUniteLegale, '')))), '[^A-Z0-9]', '', 'g') IN ({ph})
        """
        rows = con.execute(sql, [str(ul_path), *wanted_list, *wanted_list]).fetchall()

        sirens_ok = []
        parsed_ul = []
        for r in rows:
            siren, statut, cj, d_crea, sexe, p1, p_usuel, nom, nom_usage, denom, ape = r
            if str(statut or "").strip().upper() != "O":
                excluded_non_diffusible += 1
                continue
            siren_s = re.sub(r"[^0-9]", "", str(siren or "").strip())
            if len(siren_s) != 9:
                continue
            sirens_ok.append(siren_s)
            parsed_ul.append((siren_s, str(cj or "").strip(), d_crea, sexe, p1, p_usuel, nom, nom_usage, denom, ape))

        # Fetch siege commune only (never street or house number!) from StockEtablissement
        siege_commune: Dict[str, Tuple[str, str]] = {}
        if sirens_ok and etab_path.is_file():
            ph_s = ",".join("?" for _ in sirens_ok)
            etab_sql = f"""
                SELECT siren, statutDiffusionEtablissement, codeCommuneEtablissement, libelleCommuneEtablissement
                FROM read_parquet(?)
                WHERE etablissementSiege = true AND siren IN ({ph_s})
            """
            for siren_e, st_e, c_code, c_lib in con.execute(etab_sql, [str(etab_path), *sirens_ok]).fetchall():
                if str(st_e or "").strip().upper() != "O":
                    continue
                siege_commune[str(siren_e).strip()] = (str(c_code or "").strip(), str(c_lib or "").strip())

        for siren_s, cj, d_crea, sexe, p1, p_usuel, nom, nom_usage, denom, ape in parsed_ul:
            given = str(p_usuel or p1 or "").strip().title()
            nom_s = str(nom or "").strip()
            nom_u = str(nom_usage or "").strip()
            # Keep whichever surname actually matched the queried target set (so married usage names
            # cannot bypass common-surname filtering under an unrelated maiden/usage surname).
            if nom_u and norm_fr_surname(nom_u) in wanted:
                surname = nom_u
                maiden = nom_s if (nom_s and norm_fr_surname(nom_s) != norm_fr_surname(nom_u)) else None
            elif nom_s and norm_fr_surname(nom_s) in wanted:
                surname = nom_s
                maiden = nom_u if (nom_u and norm_fr_surname(nom_u) != norm_fr_surname(nom_s)) else None
            else:
                continue
            from_iso, _ = _iso_from_any(d_crea)
            is_sole = cj.startswith(_SOLE_TRADER_CJ_PREFIX) or not str(denom or "").strip()
            c_code, c_name = siege_commune.get(siren_s, ("", ""))
            if cog_provider is not None and c_code and not c_name:
                cands = cog_provider.lookup_by_code(c_code, index_path=cog_index_path)
                if cands:
                    c_name = cands[0].municipality_name
            full_name = " ".join(p for p in (given, surname) if p).strip()
            year_lbl = f"depuis {from_iso[:4]}" if from_iso else ""
            role = "entrepreneur individuel" if is_sole else "dirigeant"
            title = ", ".join(p for p in (full_name, role, c_name, year_lbl) if p)
            summary = (
                f"Activité déclarée par {full_name}"
                + (f" ({str(denom).strip()})" if denom and not is_sole else "")
                + (f" à {c_name}" if c_name else "")
                + (f", {year_lbl}" if year_lbl else "")
                + "."
            )
            sex_code = "M" if str(sexe or "").strip().upper() in ("M", "1") else ("F" if str(sexe or "").strip().upper() in ("F", "2") else "U")
            entries.append({
                "dataset": "sirene",
                "source_id": f"fr_sirene_{siren_s}",
                "volume_id": FR_VOLUMES["sirene"]["id"],
                "title": title,
                "summary": summary,
                "record_date": from_iso,
                "date_from": from_iso,
                "date_to": None,
                "url": f"https://annuaire-entreprises.data.gouv.fr/entreprise/{siren_s}",
                "municipality": c_name,
                "municipality_code": c_code or None,
                "role": role,
                "activity": str(ape or "").strip(),
                "event_kind": "occupation",
                "organization_name": None if is_sole else str(denom or "").strip() or None,
                "organization_kind": "sole_trader" if is_sole else "company",
                "siren": siren_s,
                "is_sole_trader": is_sole,
                "is_adult_role": True,
                "statut_diffusion": "O",
                "confidence": "prob",
                "given_name": given,
                "surname": surname,
                **({"maiden_surname": maiden} if maiden else {}),
                "sex": sex_code,
            })
    finally:
        con.close()
    return {"entries": entries, "excluded_non_diffusible": excluded_non_diffusible}


def _search_rne_elus(rne_dir: Path, wanted: Set[str]) -> List[Dict[str, Any]]:
    """Search French RNE Élus CSV files (strictly omitting any political nuance/party)."""
    if not rne_dir.is_dir():
        return []
    entries: List[Dict[str, Any]] = []
    for csv_path in sorted(rne_dir.glob("elus-*.csv")):
        is_epci = "epci" in csv_path.name.lower()
        fallback_role = _default_rne_role(csv_path.name)
        with csv_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=";")
            for row in reader:
                surname = str(row.get("Nom de l'élu") or "").strip()
                if norm_fr_surname(surname) not in wanted:
                    continue
                given = str(row.get("Prénom de l'élu") or "").strip()
                sex_raw = str(row.get("Code sexe") or "").strip().upper()
                sex = sex_raw if sex_raw in ("M", "F") else "U"
                b_iso, b_year = _iso_from_any(row.get("Date de naissance"))
                from_iso, _ = _iso_from_any(row.get("Date de début de la fonction") or row.get("Date de début du mandat"))
                commune = str(row.get("Libellé de la commune") or "").strip()
                commune_code = str(row.get("Code de la commune") or "").strip()
                epci_name = str(row.get("Libellé de l'EPCI") or "").strip()
                epci_siren = re.sub(r"[^0-9]", "", str(row.get("N° SIREN") or "").strip())
                role = str(row.get("Libellé de la fonction") or "").strip() or fallback_role
                org_name = epci_name if is_epci and epci_name else (f"Commune de {commune}" if commune else "")
                full_name = " ".join(p for p in (given, surname) if p).strip()
                year_lbl = f"depuis {from_iso[:4]}" if from_iso else ""
                title = ", ".join(p for p in (full_name, role, org_name or commune, year_lbl) if p)
                summary = (
                    f"{full_name} exerce le mandat de {role.lower()}"
                    + (f" ({org_name})" if org_name else "")
                    + (f", {year_lbl}" if year_lbl else "")
                    + "."
                )
                url = (
                    f"https://annuaire-entreprises.data.gouv.fr/entreprise/{epci_siren}"
                    if len(epci_siren) == 9
                    else FR_VOLUMES["rne_elus"]["url"]
                )
                entries.append({
                    "dataset": "rne_elus",
                    "source_id": _stable_fr_id(
                        "fr_rne", csv_path.stem, surname, given, b_iso, commune_code or epci_siren, role, from_iso,
                    ),
                    "volume_id": FR_VOLUMES["rne_elus"]["id"],
                    "title": title,
                    "summary": summary,
                    "record_date": from_iso,
                    "date_from": from_iso,
                    "date_to": None,
                    "url": url,
                    "municipality": commune,
                    "municipality_code": commune_code or None,
                    "role": role,
                    "event_kind": "membership",
                    "organization_name": org_name or None,
                    "organization_kind": "municipality",
                    "siren": epci_siren if len(epci_siren) == 9 else None,
                    "is_sole_trader": False,
                    "is_adult_role": True,
                    "confidence": "prob",
                    "given_name": given,
                    "surname": surname,
                    "sex": sex,
                    "birth_date": b_iso,
                    "birth_year": b_year,
                })
    return entries


def search_fr_open_data(
    data_dir: Path | str,
    surnames: Iterable[str],
    *,
    include_sirene: bool = False,
    include_elus: bool = False,
    cog_provider: Optional[FrCogProvider] = None,
    cog_index_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Search local French open-data extracts read-only for ``surnames``."""
    base = Path(data_dir).expanduser().resolve()
    wanted = {norm_fr_surname(s) for s in surnames if norm_fr_surname(s)}
    if not wanted:
        return {
            "entries": [],
            "datasets_searched": [],
            "datasets_missing": [],
            "counts_by_dataset": {},
            "excluded_opposition": 0,
            "excluded_non_diffusible": 0,
        }

    entries: List[Dict[str, Any]] = []
    searched: List[str] = []
    missing: List[str] = []
    counts: Dict[str, int] = {}
    excluded_opposition = 0
    excluded_non_diffusible = 0

    # 1. INSEE Fichier des décès (Parquet + mandatory opposition CSV)
    deces_pq = base / "insee_deces" / "deces.parquet"
    opp_csv = _pick_first(base / "insee_deces", "fichier-opposition-deces-*.csv")
    if deces_pq.is_file():
        if opp_csv is None:
            raise FileNotFoundError(
                f"Mandatory INSEE opposition CSV (fichier-opposition-deces-*.csv) missing next to {deces_pq}. "
                "Download the INSEE opposition file before querying insee_deces."
            )
        res_insee = fr_insee.search_parquet(
            deces_pq,
            surnames,
            opposition_path=opp_csv,
            cog_provider=cog_provider,
            cog_index_path=cog_index_path,
        )
        excluded_opposition += res_insee["excluded_opposition"]
        searched.append("insee_deces")
        ds_cnt = 0
        for r in res_insee["rows"]:
            full_name = " ".join(p for p in (r["given_name"], r["surname"]) if p).strip()
            d_yr = str(r["death_year"]) if r.get("death_year") else ""
            d_place = r.get("death_place") or r.get("death_code") or ""
            b_yr = str(r["birth_year"]) if r.get("birth_year") else ""
            title = ", ".join(p for p in (full_name, f"décès {d_yr}" if d_yr else "décès", d_place) if p)
            summary = (
                f"Avis de décès de {full_name}"
                + (f", né(e) en {b_yr}" if b_yr else "")
                + (f" à {r['birth_place']}" if r.get("birth_place") else "")
                + (f", décédé(e) le {r['death_date']}" if r.get("death_date") else "")
                + (f" à {d_place}" if d_place else "")
                + "."
            )
            entries.append({
                "dataset": "insee_deces",
                "source_id": _stable_fr_id(
                    "fr_insee", r["surname"], r["given_name"], r.get("birth_date"), r.get("death_code"), r.get("death_date"), r.get("act_number"),
                ),
                "volume_id": FR_VOLUMES["insee_deces"]["id"],
                "title": title,
                "summary": summary,
                "record_date": r.get("death_date"),
                "date_from": r.get("death_date"),
                "date_to": r.get("death_date"),
                "url": FR_VOLUMES["insee_deces"]["url"],
                "municipality": r.get("death_place") or r.get("birth_place") or "",
                "municipality_code": r.get("death_municipality_code") or r.get("birth_municipality_code"),
                "event_kind": "death",
                "is_adult_role": False,
                "insee_opposition": False,
                "confidence": "prob",
                "given_name": r["given_name"],
                "surname": r["surname"],
                "sex": r["sex"],
                "birth_date": r.get("birth_date"),
                "birth_year": r.get("birth_year"),
                "birth_place": r.get("birth_place") or "",
                "birth_place_code": r.get("birth_municipality_code"),
                "death_date": r.get("death_date"),
                "death_year": r.get("death_year"),
                "death_place": r.get("death_place") or "",
                "death_place_code": r.get("death_municipality_code"),
            })
            ds_cnt += 1
        counts["insee_deces"] = ds_cnt
    else:
        missing.append("insee_deces")

    # 2. Base Léonore (Légion d'honneur)
    leonore_csv = base / "leonore" / "base_leonore.csv"
    if leonore_csv.is_file():
        l_hits = fr_leonore.search_csv(leonore_csv, surnames)
        searched.append("leonore")
        counts["leonore"] = len(l_hits)
        for r in l_hits:
            full_name = " ".join(p for p in (r["given_name"], r["surname"]) if p).strip()
            b_yr = str(r["birth_year"]) if r.get("birth_year") else ""
            title = ", ".join(p for p in (full_name, "dossier de la Légion d'honneur", r.get("birth_place") or "", b_yr) if p)
            summary = (
                f"Dossier de la Légion d'honneur pour {full_name}"
                + (f", né(e) le {r['birth_date']}" if r.get("birth_date") else "")
                + (f" ({r['birth_place']})" if r.get("birth_place") else "")
                + (f", cote {r['cote']}" if r.get("cote") else "")
                + "."
            )
            entries.append({
                "dataset": "leonore",
                "source_id": f"fr_leonore_{r['id_legionnaire']}",
                "volume_id": FR_VOLUMES["leonore"]["id"],
                "title": title,
                "summary": summary,
                "record_date": None,
                "url": r["url"],
                "municipality": r.get("birth_place") or "",
                "role": "décoré de la Légion d'honneur",
                "event_kind": "other",
                "is_adult_role": False,
                "confidence": "prob",
                "given_name": r["given_name"],
                "surname": r["surname"],
                "sex": r["sex"],
                "birth_date": r.get("birth_date"),
                "birth_year": r.get("birth_year"),
                "birth_place": r.get("birth_place") or "",
            })
    else:
        missing.append("leonore")

    # 3. Mémoire des hommes (reusing engine/adapters/fr/mdh.py)
    mdh_dir = base / "mdh"
    if mdh_dir.is_dir() and any(mdh_dir.rglob("*.csv")):
        searched.append("mdh")
        mdh_cnt = 0
        seen_mdh: Set[Tuple[str, str, str, str]] = set()
        sn_list = sorted({s.strip() for s in surnames if s and s.strip()})
        m_res = fr_mdh.search(str(mdh_dir), sn_list)
        m_hits = m_res.get("hits") or [] if isinstance(m_res, dict) else []
        for r in m_hits:
            base_name = str(r.get("base") or "")
            dedup_k = (base_name, str(r.get("surname") or ""), str(r.get("given") or ""), str(r.get("birth_date") or "") + "|" + str(r.get("death_date") or ""))
            if dedup_k in seen_mdh:
                continue
            seen_mdh.add(dedup_k)
            b_iso, b_year = _iso_from_any(r.get("birth_date"))
            if b_year is None and r.get("birth_year"):
                try:
                    b_year = int(r["birth_year"])
                except (TypeError, ValueError):
                    pass
            d_iso, d_year = _iso_from_any(r.get("death_date"))
            full_name = " ".join(p for p in (str(r.get("given") or "").strip(), str(r.get("surname") or "").strip()) if p).strip()
            unit = str(r.get("unit") or "").strip()
            conflict = str(r.get("conflict") or "").strip()
            title = ", ".join(p for p in (full_name, unit or conflict or "fiche Mémoire des hommes", str(d_year or b_year or "")) if p)
            summary = (
                f"Fiche Mémoire des hommes de {full_name}"
                + (f", unité : {unit}" if unit else "")
                + (f", décédé(e) le {d_iso}" if d_iso else "")
                + (f" ({r.get('death_place')})" if r.get("death_place") else "")
                + "."
            )
            sex_hint = str(r.get("sex") or "").strip().upper()
            sex = sex_hint if sex_hint in ("M", "F") else "U"
            base_slug = re.sub(r"[^a-z0-9]+", "_", base_name.lower()).strip("_") or "base"
            entries.append({
                "dataset": "mdh",
                "source_id": _stable_fr_id(f"fr_mdh_{base_slug}", base_name, r.get("surname"), r.get("given"), b_iso, d_iso, unit),
                "volume_id": FR_VOLUMES["mdh"]["id"],
                "title": title,
                "summary": summary,
                "record_date": d_iso,
                "date_from": d_iso,
                "date_to": d_iso,
                "url": str(r.get("link") or FR_VOLUMES["mdh"]["url"]),
                "municipality": str(r.get("birth_place") or r.get("death_place") or "").strip(),
                "role": "militaire" if unit else "",
                "event_kind": "death" if d_iso else "military",
                "organization_name": unit or None,
                "organization_kind": "military_unit" if unit else None,
                "is_adult_role": False,
                "confidence": "prob",
                "given_name": str(r.get("given") or "").strip(),
                "surname": str(r.get("surname") or "").strip(),
                "sex": sex,
                "birth_date": b_iso,
                "birth_year": b_year,
                "birth_place": str(r.get("birth_place") or "").strip(),
                "death_date": d_iso,
                "death_year": d_year,
                "death_place": str(r.get("death_place") or "").strip(),
            })
            mdh_cnt += 1
        counts["mdh"] = mdh_cnt
    else:
        missing.append("mdh")

    # 4. Opt-in: Sirene (off by default)
    if include_sirene:
        sirene_dir = base / "sirene"
        if (sirene_dir / "StockUniteLegale.parquet").is_file():
            res_sir = _search_sirene(sirene_dir, wanted, cog_provider=cog_provider, cog_index_path=cog_index_path)
            searched.append("sirene")
            counts["sirene"] = len(res_sir["entries"])
            excluded_non_diffusible += res_sir["excluded_non_diffusible"]
            entries.extend(res_sir["entries"])
        else:
            missing.append("sirene")

    # 5. Opt-in: RNE Élus (off by default)
    if include_elus:
        rne_dir = base / "rne_elus"
        if rne_dir.is_dir() and any(rne_dir.glob("elus-*.csv")):
            e_hits = _search_rne_elus(rne_dir, wanted)
            searched.append("rne_elus")
            counts["rne_elus"] = len(e_hits)
            entries.extend(e_hits)
        else:
            missing.append("rne_elus")

    return {
        "entries": entries,
        "datasets_searched": searched,
        "datasets_missing": missing,
        "counts_by_dataset": counts,
        "excluded_opposition": excluded_opposition,
        "excluded_non_diffusible": excluded_non_diffusible,
    }
