# SPDX-License-Identifier: EUPL-1.2
"""Listes de choix des écrans de lot et des séries (complément L11) : les étiquettes, sections et types existants,
lus dans les tables du catalogue. Aucune liste à part : une catégorie créée ici est une étiquette comme les autres."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from biblyo.modules.catalogue import repository as repo
from biblyo.modules.catalogue.models import Tag, WorkTag

MAX_OPTIONS = 400


def tags(session: Session, kind: str) -> list[tuple[int, str]]:
    """Les étiquettes d'un type, les plus utilisées d'abord au-delà de `MAX_OPTIONS`, puis par libellé."""
    used = select(WorkTag.tag_id, func.count().label("n")).group_by(WorkTag.tag_id).subquery()
    rows = session.execute(
        select(Tag.id, Tag.label)
        .outerjoin(used, used.c.tag_id == Tag.id)
        .where(Tag.kind == kind)
        .order_by(func.coalesce(used.c.n, 0).desc(), Tag.label_norm)
        .limit(MAX_OPTIONS)
    ).all()
    return sorted(((tag_id, label) for tag_id, label in rows), key=lambda item: item[1].casefold())


def categories(session: Session) -> list[tuple[int, str]]:
    return tags(session, "category")


def batch_options(session: Session) -> dict[str, Any]:
    return {
        "section_options": [(str(item.id), item.label) for item in repo.sections(session)],
        "type_options": [(str(item.id), item.label) for item in repo.document_types(session)],
        "tag_options": {
            "categories": tags(session, "category"),
            "genres": tags(session, "genre"),
            "mots_cles": tags(session, "keyword"),
        },
    }
