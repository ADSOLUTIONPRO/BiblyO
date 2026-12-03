# SPDX-License-Identifier: EUPL-1.2
"""Complétude du carnet d'état d'un exemplaire (lot L11-E) : ce qui est **renseigné** dans son carnet.

Trois mesures distinctes, jamais confondues :

- la complétude **bibliographique** de la notice (lot L10-C, `catalogue/completeness.py`), une par œuvre ;
- l'**état physique** synthétique de l'exemplaire (lot L10-E, `condition/care.py`) : bon état, à nettoyer… ;
- la complétude du **carnet**, ici, une par exemplaire physique.

C'est un pourcentage de **remplissage**, jamais une note de qualité : un livre très abîmé, bien constaté, est à 100 % ;
un livre comme neuf jamais contrôlé, à 0 %.

**Constat de référence** : le dernier constat validé où l'état a été regardé (ni un départ sans contrôle, ni un
constat « non évalué » sans anomalie), révisions comprises ; à défaut, le brouillon le plus récent (constat en cours) ;
à défaut, rien : le carnet n'est pas commencé.

Étapes et poids. Une étape sans objet sort du calcul, comme pour la notice :

==========================  =====  ==============================================================================
Étape                       Poids  Faite quand
==========================  =====  ==============================================================================
Évaluation                  20     un constat regarde l'état : validé, ou en cours avec un état ou une anomalie
État général                20     l'état général est choisi (« Comme neuf » à « Très abîmé »)
Examen du livre             20     des anomalies sont localisées, ou l'état est vérifié et validé (« inchangé », ou
                                   état choisi sans anomalie : aucun défaut constaté explicitement)
Anomalies documentées       15     chaque anomalie a sa position précise ou sa page (au prorata) ; **sans objet**
                                   sans anomalie : aucune anomalie fictive n'est demandée pour atteindre 100 %
Informations obligatoires   10     retour de prêt : son issue (aucun changement, modification, réparation…) ;
                                   sans objet pour les autres constats
Validation                  15     le constat est validé : il ne change plus
==========================  =====  ==============================================================================

``pourcentage = arrondi(100 × Σ poids faits / Σ poids applicables)``. Les photographies restent facultatives : elles
ne comptent pas.

**Statut** du carnet, un seul, du plus urgent au plus rassurant :

- ``never`` : jamais contrôlé ;
- ``draft`` : brouillon en cours, aucun constat validé ;
- ``missing`` : dernier constat validé, mais des données manquent ;
- ``stale`` : contrôle à actualiser : validé il y a plus de 24 mois, ou un entretien (réparation faite, nettoyage
  effectué) est venu après : l'état a pu changer ;
- ``old`` : constat ancien mais valide : validé il y a plus de 12 mois ;
- ``valid`` : constat validé, à jour.

Un brouillon ouvert sur un exemplaire déjà constaté est signalé à part (``has_draft``), sans changer le statut. Un
livre jamais contrôlé n'est **jamais** présenté « sans défaut » : ``no_defect`` exige un constat validé.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from biblyo.core.i18n import _
from biblyo.modules.condition import catalog
from biblyo.modules.condition.models import CareDecision, ConditionFinding, ConditionPhoto, ConditionReport

#: Au-delà, un constat validé reste valide mais est signalé « ancien ».
OLD_MONTHS = 12
#: Au-delà, le contrôle est « à actualiser ».
REFRESH_MONTHS = 24
#: Un entretien postérieur au constat (l'état a pu changer) rend le contrôle « à actualiser ».
CHANGING_CARE = frozenset({"repair_done", "cleaned"})

STEPS: tuple[tuple[str, str, int], ...] = (
    ("evaluation", _("Évaluation"), 20),
    ("overall", _("État général"), 20),
    ("inspection", _("Examen du livre"), 20),
    ("documentation", _("Anomalies documentées"), 15),
    ("required", _("Informations obligatoires"), 10),
    ("validation", _("Validation"), 15),
)
STEP_HINTS: dict[str, str] = {
    "evaluation": _("Un constat regarde l’état du livre."),
    "overall": _("L’état général est choisi."),
    "inspection": _("Des anomalies sont localisées, ou l’état est vérifié et validé."),
    "documentation": _("Chaque anomalie a sa position précise ou sa page."),
    "required": _("Un retour de prêt dit ce qui a été constaté."),
    "validation": _("Le constat est validé : il ne change plus."),
}
#: code → (libellé, pastille, pictogramme)
STATUSES: dict[str, tuple[str, str, str]] = {
    "never": (_("Jamais contrôlé"), "neutral", "unknown"),
    "draft": (_("Brouillon en cours"), "due", "edit"),
    "missing": (_("Données manquantes"), "due", "alert"),
    "stale": (_("À actualiser"), "late", "clock"),
    "old": (_("Constat ancien, valide"), "info", "clock"),
    "valid": (_("Constat validé"), "ok", "check"),
}
PRIORITY = tuple(STATUSES)
#: Statuts où un constat validé fait foi.
CHECKED = frozenset({"missing", "stale", "old", "valid"})
STALE_REASONS: dict[str, str] = {
    "age": _("Dernier constat de plus de {months} mois").format(months=REFRESH_MONTHS),
    "care": _("Entretien postérieur au dernier constat : l’état a pu changer"),
}
CHUNK = 500


@dataclass(frozen=True)
class FindingFacts:
    zone: str
    severity: str
    position: str | None = None
    page: str | None = None
    change: str = "new"

    @property
    def active(self) -> bool:
        """Toujours portée par le livre : ni réparée ni résolue dans ce constat."""
        return self.change not in catalog.CLOSING_CHANGES

    @property
    def documented(self) -> bool:
        return bool(self.position or self.page)


@dataclass(frozen=True)
class ReportFacts:
    id: int
    kind: str
    status: str
    overall: str
    observed_at: str
    unchanged: bool = False
    outcome: str | None = None
    skip_reason: str | None = None
    findings: tuple[FindingFacts, ...] = ()

    @property
    def validated(self) -> bool:
        return self.status == "validated"

    @property
    def active_findings(self) -> tuple[FindingFacts, ...]:
        return tuple(item for item in self.findings if item.active)

    @property
    def assessed(self) -> bool:
        """L'état a été regardé : la même règle que le service du carnet (`service._assessed`)."""
        return self.skip_reason is None and (self.overall != "not_assessed" or bool(self.findings))

    @property
    def observed(self) -> bool:
        """Un brouillon où quelque chose a déjà été noté : un état ou une anomalie."""
        return self.overall != "not_assessed" or bool(self.findings)


@dataclass(frozen=True)
class Step:
    code: str
    label: str
    weight: int
    state: str  # done, partial, missing, na
    earned: float = 0.0

    @property
    def hint(self) -> str:
        return str(STEP_HINTS[self.code])


@dataclass(frozen=True)
class Carnet:
    copy_id: int
    status: str
    percent: int
    steps: tuple[Step, ...] = ()
    report_id: int | None = None  # constat de référence
    observed_at: str = ""  # date du dernier constat validé qui fait foi ; vide sinon
    overall: str = ""  # état général de ce constat ; vide sans constat validé
    severities: frozenset[str] = frozenset()  # anomalies encore portées par le livre
    zones: frozenset[str] = frozenset()
    views: frozenset[str] = frozenset()  # vues de l'illustration (couvertures, dos, tranches…)
    findings: int = 0
    photos: int = 0  # photos non retirées du carnet
    draft_id: int | None = None  # brouillon en cours, le plus récent
    validated: int = 0  # constats validés qui font foi
    stale_reason: str = ""
    no_defect: bool = False  # constat validé, état choisi, aucune anomalie portée : jamais sans contrôle
    care: str = ""  # dernière décision d'entretien (lot L10-E), quelle que soit sa date
    age_months: int = 0  # âge du dernier constat validé, en mois entiers

    @property
    def is_stale(self) -> bool:
        """À actualiser, même si des données manquent par ailleurs."""
        return bool(self.stale_reason)

    @property
    def is_old(self) -> bool:
        """Ancien mais valide : plus de 12 mois, pas encore à actualiser."""
        return self.is_checked and not self.is_stale and self.age_months >= OLD_MONTHS

    @property
    def label(self) -> str:
        return str(STATUSES[self.status][0])

    @property
    def badge(self) -> str:
        return STATUSES[self.status][1]

    @property
    def icon(self) -> str:
        return STATUSES[self.status][2]

    @property
    def is_checked(self) -> bool:
        """Un constat validé fait foi : la couverture des contrôles."""
        return self.status in CHECKED

    @property
    def has_draft(self) -> bool:
        return self.draft_id is not None

    @property
    def is_complete(self) -> bool:
        return self.percent >= 100

    @property
    def missing_steps(self) -> tuple[Step, ...]:
        return tuple(step for step in self.steps if step.state in ("missing", "partial"))

    @property
    def stale_text(self) -> str:
        return str(STALE_REASONS.get(self.stale_reason, ""))

    @property
    def overall_label(self) -> str:
        return str(catalog.OVERALL.get(self.overall, "")) if self.overall else ""

    @property
    def day(self) -> str:
        """« 14/05/2026 » : le jour du dernier constat validé, ou vide."""
        if not self.observed_at:
            return ""
        return f"{self.observed_at[8:10]}/{self.observed_at[5:7]}/{self.observed_at[:4]}"


def months_between(start: date, end: date) -> int:
    """Mois entiers écoulés : du 14 mai au 13 juin, 0 ; au 14 juin, 1."""
    months = (end.year - start.year) * 12 + end.month - start.month
    return months - 1 if end.day < start.day else months


def _day(iso: str) -> date | None:
    try:
        return date.fromisoformat(iso[:10])
    except ValueError:
        return None


_LABELS: dict[str, str] = {}
_UNSTARTED: tuple[Step, ...] = ()


def _label(code: str, label: object) -> str:
    """Le libellé traduit d'une étape, une fois par processus : un fonds entier se calcule sans retraduire."""
    if code not in _LABELS:
        _LABELS[code] = str(label)
    return _LABELS[code]


def _unstarted() -> tuple[Step, ...]:
    """Les étapes d'un carnet jamais commencé : les mêmes pour tous, calculées une fois."""
    global _UNSTARTED  # cache de module, sans état propre à une requête
    if not _UNSTARTED:
        _UNSTARTED = tuple(
            Step(code, _label(code, label), weight, "na" if code in ("documentation", "required") else "missing")
            for code, label, weight in STEPS
        )
    return _UNSTARTED


def _steps(report: ReportFacts | None) -> tuple[Step, ...]:
    """Les étapes du constat de référence, chacune faite, partielle, manquante ou sans objet."""
    if report is None:
        return _unstarted()
    out: list[Step] = []
    findings = report.active_findings
    for code, label, weight in STEPS:
        state = "missing"
        earned = 0.0
        if report is not None:
            if code == "evaluation":
                state = "done" if report.validated or report.observed else "missing"
            elif code == "overall":
                state = "done" if report.overall != "not_assessed" else "missing"
            elif code == "inspection":
                verified = report.validated and (report.unchanged or report.overall != "not_assessed")
                state = "done" if findings or verified else "missing"
            elif code == "documentation":
                if not findings:
                    state = "na"
                else:
                    share = sum(1 for item in findings if item.documented) / len(findings)
                    state = "done" if share == 1 else ("partial" if share else "missing")
                    earned = weight * share
            elif code == "required":  # seul un retour de prêt a une information obligatoire de plus : son issue
                state = ("done" if report.outcome else "missing") if report.kind == "return" else "na"
            elif code == "validation":
                state = "done" if report.validated else "missing"
        elif code in ("documentation", "required"):
            state = "na"  # rien n'est constaté : aucune anomalie, aucun retour à documenter
        if state == "done":
            earned = float(weight)
        out.append(Step(code, _label(code, label), weight, state, earned))
    return tuple(out)


def percent_of(steps: Iterable[Step]) -> int:
    items = [step for step in steps if step.state != "na"]
    total = sum(step.weight for step in items)
    if not total:
        return 0
    return max(0, min(100, round(100 * sum(step.earned for step in items) / total)))


def evaluate(
    copy_id: int,
    reference: ReportFacts | None,
    draft: ReportFacts | None,
    *,
    today: date,
    validated: int = 0,
    photos: int = 0,
    care_after: str | None = None,
    care: str = "",
) -> Carnet:
    """Le carnet d'un exemplaire. `reference` : son dernier constat validé où l'état a été regardé ; `draft` : son
    brouillon le plus récent ; `care_after` : le dernier entretien postérieur à `reference`, s'il y en a un."""
    basis = reference if reference is not None else draft
    steps = _steps(basis)
    percent = percent_of(steps)
    stale_reason = ""
    age = 0
    if reference is not None:
        observed = _day(reference.observed_at)
        age = months_between(observed, today) if observed else 0
        if care_after in CHANGING_CARE:
            stale_reason = "care"
        elif age >= REFRESH_MONTHS:
            stale_reason = "age"
    if reference is None:
        status = "draft" if draft is not None else "never"
    elif percent < 100:
        status = "missing"  # à actualiser ou non : le signal reste (`stale_reason`), le manque passe d'abord
    elif stale_reason:
        status = "stale"
    elif age >= OLD_MONTHS:
        status = "old"
    else:
        status = "valid"
    findings = reference.active_findings if reference else ()
    return Carnet(
        copy_id=copy_id,
        status=status,
        percent=percent,
        steps=steps,
        report_id=basis.id if basis else None,
        observed_at=reference.observed_at if reference else "",
        overall=reference.overall if reference and reference.overall != "not_assessed" else "",
        severities=frozenset(item.severity for item in findings),
        zones=frozenset(item.zone for item in findings),
        views=frozenset(
            catalog.ZONES_BY_CODE[item.zone].view for item in findings if item.zone in catalog.ZONES_BY_CODE
        ),
        findings=len(findings),
        photos=photos,
        draft_id=draft.id if draft is not None else None,
        validated=validated,
        stale_reason=stale_reason,
        no_defect=reference is not None and not findings and reference.overall != "not_assessed",
        care=care,
        age_months=age if reference is not None else 0,
    )


# --- Lecture groupée --------------------------------------------------------------------------------------------------
def _chunks(values: Sequence[int], size: int = CHUNK) -> Iterator[list[int]]:
    for start in range(0, len(values), size):
        yield list(values[start : start + size])


@dataclass
class _Raw:
    reports: list[Any] = field(default_factory=list)  # lignes de `condition_reports`, en colonnes
    drafts: list[Any] = field(default_factory=list)


def carnets(session: Session, copy_ids: Sequence[int], *, today: date | None = None) -> dict[int, Carnet]:
    """Le carnet de chaque exemplaire, en quelques requêtes par tranche de 500, quel que soit leur nombre."""
    from biblyo.modules.holdings.availability import today as local_today

    day = today or local_today()
    ids = list(dict.fromkeys(copy_ids))
    raw: dict[int, _Raw] = defaultdict(_Raw)
    for part in _chunks(ids):
        for row in session.execute(
            select(
                ConditionReport.id,
                ConditionReport.copy_id,
                ConditionReport.kind,
                ConditionReport.status,
                ConditionReport.overall,
                ConditionReport.observed_at,
                ConditionReport.unchanged,
                ConditionReport.outcome,
                ConditionReport.skip_reason,
                ConditionReport.revises_id,
            )
            .where(ConditionReport.copy_id.in_(part))
            .order_by(ConditionReport.observed_at, ConditionReport.id)
        ):
            (raw[row.copy_id].reports if row.status == "validated" else raw[row.copy_id].drafts).append(row)
    effective_rows: dict[int, list[Any]] = {}
    drafts: dict[int, Any] = {}
    finding_rows: dict[int, list[FindingFacts]] = defaultdict(list)
    wanted: list[int] = []
    for copy_id, item in raw.items():
        replaced = {row.revises_id for row in item.reports if row.revises_id is not None}
        effective_rows[copy_id] = [row for row in item.reports if row.id not in replaced]
        wanted += [row.id for row in effective_rows[copy_id]]
        if item.drafts:
            drafts[copy_id] = item.drafts[-1]
            wanted.append(item.drafts[-1].id)
    for part in _chunks(wanted):
        for report_id, zone, severity, position, page, change in session.execute(
            select(
                ConditionFinding.report_id,
                ConditionFinding.zone,
                ConditionFinding.severity,
                ConditionFinding.position,
                ConditionFinding.page,
                ConditionFinding.change,
            ).where(ConditionFinding.report_id.in_(part))
        ):
            finding_rows[report_id].append(FindingFacts(zone, severity, position, page, change))
    photos: dict[int, int] = defaultdict(int)
    for part in _chunks(wanted):
        for report_id, count in session.execute(
            select(ConditionPhoto.report_id, func.count())
            .where(ConditionPhoto.report_id.in_(part), ConditionPhoto.removed_at.is_(None))
            .group_by(ConditionPhoto.report_id)
        ):
            photos[report_id] = count
    last_care: dict[int, CareDecision] = {}
    for part in _chunks(ids):
        for decision in session.scalars(
            select(CareDecision).where(CareDecision.copy_id.in_(part)).order_by(CareDecision.id)
        ):
            last_care[decision.copy_id] = decision

    def facts(row: Any) -> ReportFacts:
        return ReportFacts(
            id=row.id,
            kind=row.kind,
            status=row.status,
            overall=row.overall,
            observed_at=row.observed_at,
            unchanged=bool(row.unchanged),
            outcome=row.outcome,
            skip_reason=row.skip_reason,
            findings=tuple(finding_rows.get(row.id, ())),
        )

    out: dict[int, Carnet] = {}
    for copy_id in ids:
        effective = [facts(row) for row in effective_rows.get(copy_id, [])]
        assessed = [item for item in effective if item.assessed]
        reference = assessed[-1] if assessed else None
        draft_row = drafts.get(copy_id)
        latest = last_care.get(copy_id)
        care_after = (
            latest.action
            if latest is not None and reference is not None and latest.created_at >= reference.observed_at
            else None
        )
        out[copy_id] = evaluate(
            copy_id,
            reference,
            facts(draft_row) if draft_row is not None else None,
            today=day,
            validated=len(effective),
            photos=sum(photos.get(item.id, 0) for item in effective),
            care_after=care_after,
            care=latest.action if latest is not None else "",
        )
    return out


@dataclass(frozen=True)
class CarnetSummary:
    """Les carnets d'un ensemble d'exemplaires : une œuvre, une série, une sélection filtrée."""

    total: int = 0
    counts: dict[str, int] = field(default_factory=dict)
    average: int = 0  # moyenne des pourcentages de remplissage
    drafts: int = 0  # brouillons en cours, y compris sur un exemplaire déjà constaté

    @property
    def checked(self) -> int:
        return sum(count for status, count in self.counts.items() if status in CHECKED)

    @property
    def coverage(self) -> int:
        """Part des exemplaires ayant un constat validé qui fait foi : la couverture des contrôles, distincte du
        remplissage."""
        return round(100 * self.checked / self.total) if self.total else 0

    @property
    def never(self) -> int:
        return self.counts.get("never", 0)

    @property
    def stale(self) -> int:
        return self.counts.get("stale", 0)

    def count(self, status: str) -> int:
        return self.counts.get(status, 0)


def summarize(items: Iterable[Carnet]) -> CarnetSummary:
    found = list(items)
    if not found:
        return CarnetSummary()
    counts: dict[str, int] = defaultdict(int)
    for item in found:
        counts[item.status] += 1
    return CarnetSummary(
        total=len(found),
        counts=dict(counts),
        average=round(sum(item.percent for item in found) / len(found)),
        drafts=sum(1 for item in found if item.has_draft),
    )
