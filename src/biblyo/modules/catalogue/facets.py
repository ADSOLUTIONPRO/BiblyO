# SPDX-License-Identifier: EUPL-1.2
"""Filtres avancés (lot L11-D), partagés par le catalogue des notices et la page « Tous les exemplaires ».

Tout l'état tient dans l'adresse : une famille par paramètre, une valeur par occurrence (``?carnet=jamais&carnet=
brouillon``). **ET entre les familles, OU entre les valeurs d'une même famille.**

Quatre groupes, jamais confondus :

- **Notice** : ce que dit la notice bibliographique (type, auteurs, identifiants, présence d'une couverture…) ;
- **Exemplaire physique** : le livre lui-même (code, emplacement, disponibilité, statut administratif, ancien champ
  « État » du lot L2) ;
- **Carnet d'état** : les constats du lot L9 et les décisions d'entretien du lot L10 ; réservé au droit
  ``condition.view`` : sans lui, ces familles n'existent pas pour le serveur (un paramètre d'adresse est ignoré, et
  aucun compte ne peut s'en servir pour deviner un état) ;
- **Complétude** : de la notice (lot L10-C) et du carnet (lot L11-E), deux mesures distinctes.

Sur le catalogue des notices, les familles d'exemplaire ont une sémantique **par exemplaire** : « disponible ET à
nettoyer » désigne les notices dont **un même exemplaire** est à la fois disponible et à nettoyer, jamais deux
exemplaires différents du même livre.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import ColumnElement, Select, and_, func, or_, select
from sqlalchemy.orm import Session

from biblyo.core.i18n import _
from biblyo.core.text import normalize
from biblyo.modules.catalogue.bibliodates import KINDS as DATE_KINDS
from biblyo.modules.catalogue.models import (
    Agent,
    BibliographicDate,
    Collection,
    Copy,
    DocumentType,
    Edition,
    EditionContributor,
    EditionIdentifier,
    EditionIdentifierStatus,
    Publisher,
    Section,
    Series,
    Tag,
    Work,
    WorkContributor,
    WorkSeries,
    WorkTag,
)
from biblyo.modules.catalogue.rules import ACTIVE_COPY_EXCLUDED, COPY_STATUSES
from biblyo.modules.condition import catalog as condition_catalog
from biblyo.modules.holdings.models import Location
from biblyo.modules.holdings.rules import CONDITIONS as LEGACY_CONDITIONS

MAX_TEXT = 200
MAX_VALUES = 60
UNSHELVED = "non-ranges"
PRIVATE = "condition.view"

GROUPS: dict[str, str] = {
    "notice": _("Notice"),
    "exemplaire": _("Exemplaire physique"),
    "carnet": _("Carnet d’état"),
    "completude": _("Complétude"),
}
#: Présence ou absence d'une information de la notice : clé → libellé.
PRESENCE: dict[str, str] = {
    "couverture": _("Couverture"),
    "resume": _("Résumé"),
    "categories": _("Catégories"),
    "auteur": _("Auteur ou contributeur"),
    "date": _("Date bibliographique"),
    "isbn": _("ISBN"),
    "issn": _("ISSN"),
    "ean": _("EAN-13"),
    "ismn": _("ISMN"),
    "ark_bnf": _("ARK BnF"),
    "ppn_sudoc": _("PPN Sudoc"),
}
_SCHEMES_OF: dict[str, tuple[str, ...]] = {
    "isbn": ("isbn13", "isbn10"),
    "issn": ("issn",),
    "ean": ("ean",),
    "ismn": ("ismn",),
    "ark_bnf": ("ark_bnf",),
    "ppn_sudoc": ("ppn_sudoc",),
}
AVAILABILITY: dict[str, str] = {
    "available": _("Disponible"),
    "on_loan": _("Emprunté"),
    "overdue": _("En retard"),
    "unavailable": _("Indisponible"),
    "gone": _("Hors fonds (perdu, retiré)"),
}
LOAN: dict[str, str] = {"en-cours": _("Prêt en cours"), "aucun": _("Aucun prêt en cours")}
INCLUDE: dict[str, str] = {"archivees": _("Notices archivées comprises")}
MULTIPLE: dict[str, str] = {"oui": _("Œuvre en plusieurs exemplaires")}
OVERALL_VALUES: dict[str, str] = {
    **{code: label for code, label in condition_catalog.OVERALL.items() if code != "not_assessed"},
    "non-evalue": _("Non évalué (aucun constat)"),
}
LEGACY_VALUES: dict[str, str] = {**LEGACY_CONDITIONS, "aucun": _("Non renseigné")}
CARNET_STATES: dict[str, str] = {
    "jamais": _("Jamais contrôlé"),
    "brouillon": _("Brouillon en cours"),
    "valide": _("Au moins un constat validé"),
    "a-actualiser": _("Dernier constat à actualiser"),
    "ancien": _("Constat ancien, valide"),
    "donnees-manquantes": _("Données manquantes"),
}
ANOMALIES: dict[str, str] = {
    "avec": _("Anomalies constatées"),
    "sans-defaut": _("Aucun défaut constaté explicitement"),
}
CARE: dict[str, str] = {
    "to_examine": _("À examiner"),
    "to_clean": _("À nettoyer"),
    "repair_possible": _("Réparation possible"),
    "repair_needed": _("Réparation nécessaire"),
    "in_repair": _("En réparation"),
    "repair_done": _("Réparation terminée"),
    "cleaned": _("Nettoyage effectué"),
}
PHOTOS: dict[str, str] = {"avec": _("Avec photographie"), "sans": _("Sans photographie")}
NOTICE_STATES: dict[str, str] = {
    "complete": _("Fiche entièrement renseignée"),
    "a-completer": _("À compléter"),
    "a-verifier": _("Informations à vérifier"),
    "sans-objet": _("Informations non applicables déclarées"),
}

_SLUG = re.compile(r"^[a-z0-9_.-]{1,64}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class Facet:
    key: str
    label: str
    group: str
    kind: str  # multi, text, number, year, date
    options: tuple[tuple[str, str], ...] = ()  # options fixes ; les listes de la base viennent de `dynamic_options`
    level: str = "work"  # work : la notice ; copy : un même exemplaire
    private: bool = False  # réservé au droit de voir le carnet d'état
    pages: frozenset[str] = frozenset({"works", "copies"})
    low: int = 0
    high: int = 9999
    hint: str = ""

    @property
    def dynamic(self) -> bool:
        return self.kind == "multi" and not self.options


def _options(values: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
    return tuple((key, str(label)) for key, label in values.items())


COPIES_ONLY = frozenset({"copies"})
FACETS: tuple[Facet, ...] = (
    # Notice. Sur le catalogue, les premiers existent déjà en filtres simples : ils ne sont montrés qu'ici.
    Facet("type", _("Type de document"), "notice", "multi", pages=COPIES_ONLY),
    Facet("section", _("Section"), "notice", "multi", pages=COPIES_ONLY),
    Facet("cat", _("Catégorie"), "notice", "multi", pages=COPIES_ONLY),
    Facet("genre", _("Genre"), "notice", "multi", pages=COPIES_ONLY),
    Facet("contributeur", _("Auteur ou contributeur"), "notice", "text", pages=COPIES_ONLY),
    Facet("editeur", _("Éditeur"), "notice", "text", pages=COPIES_ONLY),
    Facet("collection", _("Collection"), "notice", "text", pages=COPIES_ONLY),
    Facet("serie", _("Série"), "notice", "text", pages=COPIES_ONLY),
    Facet("annee_min", _("Année, à partir de"), "notice", "year", pages=COPIES_ONLY),
    Facet("annee_max", _("Année, jusqu’à"), "notice", "year", pages=COPIES_ONLY),
    Facet("tome_min", _("Tome, à partir de"), "notice", "number"),
    Facet("tome_max", _("Tome, jusqu’à"), "notice", "number"),
    Facet("date", _("A une date de type"), "notice", "multi", _options({k: v[0] for k, v in DATE_KINDS.items()})),
    Facet("ident", _("Identifiant (ISBN, ISSN, EAN…)"), "notice", "text", hint=_("Tout ou partie du numéro")),
    Facet("avec", _("Avec"), "notice", "multi", _options(PRESENCE)),
    Facet("sans", _("Sans"), "notice", "multi", _options(PRESENCE)),
    # Exemplaire physique
    Facet("code", _("Code-barres, inventaire ou cote"), "exemplaire", "text", level="copy"),
    Facet("lieu", _("Emplacement (meuble, niveau)"), "exemplaire", "multi", level="copy"),
    Facet("dispo", _("Disponibilité"), "exemplaire", "multi", _options(AVAILABILITY), level="copy"),
    Facet("pret", _("Prêt"), "exemplaire", "multi", _options(LOAN), level="copy"),
    Facet(
        "administratif",
        _("État administratif"),
        "exemplaire",
        "multi",
        _options(COPY_STATUSES),
        level="copy",
        hint=_("Les exemplaires perdus ou retirés n’apparaissent que s’ils sont choisis ici."),
    ),
    Facet("etat", _("État général (dernier constat)"), "exemplaire", "multi", _options(OVERALL_VALUES), "copy", True),
    Facet("ancien_etat", _("Ancien champ « État » (lot L2)"), "exemplaire", "multi", _options(LEGACY_VALUES), "copy"),
    Facet("multiples", _("Exemplaires multiples"), "exemplaire", "multi", _options(MULTIPLE), level="copy"),
    Facet("inclure", _("Portée"), "exemplaire", "multi", _options(INCLUDE), pages=COPIES_ONLY),
    # Carnet d'état (droit condition.view)
    Facet("carnet", _("Carnet"), "carnet", "multi", _options(CARNET_STATES), "copy", True),
    Facet("anomalies", _("Anomalies"), "carnet", "multi", _options(ANOMALIES), "copy", True),
    Facet(
        "gravite", _("Gravité des anomalies"), "carnet", "multi", _options(condition_catalog.SEVERITIES), "copy", True
    ),
    Facet("zone", _("Partie du livre concernée"), "carnet", "multi", _options(condition_catalog.VIEWS), "copy", True),
    Facet("entretien", _("Entretien"), "carnet", "multi", _options(CARE), "copy", True),
    Facet("photo", _("Photographies"), "carnet", "multi", _options(PHOTOS), "copy", True),
    Facet("constat_du", _("Dernier constat, à partir du"), "carnet", "date", level="copy", private=True),
    Facet("constat_au", _("Dernier constat, jusqu’au"), "carnet", "date", level="copy", private=True),
    # Complétude
    Facet("fiche", _("Notice"), "completude", "multi", _options(NOTICE_STATES)),
    Facet("fiche_min", _("Complétude de la notice, au moins (%)"), "completude", "number", high=100),
    Facet("fiche_max", _("Complétude de la notice, au plus (%)"), "completude", "number", high=100),
    Facet(
        "carnet_min",
        _("Complétude du carnet, au moins (%)"),
        "completude",
        "number",
        level="copy",
        private=True,
        high=100,
    ),
    Facet(
        "carnet_max",
        _("Complétude du carnet, au plus (%)"),
        "completude",
        "number",
        level="copy",
        private=True,
        high=100,
    ),
)
BY_KEY: dict[str, Facet] = {facet.key: facet for facet in FACETS}
#: Filtres rapides : un libellé, et les valeurs qu'il pose.
QUICK: tuple[tuple[str, str, tuple[tuple[str, str], ...], bool], ...] = (
    ("a-completer", _("À compléter"), (("fiche", "a-completer"),), False),
    ("sans-controle", _("Sans contrôle physique"), (("carnet", "jamais"),), True),
    ("a-nettoyer", _("À nettoyer"), (("entretien", "to_clean"),), True),
    (
        "a-reparer",
        _("À réparer"),
        (("entretien", "repair_possible"), ("entretien", "repair_needed"), ("entretien", "in_repair")),
        True,
    ),
    ("sans-couverture", _("Sans couverture"), (("sans", "couverture"),), False),
    ("a-verifier", _("Informations à vérifier"), (("fiche", "a-verifier"),), False),
)


def visible_facets(page: str, *, private: bool) -> list[Facet]:
    return [facet for facet in FACETS if page in facet.pages and (private or not facet.private)]


# --- Sélection --------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Selection:
    """Les valeurs choisies, famille par famille, dans un ordre stable."""

    values: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def get(self, key: str) -> tuple[str, ...]:
        return next((found for name, found in self.values if name == key), ())

    def first(self, key: str) -> str:
        found = self.get(key)
        return found[0] if found else ""

    def has(self, key: str, value: str | None = None) -> bool:
        found = self.get(key)
        return bool(found) if value is None else value in found

    def keys(self) -> list[str]:
        return [name for name, _found in self.values]

    def pairs(self) -> list[tuple[str, str]]:
        return [(name, value) for name, found in self.values for value in found]

    def with_value(self, key: str, value: str) -> Selection:
        merged = dict(self.values)
        merged[key] = (*merged.get(key, ()), value) if value not in merged.get(key, ()) else merged[key]
        return Selection(_ordered(merged))

    def without(self, key: str, value: str | None = None) -> Selection:
        kept: dict[str, tuple[str, ...]] = {}
        for name, found in self.values:
            if name != key:
                kept[name] = found
            elif value is not None:
                rest = tuple(item for item in found if item != value)
                if rest:
                    kept[name] = rest
        return Selection(_ordered(kept))

    def __bool__(self) -> bool:
        return bool(self.values)

    def __len__(self) -> int:
        return len(self.values)

    @property
    def copy_level(self) -> bool:
        return any(BY_KEY[name].level == "copy" for name in self.keys())

    def as_json(self) -> dict[str, list[str]]:
        return {name: list(found) for name, found in self.values}


def _ordered(values: Mapping[str, tuple[str, ...]]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    order = {facet.key: index for index, facet in enumerate(FACETS)}
    return tuple(sorted(((key, found) for key, found in values.items() if found), key=lambda item: order[item[0]]))


def _clean_number(value: str, facet: Facet) -> str:
    if not value.isdigit() or len(value) > 5:
        return ""
    number = int(value)
    return str(number) if facet.low <= number <= facet.high else ""


def _clean(facet: Facet, raw: str) -> str:
    value = raw.strip()[:MAX_TEXT]
    if facet.kind == "text":
        return value
    if facet.kind == "number":
        return _clean_number(value, facet)
    if facet.kind == "year":
        return value if value.isdigit() and len(value) == 4 else ""
    if facet.kind == "date":
        return value if _DATE.match(value) else ""
    allowed = {key for key, _label in facet.options}
    if allowed:
        return value if value in allowed else ""
    if facet.key in ("cat", "genre"):
        return normalize(value)[:MAX_TEXT]
    if facet.key == "lieu":
        return value if value == UNSHELVED or (value.isdigit() and len(value) < 12) else ""
    return value if _SLUG.match(value) else ""


def parse(params: Any, *, page: str, private: bool) -> Selection:
    """Lit les familles de cette page dans l'adresse. Une valeur inconnue ou mal formée est ignorée ; une famille du
    carnet sans le droit de le voir aussi."""
    if hasattr(params, "getlist"):
        getlist = params.getlist
    else:  # un simple dictionnaire : une valeur par famille

        def getlist(key: str) -> list[Any]:
            return [params[key]] if params.get(key) else []

    chosen: dict[str, tuple[str, ...]] = {}
    for facet in visible_facets(page, private=private):
        raw = [str(item) for item in getlist(facet.key) if item is not None][:MAX_VALUES]
        values = [_clean(facet, item) for item in raw]
        kept = tuple(dict.fromkeys(value for value in values if value))
        if facet.kind != "multi":
            kept = kept[:1]
        if kept:
            chosen[facet.key] = kept
    return Selection(_ordered(chosen))


def from_saved(criteria: Mapping[str, Any], *, page: str, private: bool) -> Selection:
    """Une recherche enregistrée : des listes (familles multiples) ou des chaînes (anciens enregistrements)."""

    class _Saved:
        def getlist(self, key: str) -> list[str]:
            value = criteria.get(key)
            if value is None:
                return []
            return [str(item) for item in value] if isinstance(value, list) else [str(value)]

    return parse(_Saved(), page=page, private=private)


# --- Libellés et pastilles --------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class DynamicOptions:
    """Les listes tirées de la base : types, sections, catégories, genres, emplacements."""

    types: tuple[tuple[str, str], ...] = ()
    sections: tuple[tuple[str, str], ...] = ()
    categories: tuple[tuple[str, str], ...] = ()
    genres: tuple[tuple[str, str], ...] = ()
    places: tuple[tuple[str, str], ...] = ()

    def of(self, facet: Facet) -> tuple[tuple[str, str], ...]:
        if facet.options:
            return facet.options
        return {
            "type": self.types,
            "section": self.sections,
            "cat": self.categories,
            "genre": self.genres,
            "lieu": self.places,
        }.get(facet.key, ())


def dynamic_options(session: Session) -> DynamicOptions:
    from biblyo.modules.catalogue import repository as repo

    def tags(kind: str) -> tuple[tuple[str, str], ...]:
        rows = session.execute(
            select(Tag.label_norm, Tag.label).where(Tag.kind == kind).order_by(Tag.label_norm).limit(500)
        )
        return tuple((key, label) for key, label in rows)

    places = session.execute(
        select(Location.id, Location.path, Location.kind).where(Location.kind != "site").order_by(Location.path)
    ).all()
    return DynamicOptions(
        types=tuple((item.code, item.label) for item in repo.document_types(session)),
        sections=tuple((item.code, item.label) for item in repo.sections(session)),
        categories=tags("category"),
        genres=tags("genre"),
        places=((UNSHELVED, str(_("Non rangés"))), *((str(item), path) for item, path, _kind in places)),
    )


@dataclass(frozen=True)
class Chip:
    key: str
    value: str
    label: str  # « Carnet : Jamais contrôlé »
    href: str  # la même adresse, sans cette valeur


def chips(selection: Selection, options: DynamicOptions, url: Any) -> list[Chip]:
    """Une pastille par valeur choisie ; `url(selection)` rend l'adresse d'une sélection."""
    out: list[Chip] = []
    for key, value in selection.pairs():
        facet = BY_KEY[key]
        known = dict(options.of(facet))
        shown = known.get(value, value)
        if facet.kind == "number" and key.startswith(("fiche", "carnet")):
            shown = f"{value} %"
        out.append(Chip(key, value, f"{facet.label} : {shown}", url(selection.without(key, value))))
    return out


def query_pairs(selection: Selection) -> list[tuple[str, str]]:
    return selection.pairs()


def encode(pairs: Iterable[tuple[str, str]]) -> str:
    return urlencode(list(pairs))


# --- Notice : conditions SQL sur les œuvres ---------------------------------------------------------------------------
def id_list(ids: Sequence[int]) -> Select[Any]:
    """Une liste d'identifiants en **un seul** paramètre (tableau JSON lu par `json_each`) : aucune limite au nombre de
    variables de SQLite, quel que soit le fonds."""
    each = func.json_each(json.dumps([int(item) for item in ids])).table_valued("value")
    return select(each.c.value)


def _named(value: str, name_column: Any) -> ColumnElement[bool]:
    """Un texte cherché dans les noms, sans accents ni casse ; que de la ponctuation : rien, et surtout pas « tout »."""
    term = normalize(value)
    condition: ColumnElement[bool] = name_column.contains(term, autoescape=True) if term else Work.id < 0
    return condition


def _presence(key: str) -> ColumnElement[bool]:
    """« La notice a … » : une condition sur l'œuvre."""
    if key == "couverture":
        return Work.id.in_(select(Edition.work_id).where(Edition.cover_media_id.is_not(None)))
    if key == "resume":
        return func.length(func.trim(func.coalesce(Work.summary, ""))) > 0
    if key == "categories":
        return Work.id.in_(select(WorkTag.work_id).join(Tag, Tag.id == WorkTag.tag_id).where(Tag.kind == "category"))
    if key == "auteur":
        on_edition = select(Edition.work_id).join(EditionContributor, EditionContributor.edition_id == Edition.id)
        return Work.id.in_(select(WorkContributor.work_id).union(on_edition))
    if key == "date":
        return Work.id.in_(_dated_works(None))
    schemes = _SCHEMES_OF[key]
    return Work.id.in_(
        select(Edition.work_id)
        .join(EditionIdentifier, EditionIdentifier.edition_id == Edition.id)
        .where(EditionIdentifier.scheme.in_(schemes))
    )


def _dated_works(kinds: Sequence[str] | None) -> Select[Any]:
    """Œuvres ayant une date de ces types, portée par l'œuvre, une de ses éditions ou un de ses exemplaires."""
    on_work = select(BibliographicDate.work_id).where(BibliographicDate.work_id.is_not(None))
    on_edition = select(Edition.work_id).join(BibliographicDate, BibliographicDate.edition_id == Edition.id)
    on_copy = (
        select(Edition.work_id)
        .join(Copy, Copy.edition_id == Edition.id)
        .join(BibliographicDate, BibliographicDate.copy_id == Copy.id)
    )
    if kinds is not None:
        on_work = on_work.where(BibliographicDate.kind.in_(kinds))
        on_edition = on_edition.where(BibliographicDate.kind.in_(kinds))
        on_copy = on_copy.where(BibliographicDate.kind.in_(kinds))
    return on_work.union(on_edition, on_copy)  # type: ignore[return-value]


def _identifier_value(value: str) -> ColumnElement[bool]:
    compact = re.sub(r"[\s\-.]", "", value).upper()
    return Work.id.in_(
        select(Edition.work_id)
        .join(EditionIdentifier, EditionIdentifier.edition_id == Edition.id)
        .where(func.upper(func.replace(func.replace(EditionIdentifier.value, "-", ""), " ", "")).contains(compact))
    )


def _notice_state(value: str) -> ColumnElement[bool]:
    if value == "complete":
        return and_(Work.completeness >= 100, Work.completeness_missing == 0, Work.completeness_review == 0)
    if value == "a-completer":
        return or_(Work.completeness < 100, Work.completeness_missing > 0)
    if value == "a-verifier":
        return Work.completeness_review > 0
    return Work.id.in_(  # sans objet déclaré sur une édition
        select(Edition.work_id)
        .join(EditionIdentifierStatus, EditionIdentifierStatus.edition_id == Edition.id)
        .where(EditionIdentifierStatus.status == "not_applicable")
    )


def work_conditions(selection: Selection) -> list[ColumnElement[bool]]:
    """Les familles de la notice et la complétude de la notice, en conditions sur `Work`."""
    out: list[ColumnElement[bool]] = []
    get = selection.get
    if get("type"):
        out.append(Work.document_type_id.in_(select(DocumentType.id).where(DocumentType.code.in_(get("type")))))
    if get("section"):
        out.append(Work.section_id.in_(select(Section.id).where(Section.code.in_(get("section")))))
    for key, kind in (("cat", "category"), ("genre", "genre")):
        if get(key):
            out.append(
                Work.id.in_(
                    select(WorkTag.work_id)
                    .join(Tag, Tag.id == WorkTag.tag_id)
                    .where(Tag.kind == kind, Tag.label_norm.in_(get(key)))
                )
            )
    if selection.first("contributeur"):
        person = _named(selection.first("contributeur"), Agent.name_norm)
        on_work = select(WorkContributor.work_id).join(Agent, Agent.id == WorkContributor.agent_id).where(person)
        on_edition = (
            select(Edition.work_id)
            .join(EditionContributor, EditionContributor.edition_id == Edition.id)
            .join(Agent, Agent.id == EditionContributor.agent_id)
            .where(person)
        )
        out.append(Work.id.in_(on_work.union(on_edition)))
    if selection.first("editeur"):
        out.append(
            Work.id.in_(
                select(Edition.work_id)
                .join(Publisher, Publisher.id == Edition.publisher_id)
                .where(_named(selection.first("editeur"), Publisher.name_norm))
            )
        )
    if selection.first("collection"):
        out.append(
            Work.id.in_(
                select(Edition.work_id)
                .join(Collection, Collection.id == Edition.collection_id)
                .where(_named(selection.first("collection"), Collection.name_norm))
            )
        )
    if selection.first("serie"):
        out.append(
            Work.id.in_(
                select(WorkSeries.work_id)
                .join(Series, Series.id == WorkSeries.series_id)
                .where(_named(selection.first("serie"), Series.title_norm))
            )
        )
    volumes: list[ColumnElement[bool]] = []
    if selection.first("tome_min"):
        volumes.append(WorkSeries.volume_number >= int(selection.first("tome_min")))
    if selection.first("tome_max"):
        volumes.append(WorkSeries.volume_number <= int(selection.first("tome_max")))
    if volumes:  # le même rattachement satisfait les deux bornes
        out.append(Work.id.in_(select(WorkSeries.work_id).where(*volumes)))
    years: list[ColumnElement[bool]] = []
    if selection.first("annee_min"):
        years.append(Edition.publication_year >= int(selection.first("annee_min")))
    if selection.first("annee_max"):
        years.append(Edition.publication_year <= int(selection.first("annee_max")))
    if years:
        out.append(Work.id.in_(select(Edition.work_id).where(*years)))
    if get("date"):
        out.append(Work.id.in_(_dated_works(get("date"))))
    if selection.first("ident"):
        out.append(_identifier_value(selection.first("ident")))
    if get("avec"):
        out.append(or_(*(_presence(key) for key in get("avec"))))
    if get("sans"):
        out.append(or_(*(~_presence(key) for key in get("sans"))))
    if get("fiche"):
        out.append(or_(*(_notice_state(value) for value in get("fiche"))))
    if selection.first("fiche_min"):
        out.append(Work.completeness >= int(selection.first("fiche_min")))
    if selection.first("fiche_max"):
        out.append(Work.completeness <= int(selection.first("fiche_max")))
    return out


# --- Exemplaire : conditions SQL, puis faits dérivés ------------------------------------------------------------------
def _places_under(place: str) -> Select[Any]:
    tree = select(Location.id).where(Location.id == int(place)).cte(f"lieux_{place}", recursive=True)
    tree = tree.union_all(select(Location.id).where(Location.parent_id == tree.c.id))
    return select(tree.c.id)


def copy_conditions(selection: Selection, *, page: str) -> list[ColumnElement[bool]]:
    """Ce qui se décide en SQL sur la ligne de l'exemplaire (jointe à son édition et à son œuvre)."""
    out: list[ColumnElement[bool]] = []
    code = selection.first("code").strip().upper()
    if code:
        compact = code.replace(" ", "")
        out.append(
            or_(
                func.upper(func.coalesce(Copy.barcode, "")).contains(compact, autoescape=True),
                func.upper(Copy.inventory_number).contains(compact, autoescape=True),
                func.upper(func.coalesce(Copy.call_number, "")).contains(code, autoescape=True),
            )
        )
    places = selection.get("lieu")
    if places:
        parts: list[ColumnElement[bool]] = []
        for place in places:
            if place == UNSHELVED:
                parts.append(Copy.location_id.is_(None))
            else:
                parts.append(Copy.location_id.in_(_places_under(place)))
        out.append(or_(*parts))
    statuses = selection.get("administratif")
    if statuses:
        out.append(Copy.status.in_(statuses))
    elif "gone" not in selection.get("dispo"):
        # Perdus et retirés : jamais sans sélection explicite
        out.append(Copy.status.not_in(tuple(ACTIVE_COPY_EXCLUDED)))
    legacy = selection.get("ancien_etat")
    if legacy:
        known = [value for value in legacy if value != "aucun"]
        parts = [Copy.condition.in_(known)] if known else []
        if "aucun" in legacy:
            parts.append(Copy.condition.is_(None))
        out.append(or_(*parts))
    if selection.has("multiples", "oui"):
        several = (
            select(Edition.work_id)
            .join(Copy, Copy.edition_id == Edition.id)
            .where(Copy.status.not_in(tuple(ACTIVE_COPY_EXCLUDED)))
            .group_by(Edition.work_id)
            .having(func.count() > 1)
        )
        out.append(Edition.work_id.in_(several))
    if page == "copies" and not selection.has("inclure", "archivees"):
        out.append(Work.status == "active")
    return out


@dataclass(frozen=True)
class CopyFacts:
    """Ce qui se déduit, pour un exemplaire : circulation, état physique, carnet. `health` et `carnet` sont vides
    sans le droit de voir le carnet d'état."""

    state: Any  # holdings.rules.CopyState
    on_loan: bool
    health: Any = None  # condition.care.CopyHealth
    carnet: Any = None  # condition.carnet.Carnet


def copy_matches(selection: Selection, facts: CopyFacts) -> bool:
    """Les familles dérivées, pour **un** exemplaire : toutes doivent être vraies pour lui."""
    dispo = selection.get("dispo")
    if dispo and facts.state.state not in dispo:
        return False
    loans = selection.get("pret")
    if loans and len(loans) == 1 and (loans[0] == "en-cours") != facts.on_loan:
        return False
    carnet = facts.carnet
    health = facts.health
    if carnet is None:
        return True  # sans droit, aucune famille du carnet n'a été lue (`parse`)
    overall = selection.get("etat")
    if overall and (carnet.overall or "non-evalue") not in overall:
        return False
    states = selection.get("carnet")
    if states and not any(_carnet_state(carnet, value) for value in states):
        return False
    anomalies = selection.get("anomalies")
    with_findings = "avec" in anomalies and carnet.findings > 0
    explicit_none = "sans-defaut" in anomalies and carnet.no_defect
    if anomalies and not (with_findings or explicit_none):
        return False
    severities = selection.get("gravite")
    if severities and not carnet.severities.intersection(severities):
        return False
    zones = selection.get("zone")
    if zones and not carnet.views.intersection(zones):
        return False
    care = selection.get("entretien")
    if care and not any(_care_state(health, carnet, value) for value in care):
        return False
    photos = selection.get("photo")
    if photos and len(photos) == 1 and (photos[0] == "avec") != bool(carnet.photos):
        return False
    day = carnet.observed_at[:10]
    if selection.first("constat_du") and (not day or day < selection.first("constat_du")):
        return False
    if selection.first("constat_au") and (not day or day > selection.first("constat_au")):
        return False
    if selection.first("carnet_min") and carnet.percent < int(selection.first("carnet_min")):
        return False
    return not (selection.first("carnet_max") and carnet.percent > int(selection.first("carnet_max")))


def _carnet_state(carnet: Any, value: str) -> bool:
    return bool(
        {
            "jamais": carnet.status == "never",
            "brouillon": carnet.has_draft,
            "valide": carnet.is_checked,
            "a-actualiser": carnet.is_stale,
            "ancien": carnet.is_old,
            "donnees-manquantes": carnet.status == "missing",
        }.get(value, False)
    )


def _care_state(health: Any, carnet: Any, value: str) -> bool:
    if value == "repair_done":
        return bool(carnet.care == "repair_done")
    return health is not None and value in health.flags
