"""French mairie (town hall) civil registry request templates & Code du patrimoine access rules."""
from __future__ import annotations

import datetime
from typing import Any, Dict, Optional

from ...core.calendars import gregorian_to_republican, parse_date

_KIND_LABELS_FR = {
    "birth": ("acte de naissance", "la naissance"),
    "baptism": ("acte de naissance / bapteme", "la naissance"),
    "marriage": ("acte de mariage", "le mariage"),
    "death": ("acte de deces", "le deces"),
    "burial": ("acte de deces", "le deces"),
}

_REPUBLICAN_MONTH_NAMES_FR = [
    "", "Vendemiaire", "Brumaire", "Frimaire", "Nivose", "Pluviose", "Ventose",
    "Germinal", "Floreal", "Prairial", "Messidor", "Thermidor", "Fructidor", "Sans-Culottides",
]

_ROMAN_YEARS = [
    "", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV",
]


def legal_access_status(
    kind: str,
    event_year: Optional[int],
    *,
    reference_year: Optional[int] = None,
) -> Dict[str, Any]:
    """Evaluate public communicability under French Code du patrimoine (art. L213-2).

    - Death records (actes de deces): immediately public (0-year delay).
    - Birth & marriage records (actes de naissance / mariage): 75-year delay
      (or 25 years after the person's death, whichever comes first).
    """
    ref_yr = reference_year if reference_year is not None else datetime.date.today().year
    k = (kind or "birth").strip().lower()
    if k in ("death", "burial"):
        return {
            "kind": k,
            "event_year": event_year,
            "public_access": True,
            "years_remaining": 0,
            "legal_basis": "Code du patrimoine, art. L213-2 (actes de deces librement communicables sans delai)",
            "note": "Copie integrale communicable a tout demandeur sans justificatif de filiation.",
        }

    if event_year is None:
        return {
            "kind": k,
            "event_year": None,
            "public_access": False,
            "years_remaining": None,
            "legal_basis": "Code du patrimoine, art. L213-2 (delai de 75 ans pour naissances et mariages)",
            "note": "Annee inconnue : preciser l'annee ou joindre un justificatif de filiation directe.",
        }

    age = ref_yr - event_year
    public = age >= 75
    remaining = max(0, 75 - age)
    if public:
        note = "Acte de plus de 75 ans : copie integrale librement communicable (ou deja verse aux Archives departementales)."
    else:
        note = (
            f"Acte de moins de 75 ans ({remaining} ans restants) : joindre une piece d'identite et un justificatif "
            "de filiation directe (ou demander une derogation / un extrait sans filiation)."
        )
    return {
        "kind": k,
        "event_year": event_year,
        "public_access": public,
        "years_remaining": remaining,
        "legal_basis": "Code du patrimoine, art. L213-2 (delai de 75 ans pour les registres de l'etat civil)",
        "note": note,
    }


def _format_republican_hint(parsed: Dict[str, Any]) -> str:
    iso = parsed.get("iso")
    if not iso or len(iso) != 10:
        return ""
    try:
        y, m, d = [int(x) for x in iso.split("-")]
        rep = gregorian_to_republican(datetime.date(y, m, d))
    except ValueError:
        return ""
    if not rep:
        return ""
    ry, rm, rd = rep
    mon = _REPUBLICAN_MONTH_NAMES_FR[rm] if rm < len(_REPUBLICAN_MONTH_NAMES_FR) else str(rm)
    yr_str = _ROMAN_YEARS[ry] if ry < len(_ROMAN_YEARS) else str(ry)
    return f"{rd} {mon} an {yr_str}"


def generate_mairie_letter(
    *,
    commune: str,
    departement: str = "",
    kind: str = "birth",
    full_name: str,
    date_text: str,
    parents: str = "",
    spouse: str = "",
    requester_name: str = "",
    requester_relation: str = "descendant(e) direct(e)",
    requester_address: str = "",
    requester_email: str = "",
    reference_year: Optional[int] = None,
) -> Dict[str, Any]:
    """Generate a polite French civil registry request letter/email to a mairie."""
    k = (kind or "birth").strip().lower()
    act_label, event_label = _KIND_LABELS_FR.get(k, ("acte d'etat civil", "l'evenement"))
    parsed = parse_date(date_text)
    access = legal_access_status(k, parsed.get("year"), reference_year=reference_year)

    rep_hint = _format_republican_hint(parsed)
    date_display = date_text.strip()
    if parsed.get("orig_calendar") == "republican" and parsed.get("iso"):
        date_display = f"{date_text.strip()} ({parsed['iso']})"
    elif rep_hint and parsed.get("orig_calendar") != "republican":
        date_display = f"{date_text.strip()} ({rep_hint})"

    commune_line = f"{commune} ({departement})" if departement else commune
    subject = f"Demande de copie integrale d'{act_label} - {full_name} ({date_display})"

    lines = [
        f"Objet : {subject}",
        "",
        f"Madame, Monsieur le Maire de {commune_line},",
        "",
        "Dans le cadre de recherches genealogiques familiales, j'ai l'honneur de solliciter "
        f"la delivrance d'une copie integrale (avec mentions marginales) de l'{act_label} concernant :",
        "",
        f"- Nom et prenoms : {full_name}",
        f"- Date de {event_label} : {date_display}",
        f"- Commune : {commune_line}",
    ]
    if parents.strip():
        lines.append(f"- Filiation connue : {parents.strip()}")
    if spouse.strip():
        lines.append(f"- Conjoint(e) : {spouse.strip()}")

    lines.append("")
    if access["public_access"]:
        lines.append(
            f"Cet acte etant librement communicable ({access['legal_basis']}), "
            "je vous serais tres reconnaissant(e) de bien vouloir me le transmettre par courrier electronique "
            "ou par voie postale. Si les registres de cette periode ont deja ete verses aux Archives "
            "departementales, merci par avance de bien vouloir me l'indiquer."
        )
    else:
        lines.append(
            f"En qualite de {requester_relation}, je joins a la presente demande une copie de ma piece d'identite "
            "ainsi que les justificatifs de filiation requis."
        )

    lines.extend([
        "",
        "Je vous remercie vivement par avance pour votre aide et vous prie d'agreer, "
        "Madame, Monsieur le Maire, l'expression de mes salutations distinguees.",
        "",
    ])
    if requester_name.strip():
        lines.append(requester_name.strip())
    if requester_address.strip():
        lines.append(requester_address.strip())
    if requester_email.strip():
        lines.append(requester_email.strip())

    return {
        "subject": subject,
        "body": "\n".join(lines).strip() + "\n",
        "access": access,
        "parsed_date": parsed,
    }
