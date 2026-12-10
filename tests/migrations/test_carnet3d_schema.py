# SPDX-License-Identifier: EUPL-1.2
"""Révision 0018 (lot L11-O, carnet d'état en 3D) sur une base remplie comme celle du Club : 30 exemplaires `EX-`, des
constats validés et leurs anomalies, une décision d'entretien. Rien n'est modifié : aucune suite n'est remplie, aucun
libellé ne change, les constats validés restent figés ; sauvegarde et restauration après migration ; descente exacte,
ou refusée dès qu'une donnée nouvelle existe."""

from __future__ import annotations

import hashlib
import sqlite3

import pytest
from alembic import command

from biblyo.core.backup import create_backup, restore_backup, verify_backup
from biblyo.core.migrate import alembic_config, schema_differences

#: Tables que la révision 0018 ne touche pas : contenu identique, ligne pour ligne.
UNTOUCHED = ("copies", "editions", "works", "condition_reports", "copy_care_decisions", "audit_log", "settings")
#: Colonnes des anomalies d'avant 0018.
FINDING_COLUMNS = (
    "id, report_id, defect_type_id, defect_code, defect_label, defect_version, zone, position, page, severity,"
    " change, comment, lineage, created_at"
)
TYPE_COLUMNS = "id, code, family, label, sanitary, status, sort_order, version, created_at, updated_at"
NEW_CODES = ("spine.missing", "pages.torn_out", "binding.torn_off", "cover.damaged")
#: Ce qu'ajoutent les révisions suivantes (0019 : portraits, logos et illustrations) : absent d'une base en 0018.
LATER = ("entity_images",)


def _differences(settings) -> list[str]:
    return [d for d in schema_differences(settings) if not any(name in d for name in LATER)]


def _connect(settings) -> sqlite3.Connection:
    connection = sqlite3.connect(settings.database_path)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _all(settings, query: str, *params):
    connection = _connect(settings)
    try:
        return connection.execute(query, params).fetchall()
    finally:
        connection.close()


def _run(settings, *statements: str) -> None:
    connection = _connect(settings)
    try:
        for statement in statements:
            connection.execute(statement)
        connection.commit()
    finally:
        connection.close()


def _fingerprint(settings, table: str, columns: str = "*") -> str:
    rows = _all(settings, f"SELECT {columns} FROM {table} ORDER BY 1")  # noqa: S608
    return hashlib.sha256(repr(rows).encode()).hexdigest()


def _ddl(settings) -> dict[str, str]:
    return dict(
        _all(settings, "SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'")
    )


@pytest.fixture
def club_like(bare_settings):
    """Une base 0017 inventée : 30 notices et exemplaires `EX-`, cinq constats validés (anomalies sur la couverture et
    les pages, avec leurs pages), un brouillon, une décision d'entretien."""
    command.upgrade(alembic_config(bare_settings), "0017")
    connection = _connect(bare_settings)
    bd = connection.execute("SELECT id FROM document_types WHERE code = 'bd'").fetchone()[0]
    types = dict(connection.execute("SELECT code, id FROM condition_defect_types"))
    for n in range(1, 31):
        connection.execute(
            "INSERT INTO works (id, public_id, document_type_id, title, title_sort, title_norm, status, completeness,"
            " version, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'active', 61, 1, 'x', 'x')",
            (n, f"w{n}", bd, f"Essai {n}", f"essai {n}", f"essai {n}"),
        )
        connection.execute(
            "INSERT INTO editions (id, public_id, work_id, is_primary, language, status, origin, version, created_at,"
            " updated_at) VALUES (?, ?, ?, 1, 'fre', 'active', 'import', 1, 'x', 'x')",
            (n, f"e{n}", n),
        )
        connection.execute(
            "INSERT INTO copies (id, public_id, edition_id, barcode, status, created_at, updated_at, inventory_number,"
            " version) VALUES (?, ?, ?, ?, 'available', 'x', 'x', ?, 1)",
            (n, f"c{n}", n, f"EX-{n:06d}", str(n)),
        )
    for n in range(1, 7):
        connection.execute(
            "INSERT INTO condition_reports (id, public_id, copy_id, kind, status, overall, revision, catalog_version,"
            " observed_at, created_at) VALUES (?, ?, ?, 'initial', 'draft', 'good', 1, 1, '2026-11-0' || ?, 'x')",
            (n, f"r{n}", n, n),
        )
        for index, (code, zone, page) in enumerate(
            (("cover.scratch", "front_cover", None), ("pages.tear", "page_right", "p. 12"))
        ):
            connection.execute(
                "INSERT INTO condition_findings (report_id, defect_type_id, defect_code, defect_label, defect_version,"
                " zone, page, severity, change, lineage, created_at) VALUES (?, ?, ?, 'Libellé du jour', 1, ?, ?,"
                " 'minor', 'new', ?, 'x')",
                (n, types[code], code, zone, page, f"l{n}{index}"),
            )
        if n < 6:  # le sixième reste un brouillon
            connection.execute(
                "UPDATE condition_reports SET status = 'validated', validated_at = 'x' WHERE id = ?", (n,)
            )
    connection.execute(
        "INSERT INTO copy_care_decisions (copy_id, action, report_id, note, created_at) VALUES (1, 'to_clean', 1,"
        " 'Poussière', 'x')"
    )
    connection.execute("UPDATE sequences SET prefix = 'EX-', last_value = 30 WHERE name = 'copy_barcode'")
    connection.commit()
    connection.close()
    return bare_settings


def test_upgrade_changes_nothing(club_like):
    before = {table: _fingerprint(club_like, table) for table in UNTOUCHED}
    findings = _fingerprint(club_like, "condition_findings", FINDING_COLUMNS)
    types = _fingerprint(club_like, "condition_defect_types", TYPE_COLUMNS)
    command.upgrade(alembic_config(club_like), "0018")
    assert _differences(club_like) == []
    assert {table: _fingerprint(club_like, table) for table in UNTOUCHED} == before
    assert _fingerprint(club_like, "condition_findings", FINDING_COLUMNS) == findings
    # Les types existants ne changent pas (ni libellé, ni ordre, ni version) : quatre s'ajoutent, actifs, version 1
    existing = _all(club_like, f"SELECT {TYPE_COLUMNS} FROM condition_defect_types WHERE code NOT IN (?, ?, ?, ?)"  # noqa: S608
                    " ORDER BY 1", *NEW_CODES)  # fmt: skip
    assert hashlib.sha256(repr(existing).encode()).hexdigest() == types
    added = _all(club_like, "SELECT code, family, label, status, version FROM condition_defect_types WHERE code IN"
                 " (?, ?, ?, ?) ORDER BY code", *NEW_CODES)  # fmt: skip
    assert added == [
        ("binding.torn_off", "binding", "Reliure arrachée", "active", 1),
        ("cover.damaged", "cover", "Couverture abîmée", "active", 1),
        ("pages.torn_out", "pages", "Page arrachée", "active", 1),
        ("spine.missing", "spine", "Dos absent", "active", 1),
    ]
    # Rangés dans leur famille, juste après leur voisin
    order = dict(_all(club_like, "SELECT code, sort_order FROM condition_defect_types"))
    assert order["spine.detached"] < order["spine.missing"] < order["binding.glue"]
    assert order["pages.missing"] < order["pages.torn_out"] < order["pages.wavy"]
    assert _all(club_like, "SELECT COUNT(*) FROM condition_findings WHERE follow_up IS NOT NULL") == [(0,)]
    assert _all(club_like, "SELECT COUNT(*), MIN(barcode), MAX(barcode) FROM copies") == [
        (30, "EX-000001", "EX-000030")
    ]


def test_validated_reports_stay_frozen_and_follow_up_is_checked(club_like):
    command.upgrade(alembic_config(club_like), "0018")
    connection = _connect(club_like)
    try:
        # Un constat validé ne reçoit pas de suite après coup : il ne se modifie plus
        with pytest.raises(sqlite3.IntegrityError, match="Constat validé"):
            connection.execute("UPDATE condition_findings SET follow_up = 'monitor' WHERE report_id = 1")
        # Un brouillon, oui, mais seulement une suite connue
        connection.execute("UPDATE condition_findings SET follow_up = 'repair_possible' WHERE report_id = 6")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE condition_findings SET follow_up = 'plus tard' WHERE report_id = 6")
    finally:
        connection.close()


def test_backup_and_restore_after_migration(club_like):
    command.upgrade(alembic_config(club_like), "0018")
    _run(club_like, "UPDATE condition_findings SET follow_up = 'to_clean' WHERE report_id = 6")
    info = create_backup(club_like, "test")
    manifest = verify_backup(info.path)
    assert manifest["schema_revision"] == "0018"
    _run(club_like, "UPDATE condition_findings SET follow_up = NULL WHERE report_id = 6")
    restore_backup(club_like, info.path)
    assert _all(club_like, "SELECT DISTINCT follow_up FROM condition_findings WHERE report_id = 6") == [("to_clean",)]
    assert _differences(club_like) == []


def test_descent_is_exact_without_new_data(club_like):
    ddl = _ddl(club_like)
    tables = (*UNTOUCHED, "condition_findings", "condition_defect_types")
    data = {table: _fingerprint(club_like, table) for table in tables}
    command.upgrade(alembic_config(club_like), "0018")
    command.downgrade(alembic_config(club_like), "0017")
    assert _ddl(club_like) == ddl
    assert {table: _fingerprint(club_like, table) for table in tables} == data
    # Et la montée suivante se refait à l'identique
    command.upgrade(alembic_config(club_like), "0018")
    assert _differences(club_like) == []


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE condition_findings SET follow_up = 'monitor' WHERE report_id = 6",
        "UPDATE condition_findings SET defect_code = 'spine.missing' WHERE report_id = 6 AND zone = 'front_cover'",
        "UPDATE condition_defect_types SET label = 'Dos manquant', version = 2 WHERE code = 'spine.missing'",
        "UPDATE condition_defect_types SET status = 'retired', version = 2 WHERE code = 'cover.damaged'",
    ],
)
def test_descent_is_refused_once_new_data_exists(club_like, statement):
    command.upgrade(alembic_config(club_like), "0018")
    _run(club_like, statement)
    with pytest.raises(RuntimeError, match="Descente refusée"):
        command.downgrade(alembic_config(club_like), "0017")
    assert _all(club_like, "SELECT version_num FROM alembic_version") == [("0018",)]
