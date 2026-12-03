# SPDX-License-Identifier: EUPL-1.2
"""Modifications groupées (L11-K) et informations communes des séries (L11-J4).

Chaque lot suit trois écrans : le formulaire (avec la portée exacte), l'**aperçu obligatoire** (valeurs avant et
après, inchangés, exceptions et conflits, séries concernées et tomes non sélectionnés), la **confirmation explicite**,
puis le rapport (réussis, ignorés, refusés). La sélection est résolue à chaque écran, côté serveur ; les permissions
sont celles des routes et des services existants, vérifiées pour chaque élément."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from starlette.datastructures import FormData

from biblyo.core.errors import BusinessError, FormErrors
from biblyo.core.i18n import _
from biblyo.core.security.sessions import AuthContext
from biblyo.modules.catalogue import batch, batch_copies, forms, heritage, repo_options, runs, selection, volumes
from biblyo.modules.catalogue.models import Series
from biblyo.modules.catalogue.routes import CanEdit, CanView, Form, _go, _go_with_flash, _render, router
from biblyo.modules.catalogue.rules import AUDIENCES, SERIES_STATUSES


def _selection_error(request: Request, message: str, back: str) -> HTMLResponse:
    return _render(request, "catalogue/pages/selection_error.html", {"message": message, "back": back}, 400)


# --- Notices ------------------------------------------------------------------------------------------------------
def _lot_page(
    request: Request,
    auth: AuthContext,
    chosen: selection.Chosen,
    *,
    step: str = "form",
    plan: batch.Plan | None = None,
    report: batch.Report | None = None,
    errors: dict[str, str] | None = None,
    form: FormData | None = None,
    message: str = "",
    status: int = 200,
) -> HTMLResponse:
    with request.app.state.database.session() as session:
        scope = batch.plan(session, chosen.ids, batch.Request()) if plan is None and step == "form" else plan
        options = repo_options.batch_options(session)
    context: dict[str, Any] = {
        "chosen": chosen,
        "step": step,
        "plan": plan,
        "scope": scope,
        "report": report,
        "errors": errors or {},
        "values": forms.form_values(form) if form is not None else {},
        "lists": {name: forms.strings(form, name) for name in batch.TAG_FIELDS} if form is not None else {},
        "message": message,
        "modes": batch.MODES,
        "audience_options": list(AUDIENCES.items()),
        "tag_fields": batch.TAG_FIELDS,
        **options,
    }
    return _render(request, "catalogue/pages/lot.html", context, status)


@router.post("/catalogue/lot", include_in_schema=False)
def batch_works(request: Request, auth: CanEdit, form: Form) -> Response:
    """Un seul point d'entrée, trois temps : `etape` vide (formulaire), `apercu`, `appliquer`."""
    try:
        chosen = selection.resolve_works(request, auth, form)
    except BusinessError as exc:
        return _selection_error(request, exc.message, forms.first(form, "source") or "/catalogue")
    if forms.first(form, "action") == "completer":
        if auth.user_id is None:
            raise HTTPException(status_code=403)
        public_id = runs.create(
            request.app.state.database, auth.user_id, "work", chosen.label, chosen.ids, chosen.source
        )
        return _go(f"/catalogue/parcours/{public_id}")
    step = forms.first(form, "etape")
    if step not in ("apercu", "appliquer"):
        return _lot_page(request, auth, chosen, form=form)
    database = request.app.state.database
    with database.session() as session:
        try:
            wanted = batch.read_request(session, form)
        except FormErrors as exc:
            return _lot_page(request, auth, chosen, errors=exc.fields, form=form, status=400)
        plan = batch.plan(session, chosen.ids, wanted)
    if step == "apercu":
        return _lot_page(request, auth, chosen, step="preview", plan=plan, form=form)
    versions = selection.versions(forms.first(form, "versions"))
    scope = "filtre" if chosen.all_results else "selection"
    report = batch.apply(
        database, chosen.ids, wanted, versions, scope=scope, criteria=chosen.criteria, user_id=auth.user_id
    )
    return _lot_page(request, auth, chosen, step="report", plan=plan, report=report)


# --- Exemplaires ---------------------------------------------------------------------------------------------------
def _rights(auth: AuthContext) -> dict[str, bool]:
    return {name: auth.can(name) for name in ("condition.record", "holdings.edit", "holdings.withdraw")}


def _copies_lot_page(
    request: Request,
    auth: AuthContext,
    chosen: selection.Chosen,
    *,
    step: str = "form",
    plan: batch_copies.CopyPlan | None = None,
    report: batch_copies.CopyReport | None = None,
    errors: dict[str, str] | None = None,
    form: FormData | None = None,
    message: str = "",
    status: int = 200,
) -> HTMLResponse:
    from biblyo.modules.condition import care
    from biblyo.modules.holdings import rules as holding_rules

    rights = _rights(auth)
    context: dict[str, Any] = {
        "chosen": chosen,
        "step": step,
        "plan": plan,
        "report": report,
        "errors": errors or {},
        "values": forms.form_values(form) if form is not None else {},
        "message": message,
        "rights": rights,
        "care_options": [(code, care.ACTIONS[code]) for code in batch_copies.CARE],
        "status_options": [
            (code, label)
            for code, label in holding_rules.STATUS_ACTION_LABELS.items()
            if rights.get(holding_rules.STATUS_PERMISSIONS[code])
        ],
        "can_move": rights["holdings.edit"],
        "can_carnets": rights["condition.record"],
        "max_move": batch_copies.MAX_MOVE,
    }
    return _render(request, "catalogue/pages/lot_exemplaires.html", context, status)


@router.post("/catalogue/exemplaires/lot", include_in_schema=False)
def batch_copies_page(request: Request, auth: CanView, form: Form) -> Response:
    try:
        chosen = selection.resolve_copies(request, auth, form)
    except BusinessError as exc:
        return _selection_error(request, exc.message, forms.first(form, "source") or "/catalogue/exemplaires")
    action = forms.first(form, "action")
    if action == "deplacer":
        if not auth.can("holdings.edit"):
            raise HTTPException(status_code=403)
        if chosen.count > batch_copies.MAX_MOVE:
            message = _("Un déplacement groupé se prépare pour {n} exemplaires au plus : affinez la sélection.").format(
                n=batch_copies.MAX_MOVE
            )
            return _copies_lot_page(request, auth, chosen, message=message, status=400)
        return _go("/emplacements/deplacer-groupe?" + "&".join(f"exemplaire={item}" for item in chosen.ids))
    if action == "carnets":
        if not auth.can("condition.record") or auth.user_id is None:
            raise HTTPException(status_code=403)
        public_id = runs.create(
            request.app.state.database, auth.user_id, "copy", chosen.label, chosen.ids, chosen.source
        )
        return _go(f"/catalogue/exemplaires/parcours/{public_id}")
    step = forms.first(form, "etape")
    if step not in ("apercu", "appliquer") or action not in ("entretien", "statut"):
        return _copies_lot_page(request, auth, chosen)
    value = forms.first(form, "valeur")
    note = forms.first(form, "note")
    try:
        batch_copies.check(action, value, note, _rights(auth))
    except FormErrors as exc:
        return _copies_lot_page(request, auth, chosen, errors=exc.fields, form=form, status=400)
    except BusinessError as exc:
        return _copies_lot_page(request, auth, chosen, message=exc.message, form=form, status=403)
    database = request.app.state.database
    with database.session() as session:
        plan = batch_copies.plan(session, chosen.ids, action, value, note)
    if step == "apercu":
        return _copies_lot_page(request, auth, chosen, step="preview", plan=plan, form=form)
    from biblyo.modules.condition.service import Actor

    versions = selection.versions(forms.first(form, "versions"))
    actor = Actor(auth.user_id, frozenset(name for name, ok in _rights(auth).items() if ok))
    report = batch_copies.apply(
        database,
        chosen.ids,
        action,
        value,
        note,
        versions,
        actor=actor,
        user_id=auth.user_id,
        scope="filtre" if chosen.all_results else "selection",
    )
    return _copies_lot_page(request, auth, chosen, step="report", plan=plan, report=report)


@router.get("/catalogue/exemplaires/parcours/{public_id}", include_in_schema=False)
def open_copies_run(request: Request, public_id: str, auth: CanView) -> Response:
    """Les carnets d'état d'une sélection, l'un après l'autre (« Compléter le suivant »)."""
    position = request.query_params.get("rang", "1")
    with request.app.state.database.session() as session:
        run = runs.load(session, public_id, auth.user_id)
    if run is None or run.entity != "copy" or not run.items:
        raise HTTPException(status_code=404)
    index = int(position) - 1 if position.isdigit() and 0 < int(position) <= len(run.items) else 0
    return _go(f"/exemplaires/{run.items[index]}/etat?parcours={public_id}")


# --- Informations communes d'une série (L11-J4) ------------------------------------------------------------------
def _series_info(form: FormData) -> heritage.SeriesInfo:
    chosen = forms.strings(form, "categories_choix")
    typed = heritage.split_categories(forms.first(form, "categories_nouvelles"))
    return heritage.SeriesInfo(
        title=forms.first(form, "titre"),
        status=forms.first(form, "etat") or "unknown",
        notes=forms.first(form, "notes"),
        summary=forms.first(form, "resume"),
        audience=forms.first(form, "public"),
        categories=tuple(dict.fromkeys([*chosen, *typed])),
    )


def _series_info_page(
    request: Request,
    series_id: int,
    *,
    info: heritage.SeriesInfo | None = None,
    plan: heritage.SeriesPlan | None = None,
    align: set[int] | None = None,
    errors: dict[str, str] | None = None,
    message: str = "",
    status: int = 200,
) -> HTMLResponse:
    with request.app.state.database.session() as session:
        series = session.get(Series, series_id)
        if series is None:
            raise HTTPException(status_code=404)
        current = heritage.series_tag_ids(session, [series_id]).get(series_id, set())
        categories = repo_options.categories(session)
        labels = [label for tag_id, label in categories if tag_id in current]
        if info is None:
            info = heritage.SeriesInfo(
                title=series.title,
                status=series.status,
                notes=series.notes or "",
                summary=series.summary or "",
                audience=series.audience or "",
                categories=tuple(labels),
            )
        survey = heritage.survey(session, [series_id]) if not series.audience else []
        exceptions = heritage.exceptions_of(session, series_id)
        order = volumes.series_order(session, series_id)
    context = {
        "series": series,
        "info": info,
        "plan": plan,
        "align": align or set(),
        "errors": errors or {},
        "message": message,
        "status_options": list(SERIES_STATUSES.items()),
        "audience_options": [("", _("Non défini pour la série")), *AUDIENCES.items()],
        "category_options": categories,
        "chosen_categories": set(info.categories),
        "survey": survey[0] if survey else None,
        "exceptions": exceptions,
        "volume_count": len(order.entries) if order else 0,
        "cases": heritage.CASES,
    }
    return _render(request, "catalogue/pages/series_info.html", context, status)


@router.get("/catalogue/series/{series_id}/informations", include_in_schema=False)
def series_info_page(request: Request, series_id: int, _auth: CanEdit) -> HTMLResponse:
    proposal = request.query_params.get("public", "")
    if proposal in AUDIENCES:
        with request.app.state.database.session() as session:
            series = session.get(Series, series_id)
            if series is None:
                raise HTTPException(status_code=404)
            current = heritage.series_tag_ids(session, [series_id]).get(series_id, set())
            labels = tuple(label for tag_id, label in repo_options.categories(session) if tag_id in current)
            info = heritage.SeriesInfo(
                series.title, series.status, series.notes or "", series.summary or "", proposal, labels
            )
        return _series_info_page(request, series_id, info=info)
    return _series_info_page(request, series_id)


@router.post("/catalogue/series/{series_id}/informations", include_in_schema=False)
def series_info_save(request: Request, series_id: int, auth: CanEdit, form: Form) -> Response:
    database = request.app.state.database
    info = _series_info(form)
    align = {int(value) for value in forms.strings(form, "aligner") if value.isdigit() and len(value) < 10}
    confirm = forms.first(form, "etape") == "confirmer"
    if forms.first(form, "etape") == "modifier":  # retour au formulaire depuis l'aperçu, saisie gardée
        return _series_info_page(request, series_id, info=info, align=align)
    try:
        with database.session() as session:
            plan = heritage.plan_series(session, series_id, info, align)
    except BusinessError:
        raise HTTPException(status_code=404) from None
    if plan.errors:
        return _series_info_page(request, series_id, info=info, errors=plan.errors, status=400)
    if not confirm and plan.needs_preview:
        return _series_info_page(request, series_id, info=info, plan=plan, align=align)
    try:
        heritage.apply_series(
            database,
            series_id,
            info,
            align=align,
            expected=forms.first(form, "empreinte") if confirm else None,
            user_id=auth.user_id,
        )
    except heritage.StaleSeriesPlan as exc:
        with database.session() as session:
            fresh = heritage.plan_series(session, series_id, info, align)
        return _series_info_page(
            request, series_id, info=info, plan=fresh, align=align, message=exc.message, status=409
        )
    except FormErrors as exc:
        return _series_info_page(request, series_id, info=info, errors=exc.fields, status=400)
    return _go_with_flash(request, f"/catalogue/series/{series_id}", "series_info_updated")


@router.get("/catalogue/harmonisation/public", include_in_schema=False)
def audience_survey(request: Request, _auth: CanEdit) -> HTMLResponse:
    """Séries sans public défini : celles dont les tomes s'accordent (à proposer) et celles en conflit (à trancher).
    Rien n'est écrit ici : chaque adoption passe par l'aperçu de sa série."""
    with request.app.state.database.session() as session:
        found = heritage.survey(session)
    context = {
        "uniform": [item for item in found if item.is_uniform],
        "conflicts": [item for item in found if item.is_conflict],
    }
    return _render(request, "catalogue/pages/harmonisation.html", context)
