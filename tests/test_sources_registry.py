"""Tests for the external sources registry and brake's derived tables."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


FROZEN_LIMITS = {
    "archives.cz": (4.0, 0.3),
    "nominatim.openstreetmap.org": (1.1, 1.1),
    "pe-pan.github.io": (1.0, 1.0),
    "pmgenealogie.cz": (10.0, 10.0),
    "gov.genealogy.net": (1.0, 1.0),
    "geo.api.gouv.fr": (0.2, 0.2),
    "mza.cz": (4.0, 4.0),
    "digi.nacr.cz": (4.0, 4.0),
    "aron.vychodoceskearchivy.cz": (2.0, 2.0),
    "images.soalitomerice.cz": (8.0, 0.1),
    "portafontium.eu": (10.0, 10.0),
    "slovakiana.sk": (10.0, 10.0),
    "kramerius.cbvk.cz": (10.0, 10.0),
    "kramerius.svkpk.cz": (10.0, 10.0),
    "kramerius5.nkp.cz": (10.0, 10.0),
    "archivinazionali.cultura.gov.it": (3.0, 3.0),
    "dam-antenati.cultura.gov.it": (3.0, 3.0),
    "iiif-antenati.cultura.gov.it": (3.0, 1.0),
    "archiviodistatotorino.beniculturali.it": (3.0, 3.0),
    "archiviodistatotorino.cultura.gov.it": (3.0, 3.0),
    "archives.rhone.fr": (3.0, 3.0),
    "archives.savoie.fr": (3.0, 3.0),
    "archives-numeriques.savoie.fr": (3.0, 3.0),
    "recherche-archives.savoie.fr": (3.0, 3.0),
    "recherches.archives-lyon.fr": (3.0, 3.0),
    "archinoe.fr": (3.0, 3.0),
    "archives.ain.fr": (5.0, 5.0),
    "archives.haute-garonne.fr": (5.0, 5.0),
    "archives.loire.fr": (6.0, 6.0),
    "archives-isere.fr": (6.0, 6.0),
    "archives04.fr": (6.0, 6.0),
    "archives.var.fr": (6.0, 6.0),
    "caids.geneabank.org": (10.0, 10.0),
    "www.geneabank.org": (10.0, 10.0),
    "memoiredeshommes.defense.gouv.fr": (3.0, 3.0),
    "familysearch.org": (4.0, 4.0),
    "deces.matchid.io": (2.0, 2.0),
    "evidencevh.mo.gov.cz": (5.0, 5.0),
    "ceskehrbitovy.cz": (5.0, 5.0),
    "mapy.hrbitovy.cz": (4.0, 4.0),
    "pohrebniradce.cz": (10.0, 10.0),
    "matricula-online.eu": (10, 10),
    "friedhoefewien.at": (10.0, 10.0),
    "ikg-wien.at": (10.0, 10.0),
    "online-ofb.de": (10.0, 10.0),
    "meta.genealogy.net": (10.0, 10.0),
    "des.genealogy.net": (10.0, 10.0),
    "public-juling.de": (10.0, 10.0),
    "passagierlisten.de": (10.0, 10.0),
    "basia.famula.pl": (10.0, 10.0),
    "matriky.online": (10.0, 10.0),
    "grandeguerre.icrc.org": (10.0, 10.0),
}

FROZEN_BROWSER_LIMITS = {
    "arkotheque": (30, 600),
    "familysearch.org": (60, 120),
    "digi.ceskearchivy.cz": (120, 120),
    "matricula-online.eu": (120, 120),
}

FROZEN_BANNED_PATTERNS = {
    "mza.cz": r"/actapublica/matrika/hledani",
    "actapublica.eu": r"(?!)",
    "digi.ceskearchivy.cz": r"(?!)",
    "soapraha.cz": r"(?!)",
    "archives.cz": r"(?!)",
    "digi.ahmp.cz": r"(?!)",
    "digi-images.ahmp.cz": r"(?!)",
    "digitalnibadatelna.nacr.cz": r"(?!)",
    "antenati.cultura.gov.it": r"(?!)",
    "beweb.chiesacattolica.it": r"(?!)",
    "familysearch.org": r"(?!)",
    "geneanet.org": r"(?!)",
    "webmii.com": r"(?!)",
    "hlidacstatu.cz": r"(?!)",
    "northdata.com": r"(?!)",
    "northdata.fr": r"(?!)",
    "northdata.de": r"(?!)",
    "archiviodistatotorino.cultura.gov.it": r"(?!/fondi)",
    "archives.ain.fr": r"(?!)",
    "archives.haute-garonne.fr": r"(?!)",
    "archives.loire.fr": r"(?!)",
    "ndk.cz": r"(?!)",
    "digitalniknihovna.cz": r"(?!)",
    "matriky.online": r"(?!)",
    "archives04.fr": r"(?!)",
    "archives.var.fr": r"(?!)",
    "libramemoria.com": r"(?!)",
    "billiongraves.com": r"(?!)",
    "findagrave.com": r"(?!)",
    "matricula-online.eu": r"(?!)",
    "noela.findbuch.net": r"(?!)",
    "ceskehrbitovy.cz": r"/(?!(?:admin|obce|village|nahledhm)(?:/|$))",
    "tichavzpominka.cz": r"(?!)",
    "genteam.at": r"(?!)",
    "genteam.eu": r"(?!)",
    "matriken.tirol.gv.at": r"(?!)",
    "online-ofb.de": r"/(?!superduperdoku(?:/|$))",
    "des.genealogy.net": r"/(?!search/suggest(?:/|$))",
    "poznan-project.psnc.pl": r"(?!)",
    "basia.famula.pl": r"(?!)",
    "arolsenarchives.my.site.com": r"(?!)",
}

FROZEN_BAN_TEXT_PATTERNS = {
    "archives.cz": (rb"zablokov[a\xc3\xa1]n|byl[a ]+zablokov|blocked", re.I),
    "arkotheque": (rb"Attack detected|Your request has been blocked", re.I),
    "geneanet.org": (rb"Just a moment|Verifying you are human|cf-browser-verification|challenges\.cloudflare\.com", re.I),
    "archives.ain.fr": (rb"Making sure you're not a bot!", re.I),
    "archives.haute-garonne.fr": (rb"Making sure you're not a bot!", re.I),
    "billiongraves.com": (rb"Just a moment|Verifying you are human|cf-browser-verification|challenges\.cloudflare\.com", re.I),
    "findagrave.com": (rb"Just a moment|Verifying you are human|cf-browser-verification|challenges\.cloudflare\.com", re.I),
}


def test_brake_tables_unchanged():
    from engine.adapters.common import brake, sources

    assert brake.LIMITS == FROZEN_LIMITS
    assert brake.BROWSER_LIMITS == FROZEN_BROWSER_LIMITS
    assert set(brake.BANNED) == set(FROZEN_BANNED_PATTERNS)
    for host, pat in FROZEN_BANNED_PATTERNS.items():
        allowed, msg = brake.BANNED[host]
        assert allowed.pattern == pat
        assert isinstance(msg, str) and len(msg) > 20
    assert set(brake.BAN_TEXT) == set(FROZEN_BAN_TEXT_PATTERNS)
    for host, (pat, flags) in FROZEN_BAN_TEXT_PATTERNS.items():
        compiled = brake.BAN_TEXT[host]
        assert compiled.pattern == pat
        assert compiled.flags & flags == flags
    assert sources.SOURCES


def test_source_for():
    from engine.adapters.common import sources

    ad38 = sources.source_for("ad38")
    assert ad38 is not None and ad38.name == "ad38"
    assert sources.source_for("AD38") == ad38
    assert sources.source_for("archives-isere.fr") == ad38
    assert sources.source_for("archivesenligne1.archives-isere.fr") == ad38
    assert sources.source_for("https://archivesenligne1.archives-isere.fr/mdr/index.php/docnumViewer/1") == ad38

    fs = sources.source_for("familysearch")
    assert fs is not None and fs.name == "familysearch"
    assert sources.source_for("www.familysearch.org") == fs
    assert sources.source_for("https://sg30p0.familysearch.org/service/records/dist.jpg") == fs

    gn = sources.source_for("geneanet")
    assert gn is not None and gn.name == "geneanet"
    assert sources.source_for("en.geneanet.org") == gn
    assert sources.source_for("https://gw.geneanet.org/hackbuschdrw?lang=en&m=N&v=Wmuster") == gn

    assert sources.source_for("mza") is not None
    assert sources.source_for("https://www.mza.cz/actapublica/matrika/hledani") == sources.SOURCES["mza"]
    nacr_bad = sources.source_for("nacr-badatelna")
    assert nacr_bad is not None and nacr_bad.name == "nacr-badatelna"
    assert sources.source_for("https://digitalnibadatelna.nacr.cz/permalink/abc") == nacr_bad
    ad73 = sources.source_for("ad73")
    assert ad73 is not None and ad73.name == "ad73"
    assert sources.source_for("https://archives.savoie.fr/visualizer/api?arkName=abc") == ad73
    ad01 = sources.source_for("ad01")
    assert ad01 is not None and ad01.name == "ad01"
    assert sources.source_for("https://www.archives.ain.fr/search/results?q=test") == ad01
    ad31 = sources.source_for("ad31")
    assert ad31 is not None and ad31.name == "ad31"
    assert sources.source_for("https://archives.haute-garonne.fr/ark:/44805/abc") == ad31
    ad04 = sources.source_for("ad04")
    assert ad04 is not None and ad04.name == "ad04"
    assert sources.source_for("https://www.archives04.fr/arkotheque/visionneuse/1") == ad04
    ad83 = sources.source_for("ad83")
    assert ad83 is not None and ad83.name == "ad83"
    assert sources.source_for("https://archives.var.fr/arkotheque/visionneuse/1") == ad83
    insee = sources.source_for("insee-deces")
    assert insee is not None and insee.name == "insee-deces"
    assert sources.source_for("https://deces.matchid.io/deces/api/v1/search?q=Jean+Muster") == insee
    lm = sources.source_for("libramemoria")
    assert lm is not None and lm.name == "libramemoria"
    assert sources.source_for("https://www.libramemoria.com/avis/nom-muster") == lm
    bg = sources.source_for("billiongraves")
    assert bg is not None and bg.name == "billiongraves"
    assert sources.source_for("https://billiongraves.com/grave/Jean-Muster/1") == bg
    fg = sources.source_for("findagrave")
    assert fg is not None and fg.name == "findagrave"
    assert sources.source_for("https://www.findagrave.com/memorial/1/jean-muster") == fg
    assert sources.source_for("unknown-archive.example.org") is None
    assert sources.source_for("") is None


def test_browser_policies():
    from engine.adapters.common import sources

    ad38 = sources.SOURCES["ad38"].browser
    assert ad38 is not None
    assert ad38.kind == "download"
    assert ad38.batch_max == 20
    assert ad38.per_hour == 30
    assert ad38.batch_pause == 600
    assert ad38.item_gap == 3
    assert ad38.lease == 900

    # Other Arkothèque portals share AD38's pacing: no other is known to be safer.
    for name in ("ad04", "ad83"):
        assert sources.SOURCES[name].browser == ad38, name

    fs = sources.SOURCES["familysearch"].browser
    assert fs is not None
    assert fs.kind == "view"
    assert fs.batch_max == 10
    assert fs.per_hour == 60
    assert fs.batch_pause == 120
    assert fs.item_gap == 20
    assert fs.lease == 1800

    trebon = sources.SOURCES["soa-trebon"].browser
    assert trebon == sources.BrowserPolicy(kind="download", batch_max=15, per_hour=120, batch_pause=120, item_gap=20,
                                           lease=900, needs_yes=True)
    assert [s.name for s in sources.SOURCES.values() if s.browser and s.browser.needs_yes] == ["soa-trebon", "matricula"]

    # Only sources with an agent sign-in policy declare credential slots, and those are a username and a password
    for src in sources.SOURCES.values():
        if src.signin is None:
            assert src.credentials == (), src.name
        else:
            slot = "GENEALOGY_" + src.name.upper().replace("-", "_")
            assert src.credentials == (f"{slot}_USERNAME", f"{slot}_PASSWORD"), src.name


def test_ticket_uses():
    from engine.adapters.common import sources

    fs = sources.SOURCES["familysearch"].browser
    assert [(u.name, u.unit, u.item_gap, u.request_gap) for u in fs.uses] == [
        ("image", "image", 20, 20),
        ("api", "person or plan item", 4, 4),
    ]
    for name in ("ad38", "ad04", "ad83"):
        assert [(u.name, u.item_gap) for u in sources.SOURCES[name].browser.uses] == [("image", 3)]


def test_access_policy_comes_from_the_registry_fields():
    from engine.adapters.common import sources

    want = {
        "scripts_allowed": ("nominatim", "ad69", "cgd", "mza", "as-torino"),
        "browser_only": ("familysearch", "ad38", "ad04", "ad83"),
        "browser_needs_yes": ("soa-trebon", "soa-praha", "ad01", "geneanet", "ahmp"),
        "manual_only": ("libramemoria", "billiongraves", "findagrave"),
        "consent_per_tool": ("matricula",),
    }
    for policy, names in want.items():
        for name in names:
            assert sources.access_policy(sources.SOURCES[name])[0] == policy, name
    assert "some pages" in sources.access_policy(sources.SOURCES["mza"])[1]
    text = sources.access_policy(sources.SOURCES["soa-trebon"])[1]
    assert "with a ticket" in text and "needs the user's yes" in text


@pytest.mark.parametrize("name, host, path", [
    ("webmii", "webmii.com", "/people?n=Iris%20Lark"),
    ("hlidacstatu", "www.hlidacstatu.cz", "/Osoby/Hledat?Q=Lark"),
    ("hlidacstatu", "api.hlidacstatu.cz", "/api/v2/osoby/hledat"),
    ("northdata", "www.northdata.com", "/?query=Iris%20Lark"),
    ("northdata", "www.northdata.fr", "/"),
    ("northdata", "www.northdata.de", "/"),
])
def test_people_searches_require_browser_access(name, host, path):
    from engine.adapters.common import brake, sources

    url = f"https://{host}{path}"
    src = sources.source_for(url)
    assert src is not None and src.name == name
    assert sources.access_policy(src)[0] == "browser_needs_yes"
    with pytest.raises(brake.Stopped):
        brake.check_banned(host, url)


def test_a_ticket_policy_that_needs_a_yes_is_not_an_own_route():
    from engine.adapters.common import sources

    own = {s.name for s in sources.SOURCES.values() if s.own_route}
    assert own == {"familysearch", "ad38", "ad04", "ad83"}


def test_matricula_shares_consent_between_book_and_scan_hosts():
    from engine.adapters.common import sources

    src = sources.source_for("https://data.matricula-online.eu/en/")
    assert src is not None and src.name == "matricula"
    assert sources.source_for("hosted-images.matricula-online.eu") == src
    assert src.automated_browser and src.browser.needs_yes and src.consent_per_tool


def test_loire_is_browser_only_with_the_users_yes():
    from engine.adapters.common import sources

    src = sources.source_for("https://archives.loire.fr/n/mentions-legales/n:80")
    assert src is not None and src.name == "ad42"
    assert sources.access_policy(src)[0] == "browser_needs_yes"
    assert src.request_gap >= 5 and src.image_gap >= 5   # robots.txt: Crawl-delay: 5
    assert "robots.txt" in src.ban_message
    assert sources.source_for("https://www.loire.fr/") is None   # the département's main site, own robots.txt


def test_nkp_kramerius_search_is_open_to_scripts_at_10_s():
    from engine.adapters.common import brake, sources

    src = sources.source_for("https://kramerius5.nkp.cz/search/api/v5.0/search?q=x")
    assert src is not None and src.name == "kramerius-nkp"
    assert sources.access_policy(src)[0] == "scripts_allowed"
    assert "public-domain" in src.note
    assert brake._site_group("kramerius5.nkp.cz") == ("kramerius5.nkp.cz", (10.0, 10.0))


def test_ndk_is_manual_only():
    from engine.adapters.common import sources

    src = sources.source_for("https://ndk.cz/view/uuid:1")
    assert src is not None and src.name == "ndk"
    assert sources.source_for("https://www.digitalniknihovna.cz/nkp/view/uuid:1") == src
    assert sources.access_policy(src)[0] == "manual_only"
    assert "account" in src.ban_message
    # the Czech Digital Library is another service: kramerius7.py reads it through its public API
    assert sources.source_for("https://api.ceskadigitalniknihovna.cz/search") is None


def test_matriky_online_needs_the_users_yes_for_each_tool(tmp_path):
    from engine.adapters.common import brake, page_reader, sources

    url = "https://matriky.online/rejstrik?q=Lhota"
    src = sources.source_for(url)
    assert src is not None and src.name == "matriky-online"
    assert sources.access_policy(src) == ("consent_per_tool", "each tool needs the user's yes")
    assert "robots.txt" in src.ban_message
    with pytest.raises(brake.Stopped):
        brake.check_banned("matriky.online", url)
    (tmp_path / "project.json").write_text('{"optional_tools": ["camoufox"], "layer_consent": "ask"}', encoding="utf-8")
    rungs = page_reader._ladder(str(tmp_path), "matriky.online", str(tmp_path))
    assert {r["layer"] for r in rungs if r["applies"] and not r["needs_consent"]} == {"user"}


def test_noela_is_closed_to_scripts_by_robots_txt():
    from engine.adapters.common import sources

    src = sources.source_for("https://www.noela.findbuch.net/php/main.php")
    assert src is not None and src.name == "noela"
    assert "robots.txt" in src.ban_message
    assert sources.access_policy(src)[0] == "browser_needs_yes"
    assert sources.source_for("https://www.other.findbuch.net/php/main.php") is None   # other archives, own robots.txt


def test_austrian_german_and_war_sources_follow_their_terms_and_robots_txt():
    from engine.adapters.common import sources

    want = {
        "https://www.genteam.at/de/": ("genteam", "manual_only", "terms"),
        "https://matriken.tirol.gv.at/view/1": ("matriken-tirol", "browser_needs_yes", "robots.txt"),
        "https://poznan-project.psnc.pl/search.php": ("poznan-project", "manual_only", "prohibit"),
        "https://www.basia.famula.pl/en/": ("basia", "browser_needs_yes", "robots.txt"),
        "https://arolsenarchives.my.site.com/guest/s/": ("arolsen-inquiry", "manual_only", "user"),
    }
    for url, (name, policy, reason) in want.items():
        src = sources.source_for(url)
        assert src is not None and src.name == name, url
        assert sources.access_policy(src)[0] == policy, name
        assert reason in src.ban_message, name
    for url, name in {
        "https://www.friedhoefewien.at/verstorbenensuche": "friedhoefe-wien",
        "https://www.ikg-wien.at/service-archiv": "ikg-wien",
        "https://www.online-ofb.de/": "online-ofb",
        "https://meta.genealogy.net/": "compgen-meta",
        "https://des.genealogy.net/ou1wk/search": "compgen-des",
        "https://www.passagierlisten.de/": "bremen-passenger-lists",
        "https://grandeguerre.icrc.org/en/File/Search": "icrc-1914-1918",
    }.items():
        src = sources.source_for(url)
        assert src is not None and src.name == name, url
        assert sources.access_policy(src)[0] == "scripts_allowed", name
    # the other hosts of these organisations keep their own rules
    assert sources.source_for("https://gov.genealogy.net/").name == "gov-genealogy"
    assert sources.source_for("https://collections.arolsen-archives.org/") is None
    assert sources.source_for("https://www.tirol.gv.at/") is None


def test_group_members():
    from engine.adapters.common import sources

    assert sources.group_members(sources.SOURCES["ad04"]) == ("ad38", "ad04", "ad83")
    assert sources.group_members(sources.SOURCES["familysearch"]) == ()


def test_savoie_and_lyon_hosts_share_their_source_record():
    import pytest

    from engine.adapters.common import brake, sources

    for host in ("archives-numeriques.savoie.fr", "https://recherche-archives.savoie.fr/x", "archives.savoie.fr"):
        assert sources.source_for(host) == sources.SOURCES["ad73"]
    for host in ("recherches.archives-lyon.fr", "www.archinoe.fr"):
        assert sources.source_for(host) == sources.SOURCES["am-lyon"]
    assert brake._site_group("archives-numeriques.savoie.fr") == ("archives.savoie.fr", (3.0, 3.0))
    assert brake._site_group("archives.savoie.fr") == ("archives.savoie.fr", (3.0, 3.0))
    assert brake._site_group("www.archinoe.fr") == ("recherches.archives-lyon.fr", (3.0, 3.0))
    with pytest.raises(brake.Stopped):
        brake.stop_site("recherche-archives.savoie.fr", "HTTP 403")
    for host in ("archives.savoie.fr", "archives-numeriques.savoie.fr"):
        assert brake.stopped_until(host)
    # one record per portal: AD69 and Lyon go on when AD73 refuses
    assert not brake.stopped_until("archives.rhone.fr") and not brake.stopped_until("www.archinoe.fr")
