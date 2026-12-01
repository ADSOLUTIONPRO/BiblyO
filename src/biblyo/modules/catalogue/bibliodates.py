# SPDX-License-Identifier: EUPL-1.2
"""Dates bibliographiques (lot L10-A) : règles pures, sans base ni réseau.

Une date porte sur **une seule** entité : l'œuvre (première publication), l'édition ou son tirage (publication,
édition, réédition, impression, tirage, copyright, dépôt légal) ou l'exemplaire (acquisition, entrée dans les
collections, don). Une date « autre » porte un libellé choisi et se rattache à l'entité où elle est saisie.

Une date se donne avec sa **précision** (jour, mois, trimestre, année, décennie, siècle, période, ou texte libre
conservé tel quel), un **qualificatif** (« vers », « avant », « après ») et sa source. Elle est rangée par ses bornes
(`start`, `end`), toujours au format ISO `AAAA-MM-JJ`, et affichée par `display`.

La date de copyright et la date de dépôt légal ne remplacent **jamais** la date de publication ; pour le dépôt légal,
la mention imprimée sur l'ouvrage se distingue d'un dépôt vérifié (`legal_deposit_basis`).
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass

from biblyo.core.i18n import _

MIN_YEAR = 1000
MAX_YEAR = 2200

#: Types de date : code → (libellé, entité concernée). `any` : rattachée à l'entité où elle est saisie.
KINDS: dict[str, tuple[str, str]] = {
    "first_publication": (_("Première publication"), "work"),
    "publication": (_("Publication"), "edition"),
    "edition": (_("Édition"), "edition"),
    "reissue": (_("Réédition"), "edition"),
    "printing": (_("Impression"), "edition"),
    "print_run": (_("Tirage"), "edition"),
    "copyright": (_("Copyright"), "edition"),
    "legal_deposit": (_("Dépôt légal"), "edition"),
    "acquisition": (_("Acquisition"), "copy"),
    "accession": (_("Entrée dans les collections"), "copy"),
    "donation": (_("Don"), "copy"),
    "other": (_("Autre date"), "any"),
}
SCOPES: dict[str, str] = {"work": _("Œuvre"), "edition": _("Édition"), "copy": _("Exemplaire")}
#: Ordre d'affichage des groupes de la chronologie.
GROUP_ORDER = tuple(KINDS)

PRECISIONS: dict[str, str] = {
    "day": _("Date exacte"),
    "month": _("Mois et année"),
    "quarter": _("Trimestre"),
    "year": _("Année seule"),
    "decade": _("Décennie"),
    "century": _("Siècle"),
    "period": _("Période (de… à…)"),
    "text": _("Texte libre, conservé tel quel"),
}
QUALIFIERS: dict[str, str] = {"exact": "", "circa": _("vers"), "before": _("avant"), "after": _("après")}
LEGAL_DEPOSIT_BASES: dict[str, str] = {
    "printed": _("Mention imprimée sur l’ouvrage"),
    "verified": _("Dépôt vérifié (BnF ou registre)"),
}
ORIGINS: dict[str, str] = {
    "manual": _("Saisie"),
    "legacy": _("Champ d’origine de la notice"),
    "import": _("Import"),
    "bnf": _("BnF"),
    "sudoc": _("Sudoc"),
    "enrichment": _("Enrichissement"),
}
#: Une date est « incertaine » (comptée à demi dans la complétude) si elle est approximative ou non structurée.
UNCERTAIN_PRECISIONS = frozenset({"decade", "century", "text"})

MONTHS = (
    _("janvier"),
    _("février"),
    _("mars"),
    _("avril"),
    _("mai"),
    _("juin"),
    _("juillet"),
    _("août"),
    _("septembre"),
    _("octobre"),
    _("novembre"),
    _("décembre"),
)
QUARTERS = (_("1er trimestre"), _("2e trimestre"), _("3e trimestre"), _("4e trimestre"))
MAX_TEXT = 120
MAX_SOURCE = 300


class InvalidDate(ValueError):
    """Date refusée : le message est affichable tel quel."""


@dataclass(frozen=True)
class DateValue:
    """Une date analysée, prête à être enregistrée."""

    precision: str
    start: str | None  # AAAA-MM-JJ, borne basse
    end: str | None  # AAAA-MM-JJ, borne haute
    qualifier: str
    display: str

    @property
    def year(self) -> int | None:
        return int(self.start[:4]) if self.start else None

    @property
    def is_uncertain(self) -> bool:
        return self.qualifier != "exact" or self.precision in UNCERTAIN_PRECISIONS


def scope_of(kind: str) -> str:
    return KINDS[kind][1]


def kinds_for(scope: str) -> dict[str, str]:
    """Types proposés pour une entité : les siens, et « autre date »."""
    return {code: label for code, (label, where) in KINDS.items() if where in (scope, "any")}


def label_of(kind: str, custom: str | None = None) -> str:
    if kind == "other" and custom:
        return custom
    return str(KINDS.get(kind, (kind, ""))[0])


def _year(text: str, name: str) -> int:
    value = text.strip()
    if not value.isdigit():
        raise InvalidDate(_("Indiquez {champ} en chiffres.").format(champ=name))
    year = int(value)
    if not MIN_YEAR <= year <= MAX_YEAR:
        raise InvalidDate(_("L’année doit être comprise entre {a} et {b}.").format(a=MIN_YEAR, b=MAX_YEAR))
    return year


def _month(text: str) -> int:
    value = text.strip()
    if not value.isdigit() or not 1 <= int(value) <= 12:
        raise InvalidDate(_("Choisissez un mois."))
    return int(value)


def _iso(year: int, month: int = 1, day: int = 1) -> str:
    return f"{year:04d}-{month:02d}-{day:02d}"


def _last_day(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _qualified(qualifier: str, text: str) -> str:
    word = QUALIFIERS.get(qualifier, "")
    return f"{word} {text}" if word else text


def build(
    precision: str,
    *,
    year: str = "",
    month: str = "",
    day: str = "",
    quarter: str = "",
    end_year: str = "",
    text: str = "",
    qualifier: str = "exact",
) -> DateValue:
    """Analyse une saisie structurée. Rien n'est complété en silence : un mois sans année est refusé."""
    if precision not in PRECISIONS:
        raise InvalidDate(_("Choisissez la précision de la date."))
    if qualifier not in QUALIFIERS:
        raise InvalidDate(_("Ce qualificatif n’existe pas."))
    if precision == "text":
        value = " ".join(text.split())
        if not value:
            raise InvalidDate(_("Indiquez la date telle qu’elle est écrite."))
        if len(value) > MAX_TEXT:
            raise InvalidDate(_("Ce texte est trop long."))
        found = re.search(r"\b(1[0-9]{3}|2[01][0-9]{2})\b", value)  # une année lisible, pour le classement seulement
        start = _iso(int(found.group(1))) if found else None
        return DateValue("text", start, _iso(int(found.group(1)), 12, 31) if found else None, qualifier, value)
    first = _year(year, _("l’année"))
    if precision == "year":
        display = str(first)
        return DateValue(precision, _iso(first), _iso(first, 12, 31), qualifier, _qualified(qualifier, display))
    if precision == "decade":
        base = first - first % 10
        display = _("années {decennie}").format(decennie=base)
        return DateValue(precision, _iso(base), _iso(base + 9, 12, 31), qualifier, _qualified(qualifier, display))
    if precision == "century":
        base = first - first % 100
        century = base // 100 + 1
        display = _("{siecle}e siècle").format(siecle=century)
        return DateValue(
            precision,
            _iso(base + 1 if base else 1),
            _iso(base + 100, 12, 31),
            qualifier,
            _qualified(qualifier, display),
        )
    if precision == "quarter":
        if quarter.strip() not in ("1", "2", "3", "4"):
            raise InvalidDate(_("Choisissez le trimestre."))
        number = int(quarter)
        first_month, last_month = 3 * number - 2, 3 * number
        display = f"{QUARTERS[number - 1]} {first}"
        return DateValue(
            precision,
            _iso(first, first_month),
            _iso(first, last_month, _last_day(first, last_month)),
            qualifier,
            _qualified(qualifier, display),
        )
    if precision == "period":
        last = _year(end_year, _("l’année de fin"))
        if last < first:
            raise InvalidDate(_("La fin de la période précède son début."))
        display = _("{debut}-{fin}").format(debut=first, fin=last)
        return DateValue(precision, _iso(first), _iso(last, 12, 31), qualifier, _qualified(qualifier, display))
    number = _month(month)
    if precision == "month":
        display = f"{MONTHS[number - 1]} {first}"
        return DateValue(
            precision,
            _iso(first, number),
            _iso(first, number, _last_day(first, number)),
            qualifier,
            _qualified(qualifier, display),
        )
    value = day.strip()
    if not value.isdigit() or not 1 <= int(value) <= _last_day(first, number):
        raise InvalidDate(_("Ce jour n’existe pas dans ce mois."))
    when = int(value)
    display = f"{'1er' if when == 1 else when} {MONTHS[number - 1]} {first}"
    return DateValue(
        "day", _iso(first, number, when), _iso(first, number, when), qualifier, _qualified(qualifier, display)
    )


_ISO_DAY = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_ISO_MONTH = re.compile(r"^(\d{4})-(\d{2})$")
_FR_DAY = re.compile(r"^(\d{1,2})[/.](\d{1,2})[/.](\d{4})$")
_FR_MONTH = re.compile(r"^(\d{1,2})[/.](\d{4})$")
_YEAR = re.compile(r"^(\d{4})$")


def from_legacy(year: int | None, text: str | None) -> DateValue | None:
    """Les anciens champs « Année » et « Date de publication » d'une édition, lus sans rien inventer.

    Une date lisible (AAAA-MM-JJ, JJ/MM/AAAA, AAAA-MM, MM/AAAA, AAAA) devient structurée ; sinon elle est gardée en
    texte libre, telle quelle, et l'année seule sert au classement.
    """
    raw = " ".join((text or "").split())
    attempts: list[tuple[str, dict[str, str]]] = []
    if (m := _ISO_DAY.match(raw)) or (m := _FR_DAY.match(raw)):
        y, mo, d = (m.group(1), m.group(2), m.group(3)) if _ISO_DAY.match(raw) else (m.group(3), m.group(2), m.group(1))
        attempts.append(("day", {"year": y, "month": mo, "day": d}))
    elif (m := _ISO_MONTH.match(raw)) or (m := _FR_MONTH.match(raw)):
        y, mo = (m.group(1), m.group(2)) if _ISO_MONTH.match(raw) else (m.group(2), m.group(1))
        attempts.append(("month", {"year": y, "month": mo}))
    elif m := _YEAR.match(raw):
        attempts.append(("year", {"year": m.group(1)}))
    for precision, parts in attempts:
        try:
            return build(precision, **parts)
        except InvalidDate:
            break
    if raw:
        value = build("text", text=raw)
        if value.start is None and year:
            return DateValue("text", _iso(year), _iso(year, 12, 31), "exact", raw)
        return value
    if year:
        return build("year", year=str(year))
    return None


def to_legacy(value: DateValue) -> tuple[int | None, str | None]:
    """Ce que les anciens champs d'une édition gardent d'une date de publication : l'année, et le texte affiché
    quand il dit plus que l'année. Les deux interfaces montrent ainsi toujours la même chose."""
    year = value.year if value.precision != "text" or value.start else None
    if value.precision == "year" and value.qualifier == "exact":
        return year, None
    return year, value.display


def acquisition_from_legacy(text: str | None) -> DateValue | None:
    """`copies.acquired_on` : une date calendaire quand elle est connue (AAAA-MM-JJ), sinon gardée en texte."""
    raw = (text or "").strip()
    if not raw:
        return None
    return from_legacy(None, raw)


def acquisition_to_legacy(value: DateValue) -> str | None:
    """`copies.acquired_on` garde une date ISO aussi précise que la saisie (« 2026 », « 2026-03 », « 2026-03-14 ») :
    seules s'y reportent ces trois précisions, sans qualificatif. Une date approximative reste dans la chronologie."""
    if value.qualifier != "exact" or not value.start:
        return None
    return {"day": value.start, "month": value.start[:7], "year": value.start[:4]}.get(value.precision)


def parts_of(value: DateValue) -> dict[str, str]:
    """Les champs du formulaire qui redonnent cette date, pour la corriger."""
    out = {
        "precision": value.precision,
        "qualificatif": value.qualifier,
        "annee": "",
        "mois": "",
        "jour": "",
        "trimestre": "",
        "annee_fin": "",
        "texte": "",
    }
    if value.precision == "text":
        out["texte"] = value.display
        return out
    if value.start:
        out["annee"] = value.start[:4]
        if value.precision in ("month", "day"):
            out["mois"] = str(int(value.start[5:7]))
        if value.precision == "day":
            out["jour"] = str(int(value.start[8:10]))
        if value.precision == "quarter":
            out["trimestre"] = str((int(value.start[5:7]) + 2) // 3)
        if value.precision == "century":
            out["annee"] = str(int(value.start[:4]) - 1)
    if value.precision == "period" and value.end:
        out["annee_fin"] = value.end[:4]
    return out
