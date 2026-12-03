# SPDX-License-Identifier: EUPL-1.2
"""Actions groupées sur des exemplaires physiques (L11-K4), depuis « Tous les exemplaires ».

Seulement ce que les règles existantes permettent, exemplaire par exemplaire :

- **décisions d'entretien** : à nettoyer, à examiner, réparation possible. Une décision n'est **jamais un constat** :
  aucun livre n'est déclaré « examiné » ni « en bon état » par un lot, aucun constat validé n'est créé ni modifié ;
- **statut administratif** : envoyer en réparation, déclarer introuvable, perdu, retrouvé, retirer, réintégrer, selon
  le statut de chaque exemplaire et la permission de chaque changement ; un exemplaire **en prêt est refusé** ;
- **préparer un déplacement** (la page de rangement groupé existante, avec son aperçu) ;
- **ouvrir les carnets à compléter**, l'un après l'autre (parcours).

Jamais : codes-barres internes, numéros d'inventaire, historiques de prêt. Chaque décision est explicite et journalisée
pour chaque exemplaire ; l'application tient dans une seule transaction et rend un rapport (faits, ignorés, refusés).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import bindparam, select, text
from sqlalchemy.orm import Session

from biblyo.core import audit
from biblyo.core.db import Database
from biblyo.core.errors import BusinessError, FormErrors
from biblyo.core.i18n import _
from biblyo.core.ids import new_public_id
from biblyo.modules.catalogue.models import Copy, Edition, Work
from biblyo.modules.catalogue.rules import COPY_STATUSES
from biblyo.modules.holdings import rules as holding_rules

CARE = ("to_clean", "to_examine", "repair_possible")
ACTIONS = {
    "entretien": _("Décision d’entretien"),
    "statut": _("Statut administratif"),
    "deplacer": _("Préparer un déplacement"),
    "carnets": _("Compléter les carnets d’état"),
}
MAX_MOVE = 200


@dataclass(frozen=True)
class CopyItem:
    copy_id: int
    barcode: str
    title: str
    status: str
    version: int
    state: str  # change, same, refused
    before: str = ""
    after: str = ""
    reason: str = ""


@dataclass(frozen=True)
class CopyPlan:
    action: str
    value: str
    note: str
    items: tuple[CopyItem, ...]
    fingerprint: str

    @property
    def changes(self) -> tuple[CopyItem, ...]:
        return tuple(item for item in self.items if item.state == "change")

    @property
    def same(self) -> tuple[CopyItem, ...]:
        return tuple(item for item in self.items if item.state == "same")

    @property
    def refused(self) -> tuple[CopyItem, ...]:
        return tuple(item for item in self.items if item.state == "refused")

    @property
    def versions_text(self) -> str:
        return ",".join(f"{item.copy_id}:{item.version}" for item in self.changes)

    @property
    def value_label(self) -> str:
        from biblyo.modules.condition import care

        if self.action == "entretien":
            return care.ACTIONS.get(self.value, self.value)
        return holding_rules.STATUS_ACTION_LABELS.get(self.value, self.value)


def _on_loan(session: Session, copy_ids: Sequence[int]) -> set[int]:
    if not copy_ids:
        return set()
    query = text("SELECT copy_id FROM loans WHERE copy_id IN :ids AND returned_at IS NULL AND cancelled_at IS NULL")
    rows = session.execute(query.bindparams(bindparam("ids", expanding=True)), {"ids": list(copy_ids)})
    return {row[0] for row in rows}


def check(action: str, value: str, note: str, can: dict[str, bool]) -> None:
    """Validation et permissions de l'action demandée, avant tout aperçu."""
    errors: dict[str, str] = {}
    if action == "entretien":
        if not can.get("condition.record"):
            raise BusinessError(_("Votre compte ne permet pas de qualifier l’état d’un livre."))
        if value not in CARE:
            errors["valeur"] = _("Choisissez une décision : à nettoyer, à examiner ou réparation possible.")
    elif action == "statut":
        if value not in holding_rules.STATUS_ACTIONS:
            errors["valeur"] = _("Choisissez un changement de statut.")
        elif not can.get(holding_rules.STATUS_PERMISSIONS[value]):
            raise BusinessError(_("Votre compte ne permet pas ce changement de statut."))
        elif value == "withdraw" and not " ".join(note.split()):
            errors["note"] = _("Indiquez le motif du retrait.")
    else:
        raise BusinessError(_("Action inconnue."))
    if len(note) > 300:
        errors["note"] = _("La note est trop longue.")
    if errors:
        raise FormErrors(errors)


def plan(session: Session, copy_ids: Sequence[int], action: str, value: str, note: str) -> CopyPlan:
    """Ce que l'action ferait sur chaque exemplaire, sans rien écrire."""
    from biblyo.modules.condition import care

    ids = list(dict.fromkeys(copy_ids))
    rows: list[Any] = []
    for start in range(0, len(ids), 500):
        rows += session.execute(
            select(Copy.id, Copy.barcode, Copy.status, Copy.version, Work.title)
            .join(Edition, Edition.id == Copy.edition_id)
            .join(Work, Work.id == Edition.work_id)
            .where(Copy.id.in_(ids[start : start + 500]))
        ).all()
    by_id = {row[0]: row for row in rows}
    loaned = _on_loan(session, ids)
    healths = care.healths(session, ids) if action == "entretien" else {}
    items: list[CopyItem] = []
    for copy_id in ids:
        if copy_id not in by_id:
            continue
        _id, barcode, status, version, title = by_id[copy_id]
        status_label = COPY_STATUSES.get(status, status)
        base = (copy_id, barcode or "—", title, status, version)
        if action == "statut":
            if copy_id in loaned:
                items.append(
                    CopyItem(*base, "refused", status_label, reason=_("En prêt : enregistrez d’abord son retour."))
                )
                continue
            try:
                target = holding_rules.status_after_action(status, value)
            except holding_rules.LocationError as error:
                items.append(CopyItem(*base, "refused", status_label, reason=str(error)))
                continue
            items.append(CopyItem(*base, "change", status_label, COPY_STATUSES.get(target, target)))
        else:
            health = healths.get(copy_id)
            if status in ("withdrawn", "lost"):
                items.append(CopyItem(*base, "refused", status_label, reason=_("Exemplaire retiré ou perdu.")))
            elif health is not None and value in health.flags:
                items.append(CopyItem(*base, "same", care.ACTIONS[value], care.ACTIONS[value]))
            else:
                before = health.overall_label if health is not None and health.overall_label else "—"
                items.append(CopyItem(*base, "change", before, care.ACTIONS[value]))
    digest = hashlib.sha256(json.dumps([(i.copy_id, i.version, i.state) for i in items]).encode()).hexdigest()[:24]
    return CopyPlan(action, value, note, tuple(items), digest)


@dataclass(frozen=True)
class CopyReport:
    batch_id: str
    done: tuple[CopyItem, ...]
    same: tuple[CopyItem, ...]
    refused: tuple[CopyItem, ...]


def apply(
    database: Database,
    copy_ids: Sequence[int],
    action: str,
    value: str,
    note: str,
    versions: dict[int, int],
    *,
    actor: object,
    user_id: int | None,
    scope: str,
) -> CopyReport:
    """Une seule transaction : chaque exemplaire est revérifié (version vue à l'aperçu, prêt, statut) ; un refus est
    dit, jamais passé sous silence. Une erreur inattendue annule tout."""
    from biblyo.modules.condition import care
    from biblyo.modules.holdings import service as holdings

    batch_id = new_public_id()
    with database.session(write=True) as session:
        current = plan(session, copy_ids, action, value, note)
        done: list[CopyItem] = []
        refused = list(current.refused)
        for item in current.changes:
            if versions.get(item.copy_id) != item.version:
                refused.append(
                    CopyItem(
                        item.copy_id,
                        item.barcode,
                        item.title,
                        item.status,
                        item.version,
                        "refused",
                        item.before,
                        reason=_("Modifié par ailleurs depuis l’aperçu : rien n’a été changé."),
                    )
                )
                continue
            if action == "statut":
                copy = session.get(Copy, item.copy_id)
                assert copy is not None
                try:
                    holdings.apply_status(
                        session, copy, value, reason=note, expected_version=item.version, user_id=user_id
                    )
                except BusinessError as error:
                    refused.append(
                        CopyItem(
                            item.copy_id,
                            item.barcode,
                            item.title,
                            item.status,
                            item.version,
                            "refused",
                            item.before,
                            reason=error.message,
                        )
                    )
                    continue
            else:
                care.add_decision(session, item.copy_id, value, note, actor, batch=batch_id)  # type: ignore[arg-type]
            done.append(item)
        audit.record(
            session,
            "copies.batch",
            "copy",
            None,
            user_id=user_id,
            details={
                "lot": batch_id,
                "action": action,
                "valeur": value,
                "portee": scope,
                "exemplaires": len(current.items),
                "faits": [item.copy_id for item in done],
                "ignores": len(current.same),
                "refuses": [item.copy_id for item in refused],
            },
        )
        return CopyReport(batch_id, tuple(done), current.same, tuple(refused))
