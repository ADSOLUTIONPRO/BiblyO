# SPDX-License-Identifier: EUPL-1.2
"""« Tous les exemplaires » (lot L11-C) : la page, ses recherches enregistrées.

Le droit de voir le carnet d'état décide, côté serveur, de ce qui existe : familles de filtres, colonnes, statistiques,
tris."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qsl, quote

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from starlette.datastructures import QueryParams

from biblyo.core.errors import BusinessError
from biblyo.core.i18n import _
from biblyo.core.security.sessions import AuthContext
from biblyo.modules.catalogue import copies, facets, forms, service
from biblyo.modules.catalogue import repository as repo
from biblyo.modules.catalogue.routes import CanView, Form, _go_with_flash, _render, router
from biblyo.modules.condition import catalog as condition_catalog


def private_for(auth: AuthContext) -> bool:
    """Le carnet d'état (constats, décisions, photos, et tout ce qui s'en déduit) : avec son droit seulement."""
    return auth.can(condition_catalog.VIEW)


def _copies_page(request: Request, auth: AuthContext, *, message: str = "", status: int = 200) -> HTMLResponse:
    private = private_for(auth)
    query = copies.CopyQuery.from_params(request.query_params, private=private)
    with request.app.state.database.session() as session:
        result = copies.run(session, query, private=private)
        options = facets.dynamic_options(session)
        saved = repo.saved_searches(session, auth.user_id, page="exemplaires")
        work_title = ""
        if query.oeuvre:
            from biblyo.modules.catalogue.models import Work

            found = session.get(Work, query.oeuvre)
            work_title = found.title if found else _("Notice introuvable")
    groups = _groups(private)
    here = query.url()
    rights = {name: auth.can(name) for name in ("condition.record", "holdings.edit", "holdings.withdraw")}
    context = {
        "query": query,
        "result": result,
        "options": options,
        "groups": groups,
        "chips": facets.chips(query.selection, options, query.with_selection),
        "quick": _quick(query, private),
        "saved": saved,
        "private": private,
        "work_title": work_title,
        "sorts": [(key, label) for key, label in copies.SORTS.items() if private or key not in copies.PRIVATE_SORTS],
        "columns": [
            (key, label) for key, label in copies.COLUMNS.items() if private or key not in copies.PRIVATE_COLUMNS
        ],
        "back": quote(here, safe=""),
        "here": here,
        "message": message,
        # Sélection multiple (L11-K4) : seulement pour un compte qui peut agir sur les exemplaires
        "rights": rights,
        "selectable": any(rights.values()),
    }
    response = _render(request, "catalogue/pages/copies.html", context, status)
    if request.headers.get("HX-Request") == "true":
        response.headers["HX-Push-Url"] = here
    return response


def _groups(private: bool) -> list[tuple[str, str, list[facets.Facet]]]:
    shown = facets.visible_facets("copies", private=private)
    return [
        (code, str(label), [facet for facet in shown if facet.group == code])
        for code, label in facets.GROUPS.items()
        if any(facet.group == code for facet in shown)
    ]


def _quick(query: copies.CopyQuery, private: bool) -> list[dict[str, Any]]:
    """Filtres rapides : chacun pose ses valeurs, ou les retire s'il est déjà actif."""
    out = []
    for code, label, values, needs_private in facets.QUICK:
        if needs_private and not private:
            continue
        active = all(query.selection.has(key, value) for key, value in values)
        selection = query.selection
        for key, value in values:
            selection = selection.without(key, value) if active else selection.with_value(key, value)
        out.append({"code": code, "label": str(label), "href": query.with_selection(selection), "active": active})
    return out


@router.get("/catalogue/exemplaires", include_in_schema=False)
def copies_page(request: Request, auth: CanView) -> HTMLResponse:
    return _copies_page(request, auth)


@router.post("/catalogue/exemplaires/recherches", include_in_schema=False)
def save_copies_search(request: Request, auth: CanView, form: Form) -> Response:
    """Les paramètres arrivent de la page affichée, sous forme d'adresse : ils repassent par la lecture."""
    params = QueryParams(parse_qsl(forms.first(form, "criteres")))
    query = copies.CopyQuery.from_params(params, private=private_for(auth))
    try:
        service.save_search(request.app.state.database, auth.user_id, forms.first(form, "nom"), query.saved())
    except BusinessError as exc:
        request.scope["query_string"] = str(params).encode()
        return _copies_page(request, auth, message=exc.message, status=400)
    return _go_with_flash(request, query.url(page=1), "search_saved")


@router.post("/catalogue/exemplaires/recherches/{search_id}/supprimer", include_in_schema=False)
def delete_copies_search(request: Request, search_id: int, auth: CanView) -> Response:
    if not service.delete_search(request.app.state.database, auth.user_id, search_id):
        raise HTTPException(status_code=404)
    return _go_with_flash(request, copies.PATH, "search_deleted")
