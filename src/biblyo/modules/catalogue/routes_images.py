# SPDX-License-Identifier: EUPL-1.2
"""Portrait d'une personne, logo d'un éditeur, illustration d'une série (lot L12-F) : ajouter, remplacer, retirer ;
la fiche d'un éditeur.

Une seule forme d'envoi pour les trois : un fichier, sa nature, son origine, son crédit, sa licence, son adresse
d'origine, et la confirmation que le Club peut l'utiliser. L'image rattachée sert partout où la personne, l'éditeur ou
la série paraît : sur chaque fiche de livre associée, sans copie."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import select
from starlette.datastructures import UploadFile

from biblyo.core.errors import BusinessError, FormErrors
from biblyo.core.media import MAX_UPLOAD_BYTES
from biblyo.modules.catalogue import forms, images
from biblyo.modules.catalogue import repository as repo
from biblyo.modules.catalogue.models import Edition, Publisher
from biblyo.modules.catalogue.routes import CanEdit, CanView, Form, _go_with_flash, _render, router

#: Segment de l'adresse → ce qui reçoit l'image.
SEGMENTS = {"contributeurs": "agent", "editeurs": "publisher", "series": "series"}
FIELDS = ("nature", "droits", "credit", "licence", "source", "confirmation")


def image_context(
    session: Any,
    target: str,
    entity_id: int,
    errors: dict[str, str] | None = None,
    values: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Ce que le bloc d'image lit : l'image actuelle, les listes de choix, la saisie refusée à rendre intacte."""
    return {
        "image": images.image_of(session, target, entity_id),
        "images_targets": images.TARGETS,
        "images_natures": images.NATURES,
        "images_rights": images.RIGHTS,
        "max_upload_bytes": MAX_UPLOAD_BYTES,
        "image_errors": errors or {},
        "image_values": values or {},
        "image_search_enabled": images.search_enabled(session),
    }


def publisher_page(
    request: Request,
    publisher_id: int,
    *,
    errors: dict[str, str] | None = None,
    values: dict[str, str] | None = None,
    status: int = 200,
) -> HTMLResponse:
    with request.app.state.database.session() as session:
        publisher = session.get(Publisher, publisher_id)
        if publisher is None:
            raise HTTPException(status_code=404)
        work_ids = list(session.scalars(select(Edition.work_id).where(Edition.publisher_id == publisher_id).distinct()))
        context = {
            "publisher": publisher,
            "cards": repo.load_cards(session, work_ids),
            **image_context(session, "publisher", publisher_id, errors, values),
        }
    return _render(request, "catalogue/pages/publisher.html", context, status)


@router.get("/catalogue/editeurs/{publisher_id}", include_in_schema=False)
def publisher_view(request: Request, publisher_id: int, _auth: CanView) -> HTMLResponse:
    return publisher_page(request, publisher_id)


def _refused(request: Request, target: str, entity_id: int, errors: dict[str, str], values: dict[str, str]) -> Response:
    from biblyo.modules.catalogue import routes

    if target == "publisher":
        return publisher_page(request, entity_id, errors=errors, values=values, status=400)
    if target == "agent":
        return routes.contributor_view(request, entity_id, image_errors=errors, image_values=values, status=400)
    return routes._series_detail_page(request, entity_id, image_errors=errors, image_values=values, status=400)


@router.post("/catalogue/{segment}/{entity_id}/image", include_in_schema=False)
def attach_image(request: Request, segment: str, entity_id: int, auth: CanEdit, form: Form) -> Response:
    target = SEGMENTS.get(segment)
    if target is None:
        raise HTTPException(status_code=404)
    upload = form.get("fichier")
    data = upload.file.read(MAX_UPLOAD_BYTES + 1) if isinstance(upload, UploadFile) and upload.filename else b""
    values = {name: forms.first(form, name) for name in FIELDS}
    entry = images.ImageInput(
        nature=values["nature"],
        rights=values["droits"],
        credit=values["credit"],
        license=values["licence"],
        source_url=values["source"],
        confirmed=values["confirmation"] == "1",
    )
    try:
        images.attach(
            request.app.state.database, request.app.state.settings.media_dir, target, entity_id, data, entry,
            auth.user_id,
        )  # fmt: skip
    except FormErrors as exc:
        return _refused(request, target, entity_id, exc.fields, values)
    except BusinessError as exc:  # image refusée (format, taille) ; fiche disparue
        return _refused(request, target, entity_id, {"fichier": exc.message}, values)
    return _go_with_flash(request, f"/catalogue/{segment}/{entity_id}#image", "image_saved")


@router.post("/catalogue/{segment}/{entity_id}/image/retirer", include_in_schema=False)
def remove_image(request: Request, segment: str, entity_id: int, auth: CanEdit) -> Response:
    target = SEGMENTS.get(segment)
    if target is None:
        raise HTTPException(status_code=404)
    removed = images.remove(request.app.state.database, target, entity_id, auth.user_id)
    return _go_with_flash(
        request, f"/catalogue/{segment}/{entity_id}#image", "image_removed" if removed else "image_none"
    )
