# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état en 3D (lot L11-O) : suite à donner d'une anomalie, quatre types d'anomalie de plus.

Révision 0018. **Aucune donnée existante n'est modifiée** :

- `condition_findings.follow_up` (nouvelle colonne, vide) : « À surveiller », « Réparable » ou « À nettoyer », choisie à
  la déclaration d'une anomalie. Les anomalies existantes, y compris celles des constats validés, restent sans suite :
  la colonne est ajoutée, jamais remplie par la révision (une colonne ajoutée n'est pas une mise à jour : les
  déclencheurs d'immuabilité des constats validés ne sont pas en jeu).
- `condition_defect_types` : « Dos absent », « Page arrachée », « Reliure arrachée », « Couverture abîmée », actifs,
  rangés dans leur famille. Un type de même code déjà présent n'est pas doublé. Aucun libellé existant ne change, la
  version du référentiel non plus (les constats gardent la leur).

Descente : **refusée** dès qu'une anomalie porte une suite ou l'un de ces types, ou qu'un de ces types a été renommé ou
retiré depuis (la voie de retour est alors la sauvegarde prise avant la migration). Sinon : les types ajoutés sont
retirés, la colonne aussi ; tout le reste est tel qu'avant. Ces quatre codes ne pouvaient pas exister avant 0018 : le
référentiel amorcé en 0015 ne les contient pas, et un type créé à l'écran reçoit un code `famille.custom_N`.
"""

from __future__ import annotations

from datetime import UTC, datetime

from alembic import op
from sqlalchemy import text

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

FOLLOW_UPS = ("monitor", "repair_possible", "to_clean")
#: (code, famille, libellé, rangé après) : figés ici, indépendants du code de l'application.
NEW_TYPES: tuple[tuple[str, str, str, str], ...] = (
    ("spine.missing", "spine", "Dos absent", "spine.detached"),
    ("pages.torn_out", "pages", "Page arrachée", "pages.missing"),
    ("binding.torn_off", "binding", "Reliure arrachée", "binding.loose_pages"),
    ("cover.damaged", "cover", "Couverture abîmée", "cover.damp"),
)
CODES = tuple(code for code, *_rest in NEW_TYPES)


def _in(values: tuple[str, ...]) -> str:
    return ",".join(f"'{value}'" for value in values)


def upgrade() -> None:
    connection = op.get_bind()
    op.execute(
        "ALTER TABLE condition_findings ADD COLUMN follow_up TEXT"
        f" CONSTRAINT ck_condition_findings_follow_up_values CHECK (follow_up IN ({_in(FOLLOW_UPS)}))"
    )
    moment = datetime.now(UTC).isoformat(timespec="seconds")
    for code, family, label, after in NEW_TYPES:
        if connection.execute(text("SELECT 1 FROM condition_defect_types WHERE code = :code"), {"code": code}).first():
            continue
        base = connection.execute(
            text("SELECT sort_order FROM condition_defect_types WHERE code = :code"), {"code": after}
        ).scalar()
        if base is None:
            base = (connection.execute(text("SELECT COALESCE(MAX(sort_order), 0) FROM condition_defect_types")).scalar()
                    or 0) + 5  # fmt: skip
        connection.execute(
            text(
                "INSERT INTO condition_defect_types (code, family, label, sanitary, status, sort_order, version,"
                " created_at, updated_at) VALUES (:code, :family, :label, 0, 'active', :order, 1, :at, :at)"
            ),
            {"code": code, "family": family, "label": label, "order": int(base) + 5, "at": moment},
        )


def _refusals(connection) -> list[str]:
    found = []
    follow = connection.execute(text("SELECT COUNT(*) FROM condition_findings WHERE follow_up IS NOT NULL")).scalar()
    if follow:
        found.append(f"{follow} anomalie(s) avec une suite à donner")
    used = connection.execute(
        text(f"SELECT COUNT(*) FROM condition_findings WHERE defect_code IN ({_in(CODES)})")  # noqa: S608
    ).scalar()
    if used:
        found.append(f"{used} anomalie(s) d'un type ajouté par la révision 0018")
    query = f"SELECT COUNT(*) FROM condition_defect_types WHERE code IN ({_in(CODES)})"  # noqa: S608
    changed = connection.execute(text(query + " AND (version != 1 OR status != 'active')")).scalar()
    if changed:
        found.append(f"{changed} type(s) ajouté(s) par la révision 0018 renommé(s) ou retiré(s) depuis")
    return found


def downgrade() -> None:
    connection = op.get_bind()
    refusals = _refusals(connection)
    if refusals:
        raise RuntimeError(
            "Descente refusée : " + ", ".join(refusals) + ". Restaurez la sauvegarde prise avant la migration."
        )
    connection.execute(text(f"DELETE FROM condition_defect_types WHERE code IN ({_in(CODES)})"))  # noqa: S608
    op.execute("ALTER TABLE condition_findings DROP COLUMN follow_up")
