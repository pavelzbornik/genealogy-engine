"""Short print chapters assembled from the edition's register and source list."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from html import escape
import re


_TEXT = {
    "cs": ("Rodinný portrét", "Rodiče", "Dítě", "a", "Co se u vás vyprávělo?",
           "Zkuste si s rodinou projít jména a fotografie. Zapište si i to, kdo vám příběh vyprávěl.",
           "Kdo mi to vyprávěl a co si pamatuji",
           ("Jak se doma tomuto člověku říkalo?", "Kterou rodinnou příhodu si vybavujete?",
            "Zachovala se v rodině fotografie nebo dopis?"),
           ("Narodil se", "Narodila se", "zemřel", "zemřela"), "Která vzpomínka by nám mohla pomoci?"),
    "fr": ("Portrait de famille", "Parents", "Enfant", "et", "Les souvenirs de famille",
           "Parcourez ces noms et les photos en famille. Notez aussi qui vous a raconté chaque histoire.",
           "Ce que l’on m’a raconté",
           ("Comment l’appelait-on à la maison ?", "Quelle anecdote raconte-t-on dans la famille ?",
            "Avez-vous gardé une photo ou une lettre ?"),
           ("Il est né", "Elle est née", "il est mort", "elle est morte"), "Quel souvenir pourrait nous aider ?"),
    "en": ("A family portrait", "Parents", "Child", "and", "Family memories",
           "Read the names together and look through family photographs. Write down who told each story.",
           "What I remember and who told me",
           ("What name did the family use at home?", "What family story comes to mind?",
            "Has anyone kept a photograph or letter?"),
           ("He was born", "She was born", "he died", "she died"), "What do you remember about this?"),
}
# Avoid presenting a query, internal code or task list as a relative's recollection.
JARGON = re.compile(r"\b(?:GEDCOM|FamilySearch ID|TODO|FIXME|Sosa[- ]?\d+|[IQ]\d{2,}|[a-z]+_\w+)\b|https?://", re.I)


@dataclass
class Reading:
    household: tuple = ()
    portraits: list = field(default_factory=list)
    note: str = ""
    evidence: tuple = ()
    questions: list = field(default_factory=list)
    memory_image: tuple = ()
    full: bool = False
    archival: bool = False


def prose(text, locale):
    if locale in ("cs", "sk"):
        text = re.sub(r"\b([AIKOSUVZaikosuvz]) +(?=\S)", r"\1" + "\u00a0", text)
        text = re.sub(r"(\d\.) +(?=\d)", r"\1" + "\u00a0", text)
    if locale == "fr":
        text = re.sub(r" +(?=[?!:;»])|(?<=«) +", "\u00a0", text)
    return text


def _life(person, entry, locale, date):
    """Use only the dates and places left after event restrictions."""
    if person["sex"] not in ("M", "F"):
        return entry.vital_line
    verbs = _TEXT.get(locale, _TEXT["en"])[8]
    sentences = []
    for i, event in enumerate(("birth", "death")):
        year = person[event + "_year"]
        iso = person[event + "_date"]
        if not (year or iso) or person.get(event + "_precision") in ("approx", "before", "after", "range"):
            return entry.vital_line
        when = date(iso, year, locale)
        place = person[event + "_place"]
        verb = verbs[2*i + (person["sex"] == "F")]
        full = bool(iso and len(iso) == 10)
        prep = {"cs": "" if full else "v roce ", "fr": "le " if full else "en "}.get(locale, "on " if full else "in ")
        if iso and len(iso) == 7:
            return entry.vital_line
        sentences.append(f"{verb} {prep}{when}" + (f" ({place})" if place else ""))
    return (f" {_TEXT.get(locale, _TEXT['en'])[3]} ").join(sentences) + "."


def select_reading(model, people, cfg, clean, date, crops, topics):
    """people contains only named, printable register entries. Never traverse a hidden parent."""
    result = Reading(full=cfg.get("full_research") is True, archival=cfg.get("cover_style") == "archive")
    entries = {e.anchor_id[2:]: e for g in model.register_groups for e in g.entries if e.anchor_id[2:] in people}
    if not entries:
        return result
    text = _TEXT.get(model.locale, _TEXT["en"])
    parents = defaultdict(list)
    for anchor, children in model.registered_children.items():
        if anchor[2:] in entries:
            for child in children:
                if child[2:] in entries:
                    parents[child[2:]].append(anchor[2:])
    opts = cfg.get("family_sheet")
    if not isinstance(opts, dict):
        opts = {}
    paragraphs = opts.get("paragraphs")
    if not isinstance(paragraphs, dict):
        paragraphs = {}

    def copy(value):
        return clean(value.strip()) if isinstance(value, str) else ""
    candidates = []
    for child, pair in parents.items():
        if opts.get("child", child) != child or len(pair) != 2 or child in pair:
            continue
        if entries[child].status not in ("doc", "fam") or any(entries[p].status != "doc" for p in pair):
            continue
        if not any(entries[p].source_refs for p in pair):
            continue
        # Prefer an early generation with a visible upper branch on each side.
        candidates.append((entries[child].kekule or 10**9, -sum(bool(parents.get(p)) for p in pair),
                           entries[child].gen, child))

    def image(ids, requested, exclude=()):
        for source in model.sources:
            if source.source_no in exclude:
                continue
            if requested is not None and requested != source.record_id:
                continue
            if source.record_id in crops:
                path, participants, subjects = crops[source.record_id]
                linked = participants if requested else subjects
                if linked.intersection(ids) and source.title:
                    return path, source.source_no, source.title
        return ()

    focus = []
    if candidates:
        child = min(candidates)[-1]
        pair = sorted(parents[child], key=lambda pid: (entries[pid].kekule, pid))
        focus = [*pair, child]
        result.household = (entries[child], [entries[p] for p in pair])
        for pid in pair:
            older = [entries[p] for p in parents[pid] if entries[p].status == "doc"]
            paragraph = copy(paragraphs.get(pid))
            result.portraits.append((older, paragraph or _life(people[pid], entries[pid], model.locale, date)))
        result.note = copy(opts.get("note"))
        result.evidence = image(focus, opts.get("record"))

    questions = cfg.get("memory_questions")
    for item in questions if isinstance(questions, list) else ():
        if not isinstance(item, dict) or not isinstance(item.get("person"), str):
            continue
        pid = item["person"]
        prompt = copy(item.get("text"))
        if pid in entries and prompt and not JARGON.search(prompt):
            result.questions.append((entries[pid], prompt, ""))
        if len(result.questions) == 3:
            break
    if not result.questions:
        # Keep a short, public topic where it belongs to a printed relative.
        for pid, title in topics:
            if len(model.research_questions) > 3 and (pid not in focus or not title.endswith("?")):
                continue
            if re.search(r"\((?:č|n[o°]?)\.?\s*\d|^(?:Find|Trouver|Ověřit|Verify|Vérifier)\b", title, re.I):
                continue
            if pid in entries and len(title) <= 90 and not JARGON.search(title):
                result.questions.append((entries[pid], title if title.endswith("?") else text[9],
                                         "" if title.endswith("?") else title))
                break
        for pid in dict.fromkeys([*focus, *entries]):
            if len(result.questions) == 3:
                break
            if (entries[pid].status == "doc" or pid in focus) and all(q[0] != entries[pid] for q in result.questions):
                result.questions.append((entries[pid], text[7][len(result.questions)], ""))
    if result.questions:
        excluded = [result.evidence[1]] if result.evidence and not cfg.get("memory_record") else []
        result.memory_image = image([e.anchor_id[2:] for e, _, _ in result.questions],
                                    cfg.get("memory_record"), excluded)
    return result


def _link(entry, years=True):
    label = escape(entry.name)
    if years and entry.tree_years:
        label += f' <small>{escape(entry.tree_years)}</small>'
    return f'<a href="#{escape(entry.anchor_id)}">{label}</a>'


def _figure(evidence, uri):
    if not evidence:
        return ""
    path, no, caption = evidence
    src = uri(path)
    if not src:
        return ""
    return (f'<figure class="reader-evidence"><img src="{escape(src)}" alt=""/>'
            f'<figcaption><a href="#src-{no}">R {no:03d}</a> · {escape(caption)}</figcaption></figure>')


def reading_pages(model, uri):
    """Return pairs of contents title and page markup for the portrait and closing."""
    from .book_register import generation_label

    r = model.reading
    t = _TEXT.get(model.locale, _TEXT["en"])
    sheet = closing = ""
    def paragraph(s):
        return escape(prose(s, model.locale))

    if r.household:
        child, pair = r.household
        title = f" {t[3]} ".join(escape(e.name) for e in pair)
        older = middle = lives = ""
        for e, (ancestors, body) in zip(pair, r.portraits):
            names = " · ".join(_link(a, False) for a in ancestors)
            older += f'<div>{names}' + ('<div class="down">↓</div>' if names else '') + '</div>'
            middle += f'<div>{_link(e)}</div>'
            refs = " ".join(f'<a href="#src-{n}">R {n:03d}</a>' for n, _ in e.source_refs)
            lives += (f'<div class="reader-life"><h3>{_link(e, False)}</h3>'
                      f'<p>{paragraph(body)}</p><small>{refs}</small></div>')
        child_label = t[2]
        if child.status == "fam":
            child_label += " · " + {"cs": "Rodinné vyprávění", "fr": "Récit familial"}.get(model.locale, "Family account")
        generation = ""
        if pair[0].gen and pair[0].gen == pair[1].gen:
            generation = f"{escape(generation_label(pair[0].gen, model.locale))} · "
        relation = {"cs": "Jejich dítě · ", "fr": "Parents de "}.get(model.locale, "Parents of ")
        sheet = (f'<section class="archive-sec reader-page" id="sec-household"><h2 class="sec-h2">{title}</h2>'
                 f'<div class="reader-lead">{generation}{relation}{_link(child, False)}</div>'
                 '<div class="reader-tree">'
                 + (f'<div class="reader-row">{older}</div>' if any(x[0] for x in r.portraits) else "")
                 + f'<div class="reader-row reader-pair">{middle}</div>'
                 '<svg viewBox="0 0 600 45" width="600" height="45">'
                 '<path d="M150 0V12H450V0M300 12V39l-5-5m5 5 5-5" fill="none" stroke="#923825" stroke-width="2"/>'
                 f'</svg><small>{child_label}</small> · {_link(child)}</div>{lives}{_figure(r.evidence, uri)}'
                 + (f'<aside>≈ {paragraph(r.note)}</aside>' if r.note else "") + '</section>')
    if r.questions and not r.full:
        questions = "".join(
            f'<div class="memory-question"><div>{_link(e)}</div><div><h3>{paragraph(prompt)}</h3>'
            + (f'<p>{paragraph(topic)}</p>' if topic else "") + '</div></div>' for e, prompt, topic in r.questions)
        closing = (f'<section class="archive-sec reader-page" id="sec-questions"><h2 class="sec-h2">{paragraph(t[4])}</h2>'
                   f'<div class="reader-lead">{paragraph(t[5])}</div>{_figure(r.memory_image, uri)}{questions}'
                   f'<div class="memory-lines"><small>{paragraph(t[6])}</small>'
                   + '<div class="ruled-line"></div>' * 5 + '</div></section>')
    return (t[0], sheet), (paragraph(t[4]), closing)


READING_CSS = """
.reader-page {font-size:12pt;line-height:1.42;overflow-wrap:anywhere}
.reader-page .sec-h2 {font-size:26pt;line-height:1.13;margin-bottom:3mm}
.reader-page h3 {font-size:16pt;font-weight:400;line-height:1.2;color:#733622;margin:0 0 2mm;bookmark-level:none}
.reader-page p {margin:0}
.reader-lead {font-style:italic;font-size:13pt;color:var(--ink-soft);margin-bottom:6mm}
.reader-page small,.reader-evidence figcaption,.reader-page aside {font:9.5pt/1.35 var(--sans);color:var(--ink-soft)}
.reader-page a,.reader-page h2 {hyphens:none}
.reader-tree {text-align:center;background:var(--paper-deep);border-block:1pt solid var(--gold);padding:5mm 0}
.reader-tree,.reader-life,.reader-evidence,.memory-question,.memory-lines {break-inside:avoid}
.reader-row,.memory-question,.reader-evidence {display:flex;align-items:center}
.reader-row>div {width:50%;padding:0 2mm}
.reader-row {align-items:end;font-size:11pt}
.reader-pair {color:#185346;font-size:15pt;align-items:start}
.reader-pair small,.memory-question small {display:block}
.reader-tree svg {display:block;width:100%;height:auto}
.down {font:18pt var(--sans);color:#185346}
.reader-life {margin-top:5mm}
.reader-life small a,.reader-evidence a {color:var(--accent);margin-right:2mm}
.reader-evidence {margin:6mm 0 0;gap:5mm}
.reader-evidence img {width:65%;max-height:68mm;object-fit:contain}
.reader-evidence figcaption {flex:1}
.reader-page aside {margin-top:5mm;padding:3mm;border-left:2pt solid var(--gold)}
.memory-question {border-top:.65pt solid var(--line);margin-top:6mm;padding-top:5mm;gap:5mm}
.memory-question>div:first-child {width:42mm;color:var(--accent)}
.memory-question>div:last-child {flex:1}
.memory-lines {margin-top:10mm}
.memory-lines .ruled-line {height:9mm}
"""


_ALPHABETS = {
    "cs": "a b c č d e f g h ch i j k l m n o p q r ř s š t u v w x y z ž",
    "sk": "a á ä b c č d ď dz dž e é f g h ch i í j k l ĺ ľ m n ň o ó ô p q r ŕ s š t ť u ú v w x y ý z ž",
}


def index_key(label, locale):
    """Primary letter order, then original spelling. Keep the printed name intact."""
    import unicodedata

    alphabet = _ALPHABETS.get(locale, "a b c d e f g h i j k l m n o p q r s t u v w x y z").split()
    weights = {c: i for i, c in enumerate(alphabet)}
    value = unicodedata.normalize("NFC", label.casefold()).lstrip("([? ").removeprefix("dit ")
    weights_in_name = []
    while value:
        c = value[:2] if value[:2] in weights else value[0]
        if c not in weights:
            c = unicodedata.normalize("NFD", c)[0]
        weights_in_name.append(weights.get(c, ord(c[0]) + 100 if c.isalpha() else -1))
        value = value[len(c):]
    if not weights_in_name or not 0 <= weights_in_name[0] < len(alphabet):
        weights_in_name.insert(0, -1)
    return tuple(weights_in_name), label


def person_index(rows, locale):
    alphabet = _ALPHABETS.get(locale, "a b c d e f g h i j k l m n o p q r s t u v w x y z").split()
    previous = None
    content = []
    for order, anchor in sorted((index_key(label, locale), anchor) for _, label, anchor in rows):
        weights, label = order
        initial = weights[0] if weights else -1
        letter = alphabet[initial].title() if 0 <= initial < len(alphabet) else "#"
        if letter != previous:
            content.append(f'<div class="index-letter">{letter}</div>')
            previous = letter
        content.append(f'<div class="idx-row"><span>{escape(label)}</span><i></i>'
                       f'<b><a class="idx-pg" href="#{escape(anchor)}"></a></b></div>')
    return "".join(content)


def _fan():
    """Decorative half wheel. Its sectors do not encode coverage or identities."""
    import math

    def point(r, angle):
        a = math.radians(angle)
        return f"{400 + r*math.cos(a):.2f},{412 + r*math.sin(a):.2f}"

    def arc(r, start, end):
        return f"M{point(r, start)}A{r},{r} 0 0 1 {point(r, end)}"

    def spoke(r, outer, a):
        return f"M{point(r, a)}L{point(outer, a)}"

    radii = [45, 103, 166, 232, 300, 363]
    lines = [arc(r, 180, 360) for r in [40, *radii, 368, 384]]
    lines.extend(spoke(370, 375 if i % 4 else 381, 180 + i*180/128) for i in range(129))
    lines.extend(spoke(8, 33, 180 + i*180/16) for i in range(17))
    jewels = []
    for level, (r, outer) in enumerate(zip(radii, radii[1:]), 1):
        step = 180 / 2**level
        mid = (r + outer) / 2
        for i in range(2**level):
            a = 180 + step*i
            c = a + step/2
            lines.append(spoke(r, outer, a))
            lines.extend([arc(mid, a+380/mid, c-450/mid), arc(mid, c+450/mid, a+step-380/mid)])
            jewels.append(f"M{point(mid-4,c)}L{point(mid,c-200/mid)}L{point(mid+4,c)}L{point(mid,c+200/mid)}Z")
    return ('<svg class="cover-fan" viewBox="0 0 800 453" width="800" height="453" aria-hidden="true">'
            f'<path d="{"".join(lines)}M10 412H790M10 419H790" stroke="#d7b574" fill="none"/>'
            f'<path d="{"".join(jewels)}" fill="#d7b574"/><circle cx="400" cy="412" r="7" fill="#e1c188"/></svg>')


def fan_cover(model, kicker):
    names = [escape(row[0]) for row in model.lineages_legend]
    lines = "<br>".join(" · ".join(names[i:i+4]) for i in range(0, len(names), 4)) if names else escape(model.subtitle)
    size = 43 if len(model.title) <= 35 else 30 if len(model.title) <= 68 else 21
    return (f'<section class="cover-page"><div class="fan-frame"><div class="cover-foot">{escape(kicker)}</div>'
            f'<h1 class="cover-title" style="font-size:{size}pt">{escape(model.title)}</h1>'
            f'<div class="cover-years">{escape(model.years_span)}</div>{_fan()}'
            f'<div class="fan-names">{lines}</div></div></section>')


FAN_CSS = """
@page cover {background:#193c35}
.cover-page {display:block;background:#193c35;color:#fff4da;padding:11mm;min-height:296mm}
.fan-frame {height:273mm;border:3pt double #bc9e68;text-align:center;padding:20mm 7mm;overflow-wrap:anywhere}
.fan-frame .cover-foot {font-size:10pt;letter-spacing:4pt;color:#edce95}
.fan-frame .cover-title {margin:14mm auto 0;letter-spacing:0;max-width:151mm;hyphens:none}
.fan-frame .cover-years {color:#edd09b;font:16pt var(--serif);letter-spacing:2pt}
.cover-fan {display:block;width:100%;height:auto;margin:12mm auto}
.fan-names {font:italic 13pt/1.7 var(--serif);color:#f8eaca;hyphens:none}
"""
INDEX_CSS = """
#sec-index-persons .idx-cols {column-count:3;column-gap:5mm;font:9.4pt/1.29 var(--serif);column-fill:auto}
.index-letter {font:16pt/1.25 var(--serif);color:#843c28;border-bottom:.65pt solid var(--gold);
  padding-top:2mm;margin-bottom:1.5mm;break-after:avoid}
#sec-index-persons .idx-row {display:flex;align-items:flex-end;gap:1mm;padding:.5mm 0;hyphens:none}
#sec-index-persons .idx-row span {min-width:0;overflow-wrap:anywhere}
#sec-index-persons .idx-row i {flex:1 0 2mm;border-bottom:.5pt dotted var(--gold);margin-bottom:1.2mm}
#sec-index-persons .idx-row b {font:8.5pt/1.35 var(--sans);flex:none}
"""
