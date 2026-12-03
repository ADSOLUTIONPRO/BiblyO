# SPDX-License-Identifier: EUPL-1.2
"""Assistant de saisie guidée d'une notice (lot L10-C).

**Aucune logique d'enregistrement propre.** Chaque étape fusionne ce qui est saisi avec les valeurs actuelles de la
notice, puis appelle les fonctions des formulaires classiques (`service.apply_identity`, `update_series`,
`apply_edition_fields`, `apply_content`) ou des dates et identifiants (`metadata`) : mêmes validations, mêmes
messages, même journal, même recalcul de la complétude.

Enregistrement **explicite**, étape par étape. « Mettre de côté » garde la saisie d'une étape sans l'appliquer
(`catalogue_drafts`) ; l'assistant la propose à la réouverture, en signalant si la notice a changé entre-temps.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import delete, select
from starlette.datastructures import FormData

from biblyo.core.clock import now_iso
from biblyo.core.db import Database
from biblyo.core.errors import BusinessError
from biblyo.core.i18n import _
from biblyo.modules.catalogue import completeness, forms, service
from biblyo.modules.catalogue.models import CatalogueDraft, Edition, Work
from biblyo.modules.catalogue.repository import EditionView, NoticeView
from biblyo.modules.catalogue.service import ContentInput, ContributorInput, EditionInput, IdentityInput

STEPS = tuple(completeness.STEPS)
FORM_STEPS = ("identification", "people", "publication", "identifiers", "description", "complements")
MAX_DRAFT = 20_000
#: Champs que chaque étape garde dans un brouillon (le jeton et les versions n'y vont pas).
DRAFT_FIELDS: dict[str, tuple[str, ...]] = {
    "identification": ("titre", "sous_titre", "titre_original", "type", "section", "public", "langue"),
    "people": (
        "serie",
        "tome",
        "numero_fascicule",
        "volume_periodique",
        "hors_serie",
        "contributeur_nom",
        "contributeur_role",
        "contributeur_choix",
        "contributeur_dates",
    ),
    "publication": (
        "editeur",
        "collection",
        "numero_collection",
        "mention_edition",
        "annee",
        "date_publication",
        "pages",
        "lieu",
        "imprimeur",
        # Formulaire compact (L11-N) : ses champs d'édition sont gardés avec la publication, sans changer cette étape
        "isbn",
        "titre_edition",
        "notes_edition",
    ),
    "identifiers": (),
    "description": ("resume", "categories", "genres", "mots_cles"),
    "complements": (
        "notes",
        "description_physique",
        "edition_contributeur_nom",
        "edition_contributeur_role",
        "edition_contributeur_choix",
        "edition_contributeur_dates",
    ),
}


def next_step(step: str) -> str:
    index = STEPS.index(step)
    return STEPS[min(index + 1, len(STEPS) - 1)]


def previous_step(step: str) -> str:
    return STEPS[max(STEPS.index(step) - 1, 0)]


# --- Valeurs actuelles, sous la forme des formulaires classiques -----------------------------------------------------
def _people(items: Any) -> tuple[ContributorInput, ...]:
    return tuple(ContributorInput(name=p.name, role=p.role, choice=str(p.agent_id), dates=p.dates or "") for p in items)


def identity_of(notice: NoticeView) -> IdentityInput:
    return IdentityInput(
        title=notice.title,
        document_type_id=notice.document_type.id,
        subtitle=notice.subtitle or "",
        original_title=notice.original_title or "",
        section_id=notice.section.id if notice.section else None,
        audience=notice.audience or "",
        contributors=_people(notice.contributors),
    )


def edition_of(edition: EditionView) -> EditionInput:
    return EditionInput(
        isbn=None,  # l'assistant ne touche jamais aux ISBN par ce chemin : étape « Identifiants »
        publisher=edition.publisher.label if edition.publisher else "",
        collection=edition.collection.label if edition.collection else "",
        collection_number=edition.collection_number or "",
        year=str(edition.year) if edition.year else "",
        date=edition.date or "",
        statement=edition.statement or "",
        language=edition.language,
        pages=str(edition.pages) if edition.pages else "",
        physical_note=edition.physical_note or "",
        title_variant=edition.title_variant or "",
        notes=edition.notes or "",
        contributors=_people(edition.contributors),
        issue_number=edition.issue_number or "",
        issue_volume=edition.issue_volume or "",
        special_issue=edition.special_issue or "",
        publication_place=edition.publication_place or "",
        printer=edition.printer or "",
    )


def content_of(notice: NoticeView) -> ContentInput:
    return ContentInput(
        summary=notice.summary or "",
        notes=notice.notes or "",
        # Les étiquettes propres seulement : les héritées de la série ne deviennent jamais propres (complément L11)
        categories=", ".join(notice.own_categories),
        genres=", ".join(notice.own_genres),
        keywords=", ".join(notice.own_keywords),
    )


def _given(form: FormData, name: str, current: str) -> str:
    return forms.first(form, name) if name in form else current


# --- Enregistrement d'une étape --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Saved:
    work_id: int
    step: str


def save_step(database: Database, notice: NoticeView, step: str, form: FormData, user_id: int | None) -> None:
    """Applique une étape par les fonctions des formulaires classiques. Les versions attendues viennent du formulaire :
    une notice modifiée entre-temps par quelqu'un d'autre est refusée (`ConflictError`), rien n'est écrasé."""
    if step not in FORM_STEPS:
        raise BusinessError(_("Cette étape n’existe pas."))
    work_version = forms.form_version(form)
    edition_version = forms.optional_int(forms.first(form, "version_edition"))
    edition = notice.primary
    with database.session(write=True) as session:
        work = session.get(Work, notice.id)
        record = session.get(Edition, edition.id)
        if work is None or record is None:
            raise BusinessError(_("Cette fiche n’existe plus."))
        if work_version is not None and work.version != work_version:
            raise service.ConflictError(service.CONFLICT_MESSAGE)
        if edition_version is not None and record.version != edition_version:
            raise service.ConflictError(service.CONFLICT_MESSAGE)
        identity = identity_of(notice)
        current_edition = edition_of(edition)
        if step == "identification":
            identity = replace(
                identity,
                title=_given(form, "titre", identity.title),
                subtitle=_given(form, "sous_titre", identity.subtitle),
                original_title=_given(form, "titre_original", identity.original_title),
                document_type_id=forms.optional_int(_given(form, "type", str(identity.document_type_id))),
                section_id=forms.optional_int(_given(form, "section", str(identity.section_id or ""))),
                audience=_given(form, "public", identity.audience),
            )
            service.apply_identity(session, work, identity, user_id)
            language = _given(form, "langue", current_edition.language)
            if language != current_edition.language:
                service.apply_edition_fields(session, record, replace(current_edition, language=language), user_id)
        elif step == "people":
            if any(name.startswith("contributeur_") for name in form):
                identity = replace(identity, contributors=forms.contributors_from(form, forms.WORK_PREFIX))
                service.apply_identity(session, work, identity, user_id)
            if "serie" in form:
                series = service.SeriesInput(title=forms.first(form, "serie"), volume=forms.first(form, "tome"))
                service.apply_series(session, work, series, user_id)
            changes: dict[str, Any] = {
                key: forms.first(form, name)
                for key, name in (
                    ("issue_number", "numero_fascicule"),
                    ("issue_volume", "volume_periodique"),
                    ("special_issue", "hors_serie"),
                )
                if name in form
            }
            if changes:
                service.apply_edition_fields(session, record, replace(current_edition, **changes), user_id)
        elif step == "publication":
            changes = {
                key: forms.first(form, name)
                for key, name in (
                    ("publisher", "editeur"),
                    ("collection", "collection"),
                    ("collection_number", "numero_collection"),
                    ("statement", "mention_edition"),
                    ("year", "annee"),
                    ("date", "date_publication"),
                    ("pages", "pages"),
                    ("publication_place", "lieu"),
                    ("printer", "imprimeur"),
                )
                if name in form
            }
            service.apply_edition_fields(session, record, replace(current_edition, **changes), user_id)
        elif step == "description":
            content = content_of(notice)
            content = replace(
                content,
                summary=_given(form, "resume", content.summary),
                categories=_given(form, "categories", content.categories),
                genres=_given(form, "genres", content.genres),
                keywords=_given(form, "mots_cles", content.keywords),
            )
            service.apply_content(session, work, content, user_id)
        elif step == "complements":
            if "notes" in form:
                service.apply_content(
                    session, work, replace(content_of(notice), notes=forms.first(form, "notes")), user_id
                )
            if "description_physique" in form:
                service.apply_edition_fields(
                    session,
                    record,
                    replace(current_edition, physical_note=forms.first(form, "description_physique")),
                    user_id,
                )
        session.execute(
            delete(CatalogueDraft).where(
                CatalogueDraft.work_id == notice.id, CatalogueDraft.user_id == user_id, CatalogueDraft.step == step
            )
        )
        from biblyo.core import audit

        audit.record(
            session, "work.update", "work", notice.id, user_id=user_id, details={"section": "assistant", "etape": step}
        )


# --- Brouillons ------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Draft:
    step: str
    values: dict[str, Any]
    updated_at: str
    stale: bool  # la notice a changé depuis


def put_draft(database: Database, work_id: int, step: str, form: FormData, user_id: int) -> None:
    """Met de côté la saisie d'une étape, sans rien appliquer à la notice."""
    if step not in FORM_STEPS:
        raise BusinessError(_("Cette étape n’existe pas."))
    values = {name: form.getlist(name) for name in DRAFT_FIELDS[step] if name in form}
    data = json.dumps(values, ensure_ascii=False)
    if len(data) > MAX_DRAFT:
        raise BusinessError(_("Cette saisie est trop longue pour être mise de côté."))
    with database.session(write=True) as session:
        work = session.get(Work, work_id)
        if work is None:
            raise BusinessError(_("Cette fiche n’existe plus."))
        row = session.scalar(
            select(CatalogueDraft).where(
                CatalogueDraft.work_id == work_id, CatalogueDraft.user_id == user_id, CatalogueDraft.step == step
            )
        )
        if row is None:
            row = CatalogueDraft(
                work_id=work_id, user_id=user_id, step=step, data=data, work_version=work.version, updated_at=now_iso()
            )
            session.add(row)
        row.data, row.work_version, row.updated_at = data, work.version, now_iso()


def drafts_of(database: Database, work_id: int, user_id: int | None) -> dict[str, Draft]:
    if user_id is None:
        return {}
    with database.session() as session:
        version = session.scalar(select(Work.version).where(Work.id == work_id))
        return {
            row.step: Draft(row.step, json.loads(row.data), row.updated_at, row.work_version != version)
            for row in session.scalars(
                select(CatalogueDraft).where(CatalogueDraft.work_id == work_id, CatalogueDraft.user_id == user_id)
            )
        }


def drop_draft(database: Database, work_id: int, step: str, user_id: int) -> None:
    with database.session(write=True) as session:
        session.execute(
            delete(CatalogueDraft).where(
                CatalogueDraft.work_id == work_id, CatalogueDraft.user_id == user_id, CatalogueDraft.step == step
            )
        )


def opening_step(quality: completeness.Result, drafts: dict[str, Draft]) -> str:
    """Où l'assistant s'ouvre : une saisie mise de côté d'abord, sinon le manque le plus lourd."""
    for step in STEPS:
        if step in drafts:
            return step
    return quality.first_step


def draft_values(draft: Draft | None) -> dict[str, Any]:
    """Les valeurs d'un brouillon, à la manière de `forms.form_values` (une valeur simple par champ)."""
    if draft is None:
        return {}
    return {name: values[0] if len(values) == 1 else values for name, values in draft.values.items() if values}
