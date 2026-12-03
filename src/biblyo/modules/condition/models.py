# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état des livres (lot L9-B, révision 0015). Quatre tables **nouvelles** ; aucune table existante n'est
modifiée, et les anciens champs `copies.condition` et `copies.condition_note` restent tels quels.

- `condition_defect_types` : le référentiel des anomalies, administrable ; le `code` ne change jamais de sens.
- `condition_reports` : un constat daté sur un exemplaire, lié ou non à un prêt. Un brouillon se modifie ; un constat
  **validé est immuable** (déclencheurs `trg_condition_reports_*`) : une correction crée une révision (`revises_id`),
  journalisée, et l'original reste lisible.
- `condition_findings` : les anomalies d'un constat. `lineage` suit **la même anomalie physique** d'un constat au
  suivant : c'est ce qui permet de dire « inchangée », « aggravée », « réparée ».
- `condition_photos` : des photographies réencodées (sans EXIF ni position), rangées dans `media/etat/`. Une photo
  d'un constat validé ne disparaît pas de la base : son retrait est daté, motivé et journalisé, et le fichier effacé.

Aucune colonne ne nomme un lecteur : le lien au lecteur passe par le prêt, et ne se montre qu'avec le droit des
historiques de prêt.
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from biblyo.core.models_base import TABLE_OPTIONS, Base, IntBool

from .catalog import CHANGES, FAMILIES, FOLLOW_UPS, OVERALL, REPORT_KINDS, RETURN_OUTCOMES, SEVERITIES, SKIP_REASONS


def _in(values: dict[str, str]) -> str:
    return ",".join(f"'{value}'" for value in values)


class DefectType(Base):
    __tablename__ = "condition_defect_types"
    __table_args__ = (
        CheckConstraint(f"family IN ({_in(FAMILIES)})", name="family_values"),
        CheckConstraint("status IN ('active','proposed','retired')", name="status_values"),
        CheckConstraint("version >= 1", name="version_positive"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    family: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    sanitary: Mapped[bool] = mapped_column(IntBool, nullable=False, default=False, server_default=text("0"))
    #: « active » : proposé à tous ; « proposed » : proposé par un bibliothécaire, utilisable comme remarque, en attente
    #: de validation administrative ; « retired » : plus proposé, les constats qui l'emploient restent lisibles.
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active", server_default=text("'active'"))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    proposed_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[str | None] = mapped_column(Text)

    @property
    def active(self) -> bool:
        return self.status == "active"


class ConditionReport(Base):
    __tablename__ = "condition_reports"
    __table_args__ = (
        CheckConstraint(f"kind IN ({_in(REPORT_KINDS)})", name="kind_values"),
        CheckConstraint("status IN ('draft','validated')", name="status_values"),
        CheckConstraint(f"overall IN ({_in(OVERALL)})", name="overall_values"),
        CheckConstraint(
            f"outcome IS NULL OR (kind = 'return' AND outcome IN ({_in(RETURN_OUTCOMES)}))", name="outcome_values"
        ),
        CheckConstraint(
            f"skip_reason IS NULL OR (kind = 'departure' AND overall = 'not_assessed'"
            f" AND skip_reason IN ({_in(SKIP_REASONS)}))",
            name="skip_values",
        ),
        CheckConstraint("status = 'draft' OR validated_at IS NOT NULL", name="validated_dated"),
        CheckConstraint("(revises_id IS NULL) = (revision = 1)", name="revision_numbered"),
        CheckConstraint("revises_id IS NULL OR revision_reason IS NOT NULL", name="revision_reasoned"),
        CheckConstraint(
            "kind NOT IN ('departure','return') OR loan_id IS NOT NULL OR status = 'draft'", name="loan_linked"
        ),
        Index("ix_condition_reports_copy", "copy_id", "observed_at"),
        Index("ix_condition_reports_loan", "loan_id"),
        Index("ux_condition_reports_revises", "revises_id", unique=True),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    copy_id: Mapped[int] = mapped_column(Integer, ForeignKey("copies.id", ondelete="RESTRICT"), nullable=False)
    loan_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("loans.id", ondelete="RESTRICT"))
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="draft")
    overall: Mapped[str] = mapped_column(Text, nullable=False, default="not_assessed")
    unchanged: Mapped[bool] = mapped_column(IntBool, nullable=False, default=False, server_default=text("0"))
    outcome: Mapped[str | None] = mapped_column(Text)
    skip_reason: Mapped[str | None] = mapped_column(Text)
    needs_inspection: Mapped[bool] = mapped_column(IntBool, nullable=False, default=False, server_default=text("0"))
    #: Retour d'un prêt sans constat de départ : « État initial non documenté », jamais un état inventé.
    initial_undocumented: Mapped[bool] = mapped_column(
        IntBool, nullable=False, default=False, server_default=text("0")
    )
    comment: Mapped[str | None] = mapped_column(Text)
    previous_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("condition_reports.id", ondelete="RESTRICT"))
    revises_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("condition_reports.id", ondelete="RESTRICT"))
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    revision_reason: Mapped[str | None] = mapped_column(Text)
    catalog_version: Mapped[int] = mapped_column(Integer, nullable=False)
    observed_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    validated_at: Mapped[str | None] = mapped_column(Text)
    author_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    validated_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))


class ConditionFinding(Base):
    __tablename__ = "condition_findings"
    __table_args__ = (
        CheckConstraint(f"severity IN ({_in(SEVERITIES)})", name="severity_values"),
        CheckConstraint(f"change IN ({_in(CHANGES)})", name="change_values"),
        CheckConstraint(f"follow_up IN ({_in(FOLLOW_UPS)})", name="follow_up_values"),
        Index("ux_condition_findings_lineage", "report_id", "lineage", unique=True),
        Index("ix_condition_findings_lineage", "lineage"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("condition_reports.id", ondelete="CASCADE"), nullable=False
    )
    defect_type_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("condition_defect_types.id", ondelete="RESTRICT"), nullable=False
    )
    defect_code: Mapped[str] = mapped_column(Text, nullable=False)
    #: Le libellé et la version du type au moment du constat : renommer un type ne réécrit jamais un constat passé.
    defect_label: Mapped[str] = mapped_column(Text, nullable=False)
    defect_version: Mapped[int] = mapped_column(Integer, nullable=False)
    zone: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[str | None] = mapped_column(Text)
    page: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    change: Mapped[str] = mapped_column(Text, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    lineage: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    #: Révision 0018 (L11-O) : la suite choisie à la déclaration (« À surveiller », « Réparable », « À nettoyer »).
    #: Vide pour une anomalie reprise d'un constat précédent : la décision d'entretien a déjà été prise.
    follow_up: Mapped[str | None] = mapped_column(Text)


class ConditionPhoto(Base):
    __tablename__ = "condition_photos"
    __table_args__ = (
        CheckConstraint("removed_at IS NULL OR removal_reason IS NOT NULL", name="removal_reasoned"),
        Index("ix_condition_photos_report", "report_id"),
        Index("ix_condition_photos_sha256", "sha256"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("condition_reports.id", ondelete="CASCADE"), nullable=False
    )
    lineage: Mapped[str | None] = mapped_column(Text)  # l'anomalie photographiée, si la photo en montre une
    zone: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    removed_at: Mapped[str | None] = mapped_column(Text)
    removed_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    removal_reason: Mapped[str | None] = mapped_column(Text)


class PhotoHold(Base):
    """Conservation justifiée des photos d'un constat au-delà de la durée réglée (dossier non résolu) : motif, auteur,
    date de réexamen. Levée, elle reste dans la base, datée."""

    __tablename__ = "condition_photo_holds"
    __table_args__ = (
        CheckConstraint("lifted_at IS NULL OR lifted_at >= created_at", name="lifted_after"),
        Index("ix_condition_photo_holds_report", "report_id"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("condition_reports.id", ondelete="RESTRICT"), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    review_on: Mapped[str] = mapped_column(Text, nullable=False)  # date calendaire de réexamen
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    lifted_at: Mapped[str | None] = mapped_column(Text)
    lifted_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))


CARE_ACTIONS = ("to_clean", "cleaned", "to_examine", "repair_possible", "repair_done", "cleared")


class CareDecision(Base):
    """Décision d'entretien explicite sur un exemplaire (révision 0016, L10-E) : « à nettoyer », « nettoyage
    effectué », « à examiner », « réparation possible », « réparation faite », « rien à faire ». Prise par une personne,
    datée, éventuellement liée au constat qui l'a motivée ; jamais déduite d'une note. La dernière fait foi ; aucune ne
    se modifie ni ne s'efface (journal d'entretien)."""

    __tablename__ = "copy_care_decisions"
    __table_args__ = (
        CheckConstraint("action IN (" + ",".join(f"'{a}'" for a in CARE_ACTIONS) + ")", name="action_values"),
        Index("ix_copy_care_decisions_copy_id_id", "copy_id", "id"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    copy_id: Mapped[int] = mapped_column(Integer, ForeignKey("copies.id", ondelete="RESTRICT"), nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    report_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("condition_reports.id", ondelete="RESTRICT"))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
