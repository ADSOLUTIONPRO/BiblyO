# SPDX-License-Identifier: EUPL-1.2
"""Ce que le comptoir demande au carnet d'état (lot L9-B) : l'état de chaque livre de la liste, et l'enregistrement des
constats de départ **dans la transaction du prêt**. La circulation n'importe ce module qu'ici, à la demande."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from biblyo.core.errors import BusinessError
from biblyo.core.i18n import _
from biblyo.modules.catalogue.models import Copy

from . import catalog, service, views
from .models import ConditionReport


@dataclass(frozen=True)
class CounterInfo:
    copy_id: int
    reference: views.ReportView | None
    legacy: str
    decision: str  # valeur reportée dans le formulaire (`etat_<exemplaire>`), vide si rien n'est décidé
    decision_label: str
    required: bool
    can_record: bool
    can_skip: bool
    skip_reasons: dict[str, str] = field(default_factory=dict)


def _label(session: Session, decision: service.Decision) -> str:
    if decision.kind == "unchanged":
        return str(_("État vérifié, inchangé"))
    if decision.kind == "none":
        return str(_("Vérifié : aucune anomalie ({e})")).format(e=catalog.OVERALL[decision.value])
    if decision.kind == "skip":
        return str(_("Non contrôlé : {m}")).format(m=catalog.SKIP_REASONS[decision.value])
    report = views.report_view(session, int(decision.value))
    count = len([item for item in report.findings if item.change in ("new", "worsened")]) if report else 0
    return str(_("Constat préparé : {n} anomalie(s) nouvelle(s) ou aggravée(s)")).format(n=count)


def counter_info(
    session: Session, copy_ids: Iterable[int], raw: Mapping[int, str], permissions: frozenset[str]
) -> dict[int, CounterInfo]:
    actor = service.Actor(None, permissions)
    required = service.check_mode(session, catalog.SETTING_DEPARTURE) == "required"
    out: dict[int, CounterInfo] = {}
    for copy_id in copy_ids:
        copy = session.get(Copy, copy_id)
        if copy is None:
            continue
        reference = service.last_assessed(session, copy_id)
        decision = service.Decision.parse(raw.get(copy_id, ""))
        if decision is not None and decision.kind == "unchanged" and reference is None:
            decision = None
        if decision is not None and decision.kind == "draft":
            draft = session.get(ConditionReport, int(decision.value))
            if draft is None or draft.copy_id != copy_id or draft.status != "draft" or draft.kind != "departure":
                decision = None
        out[copy_id] = CounterInfo(
            copy_id,
            views.report_view(session, reference.id) if reference else None,
            str(catalog.LEGACY_CONDITIONS.get(copy.condition or "", "")),
            decision.encode() if decision else "",
            _label(session, decision) if decision else "",
            required,
            actor.can(catalog.RECORD),
            actor.can(catalog.SKIP),
            {code: str(label) for code, label in catalog.SKIP_REASONS.items()},
        )
    return out


def decisions_from(raw: Mapping[int, str]) -> dict[int, service.Decision]:
    found = {}
    for copy_id, value in raw.items():
        decision = service.Decision.parse(value)
        if decision is not None:
            found[copy_id] = decision
    return found


def departure_after(
    raw: Mapping[int, str], user_id: int | None, permissions: frozenset[str]
) -> Callable[[Session, list[tuple[int, int]], str], None]:
    """Le rappel que le service de prêt exécute dans sa transaction : vérifie, puis enregistre un constat par
    exemplaire, lié à son prêt. Un refus annule tout le prêt."""
    decisions = decisions_from(raw)
    actor = service.Actor(user_id, permissions)

    def after(session: Session, loans: list[tuple[int, int]], moment: str) -> None:
        problems = service.check_departures(session, [copy for _loan, copy in loans], decisions, actor)
        if problems:
            raise BusinessError(problems[0])
        service.record_departures(session, loans, decisions, actor, moment)

    return after
