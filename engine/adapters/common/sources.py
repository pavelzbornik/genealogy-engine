"""Registry of external archive and genealogy sources.

Single source of truth for per-host request gaps, browser policies, script bans,
block-page signatures, and declared credential slots. `brake` derives its
`LIMITS`, `BROWSER_LIMITS`, `BANNED`, and `BAN_TEXT` tables from `SOURCES`.
Agents may read single pages of a script-banned host through the `trawl` MCP server
only within the limits in the genealogy-core skill's trawl.md.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Optional, Tuple
from urllib.parse import urlsplit


@dataclass(frozen=True)
class TicketUse:
    """What one item of an access ticket is (`engine access take --use <name>`)."""

    name: str
    unit: str            # 1 item = 1 <unit>
    item_gap: float      # minimum seconds between items (`engine access next` sleeps it)
    request_gap: float   # minimum seconds between requests; an item may need several, which the caller spaces


@dataclass(frozen=True)
class BrowserPolicy:
    kind: str            # "download" (page script saves files) or "view" (agent reads frames in the viewer)
    batch_max: int       # items per ticket, whatever its use
    per_hour: int        # items per rolling hour, all threads together
    batch_pause: float   # seconds after a batch ends before the next ticket is granted
    item_gap: float      # minimum seconds between images inside a batch
    lease: float         # seconds a granted ticket lives without `done`
    more_uses: Tuple[TicketUse, ...] = ()   # uses besides the default "image"; all share queue, lock and budget
    needs_yes: bool = False   # a ticket alone is not enough: an agent's browser also needs the user's yes (`page layers`)

    @property
    def uses(self) -> Tuple[TicketUse, ...]:
        """The default use (1 item = 1 image) first, then the others."""
        return (TicketUse("image", "image", self.item_gap, self.item_gap), *self.more_uses)


@dataclass(frozen=True)
class SigninPolicy:
    """Optional agent sign-in (`engine signin`). The workspace turns it on by setting the source's
    USERNAME and PASSWORD credential slots; without them the user signs in by hand."""

    origin: str                 # origin of the sign-in form page; the credentials are posted only to it
    login_url: str              # page the agent opens before `engine signin start`
    username_selector: str      # CSS selector of the username field
    password_selector: str = 'input[type="password"]'
    signed_in_fresh: float = 4 * 3600   # after a reported success, others check their tab instead of signing in
    failure_cooldown: float = 900.0     # after a failed sign-in nobody tries again for this long
    attempts_per_hour: int = 3


@dataclass(frozen=True)
class Source:
    name: str
    hosts: Tuple[str, ...]
    request_gap: Optional[float] = None
    image_gap: Optional[float] = None
    script_paths: Optional[re.Pattern[str]] = None
    ban_message: Optional[str] = None
    block_text: Optional[re.Pattern[bytes]] = None
    block_sizes: Tuple[int, ...] = ()
    browser: Optional[BrowserPolicy] = None
    credentials: Tuple[str, ...] = ()
    credentials_plain_ok: bool = False   # .env may hold these slots as plain values, not only op:// references
    signin: Optional[SigninPolicy] = None
    group: Optional[str] = None   # brake group: members share one stop, spacing, access queue and hourly budget
    # paths that start a new scan made of many tiles (Zoomify ImageProperties.xml): the brake treats them as requests
    # and keeps request_gap between scans, while the tiles of one scan follow at image_gap
    scan_start: Optional[re.Pattern[str]] = None
    automated_browser: bool = True   # False: no automated browser either (engine page read refuses the source)
    consent_per_tool: bool = False
    note: str = ""

    @property
    def own_route(self) -> bool:
        """Read only by its own browser route (tickets or sign-in), outside the page reader and the access layers. A
        source whose tickets also need the user's yes stays in the layers, which record that yes."""
        return self.signin is not None or (self.browser is not None and not self.browser.needs_yes)


_NO_SCRIPTS = re.compile(r"(?!)")

# AD38's firewall blocked after ~150 views in 20 min (Dec 2026), and AD04 answered "Attack detected" to its first
# request the same day. The Arkotheque portals are one brake group: one stop, one queue and one hourly budget.
_ARKOTHEQUE_BLOCK = re.compile(rb"Attack detected|Your request has been blocked", re.I)
_ARKOTHEQUE_BROWSER = BrowserPolicy(
    kind="download",
    batch_max=20,
    per_hour=30,
    batch_pause=600,
    item_gap=3,
    lease=900,
)


_SOURCE_LIST: Tuple[Source, ...] = (
    Source(
        name="za-opava",
        hosts=("archives.cz",),
        request_gap=4.0,
        image_gap=0.3,
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "Since November 2026 ZA Opava (digi.archives.cz, images.archives.cz) refuses tools (robots.txt, images "
            "HTTP 403/404), so use neither soal_zoomify.py nor your own scripts. Read in Claude in Chrome: a screenshot of the "
            "zoomed record, the whole scan from the browser cache (cache.py from-chrome); see reference/portaly.md, ZA Opava. "
            "Do not work around this (another User-Agent, tool or headers)."
        ),
        block_text=re.compile(rb"zablokov[a\xc3\xa1]n|byl[a ]+zablokov|blocked", re.I),
        note="ZA Opava (digi.archives.cz, images.archives.cz): robots.txt Disallow: /, blocks for 30 min, images 403/404 to scripts.",
    ),
    Source(
        name="nominatim",
        hosts=("nominatim.openstreetmap.org",),
        request_gap=1.1,
        image_gap=1.1,
        note="Nominatim policy: at most 1 request per s.",
    ),
    Source(
        name="matriky-index",
        hosts=("pe-pan.github.io",),
        request_gap=1.0,
        image_gap=1.0,
        note="Community PERO OCR parish index (pe-pan/matriky-index).",
    ),
    Source(
        name="pmgenealogie",
        hosts=("pmgenealogie.cz",),
        request_gap=10.0,
        image_gap=10.0,
        note="PM Genealogie volunteer surname index of Moravian and Bohemian registers. One person's site with no "
             "stated reuse terms: single family and village queries only.",
    ),
    Source(
        name="gov-genealogy",
        hosts=("gov.genealogy.net",),
        request_gap=1.0,
        image_gap=1.0,
        note="CompGen GOV historical gazetteer REST API.",
    ),
    Source(
        name="geo-api-gouv",
        hosts=("geo.api.gouv.fr",),
        request_gap=0.2,
        image_gap=0.2,
        note="French INSEE commune geocoder API.",
    ),
    Source(
        name="mza",
        hosts=("mza.cz",),
        request_gap=4.0,
        image_gap=4.0,
        script_paths=re.compile(r"/actapublica/matrika/hledani"),
        ban_message=(
            "Since 2 Nov 2026 MZA does not allow downloads by script. A script may only search for books "
            "(https://www.mza.cz/actapublica/matrika/hledani?typ=obec&search_by_obec=<obec>&page=<n>); book details "
            "and scans only in the Acta Publica viewer: zoom in on the record and save a screenshot (reference/portaly.md, "
            "MZA Brno). Do not work around this (another address, tool or headers)."
        ),
        note="MZA Brno: scripts may only search for books; fast catalogue requests also get blocked.",
    ),
    Source(
        name="actapublica-eu",
        hosts=("actapublica.eu",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "actapublica.eu is not an MZA site (MZA does not manage the domain), so do not use it. The MZA registers are at "
            "https://www.mza.cz/actapublica (scripts may only search for books, scans in the browser; reference/portaly.md, MZA Brno)."
        ),
        note="Third-party domain with MZA content (MZA on 3 Nov 2026: not managed by us).",
    ),
    Source(
        name="soa-trebon",
        hosts=("digi.ceskearchivy.cz",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "Since 2 Nov 2026 SOA Třeboň refuses the rodokmen tool (HTTP 403), so use neither trebon.py nor your own scripts. "
            "Read the registers in the digi.ceskearchivy.cz viewer: zoom in on the record and save a screenshot (reference/portaly.md, "
            "SOA Třeboň). Do not work around this (another User-Agent, tool or headers)."
        ),
        # 15 images take 5-8 min at 20-30 s each, so the lease leaves about twice that. The pause is FamilySearch's,
        # which has the same gap between images.
        browser=BrowserPolicy(
            kind="download",
            batch_max=15,
            per_hour=120,
            batch_pause=120,
            item_gap=20,
            lease=900,
            needs_yes=True,
        ),
        note="SOA Trebon: since 2 Nov 2026 returns 403 to the tool (User-Agent rodokmen).",
    ),
    Source(
        name="soa-praha",
        hosts=("soapraha.cz",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "Since 2 Nov 2026 SOA Praha (eBadatelna) bans the rodokmen tool (robots.txt, HTTP 403), so use neither ebadatelna.py "
            "nor your own scripts. Read the registers in the eBadatelna viewer: crop the record from the scan the viewer loaded, "
            "and take a screenshot (reference/portaly.md, SOA Praha). Do not work around this (another User-Agent, tool or headers)."
        ),
        note="SOA Praha (eBadatelna): since 2 Nov 2026 robots.txt User-agent: rodokmen / Disallow: /, 403.",
    ),
    Source(
        name="ahmp",
        hosts=("digi.ahmp.cz", "digi-images.ahmp.cz"),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "The new AHMP Archive Catalogue (digi.ahmp.cz) refuses tools (robots.txt, bot protection, a ban on "
            "automation on the home page). Read in Claude in Chrome: a screenshot of the zoomed record, the whole scan "
            "from the browser cache (cache.py from-chrome); see reference/portaly.md, AHMP. Do not work around this (another "
            "User-Agent, tool or headers)."
        ),
        note="AHMP new Archive Catalogue: robots.txt Disallow: /, bot protection.",
    ),
    Source(
        name="nacr",
        hosts=("digi.nacr.cz",),
        request_gap=4.0,
        image_gap=4.0,
        note="National Archives (police registrations): throttles by IP after a few fast cards.",
    ),
    Source(
        name="nacr-badatelna",
        hosts=("digitalnibadatelna.nacr.cz",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "The National Archives Digital Reading Room (digitalnibadatelna.nacr.cz, including Tereziánský katastr český) "
            "disallows automated scripts (robots.txt Disallow: /). Browse and read scans in the browser with polite "
            "spacing (~10 s between pages), collect saved scans with `engine downloads ingest`, and use theresian_cadastre.py "
            "for URL normalization, citations, and volumes.json entries. Do not work around this."
        ),
        note="National Archives Digital Reading Room (digitalnibadatelna.nacr.cz): robots.txt Disallow: /; browser only.",
    ),
    Source(
        name="aron",
        hosts=("aron.vychodoceskearchivy.cz",),
        request_gap=2.0,
        image_gap=2.0,
        note="ARON: a whole scan (2-4 MB) in one request; imgx.... tiles stay at 0.1 s.",
    ),
    Source(
        name="soal-images",
        hosts=("images.soalitomerice.cz",),
        request_gap=8.0,
        image_gap=0.1,
        scan_start=re.compile(r"/ImageProperties\.xml$"),
        note="SOA Litoměřice image server (soal_zoomify.py): a burst of scans without a pause got HTTP 429 and a block "
             "of up to 8 h. One Zoomify scan is ImageProperties.xml plus dozens of tiles: 8 s between scans, not tiles.",
    ),
    Source(
        name="portafontium",
        hosts=("portafontium.eu",),
        request_gap=10.0,
        image_gap=10.0,
        note="SOA Plzen: robots.txt Crawl-delay: 10 (an IIIF scan is one request).",
    ),
    Source(
        name="slovakiana",
        hosts=("slovakiana.sk",),
        request_gap=10.0,
        image_gap=10.0,
        note="Slovakiana (SNA): robots.txt Crawl-delay: 10 (applies to wcm.* API and content.* scans).",
    ),
    Source(
        name="kramerius-cbvk",
        hosts=("kramerius.cbvk.cz",),
        request_gap=10.0,
        image_gap=10.0,
        note="Regional Kramerius instance of JVK.",
    ),
    Source(
        name="kramerius-svkpk",
        hosts=("kramerius.svkpk.cz",),
        request_gap=10.0,
        image_gap=10.0,
        note="Regional Kramerius instance of SVK Plzen.",
    ),
    Source(
        name="kramerius-nkp",
        hosts=("kramerius5.nkp.cz",),
        request_gap=10.0,
        image_gap=10.0,
        note="Czech National Library Kramerius: public search by script (kramerius.py); page images only for "
             "public-domain works (dostupnost:public), never for works out of commerce (DNNT).",
    ),
    Source(
        name="ndk",
        automated_browser=False,
        # not ceskadigitalniknihovna.cz (kramerius7.py), which has its own public API
        hosts=("ndk.cz", "digitalniknihovna.cz"),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "Signed-in reading in the National Digital Library (ndk.cz, digitalniknihovna.cz) is manual only: its terms "
            "(https://ndk.cz/assets/pages/terms_of_use.html) forbid machine extraction and downloading of works out of "
            "commerce (DNNT) and block the reader's account for it. The rule covers all of both sites, other libraries' "
            "works on digitalniknihovna.cz included. Search by script with kramerius.py, then have the user "
            "read the page by hand and give you the citation (archives-cz, indexes.md). Do not work around this (another "
            "User-Agent, tool or headers)."
        ),
        note="Czech National Digital Library, signed-in reading: user's browser only (terms forbid machine extraction of DNNT "
             "works); covers all of ndk.cz and digitalniknihovna.cz, every library on it included.",
    ),
    Source(
        name="matriky-online",
        hosts=("matriky.online",),
        consent_per_tool=True,
        request_gap=10,
        image_gap=10,
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "matriky.online's robots.txt disallows AI agents by name (ClaudeBot, anthropic-ai, ChatGPT-User and others). "
            "Explain this and ask the user before using each tool: `engine page layers matriky.online` (archives-cz, "
            "indexes.md)."
        ),
        note="matriky.online (finding aid for registers in nine Czech archives): the user decides separately for each tool "
             "(robots.txt names AI agents).",
    ),
    Source(
        name="archivinazionali",
        hosts=("archivinazionali.cultura.gov.it",),
        request_gap=3.0,
        image_gap=3.0,
        note="Portale Archivi Nazionali: SIAS catalogue (JSON), robots.txt allows everything.",
    ),
    Source(
        name="antenati-portal",
        hosts=("antenati.cultura.gov.it",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "The Antenati portal (antenati.cultura.gov.it) refuses tools (HTTP 403 even for robots.txt). Search and browse "
            "volumes in the browser only; `it iiif` then downloads the manifest address (dam-antenati.cultura.gov.it/.../manifest) "
            "taken from the browser (archives-it SKILL.md). Do not work around this (another User-Agent, tool or headers)."
        ),
        note="Antenati portal: 403 to tools even for robots.txt (bot protection, 12/2026).",
    ),
    Source(
        name="antenati-dam",
        hosts=("dam-antenati.cultura.gov.it",),
        request_gap=3.0,
        image_gap=3.0,
        note="Antenati: IIIF manifests (robots.txt: use=reference).",
    ),
    Source(
        name="antenati-iiif",
        hosts=("iiif-antenati.cultura.gov.it",),
        request_gap=3.0,
        image_gap=1.0,
        note="Antenati: IIIF scans, at most 1 per s.",
    ),
    Source(
        name="beweb",
        hosts=("beweb.chiesacattolica.it",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "BeWeb refuses tools (HTTP 403 even for robots.txt); search for church archives and parishes in the browser. "
            "Do not work around this (another User-Agent, tool or headers)."
        ),
        note="BeWeb (CEI): 403 to tools even for robots.txt.",
    ),
    Source(
        name="as-torino-rubriche",
        hosts=("archiviodistatotorino.beniculturali.it",),
        request_gap=3.0,
        image_gap=3.0,
        note="AS Torino: rubriche PDFs of the Ivrea district (it rubrica).",
    ),
    Source(
        name="as-torino",
        hosts=("archiviodistatotorino.cultura.gov.it",),
        request_gap=3.0,
        image_gap=3.0,
        script_paths=re.compile(r"(?!/fondi)"),
        ban_message=(
            "Archivio di Stato di Torino returns HTTP 403 to tools for the /fondi inventories, so open the inventory in the browser. "
            "Other pages (guides, the ruoli matricolari database) work by script. Do not work around this."
        ),
        note="AS Torino: guides and Distretto di Torino ruoli database; /fondi inventories are browser-only.",
    ),
    Source(
        name="ad69",
        hosts=("archives.rhone.fr",),
        request_gap=3.0,
        image_gap=3.0,
        note="AD69 Rhone (hosted by Naoned): fr ligeo uses its search, record, visualizer and classification plan "
             "addresses, but since 22 Dec 2026 the portal can answer scripts with a JavaScript bot check (fr ligeo then exits 4).",
    ),
    Source(
        name="ad73",
        # the two older hosts redirect to archives.savoie.fr
        hosts=("archives.savoie.fr", "archives-numeriques.savoie.fr", "recherche-archives.savoie.fr"),
        request_gap=3.0,
        image_gap=3.0,
        note="AD73 Savoie (hosted by Naoned): fr ligeo uses its search, record and visualizer addresses, but "
             "since 22 Dec 2026 the portal can answer scripts with a JavaScript bot check (fr ligeo then exits 4), and it refuses raw curl (403).",
    ),
    Source(
        name="am-lyon",
        hosts=("recherches.archives-lyon.fr", "archinoe.fr"),
        request_gap=3.0,
        image_gap=3.0,
        note="Archives municipales de Lyon: search portal, and its viewer on archinoe.fr.",
    ),
    Source(
        name="ad01",
        hosts=("archives.ain.fr",),
        request_gap=5.0,   # robots.txt: Crawl-delay: 5
        image_gap=5.0,
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "AD01 Ain (www.archives.ain.fr) serves a JavaScript anti-bot challenge (\"Making sure you're not a bot!\") "
            "to scripted HTTP clients. Browse and read scans in the browser only. On 22 Dec 2026 it also refused two "
            "agent-driven browsers (HTTP 403), so after a 403 ask the user to open it. Do not work around this."
        ),
        block_text=re.compile(rb"Making sure you're not a bot!", re.I),
        note="AD01 Ain: JS anti-bot challenge to scripts, HTTP 403 to agent-driven browsers (22 Dec 2026); browser only.",
    ),
    Source(
        name="ad31",
        hosts=("archives.haute-garonne.fr",),
        request_gap=5.0,   # robots.txt: Crawl-delay: 5
        image_gap=5.0,
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "AD31 Haute-Garonne (archives.haute-garonne.fr) serves a JavaScript anti-bot challenge "
            "(\"Making sure you're not a bot!\") to scripted HTTP clients. Browse and read scans in the browser only. "
            "On 22 Dec 2026 it also refused agent-driven browsers (HTTP 403), so after a 403 ask the user to open it. "
            "Do not work around this."
        ),
        block_text=re.compile(rb"Making sure you're not a bot!", re.I),
        note="AD31 Haute-Garonne: JS anti-bot challenge to scripts, HTTP 403 to agent-driven browsers (22 Dec 2026); browser only.",
    ),
    Source(
        name="ad42",
        hosts=("archives.loire.fr",),
        request_gap=6.0,   # robots.txt: Crawl-delay: 5
        image_gap=6.0,
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "AD42 Loire (archives.loire.fr) answers scripts with HTTP 403, and its robots.txt disallows searches, result "
            "pages and image views. Read it in the browser only, with the user's yes; after a 403 ask the user to open "
            "it. Do not work around this (another User-Agent, tool or headers)."
        ),
        note="AD42 Loire (Ligeo): HTTP 403 to curl, robots.txt disallows searches and image views (22 Dec 2026); browser only.",
    ),
    Source(
        name="ad38",
        hosts=("archives-isere.fr",),
        request_gap=6.0,
        image_gap=6.0,
        block_text=_ARKOTHEQUE_BLOCK,
        block_sizes=(654,),
        browser=_ARKOTHEQUE_BROWSER,
        group="arkotheque",
        note="AD38 Isere (Arkotheque): firewall blocked IP after ~150 views in 20 min (5 Dec 2026); scans through browser (fr arko).",
    ),
    Source(
        name="ad04",
        hosts=("archives04.fr",),
        request_gap=6.0,
        image_gap=6.0,
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "AD04 Alpes-de-Haute-Provence (archives04.fr) is an Arkotheque portal that answers scripts with a "
            "JavaScript cookie redirect. Read and download scans in a browser tab only, under an access ticket "
            "(engine access take ad04). Do not work around this."
        ),
        block_text=_ARKOTHEQUE_BLOCK,
        browser=_ARKOTHEQUE_BROWSER,
        group="arkotheque",
        note=(
            "AD04 Alpes-de-Haute-Provence (Arkotheque): JS cookie redirect to scripts; firewall blocked access "
            "on 2026-12-05 and reopened on 2026-12-06; browser only, AD38 pacing (fr arko)."
        ),
    ),
    Source(
        name="ad83",
        hosts=("archives.var.fr",),
        request_gap=6.0,
        image_gap=6.0,
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "AD83 Var (archives.var.fr, Arkotheque under /arkotheque/) answers scripts with a JavaScript cookie "
            "redirect. Read and download scans in a browser tab only, under an access ticket (engine access take ad83). "
            "Do not work around this."
        ),
        block_text=_ARKOTHEQUE_BLOCK,
        browser=_ARKOTHEQUE_BROWSER,
        group="arkotheque",
        note="AD83 Var (Arkotheque under /arkotheque/): JS cookie redirect to scripts; browser only, AD38 pacing (fr arko).",
    ),
    Source(
        name="cgd",
        hosts=("caids.geneabank.org",),
        request_gap=10.0,
        image_gap=10.0,
        note="CGD Dauphine indexes on GeneaBank: robots.txt Crawl-delay: 10.",
    ),
    Source(
        name="geneabank",
        hosts=("www.geneabank.org",),
        request_gap=10.0,
        image_gap=10.0,
        note="GeneaBank coverage catalog (fr geneabank).",
    ),
    Source(
        name="mdh",
        hosts=("memoiredeshommes.defense.gouv.fr",),
        request_gap=3.0,
        image_gap=3.0,
        note="Memoire des hommes: CSV downloads of the name databases (fr mdh).",
    ),
    Source(
        name="familysearch",
        hosts=("familysearch.org",),
        request_gap=4.0,
        image_gap=4.0,
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "FamilySearch refuses scripts (HTTP 403) and records need a sign-in, so the catalogue and scans are browser only; "
            "save a scan with cache.py save (genealogy-fs, archives-it), or read French microfilm frames under an access viewing lease (archives-fr). "
            "Do not work around this (another User-Agent, tool or headers)."
        ),
        browser=BrowserPolicy(
            kind="view",
            batch_max=10,
            per_hour=60,
            batch_pause=120,
            item_gap=20,
            lease=1800,
            more_uses=(TicketUse("api", "person or plan item", item_gap=4, request_gap=4),),   # tree API helpers
        ),
        credentials=("GENEALOGY_FAMILYSEARCH_USERNAME", "GENEALOGY_FAMILYSEARCH_PASSWORD"),
        credentials_plain_ok=True,
        signin=SigninPolicy(
            origin="https://ident.familysearch.org",
            login_url="https://www.familysearch.org/auth/familysearch/login",
            username_selector='input[autocomplete="username"], input[name="userName"], #userName',
        ),
        note="FamilySearch: browser only (terms of use prohibit bulk downloading/scraping); view-only lease.",
    ),
    Source(
        name="geneanet",
        hosts=("geneanet.org",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "Geneanet Terms of Service prohibit scraping and automated requests, and Cloudflare Turnstile blocks "
            "scripts and automated browsers on geneanet.org and gw.geneanet.org. Have the user search in a normal "
            "browser, or batch gw.geneanet.org/<user>?lang=en&m=N&v=<Surname> tabs for user confirmation; for a "
            "local GEDCOM export, run `engine fr geneanet-diff`. Single public pages may be read with the trawl MCP server or, "
            "where the workspace turned it on, `engine page read`, within the limits in genealogy-core trawl.md. "
            "Do not work around this (another User-Agent, tool or headers)."
        ),
        block_text=re.compile(
            rb"Just a moment|Verifying you are human|cf-browser-verification|challenges\.cloudflare\.com",
            re.I,
        ),
        note="Geneanet: browser only (ToS prohibit scraping; Cloudflare Turnstile triggers per query/page in automated browsers).",
    ),
    Source(
        name="webmii",
        hosts=("webmii.com",),
        script_paths=_NO_SCRIPTS,
        ban_message="Webmii is browser only. Check the original page behind each result (genealogy-places, directories.md).",
        note="Webmii: public mentions of a name. The results load after the page opens.",
    ),
    Source(
        name="hlidacstatu",
        hosts=("hlidacstatu.cz",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "Use the Hlídač státu Osoby page in a browser only. Do not use the API or MCP server "
            "(genealogy-places, directories.md)."
        ),
        note="Hlídač státu: Czech public roles and organisations. Search results include similar surnames.",
    ),
    Source(
        name="northdata",
        hosts=("northdata.com", "northdata.fr", "northdata.de"),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "Use North Data Quick Search in a browser only. Check the spelling and company role "
            "(genealogy-places, directories.md)."
        ),
        note="North Data: European business registers. Even quoted searches can return other surnames.",
    ),
    Source(
        name="insee-deces",
        hosts=("deces.matchid.io",),
        request_gap=2.0,
        image_gap=2.0,
        note=(
            "INSEE death file (deaths since 1970) through the matchID search API; open data. "
            "See the genealogy-core skill's graves-and-notices.md."
        ),
    ),
    Source(
        name="cevh",
        hosts=("evidencevh.mo.gov.cz",),
        request_gap=5.0,
        image_gap=5.0,
        note="Czech Ministry of Defence register of war graves (death_sources.py war-dead): public, no robots.txt.",
    ),
    Source(
        name="ceskehrbitovy",
        hosts=("ceskehrbitovy.cz",),
        request_gap=5.0,
        image_gap=5.0,
        script_paths=re.compile(r"/(?!(?:admin|obce|village|nahledhm)(?:/|$))"),
        ban_message=(
            "The robots.txt of ceskehrbitovy.cz disallows /admin/, /obce/, /village/ and /nahledhm/. Search with "
            "death_sources.py, which stays on the allowed pages. Do not work around this."
        ),
        note="Mapped Czech municipal cemeteries (death_sources.py graves): at most 15 names per search.",
    ),
    Source(
        name="prazskehrbitovy",
        hosts=("mapy.hrbitovy.cz",),
        request_gap=4.0,
        image_gap=4.0,
        note=(
            "Prague grave register (death_sources.py prague): one name at a time, no bulk listing. It also lists living "
            "holders of graves."
        ),
    ),
    Source(
        name="pohrebniradce",
        hosts=("pohrebniradce.cz",),
        request_gap=10.0,
        image_gap=10.0,
        note=(
            "Czech death notices (death_sources.py notices). The site's rules let AI services read and quote pages with a "
            "link, and forbid copying a substantial part of the database: single-name searches only."
        ),
    ),
    Source(
        name="tichavzpominka",
        hosts=("tichavzpominka.cz",),
        consent_per_tool=True,
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "Ticha vzpominka's terms (section 10) forbid repeated automated download, single records included, and its "
            "robots.txt disallows the name search. Have the user search in a normal browser, or explain this and ask before "
            "using each tool (archives-cz, deaths.md). Do not work around this."
        ),
        note="Tichá vzpomínka (Czech death notices since 2026): no scripts, terms forbid automated download.",
    ),
    Source(
        name="libramemoria",
        automated_browser=False,
        hosts=("libramemoria.com",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "Libra Memoria's robots.txt disallows AI agents by name (anthropic-ai, Claude-Web, ChatGPT-User) and "
            "paged listings, so neither scripts, trawl nor an automated browser may read it. Have the user open the "
            "notice in a normal browser and paste or screenshot it (genealogy-core, graves-and-notices.md). "
            "Do not work around this (another User-Agent, tool or headers)."
        ),
        note="Libra Memoria (French press death notices): user's browser only (robots.txt names AI agents).",
    ),
    Source(
        name="billiongraves",
        automated_browser=False,
        hosts=("billiongraves.com",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "BillionGraves' robots.txt disallows AI agents by name (Claude-User, ChatGPT-User and others), so neither "
            "scripts, trawl nor an automated browser may read it. Have the user search in a normal browser and paste "
            "the hits (genealogy-core, graves-and-notices.md). Do not work around this (another User-Agent, tool or headers)."
        ),
        block_text=re.compile(
            rb"Just a moment|Verifying you are human|cf-browser-verification|challenges\.cloudflare\.com",
            re.I,
        ),
        note="BillionGraves: grave photos and transcriptions; user's browser only (robots.txt names AI agents).",
    ),
    Source(
        name="findagrave",
        automated_browser=False,
        hosts=("findagrave.com",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "Find a Grave's robots.txt disallows AI agents by name (Claude-User, ChatGPT-User and others), so neither "
            "scripts, trawl nor an automated browser may read it. Have the user search in a normal browser and paste "
            "the hits (genealogy-core, graves-and-notices.md). Do not work around this (another User-Agent, tool or headers)."
        ),
        block_text=re.compile(
            rb"Just a moment|Verifying you are human|cf-browser-verification|challenges\.cloudflare\.com",
            re.I,
        ),
        note="Find a Grave: memorials and grave photos; user's browser only (robots.txt names AI agents).",
    ),
    Source(
        name="matricula",
        hosts=("matricula-online.eu",),
        consent_per_tool=True,
        request_gap=10,
        image_gap=10,
        browser=BrowserPolicy(kind="download", batch_max=15, per_hour=120, batch_pause=120,
                              item_gap=10, lease=900, needs_yes=True),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "Matricula Online's terms of use prohibit automated retrieval of images and metadata. Explain this "
            "and ask the user before using each tool. Check script consent from the workspace root with "
            "`engine page layers matricula-online.eu --check script` (archives-at)."
        ),
        note="Matricula Online (church registers): the user decides separately for each tool.",
    ),
    Source(
        name="noela",
        hosts=("noela.findbuch.net",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "The robots.txt of the NÖ Landesarchiv viewer (noela.findbuch.net) disallows /php/ and /pics/, which hold its "
            "catalogue and scans, so neither scripts nor trawl may read it. Have the user open the record in a normal "
            "browser. Do not work around this (another User-Agent, tool or headers)."
        ),
        note="NÖ Landesarchiv (Lower Austria) viewer: robots.txt disallows /php/ and /pics/; browser only.",
    ),
    Source(
        name="genteam",
        automated_browser=False,
        hosts=("genteam.at", "genteam.eu"),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "GenTeam's terms forbid automated reading of its databases and passing records or access codes to others, and "
            "every search needs a personal account. Have the user search in their own browser and tell you the hits "
            "(archives-at, sources.md). Do not work around this (another User-Agent, tool or headers)."
        ),
        note="GenTeam (Austrian name indexes): user's browser only (terms forbid automated reading; personal account).",
    ),
    Source(
        name="matriken-tirol",
        hosts=("matriken.tirol.gv.at",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "The robots.txt of Matriken Tirol Online (matriken.tirol.gv.at) disallows all but its start, parish and "
            "search result pages, and the scans open only after the reader accepts the terms of use. Have the user open "
            "the book in a normal browser (archives-at, sources.md). Do not work around this (another User-Agent, tool "
            "or headers)."
        ),
        note="Matriken Tirol Online (church registers): robots.txt closes the viewer; browser only, terms accepted by the user.",
    ),
    Source(
        name="friedhoefe-wien",
        hosts=("friedhoefewien.at",),
        request_gap=10.0,
        image_gap=10.0,
        note="Friedhöfe Wien burial search: robots.txt allows everything, no terms on automated use found (Dec 2026); "
             "single-name searches only.",
    ),
    Source(
        name="ikg-wien",
        hosts=("ikg-wien.at",),
        request_gap=10.0,
        image_gap=10.0,
        note="IKG Wien archive and registry office: information pages only; the user sends the enquiry.",
    ),
    Source(
        name="online-ofb",
        hosts=("online-ofb.de",),
        request_gap=10.0,
        image_gap=10.0,
        script_paths=re.compile(r"/(?!superduperdoku(?:/|$))"),
        ban_message=(
            "The robots.txt of online-ofb.de disallows /superduperdoku/. Look up single families in the village books "
            "instead. Do not work around this."
        ),
        note="CompGen Online-Ortsfamilienbücher: robots.txt bars some crawlers by name, no terms on automated use found "
             "(Dec 2026); single family and village lookups only.",
    ),
    Source(
        name="compgen-meta",
        hosts=("meta.genealogy.net",),
        request_gap=10.0,
        image_gap=10.0,
        note="CompGen meta-search: one search queries many volunteer databases at once, so single names only.",
    ),
    Source(
        name="compgen-des",
        hosts=("des.genealogy.net",),
        request_gap=10.0,
        image_gap=10.0,
        script_paths=re.compile(r"/(?!search/suggest(?:/|$))"),
        ban_message=(
            "The robots.txt of des.genealogy.net disallows /search/suggest/. Search with the project's own form, such as "
            "/ou1wk/search. Do not work around this."
        ),
        note="CompGen data entry system (Austro-Hungarian casualty lists and other indexes): single-name searches only.",
    ),
    Source(
        name="bremen-passenger-lists",
        hosts=("public-juling.de", "passagierlisten.de"),   # passagierlisten.de points to public-juling.de
        request_gap=10.0,
        image_gap=10.0,
        note="Bremen passenger lists database (CC BY 4.0, no robots.txt): single-name searches only.",
    ),
    Source(
        name="poznan-project",
        automated_browser=False,
        hosts=("poznan-project.psnc.pl",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "The Poznan Project's pages prohibit automated scraping or extraction of its data, sharing exports and "
            "commercial use. Have the user search in their own browser and tell you the hits (archives-de, sources.md). "
            "Do not work around this (another User-Agent, tool or headers)."
        ),
        note="Poznan Project marriage index: user's browser only (automated extraction prohibited).",
    ),
    Source(
        name="basia",
        hosts=("basia.famula.pl",),
        request_gap=10.0,   # robots.txt: Crawl-delay: 10
        image_gap=10.0,
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "BaSIA's robots.txt disallows its search, record and scan pages, and its terms forbid mass automated "
            "download. Have the user search in a normal browser (archives-de, sources.md). Do not work around this "
            "(another User-Agent, tool or headers)."
        ),
        note="BaSIA archival index (Greater Poland): robots.txt closes the search to tools; browser only.",
    ),
    Source(
        name="icrc-1914-1918",
        hosts=("grandeguerre.icrc.org",),
        request_gap=10.0,
        image_gap=10.0,
        note="ICRC prisoner cards 1914-1918: files for personal use only; the terms forbid putting the content in any other "
             "database, so cite and link a card and keep its image out of the tree.",
    ),
    Source(
        name="arolsen-inquiry",
        automated_browser=False,
        hosts=("arolsenarchives.my.site.com",),
        script_paths=_NO_SCRIPTS,
        ban_message=(
            "The Arolsen Archives inquiry form sends a request in the user's name, so only the user fills it in and sends "
            "it. Draft the answers for them (genealogy-core, war-records.md; genealogy-requests)."
        ),
        note="Arolsen Archives inquiry form: the user sends it.",
    ),
)

SOURCES: Dict[str, Source] = {src.name: src for src in _SOURCE_LIST}


def extract_host(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    if "://" in raw:
        return (urlsplit(raw).hostname or "").lower().rstrip(".")
    return raw.split("/", 1)[0].split(":", 1)[0].lower().rstrip(".")


_extract_host = extract_host


def source_for(name_or_host_or_url: str) -> Optional[Source]:
    """Resolve a source by registry name, host suffix, subdomain, or URL."""
    raw = (name_or_host_or_url or "").strip()
    if not raw:
        return None
    by_name = SOURCES.get(raw.lower())
    if by_name is not None:
        return by_name
    host = _extract_host(raw)
    if not host:
        return None
    best: Optional[Tuple[int, Source]] = None
    for src in SOURCES.values():
        for suffix in src.hosts:
            if host == suffix or host.endswith("." + suffix):
                if best is None or len(suffix) > best[0]:
                    best = (len(suffix), src)
    return best[1] if best is not None else None


def brake_limits() -> Dict[str, Tuple[float, float]]:
    out: Dict[str, Tuple[float, float]] = {}
    for src in SOURCES.values():
        if src.request_gap is not None and src.image_gap is not None:
            for h in src.hosts:
                out[h] = (src.request_gap, src.image_gap)
    return out


def brake_groups() -> Dict[str, str]:
    """End of the host name -> brake record, where that is not the host itself: the members of a source group, and the
    further hosts of a source with its own spacing, which share the record of its first host."""
    return {h: brake_key(src) for src in SOURCES.values() if src.group or src.request_gap is not None
            for h in src.hosts if h != brake_key(src)}


def brake_key(src: Source) -> str:
    """The name a source's brake record is kept under: its group, else its first host."""
    return src.group or src.hosts[0]


def group_members(src: Source) -> Tuple[str, ...]:
    """Names of the sources that share this source's queue, lock and budget (itself included), or () without a group."""
    return tuple(s.name for s in SOURCES.values() if s.group == src.group) if src.group else ()


def access_policy(src: Source) -> Tuple[str, str]:
    """(key, short text) saying how an agent may read the source, from the fields the brake and page_reader enforce."""
    if not src.automated_browser:
        return "manual_only", "manual only (no scripts, no automated browser)"
    if src.consent_per_tool:
        return "consent_per_tool", "each tool needs the user's yes" + (
            ", browser batches also need a ticket" if src.browser is not None else "")
    if src.own_route:
        return "browser_only", "browser only" + (", with a ticket" if src.browser is not None else "")
    if src.ban_message is None:
        return "scripts_allowed", "scripts allowed"
    if src.script_paths in (None, _NO_SCRIPTS):
        ticket = "with a ticket, " if src.browser is not None else ""
        return "browser_needs_yes", f"browser only, {ticket}an agent's browser needs the user's yes"
    return "scripts_allowed", "scripts allowed on some pages, the rest in a browser with the user's yes"


def brake_scan_start() -> Dict[str, re.Pattern[str]]:
    """Brake record -> the path pattern that starts a new scan (Source.scan_start)."""
    return {brake_key(src): src.scan_start for src in SOURCES.values() if src.scan_start is not None}


def brake_browser_limits() -> Dict[str, Tuple[int, int]]:
    out: Dict[str, Tuple[int, int]] = {}
    for src in SOURCES.values():
        if src.browser is not None:
            out[brake_key(src)] = (src.browser.per_hour, int(src.browser.batch_pause))
    return out


def brake_banned() -> Dict[str, Tuple[re.Pattern[str], str]]:
    out: Dict[str, Tuple[re.Pattern[str], str]] = {}
    for src in SOURCES.values():
        if src.ban_message is not None:
            pat = src.script_paths if src.script_paths is not None else _NO_SCRIPTS
            for h in src.hosts:
                out[h] = (pat, src.ban_message)
    return out


def brake_ban_text() -> Dict[str, re.Pattern[bytes]]:
    out: Dict[str, re.Pattern[bytes]] = {}
    for src in SOURCES.values():
        if src.block_text is not None:
            out[brake_key(src)] = src.block_text
    return out
