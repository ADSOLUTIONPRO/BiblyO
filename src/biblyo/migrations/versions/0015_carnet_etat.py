# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état des livres (lot L9-B).

Révision 0015. Cinq tables **nouvelles** ; aucune table existante n'est modifiée, aucune donnée existante n'est
réécrite. Les anciens champs `copies.condition` et `copies.condition_note` restent tels quels : ils sont affichés comme
« état noté dans la fiche », jamais convertis en constat daté. **Aucun constat n'est inventé** : un prêt en cours au
moment de la migration n'a pas de constat de départ, et le retour le dit.

- `condition_defect_types` : le référentiel des anomalies (65 types en huit familles), amorcé ici avec des **codes
  stables** et une version ; ensuite administré par l'administrateur (renommer, retirer, ajouter, valider) ; un
  bibliothécaire **propose** un type, utilisable aussitôt comme remarque, que l'administrateur valide ou écarte ;
- `condition_reports` : constats datés (initial, départ, retour, contrôle, réparation). Un constat **validé est
  immuable** : déclencheurs `trg_condition_reports_frozen` et `trg_condition_reports_kept`. Une correction crée une
  révision (`revises_id`, motif obligatoire) ; l'original reste ;
- `condition_findings` : anomalies d'un constat (type, **libellé et version du type à cette date**, zone, position,
  page, gravité, évolution, commentaire) ; figées avec leur constat (`trg_condition_findings_*`) : renommer un type ne
  réécrit aucun constat passé ;
- `condition_photos` : photographies (fichiers réencodés dans `media/etat/`, donc dans les sauvegardes) ; d'un constat
  validé, seul le retrait daté et motivé est possible (`trg_condition_photos_*`) ;
- `condition_photo_holds` : conservation justifiée des photos d'un constat au-delà de la durée réglée (dossier non
  résolu), avec motif, auteur et date de réexamen.

Un retour sans constat de départ porte `initial_undocumented` : « État initial non documenté ».

Droits nouveaux : `condition.view`, `condition.record`, `condition.skip`, `condition.correct`, `condition.propose`,
`condition.manage`. L'administrateur a déjà tout. Bibliothécaire : voir, constater, départ sans contrôle, corriger,
proposer un type d'anomalie. Bénévole : voir,
constater. Consultation : voir. Chaque ajout est inscrit dans `role_permission_changes`. Le lecteur d'un prêt reste
derrière le droit existant `circulation.history`.

Réglages : contrôle au départ et au retour **proposé** à la mise à jour (déploiement progressif : le comptoir
fonctionne comme avant) ; l'administrateur l'impose (« obligatoire »). Photos : conservées 36 mois après la clôture du
prêt, puis purgées par une opération contrôlée, qui ne touche ni aux constats écrits ni au journal.

Descente : **refusée** dès qu'un constat existe (il serait perdu) ; la voie de retour est alors la sauvegarde prise
avant la migration. Sinon : droits retirés, réglages effacés, tables et déclencheurs supprimés.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from alembic import op
from sqlalchemy import text

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

FAMILIES = ("cover", "spine", "binding", "corner", "pages", "edges", "annex", "sanitary")
KINDS = ("initial", "departure", "return", "inspection", "repair")
OVERALL = ("as_new", "very_good", "good", "acceptable", "poor", "very_damaged", "not_assessed")
OUTCOMES = ("unchanged", "changed", "needs_repair", "reserve")
SKIPS = ("rush", "sealed", "remote", "other")
SEVERITIES = ("minor", "moderate", "major", "critical")
CHANGES = ("existing", "new", "worsened", "improved", "repaired", "resolved")

#: Amorce du référentiel, écrite ici pour ne dépendre d'aucun code courant : (code, famille, libellé, sanitaire).
DEFECTS: tuple[tuple[str, str, str, int], ...] = (
    ("cover.scratch", "cover", "Rayure", 0), ("cover.crease", "cover", "Pli", 0),
    ("cover.dog_ear", "cover", "Coin corné", 0), ("cover.tear", "cover", "Déchirure", 0),
    ("cover.hole", "cover", "Perforation", 0), ("cover.writing", "cover", "Écriture", 0),
    ("cover.stain", "cover", "Tache", 0), ("cover.rub", "cover", "Frottement", 0),
    ("cover.fading", "cover", "Décoloration", 0), ("cover.dent", "cover", "Choc", 0),
    ("cover.lamination", "cover", "Pelliculage abîmé", 0), ("cover.damp", "cover", "Humidité", 0),
    ("spine.tear", "spine", "Déchirure", 0), ("spine.crack", "spine", "Fissure", 0),
    ("spine.crush", "spine", "Écrasement", 0), ("spine.crease", "spine", "Pliure", 0),
    ("spine.cap", "spine", "Coiffe endommagée", 0), ("spine.faded_title", "spine", "Marquage effacé", 0),
    ("spine.detached", "spine", "Dos décollé", 0),
    ("binding.glue", "binding", "Colle détachée", 0), ("binding.hinge", "binding", "Charnière rompue", 0),
    ("binding.staples", "binding", "Agrafes dégradées", 0), ("binding.sewing", "binding", "Couture défaite", 0),
    ("binding.loose_gathering", "binding", "Cahier desserré", 0),
    ("binding.loose_pages", "binding", "Pages désolidarisées", 0),
    ("corner.dog_ear", "corner", "Coin corné", 0), ("corner.bent", "corner", "Coin plié", 0),
    ("corner.crushed", "corner", "Coin écrasé", 0), ("corner.torn", "corner", "Coin déchiré", 0),
    ("corner.missing", "corner", "Coin manquant", 0), ("corner.delaminated", "corner", "Coin délaminé", 0),
    ("pages.crease", "pages", "Pliure", 0), ("pages.stain", "pages", "Tache", 0),
    ("pages.annotation", "pages", "Annotation", 0), ("pages.highlight", "pages", "Surlignage", 0),
    ("pages.scribble", "pages", "Griffonnage", 0), ("pages.tear", "pages", "Déchirure", 0),
    ("pages.detached", "pages", "Page détachée", 0), ("pages.missing", "pages", "Page manquante", 0),
    ("pages.wavy", "pages", "Page gondolée", 0), ("pages.stuck", "pages", "Pages collées", 0),
    ("pages.illustration", "pages", "Illustration abîmée", 0),
    ("edges.dirt", "edges", "Salissure", 0), ("edges.stain", "edges", "Tache", 0),
    ("edges.yellowing", "edges", "Jaunissement", 0), ("edges.dent", "edges", "Choc", 0),
    ("edges.warp", "edges", "Déformation", 0), ("edges.damp", "edges", "Trace d’humidité", 0),
    ("annex.jacket_missing", "annex", "Jaquette manquante", 0),
    ("annex.jacket_damaged", "annex", "Jaquette endommagée", 0),
    ("annex.poster_missing", "annex", "Poster manquant", 0), ("annex.poster_damaged", "annex", "Poster endommagé", 0),
    ("annex.map_missing", "annex", "Carte manquante", 0), ("annex.map_damaged", "annex", "Carte endommagée", 0),
    ("annex.booklet_missing", "annex", "Livret manquant", 0),
    ("annex.booklet_damaged", "annex", "Livret endommagé", 0),
    ("annex.disc_missing", "annex", "CD ou DVD manquant", 0), ("annex.disc_damaged", "annex", "CD ou DVD endommagé", 0),
    ("annex.other_missing", "annex", "Autre élément manquant", 0),
    ("annex.other_damaged", "annex", "Autre élément endommagé", 0),
    ("sanitary.odour", "sanitary", "Odeur", 1), ("sanitary.damp", "sanitary", "Humidité", 1),
    ("sanitary.mould", "sanitary", "Traces suspectes de moisissure", 1),
    ("sanitary.insects", "sanitary", "Insectes", 1), ("sanitary.heavy_dirt", "sanitary", "Salissure importante", 1),
)  # fmt: skip
GRANTS: dict[str, tuple[str, ...]] = {
    "librarian": (
        "condition.view",
        "condition.record",
        "condition.skip",
        "condition.correct",
        "condition.propose",
    ),
    "volunteer": ("condition.view", "condition.record"),
    "viewer": ("condition.view",),
}
SETTINGS: dict[str, object] = {
    "condition.departure_check": "proposed",
    "condition.return_check": "proposed",
    "condition.catalog_version": 1,
    "condition.photo_retention_months": 36,  # après la clôture du prêt (ou la validation d'un constat hors prêt)
}
TRIGGERS = (
    "trg_condition_reports_frozen", "trg_condition_reports_kept", "trg_condition_findings_frozen_insert",
    "trg_condition_findings_frozen_update", "trg_condition_findings_frozen_delete",
    "trg_condition_photos_frozen_insert", "trg_condition_photos_frozen_update", "trg_condition_photos_kept",
)  # fmt: skip
#: Colonnes d'un constat validé qui ne changent plus. Restent libres : `author_id` et `validated_by`, que la
#: suppression d'un compte remet à NULL (ON DELETE SET NULL).
REPORT_FROZEN = (
    "id", "public_id", "copy_id", "loan_id", "kind", "status", "overall", "unchanged", "outcome", "skip_reason",
    "needs_inspection", "initial_undocumented", "comment", "previous_id", "revises_id", "revision", "revision_reason", "catalog_version",
    "observed_at", "created_at", "validated_at",
)  # fmt: skip
PHOTO_FROZEN = ("id", "report_id", "lineage", "zone", "sha256", "width", "height", "bytes", "created_at")
VALIDATED = "(SELECT status FROM condition_reports WHERE id = {ref}.report_id) = 'validated'"


def _in(values: tuple[str, ...]) -> str:
    return ",".join(f"'{value}'" for value in values)


def _changed(columns: tuple[str, ...]) -> str:
    return " OR ".join(f"NEW.{column} IS NOT OLD.{column}" for column in columns)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def upgrade() -> None:
    op.execute(
        f"""CREATE TABLE condition_defect_types (
        id INTEGER NOT NULL,
        code TEXT NOT NULL,
        family TEXT NOT NULL,
        label TEXT NOT NULL,
        sanitary INTEGER DEFAULT 0 NOT NULL,
        status TEXT DEFAULT 'active' NOT NULL,
        sort_order INTEGER NOT NULL,
        version INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        updated_by INTEGER,
        proposed_by INTEGER,
        reviewed_by INTEGER,
        reviewed_at TEXT,
        CONSTRAINT pk_condition_defect_types PRIMARY KEY (id),
        CONSTRAINT ck_condition_defect_types_family_values CHECK (family IN ({_in(FAMILIES)})),
        CONSTRAINT ck_condition_defect_types_status_values CHECK (status IN ('active','proposed','retired')),
        CONSTRAINT ck_condition_defect_types_version_positive CHECK (version >= 1),
        CONSTRAINT uq_condition_defect_types_code UNIQUE (code),
        CONSTRAINT fk_condition_defect_types_updated_by_users FOREIGN KEY(updated_by) REFERENCES users (id)
            ON DELETE SET NULL,
        CONSTRAINT fk_condition_defect_types_proposed_by_users FOREIGN KEY(proposed_by) REFERENCES users (id)
            ON DELETE SET NULL,
        CONSTRAINT fk_condition_defect_types_reviewed_by_users FOREIGN KEY(reviewed_by) REFERENCES users (id)
            ON DELETE SET NULL
    ) STRICT"""
    )
    op.execute(
        f"""CREATE TABLE condition_reports (
        id INTEGER NOT NULL,
        public_id TEXT NOT NULL,
        copy_id INTEGER NOT NULL,
        loan_id INTEGER,
        kind TEXT NOT NULL,
        status TEXT NOT NULL,
        overall TEXT NOT NULL,
        unchanged INTEGER DEFAULT 0 NOT NULL,
        outcome TEXT,
        skip_reason TEXT,
        needs_inspection INTEGER DEFAULT 0 NOT NULL,
        initial_undocumented INTEGER DEFAULT 0 NOT NULL,
        comment TEXT,
        previous_id INTEGER,
        revises_id INTEGER,
        revision INTEGER NOT NULL,
        revision_reason TEXT,
        catalog_version INTEGER NOT NULL,
        observed_at TEXT NOT NULL,
        created_at TEXT NOT NULL,
        validated_at TEXT,
        author_id INTEGER,
        validated_by INTEGER,
        CONSTRAINT pk_condition_reports PRIMARY KEY (id),
        CONSTRAINT ck_condition_reports_kind_values CHECK (kind IN ({_in(KINDS)})),
        CONSTRAINT ck_condition_reports_status_values CHECK (status IN ('draft','validated')),
        CONSTRAINT ck_condition_reports_overall_values CHECK (overall IN ({_in(OVERALL)})),
        CONSTRAINT ck_condition_reports_outcome_values CHECK (outcome IS NULL OR (kind = 'return'
            AND outcome IN ({_in(OUTCOMES)}))),
        CONSTRAINT ck_condition_reports_skip_values CHECK (skip_reason IS NULL OR (kind = 'departure'
            AND overall = 'not_assessed' AND skip_reason IN ({_in(SKIPS)}))),
        CONSTRAINT ck_condition_reports_validated_dated CHECK (status = 'draft' OR validated_at IS NOT NULL),
        CONSTRAINT ck_condition_reports_revision_numbered CHECK ((revises_id IS NULL) = (revision = 1)),
        CONSTRAINT ck_condition_reports_revision_reasoned CHECK (revises_id IS NULL OR revision_reason IS NOT NULL),
        CONSTRAINT ck_condition_reports_loan_linked CHECK (kind NOT IN ('departure','return') OR loan_id IS NOT NULL
            OR status = 'draft'),
        CONSTRAINT uq_condition_reports_public_id UNIQUE (public_id),
        CONSTRAINT fk_condition_reports_copy_id_copies FOREIGN KEY(copy_id) REFERENCES copies (id) ON DELETE RESTRICT,
        CONSTRAINT fk_condition_reports_loan_id_loans FOREIGN KEY(loan_id) REFERENCES loans (id) ON DELETE RESTRICT,
        CONSTRAINT fk_condition_reports_previous_id_condition_reports FOREIGN KEY(previous_id)
            REFERENCES condition_reports (id) ON DELETE RESTRICT,
        CONSTRAINT fk_condition_reports_revises_id_condition_reports FOREIGN KEY(revises_id)
            REFERENCES condition_reports (id) ON DELETE RESTRICT,
        CONSTRAINT fk_condition_reports_author_id_users FOREIGN KEY(author_id) REFERENCES users (id) ON DELETE SET NULL,
        CONSTRAINT fk_condition_reports_validated_by_users FOREIGN KEY(validated_by) REFERENCES users (id)
            ON DELETE SET NULL
    ) STRICT"""
    )
    op.execute("CREATE INDEX ix_condition_reports_copy ON condition_reports (copy_id, observed_at)")
    op.execute("CREATE INDEX ix_condition_reports_loan ON condition_reports (loan_id)")
    op.execute("CREATE UNIQUE INDEX ux_condition_reports_revises ON condition_reports (revises_id)")
    op.execute(
        f"""CREATE TABLE condition_findings (
        id INTEGER NOT NULL,
        report_id INTEGER NOT NULL,
        defect_type_id INTEGER NOT NULL,
        defect_code TEXT NOT NULL,
        defect_label TEXT NOT NULL,
        defect_version INTEGER NOT NULL,
        zone TEXT NOT NULL,
        position TEXT,
        page TEXT,
        severity TEXT NOT NULL,
        change TEXT NOT NULL,
        comment TEXT,
        lineage TEXT NOT NULL,
        created_at TEXT NOT NULL,
        CONSTRAINT pk_condition_findings PRIMARY KEY (id),
        CONSTRAINT ck_condition_findings_severity_values CHECK (severity IN ({_in(SEVERITIES)})),
        CONSTRAINT ck_condition_findings_change_values CHECK (change IN ({_in(CHANGES)})),
        CONSTRAINT fk_condition_findings_report_id_condition_reports FOREIGN KEY(report_id)
            REFERENCES condition_reports (id) ON DELETE CASCADE,
        CONSTRAINT fk_condition_findings_defect_type_id_condition_defect_types FOREIGN KEY(defect_type_id)
            REFERENCES condition_defect_types (id) ON DELETE RESTRICT
    ) STRICT"""
    )
    op.execute("CREATE INDEX ix_condition_findings_lineage ON condition_findings (lineage)")
    op.execute("CREATE UNIQUE INDEX ux_condition_findings_lineage ON condition_findings (report_id, lineage)")
    op.execute(
        """CREATE TABLE condition_photos (
        id INTEGER NOT NULL,
        report_id INTEGER NOT NULL,
        lineage TEXT,
        zone TEXT,
        sha256 TEXT NOT NULL,
        width INTEGER NOT NULL,
        height INTEGER NOT NULL,
        bytes INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        created_by INTEGER,
        removed_at TEXT,
        removed_by INTEGER,
        removal_reason TEXT,
        CONSTRAINT pk_condition_photos PRIMARY KEY (id),
        CONSTRAINT ck_condition_photos_removal_reasoned CHECK (removed_at IS NULL OR removal_reason IS NOT NULL),
        CONSTRAINT fk_condition_photos_report_id_condition_reports FOREIGN KEY(report_id)
            REFERENCES condition_reports (id) ON DELETE CASCADE,
        CONSTRAINT fk_condition_photos_created_by_users FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE SET NULL,
        CONSTRAINT fk_condition_photos_removed_by_users FOREIGN KEY(removed_by) REFERENCES users (id) ON DELETE SET NULL
    ) STRICT"""
    )
    op.execute("CREATE INDEX ix_condition_photos_report ON condition_photos (report_id)")
    op.execute("CREATE INDEX ix_condition_photos_sha256 ON condition_photos (sha256)")
    op.execute(
        """CREATE TABLE condition_photo_holds (
        id INTEGER NOT NULL,
        report_id INTEGER NOT NULL,
        reason TEXT NOT NULL,
        review_on TEXT NOT NULL,
        created_at TEXT NOT NULL,
        created_by INTEGER,
        lifted_at TEXT,
        lifted_by INTEGER,
        CONSTRAINT pk_condition_photo_holds PRIMARY KEY (id),
        CONSTRAINT ck_condition_photo_holds_lifted_after CHECK (lifted_at IS NULL OR lifted_at >= created_at),
        CONSTRAINT fk_condition_photo_holds_report_id_condition_reports FOREIGN KEY(report_id)
            REFERENCES condition_reports (id) ON DELETE RESTRICT,
        CONSTRAINT fk_condition_photo_holds_created_by_users FOREIGN KEY(created_by) REFERENCES users (id)
            ON DELETE SET NULL,
        CONSTRAINT fk_condition_photo_holds_lifted_by_users FOREIGN KEY(lifted_by) REFERENCES users (id)
            ON DELETE SET NULL
    ) STRICT"""
    )
    op.execute("CREATE INDEX ix_condition_photo_holds_report ON condition_photo_holds (report_id)")
    _triggers()
    _seed()


def _triggers() -> None:
    frozen = "Constat validé : il ne se modifie plus. Une correction crée une révision."
    op.execute(
        f"""CREATE TRIGGER trg_condition_reports_frozen BEFORE UPDATE ON condition_reports
        WHEN OLD.status = 'validated' AND ({_changed(REPORT_FROZEN)})
        BEGIN SELECT RAISE(ABORT, '{frozen}'); END"""
    )
    op.execute(
        f"""CREATE TRIGGER trg_condition_reports_kept BEFORE DELETE ON condition_reports
        WHEN OLD.status = 'validated' BEGIN SELECT RAISE(ABORT, '{frozen}'); END"""
    )
    for event, ref in (("INSERT", "NEW"), ("UPDATE", "OLD"), ("DELETE", "OLD")):
        op.execute(
            f"""CREATE TRIGGER trg_condition_findings_frozen_{event.lower()} BEFORE {event} ON condition_findings
            WHEN {VALIDATED.format(ref=ref)} BEGIN SELECT RAISE(ABORT, '{frozen}'); END"""
        )
    op.execute(
        f"""CREATE TRIGGER trg_condition_photos_frozen_insert BEFORE INSERT ON condition_photos
        WHEN {VALIDATED.format(ref="NEW")} BEGIN SELECT RAISE(ABORT, '{frozen}'); END"""
    )
    op.execute(
        f"""CREATE TRIGGER trg_condition_photos_frozen_update BEFORE UPDATE ON condition_photos
        WHEN {VALIDATED.format(ref="OLD")} AND ({_changed(PHOTO_FROZEN)}
            OR (OLD.removed_at IS NOT NULL AND (NEW.removed_at IS NOT OLD.removed_at
                OR NEW.removal_reason IS NOT OLD.removal_reason)))
        BEGIN SELECT RAISE(ABORT, 'Photo d’un constat validé : seul son retrait, daté et motivé, est possible.'); END"""
    )
    op.execute(
        f"""CREATE TRIGGER trg_condition_photos_kept BEFORE DELETE ON condition_photos
        WHEN {VALIDATED.format(ref="OLD")} BEGIN SELECT RAISE(ABORT, '{frozen}'); END"""
    )


def _seed() -> None:
    connection = op.get_bind()
    moment = _now()
    for rank, (code, family, label, sanitary) in enumerate(DEFECTS, start=1):
        connection.execute(
            text(
                "INSERT INTO condition_defect_types (code, family, label, sanitary, status, sort_order, version,"
                " created_at, updated_at) VALUES (:code, :family, :label, :sanitary, 'active', :rank, 1, :at, :at)"
            ),
            {"code": code, "family": family, "label": label, "sanitary": sanitary, "rank": rank * 10, "at": moment},
        )
    for key, value in SETTINGS.items():
        connection.execute(
            text("INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (:key, :value, :at)"),
            {"key": key, "value": json.dumps(value), "at": moment},
        )
    added: dict[str, list[str]] = {}
    for role, permissions in GRANTS.items():
        role_id = connection.execute(text("SELECT id FROM roles WHERE code = :code"), {"code": role}).scalar()
        if role_id is None:
            continue
        for permission in permissions:
            present = connection.execute(
                text("SELECT 1 FROM role_permissions WHERE role_id = :role AND permission = :permission"),
                {"role": role_id, "permission": permission},
            ).first()
            if present:
                continue
            connection.execute(
                text("INSERT INTO role_permissions (role_id, permission) VALUES (:role, :permission)"),
                {"role": role_id, "permission": permission},
            )
            connection.execute(
                text(
                    "INSERT INTO role_permission_changes (revision, role_id, permission, change, applied_at)"
                    " VALUES (:revision, :role, :permission, 'added', :at)"
                ),
                {"revision": revision, "role": role_id, "permission": permission, "at": moment},
            )
            added.setdefault(role, []).append(permission)
    connection.execute(
        text(
            "INSERT INTO audit_log (at, user_id, action, entity_type, entity_id, details)"
            " VALUES (:at, NULL, 'migration.condition', 'migration', NULL, :details)"
        ),
        {"at": moment, "details": json.dumps({"revision": revision, "types": len(DEFECTS), "droits": added},
                                             ensure_ascii=False)},
    )  # fmt: skip


def downgrade() -> None:
    connection = op.get_bind()
    reports = connection.execute(text("SELECT COUNT(*) FROM condition_reports")).scalar()
    if reports:
        raise RuntimeError(
            f"Descente refusée : {reports} constat(s) d'état existent. Restaurez la sauvegarde prise avant la migration."
        )
    for role_id, permission in connection.execute(
        text("SELECT role_id, permission FROM role_permission_changes WHERE revision = :revision ORDER BY id DESC"),
        {"revision": revision},
    ).all():
        connection.execute(
            text("DELETE FROM role_permissions WHERE role_id = :role AND permission = :permission"),
            {"role": role_id, "permission": permission},
        )
    connection.execute(text("DELETE FROM role_permission_changes WHERE revision = :revision"), {"revision": revision})
    for key in SETTINGS:
        connection.execute(text("DELETE FROM settings WHERE key = :key"), {"key": key})
    for trigger in TRIGGERS:
        op.execute(f"DROP TRIGGER {trigger}")
    for table in (
        "condition_photo_holds",
        "condition_photos",
        "condition_findings",
        "condition_reports",
        "condition_defect_types",
    ):
        op.execute(f"DROP TABLE {table}")
