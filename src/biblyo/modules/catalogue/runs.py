# SPDX-License-Identifier: EUPL-1.2
"""Parcours de travail : compléter l'une après l'autre les notices d'une sélection ou d'un filtre (L11-K5, L11-N6).

Un parcours ne garde qu'un **ordre** (les identifiants, au moment où on le lance) et l'adresse de la liste d'où il
part : il ne recopie rien du catalogue, il appartient à un compte et à lui seul, et les droits se revérifient à chaque
page. Une notice retirée ou archivée entre-temps est simplement sautée. Les plus anciens parcours d'un compte sont
oubliés au-delà de `KEEP`.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from biblyo.core.back import safe_return
from biblyo.core.clock import now_iso
from biblyo.core.db import Database
from biblyo.core.errors import BusinessError
from biblyo.core.i18n import _
from biblyo.core.ids import new_public_id
from biblyo.modules.catalogue.models import CatalogueRun, Work

KEEP = 20
MAX_ITEMS = 5_000
MAX_LABEL = 120


@dataclass(frozen=True)
class Run:
    public_id: str
    entity: str
    label: str
    items: tuple[int, ...]
    source: str

    def index_of(self, item_id: int) -> int | None:
        try:
            return self.items.index(item_id)
        except ValueError:
            return None


def create(database: Database, user_id: int, entity: str, label: str, items: Sequence[int], source: str = "") -> str:
    """Enregistre l'ordre d'un parcours et rend son identifiant public."""
    ordered = list(dict.fromkeys(int(item) for item in items))
    if not ordered:
        raise BusinessError(_("Aucun élément à parcourir."))
    if len(ordered) > MAX_ITEMS:
        raise BusinessError(_("Trop d’éléments pour un parcours : affinez la sélection."))
    if entity not in ("work", "copy"):
        raise BusinessError(_("Parcours inconnu."))
    public_id = new_public_id()
    with database.session(write=True) as session:
        session.add(
            CatalogueRun(
                public_id=public_id,
                user_id=user_id,
                entity=entity,
                label=" ".join(label.split())[:MAX_LABEL] or _("Parcours"),
                items=json.dumps(ordered),
                source=safe_return(source) or None,
                created_at=now_iso(),
            )
        )
        session.flush()
        keep = select(CatalogueRun.id).where(CatalogueRun.user_id == user_id).order_by(CatalogueRun.id.desc())
        kept = list(session.scalars(keep.limit(KEEP)))
        session.execute(delete(CatalogueRun).where(CatalogueRun.user_id == user_id, CatalogueRun.id.not_in(kept)))
    return public_id


def load(session: Session, public_id: str, user_id: int | None) -> Run | None:
    """Le parcours de ce compte, ou rien : celui d'un autre compte n'existe pas pour lui."""
    if not public_id or user_id is None or len(public_id) > 64:
        return None
    row = session.scalar(
        select(CatalogueRun).where(CatalogueRun.public_id == public_id, CatalogueRun.user_id == user_id)
    )
    if row is None:
        return None
    items = tuple(int(item) for item in json.loads(row.items))
    if row.entity == "work":  # une notice supprimée ou archivée depuis est sautée
        alive = set(session.scalars(select(Work.id).where(Work.id.in_(items), Work.status == "active")))
        items = tuple(item for item in items if item in alive)
    return Run(row.public_id, row.entity, row.label, items, row.source or "")


@dataclass(frozen=True)
class RunNav:
    run: Run
    index: int  # rang de la notice courante, à partir de 1 (0 si elle n'y est plus)
    previous: int | None
    next: int | None

    @property
    def total(self) -> int:
        return len(self.run.items)

    @property
    def percent(self) -> int:
        return round(100 * self.index / self.total) if self.total else 0

    @property
    def is_last(self) -> bool:
        return self.next is None


def navigation(run: Run, item_id: int, *, wanted: set[int] | None = None) -> RunNav:
    """Voisins d'un élément dans le parcours. `wanted` : ne s'arrêter que sur ces éléments (« à compléter »)."""
    index = run.index_of(item_id)
    if index is None:
        following = [item for item in run.items if wanted is None or item in wanted]
        return RunNav(run, 0, None, following[0] if following else None)
    before = [item for item in run.items[:index] if wanted is None or item in wanted]
    after = [item for item in run.items[index + 1 :] if wanted is None or item in wanted]
    return RunNav(run, index + 1, before[-1] if before else None, after[0] if after else None)
