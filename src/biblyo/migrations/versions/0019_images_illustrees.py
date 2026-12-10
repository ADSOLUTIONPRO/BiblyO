# SPDX-License-Identifier: EUPL-1.2
"""Portraits, logos et illustrations de série (lot L12-F) : une image par personne, éditeur ou série, avec sa nature,
son origine, son crédit et sa licence.

Révision 0019. Elle **crée** `entity_images` : pour une personne (`agent_id`), un éditeur (`publisher_id`) ou une série
(`series_id`), exactement l'un des trois, au plus une image chacun ; l'image elle-même est une ligne de `media_files`
(fichier contrôlé et réencodé, rangé sous son empreinte). Sa nature (photographie, dessin, logo), son origine (le Club,
un ayant droit, une licence libre, le domaine public), son crédit, sa licence et son adresse d'origine sont conservés,
avec la personne qui l'a rattachée. **Aucune ligne existante n'est modifiée** ; aucune image n'est créée par la
révision.

Descente : **refusée dès qu'une image est rattachée** (la voie de retour est alors la sauvegarde prise avant la
migration). Sinon, la table est retirée ; tout le reste est tel qu'avant.
"""

from __future__ import annotations

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

NATURES = ("photo", "dessin", "logo")
RIGHTS = ("club", "ayant_droit", "licence_libre", "domaine_public")


def _in(values: tuple[str, ...]) -> str:
    return ",".join(f"'{value}'" for value in values)


STATEMENTS = (
    f"""CREATE TABLE entity_images (
        id INTEGER NOT NULL,
        agent_id INTEGER,
        publisher_id INTEGER,
        series_id INTEGER,
        media_id INTEGER NOT NULL,
        nature TEXT NOT NULL,
        rights TEXT NOT NULL,
        credit TEXT,
        license TEXT,
        source_url TEXT,
        created_by INTEGER,
        created_at TEXT NOT NULL,
        CONSTRAINT pk_entity_images PRIMARY KEY (id),
        CONSTRAINT fk_entity_images_agent_id_agents FOREIGN KEY (agent_id) REFERENCES agents (id) ON DELETE CASCADE,
        CONSTRAINT fk_entity_images_publisher_id_publishers
            FOREIGN KEY (publisher_id) REFERENCES publishers (id) ON DELETE CASCADE,
        CONSTRAINT fk_entity_images_series_id_series FOREIGN KEY (series_id) REFERENCES series (id) ON DELETE CASCADE,
        CONSTRAINT fk_entity_images_media_id_media_files
            FOREIGN KEY (media_id) REFERENCES media_files (id) ON DELETE RESTRICT,
        CONSTRAINT fk_entity_images_created_by_users FOREIGN KEY (created_by) REFERENCES users (id) ON DELETE SET NULL,
        CONSTRAINT uq_entity_images_agent_id UNIQUE (agent_id),
        CONSTRAINT uq_entity_images_publisher_id UNIQUE (publisher_id),
        CONSTRAINT uq_entity_images_series_id UNIQUE (series_id),
        CONSTRAINT ck_entity_images_one_owner
            CHECK ((agent_id IS NOT NULL) + (publisher_id IS NOT NULL) + (series_id IS NOT NULL) = 1),
        CONSTRAINT ck_entity_images_nature_values CHECK (nature IN ({_in(NATURES)})),
        CONSTRAINT ck_entity_images_rights_values CHECK (rights IN ({_in(RIGHTS)}))
    ) STRICT""",
)


def upgrade() -> None:
    bind = op.get_bind()
    for statement in STATEMENTS:
        bind.exec_driver_sql(statement)


def downgrade() -> None:
    bind = op.get_bind()
    images = bind.exec_driver_sql("SELECT COUNT(*) FROM entity_images").scalar() or 0
    if images:
        raise RuntimeError(
            f"Descente refusée : {images} image(s) rattachée(s), jamais supprimée(s) par un retour arrière."
            " Restaurez la sauvegarde prise avant la migration."
        )
    bind.exec_driver_sql("DROP TABLE entity_images")
