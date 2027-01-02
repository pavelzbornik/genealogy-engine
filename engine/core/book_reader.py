"""Reader orientation and section-linked terminology for genealogy books."""
from __future__ import annotations

import json
import re
from html import escape
from pathlib import Path

from .book_model import _fold, strings_for


_MATCH = {
    "cs": {"register": r"matri(?:k|c)\w*", "baptism": r"kř(?:est|t[uyemů]\w*)", "census": "sčítání",
           "rural": r"chalupní[kc]\w*", "miller": r"mlyná[řr]\w*"},
    "fr": {"register": r"registres? paroissia(?:l|ux)", "baptism": "baptêmes?", "census": "recensements?",
           "rural": "laboureurs?", "miller": "meuniers?"},
    "en": {"register": "parish registers?", "baptism": "baptisms?", "census": "census", "rural": "cottagers?", "miller": "millers?"},
}


# The diagram uses positions, never people pulled from the private generations.
_COPY = {
    "cs": {
        "titles": ("Jak číst tuto knihu", "Rodopisný slovníček"),
        "up": ("Kekulého číslování", "Začněte u čísla 1. Číslo otce získáte zdvojnásobením čísla dítěte. Pro matku přičtěte ještě jedničku.",
               "Výchozí osoba", "Otec", "Matka", "Dědeček", "Babička",
               "Sledujte levou polovinu stromu. Otec má číslo 2, jeho rodiče čísla 4 a 5. Stejným způsobem najdete rodiče kohokoli ve vývodu."),
        "down": ("Číslování d’Aboville", "Písmeno označuje oddíl rozrodu. A1 a A2 jsou první dvě výchozí osoby v oddílu A. Číslo za tečkou udává pořadí dítěte v přehledu.",
                 "Výchozí osoba", "První dítě", "Druhé dítě", "První dítě", "Druhé dítě",
                 "A1.2 je druhé uvedené dítě osoby A1. Jeho první uvedené dítě má číslo A1.2.1."),
        "key": "Značky v zápisech", "marks": ("Narození", "Úmrtí", "Sňatek", "Nejistý údaj", "Pramen v soupisu", "Odkaz do archivu"),
        "note": "Jména žijících osob v přehledech vynecháváme. Mezery v číslování proto nemusí znamenat chybějící výzkum.",
        "example": "Příklad · tři generace", "page": "str.", "read": "Zkuste si to",
    },
    "fr": {
        "titles": ("Comment lire ce livre", "Glossaire généalogique"),
        "up": ("Numérotation Sosa-Stradonitz", "Partez du numéro 1. Doublez le numéro d’une personne pour trouver celui de son père. Ajoutez encore un pour trouver celui de sa mère.",
               "Point de départ", "Père", "Mère", "Grand-père", "Grand-mère",
               "Suivez la branche de gauche. Le père porte le numéro 2, ses parents les numéros 4 et 5. La même règle vaut à chaque génération."),
        "down": ("Numérotation d’Aboville", "La lettre désigne une section. A1 et A2 sont les deux premiers points de départ de la section A. Après chaque point vient le rang de l’enfant dans la liste.",
                 "Point de départ", "Premier enfant", "Deuxième enfant", "Premier enfant", "Deuxième enfant",
                 "A1.2 est le deuxième enfant cité de A1. Son premier enfant cité porte le numéro A1.2.1."),
        "key": "Signes et renvois", "marks": ("Naissance", "Décès", "Mariage", "Donnée incertaine", "Source du répertoire", "Lien vers les archives"),
        "note": "Les noms des personnes en vie sont omis des tableaux. Un saut dans la numérotation peut donc être volontaire.",
        "example": "Exemple · trois générations", "page": "p.", "read": "À vous de suivre la branche",
    },
    "en": {
        "titles": ("How to read this book", "Genealogy glossary"),
        "up": ("Ahnentafel numbering", "Start with number 1. Double a person’s number to find their father. Add one more to find their mother.",
               "Starting person", "Father", "Mother", "Grandfather", "Grandmother",
               "Follow the left branch. The father is number 2 and his parents are 4 and 5. The same rule works for every generation."),
        "down": ("D’Aboville numbering", "The letter identifies a section. A1 and A2 start separate trees in section A. Each number after a dot gives the child’s position in the list.",
                 "Starting person", "First child", "Second child", "First child", "Second child",
                 "A1.2 is the second listed child of A1. Their first listed child is A1.2.1."),
        "key": "Symbols and references", "marks": ("Birth", "Death", "Marriage", "Uncertain detail", "Source number", "Archive link"),
        "note": "Names of living people are omitted from the tables. Gaps in the numbering can therefore be intentional.",
        "example": "Example · three generations", "page": "p.", "read": "Follow a branch",
    },
}


def _tree(copy, up, prefix):
    title, intro, root, left, right, first, second, example = copy["up" if up else "down"]
    numbers = [f"{prefix} {i}" for i in range(1, 8)] if up else ["A1", "A1.1", "A1.2", "A1.1.1", "A1.1.2", "A1.2.1", "A1.2.2"]
    labels = [root, left, right, first, second, first, second]

    def node(i):
        focus = i in ((0, 1, 3, 4) if up else (0, 2, 5))
        return f'<div class="read-node{" trace" if focus else ""}"><b>{numbers[i]}</b>{labels[i]}</div>'

    def pair(i):
        return f'<div class="read-pair">{node(i)}{node(i + 1)}</div>'

    return (
        f'<div class="read-intro"><strong>{title}</strong> · {intro}</div>'
        f'<div class="read-tree"><div class="kicker">{copy["example"]}</div>{node(0)}{pair(1)}'
        f'<div class="read-leaves">{pair(3)}{pair(5)}</div></div>'
        f'<div class="read-example"><b>{copy["read"]}</b>{example}</div>'
    )


def reader_pages(model, mobile, trees=False):
    lang = model.locale if model.locale in _COPY else "en"
    copy, t = _COPY[lang], strings_for(lang)
    title, glossary = copy["titles"]
    catalog = json.loads((Path(__file__).parents[1] / "ontology/glossary.json").read_text(encoding="utf-8"))
    terms = {}
    groups = model.register_groups
    ancestor = next((g for g in groups if g.kind in ("ancestors", "lineage")), None)
    descendants = next((g for g in groups if g.kind in ("descendants", "unlinked")), None)
    register = ancestor or descendants
    entries = [e for g in groups for e in g.entries]

    def include(target, *keys):
        for key in keys:
            label, definition = catalog[key][lang]
            terms[label] = (definition, target)

    if ancestor:
        include(ancestor.group_id, "ancestor", "number", "pedigree")
        if any(e.implex_note for e in ancestor.entries):
            include(ancestor.group_id, "collapse")
    if descendants:
        include(descendants.group_id, "desc", "aboville", "descendants")
    if register:
        include(register.group_id, "generation")
    for group in groups:
        if group.kind != "ancestors" and any(e.is_direct for e in group.entries):
            include(group.group_id, "direct")
            break
    if model.fan_wedges:
        include("sec-fan", "fan")
    if model.chapters:
        include(model.chapters[0].chapter_id, "branch")
    if model.opening_surname and model.opening_surname.regions:
        include("sec-surname", "surname")
    else:
        for ch in model.chapters:
            if ch.surname_profile and ch.surname_profile.regions:
                include(ch.chapter_id, "surname")
                break
    if model.sources:
        include("sec-sources", "source")
        if any(s.url for s in model.sources):
            include("sec-sources", "archive")
    if model.research_questions and (mobile or model.reading.full or model.reading.questions):
        include("sec-questions", "question")
    if model.person_index:
        include("sec-index-persons", "index")
    if model.place_index:
        include("sec-index-places", "places")

    # Match only material selected for this edition, before adding explanatory text.
    passages = [(ch.chapter_id, " ".join(p for sb in ch.stories for _, p in sb.paragraphs))
                for ch in model.chapters]
    passages.extend((g.group_id, " ".join(e.details for e in g.entries)) for g in groups)
    if model.sources:
        passages.append(("sec-sources", " ".join(s.title for s in model.sources)))
    for key, expression in _MATCH[lang].items():
        pattern = re.compile(r"\b(?:" + expression + r")\b", re.I)
        for anchor, text in passages:
            if pattern.search(text):
                include(anchor, key)
                break
    for label, definition in model.glossary.items():
        pattern = re.compile(r"(?<!\w)" + re.escape(label) + r"(?!\w)", re.I)
        for anchor, text in passages:
            if pattern.search(text):
                terms[label] = (definition, anchor)
                break

    def link(anchor, text):
        return f'<a class="read-link" href="#{escape(anchor)}">{escape(text)} {copy["page"]} </a>'

    tree = _tree(copy, bool(ancestor), t["ancestor_prefix"]) if register else ""
    if ancestor and ancestor.kind == "lineage" and any(not e.kekule for e in ancestor.entries):
        tree += f'<p class="read-note">{t["relatives"]}</p>'
    marks = []
    for key, label in zip(("born", "died", "married"), copy["marks"]):
        if any(t[key] + " " in (e.details if key == "married" else e.vital_line) for e in entries):
            marks.append((t[key], label))
    if any(row.earliest_year.startswith("~") for row in model.horizon_rows):
        marks.append(("~", {"cs": "Přibližný rok", "fr": "Année approximative", "en": "Approximate year"}[lang]))
    if any("(?)" in e.name for e in entries):
        marks.append(("(?)", copy["marks"][3]))
    if model.sources:
        marks.append(("R 001", copy["marks"][4]))
        if any(s.url for s in model.sources):
            marks.append(("↗", copy["marks"][5]))
    symbols = "".join(f'<div><b>{mark}</b>{label}</div>' for mark, label in marks)
    key_html = f'<div class="read-key"><strong>{copy["key"]}</strong><div>{symbols}</div></div>' if marks else ""
    links = []
    if register:
        links.append(link(register.group_id, catalog["pedigree" if ancestor else "descendants"][lang][0]))
    elif model.chapters:
        links.append(link(model.chapters[0].chapter_id, model.chapters[0].title))
    if model.sources:
        links.append(link("sec-sources", t["sources_heading"]))
    if terms:
        links.append(link("sec-glossary", glossary))
    if model.sources and any(e.source_refs for e in entries):
        note = {
            "cs": "Malé číslo u jména odkazuje na pramen. Například číslici 1 hledejte v soupisu pod označením R 001.",
            "fr": "Le petit chiffre près d’un nom renvoie à une source. Pour le chiffre 1, cherchez R 001 dans le répertoire.",
            "en": "The small number beside a name points to a source. For number 1, look up R 001 in the register.",
        }[lang]
        if trees:
            note = {
                "cs": "Číslo osoby najdete v přehledu pramenů podle osob. Číslo pramene 1 označuje R 001.",
                "fr": "Cherchez le numéro de la personne dans les actes par personne. L’acte 1 correspond à R 001.",
                "en": "Look up the person’s number in Sources by person. Source 1 means R 001.",
            }[lang]
            note = f'<a href="#tree-sources">{note}</a>'
        key_html += f'<div class="read-source"><span><a href="#src-1"><sup>1</sup> → R 001</a></span>{note}</div>'
    guide = (
        f'<section class="overview-sec reader" id="sec-guide"><h2 class="sec-h2">{title}</h2>'
        f'{tree}{key_html}<p class="read-note">{copy["note"]}</p><div class="read-nav">{"".join(links)}</div></section>'
    )
    items = []
    for label in sorted(terms, key=_fold):
        definition, target = terms[label]
        items.append(f'<div class="read-term"><dt>{escape(label)}{link(target, "")}</dt><dd>{escape(definition)}</dd></div>')
    density = " compact-terms" if len(items) >= 17 and not mobile else ""
    glossary_html = (
        f'<section class="archive-sec reader" id="sec-glossary"><h2 class="sec-h2">{glossary}</h2>'
        f'<dl class="read-terms{density}">{"".join(items)}</dl></section>'
    ) if items else ""
    return title, guide, glossary, glossary_html, _css(mobile)


def _css(mobile):
    return """
  .reader { hyphens: none; }
  .reader .sec-h2 { font-size: 23pt; padding-bottom: 3mm; border-bottom: 1pt solid var(--ink); }
  .read-intro { font-size: 12pt; margin: 6mm 0; }
  .read-intro strong, .read-example b { color: var(--accent); }
  .read-tree { text-align: center; break-inside: avoid; margin: 7mm 0; }
  .read-tree .kicker { color: var(--ink-soft); }
  .read-node { font: 9pt/1.35 var(--sans); position: relative; }
  .read-node b { display: block; font: 16pt var(--serif); color: var(--ink-soft); }
  .read-node.trace b { color: var(--accent); font-weight: bold; }
  .read-pair, .read-leaves { display: flex; }
  .read-pair { position: relative; padding-top: 9mm; }
  .read-pair > *, .read-leaves > * { width: 50%; }
  .read-pair::before, .read-pair::after, .read-pair .read-node::before {
    content: ""; position: absolute; border-left: 0.8pt solid var(--gold); height: 3mm; left: 50%; top: 1.5mm;
  }
  .read-pair::after { left: 25%; width: 50%; top: 4.5mm; border-left: none; border-top: 0.8pt solid var(--gold); }
  .read-pair .read-node::before { top: -4.5mm; }
  .read-example { border-left: 2pt solid var(--gold); padding-left: 5mm; font-size: 11pt; break-inside: avoid; }
  .read-example b { display: block; font-style: italic; }
  .read-key { margin-top: 9mm; break-inside: avoid; }
  .read-key strong { font-size: 13pt; font-weight: normal; }
  .read-key > div { display: grid; grid-template-columns: 1fr 1fr; column-gap: 7mm; margin-top: 2mm; }
  .read-key > div > div { border-top: 0.5pt solid var(--line); padding: 2mm 0; font: 9pt var(--sans); }
  .read-key b { display: inline-block; width: 17mm; color: var(--accent); font-size: 11pt; }
  .read-source { display: flex; align-items: center; margin: 6mm 0; break-inside: avoid; }
  .read-source span { min-width: 29mm; }
  .read-source a { font: bold 12pt var(--serif); color: var(--accent); }
  .read-note { color: var(--ink-soft); font-style: italic; margin: 5mm 0; }
  .read-link { color: var(--accent); font: bold 8pt var(--sans); }
  .read-link::after { content: target-counter(attr(href url), page); }
  .read-nav { border-top: 0.6pt solid var(--gold); padding-top: 3mm; break-inside: avoid; }
  .read-nav a { display: inline-block; margin-right: 5mm; }
  .read-terms { column-count: 2; column-gap: 10mm; margin-top: 5mm; }
  .read-term { break-inside: avoid; padding: 2.5mm 0; border-top: 0.5pt solid var(--line); }
  .compact-terms .read-term { padding: 1.7mm 0; }
  .compact-terms .read-term dd { font-size: 10pt; line-height: 1.35; }
  .read-term dt { font: bold 11pt var(--serif); }
  .read-term a { float: right; margin: 1mm 0 0 2mm; }
  .read-term dd { font-size: 10.5pt; line-height: 1.42; margin: 1mm 0 0; }
""" + ("""
  .read-terms { column-count: 1; }
  .reader .sec-h2 { font-size: 17pt; padding-bottom: 1mm; }
  .read-tree, .read-note, .read-intro, .read-source { margin: 3mm 0; }
  .read-key { margin-top: 3mm; }
  .read-key strong { font-size: 11pt; }
  .read-key > div { column-gap: 2mm; }
  .read-key > div > div { padding: 1mm 0; font-size: 8pt; }
  .read-key b { width: 11mm; font-size: 9pt; }
  .read-node { font-size: 7.5pt; hyphens: auto; overflow-wrap: anywhere; }
  .read-node b { font-size: 10pt; }
  .read-note, .read-source, .read-intro, .read-example { font-size: 9.5pt; line-height: 1.35; }
  .read-nav { padding-top: 1mm; }
  .read-nav a { font-size: 7.5pt; }
  .read-source { display: block; }
  .read-source a { margin-right: 2mm; font-size: 9pt; }
""" if mobile else "")
