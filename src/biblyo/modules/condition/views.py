# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état : ce que les écrans affichent (lot L9-B). Lecture seule.

Formulation **factuelle** : « Nouvelle anomalie constatée au retour du prêt n° 12 », jamais une responsabilité. Le
lecteur d'un prêt ne figure ici qu'avec le droit des historiques de prêt (`circulation.history`) ; sans lui, le prêt
n'est désigné que par son numéro.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from biblyo.core.i18n import _
from biblyo.core.models import User
from biblyo.modules.catalogue.models import Copy
from biblyo.modules.circulation.models import Loan
from biblyo.modules.holdings import repository as holdings

from . import catalog, service
from .illustration import Mark
from .models import ConditionFinding, ConditionPhoto, ConditionReport, DefectType


@dataclass(frozen=True)
class PhotoView:
    id: int
    lineage: str | None
    zone: str | None
    removed: bool
    removal_reason: str | None
    removed_at: str | None


@dataclass(frozen=True)
class FindingView:
    number: int
    lineage: str
    defect_code: str
    defect_label: str
    family_label: str
    zone: str
    zone_label: str
    view: str
    position: str | None
    position_label: str
    page: str | None
    severity: str
    severity_label: str
    change: str
    change_label: str
    comment: str | None
    photos: tuple[PhotoView, ...] = ()
    follow_up: str | None = None  # révision 0018 : « À surveiller », « Réparable », « À nettoyer »

    @property
    def closed(self) -> bool:
        return self.change in catalog.CLOSING_CHANGES

    @property
    def follow_up_label(self) -> str:
        return str(catalog.FOLLOW_UPS.get(self.follow_up or "", ""))

    @property
    def page_text(self) -> str:
        """« p. 12, 13, 47 » pour une liste de pages ; une ancienne saisie libre (« p. 12 », « garde ») telle quelle."""
        page = (self.page or "").strip()
        if not page:
            return ""
        return _("p. {pages}").format(pages=page) if page[0].isdigit() else page

    @property
    def page_count(self) -> int:
        return service.page_count(self.page) if self.page and self.page[0].isdigit() else 0

    @property
    def where(self) -> str:
        parts = [self.zone_label]
        if self.position_label:
            parts.append(self.position_label)
        if self.page:
            parts.append(self.page_text)
        return ", ".join(parts)

    def mark(self) -> Mark:
        return Mark(self.zone, self.position, self.severity, self.change, self.number)

    def as_known(self) -> FindingView:
        """La même anomalie vue depuis un constat suivant : elle est **déjà connue** (cercle), quelle qu'ait été son
        évolution dans le constat d'origine."""
        return replace(self, change="existing", change_label=str(_("Déjà connue")))


@dataclass(frozen=True)
class ReportView:
    id: int
    public_id: str
    copy_id: int
    loan_id: int | None
    kind: str
    kind_label: str
    status: str
    overall: str
    overall_label: str
    overall_badge: str
    unchanged: bool
    outcome: str | None
    outcome_label: str
    skip_label: str
    needs_inspection: bool
    comment: str | None
    observed_at: str
    validated_at: str | None
    author: str
    revision: int
    revises_id: int | None
    revision_reason: str | None
    superseded: bool
    previous_id: int | None
    findings: tuple[FindingView, ...] = ()
    photos: tuple[PhotoView, ...] = ()
    reader: str = ""  # seulement avec le droit des historiques de prêt
    loan_cancelled: bool = False  # le prêt a été annulé : le constat reste, comme ce qui a été vu
    initial_undocumented: bool = False  # retour d'un prêt sans constat de départ

    @property
    def active(self) -> tuple[FindingView, ...]:
        return tuple(item for item in self.findings if not item.closed)

    @property
    def marks(self) -> list[Mark]:
        return [item.mark() for item in self.active]

    @property
    def draft(self) -> bool:
        return self.status == "draft"

    @property
    def counts(self) -> dict[str, int]:
        found: dict[str, int] = {}
        for item in self.findings:
            found[item.change] = found.get(item.change, 0) + 1
        return found

    @property
    def headline(self) -> str:
        """Le fait, en une ligne : « Nouvelle anomalie constatée au retour du prêt n° 12 »."""
        counts = self.counts
        loan = _(" du prêt n° {n}").format(n=self.loan_id) if self.loan_id else ""
        if self.loan_cancelled:
            loan += _(" (prêt annulé)")
        if self.skip_label:
            return _("Départ sans contrôle d’état{loan} : {why}").format(loan=loan, why=self.skip_label)
        if self.unchanged:
            return _("Aucun changement constaté{loan}").format(loan=loan)
        news = counts.get("new", 0) + counts.get("worsened", 0)
        if self.kind == "return" and news and not self.initial_undocumented:
            text = (
                _("Nouvelle anomalie constatée au retour")
                if news == 1
                else _("Anomalies nouvelles ou aggravées constatées au retour")
            )
            return f"{text}{loan}"
        if self.outcome == "reserve":
            return _("Retour{loan} enregistré avec réserve : inspection à faire").format(loan=loan)
        if self.initial_undocumented:
            return _("Constat de retour{loan} — {mention}").format(loan=loan, mention=catalog.UNDOCUMENTED)
        return f"{self.kind_label}{loan}"


def _users(session: Session, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    return dict(session.execute(select(User.id, User.display_name).where(User.id.in_(ids))).all())


def _photos(session: Session, report_ids: Sequence[int]) -> dict[int, list[PhotoView]]:
    out: dict[int, list[PhotoView]] = {}
    if not report_ids:
        return out
    for photo in session.scalars(
        select(ConditionPhoto).where(ConditionPhoto.report_id.in_(list(report_ids))).order_by(ConditionPhoto.id)
    ):
        out.setdefault(photo.report_id, []).append(
            PhotoView(
                photo.id,
                photo.lineage,
                photo.zone,
                photo.removed_at is not None,
                photo.removal_reason,
                photo.removed_at,
            )
        )
    return out


def _numbers(session: Session, copy_id: int) -> dict[str, int]:
    """Un numéro stable par anomalie physique (lignée), dans l'ordre où elle a été vue pour la première fois."""
    lineages = session.scalars(
        select(ConditionFinding.lineage)
        .join(ConditionReport, ConditionReport.id == ConditionFinding.report_id)
        .where(ConditionReport.copy_id == copy_id)
        .order_by(ConditionFinding.id)
    )
    found: dict[str, int] = {}
    for lineage in lineages:
        found.setdefault(lineage, len(found) + 1)
    return found


def report_views(session: Session, reports: Sequence[ConditionReport], *, readers: bool = False) -> list[ReportView]:
    if not reports:
        return []
    ids = [report.id for report in reports]
    findings: dict[int, list[ConditionFinding]] = {}
    for item in session.scalars(
        select(ConditionFinding).where(ConditionFinding.report_id.in_(ids)).order_by(ConditionFinding.id)
    ):
        findings.setdefault(item.report_id, []).append(item)
    families = dict(session.execute(select(DefectType.code, DefectType.family)).all())
    pending = set(session.scalars(select(DefectType.code).where(DefectType.status == "proposed")))
    photos = _photos(session, ids)
    users = _users(session, {report.author_id for report in reports if report.author_id is not None})
    superseded = service._superseded(session)
    every_loan = {report.loan_id for report in reports if report.loan_id is not None}
    cancelled = (
        set(session.scalars(select(Loan.id).where(Loan.id.in_(every_loan), Loan.cancelled_at.is_not(None))))
        if every_loan
        else set()
    )
    numbers: dict[int, dict[str, int]] = {}
    names: dict[int, str] = {}
    if readers:
        loan_ids = {report.loan_id for report in reports if report.loan_id is not None}
        if loan_ids:
            from biblyo.modules.patrons.models import Patron
            from biblyo.modules.patrons.rules import display_name

            for loan_id, first, last, status in session.execute(
                select(Loan.id, Patron.first_name, Patron.last_name, Patron.status)
                .join(Patron, Patron.id == Loan.patron_id)
                .where(Loan.id.in_(loan_ids))
            ):
                names[loan_id] = display_name(first, last, status)
    out = []
    for report in reports:
        number = numbers.setdefault(report.copy_id, _numbers(session, report.copy_id))
        own = photos.get(report.id, [])
        items = []
        for item in findings.get(report.id, []):
            zone = catalog.ZONES_BY_CODE.get(item.zone)
            items.append(
                FindingView(
                    number.get(item.lineage, 0),
                    item.lineage,
                    item.defect_code,
                    # Le libellé du jour du constat : un renommage ultérieur ne réécrit rien.
                    item.defect_label
                    + (_(" (remarque, en attente de validation)") if item.defect_code in pending else ""),
                    str(catalog.FAMILIES.get(families.get(item.defect_code, ""), "")),
                    item.zone,
                    str(zone.label) if zone else item.zone,
                    zone.view if zone else "front",
                    item.position,
                    str(catalog.POSITIONS.get(item.position or "", "")),
                    item.page,
                    item.severity,
                    str(catalog.SEVERITIES[item.severity]),
                    item.change,
                    str(catalog.CHANGES[item.change]),
                    item.comment,
                    tuple(photo for photo in own if photo.lineage == item.lineage),
                    item.follow_up,
                )
            )
        out.append(
            ReportView(
                report.id,
                report.public_id,
                report.copy_id,
                report.loan_id,
                report.kind,
                str(catalog.REPORT_KINDS[report.kind]),
                report.status,
                report.overall,
                str(catalog.OVERALL[report.overall]),
                catalog.OVERALL_BADGES[report.overall],
                report.unchanged,
                report.outcome,
                str(catalog.RETURN_OUTCOMES.get(report.outcome or "", "")),
                str(catalog.SKIP_REASONS.get(report.skip_reason or "", "")),
                report.needs_inspection,
                report.comment,
                report.observed_at,
                report.validated_at,
                users.get(report.author_id or 0, _("compte supprimé") if report.author_id is None else ""),
                report.revision,
                report.revises_id,
                report.revision_reason,
                report.id in superseded,
                report.previous_id,
                tuple(items),
                tuple(own),
                names.get(report.loan_id or 0, ""),
                report.loan_id in cancelled,
                report.initial_undocumented,
            )
        )
    return out


def report_view(session: Session, report_id: int, *, readers: bool = False) -> ReportView | None:
    report = session.get(ConditionReport, report_id)
    return report_views(session, [report], readers=readers)[0] if report else None


@dataclass(frozen=True)
class CopyCondition:
    """L'état d'un exemplaire, pour sa fiche et le comptoir."""

    copy_id: int
    title: str
    barcode: str
    status: str
    last: ReportView | None
    reference: ReportView | None  # dernier constat où l'état a été regardé
    legacy_condition: str
    legacy_note: str
    timeline: tuple[ReportView, ...] = ()
    inspection: bool = False
    drafts: tuple[ReportView, ...] = field(default_factory=tuple)

    @property
    def active(self) -> tuple[FindingView, ...]:
        return self.reference.active if self.reference else ()


def copy_condition(
    session: Session, copy_id: int, *, readers: bool = False, user_id: int | None = None, with_timeline: bool = True
) -> CopyCondition | None:
    copy = session.get(Copy, copy_id)
    if copy is None:
        return None
    brief = holdings.briefs(session, [copy_id]).get(copy_id)
    every = list(
        session.scalars(
            select(ConditionReport)
            .where(ConditionReport.copy_id == copy_id, ConditionReport.status == "validated")
            .order_by(ConditionReport.observed_at.desc(), ConditionReport.id.desc())
        )
    )
    timeline = report_views(session, every, readers=readers) if with_timeline else []
    last = service.last_report(session, copy_id)
    reference = service.last_assessed(session, copy_id)
    wanted = [item for item in (last, reference) if item is not None]
    views = {view.id: view for view in report_views(session, wanted, readers=readers)}
    drafts: list[ReportView] = []
    if user_id is not None:
        own = list(
            session.scalars(
                select(ConditionReport).where(
                    ConditionReport.copy_id == copy_id,
                    ConditionReport.status == "draft",
                    ConditionReport.author_id == user_id,
                )
            )
        )
        drafts = report_views(session, own)
    last_view = views.get(last.id) if last else None
    return CopyCondition(
        copy_id,
        brief.title if brief else "",
        brief.barcode if brief else "",
        copy.status,
        last_view,
        views.get(reference.id) if reference else None,
        str(catalog.LEGACY_CONDITIONS.get(copy.condition or "", "")),
        copy.condition_note or "",
        tuple(timeline),
        bool(last_view and last_view.needs_inspection),
        tuple(drafts),
    )


# --- Comparaison ------------------------------------------------------------------------------------------------------
GROUPS: tuple[tuple[str, str], ...] = (
    ("new", _("Nouvelles anomalies")),
    ("worsened", _("Anomalies aggravées")),
    ("existing", _("Anomalies déjà connues, inchangées")),
    ("improved", _("Anomalies atténuées")),
    ("repaired", _("Réparations")),
    ("resolved", _("Anomalies disparues")),
)


@dataclass(frozen=True)
class Comparison:
    """Un constat face à sa référence (départ du prêt, sinon dernier état regardé). Sans référence, rien n'est dit
    « inchangé » : seules les anomalies du constat sont listées, comme constatées."""

    reference: ReportView | None
    reference_kind: str  # « departure », « last » ou « none »
    current: ReportView | None
    groups: tuple[tuple[str, str, tuple[FindingView, ...]], ...]

    @property
    def photo_pairs(self) -> list[tuple[str, tuple[PhotoView, ...], tuple[PhotoView, ...]]]:
        """Photos avant / après, anomalie par anomalie (même lignée), puis celles du livre en général."""
        if self.current is None or self.reference is None:
            return []
        before = {item.lineage: item for item in self.reference.findings}
        pairs = []
        for item in self.current.findings:
            old = before.get(item.lineage)
            shown_before = tuple(photo for photo in (old.photos if old else ()) if not photo.removed)
            shown_after = tuple(photo for photo in item.photos if not photo.removed)
            if shown_before or shown_after:
                pairs.append((f"{item.number}. {item.defect_label} — {item.where}", shown_before, shown_after))
        general_before = tuple(p for p in self.reference.photos if p.lineage is None and not p.removed)
        general_after = tuple(p for p in self.current.photos if p.lineage is None and not p.removed)
        if general_before or general_after:
            pairs.append((str(_("Le livre en général")), general_before, general_after))
        return pairs

    @property
    def reference_label(self) -> str:
        if self.reference_kind == "departure":
            return _("Constat de départ du prêt")
        if self.reference_kind == "last":
            return _("Dernier état connu (pas de constat de départ pour ce prêt)")
        return _("Aucun constat antérieur : l’état au départ est inconnu")


def compare(reference: ReportView | None, reference_kind: str, current: ReportView | None) -> Comparison:
    groups = []
    if current is not None:
        for code, label in GROUPS:
            items = tuple(item for item in current.findings if item.change == code)
            if code == "existing" and reference is None:
                continue  # sans référence, « inchangé » ne se dit pas
            if items:
                groups.append((code, str(label), items))
    return Comparison(reference, reference_kind if reference else "none", current, tuple(groups))
