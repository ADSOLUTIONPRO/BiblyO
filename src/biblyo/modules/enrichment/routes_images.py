# SPDX-License-Identifier: EUPL-1.2
"""Chercher un portrait, un logo ou une illustration dans les sources libres, puis l'importer après validation
(lot L12-F). Voir `portraits` : Wikidata pour l'élément, Wikimedia Commons pour l'image et ses conditions.

Les vignettes montrées sont téléchargées et réencodées par biblyO (le navigateur ne joint jamais la source) ; l'import
n'a lieu qu'après la confirmation d'une personne qui peut modifier le catalogue, et seulement pour une image dont la
licence est reconnue. La recherche est désactivée tant que l'administration ne l'a pas activée."""

from __future__ import annotations

import time
from collections import OrderedDict
from typing import Annotated, Any

from fastapi import HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response

from biblyo.core.errors import BusinessError, FormErrors, PermissionDenied
from biblyo.core.i18n import _
from biblyo.core.media import STORED_MIME, InvalidImage, preview_webp
from biblyo.modules.catalogue import images
from biblyo.modules.catalogue.models import Agent, Publisher, Series
from biblyo.modules.enrichment import portraits
from biblyo.modules.enrichment.connectors.transport import HttpTransport, RecordedTransport
from biblyo.modules.enrichment.routes import CanSearch, Form, _go_with_flash, _render, router
from biblyo.modules.enrichment.sources import contact_of

SEGMENTS = {"contributeurs": "agent", "editeurs": "publisher", "series": "series"}
KEEP_SECONDS = 2 * 3600
MAX_KEPT = 300
PREVIEW_SIDE = 320
PAGE = "enrichment/pages/image_search.html"


def _transport(request: Request) -> Any:
    """Un client par application : réponses enregistrées hors production si elles sont fournies, sinon Wikimedia."""
    state = request.app.state
    transport = getattr(state, "image_transport", None)
    if transport is None:
        settings = state.settings
        if settings.enrichment_fixtures is not None and not settings.is_production:
            transport = RecordedTransport(settings.enrichment_fixtures)
        else:
            transport = HttpTransport(portraits.HOSTS)
            with state.database.session() as session:
                transport.set_contact(contact_of(session))
        state.image_transport = transport
    return transport


def _kept(request: Request) -> OrderedDict[str, tuple[float, portraits.ImageCandidate]]:
    """Les candidats montrés récemment : seuls eux peuvent être prévisualisés et importés (aucune adresse libre)."""
    state = request.app.state
    kept = getattr(state, "image_candidates", None)
    if kept is None:
        kept = OrderedDict()
        state.image_candidates = kept
    moment = time.monotonic()
    for key in [key for key, (at, _c) in kept.items() if moment - at > KEEP_SECONDS]:
        kept.pop(key, None)
    return kept


def _keep(request: Request, candidates: tuple[portraits.ImageCandidate, ...]) -> None:
    kept = _kept(request)
    for candidate in candidates:
        kept[candidate.key] = (time.monotonic(), candidate)
        kept.move_to_end(candidate.key)
    while len(kept) > MAX_KEPT:
        kept.popitem(last=False)


def _subject(request: Request, target: str, entity_id: int) -> tuple[str, str | None]:
    """Le nom à chercher et, pour une personne, son ARK BnF."""
    model = {"agent": Agent, "publisher": Publisher, "series": Series}[target]
    with request.app.state.database.session() as session:
        row = session.get(model, entity_id)
        if row is None:
            raise HTTPException(status_code=404)
        enabled = images.search_enabled(session)
    if not enabled:
        raise HTTPException(status_code=404)
    if isinstance(row, Agent):
        return row.display_name, row.ark_bnf
    if isinstance(row, Publisher):
        return row.name, None
    return row.title, None


def _target(segment: str) -> str:
    target = SEGMENTS.get(segment)
    if target is None:
        raise HTTPException(status_code=404)
    return target


def _page(
    request: Request,
    segment: str,
    entity_id: int,
    query: str,
    *,
    outcome: portraits.SearchOutcome | None = None,
    errors: dict[str, str] | None = None,
    chosen: str = "",
    status: int = 200,
) -> HTMLResponse:
    target = _target(segment)
    name, ark = _subject(request, target, entity_id)
    if outcome is None:
        outcome = portraits.search(_transport(request), target, query or name, ark=ark if not query else None)
        _keep(request, outcome.candidates)
    context = {
        "segment": segment,
        "entity_id": entity_id,
        "target": target,
        "name": name,
        "query": query or name,
        "outcome": outcome,
        "errors": errors or {},
        "chosen": chosen,
        "label": images.TARGETS[target][0],
        "natures": [(code, images.NATURES[code]) for code in images.TARGETS[target][1]],
        "back": f"/catalogue/{segment}/{entity_id}#image",
    }
    return _render(request, PAGE, context, status)


@router.get("/catalogue/{segment}/{entity_id}/image/recherche", include_in_schema=False)
def image_search(
    request: Request, segment: str, entity_id: int, auth: CanSearch, q: Annotated[str, Query(max_length=200)] = ""
) -> HTMLResponse:
    return _page(request, segment, entity_id, " ".join(q.split()))


@router.get("/images/candidats/{key}", include_in_schema=False)
def candidate_preview(request: Request, key: str, auth: CanSearch) -> Response:
    """La vignette d'un candidat montré : téléchargée chez Commons, contrôlée et réencodée par biblyO."""
    found = _kept(request).get(key)
    if found is None:
        raise HTTPException(status_code=404)
    try:
        data = preview_webp(portraits.fetch_image(_transport(request), found[1]), PREVIEW_SIDE)
    except (portraits.SearchError, InvalidImage):
        raise HTTPException(status_code=404) from None
    return Response(data, media_type=STORED_MIME, headers={"Cache-Control": "private, max-age=3600"})


@router.post("/catalogue/{segment}/{entity_id}/image/candidat", include_in_schema=False)
def import_candidate(request: Request, segment: str, entity_id: int, auth: CanSearch, form: Form) -> Response:
    if not auth.can("catalogue.edit"):
        raise PermissionDenied
    target = _target(segment)
    key = str(form.get("cle") or "")
    found = _kept(request).get(key)
    query = str(form.get("q") or "")
    if found is None or found[1].target != target:
        expired = str(_("Cette proposition a expiré : relancez la recherche."))
        return _page(request, segment, entity_id, query, errors={"cle": expired}, status=400)
    candidate = found[1]
    if not candidate.importable:
        return _page(request, segment, entity_id, query, errors={"cle": candidate.rights_text}, chosen=key, status=400)
    entry = images.ImageInput(
        nature=str(form.get("nature") or ""),
        rights=candidate.rights,
        credit=candidate.author,
        license=candidate.license,
        source_url=candidate.page_url,
        confirmed=form.get("confirmation") == "1",
    )
    try:
        data = portraits.fetch_image(_transport(request), candidate)
        images.attach(
            request.app.state.database, request.app.state.settings.media_dir, target, entity_id, data, entry,
            auth.user_id,
        )  # fmt: skip
    except FormErrors as exc:
        return _page(request, segment, entity_id, query, errors=exc.fields, chosen=key, status=400)
    except (portraits.SearchError, BusinessError) as exc:
        message = exc.message if isinstance(exc, BusinessError) else str(exc)
        return _page(request, segment, entity_id, query, errors={"cle": message}, chosen=key, status=400)
    return _go_with_flash(request, f"/catalogue/{segment}/{entity_id}#image", "image_saved")
