# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état : règles (lot L9-B). Rien ici ne dépend d'un écran.

Principes :

- un **brouillon** se modifie librement ; un constat **validé** ne change plus (déclencheurs de la révision 0015) ; une
  correction est une **révision** motivée et journalisée, l'original restant lisible ;
- une anomalie garde sa **lignée** (`lineage`) d'un constat au suivant : « inchangée », « aggravée », « réparée » se
  disent par rapport à la même anomalie physique ;
- un nouveau constat part du **dernier constat validé** et en reprend les anomalies encore présentes ; un livre sans
  constat n'est jamais dit « inchangé » ;
- un constat de départ ou de retour est lié au prêt exact, **dans la transaction** du prêt ou du retour
  (`record_departures`, `record_return`, appelés par le service de circulation) ;
- rien n'affirme qu'un lecteur est responsable d'un dommage : un constat dit ce qui a été vu, quand et par qui.
"""

from __future__ import annotations

import calendar
import secrets
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from biblyo.core import audit
from biblyo.core.clock import now_iso
from biblyo.core.db import Database
from biblyo.core.errors import BusinessError, FormErrors
from biblyo.core.i18n import _
from biblyo.core.ids import new_public_id
from biblyo.core.media import StoredImage, store_image
from biblyo.core.settings_store import get_setting, set_setting
from biblyo.modules.catalogue.models import Copy

from . import catalog
from .models import ConditionFinding, ConditionPhoto, ConditionReport, DefectType, PhotoHold

MAX_COMMENT = 500
MAX_PAGE = 20
MAX_REASON = 300
MAX_PHOTOS = 12  # par constat
PHOTO_DIR = "etat"  # sous media/ : inclus dans les sauvegardes, jamais servi par /medias/
DRAFT_HOURS = 12  # un brouillon plus ancien n'est plus repris au comptoir


@dataclass(frozen=True)
class Actor:
    user_id: int | None
    permissions: frozenset[str]

    def can(self, permission: str) -> bool:
        return "*" in self.permissions or permission in self.permissions


def _require(actor: Actor, permission: str) -> None:
    if not actor.can(permission):
        raise BusinessError(_("Votre compte n’a pas le droit de faire cette opération sur le carnet d’état."))


def _clean(value: str | None, limit: int) -> str | None:
    text = " ".join((value or "").split())[:limit]
    return text or None


def catalog_version(session: Session) -> int:
    return int(get_setting(session, catalog.SETTING_CATALOG_VERSION, 1) or 1)


def check_mode(session: Session, key: str) -> str:
    value = get_setting(session, key, catalog.DEFAULT_CHECK)
    return value if value in catalog.CHECK_MODES else catalog.DEFAULT_CHECK


# --- Lecture ----------------------------------------------------------------------------------------------------------
def _superseded(session: Session) -> set[int]:
    """Constats remplacés par une révision validée."""
    return set(
        session.scalars(
            select(ConditionReport.revises_id).where(
                ConditionReport.revises_id.is_not(None), ConditionReport.status == "validated"
            )
        )
    )


def effective_reports(session: Session, copy_id: int) -> list[ConditionReport]:
    """Les constats validés qui font foi pour cet exemplaire, du plus ancien au plus récent (révisions comprises)."""
    reports = list(
        session.scalars(
            select(ConditionReport)
            .where(ConditionReport.copy_id == copy_id, ConditionReport.status == "validated")
            .order_by(ConditionReport.observed_at, ConditionReport.id)
        )
    )
    replaced = {report.revises_id for report in reports if report.revises_id is not None}
    return [report for report in reports if report.id not in replaced]


def last_report(session: Session, copy_id: int) -> ConditionReport | None:
    reports = effective_reports(session, copy_id)
    return reports[-1] if reports else None


def _assessed(session: Session, report: ConditionReport) -> bool:
    """Un constat où l'état a vraiment été regardé : ni un départ sans contrôle, ni un retour « avec réserve »."""
    if report.skip_reason is not None:
        return False
    return report.overall != "not_assessed" or bool(findings_of(session, report.id))


def last_assessed(session: Session, copy_id: int) -> ConditionReport | None:
    """Le dernier constat où l'état a été regardé : la référence des anomalies reprises et de « inchangé »."""
    for report in reversed(effective_reports(session, copy_id)):
        if _assessed(session, report):
            return report
    return None


def last_reports(session: Session, copy_ids: Sequence[int]) -> dict[int, ConditionReport]:
    """Le dernier constat qui fait foi, pour plusieurs exemplaires (comptoir) : quelques requêtes, pas une par ligne."""
    if not copy_ids:
        return {}
    rows = list(
        session.scalars(
            select(ConditionReport)
            .where(ConditionReport.copy_id.in_(list(copy_ids)), ConditionReport.status == "validated")
            .order_by(ConditionReport.observed_at, ConditionReport.id)
        )
    )
    replaced = {row.revises_id for row in rows if row.revises_id is not None}
    out: dict[int, ConditionReport] = {}
    for row in rows:
        if row.id not in replaced:
            out[row.copy_id] = row
    return out


def findings_of(session: Session, report_id: int) -> list[ConditionFinding]:
    return list(
        session.scalars(
            select(ConditionFinding).where(ConditionFinding.report_id == report_id).order_by(ConditionFinding.id)
        )
    )


def active_findings(session: Session, report_id: int) -> list[ConditionFinding]:
    """Les anomalies encore présentes après ce constat : ni réparées ni résolues."""
    return [item for item in findings_of(session, report_id) if item.change not in catalog.CLOSING_CHANGES]


def departure_of(session: Session, loan_id: int) -> ConditionReport | None:
    """Le constat de départ qui fait foi pour ce prêt, s'il existe (révision comprise)."""
    rows = list(
        session.scalars(
            select(ConditionReport)
            .where(
                ConditionReport.loan_id == loan_id,
                ConditionReport.kind == "departure",
                ConditionReport.status == "validated",
            )
            .order_by(ConditionReport.revision.desc(), ConditionReport.id.desc())
        )
    )
    return rows[0] if rows else None


def return_of(session: Session, loan_id: int) -> ConditionReport | None:
    rows = list(
        session.scalars(
            select(ConditionReport)
            .where(
                ConditionReport.loan_id == loan_id,
                ConditionReport.kind == "return",
                ConditionReport.status == "validated",
            )
            .order_by(ConditionReport.revision.desc(), ConditionReport.id.desc())
        )
    )
    return rows[0] if rows else None


def defect_types(session: Session, *, include_inactive: bool = False) -> list[DefectType]:
    """Les types utilisables dans un constat : validés, et proposés (remarques en attente de validation)."""
    query = select(DefectType).order_by(DefectType.sort_order, DefectType.id)
    if not include_inactive:
        query = query.where(DefectType.status.in_(("active", "proposed")))
    return list(session.scalars(query))


def _defect(session: Session, code: str) -> DefectType:
    found = session.scalar(select(DefectType).where(DefectType.code == code))
    if found is None or found.status == "retired":
        raise FormErrors({"anomalie": _("Choisissez une anomalie de la liste.")})
    return found


def _report(session: Session, report_id: int) -> ConditionReport:
    report = session.get(ConditionReport, report_id)
    if report is None:
        raise BusinessError(_("Ce constat n’existe plus : rechargez la page."))
    return report


def _draft(session: Session, report_id: int, actor: Actor) -> ConditionReport:
    report = _report(session, report_id)
    if report.status != "draft":
        raise BusinessError(_("Ce constat est déjà validé : il ne se modifie plus. Une correction crée une révision."))
    if report.author_id is not None and report.author_id != actor.user_id and not actor.can(catalog.CORRECT):
        raise BusinessError(_("Ce brouillon a été commencé par une autre personne."))
    return report


# --- Brouillons -------------------------------------------------------------------------------------------------------
def _carry(session: Session, source_id: int, target: ConditionReport, moment: str, *, keep_change: bool) -> None:
    """Reprend dans `target` les anomalies présentes après `source_id`, même lignée."""
    for item in active_findings(session, source_id) if not keep_change else findings_of(session, source_id):
        session.add(
            ConditionFinding(
                report_id=target.id,
                defect_type_id=item.defect_type_id,
                defect_code=item.defect_code,
                defect_label=item.defect_label,
                defect_version=item.defect_version,
                zone=item.zone,
                position=item.position,
                page=item.page,
                severity=item.severity,
                change=item.change if keep_change else "existing",
                comment=item.comment,
                lineage=item.lineage,
                created_at=moment,
            )
        )


def _new_report(
    session: Session, copy_id: int, kind: str, actor: Actor, *, loan_id: int | None, moment: str
) -> ConditionReport:
    if kind not in catalog.REPORT_KINDS:
        raise BusinessError(_("Type de constat inconnu."))
    if session.get(Copy, copy_id) is None:
        raise BusinessError(_("Cet exemplaire n’existe plus."))
    previous = last_assessed(session, copy_id)
    report = ConditionReport(
        public_id=new_public_id(),
        copy_id=copy_id,
        loan_id=loan_id,
        kind=kind,
        status="draft",
        overall=previous.overall if previous is not None else "not_assessed",
        previous_id=previous.id if previous else None,
        revision=1,
        catalog_version=catalog_version(session),
        observed_at=moment,
        created_at=moment,
        author_id=actor.user_id,
    )
    session.add(report)
    session.flush()
    if previous is not None:
        _carry(session, previous.id, report, moment, keep_change=False)
    return report


def _blank(
    session: Session, copy_id: int, kind: str, actor: Actor, *, loan_id: int | None, moment: str
) -> ConditionReport:
    """Un constat où rien n'a été regardé : état « Non évalué », aucune anomalie reprise (rien n'est vu, rien n'est
    affirmé). Il ne sert jamais de référence (`last_assessed`)."""
    report = _new_report(session, copy_id, kind, actor, loan_id=loan_id, moment=moment)
    for item in findings_of(session, report.id):
        session.delete(item)
    report.overall = "not_assessed"
    session.flush()
    return report


def open_draft(database: Database, copy_id: int, kind: str, actor: Actor, *, loan_id: int | None = None) -> int:
    """Un brouillon pour cet exemplaire : celui que cette personne a déjà commencé (double clic, retour à l'écran),
    sinon un nouveau, qui reprend le dernier constat validé."""
    _require(actor, catalog.RECORD)
    with database.session(write=True) as session:
        existing = session.scalar(
            select(ConditionReport.id)
            .where(
                ConditionReport.copy_id == copy_id,
                ConditionReport.kind == kind,
                ConditionReport.status == "draft",
                ConditionReport.author_id == actor.user_id,
                ConditionReport.revises_id.is_(None),
                (ConditionReport.loan_id == loan_id) if loan_id is not None else ConditionReport.loan_id.is_(None),
            )
            .order_by(ConditionReport.id.desc())
        )
        if existing is not None:
            return int(existing)
        return _new_report(session, copy_id, kind, actor, loan_id=loan_id, moment=now_iso()).id


def discard_draft(database: Database, settings_media: Path, report_id: int, actor: Actor) -> None:
    with database.session(write=True) as session:
        report = _draft(session, report_id, actor)
        names = [
            photo.sha256
            for photo in session.scalars(select(ConditionPhoto).where(ConditionPhoto.report_id == report.id))
        ]
        session.delete(report)
        session.flush()
        for digest in names:
            _forget_file(session, settings_media, digest)


@dataclass(frozen=True)
class FindingInput:
    defect_code: str
    zone: str
    position: str = ""
    page: str = ""
    severity: str = "minor"
    comment: str = ""


def _check_place(session: Session, data: FindingInput) -> DefectType:
    errors: dict[str, str] = {}
    zone = catalog.ZONES_BY_CODE.get(data.zone)
    if zone is None:
        errors["zone"] = _("Choisissez une partie du livre.")
    defect = session.scalar(select(DefectType).where(DefectType.code == data.defect_code))
    if defect is None or defect.status == "retired":
        errors["anomalie"] = _("Choisissez une anomalie de la liste.")
    elif zone is not None and defect.family not in zone.families:
        errors["anomalie"] = _("Cette anomalie ne concerne pas cette partie du livre.")
    if data.position and (zone is None or data.position not in zone.positions):
        errors["position"] = _("Choisissez une position de la liste.")
    if data.severity not in catalog.SEVERITIES:
        errors["gravite"] = _("Indiquez la gravité.")
    if errors:
        raise FormErrors(errors)
    assert defect is not None
    return defect


def add_finding(database: Database, report_id: int, data: FindingInput, actor: Actor) -> str:
    """Une nouvelle anomalie dans un brouillon. Plusieurs anomalies peuvent porter sur la même zone."""
    _require(actor, catalog.RECORD)
    with database.session(write=True) as session:
        report = _draft(session, report_id, actor)
        defect = _check_place(session, data)
        lineage = secrets.token_hex(8)
        session.add(
            ConditionFinding(
                report_id=report.id,
                defect_type_id=defect.id,
                defect_code=defect.code,
                defect_label=defect.label,
                defect_version=defect.version,
                zone=data.zone,
                position=data.position or None,
                page=_clean(data.page, MAX_PAGE),
                severity=data.severity,
                change="new",
                comment=_clean(data.comment, MAX_COMMENT),
                lineage=lineage,
                created_at=now_iso(),
            )
        )
        if report.overall == "not_assessed":
            report.overall = "good"
        return lineage


def update_finding(
    database: Database,
    report_id: int,
    lineage: str,
    actor: Actor,
    *,
    change: str,
    severity: str | None = None,
    comment: str | None = None,
) -> None:
    """L'évolution d'une anomalie dans un brouillon : inchangée, aggravée, atténuée, réparée, résolue."""
    _require(actor, catalog.RECORD)
    if change not in catalog.CHANGES:
        raise FormErrors({"evolution": _("Choisissez l’évolution de l’anomalie.")})
    with database.session(write=True) as session:
        report = _draft(session, report_id, actor)
        item = session.scalar(
            select(ConditionFinding).where(ConditionFinding.report_id == report.id, ConditionFinding.lineage == lineage)
        )
        if item is None:
            raise BusinessError(_("Cette anomalie n’est plus dans le constat : rechargez la page."))
        carried = item.change != "new"
        if carried and change == "new":
            raise FormErrors({"evolution": _("Cette anomalie était déjà connue.")})
        if not carried and change != "new":
            raise FormErrors({"evolution": _("Une anomalie nouvelle se retire, elle ne s’atténue pas.")})
        if severity is not None:
            if severity not in catalog.SEVERITIES:
                raise FormErrors({"gravite": _("Indiquez la gravité.")})
            item.severity = severity
        item.change = change
        if comment is not None:
            item.comment = _clean(comment, MAX_COMMENT)


def remove_finding(database: Database, report_id: int, lineage: str, actor: Actor) -> None:
    """Retire une anomalie **nouvelle** saisie par erreur. Une anomalie déjà connue se déclare réparée ou résolue."""
    _require(actor, catalog.RECORD)
    with database.session(write=True) as session:
        report = _draft(session, report_id, actor)
        item = session.scalar(
            select(ConditionFinding).where(ConditionFinding.report_id == report.id, ConditionFinding.lineage == lineage)
        )
        if item is None:
            return
        if item.change != "new" and report.revises_id is None:
            raise BusinessError(_("Une anomalie déjà connue ne se retire pas : déclarez-la réparée ou résolue."))
        session.delete(item)


def set_summary(
    database: Database, report_id: int, actor: Actor, *, overall: str, comment: str = "", needs_inspection: bool = False
) -> None:
    _require(actor, catalog.RECORD)
    if overall not in catalog.OVERALL:
        raise FormErrors({"etat": _("Choisissez l’état général.")})
    with database.session(write=True) as session:
        report = _draft(session, report_id, actor)
        report.overall = overall
        report.comment = _clean(comment, MAX_COMMENT)
        report.needs_inspection = needs_inspection


# --- Validation -------------------------------------------------------------------------------------------------------
def _sanitary(session: Session, report_id: int) -> bool:
    codes = {item.defect_code for item in active_findings(session, report_id)}
    if not codes:
        return False
    return bool(
        session.scalar(
            select(func.count())
            .select_from(DefectType)
            .where(DefectType.code.in_(codes), DefectType.sanitary.is_(True))
        )
    )


def _validate(
    session: Session,
    report: ConditionReport,
    actor: Actor,
    moment: str,
    *,
    loan_id: int | None = None,
    outcome: str | None = None,
) -> ConditionReport:
    if loan_id is not None:
        report.loan_id = loan_id
    if outcome is not None:
        report.outcome = outcome
    if report.revises_id is None:
        # Deux personnes sur le même livre : un constat validé entre-temps change la référence. Rien n'est écrasé.
        reference = last_assessed(session, report.copy_id)
        if reference is not None and reference.id != report.previous_id and reference.id != report.id:
            raise BusinessError(
                _("Un autre constat de ce livre a été validé entre-temps : rechargez, puis refaites le vôtre.")
            )
    if report.kind in ("departure", "return") and report.loan_id is None:
        raise BusinessError(_("Un constat de départ ou de retour se valide avec son prêt, au comptoir."))
    if report.kind == "return" and report.loan_id is not None:
        # Prêt antérieur au carnet, ou parti sans constat : « État initial non documenté », rien n'est supposé.
        report.initial_undocumented = departure_of(session, report.loan_id) is None
    if _sanitary(session, report.id) or outcome in ("needs_repair", "reserve"):
        report.needs_inspection = True
    report.status = "validated"
    report.validated_at = moment
    report.validated_by = actor.user_id
    session.flush()
    counts: dict[str, int] = {}
    for item in findings_of(session, report.id):
        counts[item.change] = counts.get(item.change, 0) + 1
    audit.record(
        session,
        "condition.validate",
        "condition_report",
        report.id,
        user_id=actor.user_id,
        details={
            "exemplaire": report.copy_id,
            "pret": report.loan_id,
            "type": report.kind,
            "etat": report.overall,
            "evolutions": counts,
            "inspection": report.needs_inspection,
            "revision": report.revision,
        },
    )
    return report


def validate(database: Database, report_id: int, actor: Actor) -> None:
    """Valide un constat hors prêt (initial, contrôle, réparation) ou une révision. Après, il ne change plus."""
    _require(actor, catalog.RECORD)
    with database.session(write=True) as session:
        report = _draft(session, report_id, actor)
        if report.revises_id is not None:
            _require(actor, catalog.CORRECT)
        _validate(session, report, actor, now_iso())


def _unchanged(
    session: Session, copy_id: int, kind: str, actor: Actor, moment: str, *, loan_id: int, outcome: str | None
) -> ConditionReport:
    if last_assessed(session, copy_id) is None:
        raise BusinessError(
            _("Aucun constat antérieur : ce livre ne peut pas être dit « inchangé ». Constatez son état.")
        )
    report = _new_report(session, copy_id, kind, actor, loan_id=loan_id, moment=moment)
    report.unchanged = True
    return _validate(session, report, actor, moment, loan_id=loan_id, outcome=outcome)


def _no_defect(
    session: Session,
    copy_id: int,
    kind: str,
    actor: Actor,
    moment: str,
    *,
    loan_id: int,
    overall: str,
    outcome: str | None,
) -> ConditionReport:
    """Premier constat d'un livre sans anomalie visible : l'état général est choisi, aucune anomalie n'est inventée."""
    if overall not in catalog.OVERALL or overall == "not_assessed":
        raise FormErrors({"etat": _("Choisissez l’état général.")})
    reference = last_assessed(session, copy_id)
    if reference is not None and active_findings(session, reference.id):
        raise BusinessError(_("Des anomalies sont déjà connues : indiquez si elles sont inchangées ou ont évolué."))
    report = _new_report(session, copy_id, kind, actor, loan_id=loan_id, moment=moment)
    report.overall = overall
    return _validate(session, report, actor, moment, loan_id=loan_id, outcome=outcome)


# --- Départ en prêt ---------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Decision:
    """Ce qui a été décidé au comptoir pour un exemplaire : `unchanged`, `none:<état>`, `draft:<id>`, `skip:<motif>`."""

    kind: str
    value: str = ""

    @classmethod
    def parse(cls, raw: str) -> Decision | None:
        kind, _sep, value = (raw or "").partition(":")
        if kind == "unchanged":
            return cls(kind)
        if kind == "none" and value in catalog.OVERALL and value != "not_assessed":
            return cls(kind, value)
        if kind == "draft" and value.isdecimal() and len(value) < 10:
            return cls(kind, value)
        if kind == "skip" and value in catalog.SKIP_REASONS:
            return cls(kind, value)
        return None

    def encode(self) -> str:
        return f"{self.kind}:{self.value}" if self.value else self.kind


def check_departures(
    session: Session, copy_ids: Iterable[int], decisions: Mapping[int, Decision], actor: Actor
) -> list[str]:
    """Refus, avant tout enregistrement : un message par problème. Vide : le prêt peut partir."""
    problems: list[str] = []
    required = check_mode(session, catalog.SETTING_DEPARTURE) == "required"
    for copy_id in copy_ids:
        decision = decisions.get(copy_id)
        if decision is None:
            if required:
                problems.append(_("Constat de départ manquant pour l’exemplaire n° {id}.").format(id=copy_id))
            continue
        if decision.kind == "skip" and not actor.can(catalog.SKIP):
            problems.append(_("Votre compte ne peut pas laisser partir un livre sans contrôle d’état."))
        elif decision.kind != "skip" and not actor.can(catalog.RECORD):
            problems.append(_("Votre compte ne peut pas faire de constat d’état."))
        elif decision.kind == "unchanged" and last_assessed(session, copy_id) is None:
            problems.append(
                _("L’exemplaire n° {id} n’a aucun constat antérieur : il ne peut pas être dit inchangé.").format(
                    id=copy_id
                )
            )
        elif decision.kind == "draft":
            report = session.get(ConditionReport, int(decision.value))
            if report is None or report.copy_id != copy_id or report.status != "draft" or report.kind != "departure":
                problems.append(
                    _("Le constat préparé pour l’exemplaire n° {id} n’est plus valable : refaites-le.").format(
                        id=copy_id
                    )
                )
    return problems


def record_departures(
    session: Session, loans: Iterable[tuple[int, int]], decisions: Mapping[int, Decision], actor: Actor, moment: str
) -> list[int]:
    """Dans la transaction du prêt : un constat de départ par exemplaire, lié à **son** prêt. Renvoie les constats."""
    created: list[int] = []
    for loan_id, copy_id in loans:
        decision = decisions.get(copy_id)
        if decision is None:
            continue
        if decision.kind == "unchanged":
            report = _unchanged(session, copy_id, "departure", actor, moment, loan_id=loan_id, outcome=None)
        elif decision.kind == "none":
            report = _no_defect(
                session, copy_id, "departure", actor, moment, loan_id=loan_id, overall=decision.value, outcome=None
            )
        elif decision.kind == "skip":
            report = _blank(session, copy_id, "departure", actor, loan_id=loan_id, moment=moment)
            report.skip_reason = decision.value
            report = _validate(session, report, actor, moment, loan_id=loan_id)
        else:
            draft = _draft(session, int(decision.value), actor)
            draft.observed_at = moment
            report = _validate(session, draft, actor, moment, loan_id=loan_id)
        created.append(report.id)
    return created


# --- Retour -----------------------------------------------------------------------------------------------------------
def record_return(
    session: Session,
    copy_id: int,
    loan_id: int,
    outcome: str,
    actor: Actor,
    moment: str,
    *,
    draft_id: int | None = None,
    overall: str | None = None,
) -> int:
    """Dans la transaction du retour : le constat de retour, lié au prêt. `unchanged` exige un constat antérieur."""
    _require(actor, catalog.RECORD)
    if outcome not in catalog.RETURN_OUTCOMES:
        raise BusinessError(_("Indiquez ce qui a été constaté au retour."))
    from biblyo.modules.circulation.models import LoanEvent

    # Autant de constats de retour que de retours enregistrés pour ce prêt (un retour annulé puis refait en a deux ;
    # une annulation n'efface aucun événement) : le même retour n'a jamais deux constats.
    returns = session.scalar(
        select(func.count()).select_from(LoanEvent).where(LoanEvent.loan_id == loan_id, LoanEvent.kind == "returned")
    )
    reports = session.scalar(
        select(func.count())
        .select_from(ConditionReport)
        .where(
            ConditionReport.loan_id == loan_id,
            ConditionReport.kind == "return",
            ConditionReport.status == "validated",
            ConditionReport.revises_id.is_(None),
        )
    )
    if (reports or 0) >= (returns or 0):
        raise BusinessError(_("Le retour de ce prêt a déjà son constat."))
    if outcome == "unchanged":
        if departure_of(session, loan_id) is None:
            raise BusinessError(
                _(
                    "Ce prêt n’a pas de constat de départ : il ne peut pas être dit « inchangé ». Faites un constat "
                    "autonome (état initial non documenté)."
                )
            )
        return _unchanged(session, copy_id, "return", actor, moment, loan_id=loan_id, outcome=outcome).id
    if draft_id is not None:
        draft = _draft(session, draft_id, actor)
        if draft.copy_id != copy_id or draft.kind != "return":
            raise BusinessError(_("Ce constat ne concerne pas ce retour : refaites-le."))
        draft.observed_at = moment
        return _validate(session, draft, actor, moment, loan_id=loan_id, outcome=outcome).id
    if overall is not None and outcome == "changed":
        return _no_defect(session, copy_id, "return", actor, moment, loan_id=loan_id, overall=overall, outcome=None).id
    # « Avec réserve » ou « Nécessite une réparation » sans détail : rien n'est affirmé sur les anomalies connues.
    report = _blank(session, copy_id, "return", actor, loan_id=loan_id, moment=moment)
    return _validate(session, report, actor, moment, loan_id=loan_id, outcome=outcome).id


# --- Corrections ------------------------------------------------------------------------------------------------------
def start_revision(database: Database, report_id: int, reason: str, actor: Actor) -> int:
    """Une correction administrative : un brouillon copie le constat ; validé, il le remplace dans l'historique.
    L'original reste lisible, et les deux sont journalisés."""
    _require(actor, catalog.CORRECT)
    motive = _clean(reason, MAX_REASON)
    if not motive:
        raise FormErrors({"motif": _("Indiquez le motif de la correction.")})
    with database.session(write=True) as session:
        original = _report(session, report_id)
        if original.status != "validated":
            raise BusinessError(_("Un brouillon se modifie directement."))
        if original.id in _superseded(session):
            raise BusinessError(_("Ce constat a déjà été corrigé : corrigez sa dernière révision."))
        pending = session.scalar(select(ConditionReport.id).where(ConditionReport.revises_id == original.id))
        if pending is not None:
            return int(pending)
        moment = now_iso()
        revision = ConditionReport(
            public_id=new_public_id(),
            copy_id=original.copy_id,
            loan_id=original.loan_id,
            kind=original.kind,
            status="draft",
            overall=original.overall,
            unchanged=False,
            outcome=original.outcome,
            skip_reason=original.skip_reason,
            needs_inspection=original.needs_inspection,
            comment=original.comment,
            previous_id=original.previous_id,
            revises_id=original.id,
            revision=original.revision + 1,
            revision_reason=motive,
            catalog_version=catalog_version(session),
            observed_at=original.observed_at,
            created_at=moment,
            author_id=actor.user_id,
        )
        session.add(revision)
        session.flush()
        _carry(session, original.id, revision, moment, keep_change=True)
        audit.record(
            session,
            "condition.revision",
            "condition_report",
            original.id,
            user_id=actor.user_id,
            details={"revision": revision.id, "motif_saisi": True},
        )
        return revision.id


# --- Photographies ----------------------------------------------------------------------------------------------------
def photo_dir(media_root: Path) -> Path:
    return media_root / PHOTO_DIR


def add_photo(
    database: Database,
    media_root: Path,
    report_id: int,
    data: bytes,
    actor: Actor,
    *,
    lineage: str = "",
    zone: str = "",
) -> int:
    """Une photo dans un brouillon : contrôlée, réorientée, réduite et réencodée sans métadonnées (position GPS,
    appareil, date de prise de vue : rien ne survit)."""
    _require(actor, catalog.RECORD)
    with database.session(write=True) as session:
        report = _draft(session, report_id, actor)
        count = session.scalar(
            select(func.count())
            .select_from(ConditionPhoto)
            .where(ConditionPhoto.report_id == report.id, ConditionPhoto.removed_at.is_(None))
        )
        if (count or 0) >= MAX_PHOTOS:
            raise BusinessError(_("Douze photos au plus par constat."))
        if lineage and not session.scalar(
            select(ConditionFinding.id).where(
                ConditionFinding.report_id == report.id, ConditionFinding.lineage == lineage
            )
        ):
            raise BusinessError(_("Cette anomalie n’est plus dans le constat."))
        if zone and zone not in catalog.ZONES_BY_CODE:
            zone = ""
        stored: StoredImage = store_image(data, photo_dir(media_root))
        photo = ConditionPhoto(
            report_id=report.id,
            lineage=lineage or None,
            zone=zone or None,
            sha256=stored.sha256,
            width=stored.width,
            height=stored.height,
            bytes=stored.bytes,
            created_at=now_iso(),
            created_by=actor.user_id,
        )
        session.add(photo)
        session.flush()
        return photo.id


def _forget_file(session: Session, media_root: Path, digest: str) -> None:
    """Efface le fichier d'une photo que plus aucune ligne active n'utilise."""
    still = session.scalar(
        select(func.count())
        .select_from(ConditionPhoto)
        .where(ConditionPhoto.sha256 == digest, ConditionPhoto.removed_at.is_(None))
    )
    if still:
        return
    for name in (f"{digest}.webp", f"{digest}-v.webp"):
        (photo_dir(media_root) / name).unlink(missing_ok=True)


def remove_photo(database: Database, media_root: Path, photo_id: int, reason: str, actor: Actor) -> None:
    """D'un brouillon : la photo disparaît. D'un constat validé (droit de correction) : la ligne reste, datée et
    motivée, et le fichier est effacé (un visage, un document personnel photographié par erreur)."""
    with database.session(write=True) as session:
        photo = session.get(ConditionPhoto, photo_id)
        if photo is None or photo.removed_at is not None:
            return
        report = _report(session, photo.report_id)
        if report.status == "draft":
            _draft(session, report.id, actor)
            digest = photo.sha256
            session.delete(photo)
            session.flush()
            _forget_file(session, media_root, digest)
            return
        _require(actor, catalog.CORRECT)
        motive = _clean(reason, MAX_REASON)
        if not motive:
            raise FormErrors({"motif": _("Indiquez pourquoi la photo est retirée.")})
        photo.removed_at, photo.removed_by, photo.removal_reason = now_iso(), actor.user_id, motive
        session.flush()
        _forget_file(session, media_root, photo.sha256)
        audit.record(
            session,
            "condition.photo_removed",
            "condition_photo",
            photo.id,
            user_id=actor.user_id,
            details={"constat": report.id},
        )


# --- Référentiel ------------------------------------------------------------------------------------------------------
def _bump_catalog(session: Session, actor: Actor) -> None:
    set_setting(session, catalog.SETTING_CATALOG_VERSION, catalog_version(session) + 1, actor.user_id)


def rename_defect(database: Database, defect_id: int, label: str, actor: Actor, *, expected_version: int) -> None:
    """Le libellé change ; le code, et donc le sens des constats passés, jamais."""
    _require(actor, catalog.MANAGE)
    text = _clean(label, 80)
    if not text:
        raise FormErrors({"libelle": _("Indiquez le libellé.")})
    with database.session(write=True) as session:
        defect = session.get(DefectType, defect_id)
        if defect is None or defect.version != expected_version:
            raise BusinessError(_("Ce type a été modifié entre-temps : rechargez la page."))
        before = defect.label
        defect.label, defect.version, defect.updated_at, defect.updated_by = (
            text,
            defect.version + 1,
            now_iso(),
            actor.user_id,
        )
        _bump_catalog(session, actor)
        audit.record(
            session,
            "condition.defect_renamed",
            "condition_defect_type",
            defect.id,
            user_id=actor.user_id,
            details={"code": defect.code, "avant": before, "apres": text},
        )


def set_defect_active(database: Database, defect_id: int, active: bool, actor: Actor) -> None:
    """Retiré, un type n'est plus proposé ; les constats qui l'emploient restent lisibles, avec leur libellé d'alors."""
    _require(actor, catalog.MANAGE)
    with database.session(write=True) as session:
        defect = session.get(DefectType, defect_id)
        if defect is None:
            raise BusinessError(_("Ce type n’existe plus."))
        defect.status = "active" if active else "retired"
        defect.version, defect.updated_at, defect.updated_by = defect.version + 1, now_iso(), actor.user_id
        _bump_catalog(session, actor)
        audit.record(
            session, "condition.defect_active", "condition_defect_type", defect.id, user_id=actor.user_id,
            details={"code": defect.code, "actif": active},
        )  # fmt: skip


def _new_code(session: Session, family: str) -> str:
    """Un code stable tiré du nombre de types de la famille, jamais du libellé."""
    number = 1 + (session.scalar(select(func.count()).select_from(DefectType).where(DefectType.family == family)) or 0)
    code = f"{family}.custom_{number}"
    while session.scalar(select(DefectType.id).where(DefectType.code == code)) is not None:
        number += 1
        code = f"{family}.custom_{number}"
    return code


def _create_defect(
    session: Session, family: str, label: str, actor: Actor, *, sanitary: bool, status: str
) -> DefectType:
    last = session.scalar(select(func.max(DefectType.sort_order))) or 0
    moment = now_iso()
    defect = DefectType(
        code=_new_code(session, family), family=family, label=label, sanitary=sanitary, status=status,
        sort_order=last + 10, version=1, created_at=moment, updated_at=moment, updated_by=actor.user_id,
        proposed_by=actor.user_id if status == "proposed" else None,
    )  # fmt: skip
    session.add(defect)
    session.flush()
    return defect


def _checked_label(family: str, label: str) -> str:
    text = _clean(label, 80)
    errors: dict[str, str] = {}
    if family not in catalog.FAMILIES:
        errors["famille"] = _("Choisissez une famille.")
    if not text:
        errors["libelle"] = _("Indiquez le libellé.")
    if errors:
        raise FormErrors(errors)
    assert text is not None
    return text


def add_defect(database: Database, family: str, label: str, actor: Actor, *, sanitary: bool = False) -> str:
    """L'administrateur ajoute un type au référentiel global."""
    _require(actor, catalog.MANAGE)
    text = _checked_label(family, label)
    with database.session(write=True) as session:
        defect = _create_defect(session, family, text, actor, sanitary=sanitary, status="active")
        _bump_catalog(session, actor)
        audit.record(
            session, "condition.defect_added", "condition_defect_type", defect.id, user_id=actor.user_id,
            details={"code": defect.code, "famille": family},
        )  # fmt: skip
        return defect.code


def propose_defect(database: Database, family: str, label: str, actor: Actor, *, sanitary: bool = False) -> str:
    """Un bibliothécaire propose un type : utilisable aussitôt comme **remarque**, en attente de validation
    administrative ; le référentiel global ne change qu'avec elle."""
    _require(actor, catalog.PROPOSE)
    text = _checked_label(family, label)
    with database.session(write=True) as session:
        # Même libellé, casse et accents compris (« Étiquette » = « étiquette ») : la proposition existe déjà.
        same = next(
            (
                item
                for item in session.scalars(
                    select(DefectType).where(DefectType.family == family, DefectType.status != "retired")
                )
                if item.label.casefold() == text.casefold()
            ),
            None,
        )
        if same is not None:
            return same.code
        defect = _create_defect(session, family, text, actor, sanitary=sanitary, status="proposed")
        audit.record(
            session, "condition.defect_proposed", "condition_defect_type", defect.id, user_id=actor.user_id,
            details={"code": defect.code, "famille": family},
        )  # fmt: skip
        return defect.code


def review_defect(database: Database, defect_id: int, approve: bool, actor: Actor) -> None:
    """Validation administrative d'une proposition : elle rejoint le référentiel, ou elle est écartée (les constats
    qui l'ont employée gardent leur remarque telle quelle)."""
    _require(actor, catalog.MANAGE)
    with database.session(write=True) as session:
        defect = session.get(DefectType, defect_id)
        if defect is None or defect.status != "proposed":
            raise BusinessError(_("Cette proposition a déjà été traitée : rechargez la page."))
        moment = now_iso()
        defect.status = "active" if approve else "retired"
        defect.reviewed_by, defect.reviewed_at = actor.user_id, moment
        defect.version, defect.updated_at, defect.updated_by = defect.version + 1, moment, actor.user_id
        _bump_catalog(session, actor)
        audit.record(
            session, "condition.defect_reviewed", "condition_defect_type", defect.id, user_id=actor.user_id,
            details={"code": defect.code, "valide": approve},
        )  # fmt: skip


def set_check_modes(database: Database, departure: str, return_mode: str, actor: Actor) -> None:
    _require(actor, catalog.MANAGE)
    if departure not in catalog.CHECK_MODES or return_mode not in catalog.CHECK_MODES:
        raise FormErrors({"controle": _("Choisissez « Proposé » ou « Obligatoire ».")})
    with database.session(write=True) as session:
        set_setting(session, catalog.SETTING_DEPARTURE, departure, actor.user_id)
        set_setting(session, catalog.SETTING_RETURN, return_mode, actor.user_id)
        audit.record(
            session,
            "condition.settings",
            "settings",
            None,
            user_id=actor.user_id,
            details={"depart": departure, "retour": return_mode},
        )


# --- Conservation des photos ------------------------------------------------------------------------------------------
MAX_RETENTION_MONTHS = 240


def retention_months(session: Session) -> int:
    value = get_setting(session, catalog.SETTING_PHOTO_RETENTION, catalog.DEFAULT_PHOTO_RETENTION)
    return (
        int(value) if isinstance(value, int) and 1 <= value <= MAX_RETENTION_MONTHS else catalog.DEFAULT_PHOTO_RETENTION
    )


def set_retention(database: Database, months: int, actor: Actor) -> None:
    _require(actor, catalog.MANAGE)
    if not 1 <= months <= MAX_RETENTION_MONTHS:
        raise FormErrors({"conservation": _("Entre 1 et 240 mois.")})
    with database.session(write=True) as session:
        before = retention_months(session)
        set_setting(session, catalog.SETTING_PHOTO_RETENTION, months, actor.user_id)
        audit.record(
            session, "condition.retention", "settings", None, user_id=actor.user_id,
            details={"avant": before, "apres": months},
        )  # fmt: skip


def _months_before(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


@dataclass(frozen=True)
class PurgeItem:
    photo_id: int
    report_id: int
    copy_id: int
    sha256: str
    since: str  # la date de référence : clôture du prêt, sinon validation du constat


def _held(session: Session) -> set[int]:
    return set(session.scalars(select(PhotoHold.report_id).where(PhotoHold.lifted_at.is_(None))))


def purge_plan(session: Session, today: date) -> list[PurgeItem]:
    """Les photos dont la durée de conservation est écoulée. Jamais : celles d'un prêt encore en cours, d'un brouillon,
    ou d'un constat sous conservation justifiée. Le constat écrit, lui, reste."""
    from biblyo.modules.circulation.models import Loan

    cutoff = _months_before(today, retention_months(session)).isoformat()
    held = _held(session)
    rows = session.execute(
        select(ConditionPhoto, ConditionReport, Loan)
        .join(ConditionReport, ConditionReport.id == ConditionPhoto.report_id)
        .outerjoin(Loan, Loan.id == ConditionReport.loan_id)
        .where(ConditionPhoto.removed_at.is_(None), ConditionReport.status == "validated")
        .order_by(ConditionPhoto.id)
    ).all()
    plan = []
    for photo, report, loan in rows:
        if report.id in held:
            continue
        if loan is not None:
            closed = loan.returned_at or loan.cancelled_at
            if closed is None:
                continue  # prêt en cours : rien ne se purge
            reference = closed
        else:
            reference = report.validated_at or report.observed_at
        if reference[:10] <= cutoff:
            plan.append(PurgeItem(photo.id, report.id, report.copy_id, photo.sha256, reference[:10]))
    return plan


def purge_photos(database: Database, media_root: Path, actor: Actor, *, today: date | None = None) -> int:
    """Purge contrôlée : chaque photo échue est retirée (ligne gardée, datée et motivée), son fichier effacé ; une seule
    ligne de journal résume l'opération. Le journal existant n'est jamais touché."""
    _require(actor, catalog.MANAGE)
    with database.session(write=True) as session:
        months = retention_months(session)
        plan = purge_plan(session, today or date.today())
        if not plan:
            return 0
        moment = now_iso()
        reason = f"Durée de conservation écoulée ({months} mois)"
        for item in plan:
            photo = session.get(ConditionPhoto, item.photo_id)
            assert photo is not None
            photo.removed_at, photo.removed_by, photo.removal_reason = moment, actor.user_id, reason
        session.flush()
        for digest in {item.sha256 for item in plan}:
            _forget_file(session, media_root, digest)
        audit.record(
            session, "condition.photos_purged", "condition_photo", None, user_id=actor.user_id,
            details={"nombre": len(plan), "mois": months},
        )  # fmt: skip
        return len(plan)


def place_hold(database: Database, report_id: int, reason: str, review_on: str, actor: Actor) -> int:
    """Conservation justifiée (dossier non résolu) : les photos de ce constat échappent à la purge jusqu'à la levée."""
    _require(actor, catalog.CORRECT)
    motive = _clean(reason, MAX_REASON)
    errors: dict[str, str] = {}
    if not motive:
        errors["motif"] = _("Indiquez le motif de la conservation.")
    try:
        review = date.fromisoformat(review_on)
    except ValueError:
        review = None
    if review is None or review <= date.today():
        errors["reexamen"] = _("Indiquez une date de réexamen à venir.")
    if errors:
        raise FormErrors(errors)
    with database.session(write=True) as session:
        report = _report(session, report_id)
        if report.status != "validated":
            raise BusinessError(_("Seul un constat validé se conserve."))
        hold = PhotoHold(report_id=report.id, reason=motive, review_on=review_on, created_at=now_iso(),
                         created_by=actor.user_id)  # fmt: skip
        session.add(hold)
        session.flush()
        audit.record(
            session, "condition.hold", "condition_report", report.id, user_id=actor.user_id,
            details={"reexamen": review_on},
        )  # fmt: skip
        return hold.id


def lift_hold(database: Database, hold_id: int, actor: Actor) -> None:
    _require(actor, catalog.CORRECT)
    with database.session(write=True) as session:
        hold = session.get(PhotoHold, hold_id)
        if hold is None or hold.lifted_at is not None:
            return
        hold.lifted_at, hold.lifted_by = now_iso(), actor.user_id
        audit.record(session, "condition.hold_lifted", "condition_report", hold.report_id, user_id=actor.user_id)


def holds(session: Session, *, report_id: int | None = None) -> list[PhotoHold]:
    query = select(PhotoHold).where(PhotoHold.lifted_at.is_(None)).order_by(PhotoHold.review_on)
    if report_id is not None:
        query = query.where(PhotoHold.report_id == report_id)
    return list(session.scalars(query))
