# SPDX-License-Identifier: EUPL-1.2
"""Formulaire compact d'une notice (complément L11-N4 et N5).

Quatre rubriques : **Essentiel**, **Publication**, **Contenu**, **Compléments**. Chaque type de document montre d'abord
ses champs utiles (une BD : série, tome, scénariste, dessinateur… ; un magazine : titre du périodique, numéro, date… ;
un livre ancien : auteur, imprimeur, date approximative…). Les champs qui ne s'appliquent pas sont rangés dans
« Plus de champs » : **toujours présents dans le formulaire**, donc jamais vidés en changeant de type ou de profil.

L'enregistrement passe par les fonctions des formulaires classiques (`service.apply_*`), dans une seule transaction :
seuls les champs présents changent, tout est validé avant la moindre écriture, et une notice ou une édition modifiée
entre-temps par quelqu'un d'autre est refusée (`ConflictError`). La saisie mise de côté reprend les brouillons de
l'assistant (`catalogue_drafts`) : aucun second système d'enregistrement.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import delete
from starlette.datastructures import FormData

from biblyo.core import audit
from biblyo.core.db import Database
from biblyo.core.errors import BusinessError, FormErrors
from biblyo.core.i18n import _
from biblyo.modules.catalogue import assistant, forms, service
from biblyo.modules.catalogue.models import CatalogueDraft, Edition, Work
from biblyo.modules.catalogue.repository import EditionView, NoticeView

ZONES: tuple[tuple[str, str], ...] = (
    ("essentiel", _("Essentiel")),
    ("publication", _("Publication")),
    ("contenu", _("Contenu")),
    ("complements", _("Compléments")),
)
ZONE_CODES = tuple(code for code, _label in ZONES)
COMICS = frozenset({"bd", "manga", "comics"})


@dataclass(frozen=True, eq=False)
class Layout:
    """Ce que montre chaque rubrique, et ce qu'elle range dans « Plus de champs »."""

    kind: str  # bd, periodique, ancien, partition, livre
    label: str
    main: dict[str, tuple[str, ...]]
    more: dict[str, tuple[str, ...]]
    roles: tuple[str, ...] = ("author",)  # rôles proposés pour une notice encore sans contributeur
    labels: dict[str, str] | None = None

    def label_of(self, name: str, default: str) -> str:
        return (self.labels or {}).get(name, default)

    @property
    def fields(self) -> set[str]:
        return {name for zone in (*self.main.values(), *self.more.values()) for name in zone}


#: Tous les champs du formulaire compact. Chaque disposition les range tous, en vue ou dans « Plus de champs ».
ALL_FIELDS = frozenset(
    {
        "titre",
        "sous_titre",
        "titre_original",
        "type",
        "section",
        "public",
        "contributeurs",
        "serie",
        "tome",
        "categories",
        "genres",
        "mots_cles",
        "resume",
        "notes",
        "couverture",
        "editeur",
        "collection",
        "numero_collection",
        "annee",
        "date_publication",
        "mention_edition",
        "langue",
        "pages",
        "description_physique",
        "titre_edition",
        "notes_edition",
        "isbn",
        "numero_fascicule",
        "volume_periodique",
        "hors_serie",
        "lieu",
        "imprimeur",
        "edition_contributeurs",
        "identifiants",
        "dates",
    }
)

_BOOK = Layout(
    "livre",
    _("Livre"),
    main={
        "essentiel": ("titre", "contributeurs", "serie", "tome", "public", "categories"),
        "publication": ("editeur", "annee", "isbn", "collection", "numero_collection"),
        "contenu": ("couverture", "resume", "genres", "mots_cles"),
        "complements": ("pages", "notes", "type", "section"),
    },
    more={
        "essentiel": ("sous_titre", "titre_original"),
        "publication": (
            "mention_edition",
            "date_publication",
            "langue",
            "edition_contributeurs",
            "dates",
            "identifiants",
        ),
        "contenu": (),
        "complements": (
            "description_physique",
            "titre_edition",
            "notes_edition",
            "numero_fascicule",
            "volume_periodique",
            "hors_serie",
            "lieu",
            "imprimeur",
        ),
    },
)
_COMICS = replace(
    _BOOK,
    kind="bd",
    label=_("Bande dessinée"),
    main={**_BOOK.main, "essentiel": ("titre", "serie", "tome", "contributeurs", "public", "categories")},
    roles=("scenarist", "artist"),
)
_PERIODICAL = Layout(
    "periodique",
    _("Périodique"),
    main={
        "essentiel": ("serie", "numero_fascicule", "titre", "public", "categories"),
        "publication": ("date_publication", "identifiants", "editeur"),
        "contenu": ("couverture", "resume", "genres", "mots_cles"),
        "complements": ("pages", "notes", "type", "section"),
    },
    more={
        "essentiel": ("tome", "volume_periodique", "hors_serie", "sous_titre", "contributeurs", "titre_original"),
        "publication": (
            "annee",
            "dates",
            "isbn",
            "collection",
            "numero_collection",
            "mention_edition",
            "langue",
            "edition_contributeurs",
        ),
        "contenu": (),
        "complements": ("description_physique", "titre_edition", "notes_edition", "lieu", "imprimeur"),
    },
    roles=("editor",),
    labels={
        "serie": _("Titre du périodique"),
        "numero_fascicule": _("Numéro"),
        "titre": _("Titre de ce numéro"),
        "date_publication": _("Date"),
        "tome": _("Numéro dans la frise"),
    },
)
_RARE = Layout(
    "ancien",
    _("Livre ancien"),
    main={
        "essentiel": ("contributeurs", "titre", "public", "categories"),
        "publication": ("editeur", "imprimeur", "lieu", "dates", "identifiants"),
        "contenu": ("couverture", "resume", "genres", "mots_cles"),
        "complements": ("description_physique", "pages", "notes", "type", "section"),
    },
    more={
        "essentiel": ("sous_titre", "titre_original", "serie", "tome"),
        "publication": (
            "annee",
            "date_publication",
            "isbn",
            "collection",
            "numero_collection",
            "mention_edition",
            "langue",
            "edition_contributeurs",
        ),
        "contenu": (),
        "complements": ("titre_edition", "notes_edition", "numero_fascicule", "volume_periodique", "hors_serie"),
    },
    labels={"editeur": _("Éditeur ou libraire"), "dates": _("Dates, même approximatives")},
)
_SCORE = replace(
    _BOOK,
    kind="partition",
    label=_("Partition"),
    main={**_BOOK.main, "publication": ("editeur", "annee", "identifiants", "collection")},
    more={
        **_BOOK.more,
        "publication": (
            "isbn",
            "numero_collection",
            "mention_edition",
            "date_publication",
            "langue",
            "edition_contributeurs",
            "dates",
        ),
    },
)


def layout_for(profile: str, type_code: str) -> Layout:
    if profile == "periodical":
        return _PERIODICAL
    if profile == "rare_book":
        return _RARE
    if profile == "score":
        return _SCORE
    if type_code in COMICS:
        return _COMICS
    return _BOOK


# --- Valeurs du formulaire --------------------------------------------------------------------------------------------
def values_of(notice: NoticeView, edition: EditionView) -> dict[str, str]:
    """Les valeurs actuelles, sous les noms du formulaire. Un public hérité laisse le champ vide (« garder »)."""
    return {
        **forms.identity_values(notice),
        **forms.series_values(notice),
        **forms.content_values(notice),
        **forms.edition_values(edition),
        "lieu": edition.publication_place or "",
        "imprimeur": edition.printer or "",
    }


def _given(form: FormData, name: str, current: str) -> str:
    return forms.first(form, name) if name in form else current


def _named(rows: tuple[service.ContributorInput, ...]) -> tuple[service.ContributorInput, ...]:
    return tuple(row for row in rows if row.name.strip())


@dataclass(frozen=True)
class Saved:
    parts: tuple[str, ...]  # rubriques réellement modifiées : identification, serie, contenu, publication

    @property
    def changed(self) -> bool:
        return bool(self.parts)


def save(database: Database, notice: NoticeView, edition: EditionView, form: FormData, user_id: int | None) -> Saved:
    """Enregistre les champs présents dans le formulaire, toutes rubriques ensemble, ou rien."""
    work_version = forms.form_version(form)
    edition_version = forms.optional_int(forms.first(form, "version_edition"))
    current_identity = assistant.identity_of(notice)
    current_content = assistant.content_of(notice)
    current_edition = assistant.edition_of(edition)
    audience = _given(form, "public", "")
    if notice.audience_inherited and audience in ("", notice.audience or ""):
        audience = current_identity.audience  # garder le public de la série : rien ne change
    elif "public" not in form:
        audience = current_identity.audience
    identity = replace(
        current_identity,
        title=_given(form, "titre", current_identity.title),
        subtitle=_given(form, "sous_titre", current_identity.subtitle),
        original_title=_given(form, "titre_original", current_identity.original_title),
        document_type_id=forms.optional_int(_given(form, "type", str(current_identity.document_type_id))),
        section_id=forms.optional_int(_given(form, "section", str(current_identity.section_id or ""))),
        audience=audience,
        contributors=(
            _named(forms.contributors_from(form, forms.WORK_PREFIX))
            if f"{forms.WORK_PREFIX}_nom" in form
            else current_identity.contributors
        ),
    )
    series_now = service.SeriesInput(
        title=notice.series.title if notice.series else "", volume=notice.series.volume_text if notice.series else ""
    )
    series = service.SeriesInput(
        title=_given(form, "serie", series_now.title), volume=_given(form, "tome", series_now.volume)
    )
    content = replace(
        current_content,
        summary=_given(form, "resume", current_content.summary),
        notes=_given(form, "notes", current_content.notes),
        categories=_given(form, "categories", current_content.categories),
        genres=_given(form, "genres", current_content.genres),
        keywords=_given(form, "mots_cles", current_content.keywords),
    )
    isbn = forms.present(form, "isbn")
    if isbn is not None and " ".join(isbn.split()) == edition.isbn_text:
        isbn = None  # inchangé : les identifiants gardent leur provenance
    edition_input = replace(
        current_edition,
        isbn=isbn,
        publisher=_given(form, "editeur", current_edition.publisher),
        collection=_given(form, "collection", current_edition.collection),
        collection_number=_given(form, "numero_collection", current_edition.collection_number),
        year=_given(form, "annee", current_edition.year),
        date=_given(form, "date_publication", current_edition.date),
        statement=_given(form, "mention_edition", current_edition.statement),
        language=_given(form, "langue", current_edition.language) or "fre",
        pages=_given(form, "pages", current_edition.pages),
        physical_note=_given(form, "description_physique", current_edition.physical_note),
        title_variant=_given(form, "titre_edition", current_edition.title_variant),
        notes=_given(form, "notes_edition", current_edition.notes),
        contributors=(
            _named(forms.contributors_from(form, forms.EDITION_PREFIX))
            if f"{forms.EDITION_PREFIX}_nom" in form
            else current_edition.contributors
        ),
        issue_number=_given(form, "numero_fascicule", current_edition.issue_number or ""),
        issue_volume=_given(form, "volume_periodique", current_edition.issue_volume or ""),
        special_issue=_given(form, "hors_serie", current_edition.special_issue or ""),
        publication_place=_given(form, "lieu", current_edition.publication_place or ""),
        printer=_given(form, "imprimeur", current_edition.printer or ""),
    )
    with database.session(write=True) as session:
        work = session.get(Work, notice.id)
        record = session.get(Edition, edition.id)
        if work is None or record is None or record.work_id != work.id:
            raise BusinessError(_("Cette fiche n’existe plus."))
        if work_version is not None and work.version != work_version:
            raise service.ConflictError(service.CONFLICT_MESSAGE)
        if edition_version is not None and record.version != edition_version:
            raise service.ConflictError(service.CONFLICT_MESSAGE)
        # Toutes les rubriques sont validées avant la moindre écriture : une erreur ne laisse rien à moitié fait.
        errors: dict[str, str] = {}
        errors.update(service._validate_identity(session, identity, keep_type=work.document_type_id))
        errors.update(service._validate_contributors(session, identity.contributors, forms.WORK_PREFIX))
        errors.update(service._validate_series(series)[1])
        errors.update(service._validate_content(content))
        errors.update(service._validate_edition(edition_input)[1])
        errors.update(service._validate_contributors(session, edition_input.contributors, forms.EDITION_PREFIX))
        if errors:
            raise FormErrors(errors)
        parts: list[str] = []
        if identity != replace(current_identity, contributors=_named(current_identity.contributors)) or (
            identity.contributors != current_identity.contributors
        ):
            service.apply_identity(session, work, identity, user_id)
            parts.append("identification")
        if series != series_now:
            service.apply_series(session, work, series, user_id)
            parts.append("serie")
        if content != current_content:
            service.apply_content(session, work, content, user_id)
            parts.append("contenu")
        if replace(edition_input, isbn=None) != current_edition or isbn is not None:
            service.apply_edition_fields(session, record, edition_input, user_id)
            parts.append("publication")
        # La saisie est enregistrée : ce qui avait été mis de côté pour cette notice n'a plus lieu d'être.
        if user_id is not None:
            session.execute(
                delete(CatalogueDraft).where(CatalogueDraft.work_id == notice.id, CatalogueDraft.user_id == user_id)
            )
        if parts:
            audit.record(
                session,
                "work.update",
                "work",
                notice.id,
                user_id=user_id,
                details={"section": "fiche", "rubriques": parts},
            )
        return Saved(tuple(parts))


# --- Saisie mise de côté (les brouillons de l'assistant) --------------------------------------------------------
def put_drafts(database: Database, work_id: int, form: FormData, user_id: int) -> int:
    """Met de côté la saisie du formulaire compact, étape par étape de l'assistant. Rien n'est appliqué à la notice.
    Rend le nombre d'étapes gardées."""
    kept = 0
    for step in assistant.FORM_STEPS:
        if any(name in form for name in assistant.DRAFT_FIELDS[step]):
            assistant.put_draft(database, work_id, step, form, user_id)
            kept += 1
    return kept


def drafts(database: Database, work_id: int, user_id: int | None) -> tuple[dict[str, Any], str, bool]:
    """Les saisies mises de côté pour cette notice, réunies : (valeurs, date la plus récente, notice changée depuis)."""
    found = assistant.drafts_of(database, work_id, user_id)
    values: dict[str, Any] = {}
    for step in assistant.FORM_STEPS:
        if step in found:
            values.update(assistant.draft_values(found[step]))
    latest = max((draft.updated_at for draft in found.values()), default="")
    return values, latest, any(draft.stale for draft in found.values())


def drop_drafts(database: Database, work_id: int, user_id: int) -> None:
    for step in assistant.FORM_STEPS:
        assistant.drop_draft(database, work_id, step, user_id)


#: Champ de la complétude → champ du formulaire qui le comble (vide : il se complète ailleurs, sur les exemplaires).
FIELD_OF: dict[str, str] = {
    "language": "langue",
    "audience": "public",
    "contributors": "contributeurs",
    "volume": "tome",
    "publisher": "editeur",
    "publication_date": "annee",
    "place": "lieu",
    "issue": "numero_fascicule",
    "pages": "pages",
    "collection": "collection",
    "identifier": "identifiants",
    "cover": "couverture",
    "summary": "resume",
    "notes": "notes",
    "categories": "categories",
    "call_number": "",
    "acquisition": "",
}


@dataclass(frozen=True)
class Priority:
    """Un manque à combler en priorité : son libellé, le champ du formulaire et sa rubrique."""

    key: str
    label: str
    field: str
    zone: str

    @property
    def anchor(self) -> str:
        return f"champ-{self.field}" if self.field else ""


def priorities(notice: NoticeView, layout: Layout) -> list[Priority]:
    """Les manques de la notice, les plus lourds d'abord, rattachés à leur champ et à leur rubrique."""
    quality = notice.quality
    if quality is None:
        return []
    found: list[Priority] = []
    for item in quality.missing:
        name = FIELD_OF.get(item.key, "")
        if item.key == "publication_date" and layout.kind == "periodique":
            name = "date_publication"
        if item.key == "identifier" and layout.kind in ("livre", "bd"):
            name = "isbn"
        zone = next((code for code in ZONE_CODES if name and name in layout.main.get(code, ())), "")
        zone = zone or next((code for code in ZONE_CODES if name and name in layout.more.get(code, ())), "")
        found.append(Priority(item.key, item.label, name, zone))
    return found
