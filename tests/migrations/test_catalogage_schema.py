# SPDX-License-Identifier: EUPL-1.2
"""Révision 0016 (L10) sur une base remplie comme celle du Club : exemplaires et codes CSN, inventaires, éditions,
identifiants, séries, lecteurs, prêts, carnet d'état. Rien n'est modifié ; les dates sont amorcées depuis les anciens
champs ; sauvegarde et restauration après migration ; descente exacte, ou refusée dès qu'une donnée nouvelle existe."""

from __future__ import annotations

import hashlib
import sqlite3

import pytest
from alembic import command

from biblyo.core.backup import create_backup, restore_backup, verify_backup
from biblyo.core.migrate import alembic_config, schema_differences

#: Objets des révisions suivantes (0017, informations communes des séries) : seuls écarts admis à la révision 0016.
LATER = ("series_tags", "catalogue_runs", "'series'", "'work_tags'", "audience_inherited", "follow_up", "entity_images")


def _differences_at_0016(settings) -> list[str]:
    return [d for d in schema_differences(settings) if not any(name in d for name in LATER)]

#: Tables que la révision 0016 ne touche pas : contenu identique, ligne pour ligne.
UNTOUCHED = (
    "copies",
    "loans",
    "patrons",
    "series",
    "work_series",
    "sequences",
    "condition_reports",
    "audit_log",
    "settings",
    "series_expected_volumes",
)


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


def _fingerprint(settings, table: str) -> str:
    rows = _all(settings, f"SELECT * FROM {table} ORDER BY 1")  # noqa: S608
    return hashlib.sha256(repr(rows).encode()).hexdigest()


def _ddl(settings) -> dict[str, str]:
    return dict(
        _all(settings, "SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'")
    )


@pytest.fixture
def club_like(bare_settings):
    """Une base 0015 inventée : 40 exemplaires CSN, dates sous toutes leurs formes anciennes, un prêt, un constat."""
    command.upgrade(alembic_config(bare_settings), "0015")
    connection = _connect(bare_settings)
    bd = connection.execute("SELECT id FROM document_types WHERE code = 'bd'").fetchone()[0]
    connection.execute(
        "INSERT INTO series (id, public_id, title, title_sort, title_norm, next_call_sequence, status, created_at,"
        " updated_at) VALUES (1, 's1', 'Les Essais', 'essais', 'les essais', 41, 'ongoing', 'x', 'x')"
    )
    formats = [None, "2003", "05/2003", "2003-05-14", "printemps 2003", "14/05/2003"]
    for n in range(1, 41):
        connection.execute(
            "INSERT INTO works (id, public_id, document_type_id, title, title_sort, title_norm, status, completeness,"
            " version, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'active', 52, 1, 'x', 'x')",
            (n, f"w{n}", bd, f"Essai {n}", f"essai {n}", f"essai {n}"),
        )
        connection.execute(
            "INSERT INTO work_series (work_id, series_id, volume_number, call_sequence, is_primary)"
            " VALUES (?, 1, ?, ?, 1)",
            (n, float(n), n),
        )
        connection.execute(
            "INSERT INTO editions (id, public_id, work_id, is_primary, language, status, origin, version, created_at,"
            " updated_at, publication_year, publication_date) VALUES (?, ?, ?, 1, 'fre', 'active', 'import', 1, 'x',"
            " 'x', ?, ?)",
            (n, f"e{n}", n, 2003 if n % 3 else None, formats[n % len(formats)]),
        )
        connection.execute(
            "INSERT INTO copies (id, public_id, edition_id, barcode, status, created_at, updated_at, inventory_number,"
            " version, acquired_on) VALUES (?, ?, ?, ?, 'available', 'x', 'x', ?, 1, ?)",
            (n, f"c{n}", n, f"CSN{n:06d}", str(n), "2020-03" if n % 2 else None),
        )
    connection.execute("UPDATE sequences SET prefix = 'CSN', last_value = 40 WHERE name = 'copy_barcode'")
    connection.execute(
        "INSERT INTO edition_identifiers (edition_id, scheme, value) VALUES (1, 'isbn13', '9782070408504')"
    )
    connection.execute(
        "INSERT INTO edition_identifiers (edition_id, scheme, value) VALUES (2, 'other', 'REF-ANCIENNE')"
    )
    connection.commit()
    connection.close()
    return bare_settings


def test_upgrade_changes_nothing_and_seeds_dates_from_old_fields(club_like):
    before = {table: _fingerprint(club_like, table) for table in UNTOUCHED}
    old_editions = _all(club_like, "SELECT id, publication_year, publication_date FROM editions ORDER BY id")
    old_identifiers = _all(club_like, "SELECT id, edition_id, scheme, value FROM edition_identifiers ORDER BY id")
    command.upgrade(alembic_config(club_like), "0016")
    assert _differences_at_0016(club_like) == []
    assert {table: _fingerprint(club_like, table) for table in UNTOUCHED} == before
    assert _all(club_like, "SELECT id, publication_year, publication_date FROM editions ORDER BY id") == old_editions
    assert (
        _all(club_like, "SELECT id, edition_id, scheme, value FROM edition_identifiers ORDER BY id") == old_identifiers
    )
    assert _all(club_like, "SELECT COUNT(*), MIN(barcode), MAX(barcode) FROM copies") == [
        (40, "CSN000001", "CSN000040")
    ]
    # Une date par édition qui avait une année ou une date ; une par exemplaire qui avait une date d'acquisition
    with_old = sum(1 for _id, year, text in old_editions if year or text)
    assert _all(club_like, "SELECT COUNT(*) FROM bibliographic_dates WHERE legacy_field = 'publication'") == [
        (with_old,)
    ]
    assert _all(club_like, "SELECT COUNT(*) FROM bibliographic_dates WHERE legacy_field = 'acquired_on'") == [(20,)]
    assert _all(club_like, "SELECT DISTINCT origin FROM bibliographic_dates") == [("legacy",)]
    texts = dict(_all(club_like, "SELECT edition_id, display FROM bibliographic_dates WHERE edition_id IS NOT NULL"))
    assert texts[2] == "mai 2003" and texts[4] == "printemps 2003" and texts[3] == "14 mai 2003"
    # Le pourcentage ancien reste tel quel jusqu'au recalcul explicite, marqué à recalculer
    assert _all(club_like, "SELECT DISTINCT completeness, completeness_rules FROM works") == [(52, 0)]
    assert _all(club_like, "SELECT label FROM edition_identifiers WHERE scheme = 'other'") == [("Autre (non précisé)",)]


def test_backup_and_restore_after_migration(club_like):
    command.upgrade(alembic_config(club_like), "0016")
    dates = _all(club_like, "SELECT * FROM bibliographic_dates ORDER BY id")
    info = create_backup(club_like, "test")
    manifest = verify_backup(info.path)
    assert manifest["schema_revision"] == "0016"
    connection = _connect(club_like)
    connection.execute("DELETE FROM bibliographic_dates")
    connection.commit()
    connection.close()
    restore_backup(club_like, info.path)
    assert _all(club_like, "SELECT * FROM bibliographic_dates ORDER BY id") == dates
    assert _differences_at_0016(club_like) == []


def test_descent_is_exact_without_new_data(club_like):
    ddl = _ddl(club_like)
    data = {table: _fingerprint(club_like, table) for table in (*UNTOUCHED, "editions", "edition_identifiers", "works")}
    command.upgrade(alembic_config(club_like), "0016")
    command.downgrade(alembic_config(club_like), "0015")
    assert _ddl(club_like) == ddl
    after = {
        table: _fingerprint(club_like, table) for table in (*UNTOUCHED, "editions", "edition_identifiers", "works")
    }
    assert after == data


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE bibliographic_dates SET version = 2 WHERE id = (SELECT MIN(id) FROM bibliographic_dates)",
        "INSERT INTO edition_identifiers (edition_id, scheme, value, origin) VALUES (3, 'issn', '0395-2037', 'manual')",
        "INSERT INTO edition_identifier_statuses (edition_id, family, status, set_at)"
        " VALUES (3, 'isbn', 'to_search', 'x')",
        "UPDATE editions SET issue_number = '12' WHERE id = 5",
        "INSERT INTO copy_care_decisions (copy_id, action, created_at) VALUES (1, 'to_clean', 'x')",
    ],
)
def test_descent_is_refused_once_new_data_exists(club_like, statement):
    command.upgrade(alembic_config(club_like), "0016")
    connection = _connect(club_like)
    connection.execute(statement)
    connection.commit()
    connection.close()
    with pytest.raises(RuntimeError, match="Descente refusée"):
        command.downgrade(alembic_config(club_like), "0015")
    assert _all(club_like, "SELECT version_num FROM alembic_version") == [("0016",)]
