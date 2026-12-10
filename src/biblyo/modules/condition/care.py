# SPDX-License-Identifier: EUPL-1.2
"""État physique synthétique d'un exemplaire, pour les pictogrammes du catalogue (lot L10-E).

Il se **déduit uniquement de faits datés** : le dernier constat qui fait foi (carnet L9-B), le statut administratif
(« En réparation ») et les **décisions d'entretien explicites** (`copy_care_decisions`). Rien ne vient d'une note
libre : « à nettoyer » ou « réparation possible » n'existent que si une personne l'a décidé, avec son nom et sa date.

États, du plus urgent au plus rassurant :

- ``in_repair`` : statut « En réparation » ;
- ``to_examine`` : constat signalant une inspection (anomalie sanitaire, retour avec réserve) ou décision « à
  examiner » ;
- ``repair_needed`` : retour déclaré « Nécessite une réparation » ;
- ``repair_possible`` : décision « réparation possible » ;
- ``very_damaged`` / ``damaged`` : état général « Très abîmé » / « Mauvais » au dernier constat évalué ;
- ``to_clean`` : décision « à nettoyer » ;
- ``unchecked`` : aucun constat où l'état a été regardé (« Contrôle d'état manquant ») ;
- ``cleaned`` : décision « nettoyage effectué », sans autre signal ;
- ``good`` : constat évalué « Comme neuf » à « Acceptable », sans autre signal.

Une décision postérieure au constat l'emporte sur ce qu'il signalait de la même nature (« réparation faite »,
« rien à faire ») ; un nouveau constat qui signale à nouveau un problème le fait réapparaître.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from biblyo.core import audit
from biblyo.core.clock import now_iso
from biblyo.core.db import Database
from biblyo.core.errors import BusinessError
from biblyo.core.i18n import _
from biblyo.modules.catalogue.models import Copy
from biblyo.modules.condition import catalog, service
from biblyo.modules.condition.models import CareDecision, ConditionFinding, ConditionReport

ACTIONS: dict[str, str] = {
    "to_clean": _("À nettoyer"),
    "cleaned": _("Nettoyage effectué"),
    "to_examine": _("À examiner"),
    "repair_possible": _("Réparation possible"),
    "repair_done": _("Réparation faite"),
    "cleared": _("Rien à faire : état vérifié"),
}
STATES: dict[str, tuple[str, str, str]] = {  # code → (libellé, pastille, pictogramme)
    "in_repair": (_("En réparation"), "info", "wrench"),
    "to_examine": (_("À examiner"), "due", "examine"),
    "repair_needed": (_("Réparation nécessaire"), "late", "wrench"),
    "repair_possible": (_("Réparation possible"), "due", "wrench"),
    "very_damaged": (_("Très abîmé"), "late", "damaged"),
    "damaged": (_("Abîmé"), "due", "damaged"),
    "to_clean": (_("À nettoyer"), "info", "clean"),
    "unchecked": (_("Contrôle d’état manquant"), "neutral", "unknown"),
    "cleaned": (_("Nettoyage effectué"), "ok", "clean"),
    "good": (_("Bon état"), "ok", "good"),
}
PRIORITY = tuple(STATES)
#: Ce qui demande une action : compté à part dans les résumés de séries.
NEEDS_ACTION = frozenset({"in_repair", "to_examine", "repair_needed", "repair_possible", "to_clean"})
REPAIR = frozenset({"in_repair", "repair_needed", "repair_possible"})
MAX_NOTE = 300


@dataclass(frozen=True)
class CopyHealth:
    copy_id: int
    state: str
    flags: tuple[str, ...]  # tous les signaux, du plus urgent au moins urgent
    overall_label: str = ""
    since: str = ""  # date du fait qui porte l'état principal

    @property
    def label(self) -> str:
        return str(STATES[self.state][0])

    @property
    def badge(self) -> str:
        return STATES[self.state][1]

    @property
    def icon(self) -> str:
        return STATES[self.state][2]

    @property
    def flag_labels(self) -> tuple[str, ...]:
        return tuple(str(STATES[flag][0]) for flag in self.flags)

    @property
    def other_signals(self) -> tuple[tuple[str, str], ...]:
        """Les signaux d'entretien en plus de l'état principal (« à nettoyer » derrière « très abîmé ») : rien ne se
        perd quand un exemplaire cumule plusieurs états (lot L11)."""
        return tuple((flag, str(STATES[flag][0])) for flag in self.flags[1:] if flag in NEEDS_ACTION)


def record_decision(
    database: Database, copy_id: int, action: str, note: str, actor: service.Actor, report_id: int | None = None
) -> CareDecision:
    """Une décision d'entretien, prise par une personne qui a le droit de constater l'état."""
    with database.session(write=True) as session:
        row = add_decision(session, copy_id, action, note, actor, report_id)
        session.expunge(row)
        return row


def add_decision(
    session: Session,
    copy_id: int,
    action: str,
    note: str,
    actor: service.Actor,
    report_id: int | None = None,
    *,
    batch: str = "",
) -> CareDecision:
    """`record_decision` dans la transaction de l'appelant (lots L11-K4) : mêmes contrôles, même journal, une ligne
    par exemplaire. Une décision n'est jamais un constat : aucun livre n'est déclaré « examiné » par elle."""
    if not actor.can(catalog.RECORD):
        raise BusinessError(_("Votre compte ne permet pas de qualifier l’état d’un livre."))
    if action not in ACTIONS:
        raise BusinessError(_("Choisissez une décision dans la liste."))
    text = " ".join((note or "").split())
    if len(text) > MAX_NOTE:
        raise BusinessError(_("La note est trop longue."))
    if session.get(Copy, copy_id) is None:
        raise BusinessError(_("Cet exemplaire n’existe plus."))
    if report_id is not None:
        report = session.get(ConditionReport, report_id)
        if report is None or report.copy_id != copy_id or report.status != "validated":
            raise BusinessError(_("Ce constat ne concerne pas cet exemplaire."))
    row = CareDecision(
        copy_id=copy_id,
        action=action,
        report_id=report_id,
        note=text or None,
        created_at=now_iso(),
        created_by=actor.user_id,
    )
    session.add(row)
    session.flush()
    details: dict[str, object] = {"decision": action, "constat": report_id}
    if batch:
        details["lot"] = batch
    audit.record(session, "condition.care", "copy", copy_id, user_id=actor.user_id, details=details)
    return row


@dataclass(frozen=True)
class CareFact:
    """Un fait daté du carnet, pour les derniers mouvements d'un livre (lot L12-E) : constat validé ou décision."""

    copy_id: int
    at: str
    kind: str  # report, care
    code: str  # type de constat ou décision d'entretien
    text: str


def recent_facts(session: Session, copy_ids: Sequence[int], limit: int) -> list[CareFact]:
    """Constats validés (sans ceux qu'une correction remplace) et décisions d'entretien, les plus récents d'abord.

    À ne montrer qu'avec le droit de voir le carnet d'état (`condition.view`) : l'appelant le vérifie."""
    ids = list(dict.fromkeys(copy_ids))
    if not ids or limit <= 0:
        return []
    reports = list(
        session.scalars(
            select(ConditionReport)
            .where(ConditionReport.copy_id.in_(ids), ConditionReport.status == "validated")
            .order_by(ConditionReport.id.desc())
        )
    )
    replaced = {row.revises_id for row in reports if row.revises_id is not None}
    facts = [_report_fact(row) for row in reports if row.id not in replaced][:limit]
    decisions = session.scalars(
        select(CareDecision).where(CareDecision.copy_id.in_(ids)).order_by(CareDecision.id.desc()).limit(limit)
    )
    facts += [
        CareFact(row.copy_id, row.created_at, "care", row.action, str(_("Entretien — {decision}").format(
            decision=str(ACTIONS.get(row.action, row.action)).lower())))
        for row in decisions
    ]  # fmt: skip
    return sorted(facts, key=lambda fact: fact.at, reverse=True)[:limit]


def _report_fact(row: ConditionReport) -> CareFact:
    kind = catalog.REPORT_KINDS.get(row.kind, row.kind)
    if row.unchanged:
        text = _("{kind} : état vérifié, inchangé").format(kind=kind)
    elif row.overall and row.overall != "not_assessed":
        overall = str(catalog.OVERALL.get(row.overall, row.overall)).lower()
        text = _("{kind} : état général {overall}").format(kind=kind, overall=overall)
    else:
        text = _("{kind} validé").format(kind=kind)
    return CareFact(row.copy_id, row.validated_at or row.observed_at, "report", row.kind, str(text))


@dataclass(frozen=True)
class CareEntry:
    action: str
    label: str
    note: str
    created_at: str
    created_by: int | None


def decisions_of(session: Session, copy_id: int) -> list[CareEntry]:
    return [
        CareEntry(row.action, str(ACTIONS[row.action]), row.note or "", row.created_at, row.created_by)
        for row in session.scalars(
            select(CareDecision).where(CareDecision.copy_id == copy_id).order_by(CareDecision.id.desc())
        )
    ]


def healths(session: Session, copy_ids: Sequence[int]) -> dict[int, CopyHealth]:
    """L'état synthétique de chaque exemplaire, en quelques requêtes quel que soit leur nombre."""
    ids = list(dict.fromkeys(copy_ids))
    if not ids:
        return {}
    statuses = dict(session.execute(select(Copy.id, Copy.status).where(Copy.id.in_(ids))).all())
    reports = list(
        session.scalars(
            select(ConditionReport)
            .where(ConditionReport.copy_id.in_(ids), ConditionReport.status == "validated")
            .order_by(ConditionReport.observed_at, ConditionReport.id)
        )
    )
    replaced = {row.revises_id for row in reports if row.revises_id is not None}
    effective = [row for row in reports if row.id not in replaced]
    last: dict[int, ConditionReport] = {}
    assessed: dict[int, ConditionReport] = {}
    with_findings = (
        set(
            session.scalars(
                select(ConditionFinding.report_id).where(ConditionFinding.report_id.in_([row.id for row in effective]))
            )
        )
        if effective
        else set()
    )
    for row in effective:
        last[row.copy_id] = row
        if row.skip_reason is None and (row.overall != "not_assessed" or row.id in with_findings):
            assessed[row.copy_id] = row
    decisions: dict[int, CareDecision] = {}
    for row in session.scalars(select(CareDecision).where(CareDecision.copy_id.in_(ids)).order_by(CareDecision.id)):
        decisions[row.copy_id] = row
    out: dict[int, CopyHealth] = {}
    for copy_id in ids:
        report, reference, decision = last.get(copy_id), assessed.get(copy_id), decisions.get(copy_id)
        flags: list[str] = []
        since: dict[str, str] = {}
        newer = decision is not None and (report is None or decision.created_at >= report.observed_at)
        if statuses.get(copy_id) == "in_repair":
            flags.append("in_repair")
        if report is not None and not (newer and decision.action in ("cleared", "repair_done", "repair_possible")):
            if report.needs_inspection or report.outcome == "reserve":
                flags.append("to_examine")
                since["to_examine"] = report.observed_at
            if report.outcome == "needs_repair":
                flags.append("repair_needed")
                since["repair_needed"] = report.observed_at
        visible = decision is not None and (newer or decision.action in ("to_clean", "cleaned"))
        if visible and decision.action in ("to_clean", "cleaned", "to_examine", "repair_possible"):
            flags.append(decision.action)
            since[decision.action] = decision.created_at
        if reference is not None:
            if reference.overall == "very_damaged":
                flags.append("very_damaged")
            elif reference.overall == "poor":
                flags.append("damaged")
            since.setdefault("very_damaged", reference.observed_at)
            since.setdefault("damaged", reference.observed_at)
        else:
            flags.append("unchecked")
        ordered = sorted(set(flags), key=PRIORITY.index)
        if not ordered:
            ordered = ["good"]
            since["good"] = reference.observed_at if reference else ""
        out[copy_id] = CopyHealth(
            copy_id,
            ordered[0],
            tuple(ordered),
            str(catalog.OVERALL.get(reference.overall, "")) if reference else "",
            since.get(ordered[0], ""),
        )
    return out


@dataclass(frozen=True)
class HealthSummary:
    """Ce qu'on affiche sur une carte : combien d'exemplaires, et ce qui demande une action."""

    total: int
    counts: dict[str, int] = field(default_factory=dict)
    available: int = 0

    @property
    def worst(self) -> str:
        found = [state for state in PRIORITY if self.counts.get(state)]
        return found[0] if found else "good"

    @property
    def needs_action(self) -> int:
        return sum(count for state, count in self.counts.items() if state in NEEDS_ACTION)

    @property
    def to_clean(self) -> int:
        return self.counts.get("to_clean", 0)

    @property
    def repair(self) -> int:
        return sum(self.counts.get(state, 0) for state in REPAIR)

    @property
    def unchecked(self) -> int:
        return self.counts.get("unchecked", 0)

    @property
    def worst_label(self) -> str:
        return str(STATES[self.worst][0])

    @property
    def worst_badge(self) -> str:
        return STATES[self.worst][1]

    @property
    def worst_icon(self) -> str:
        return STATES[self.worst][2]

    def parts(self) -> list[tuple[str, int, str, str, str]]:
        """Les états présents, du plus urgent au plus rassurant : (code, nombre, libellé, pastille, pictogramme)."""
        return [
            (state, self.counts[state], str(STATES[state][0]), STATES[state][1], STATES[state][2])
            for state in PRIORITY
            if self.counts.get(state)
        ]

    def describe(self) -> str:
        """« 1 à nettoyer, 2 bon état » : le texte des lecteurs d'écran et de l'infobulle."""
        return ", ".join(f"{count} {label.lower()}" for _state, count, label, _badge, _icon in self.parts())


def summarize(states: Iterable[CopyHealth], available: int = 0) -> HealthSummary:
    """Un résumé compte chaque exemplaire **une fois**, par son état principal."""
    items = list(states)
    return HealthSummary(len(items), dict(Counter(item.state for item in items)), available)
