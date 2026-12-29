"""Country archive commands and shared IIIF output."""
from __future__ import annotations

import argparse
import json
import os
import sys

from ..adapters.common import europe_cli
from ..adapters.fr import research_cli
from ..core.db import sync_db
from ..core.ontology import load_ontology
from ..core.storage import read_json
from .common import _io_failure


def register(sub) -> None:
    # fr (French genealogy adapters)
    p_fr = sub.add_parser("fr", help="French archive adapters (IIIF, tables decennales, CGD indexes, Memoire des hommes, mairies, Geneanet GEDCOM diff)")
    fr_sub = p_fr.add_subparsers(dest="fr_cmd", required=True)
    research_cli.register(fr_sub)
    p_fr_td = fr_sub.add_parser("td", help="List Tables decennales & 5-year census windows for a year range")
    p_fr_td.add_argument("year_min", type=int)
    p_fr_td.add_argument("year_max", type=int, nargs="?", default=None)
    p_fr_mil = fr_sub.add_parser("military", help="Compute French military class and Memoire des hommes search URL")
    p_fr_mil.add_argument("surname")
    p_fr_mil.add_argument("birth_year", type=int)
    p_fr_mil.add_argument("--given", default="")
    p_fr_mil.add_argument("--dept", default=None)
    p_fr_cls = fr_sub.add_parser("classe", help="Conscription class and the series to search, for France (birth year + 20) or Italy (birth year)")
    p_fr_cls.add_argument("--born", type=int, default=None, help="Birth year")
    p_fr_cls.add_argument("--age", type=int, default=None, help="Age stated in a record (needs --on)")
    p_fr_cls.add_argument("--on", default=None, help="ISO date the age was stated, e.g. 1911-06-09")
    p_fr_cls.add_argument("--place", default=None, help="Place ID of the birthplace from data/places.json, e.g. pl_lyon")
    p_fr_cls.add_argument("--country", choices=("fr", "it"), default=None, help="Default: the place's country, else fr")
    p_fr_mairie = fr_sub.add_parser("mairie", help="Generate French mairie civil registry request letter")
    p_fr_mairie.add_argument("--commune", required=True)
    p_fr_mairie.add_argument("--departement", default="")
    p_fr_mairie.add_argument("--kind", choices=("birth", "marriage", "death"), default="birth")
    p_fr_mairie.add_argument("--name", dest="full_name", required=True)
    p_fr_mairie.add_argument("--date", dest="date_text", required=True)
    p_fr_mairie.add_argument("--parents", default="")
    p_fr_mairie.add_argument("--spouse", default="")
    p_fr_mairie.add_argument("--requester", default="")
    p_fr_mairie.add_argument("--email", default="")
    p_fr_mairie.add_argument("--json", dest="as_json", action="store_true")
    p_fr_iiif = fr_sub.add_parser("iiif", help="Inspect or politely download canvases from an IIIF manifest")
    p_fr_iiif.add_argument("manifest_url")
    p_fr_iiif.add_argument("--volume-id", default=None, help="Emit canonical volumes.json entry for this volume ID")
    p_fr_iiif.add_argument("--out", default=None, help="Download canvases into this directory")
    p_fr_iiif.add_argument("--start", type=int, default=1)
    p_fr_iiif.add_argument("--end", type=int, default=None)
    p_fr_iiif.add_argument("--delay", type=float, default=3.0)
    p_fr_ligeo = fr_sub.add_parser("ligeo", help="Search, inspect, and politely download views from Ligéo portals (AD69, AD73, etc.)")
    ligeo_sub = p_fr_ligeo.add_subparsers(dest="ligeo_cmd", required=True)
    p_lig_search = ligeo_sub.add_parser("search", help="Build or fetch a Ligéo search URL through the shared brake")
    p_lig_search.add_argument("portal", help="Portal key (ad69, ad73), host, or URL")
    p_lig_search.add_argument("query", help="Search query")
    p_lig_search.add_argument("--fetch", action="store_true", help="Fetch the search page through brake")
    p_lig_rec = ligeo_sub.add_parser("record", help="Fetch /record/<naan>/<ark>/content metadata through brake")
    p_lig_rec.add_argument("target", help="Ligéo ark/record URL or bare arkName")
    p_lig_rec.add_argument("--host", default=None, help="Portal key (ad69, ad73) or host (required for bare arkName)")
    p_lig_rec.add_argument("--naan", default=None, help="ARK NAAN (inferred from URL or known portal)")
    p_lig_views = ligeo_sub.add_parser("views", help="Fetch /visualizer/api views (0-based) or download images through brake")
    p_lig_views.add_argument("target", help="Ligéo ark/record/visualizer URL or bare arkName")
    p_lig_views.add_argument("--host", default=None, help="Portal key (ad69, ad73) or host (required for bare arkName)")
    p_lig_views.add_argument("--start", type=int, default=0, help="First 0-based view index (default 0)")
    p_lig_views.add_argument("--end", type=int, default=None, help="Last 0-based view index inclusive (default = start)")
    p_lig_views.add_argument("--group", type=int, default=0, help="Visualizer group index (default 0)")
    p_lig_views.add_argument("--out", default=None, help="Download view images into this directory")
    p_lig_views.add_argument("--prefix", default="vue", help="Downloaded file prefix (default vue)")
    p_lig_views.add_argument("--volume-id", default=None, help="Emit canonical volumes.json entry for this volume ID")
    p_lig_views.add_argument("--kind", default="cadastre", help="Volume kind for --volume-id (default cadastre)")
    p_fr_arko = fr_sub.add_parser("arko", help="Browser-side downloads from Arkothèque viewers (e.g. AD38 Isère)")
    arko_sub = p_fr_arko.add_subparsers(dest="arko_cmd", required=True)
    p_arko_js = arko_sub.add_parser("js", help="Print a script to run in the open viewer tab; it downloads full-size views")
    p_arko_js.add_argument("viewer_url", help="Viewer URL, e.g. the volume url from data/volumes.json")
    p_arko_js.add_argument("--views", required=True, help="1-based views, e.g. 97-124,130")
    p_arko_js.add_argument("--prefix", required=True, help="Download file name prefix (<prefix>-vue-N.jpg)")
    p_arko_js.add_argument("--delay", type=float, default=6.0, help="Seconds between views (minimum 3)")
    p_arko_js.add_argument("--ticket", default=None, help="Existing granted access ticket id")
    arko_sub.add_parser("status-js", help="Print a script that reports the in-page downloader's progress")
    p_arko_stop = arko_sub.add_parser("stop", help="Record a portal block in brake so every process stops (exit 3)")
    p_arko_stop.add_argument("viewer_url", help="Viewer URL or host name of the portal")
    p_arko_stop.add_argument("reason", nargs="?", default="block page in the browser")
    p_arko_fetch = arko_sub.add_parser("fetch", help="Download full-size views through the workspace browser into a scan "
                                                     "folder (needs the workspace-browser tool and a granted ticket)")
    p_arko_fetch.add_argument("viewer_url", help="Viewer URL, e.g. the volume url from data/volumes.json")
    p_arko_fetch.add_argument("--views", required=True, help="1-based views, at most 20, e.g. 97-116")
    p_arko_fetch.add_argument("--dest", required=True, help="Scan folder; views are written as vue-N.jpg")
    p_arko_fetch.add_argument("--ticket", required=True, help="Granted access ticket (engine access take)")
    p_arko_fetch.add_argument("--delay", type=float, default=6.0, help="Seconds between views (minimum 3)")
    p_arko_fetch.add_argument("--click-gate", action="store_true",
                              help="Click a 'click to continue' gate under a live page gate allowance; pass it only "
                                   "after recording the user's yes in this conversation")
    p_arko_fetch.add_argument("--load-check", action="store_true",
                              help="When the portal answers the image list with its JavaScript check, load that address "
                                   "once in the tab, under a live page load-check allowance; pass it only after "
                                   "recording the user's yes in this conversation")
    p_arko_col = arko_sub.add_parser("collect", help="Copy <prefix>-vue-N.jpg downloads into a scan folder as vue-N.jpg")
    p_arko_col.add_argument("downloads_json", help="Browser download list as JSON ([{fileName, path}, ...] or {downloads: [...]}); - for stdin")
    p_arko_col.add_argument("dest")
    p_arko_col.add_argument("--prefix", required=True)
    p_arko_col.add_argument("--views", required=True, help="The views of the batch, e.g. 97-116")
    p_arko_col.add_argument("--status", default=None, help="Status line from status-js; each file must match the size the server sent")
    p_arko_col.add_argument("--ticket", default=None, help="Access ticket id to release after collecting")
    p_fr_fs = fr_sub.add_parser("fsfilm", help="FamilySearch microfilm helpers (view-only: frame lookup and filing)")
    fs_sub = p_fr_fs.add_subparsers(dest="fsfilm_cmd", required=True)
    p_fs_list = fs_sub.add_parser("list-js", help="Print a script for a www.familysearch.org tab; it returns the image ids of frames")
    p_fs_list.add_argument("dgs", help="DGS film number from the catalog, e.g. 008728734")
    p_fs_list.add_argument("--frames", required=True, help="Frames, e.g. 1200-1210,1300")
    p_fs_stop = fs_sub.add_parser("stop", help="Record a FamilySearch refusal in brake so every process stops (exit 3)")
    p_fs_stop.add_argument("reason", nargs="?", default="refusal in the browser")
    p_fs_col = fs_sub.add_parser("collect", help="File manually saved frames as film<F>-frame<NNNNN>.jpg by their JPEG COM marker")
    p_fs_col.add_argument("downloads", help="Browser download list as JSON ([{fileName, path}, ...] or {downloads: [...]}), - for stdin, or a folder")
    p_fs_col.add_argument("dest")
    p_fs_col.add_argument("--film", default=None, help="Keep only this film (DGS or film number)")
    p_fs_col.add_argument("--frames", default=None, help="Frames you expect, e.g. 1200-1210; missing ones exit 1")
    p_fs_col.add_argument("--ticket", default=None, help="FamilySearch access ticket id to release after collecting")
    p_fr_mdh = fr_sub.add_parser("mdh", help="Offline search of the Memoire des hommes name databases (CSV downloaded once)")
    mdh_sub = p_fr_mdh.add_subparsers(dest="mdh_cmd", required=True)
    p_mdh_list = mdh_sub.add_parser("list", help="List the name databases and which ones are in the cache")
    p_mdh_fetch = mdh_sub.add_parser("fetch", help="Download name databases into the cache (each link once, through the brake)")
    p_mdh_fetch.add_argument("bases", nargs="*", help="Base keys from `fr mdh list` (default: all)")
    p_mdh_search = mdh_sub.add_parser("search", help="Search the cached databases by surname; prints TSV and coverage entries")
    p_mdh_search.add_argument("--surname", action="append", default=None,
                              help="Surname (repeatable; default: every surname of the main family component)")
    p_mdh_search.add_argument("--base", action="append", default=None, help="Only this base key (repeatable)")
    p_mdh_search.add_argument("--place", default="", help="Birthplace or birth department, matched as whole words")
    p_mdh_search.add_argument("--born-from", type=int, default=None)
    p_mdh_search.add_argument("--born-to", type=int, default=None)
    p_mdh_search.add_argument("--json", dest="as_json", action="store_true")
    for p_mdh in (p_mdh_list, p_mdh_fetch, p_mdh_search):
        p_mdh.add_argument("--cache", default=None, help="Cache folder (default: genealogy_documents/mdh in the user cache)")
    p_fr_ged = fr_sub.add_parser("geneanet-diff", help="Safely diff a local Geneanet GEDCOM export against engine.sqlite")
    p_fr_ged.add_argument("gedcom_path")
    p_fr_ged.add_argument("--surname", default=None)
    p_fr_ged.add_argument("--tolerance", type=int, default=2)
    p_fr_ged.add_argument("--json", dest="as_json", action="store_true")
    p_fr_geo = fr_sub.add_parser("geocode", help="Populate GPS coordinates for French places from INSEE codes (geo.api.gouv.fr)")
    p_fr_geo.add_argument("--dry-run", action="store_true")
    p_fr_cgd = fr_sub.add_parser("cgd", help="Search the Centre Genealogique du Dauphine indexes on GeneaBank (bap, mar, dec, sep)")
    p_fr_cgd.add_argument("kind", choices=("bap", "mar", "dec", "sep"), help="baptisms, marriages, deaths or burials")
    p_fr_cgd.add_argument("--from", dest="year_from", type=int, required=True, help="First year")
    p_fr_cgd.add_argument("--to", dest="year_to", type=int, required=True, help="Last year")
    p_fr_cgd.add_argument("--commune", action="append", default=None,
                          help="Commune as CGD writes it, e.g. GONCELIN or 'SAINT PIERRE*' (repeatable; omit for all)")
    p_fr_cgd.add_argument("--surname", default="", help="bap/dec/sep: surname, wildcard * allowed")
    p_fr_cgd.add_argument("--given", default="", help="bap/dec/sep: given names")
    p_fr_cgd.add_argument("--mother", default="", help="bap/dec/sep: mother's surname")
    p_fr_cgd.add_argument("--husband", default="", help="mar: husband's surname")
    p_fr_cgd.add_argument("--husband-given", default="", help="mar: husband's given names")
    p_fr_cgd.add_argument("--wife", default="", help="mar: wife's surname")
    p_fr_cgd.add_argument("--wife-given", default="", help="mar: wife's given names")
    p_fr_cgd.add_argument("--json", dest="as_json", action="store_true")

    # it (Italian genealogy adapters)
    p_it = sub.add_parser("it", help="Italian archive adapters (national archives catalog, IIIF, finding aids, rubriche, name variants)")
    it_sub = p_it.add_subparsers(dest="it_cmd", required=True)
    europe_cli.register(it_sub, "it")
    for code, label in (("cz", "Czech"), ("at", "Austrian")):
        group = sub.add_parser(code, help=label + " archive research")
        europe_cli.register(group.add_subparsers(dest=code + "_cmd", required=True), code)
    p_it_hold = it_sub.add_parser("holdings", help="List a comune's or parish's fonds and series in Portale Archivi Nazionali")
    p_it_hold.add_argument("place", help="Place or archive name, e.g. Introd")
    p_it_hold.add_argument("--match", default=None, help="Regex of series titles to describe in detail, e.g. 'leva|stato civile'")
    p_it_hold.add_argument("--depth", type=int, default=2)
    p_it_hold.add_argument("--max-nodes", type=int, default=60, help="Cap on catalog requests in one run")
    p_it_hold.add_argument("--json", dest="as_json", action="store_true")
    p_it_iiif = it_sub.add_parser("iiif", help="Inspect or politely download an Antenati IIIF manifest copied from the browser")
    p_it_iiif.add_argument("manifest_url")
    p_it_iiif.add_argument("--volume-id", default=None)
    p_it_iiif.add_argument("--archive", default="Portale Antenati", help="Archive named in the volume entry, e.g. 'Archivio di Stato di Bergamo'")
    p_it_iiif.add_argument("--out", default=None)
    p_it_iiif.add_argument("--start", type=int, default=1)
    p_it_iiif.add_argument("--end", type=int, default=None)
    p_it_iiif.add_argument("--delay", type=float, default=3.0)
    p_it_inv = it_sub.add_parser("inventory", help="Search a PDF or text finding aid (downloaded once, then cached)")
    p_it_inv.add_argument("source", help="URL or local path of the inventory")
    p_it_inv.add_argument("terms", nargs="+", help="All terms must occur within --context lines")
    p_it_inv.add_argument("--context", type=int, default=1)
    p_it_inv.add_argument("--json", dest="as_json", action="store_true")
    p_it_rub = it_sub.add_parser("rubrica", help="Pages of a scanned rubrica (Ivrea ruoli matricolari name index) for one letter, as PNG")
    p_it_rub.add_argument("source", help="Class year (Distretto di Ivrea, 1846-1926), or URL or path of a rubrica PDF")
    p_it_rub.add_argument("--letter", required=True, help="Initial of the surname, e.g. T")
    p_it_rub.add_argument("--out", default=None, help="Folder for the PNG pages (default: next to the cached PDF)")
    p_it_rub.add_argument("--zoom", type=float, default=2.0)
    p_it_rub.add_argument("--no-render", action="store_true", help="List the pages only")
    p_it_rub.add_argument("--json", dest="as_json", action="store_true")
    p_it_win = it_sub.add_parser("window", help="Birth window from a stated age, and Italian/Latin given-name search forms")
    p_it_win.add_argument("--age", type=int, default=None)
    p_it_win.add_argument("--on", default=None, help="ISO date the age was stated, e.g. 1911-06-09")
    p_it_win.add_argument("--given", default="", help="French given names, e.g. 'Michel Léonard'")


def _iiif(args, adapter, **volume_options) -> int:
    from ..adapters.common import brake  # noqa: F401 - install before the manifest and image requests
    from ..adapters.fr.iiif import InvalidCanvasError

    try:
        manifest = adapter.fetch_manifest(args.manifest_url)
        out_obj = {"title": manifest.title, "api_version": manifest.api_version,
                   "canvas_count": len(manifest.canvases)}
        if args.volume_id:
            out_obj["volume_entry"] = adapter.manifest_to_volume_entry(manifest, args.volume_id, **volume_options)
        if args.out:
            out_obj["downloaded"] = adapter.download_canvases(
                manifest, args.out, start=args.start, end=args.end, delay_sec=args.delay)
    except InvalidCanvasError as exc:
        print(f"IIIF download failed. {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        return _io_failure("IIIF download", exc)
    print(json.dumps(out_obj, ensure_ascii=False, indent=2))
    return 0


def run(args: argparse.Namespace, root: str, db_path: str, parser: argparse.ArgumentParser, *,
        sync_db=sync_db) -> int:
    if args.cmd in ("cz", "at", "it") and hasattr(args, "research_handler"):
        return research_cli.run(args, root, db_path)
    if args.cmd == "fr":
        from ..adapters import fr as fr_mod
        if hasattr(args, "research_handler"):
            return research_cli.run(args, root, db_path)
        if args.fr_cmd == "td":
            hi = args.year_max if args.year_max is not None else args.year_min
            print(json.dumps({
                "tables_decennales": fr_mod.tables_decennales_windows(args.year_min, hi),
                "census_years": fr_mod.census_years(args.year_min, hi),
            }, ensure_ascii=False, indent=2))
            return 0
        if args.fr_cmd == "military":
            info = fr_mod.military_class_year(args.birth_year)
            info["memoire_des_hommes_url"] = fr_mod.memoire_des_hommes_url(
                args.surname, given_name=args.given, birth_year=args.birth_year, birth_dept=args.dept
            )
            info["francearchives_url"] = fr_mod.francearchives_search_url(
                f"{args.given} {args.surname}".strip(), departement=args.dept
            )
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0
        if args.fr_cmd == "classe":
            place = None
            if args.place:
                places = read_json(os.path.join(root, "data", "places.json"), {})
                place = places.get(args.place) if isinstance(places, dict) else None
                if place is None:
                    print(f"{args.place} is not in data/places.json", file=sys.stderr)
                    return 2
                place = dict(place, id=args.place)
            try:
                info = fr_mod.conscription_class(born=args.born, age=args.age, on=args.on, country=args.country,
                                                 place=place)
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0
        if args.fr_cmd == "mairie":
            res = fr_mod.generate_mairie_letter(
                commune=args.commune,
                departement=args.departement,
                kind=args.kind,
                full_name=args.full_name,
                date_text=args.date_text,
                parents=args.parents,
                spouse=args.spouse,
                requester_name=args.requester,
                requester_email=args.email,
            )
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(res["body"], end="")
            return 0
        if args.fr_cmd == "iiif":
            return _iiif(args, fr_mod)
        if args.fr_cmd == "ligeo":
            import urllib.error
            from ..adapters.fr import ligeo as ligeo_mod
            try:
                if args.ligeo_cmd == "search":
                    if args.fetch:
                        out_obj = ligeo_mod.fetch_search(args.portal, args.query)
                    else:
                        out_obj = {
                            "host": ligeo_mod.resolve_host(args.portal),
                            "url": ligeo_mod.search_url(args.portal, args.query),
                        }
                elif args.ligeo_cmd == "record":
                    parsed = ligeo_mod.parse_ark_url(args.target, host=args.host, naan=args.naan)
                    out_obj = ligeo_mod.fetch_record_content(parsed["host"], parsed["naan"], parsed["ark"])
                else:
                    if args.volume_id:
                        valid_kinds = load_ontology(["fr"]).volume_kinds
                        if valid_kinds and args.kind not in valid_kinds:
                            raise ValueError(f"Unknown volume kind {args.kind!r}; expected one of {', '.join(valid_kinds)}")
                    parsed = ligeo_mod.parse_ark_url(args.target, host=args.host)
                    end_idx = args.end if args.end is not None else args.start
                    if args.out:
                        downloaded = ligeo_mod.download_views(
                            parsed["host"],
                            parsed["ark"],
                            args.out,
                            start=args.start,
                            end=end_idx,
                            group=args.group,
                            prefix=args.prefix,
                        )
                        out_obj = {
                            "host": parsed["host"],
                            "ark": parsed["ark"],
                            "downloaded": downloaded,
                        }
                    else:
                        views = ligeo_mod.fetch_visualizer_views(
                            parsed["host"],
                            parsed["ark"],
                            start=args.start,
                            end=end_idx,
                            group=args.group,
                        )
                        out_obj = {
                            "host": parsed["host"],
                            "ark": parsed["ark"],
                            "views": [
                                {
                                    "index": v.index,
                                    "view_number": v.index + 1,
                                    "uuid": v.uuid,
                                    "label": v.label,
                                    "image_url": v.image_url,
                                    "width": v.width,
                                    "height": v.height,
                                }
                                for v in views
                            ],
                        }
                    if args.volume_id:
                        out_obj["volume_entry"] = ligeo_mod.volume_entry(
                            parsed["host"],
                            parsed["ark"],
                            args.volume_id,
                            naan=parsed["naan"],
                            kind=args.kind,
                        )
            except ligeo_mod.BotCheck as exc:
                print(f"fr ligeo: {exc}", file=sys.stderr)
                return 4
            except (urllib.error.URLError, json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
                print(f"ligeo request failed: {exc}", file=sys.stderr)
                return 1
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            print(json.dumps(out_obj, ensure_ascii=False, indent=2))
            return 0
        if args.fr_cmd == "arko":
            from pathlib import Path as _Path
            from urllib.parse import urlsplit
            from ..adapters.common import access as access_mod, brake as brake_mod, sources as sources_mod
            from ..adapters.fr import arko
            try:
                if args.arko_cmd == "js":
                    views = arko.parse_view_ranges(args.views)
                    js = arko.arko_downloader_js(args.viewer_url, views, args.prefix, delay_sec=args.delay)
                    host = urlsplit(str(arko.parse_arko_viewer_url(args.viewer_url)["origin"])).hostname or ""
                    src = sources_mod.source_for(host)
                    if src is None or src.browser is None:
                        per_hour, pause = brake_mod.BROWSER_LIMITS["archives-isere.fr"]
                        raise ValueError(f"{host}: add this Arkothèque portal to sources.py / BROWSER_LIMITS ({per_hour} views "
                                         f"per hour, {pause} s between batches, like AD38) before downloading from it")
                    if args.ticket:
                        grant = access_mod.require_granted(args.ticket, src.name, count=len(views))
                    else:
                        owner = _Path(args.root).resolve().name
                        res_take = access_mod.take(src.name, count=len(views), owner=owner, wait=0)
                        if isinstance(res_take, access_mod.Waiting):
                            print(access_mod.wait_line(res_take), file=sys.stderr)
                            return 2
                        grant = access_mod.require_granted(res_take.ticket, src.name, count=len(views))
                    print(f"ticket: {grant.ticket} (until {brake_mod._fmt_time(grant.expires_at)})", file=sys.stderr)
                    print(js)
                elif args.arko_cmd == "fetch":
                    code, output = arko.fetch_views(root, args.viewer_url, arko.parse_view_ranges(args.views), args.dest,
                                                    args.ticket, delay=args.delay, click_gate=args.click_gate,
                                                    load_check=args.load_check)
                    error = output.pop("error", None)
                    if output:
                        print(json.dumps(output))
                    if error:
                        print(f"fr arko fetch: {error}", file=sys.stderr)
                    return code
                elif args.arko_cmd == "stop":
                    target = args.viewer_url
                    arko.stop_portal(urlsplit(target).hostname if "://" in target else target, args.reason)
                elif args.arko_cmd == "status-js":
                    print(arko.arko_status_js())
                else:
                    raw = sys.stdin.read() if args.downloads_json == "-" else _Path(args.downloads_json).read_text(encoding="utf-8")
                    listing = json.loads(raw)
                    if isinstance(listing, dict):
                        listing = listing.get("downloads", [])
                    sizes = None
                    if args.status is not None:
                        sizes = arko.parse_status_sizes(args.status)
                        if not sizes:
                            raise ValueError("--status holds no view:size pairs; paste the status line from status-js")
                    res = arko.collect_arko_downloads(listing, args.dest, args.prefix, arko.parse_view_ranges(args.views),
                                                      expected_sizes=sizes)
                    if args.ticket:
                        access_mod.done(args.ticket, used=len(res["copied"]), clamp=True)
                    print(json.dumps(res))
                    if res["missing"] or res.get("size_mismatch"):
                        return 1
            except brake_mod.Stopped as exc:
                return int(exc.code) if isinstance(exc.code, int) else 3
            except SystemExit as exc:
                return int(exc.code) if isinstance(exc.code, int) else 3
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            return 0
        if args.fr_cmd == "fsfilm":
            from pathlib import Path as _Path
            from ..adapters.common import access as access_mod, brake as brake_mod
            from ..adapters.fr import arko, fsfilm
            try:
                if args.fsfilm_cmd == "list-js":
                    js = fsfilm.film_list_js(args.dgs, arko.parse_view_ranges(args.frames))
                    fsfilm.check_not_stopped()
                    print(js)
                elif args.fsfilm_cmd == "stop":
                    fsfilm.stop(args.reason)
                else:
                    src = args.downloads
                    if src != "-" and _Path(src).is_dir():
                        listing = src
                    else:
                        listing = json.loads(sys.stdin.read() if src == "-" else _Path(src).read_text(encoding="utf-8"))
                        if isinstance(listing, dict):
                            listing = listing.get("downloads", [])
                    wanted = arko.parse_view_ranges(args.frames) if args.frames else None
                    res = fsfilm.collect_frames(listing, args.dest, film=args.film, frames=wanted)
                    if args.ticket:
                        access_mod.done(args.ticket, used=len(res["copied"]), clamp=True)
                    print(json.dumps(res))
                    if res["missing"] or res["truncated"] or not res["copied"]:
                        return 1
            except brake_mod.Stopped as exc:
                return int(exc.code) if isinstance(exc.code, int) else 3
            except SystemExit as exc:
                return int(exc.code) if isinstance(exc.code, int) else 3
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            return 0
        if args.fr_cmd == "mdh":
            import http.client
            from ..adapters.fr import mdh
            cache_dir = args.cache or mdh.default_cache_dir()
            if args.mdh_cmd == "list":
                cached = set(mdh.cached_bases(cache_dir))
                for key, (title, urls) in mdh.BASES.items():
                    print(f"{key}\t{'cached' if key in cached else '-'}\t{len(urls)} file(s)\t{title}")
                return 0
            if args.mdh_cmd == "fetch":
                unknown = [k for k in args.bases if k not in mdh.BASES]
                if unknown:
                    print(f"unknown base(s): {', '.join(unknown)}; `fr mdh list` shows the keys", file=sys.stderr)
                    return 2
                try:
                    res = mdh.fetch_bases(cache_dir, args.bases)
                except (OSError, ValueError, http.client.HTTPException) as exc:
                    # urllib errors are OSErrors, a cut-off chunked body is an HTTPException; ValueError: not a base
                    print(f"fr mdh fetch stopped: {exc}", file=sys.stderr)
                    return 1
                print(json.dumps(res, ensure_ascii=False, indent=2))
                return 0
            if not mdh.cached_bases(cache_dir):
                print(f"No Memoire des hommes base in {cache_dir}; run `fr mdh fetch [base ...]` first.", file=sys.stderr)
                return 2
            unknown = [k for k in args.base or () if k not in mdh.BASES and k not in mdh.cached_bases(cache_dir)]
            if unknown:
                print(f"unknown base(s): {', '.join(unknown)}; `fr mdh list` shows the keys", file=sys.stderr)
                return 2
            if args.born_from is not None and args.born_to is not None and args.born_from > args.born_to:
                print("--born-from is after --born-to", file=sys.stderr)
                return 2
            surnames = args.surname
            if not surnames:
                sync_db(root, db_path=db_path)
                surnames = mdh.family_surnames(db_path)
            if not any(mdh.normalize_name(s) for s in surnames):
                print("no usable surname to search (give --surname, or check the main family component)", file=sys.stderr)
                return 2
            res = mdh.search(cache_dir, surnames, bases=args.base, place=args.place,
                             born_from=args.born_from, born_to=args.born_to)
            print(json.dumps(res, ensure_ascii=False, indent=2) if args.as_json else mdh.format_search(res), end="\n" if args.as_json else "")
            return 0
        if args.fr_cmd == "geneanet-diff":
            sync_db(root, db_path=db_path)
            diff = fr_mod.diff_geneanet_gedcom(
                args.gedcom_path, db_path, surname_filter=args.surname, year_tolerance=args.tolerance
            )
            if args.as_json:
                print(json.dumps(diff, ensure_ascii=False, indent=2))
            else:
                print(fr_mod.format_diff_markdown(diff), end="")
            return 0
        if args.fr_cmd == "cgd":
            from ..adapters.fr import cgd as cgd_mod
            names = {k: getattr(args, k) for k in ("surname", "given", "mother", "husband", "husband_given",
                                                     "wife", "wife_given")}
            try:
                res = cgd_mod.search(root, args.kind, communes=args.commune, year_from=args.year_from,
                                     year_to=args.year_to, **names)
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            except cgd_mod.CgdRefused as exc:
                print(str(exc), file=sys.stderr)
                return 3
            print(json.dumps(res, ensure_ascii=False, indent=2) if args.as_json else cgd_mod.format_search(res), end="" if not args.as_json else "\n")
            return res["exit_code"] or (0 if res["ok"] else 1)
        if args.fr_cmd == "geocode":
            res = fr_mod.geocode_french_places(root, dry_run=args.dry_run)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

    if args.cmd == "it":
        from ..adapters import it as it_mod
        if args.it_cmd == "holdings":
            res = it_mod.holdings(args.place, depth=args.depth, match=args.match, max_nodes=args.max_nodes)
            print(json.dumps(res, ensure_ascii=False, indent=2) if args.as_json else it_mod.format_holdings(res), end="\n" if args.as_json else "")
            return 0
        if args.it_cmd == "iiif":
            from ..adapters.fr import iiif as iiif_mod
            return _iiif(args, iiif_mod, archive=args.archive)
        if args.it_cmd == "inventory":
            try:
                path = it_mod.fetch_document(args.source)
                hits = it_mod.search_pages(it_mod.load_pages(path), args.terms, context=args.context)
            except OSError as exc:
                return _io_failure("Inventory search", exc)
            if args.as_json:
                print(json.dumps({"source": args.source, "file": path, "hits": hits}, ensure_ascii=False, indent=2))
            else:
                for h in hits:
                    print(f"--- page {h['page']}, line {h['line']}\n{h['text']}")
                print(f"{len(hits)} hit(s) in {path}")
            return 0
        if args.it_cmd == "rubrica":
            import http.client
            from ..adapters.it import rubrica
            try:
                res = rubrica.find(args.source, args.letter, out_dir=args.out, zoom=args.zoom, render=not args.no_render)
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            except (OSError, RuntimeError, http.client.HTTPException) as exc:   # download error, damaged PDF
                print(f"it rubrica stopped: {exc}", file=sys.stderr)
                return 1
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                for h, img in zip(res["pages"], res["images"] or [""] * len(res["pages"])):
                    flag = " (unlabelled page, letters inferred)" if h["inferred"] else ""
                    print(f"page {h['page']}\trun {h['run']}\t{'-'.join(h['letters'])}{flag}\t{img}")
                print(f"{len(res['pages'])} page(s) for {res['letter']} in {res['runs']} run(s); {res['page_count']} pages in {res['file']}")
                print(f"status: {res['status']}; letter labels: {res['label_status']}")
                for warning in res["warnings"]:
                    print(f"Warning: {warning}")
                print(res["manual_guidance"])
            return 0
        if args.it_cmd == "window":
            out_obj = {}
            if args.age is not None:
                if not args.on:
                    parser.error("--age needs --on")
                try:
                    lo, hi = it_mod.birth_window(args.age, args.on)
                except (ValueError, OverflowError):
                    print("Give a valid --on date (YYYY-MM-DD) and an age within the calendar range.", file=sys.stderr)
                    return 2
                out_obj["birth_window"] = {"from": lo, "to": hi}
            if args.given:
                out_obj["given_name_variants"] = it_mod.given_name_variants(args.given)
            print(json.dumps(out_obj, ensure_ascii=False, indent=2))
            return 0

    return 0
