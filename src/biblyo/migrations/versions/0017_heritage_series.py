# SPDX-License-Identifier: EUPL-1.2
"""Informations communes des séries (complément L11) : public, présentation, catégories héritées par les tomes.

Révision 0017. **Aucune donnée existante n'est modifiée** : les colonnes et la table ajoutées sont vides, ou à zéro.

- `series.audience` : public cible de la série (mêmes valeurs que celui d'une notice), vide.
- `series.summary` : résumé ou présentation de la série, vide. Jamais recopié dans les résumés des tomes.
- `series_tags` (nouvelle) : catégories de la série, prises dans les étiquettes existantes (`tags`), sans liste à part.
- `works.audience_inherited` : 1 quand le public de la notice est celui de sa série principale (gardé dans
  `works.audience`, que la recherche, les filtres et la complétude lisent déjà) ; 0 sinon. **Toutes les notices
  existantes gardent leur public, à 0** : l'harmonisation des séries se propose ensuite, à l'écran, avec aperçu et
  confirmation, jamais d'elle-même.
- `work_tags.inherited` : 1 pour une étiquette présente seulement parce que la série la porte ; 0 pour une étiquette
  propre à la notice (toutes celles d'avant).
- `catalogue_runs` (nouvelle) : listes de travail d'un compte (L11-K5, L11-N6) : les notices ou exemplaires d'une
  sélection ou d'un filtre, dans leur ordre, pour les compléter l'un après l'autre (« Enregistrer et suivant »).
  Aucune donnée du catalogue n'y est : ce n'est que l'ordre d'un parcours.

Descente : **refusée** dès qu'une donnée nouvelle existe (public ou présentation d'une série, catégorie de série,
public ou étiquette héritée) ; la voie de retour est alors la sauvegarde prise avant la migration. Sinon : tables
nouvelles supprimées (les parcours en cours, simples listes de travail, sont abandonnés), colonnes nouvelles retirées.
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

AUDIENCES = ("children", "teen", "adult", "all")


def _in(values: tuple[str, ...]) -> str:
    return ",".join(f"'{value}'" for value in values)


def upgrade() -> None:
    op.execute(
        "ALTER TABLE series ADD COLUMN audience TEXT"
        f" CONSTRAINT ck_series_audience_values CHECK (audience IN ({_in(AUDIENCES)}))"
    )
    op.execute("ALTER TABLE series ADD COLUMN summary TEXT")
    op.execute(
        "ALTER TABLE works ADD COLUMN audience_inherited INTEGER DEFAULT 0 NOT NULL"
        " CONSTRAINT ck_works_audience_inherited_bool CHECK (audience_inherited IN (0, 1))"
    )
    op.execute(
        "ALTER TABLE work_tags ADD COLUMN inherited INTEGER DEFAULT 0 NOT NULL"
        " CONSTRAINT ck_work_tags_inherited_bool CHECK (inherited IN (0, 1))"
    )
    op.execute(
        """CREATE TABLE series_tags (
        series_id INTEGER NOT NULL,
        tag_id INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        created_by INTEGER,
        CONSTRAINT pk_series_tags PRIMARY KEY (series_id, tag_id),
        CONSTRAINT fk_series_tags_series_id_series FOREIGN KEY(series_id) REFERENCES series (id) ON DELETE CASCADE,
        CONSTRAINT fk_series_tags_tag_id_tags FOREIGN KEY(tag_id) REFERENCES tags (id) ON DELETE CASCADE,
        CONSTRAINT fk_series_tags_created_by_users FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE SET NULL
    ) STRICT"""
    )
    op.execute("CREATE INDEX ix_series_tags_tag_id ON series_tags (tag_id)")
    op.execute(
        """CREATE TABLE catalogue_runs (
        id INTEGER NOT NULL,
        public_id TEXT NOT NULL,
        user_id INTEGER NOT NULL,
        entity TEXT NOT NULL,
        label TEXT NOT NULL,
        items TEXT NOT NULL,
        source TEXT,
        created_at TEXT NOT NULL,
        CONSTRAINT pk_catalogue_runs PRIMARY KEY (id),
        CONSTRAINT uq_catalogue_runs_public_id UNIQUE (public_id),
        CONSTRAINT ck_catalogue_runs_entity_values CHECK (entity IN ('work','copy')),
        CONSTRAINT fk_catalogue_runs_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
    ) STRICT"""
    )
    op.execute("CREATE INDEX ix_catalogue_runs_user_id ON catalogue_runs (user_id)")


def _refusals(connection) -> list[str]:
    # Requêtes faites de constantes de cette révision : aucune saisie n'y entre.
    checks = (
        ("SELECT COUNT(*) FROM series WHERE audience IS NOT NULL", "série(s) avec un public"),
        ("SELECT COUNT(*) FROM series WHERE summary IS NOT NULL", "série(s) avec une présentation"),
        ("SELECT COUNT(*) FROM series_tags", "catégorie(s) de série"),
        ("SELECT COUNT(*) FROM works WHERE audience_inherited = 1", "notice(s) au public hérité"),
        ("SELECT COUNT(*) FROM work_tags WHERE inherited = 1", "étiquette(s) héritée(s)"),
    )
    found = []
    for query, label in checks:
        count = connection.execute(text(query)).scalar()
        if count:
            found.append(f"{count} {label}")
    return found


def downgrade() -> None:
    refusals = _refusals(op.get_bind())
    if refusals:
        raise RuntimeError(
            "Descente refusée : " + ", ".join(refusals) + ". Restaurez la sauvegarde prise avant la migration."
        )
    op.execute("DROP TABLE catalogue_runs")
    op.execute("DROP TABLE series_tags")
    op.execute("ALTER TABLE work_tags DROP COLUMN inherited")
    op.execute("ALTER TABLE works DROP COLUMN audience_inherited")
    op.execute("ALTER TABLE series DROP COLUMN summary")
    op.execute("ALTER TABLE series DROP COLUMN audience")
