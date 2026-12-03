# SPDX-License-Identifier: EUPL-1.2
"""Lot L10 : routes des dates bibliographiques, des identifiants, de l'assistant de saisie et de l'aperçu des
exemplaires. Elles s'inscrivent sur le routeur du catalogue et reprennent ses aides (droits, rendu, fiche)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import func, select
from starlette.datastructures import FormData, UploadFile

from biblyo.core.errors import BusinessError, FormErrors
from biblyo.core.i18n import _
from biblyo.core.security.sessions import AuthContext
from biblyo.modules.catalogue import forms, routes_fiche
from biblyo.modules.catalogue import repository as repo
from biblyo.modules.catalogue.models import Edition, Work
from biblyo.modules.catalogue.routes import (
    CanEdit,
    CanView,
    Form,
    _choices,
    _go_with_flash,
    _notice_page,
    _render,
    router,
)
from biblyo.modules.catalogue.service import ConflictError


# === Dates, identifiants, assistant de saisie, aperçu des exemplaires ================================================
def metadata_context(session: Any, notice: repo.NoticeView) -> dict[str, Any]:
    """Ce que les sections « Dates », « Identifiants », la qualité et l'assistant lisent, pour une notice."""
    from biblyo.modules.catalogue import bibliodates, documents, metadata

    chronology = metadata.chronology(session, notice.id)
    targets: list[tuple[str, str]] = [("work", _("L’œuvre (toutes éditions)"))]
    targets += [(f"edition:{edition_id}", label) for edition_id, label in chronology.editions]
    targets += [(f"copy:{copy_id}", label) for copy_id, label in chronology.copies]

    def identifier_options(profile: str) -> list[tuple[str, str]]:
        relevant = documents.RELEVANT.get(profile, ())
        ordered = [*relevant, *(code for code in documents.INPUT_SCHEMES if code not in relevant)]
        return [("", _("Choisir…"))] + [(code, str(documents.INPUT_SCHEMES[code])) for code in ordered]

    principal = {
        item.owner_id: item.display
        for group in chronology.groups
        if group.kind == "publication"
        for item in group.dates
        if item.scope == "edition" and item.is_legacy_mirror
    }
    return {
        "chronology": chronology,
        "principal_dates": principal,
        "panels": metadata.identifier_panels(session, notice.profile, [item.id for item in notice.editions]),
        "date_targets": targets,
        "default_target": f"edition:{notice.primary.id}",
        "date_kinds": [(code, label) for code, (label, _scope) in bibliodates.KINDS.items()],
        "precision_options": list(bibliodates.PRECISIONS.items()),
        "month_options": [("", "—")] + [(str(i + 1), name) for i, name in enumerate(bibliodates.MONTHS)],
        "quarter_options": [("", "—")] + [(str(i + 1), name) for i, name in enumerate(bibliodates.QUARTERS)],
        "qualifier_options": [("exact", _("Sans indication (date certaine)"))]
        + [(code, label) for code, label in bibliodates.QUALIFIERS.items() if code != "exact"],
        "basis_options": [("", _("Sans objet (pas un dépôt légal)")), *bibliodates.LEGAL_DEPOSIT_BASES.items()],
        "status_options": list(documents.STATUSES.items()),
        "identifier_options": identifier_options,
        "profile_labels": dict(documents.PROFILES),
    }


def _date_input(form: FormData) -> Any:
    from biblyo.modules.catalogue.metadata import DateInput

    return DateInput(
        kind=forms.first(form, "type_date"),
        precision=forms.first(form, "precision") or "year",
        year=forms.first(form, "annee"),
        month=forms.first(form, "mois"),
        day=forms.first(form, "jour"),
        quarter=forms.first(form, "trimestre"),
        end_year=forms.first(form, "annee_fin"),
        text=forms.first(form, "texte"),
        qualifier=forms.first(form, "qualificatif") or "exact",
        custom_label=forms.first(form, "libelle_date"),
        legal_deposit_basis=forms.first(form, "base_depot"),
        source=forms.first(form, "source_date"),
        note=forms.first(form, "note_date"),
    )


def _assistant_return(form: FormData) -> str:
    """« assistant:<étape> » : la réponse est l'étape de l'assistant plutôt que la fiche."""
    value = forms.first(form, "retour")
    return value.split(":", 1)[1] if value.startswith("assistant:") else ""


@router.post("/catalogue/notices/{work_id}/dates", include_in_schema=False)
def add_date(request: Request, work_id: int, auth: CanEdit, form: Form) -> Response:
    from biblyo.modules.catalogue import metadata

    target = forms.first(form, "cible")
    scope, _sep, raw = target.partition(":")
    owner = work_id if scope == "work" else forms.optional_int(raw)
    step = _assistant_return(form)
    try:
        if scope not in ("work", "edition", "copy") or owner is None:
            raise FormErrors({"cible": _("Choisissez ce que la date concerne.")})
        with request.app.state.database.session() as session:
            if metadata._owner_work(session, scope, owner).id != work_id:
                raise HTTPException(status_code=404)
        metadata.add_date(request.app.state.database, scope, owner, _date_input(form), auth.user_id)
    except FormErrors as exc:
        if step:
            return _assistant_page(
                request, work_id, step, auth, date_errors=exc.fields, date_values=forms.form_values(form), status=400
            )
        return _notice_page(
            request, work_id, tab="notice", errors=exc.fields, form=form, status=400, open_form="nouvelle"
        )
    except BusinessError as exc:
        return _notice_page(request, work_id, tab="notice", message=exc.message, status=400)
    if step:
        return _assistant_page(request, work_id, step, auth, saved_message=_("La date a été ajoutée."))
    return _go_with_flash(request, f"/catalogue/notices/{work_id}?onglet=notice#sec-dates", "date_added")


def _work_of_date(request: Request, date_id: int) -> int:
    from biblyo.modules.catalogue import metadata
    from biblyo.modules.catalogue.models import BibliographicDate

    with request.app.state.database.session() as session:
        row = session.get(BibliographicDate, date_id)
        if row is None:
            raise HTTPException(status_code=404)
        scope, owner = metadata._scope_of_row(row)
        return metadata._owner_work(session, scope, owner).id


@router.post("/catalogue/dates/{date_id}", include_in_schema=False)
def update_date(request: Request, date_id: int, auth: CanEdit, form: Form) -> Response:
    from biblyo.modules.catalogue import metadata

    work_id = _work_of_date(request, date_id)
    try:
        metadata.update_date(
            request.app.state.database, date_id, _date_input(form), forms.form_version(form), auth.user_id
        )
    except FormErrors as exc:
        return _notice_page(
            request, work_id, tab="notice", errors=exc.fields, form=form, status=400, open_form=str(date_id)
        )
    except ConflictError as exc:
        return _notice_page(request, work_id, tab="notice", message=exc.message, status=409)
    except BusinessError as exc:
        return _notice_page(request, work_id, tab="notice", message=exc.message, status=400)
    return _go_with_flash(request, f"/catalogue/notices/{work_id}?onglet=notice#sec-dates", "date_updated")


@router.post("/catalogue/dates/{date_id}/supprimer", include_in_schema=False)
def delete_date(request: Request, date_id: int, auth: CanEdit) -> Response:
    from biblyo.modules.catalogue import metadata

    work_id = _work_of_date(request, date_id)
    try:
        metadata.delete_date(request.app.state.database, date_id, auth.user_id)
    except BusinessError as exc:
        return _notice_page(request, work_id, tab="notice", message=exc.message, status=400)
    return _go_with_flash(request, f"/catalogue/notices/{work_id}?onglet=notice#sec-dates", "date_deleted")


def _work_of_edition(request: Request, edition_id: int) -> int:
    with request.app.state.database.session() as session:
        work_id = session.scalar(select(Edition.work_id).where(Edition.id == edition_id))
    if work_id is None:
        raise HTTPException(status_code=404)
    return int(work_id)


@router.post("/catalogue/editions/{edition_id}/identifiants", include_in_schema=False)
def add_identifier(request: Request, edition_id: int, auth: CanEdit, form: Form) -> Response:
    from biblyo.modules.catalogue import metadata

    work_id = _work_of_edition(request, edition_id)
    step = _assistant_return(form)
    data = metadata.IdentifierInput(
        family=forms.first(form, "famille"),
        value=forms.first(form, "valeur_identifiant"),
        label=forms.first(form, "libelle_identifiant"),
        note=forms.first(form, "note_identifiant"),
    )
    try:
        metadata.add_identifier(request.app.state.database, edition_id, data, auth.user_id)
    except FormErrors as exc:
        if step:
            return _assistant_page(
                request, work_id, step, auth, ident_errors=exc.fields, ident_values=forms.form_values(form), status=400
            )
        return _notice_page(
            request,
            work_id,
            tab="notice",
            edition_id=edition_id,
            errors=exc.fields,
            form=form,
            status=400,
            open_form=f"ident:{edition_id}",
        )
    except BusinessError as exc:
        return _notice_page(request, work_id, tab="notice", message=exc.message, status=400)
    if step:
        return _assistant_page(request, work_id, step, auth, saved_message=_("L’identifiant a été ajouté."))
    return _go_with_flash(
        request,
        f"/catalogue/notices/{work_id}?onglet=notice&edition={edition_id}#sec-identifiants-{edition_id}",
        "identifier_added",
    )


@router.post("/catalogue/identifiants/{identifier_id}/supprimer", include_in_schema=False)
def remove_identifier(request: Request, identifier_id: int, auth: CanEdit) -> Response:
    from biblyo.modules.catalogue import metadata
    from biblyo.modules.catalogue.models import EditionIdentifier

    with request.app.state.database.session() as session:
        edition_id = session.scalar(select(EditionIdentifier.edition_id).where(EditionIdentifier.id == identifier_id))
    if edition_id is None:
        raise HTTPException(status_code=404)
    work_id = _work_of_edition(request, edition_id)
    metadata.remove_identifier(request.app.state.database, identifier_id, auth.user_id)
    return _go_with_flash(
        request,
        f"/catalogue/notices/{work_id}?onglet=notice&edition={edition_id}#sec-identifiants-{edition_id}",
        "identifier_removed",
    )


@router.post("/catalogue/editions/{edition_id}/identifiants/etat", include_in_schema=False)
def identifier_status(request: Request, edition_id: int, auth: CanEdit, form: Form) -> Response:
    from biblyo.modules.catalogue import metadata

    work_id = _work_of_edition(request, edition_id)
    step = _assistant_return(form)
    try:
        metadata.set_identifier_status(
            request.app.state.database,
            edition_id,
            forms.first(form, "famille"),
            forms.first(form, "etat"),
            forms.first(form, "note"),
            auth.user_id,
        )
    except BusinessError as exc:
        if step:
            return _assistant_page(request, work_id, step, auth, message=exc.message, status=400)
        return _notice_page(request, work_id, tab="notice", message=exc.message, status=400)
    if step:
        return _assistant_page(
            request, work_id, step, auth, saved_message=_("L’état de l’identifiant a été enregistré.")
        )
    return _go_with_flash(
        request,
        f"/catalogue/notices/{work_id}?onglet=notice&edition={edition_id}#sec-identifiants-{edition_id}",
        "identifier_status",
    )


STEP_STATE_LABELS = {
    "done": _("terminée"),
    "incomplete": _("incomplète"),
    "to_check": _("à vérifier"),
    "na": _("rien à renseigner pour ce document"),
}


def _assistant_page(
    request: Request,
    work_id: int,
    step: str,
    auth: AuthContext,
    *,
    errors: dict[str, str] | None = None,
    values: dict[str, Any] | None = None,
    message: str = "",
    saved_message: str = "",
    date_errors: dict[str, str] | None = None,
    date_values: dict[str, Any] | None = None,
    ident_errors: dict[str, str] | None = None,
    ident_values: dict[str, Any] | None = None,
    status: int = 200,
) -> HTMLResponse:
    from biblyo.modules.catalogue import assistant, completeness

    database = request.app.state.database
    drafts = assistant.drafts_of(database, work_id, auth.user_id)
    with database.session() as session:
        notice = repo.load_notice(session, work_id)
        if notice is None:
            raise HTTPException(status_code=404)
        quality = notice.quality
        if step not in assistant.STEPS:
            step = assistant.opening_step(quality, drafts)
        draft = drafts.get(step)
        current = {
            **forms.identity_values(notice),
            **forms.series_values(notice),
            **forms.content_values(notice),
            **forms.edition_values(notice.primary),
        }
        filled = values if values is not None else {**current, **assistant.draft_values(draft)}
        rows = (
            forms.rows_from_form(session, _as_form(values), forms.WORK_PREFIX)
            if values is not None
            else forms.rows_from_people(session, notice.contributors)
        )
        context: dict[str, Any] = {
            "notice": notice,
            "quality": quality,
            "profile": notice.profile,
            "step": step,
            "step_label": dict(completeness.steps_for(notice.profile))[step],
            "steps": [
                (code, label, quality.step_state(code)) for code, label in completeness.steps_for(notice.profile)
            ],
            "step_codes": list(assistant.STEPS),
            "step_state_labels": STEP_STATE_LABELS,
            "form_steps": assistant.FORM_STEPS,
            "next": assistant.next_step(step),
            "prev_step": assistant.previous_step(step),
            "values": filled,
            "errors": errors or {},
            "rows": rows,
            "message": message,
            "saved_message": saved_message,
            "draft": draft if values is None else None,
            "drafts": drafts,
            "date_errors": date_errors or {},
            "date_values": date_values or {"cible": f"edition:{notice.primary.id}"},
            "ident_errors": ident_errors or {},
            "ident_values": ident_values or {},
            "copies": [item for item in notice.copies if not item.is_gone],
            "dialog": bool(request.headers.get("HX-Request")),
            # Changer de tome dans l'assistant, distinct des étapes (L11-N3)
            "tomes": routes_fiche.build_nav(
                session, work_id, routes_fiche.Context.read(request.query_params), auth.user_id, target="assistant"
            ),
            **metadata_context(session, notice),
            **_choices(
                session, keep_type=notice.document_type.id, keep_section=notice.section.id if notice.section else None
            ),
        }
    template = "catalogue/fragments/assistant.html" if context["dialog"] else "catalogue/pages/assistant.html"
    return _render(request, template, context, status)


def _as_form(values: dict[str, Any] | None) -> FormData:
    items: list[tuple[str, str | UploadFile]] = []
    for name, value in (values or {}).items():
        for item in value if isinstance(value, list) else [value]:
            items.append((name, str(item)))
    return FormData(items)


@router.get("/catalogue/notices/{work_id}/assistant", include_in_schema=False)
def assistant_step(request: Request, work_id: int, auth: CanEdit, etape: Annotated[str, Query()] = "") -> HTMLResponse:
    return _assistant_page(request, work_id, etape, auth)


@router.post("/catalogue/notices/{work_id}/assistant/{step}", include_in_schema=False)
def assistant_save(request: Request, work_id: int, step: str, auth: CanEdit, form: Form) -> Response:
    from biblyo.modules.catalogue import assistant

    database = request.app.state.database
    if step not in assistant.FORM_STEPS:
        raise HTTPException(status_code=404)
    if forms.first(form, "action") == "brouillon":
        if auth.user_id is None:
            raise HTTPException(status_code=403)
        try:
            assistant.put_draft(database, work_id, step, form, auth.user_id)
        except BusinessError as exc:
            return _assistant_page(request, work_id, step, auth, message=exc.message, status=400)
        return _assistant_page(
            request,
            work_id,
            step,
            auth,
            saved_message=_(
                "Saisie mise de côté : rien n’a été appliqué à la notice. Elle vous sera "
                "proposée à la réouverture de l’assistant."
            ),
        )
    with database.session() as session:
        notice = repo.load_notice(session, work_id)
    if notice is None:
        raise HTTPException(status_code=404)
    try:
        assistant.save_step(database, notice, step, form, auth.user_id)
    except FormErrors as exc:
        return _assistant_page(
            request, work_id, step, auth, errors=exc.fields, values=forms.form_values(form), status=400
        )
    except ConflictError as exc:
        return _assistant_page(
            request, work_id, step, auth, message=exc.message, values=forms.form_values(form), status=409
        )
    except BusinessError as exc:
        return _assistant_page(request, work_id, step, auth, message=exc.message, status=400)
    from biblyo.modules.catalogue import completeness

    label = dict(completeness.steps_for(notice.profile))[step]
    return _assistant_page(
        request,
        work_id,
        assistant.next_step(step),
        auth,
        saved_message=_("Étape « {etape} » enregistrée.").format(etape=label),
    )


@router.post("/catalogue/notices/{work_id}/assistant/{step}/brouillon/abandonner", include_in_schema=False)
def assistant_drop_draft(request: Request, work_id: int, step: str, auth: CanEdit) -> HTMLResponse:
    from biblyo.modules.catalogue import assistant

    if auth.user_id is not None and step in assistant.FORM_STEPS:
        assistant.drop_draft(request.app.state.database, work_id, step, auth.user_id)
    return _assistant_page(request, work_id, step, auth, saved_message=_("Saisie mise de côté abandonnée."))


@router.get("/catalogue/notices/{work_id}/exemplaires/apercu", include_in_schema=False)
def copies_preview(request: Request, work_id: int, auth: CanView) -> HTMLResponse:
    """La liste des exemplaires physiques d'une carte (pictogramme « livres empilés ») : code, inventaire, état,
    disponibilité, emplacement. L'état physique n'est montré qu'avec le droit de voir le carnet d'état."""
    from biblyo.modules.catalogue import metadata
    from biblyo.modules.condition import care
    from biblyo.modules.condition import catalog as condition_catalog

    with request.app.state.database.session() as session:
        if session.get(Work, work_id) is None:
            raise HTTPException(status_code=404)
        lines = metadata.copy_lines(session, [work_id]).get(work_id, [])
        show_state = auth.can(condition_catalog.VIEW)
        healths = care.healths(session, [line.id for line in lines]) if show_state else {}
        editions = session.scalar(select(func.count()).select_from(Edition).where(Edition.work_id == work_id)) or 0
    return _render(
        request,
        "catalogue/fragments/copies_preview.html",
        {"lines": lines, "healths": healths, "show_state": show_state, "work_id": work_id, "editions": editions},
    )
