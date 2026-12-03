# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état : écrans (lot L9-B).

- `/exemplaires/{id}/etat` : le carnet d'un exemplaire (état, anomalies sur le livre illustré, chronologie) ;
- `/etat/constats/{id}` : un constat, éditable tant qu'il est brouillon, figé ensuite (correction = révision) ;
- `/etat/comptoir/{exemplaire}` et `/etat/constats/{id}/pret` : le constat de départ préparé au comptoir, validé avec
  le prêt dans sa transaction ;
- `/etat/retour/{exemplaire}` : la comparaison au retour, et les quatre issues (aucun changement, modification,
  réparation, réserve) ; en contrôle obligatoire, le retour n'est enregistré qu'avec le constat ;
- `/etat/referentiel` : le référentiel des anomalies et les réglages.

Toute route exige un droit `condition.*` ; le lecteur d'un prêt ne s'affiche qu'avec `circulation.history`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import parse_qs, quote, urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from starlette.datastructures import FormData, UploadFile
from starlette.exceptions import HTTPException

from biblyo.core import flash
from biblyo.core.back import safe_return
from biblyo.core.clock import now_iso
from biblyo.core.errors import BusinessError, FormErrors, PermissionDenied
from biblyo.core.i18n import _
from biblyo.core.media import MAX_UPLOAD_BYTES, check_image, resolve_media_path
from biblyo.core.permissions import require
from biblyo.core.security.sessions import AuthContext
from biblyo.modules.catalogue.rules import COPY_STATUSES
from biblyo.modules.circulation import repository as loans_repo
from biblyo.modules.circulation import service as circulation
from biblyo.modules.circulation.models import Loan
from biblyo.modules.circulation.service import LoanRefused
from biblyo.modules.holdings import service as holdings

from . import care, carnet, catalog, illustration, scene, service, views
from .models import ConditionPhoto, ConditionReport

router = APIRouter()

CanView = Annotated[AuthContext, require(catalog.VIEW)]
CanRecord = Annotated[AuthContext, require(catalog.RECORD)]
CanCorrect = Annotated[AuthContext, require(catalog.CORRECT)]
CanManage = Annotated[AuthContext, require(catalog.MANAGE)]
EDITOR = "condition/fragments/editor.html"
RETURN_PANEL = "condition/fragments/return_panel.html"
VOCABULARY: dict[str, Any] = {
    "catalog_changes": catalog.CHANGES,
    "catalog_severities": catalog.SEVERITIES,
    "catalog_overall": {code: label for code, label in catalog.OVERALL.items() if code != "not_assessed"},
    "catalog_positions": catalog.POSITIONS,
}


async def _read_form(request: Request) -> FormData:
    return await request.form()


Form = Annotated[FormData, Depends(_read_form)]


def _render(request: Request, template: str, context: dict[str, Any], status: int = 200) -> HTMLResponse:
    response: HTMLResponse = request.app.state.templates.render(request, template, context, status_code=status)
    return response


def _go(request: Request, path: str, code: str) -> Response:
    response = RedirectResponse(path, status_code=303)
    flash.set_flash(response, code, request.app.state.settings)
    return response


def _text(form: FormData, name: str, limit: int = 80) -> str:
    value = form.get(name)
    return value.strip()[:limit] if isinstance(value, str) else ""


def _int(text: str) -> int | None:
    return int(text) if text.isdecimal() and len(text) < 10 else None


def actor_of(auth: AuthContext) -> service.Actor:
    return service.Actor(auth.user_id, auth.permissions)


def _loan_actor(auth: AuthContext) -> circulation.Actor:
    from biblyo.modules.circulation.routes import actor_of as loan_actor

    return loan_actor(auth)


def _media(request: Request) -> Path:
    return Path(request.app.state.settings.media_dir)


def _hx(request: Request) -> bool:
    return bool(request.headers.get("HX-Request"))


# --- Le carnet d'un exemplaire ------------------------------------------------------------------------------------
def _book(marks: list[illustration.Mark], *, interactive: bool, prefix: str, focus: str = "") -> dict[str, Any]:
    """Les huit vues du livre, prêtes pour le gabarit : onglets, dessins, et la vue à montrer d'abord."""
    first = focus or next((illustration.view_of_zone(mark.zone) for mark in marks), "front")
    return {
        "prefix": prefix,
        "tabs": illustration.views_with_marks(marks),
        "svgs": {code: illustration.book_svg(code, marks, interactive=interactive) for code in illustration.VIEWS},
        "first": first,
        "interactive": interactive,
        "legend": [
            (illustration.legend_svg(code), label)
            for code, label in (
                ("existing", _("déjà connue")), ("new", _("nouvelle")), ("worsened", _("aggravée")),
                ("improved", _("atténuée")),
            )
            if any(mark.change == code for mark in marks) or code in ("existing", "new", "worsened")
        ] if marks else [],
    }  # fmt: skip


# --- Déclaration en quatre étapes sur le livre en 3D (lot L11-O) ------------------------------------------------------
def _back(request: Request, form: FormData | None = None) -> str:
    """La liste d'où l'on vient (« Tous les exemplaires », une sélection…), gardée du carnet au constat et à sa
    validation : dans le formulaire, l'adresse, ou la page d'où htmx envoie la demande."""
    value = form.get("retour") if form is not None else None
    if not isinstance(value, str) or not value:
        value = request.query_params.get("retour", "")
    if not value:
        current = urlsplit(request.headers.get("HX-Current-URL", ""))
        value = (parse_qs(current.query).get("retour") or [""])[0]
    return safe_return(value)


def _with_back(path: str, back: str) -> str:
    if not back:
        return path
    base, _sep, anchor = path.partition("#")
    joined = f"{base}{'&' if '?' in base else '?'}retour={quote(back, safe='')}"
    return f"{joined}#{anchor}" if anchor else joined


def _many(form: FormData, name: str, limit: int, count: int) -> list[str]:
    found = [value.strip()[:limit] for value in form.getlist(name) if isinstance(value, str) and value.strip()]
    return list(dict.fromkeys(found))[:count]


def _raw(form: FormData, name: str, limit: int) -> str:
    """Une saisie gardée entière (jusqu'à `limit`) : une liste de pages coupée en silence changerait de sens."""
    value = form.get(name)
    return value.strip()[:limit] if isinstance(value, str) else ""


def _posted(form: FormData | None) -> dict[str, Any]:
    """La déclaration telle que saisie : pour l'enregistrer, et pour la rendre intacte si elle est refusée. Chaque
    anomalie cochée a ses propres champs (`gravite_<code>`, `suite_<code>`, `pages_<code>`, `commentaire_<code>`,
    `zones_<code>`) ; à défaut, les valeurs communes de l'envoi (`gravite`, `suite`, `commentaire`) s'appliquent."""
    if form is None:
        return {"zones": [], "anomalies": [], "items": {}, "positions": {}, "action": ""}
    zones = _many(form, "zones", 40, 80)
    defects = _many(form, "anomalies", 60, 60)
    shared = {
        "gravite": _text(form, "gravite", 20) or "minor",
        "suite": _text(form, "suite", 20),
        "commentaire": _text(form, "commentaire", service.MAX_COMMENT),
    }
    items: dict[str, dict[str, Any]] = {}
    for code in defects:
        listed = f"zones_{code}_liste" in form  # la carte de l'anomalie montrait ses parties : elles font foi
        items[code] = {
            "zones": _many(form, f"zones_{code}", 40, 80) if listed else None,
            "pages": _raw(form, f"pages_{code}", 2000),
            "gravite": _text(form, f"gravite_{code}", 20) or shared["gravite"],
            "suite": _text(form, f"suite_{code}", 20) if f"suite_{code}" in form else shared["suite"],
            "commentaire": (
                _text(form, f"commentaire_{code}", service.MAX_COMMENT)
                if f"commentaire_{code}" in form
                else shared["commentaire"]
            ),
        }
    positions = {zone: _text(form, f"position_{zone}", 20) for zone in zones}
    return {
        "zones": zones,
        "anomalies": defects,
        "items": items,
        "positions": {zone: value for zone, value in positions.items() if value},
        "action": _text(form, "action", 20),
    }


def _declaration(posted: dict[str, Any]) -> service.DeclarationInput:
    items = tuple(
        service.DeclarationItem(
            code,
            tuple(values["zones"]) if values["zones"] is not None else None,
            values["pages"],
            values["gravite"],
            values["suite"],
            values["commentaire"],
        )
        for code, values in posted["items"].items()
    )
    return service.DeclarationInput(tuple(posted["zones"]), items, dict(posted["positions"]))


def _photos(form: FormData, posted: dict[str, Any]) -> tuple[dict[int, bytes], dict[str, str]]:
    """Les photos des anomalies (`photo_<code>`), contrôlées avant toute écriture : une photo refusée refuse l'envoi
    entier, rien n'est enregistré à moitié."""
    found: dict[int, bytes] = {}
    errors: dict[str, str] = {}
    for index, code in enumerate(posted["items"]):
        upload = form.get(f"photo_{code}")
        if not isinstance(upload, UploadFile) or not upload.filename:
            continue
        data = upload.file.read(MAX_UPLOAD_BYTES + 1)
        try:
            check_image(data)
        except BusinessError as error:
            errors[f"photo_{code}"] = error.message
            continue
        found[index] = data
    if len(found) > service.MAX_PHOTOS:
        errors["photos"] = _("Douze photos au plus par constat.")
    return found, errors


def _legend() -> list[tuple[Any, str]]:
    return [
        (illustration.legend_svg(code), str(label))
        for code, label in (
            ("existing", _("déjà connue")),
            ("new", _("nouvelle")),
            ("worsened", _("aggravée")),
            ("improved", _("atténuée")),
        )
    ]


def _readonly_book(card: scene.BookCard, findings: tuple[views.FindingView, ...], prefix: str) -> dict[str, Any]:
    """Le livre en 3D en lecture (repères des anomalies, vues 2D, liste) : retour au comptoir, consultation."""
    marks = [item.mark() for item in findings if not item.closed]
    return {
        "scene": scene.scene_of(card, findings, interactive=False, prefix=prefix),
        "book": _book(marks, interactive=False, prefix=f"{prefix}-2d"),
        "legend": _legend(),
    }


def _declaration_context(
    session: Any,
    card: scene.BookCard,
    findings: tuple[views.FindingView, ...],
    *,
    editable: bool,
    prefix: str,
    action: str,
    posted: dict[str, Any] | None,
    errors: dict[str, str] | None,
    can_propose: bool,
    target: str = "",
) -> dict[str, Any]:
    """Le livre en 3D, ses vues 2D, la liste des parties et le formulaire en quatre étapes, prêts pour le gabarit.
    `target` : l'éditeur que htmx remplace après l'envoi (page d'un constat, fenêtres) ; vide : formulaire classique."""
    frequent, others = scene.defect_choices(service.defect_types(session))
    by_code = {item.code: item for item in frequent} | {item.code: item for _f, items in others for item in items}
    marks = [item.mark() for item in findings if not item.closed]
    posted = posted or _posted(None)
    labels = {zone.code: str(zone.label) for zone in catalog.ZONES}
    chosen = [code for code in posted["zones"] if code in labels]
    cards = []
    for code in posted["anomalies"]:  # une carte par anomalie cochée, dans l'ordre où elles l'ont été
        item = by_code.get(code)
        if item is None:
            continue
        values = posted["items"].get(code) or {"zones": None, "pages": "", "gravite": "minor", "suite": "",
                                                "commentaire": ""}  # fmt: skip
        kept = values["zones"]
        zones = [
            (zone, labels[zone], kept is None or zone in kept)
            for zone in chosen
            if item.family in catalog.ZONES_BY_CODE[zone].families
        ]
        cards.append({"item": item, "key": code.replace(".", "-"), "saisie": values, "zones": zones})
    return {
        "target": target,
        "cards": cards,
        "action": action,
        "scene": scene.scene_of(card, findings, interactive=editable, prefix=prefix),
        "book": _book(marks, interactive=editable, prefix=f"{prefix}-2d"),
        "groups": scene.zone_groups(),
        "sets": [(code, str(catalog.ZONES_BY_CODE[code].label)) for code in catalog.GROUP_ORDER],
        "zone_labels": {zone.code: str(zone.label) for zone in catalog.ZONES},
        "frequent": frequent,
        "others": others,
        "severities": catalog.SEVERITIES,
        "follow_ups": catalog.FOLLOW_UPS,
        "families": {code: str(label) for code, label in catalog.FAMILIES.items()},
        "posted": posted,
        "others_open": any(item.code in posted["anomalies"] for _family, items in others for item in items),
        # « constat » (brouillon validé entre-temps…) est dit en tête de l'éditeur : pas deux fois
        "errors": {key: value for key, value in (errors or {}).items() if key != "constat"},
        "editable": editable,
        "can_propose": can_propose,
        "legend": _legend(),
    }


def _copy_context(
    request: Request,
    auth: AuthContext,
    copy_id: int,
    *,
    posted: dict[str, Any] | None = None,
    errors: dict[str, str] | None = None,
) -> dict[str, Any]:
    with request.app.state.database.session() as session:
        state = views.copy_condition(session, copy_id, readers=auth.can(catalog.READER), user_id=auth.user_id)
        card = scene.book_card(session, copy_id)
        if state is None or card is None:
            raise HTTPException(status_code=404)
        lent = session.scalar(select(Loan.id).where(Loan.copy_id == copy_id).limit(1)) is not None
        health = care.healths(session, [copy_id])[copy_id]
        decisions = care.decisions_of(session, copy_id)
        filling = carnet.carnets(session, [copy_id])[copy_id]
        run_nav = _run_nav(session, request.query_params.get("parcours", ""), copy_id, auth.user_id)
        loans = scene.loan_states(session, copy_id, readers=auth.can(catalog.READER))
        present = tuple(item.as_known() for item in state.active)
        can_record = auth.can(catalog.RECORD)
        declaration = _declaration_context(
            session,
            card,
            present,
            editable=can_record,
            prefix="carnet",
            action=f"/exemplaires/{copy_id}/etat/declarer",
            posted=posted,
            errors=errors,
            can_propose=False,
        )
    return {
        "state": state,
        "card": card,
        "loans": loans,
        "decl": declaration,
        "retour": safe_return(request.query_params.get("retour")),
        "carnet": filling,
        "health": health,
        "decisions": decisions,
        "care_actions": list(care.ACTIONS.items()),
        "present": present,
        "has_loans": lent,
        "can_record": can_record,
        "can_correct": auth.can(catalog.CORRECT),
        "can_repair": auth.can("holdings.edit") and state.status in ("available", "in_processing"),
        "status_label": COPY_STATUSES.get(state.status, state.status),
        "run_nav": run_nav,
    }


@router.get("/exemplaires/{copy_id}/etat", include_in_schema=False)
def copy_page(request: Request, copy_id: int, auth: CanView) -> HTMLResponse:
    return _render(request, "condition/pages/copy.html", _copy_context(request, auth, copy_id))


@router.post("/exemplaires/{copy_id}/etat/declarer", include_in_schema=False)
def declare_from_copy(request: Request, copy_id: int, auth: CanRecord, form: Form) -> Response:
    """« Enregistrer » depuis le carnet : les anomalies (chacune avec sa gravité, sa suite, ses pages, sa note, sa
    photo) rejoignent le brouillon de cette personne (ou un nouveau), qui s'ouvre pour être vérifié puis validé. Rien
    n'est validé d'office ; un envoi refusé n'écrit rien et revient intact."""
    posted = _posted(form)
    if posted["action"] == "preciser":  # sans JavaScript : les cartes des anomalies cochées, sans rien écrire
        return _render(request, "condition/pages/copy.html", _copy_context(request, auth, copy_id, posted=posted))
    photos, refused = _photos(form, posted)
    if refused:
        context = _copy_context(request, auth, copy_id, posted=posted, errors=refused)
        return _render(request, "condition/pages/copy.html", context, 400)
    with request.app.state.database.session() as session:
        kind = "inspection" if service.last_assessed(session, copy_id) is not None else "initial"
    database = request.app.state.database
    try:
        report_id, plan = service.declare_on_copy(database, copy_id, _declaration(posted), actor_of(auth), kind=kind)
    except FormErrors as error:
        context = _copy_context(request, auth, copy_id, posted=posted, errors=error.fields)
        return _render(request, "condition/pages/copy.html", context, 400)
    except BusinessError as error:
        return _render(request, "condition/pages/message.html", {"message": error.message, "copy_id": copy_id}, 409)
    missed = service.declaration_photos(database, _media(request), report_id, plan, photos, actor_of(auth))
    target = _with_back(f"/etat/constats/{report_id}#anomalies-{report_id}", _back(request, form))
    return _go(request, target, "condition_declared_photos" if missed else "condition_declared")


@router.post("/exemplaires/{copy_id}/etat/inchange", include_in_schema=False)
def unchanged(request: Request, copy_id: int, auth: CanRecord, form: Form) -> Response:
    """« État vérifié, inchangé » : la personne a examiné le livre ; un contrôle validé reprend les anomalies
    connues."""
    try:
        service.record_unchanged(request.app.state.database, copy_id, actor_of(auth))
    except BusinessError as error:
        return _render(request, "condition/pages/message.html", {"message": error.message, "copy_id": copy_id}, 409)
    return _go(request, _with_back(f"/exemplaires/{copy_id}/etat", _back(request, form)), "condition_unchanged")


def _run_nav(session: Any, public_id: str, copy_id: int, user_id: int | None) -> dict[str, Any] | None:
    """Les carnets d'une sélection, l'un après l'autre (complément L11-K4) : « Compléter le suivant »."""
    from biblyo.modules.catalogue import runs

    run = runs.load(session, public_id, user_id) if public_id else None
    if run is None or run.entity != "copy":
        return None
    nav = runs.navigation(run, copy_id)
    href = "/exemplaires/{}/etat?parcours=" + public_id
    return {
        "label": run.label,
        "index": nav.index,
        "total": nav.total,
        "previous": href.format(nav.previous) if nav.previous else "",
        "next": href.format(nav.next) if nav.next else "",
        "source": run.source or "/catalogue/exemplaires",
    }


@router.post("/exemplaires/{copy_id}/etat/entretien", include_in_schema=False)
def care_decision(request: Request, copy_id: int, auth: CanRecord, form: Form) -> Response:
    """Lot L10-E : une décision d'entretien explicite (à nettoyer, réparation possible…), datée et signée."""
    report = _text(form, "constat", 10)
    try:
        care.record_decision(
            request.app.state.database,
            copy_id,
            _text(form, "decision", 20),
            _text(form, "note", care.MAX_NOTE),
            actor_of(auth),
            int(report) if report.isdigit() else None,
        )
    except BusinessError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from None
    return _go(request, f"/exemplaires/{copy_id}/etat", "care_recorded")


@router.post("/exemplaires/{copy_id}/etat/constat", include_in_schema=False)
def new_report(request: Request, copy_id: int, auth: CanRecord, form: Form) -> Response:
    kind = _text(form, "type", 20)
    if kind not in ("initial", "inspection", "repair"):
        kind = "inspection"
    try:
        report_id = service.open_draft(request.app.state.database, copy_id, kind, actor_of(auth))
    except BusinessError:
        raise HTTPException(status_code=404) from None
    return RedirectResponse(f"/etat/constats/{report_id}", status_code=303)


@router.post("/exemplaires/{copy_id}/etat/hors-pret", include_in_schema=False)
def out_of_loan(request: Request, copy_id: int, auth: CanRecord, form: Form) -> Response:
    """Retrait temporaire du prêt (statut « En réparation »), par l'opération existante et ses contrôles."""
    if not auth.can("holdings.edit"):
        raise PermissionDenied
    reason = _text(form, "motif", 200) or _("Inspection demandée par le carnet d’état")
    try:
        holdings.change_status(request.app.state.database, copy_id, "repair", reason=reason, user_id=auth.user_id)
    except BusinessError as error:
        return _render(request, "condition/pages/message.html", {"message": error.message, "copy_id": copy_id}, 409)
    return _go(request, f"/exemplaires/{copy_id}/etat", "condition_repair")


# --- Un constat ----------------------------------------------------------------------------------------------------
def _reference(session: Any, report: ConditionReport) -> tuple[views.ReportView | None, str]:
    """La référence d'un constat : le départ du prêt pour un retour, sinon le constat précédent."""
    if report.kind == "return" and report.loan_id is not None:
        departure = service.departure_of(session, report.loan_id)
        if departure is not None:
            return views.report_view(session, departure.id), "departure"
    if report.previous_id is not None:
        return views.report_view(session, report.previous_id), "last"
    return None, "none"


def _editor_context(
    request: Request,
    auth: AuthContext,
    report_id: int,
    *,
    zone: str = "",
    position: str = "",
    errors: dict[str, str] | None = None,
    context_mode: str = "",
    posted: dict[str, Any] | None = None,
    notice: str = "",
) -> dict[str, Any]:
    """Le seul éditeur de constat (lot L11-O, harmonisé) : page entière, fenêtre du comptoir et des retours. `zone` et
    `position` (ajout d'une anomalie à l'unité, sans écran) ne servent plus qu'à garder l'ancien contrat."""
    del zone, position
    with request.app.state.database.session() as session:
        report = session.get(ConditionReport, report_id)
        if report is None:
            raise HTTPException(status_code=404)
        current = views.report_view(session, report_id, readers=auth.can(catalog.READER))
        assert current is not None
        reference, reference_kind = _reference(session, report)
        state = views.copy_condition(session, report.copy_id, with_timeline=False)
        mode = service.check_mode(session, catalog.SETTING_RETURN)
        active_holds = service.holds(session, report_id=report_id)
        editable = current.draft and (report.author_id in (None, auth.user_id) or auth.can(catalog.CORRECT))
        card = scene.book_card(session, report.copy_id)
        if card is None:
            raise HTTPException(status_code=404)
        declaration = _declaration_context(
            session,
            card,
            current.findings,
            editable=editable,
            prefix=f"c{report_id}",
            action=f"/etat/constats/{report_id}/declarations",
            posted=posted,
            errors=errors if posted is not None else None,  # seulement les erreurs de la déclaration elle-même
            can_propose=auth.can(catalog.PROPOSE),
            target=f"#cond-editeur-{report_id}",
        )
    return {
        "report": current,
        "state": state,
        "reference": reference,
        "comparison": views.compare(reference, reference_kind, current),
        "editable": editable,
        "errors": errors or {},
        "mode": context_mode or ("pret" if report.kind == "departure" else "retour" if report.kind == "return" else ""),
        "return_required": mode == "required",
        "can_correct": auth.can(catalog.CORRECT),
        "can_repair": auth.can("holdings.edit"),
        "can_propose": auth.can(catalog.PROPOSE),
        "holds": active_holds,
        "decl": declaration,
        "card": card,
        "notice": notice,
        "retour": _back(request),
        **VOCABULARY,
    }


def _editor(request: Request, auth: AuthContext, report_id: int, status: int = 200, **extra: Any) -> HTMLResponse:
    context = _editor_context(request, auth, report_id, **extra)
    template = EDITOR if _hx(request) else "condition/pages/report.html"
    return _render(request, template, context, status)


@router.get("/etat/constats/{report_id}", include_in_schema=False)
def report_page(request: Request, report_id: int, auth: CanView) -> HTMLResponse:
    return _editor(request, auth, report_id)


def _edit(
    request: Request, auth: AuthContext, report_id: int, action: Callable[[], object], **extra: Any
) -> HTMLResponse:
    try:
        action()
    except FormErrors as error:
        return _editor(request, auth, report_id, 400, errors=error.fields, **extra)
    except BusinessError as error:
        return _editor(request, auth, report_id, 409, errors={"constat": error.message}, **extra)
    return _editor(request, auth, report_id, **extra)


@router.post("/etat/constats/{report_id}/anomalies", include_in_schema=False)
def add_finding(request: Request, report_id: int, auth: CanRecord, form: Form) -> HTMLResponse:
    data = service.FindingInput(
        _text(form, "anomalie", 60),
        _text(form, "zone", 40),
        _text(form, "position", 20),
        _text(form, "page", 20),
        _text(form, "gravite", 20) or "minor",
        _text(form, "commentaire", service.MAX_COMMENT),
    )
    database = request.app.state.database
    return _edit(
        request,
        auth,
        report_id,
        lambda: service.add_finding(database, report_id, data, actor_of(auth)),
        zone=data.zone,
        position=data.position,
    )


@router.post("/etat/constats/{report_id}/declarations", include_in_schema=False)
def declare(request: Request, report_id: int, auth: CanRecord, form: Form) -> Response:
    """La déclaration dans un brouillon (page entière, fenêtre du comptoir ou des retours) : chaque anomalie, avec sa
    gravité, sa suite, ses pages, sa note et sa photo, sur chaque partie choisie qu'elle concerne. Refusée en entier,
    elle revient intacte avec ses erreurs ; rien n'est validé d'office. Avec htmx, l'éditeur revient à sa place."""
    posted = _posted(form)
    database = request.app.state.database
    if posted["action"] == "preciser":
        return _editor(request, auth, report_id, posted=posted)
    data = _declaration(posted)
    if posted["action"] == "remarque":
        if not auth.can(catalog.PROPOSE):
            raise PermissionDenied
        family = _text(form, "remarque_famille", 20)
        zones = [catalog.ZONES_BY_CODE[code] for code in data.zones if code in catalog.ZONES_BY_CODE]
        if not any(family in zone.families for zone in zones):
            # Vérifié avant de proposer : une remarque qui ne se poserait nulle part n'entre pas dans le référentiel
            refusal = _("Choisissez d’abord une partie du livre que cette famille concerne.")
            if family not in catalog.FAMILIES:
                refusal = _("Choisissez la famille dans la liste.")
            return _editor(request, auth, report_id, 400, errors={"remarque": refusal}, posted=posted)
        try:
            code = service.propose_defect(database, family, _text(form, "remarque_libelle", 80), actor_of(auth))
        except FormErrors as error:
            fields = {"remarque": next(iter(error.fields.values()), "")}
            return _editor(request, auth, report_id, 400, errors=fields, posted=posted)
        remark = service.DeclarationItem(code, None, "", _text(form, "remarque_gravite", 20) or "minor")
        data = service.DeclarationInput(data.zones, (remark,), data.positions)
        photos: dict[int, bytes] = {}
    else:
        photos, refused = _photos(form, posted)
        if refused:
            return _editor(request, auth, report_id, 400, errors=refused, posted=posted)
    try:
        plan = service.declare(database, report_id, data, actor_of(auth))
    except FormErrors as error:
        return _editor(request, auth, report_id, 400, errors=error.fields, posted=posted)
    except BusinessError as error:
        return _editor(request, auth, report_id, 409, errors={"constat": error.message}, posted=posted)
    missed = service.declaration_photos(database, _media(request), report_id, plan, photos, actor_of(auth))
    if _hx(request):
        count = len(plan.findings)
        notice = _added_notice(count) + (" " + " ".join(dict.fromkeys(missed)) if missed else "")
        return _editor(request, auth, report_id, notice=notice)
    target = _with_back(f"/etat/constats/{report_id}#anomalies-{report_id}", _back(request, form))
    return _go(request, target, "condition_declared_photos" if missed else "condition_declared")


def _added_notice(count: int) -> str:
    if count == 1:
        return str(_("1 anomalie ajoutée au constat en cours. Vérifiez-la ci-dessous avant de valider."))
    return str(_("{n} anomalies ajoutées au constat en cours. Vérifiez-les ci-dessous avant de valider.")).format(
        n=count
    )


@router.post("/etat/constats/{report_id}/remarque", include_in_schema=False)
def add_remark(request: Request, report_id: int, auth: CanRecord, form: Form) -> HTMLResponse:
    """Une anomalie absente de la liste : un bibliothécaire la propose (remarque utilisable tout de suite, en attente
    de validation administrative) et l'ajoute à ce constat, dans la zone choisie."""
    if not auth.can(catalog.PROPOSE):
        raise PermissionDenied
    database = request.app.state.database
    zone = catalog.ZONES_BY_CODE.get(_text(form, "zone", 40))
    family = _text(form, "famille", 20) or (zone.families[0] if zone else "")

    def propose() -> object:
        code = service.propose_defect(database, family, _text(form, "libelle", 80), actor_of(auth))
        data = service.FindingInput(code, zone.code if zone else "", _text(form, "position", 20), "",
                                    _text(form, "gravite", 20) or "minor", "")  # fmt: skip
        return service.add_finding(database, report_id, data, actor_of(auth))

    return _edit(request, auth, report_id, propose, zone=zone.code if zone else "")


@router.post("/etat/constats/{report_id}/evolution", include_in_schema=False)
def change_finding(request: Request, report_id: int, auth: CanRecord, form: Form) -> HTMLResponse:
    database = request.app.state.database
    severity = _text(form, "gravite", 20) or None
    return _edit(
        request,
        auth,
        report_id,
        lambda: service.update_finding(
            database,
            report_id,
            _text(form, "lignee", 20),
            actor_of(auth),
            change=_text(form, "evolution", 20),
            severity=severity,
        ),
    )


@router.post("/etat/constats/{report_id}/retirer", include_in_schema=False)
def remove_finding(request: Request, report_id: int, auth: CanRecord, form: Form) -> HTMLResponse:
    database = request.app.state.database
    return _edit(
        request,
        auth,
        report_id,
        lambda: service.remove_finding(database, report_id, _text(form, "lignee", 20), actor_of(auth)),
    )


@router.post("/etat/constats/{report_id}/resume", include_in_schema=False)
def summary(request: Request, report_id: int, auth: CanRecord, form: Form) -> HTMLResponse:
    database = request.app.state.database
    return _edit(
        request,
        auth,
        report_id,
        lambda: service.set_summary(
            database,
            report_id,
            actor_of(auth),
            overall=_text(form, "etat", 20),
            comment=_text(form, "commentaire", service.MAX_COMMENT),
            needs_inspection=_text(form, "inspection", 3) == "1",
        ),
    )


@router.post("/etat/constats/{report_id}/photos", include_in_schema=False)
def add_photo(request: Request, report_id: int, auth: CanRecord, form: Form) -> HTMLResponse:
    upload = form.get("photo")
    if not isinstance(upload, UploadFile) or not upload.filename:
        return _editor(request, auth, report_id, 400, errors={"photo": _("Choisissez ou prenez une photo.")})
    data = upload.file.read(MAX_UPLOAD_BYTES + 1)
    database, media = request.app.state.database, _media(request)
    lineage, zone = _text(form, "lignee", 20), _text(form, "zone", 40)

    def store() -> object:
        try:
            return service.add_photo(database, media, report_id, data, actor_of(auth), lineage=lineage, zone=zone)
        except BusinessError as error:
            raise FormErrors({"photo": error.message}) from error

    return _edit(request, auth, report_id, store)


@router.post("/etat/photos/{photo_id}/retirer", include_in_schema=False)
def remove_photo(request: Request, photo_id: int, auth: CanRecord, form: Form) -> Response:
    with request.app.state.database.session() as session:
        photo = session.get(ConditionPhoto, photo_id)
        if photo is None:
            raise HTTPException(status_code=404)
        report_id = photo.report_id
    database, media = request.app.state.database, _media(request)
    return _edit(
        request,
        auth,
        report_id,
        lambda: service.remove_photo(database, media, photo_id, _text(form, "motif", 300), actor_of(auth)),
    )


@router.get("/etat/photos/{photo_id}", include_in_schema=False)
def photo_file(request: Request, photo_id: int, auth: CanView) -> Response:
    """Une photo de constat : jamais publique, jamais mise en cache partagé."""
    with request.app.state.database.session() as session:
        photo = session.get(ConditionPhoto, photo_id)
        if photo is None or photo.removed_at is not None:
            raise HTTPException(status_code=404)
        digest = photo.sha256
    name = f"{digest}-v.webp" if request.query_params.get("v") == "1" else f"{digest}.webp"
    path = resolve_media_path(service.photo_dir(_media(request)), name)
    if path is None:
        raise HTTPException(status_code=404)
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, max-age=3600"})


@router.post("/etat/constats/{report_id}/valider", include_in_schema=False)
def validate(request: Request, report_id: int, auth: CanRecord, form: Form) -> Response:
    with request.app.state.database.session() as session:
        report = session.get(ConditionReport, report_id)
        if report is None:
            raise HTTPException(status_code=404)
        copy_id, kind = report.copy_id, report.kind
    if kind in ("departure", "return"):
        return _editor(
            request,
            auth,
            report_id,
            409,
            errors={"constat": _("Ce constat se valide avec le prêt ou le retour, au comptoir.")},
        )
    try:
        service.validate(request.app.state.database, report_id, actor_of(auth))
    except BusinessError as error:
        return _editor(request, auth, report_id, 409, errors={"constat": error.message})
    return _go(request, _with_back(f"/exemplaires/{copy_id}/etat", _back(request, form)), "condition_validated")


@router.post("/etat/constats/{report_id}/abandonner", include_in_schema=False)
def discard(request: Request, report_id: int, auth: CanRecord) -> Response:
    with request.app.state.database.session() as session:
        report = session.get(ConditionReport, report_id)
        if report is None:
            raise HTTPException(status_code=404)
        copy_id = report.copy_id
    try:
        service.discard_draft(request.app.state.database, _media(request), report_id, actor_of(auth))
    except BusinessError as error:
        return _editor(request, auth, report_id, 409, errors={"constat": error.message})
    if _hx(request):
        response = HTMLResponse("")
        response.headers["HX-Trigger"] = json.dumps({"etat-ferme": {"copy": copy_id}})
        return response
    return _go(request, f"/exemplaires/{copy_id}/etat", "condition_discarded")


@router.post("/etat/constats/{report_id}/corriger", include_in_schema=False)
def correct(request: Request, report_id: int, auth: CanCorrect, form: Form) -> Response:
    try:
        revision = service.start_revision(
            request.app.state.database, report_id, _text(form, "motif", 300), actor_of(auth)
        )
    except FormErrors as error:
        return _editor(request, auth, report_id, 400, errors=error.fields)
    except BusinessError as error:
        return _editor(request, auth, report_id, 409, errors={"constat": error.message})
    return RedirectResponse(f"/etat/constats/{revision}", status_code=303)


# --- Au comptoir : le constat de départ ----------------------------------------------------------------------------
@router.post("/etat/comptoir/{copy_id}", include_in_schema=False)
def counter_draft(request: Request, copy_id: int, auth: CanRecord) -> HTMLResponse:
    """Le brouillon du constat de départ de cet exemplaire, dans la fenêtre du comptoir. Il sera validé avec le prêt."""
    try:
        report_id = service.open_draft(request.app.state.database, copy_id, "departure", actor_of(auth))
    except BusinessError:
        raise HTTPException(status_code=404) from None
    return _render(request, EDITOR, _editor_context(request, auth, report_id, context_mode="pret"))


@router.post("/etat/constats/{report_id}/pret", include_in_schema=False)
def ready_for_loan(request: Request, report_id: int, auth: CanRecord) -> Response:
    """« Garder ce constat pour le prêt » : rien n'est validé ici ; le comptoir le validera avec le prêt."""
    with request.app.state.database.session() as session:
        report = session.get(ConditionReport, report_id)
        if report is None or report.kind != "departure" or report.status != "draft":
            raise HTTPException(status_code=404)
        copy_id = report.copy_id
    response = HTMLResponse("")
    response.headers["HX-Trigger"] = json.dumps({"etat-comptoir": {"copy": copy_id, "decision": f"draft:{report_id}"}})
    return response


# --- Au retour : la comparaison --------------------------------------------------------------------------------------
def _return_context(
    request: Request,
    auth: AuthContext,
    copy_id: int,
    loan_hint: int | None,
    *,
    message: str = "",
    done: int | None = None,
) -> dict[str, Any]:
    with request.app.state.database.session() as session:
        active = loans_repo.active_loan(session, copy_id)
        loan = active
        if loan is None and loan_hint is not None:
            loan = session.get(Loan, loan_hint)
            if loan is not None and loan.copy_id != copy_id:
                loan = None
        state = views.copy_condition(session, copy_id, with_timeline=False)
        if state is None:
            raise HTTPException(status_code=404)
        departure = service.departure_of(session, loan.id) if loan is not None else None
        reference: views.ReportView | None
        if departure is not None:
            reference, kind = views.report_view(session, departure.id), "departure"
        else:
            reference, kind = state.reference, "last" if state.reference else "none"
        recorded = service.return_of(session, loan.id) if loan is not None else None
        result = views.report_view(session, recorded.id, readers=auth.can(catalog.READER)) if recorded else None
        required = service.check_mode(session, catalog.SETTING_RETURN) == "required"
        card = scene.book_card(session, copy_id)
    known = tuple(item.as_known() for item in reference.active) if reference else ()
    return {
        "copy_id": copy_id,
        "state": state,
        "loan": loan,
        "active": active is not None,
        "reference": reference,
        "reference_kind": kind,
        "comparison": views.compare(reference, kind, None),
        "undocumented": loan is not None and departure is None,
        "known": known,
        "book3d": _readonly_book(card, known, f"r{copy_id}") if card is not None else None,
        "recorded": result,
        "required": required,
        "message": message,
        "can_repair": auth.can("holdings.edit"),
        "overall": catalog.OVERALL,
    }


@router.get("/etat/retour/{copy_id}", include_in_schema=False)
def return_panel(request: Request, copy_id: int, auth: CanRecord) -> HTMLResponse:
    loan_hint = _int(request.query_params.get("pret", ""))
    return _render(request, RETURN_PANEL, _return_context(request, auth, copy_id, loan_hint))


def _record_return(
    request: Request,
    auth: AuthContext,
    copy_id: int,
    loan_hint: int | None,
    outcome: str,
    *,
    draft_id: int | None = None,
    overall: str | None = None,
) -> str:
    """Enregistre le constat de retour : avec le retour lui-même s'il est encore en cours (une transaction), sinon
    pour le prêt déjà rendu (contrôle proposé). Renvoie un message d'erreur, ou « »."""
    database = request.app.state.database
    actor = actor_of(auth)
    with database.session() as session:
        active = loans_repo.active_loan(session, copy_id)
    try:
        if active is not None:

            def after(session: Any, loans: list[tuple[int, int]], moment: str) -> None:
                ((loan_id, copy),) = loans
                service.record_return(
                    session, copy, loan_id, outcome, actor, moment, draft_id=draft_id, overall=overall
                )

            circulation.return_copy(database, copy_id, _loan_actor(auth), expected_loan=active.id, after=after)
            return ""
        with database.session(write=True) as session:
            loan = session.get(Loan, loan_hint) if loan_hint is not None else None
            if loan is None or loan.copy_id != copy_id or loan.returned_at is None:
                return _("Ce livre n’est pas en prêt : rien à constater au retour.")
            service.record_return(
                session, copy_id, loan.id, outcome, actor, now_iso(), draft_id=draft_id, overall=overall
            )
        return ""
    except LoanRefused as refused:
        return refused.general[0].message if refused.general else _("Retour refusé.")
    except FormErrors as error:
        return " ".join(error.fields.values())
    except BusinessError as error:
        return error.message


@router.post("/etat/retour/{copy_id}", include_in_schema=False)
def return_action(request: Request, copy_id: int, auth: CanRecord, form: Form) -> HTMLResponse:
    action = _text(form, "issue", 20)
    loan_hint = _int(_text(form, "pret", 10))
    outcomes = {"aucun": "unchanged", "reserve": "reserve", "reparation": "needs_repair", "sans_anomalie": "changed"}
    if action not in outcomes:
        return _render(
            request,
            RETURN_PANEL,
            _return_context(request, auth, copy_id, loan_hint, message=_("Choisissez une issue.")),
            400,
        )
    overall = _text(form, "etat", 20) if action == "sans_anomalie" else None
    if action == "sans_anomalie" and overall not in catalog.OVERALL:
        overall = "good"
    error = _record_return(request, auth, copy_id, loan_hint, outcomes[action], overall=overall)
    with request.app.state.database.session() as session:
        loan = loans_repo.active_loan(session, copy_id)
        hint = loan.id if loan is not None else loan_hint
        if hint is None:
            hint = session.scalar(
                select(Loan.id).where(Loan.copy_id == copy_id).order_by(Loan.returned_at.desc(), Loan.id.desc())
            )
    response = _render(
        request, RETURN_PANEL, _return_context(request, auth, copy_id, hint, message=error), 409 if error else 200
    )
    return response


@router.post("/etat/retour/{copy_id}/brouillon", include_in_schema=False)
def return_draft(request: Request, copy_id: int, auth: CanRecord, form: Form) -> HTMLResponse:
    """« Signaler une modification » : un brouillon de constat de retour, qui reprend les anomalies connues."""
    loan_hint = _int(_text(form, "pret", 10))
    with request.app.state.database.session() as session:
        active = loans_repo.active_loan(session, copy_id)
    loan_id = active.id if active is not None else loan_hint
    try:
        report_id = service.open_draft(request.app.state.database, copy_id, "return", actor_of(auth), loan_id=loan_id)
    except BusinessError:
        raise HTTPException(status_code=404) from None
    return _render(request, EDITOR, _editor_context(request, auth, report_id, context_mode="retour"))


@router.post("/etat/constats/{report_id}/rendre", include_in_schema=False)
def return_with_draft(request: Request, report_id: int, auth: CanRecord, form: Form) -> Response:
    """Fin de « Signaler une modification » : le retour (s'il est en cours) et son constat, ensemble."""
    with request.app.state.database.session() as session:
        report = session.get(ConditionReport, report_id)
        if report is None or report.kind != "return" or report.status != "draft":
            raise HTTPException(status_code=404)
        copy_id, loan_id = report.copy_id, report.loan_id
    outcome = "needs_repair" if _text(form, "reparation", 3) == "1" else "changed"
    error = _record_return(request, auth, copy_id, loan_id, outcome, draft_id=report_id)
    if error:
        return _editor(request, auth, report_id, 409, errors={"constat": error}, context_mode="retour")
    response = HTMLResponse("")
    response.headers["HX-Trigger"] = json.dumps({"etat-rendu": {"copy": copy_id, "loan": loan_id}})
    return response


@router.post("/etat/retour/{copy_id}/reparation", include_in_schema=False)
def repair_after_return(request: Request, copy_id: int, auth: CanRecord, form: Form) -> HTMLResponse:
    """Après confirmation : l'exemplaire passe « En réparation » (droit de modifier les exemplaires)."""
    if not auth.can("holdings.edit"):
        raise PermissionDenied
    loan_hint = _int(_text(form, "pret", 10))
    message = ""
    try:
        holdings.change_status(
            request.app.state.database,
            copy_id,
            "repair",
            reason=_("Réparation demandée au retour"),
            user_id=auth.user_id,
        )
    except BusinessError as error:
        message = error.message
    return _render(request, RETURN_PANEL, _return_context(request, auth, copy_id, loan_hint, message=message))


# --- Référentiel et réglages -----------------------------------------------------------------------------------------
@router.get("/etat/referentiel", include_in_schema=False)
def catalog_page(request: Request, auth: CanManage) -> HTMLResponse:
    with request.app.state.database.session() as session:
        types = service.defect_types(session, include_inactive=True)
        context = {
            "families": [
                (code, label, [item for item in types if item.family == code])
                for code, label in catalog.FAMILIES.items()
            ],
            "proposals": [item for item in types if item.status == "proposed"],
            "departure": service.check_mode(session, catalog.SETTING_DEPARTURE),
            "return_mode": service.check_mode(session, catalog.SETTING_RETURN),
            "modes": catalog.CHECK_MODES,
            "version": service.catalog_version(session),
            "retention": service.retention_months(session),
            "purge": service.purge_plan(session, date.today()),
            "holds": service.holds(session),
            "today": date.today().isoformat(),
        }
    return _render(request, "condition/pages/catalog.html", context)


@router.post("/etat/referentiel/propositions/{defect_id}", include_in_schema=False)
def catalog_review(request: Request, defect_id: int, auth: CanManage, form: Form) -> Response:
    """Validation administrative d'un type proposé : il rejoint le référentiel global, ou il est écarté."""
    database, approve = request.app.state.database, _text(form, "decision", 10) == "valider"
    return _manage(request, lambda: service.review_defect(database, defect_id, approve, actor_of(auth)),
                   "condition_catalog")  # fmt: skip


@router.post("/etat/referentiel/conservation", include_in_schema=False)
def catalog_retention(request: Request, auth: CanManage, form: Form) -> Response:
    database = request.app.state.database
    months = _int(_text(form, "mois", 4)) or 0
    return _manage(request, lambda: service.set_retention(database, months, actor_of(auth)), "condition_settings")


@router.post("/etat/referentiel/purge", include_in_schema=False)
def catalog_purge(request: Request, auth: CanManage) -> Response:
    """Purge contrôlée des photos échues : le constat écrit reste, le journal aussi."""
    database, media = request.app.state.database, _media(request)
    return _manage(request, lambda: service.purge_photos(database, media, actor_of(auth)), "condition_purged")


@router.post("/etat/constats/{report_id}/conservation", include_in_schema=False)
def hold_photos(request: Request, report_id: int, auth: CanCorrect, form: Form) -> Response:
    """Conservation justifiée (dossier non résolu) : motif et date de réexamen."""
    database = request.app.state.database
    return _edit(request, auth, report_id, lambda: service.place_hold(
        database, report_id, _text(form, "motif", 300), _text(form, "reexamen", 10), actor_of(auth)))  # fmt: skip


@router.post("/etat/conservations/{hold_id}/lever", include_in_schema=False)
def lift_hold(request: Request, hold_id: int, auth: CanCorrect, form: Form) -> Response:
    service.lift_hold(request.app.state.database, hold_id, actor_of(auth))
    target = _text(form, "retour", 80)
    return RedirectResponse(target if target.startswith("/etat/") else "/etat/referentiel", status_code=303)


def _manage(request: Request, action: Callable[[], object], code: str) -> Response:
    try:
        action()
    except BusinessError as error:
        return _render(request, "condition/pages/message.html", {"message": error.message, "copy_id": None}, 409)
    return _go(request, "/etat/referentiel", code)


@router.post("/etat/referentiel/types/{defect_id}", include_in_schema=False)
def catalog_edit(request: Request, defect_id: int, auth: CanManage, form: Form) -> Response:
    database, actor = request.app.state.database, actor_of(auth)
    if _text(form, "action", 20) == "activer":
        return _manage(
            request,
            lambda: service.set_defect_active(database, defect_id, _text(form, "actif", 3) == "1", actor),
            "condition_catalog",
        )
    version = _int(_text(form, "version", 8)) or 0
    return _manage(
        request,
        lambda: service.rename_defect(database, defect_id, _text(form, "libelle", 80), actor, expected_version=version),
        "condition_catalog",
    )


@router.post("/etat/referentiel/types", include_in_schema=False)
def catalog_add(request: Request, auth: CanManage, form: Form) -> Response:
    database = request.app.state.database
    return _manage(
        request,
        lambda: service.add_defect(
            database,
            _text(form, "famille", 20),
            _text(form, "libelle", 80),
            actor_of(auth),
            sanitary=_text(form, "sanitaire", 3) == "1",
        ),
        "condition_catalog",
    )


@router.post("/etat/referentiel/reglages", include_in_schema=False)
def catalog_settings(request: Request, auth: CanManage, form: Form) -> Response:
    database = request.app.state.database
    return _manage(
        request,
        lambda: service.set_check_modes(database, _text(form, "depart", 20), _text(form, "retour", 20), actor_of(auth)),
        "condition_settings",
    )
