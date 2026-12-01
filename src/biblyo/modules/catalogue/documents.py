# SPDX-License-Identifier: EUPL-1.2
"""Profils documentaires et identifiants bibliographiques (lot L10-B) : règles pures, sans base ni réseau.

Un **type de document** (Livre, Bande dessinée, Revue…) a un **profil** qui dit ce qui s'applique à ses notices :
l'ISBN pour un livre, l'ISSN et le numéro pour un périodique, la référence bibliographique pour un livre ancien,
l'ISMN pour une partition. Le profil ne rend rien obligatoire : il oriente les formulaires, l'assistant et la
complétude.

Trois choses ne se confondent jamais : le **code-barres interne** d'un exemplaire (CSN…), son **numéro d'inventaire**
et un **identifiant bibliographique** (ISBN, ISSN, EAN…), qui décrit une édition et se partage entre exemplaires.

Un identifiant absent a un **état** explicite et distinct : non renseigné (par défaut), recherche à effectuer, aucun
identifiant attribué (vérifié : il n'en existe pas), sans objet pour ce document. Rien n'est jamais inventé ni
complété : une clé de contrôle fausse est refusée, pas corrigée.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from biblyo.core.i18n import _
from biblyo.core.isbn import _check_digit_13, clean, is_valid_isbn10, is_valid_isbn13, parse_isbn

# --- Profils ----------------------------------------------------------------------------------------------------------
PROFILES: dict[str, str] = {
    "book": _("Livre imprimé (ISBN)"),
    "periodical": _("Périodique : magazine, revue, journal (ISSN, numéro)"),
    "rare_book": _("Livre ancien (sans ISBN)"),
    "score": _("Partition (ISMN)"),
    "other": _("Autre support"),
}
DEFAULT_PROFILE = "book"

# --- Identifiants -----------------------------------------------------------------------------------------------------
#: Schéma enregistré → libellé. `isbn13` et `isbn10` forment la famille « isbn ».
SCHEMES: dict[str, str] = {
    "isbn13": _("ISBN-13"),
    "isbn10": _("ISBN-10"),
    "issn": _("ISSN"),
    "ean": _("EAN-13"),
    "ismn": _("ISMN"),
    "ark_bnf": _("ARK BnF"),
    "ppn_sudoc": _("PPN Sudoc"),
    "legal_deposit": _("Dépôt légal (référence)"),
    "bib_reference": _("Référence bibliographique"),
    "other": _("Autre identifiant"),
}
#: Familles d'identifiants : ce qui a un état d'absence. ISBN-10 et ISBN-13 sont le même identifiant.
FAMILIES: dict[str, str] = {
    "isbn": _("ISBN"),
    "issn": _("ISSN"),
    "ean": _("EAN-13"),
    "ismn": _("ISMN"),
    "ark_bnf": _("ARK BnF"),
    "ppn_sudoc": _("PPN Sudoc"),
    "legal_deposit": _("Dépôt légal"),
    "bib_reference": _("Référence bibliographique"),
}
FAMILY_OF: dict[str, str] = {"isbn13": "isbn", "isbn10": "isbn", "other": "other"} | {
    scheme: scheme for scheme in SCHEMES if scheme not in ("isbn13", "isbn10", "other")
}
#: Schémas qu'on saisit (l'ISBN-10 se déduit de l'ISBN-13 et inversement).
INPUT_SCHEMES: dict[str, str] = {
    "isbn": _("ISBN (10 ou 13 chiffres)"),
    "issn": SCHEMES["issn"],
    "ean": SCHEMES["ean"],
    "ismn": SCHEMES["ismn"],
    "ark_bnf": SCHEMES["ark_bnf"],
    "ppn_sudoc": SCHEMES["ppn_sudoc"],
    "legal_deposit": SCHEMES["legal_deposit"],
    "bib_reference": SCHEMES["bib_reference"],
    "other": SCHEMES["other"],
}
STATUSES: dict[str, str] = {
    "unknown": _("Non renseigné"),
    "to_search": _("Recherche à effectuer"),
    "none_assigned": _("Aucun identifiant attribué"),
    "not_applicable": _("Sans objet pour ce document"),
}
IDENTIFIER_ORIGINS: dict[str, str] = {
    "manual": _("Saisie"),
    "import": _("Import"),
    "bnf": _("BnF"),
    "sudoc": _("Sudoc"),
    "enrichment": _("Enrichissement"),
}

#: Familles pertinentes pour chaque profil, dans l'ordre d'affichage. La première est l'identifiant « principal ».
RELEVANT: dict[str, tuple[str, ...]] = {
    "book": ("isbn", "ean", "ark_bnf", "ppn_sudoc", "legal_deposit"),
    "periodical": ("issn", "ean", "ark_bnf", "ppn_sudoc", "legal_deposit"),
    "rare_book": ("bib_reference", "ark_bnf", "ppn_sudoc", "legal_deposit"),
    "score": ("ismn", "ean", "ark_bnf", "ppn_sudoc", "legal_deposit"),
    "other": ("ean", "ark_bnf", "ppn_sudoc", "legal_deposit"),
}
#: Ce qui compte dans la complétude : l'identifiant principal, ou l'un de ces identifiants (livre ancien).
EXPECTED: dict[str, tuple[str, ...]] = {
    "book": ("isbn",),
    "periodical": ("issn",),
    "rare_book": ("bib_reference", "ark_bnf", "ppn_sudoc"),
    "score": ("ismn",),
    "other": (),
}
#: Sans objet par défaut : l'ISBN d'un périodique ou d'un livre ancien n'est pas « manquant ».
IMPLICIT_NOT_APPLICABLE: dict[str, frozenset[str]] = {
    "book": frozenset({"issn", "ismn", "bib_reference"}),
    "periodical": frozenset({"isbn", "ismn", "bib_reference"}),
    "rare_book": frozenset({"isbn", "issn", "ean", "ismn"}),
    "score": frozenset({"isbn", "issn", "bib_reference"}),
    "other": frozenset({"isbn", "issn", "ismn", "bib_reference"}),
}

MAX_VALUE = 200
_ARK = re.compile(r"^ark:/12148/[a-z0-9]+$")
_PPN = re.compile(r"^\d{8}[\dX]$")


class InvalidIdentifier(ValueError):
    """Identifiant refusé : le message est affichable tel quel."""


@dataclass(frozen=True)
class Parsed:
    """Un identifiant validé : un ou deux enregistrements (l'ISBN donne ses deux formes)."""

    family: str
    values: tuple[tuple[str, str], ...]  # (schéma, valeur normalisée)

    @property
    def display(self) -> str:
        return self.values[0][1]


def profile_label(profile: str) -> str:
    return str(PROFILES.get(profile, profile))


def issn_check(digits: str) -> str:
    total = sum((8 - i) * int(c) for i, c in enumerate(digits[:7]))
    remainder = (11 - total % 11) % 11
    return "X" if remainder == 10 else str(remainder)


def is_valid_issn(value: str) -> bool:
    return bool(re.fullmatch(r"\d{7}[\dX]", value)) and issn_check(value) == value[7]


def is_valid_ean13(value: str) -> bool:
    return bool(re.fullmatch(r"\d{13}", value)) and _check_digit_13(value[:12]) == value[12]


def is_valid_ismn(value: str) -> bool:
    """ISMN à 13 chiffres (979-0-…), clé EAN ; l'ancienne forme M-… se ramène à 9790…"""
    return value.startswith("9790") and is_valid_ean13(value)


def parse(family: str, raw: str) -> Parsed:
    """Valide et normalise une saisie. Les clés de contrôle sont vérifiées, jamais recalculées pour corriger."""
    text = " ".join((raw or "").split())
    if not text:
        raise InvalidIdentifier(_("Indiquez une valeur."))
    if len(text) > MAX_VALUE:
        raise InvalidIdentifier(_("Cette valeur est trop longue."))
    if family == "isbn":
        isbn = parse_isbn(text)
        if isbn is None:
            raise InvalidIdentifier(_("« {v} » n’est pas un ISBN valide (longueur ou clé de contrôle).").format(v=text))
        values = (("isbn13", isbn.isbn13),) + ((("isbn10", isbn.isbn10),) if isbn.isbn10 else ())
        return Parsed("isbn", values)
    if family == "issn":
        value = clean(text)
        if not is_valid_issn(value):
            raise InvalidIdentifier(
                _("« {v} » n’est pas un ISSN valide (8 caractères et clé de contrôle).").format(v=text)
            )
        return Parsed("issn", (("issn", f"{value[:4]}-{value[4:]}"),))
    if family == "ean":
        value = clean(text)
        if not is_valid_ean13(value):
            raise InvalidIdentifier(
                _("« {v} » n’est pas un EAN-13 valide (13 chiffres et clé de contrôle).").format(v=text)
            )
        return Parsed("ean", (("ean", value),))
    if family == "ismn":
        value = clean(text)
        if value.startswith("M") and len(value) == 10:
            value = "9790" + value[1:]
        if not is_valid_ismn(value):
            raise InvalidIdentifier(_("« {v} » n’est pas un ISMN valide (979-0, 13 chiffres et clé).").format(v=text))
        return Parsed("ismn", (("ismn", value),))
    if family == "ark_bnf":
        value = text.replace(" ", "").lower()
        if value.startswith("http"):
            value = value[value.find("ark:/") :] if "ark:/" in value else value
        if not _ARK.match(value):
            raise InvalidIdentifier(_("Un ARK de la BnF commence par « ark:/12148/ »."))
        return Parsed("ark_bnf", (("ark_bnf", value),))
    if family == "ppn_sudoc":
        value = clean(text)
        if not _PPN.match(value):
            raise InvalidIdentifier(_("Un PPN du Sudoc compte 9 caractères (8 chiffres et une clé)."))
        return Parsed("ppn_sudoc", (("ppn_sudoc", value),))
    if family in ("legal_deposit", "bib_reference", "other"):
        return Parsed(family, ((family, text),))
    raise InvalidIdentifier(_("Ce type d’identifiant n’existe pas."))


def is_isbn_like(value: str) -> bool:
    """Une saisie qui ressemble à un ISBN valide : signalée si on la met ailleurs (EAN d'un livre)."""
    text = clean(value)
    return is_valid_isbn13(text) or is_valid_isbn10(text)


def family_state(family: str, profile: str, present: bool, status: str | None) -> str:
    """État d'une famille d'identifiants pour une édition : present, none_assigned, not_applicable, to_search,
    unknown. Une valeur présente l'emporte toujours ; sans valeur, l'état choisi, sinon le défaut du profil."""
    if present:
        return "present"
    if status in ("none_assigned", "not_applicable", "to_search"):
        return status
    if family in IMPLICIT_NOT_APPLICABLE.get(profile, frozenset()):
        return "not_applicable"
    return "unknown"
