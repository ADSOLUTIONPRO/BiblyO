# SPDX-License-Identifier: EUPL-1.2
"""Révision 0017 (complément L11) sur une base remplie comme celle du Club : séries aux publics mêlés, catégories,
exemplaires aux codes `EX-`, prêts, carnet d'état. Rien n'est modifié (aucun public n'est hérité d'office) ;
sauvegarde et restauration après migration ; descente exacte, ou refusée dès qu'une donnée nouvelle existe."""

from __future__ import annotations

import hashlib
import sqlite3

import pytest
from alembic import command

from biblyo.core.backup import create_backup, restore_backup, verify_backup
from biblyo.core.migrate import alembic_config, schema_differences

#: Tables que la révision 0017 ne touche pas : contenu identique, ligne pour ligne.
UNTOUCHED = (
    "copies",
    "editions",
    "series_expected_volumes",
    "work_series",
    "sequences",
    "tags",
    "condition_reports",
    "copy_care_decisions",
    "bibliographic_dates",
    "audit_log",
    "settings",
)
AUDIENCES = ["children", "children", "teen", None, "adult", "all"]
#: Ce qu'ajoutent les révisions suivantes (0018 : suite à donner d'une anomalie) : absent d'une base en 0017.
LATER = ("follow_up", "entity_images")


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


def _fingerprint(settings, table: str, columns: str = "*") -> str:
    rows = _all(settings, f"SELECT {columns} FROM {table} ORDER BY 1")  # noqa: S608
    return hashlib.sha256(repr(rows).encode()).hexdigest()


def _ddl(settings) -> dict[str, str]:
    return dict(
        _all(settings, "SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'")
    )


#: Colonnes des œuvres et des étiquettes d'avant 0017 : elles doivent rester identiques.
WORK_COLUMNS = "id, public_id, title, audience, summary, notes, version, completeness, updated_at"


@pytest.fixture
def club_like(bare_settings):
    """Une base 0016 inventée : deux séries (l'une au public uniforme, l'autre mêlé), 30 notices, catégories et genres,
    30 exemplaires `EX-`, un constat."""
    command.upgrade(alembic_config(bare_settings), "0016")
    connection = _connect(bare_settings)
    bd = connection.execute("SELECT id FROM document_types WHERE code = 'bd'").fetchone()[0]
    for series_id, title in ((1, "Les Essais"), (2, "Les Mélanges")):
        connection.execute(
            "INSERT INTO series (id, public_id, title, title_sort, title_norm, next_call_sequence, status, created_at,"
            " updated_at) VALUES (?, ?, ?, ?, ?, 31, 'ongoing', 'x', 'x')",
            (series_id, f"s{series_id}", title, title.lower(), title.lower()),
        )
    connection.execute(
        "INSERT INTO tags (id, kind, label, label_norm, created_at) VALUES (1, 'category', 'Humour', 'humour', 'x'),"
        " (2, 'category', 'Aventure', 'aventure', 'x'), (3, 'genre', 'Fantastique', 'fantastique', 'x')"
    )
    for n in range(1, 31):
        series_id = 1 if n <= 20 else 2
        audience = "children" if series_id == 1 else AUDIENCES[n % len(AUDIENCES)]
        connection.execute(
            "INSERT INTO works (id, public_id, document_type_id, title, title_sort, title_norm, audience, status,"
            " completeness, version, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', 61, 3, 'x', 'x')",
            (n, f"w{n}", bd, f"Essai {n}", f"essai {n}", f"essai {n}", audience),
        )
        connection.execute(
            "INSERT INTO work_series (work_id, series_id, volume_number, call_sequence, is_primary)"
            " VALUES (?, ?, ?, ?, 1)",
            (n, series_id, float(n), n),
        )
        connection.execute("INSERT INTO work_tags (work_id, tag_id) VALUES (?, ?)", (n, 1 + n % 3))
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
    connection.execute("UPDATE sequences SET prefix = 'EX-', last_value = 30 WHERE name = 'copy_barcode'")
    connection.commit()
    connection.close()
    return bare_settings


def test_upgrade_changes_nothing(club_like):
    before = {table: _fingerprint(club_like, table) for table in UNTOUCHED}
    works = _fingerprint(club_like, "works", WORK_COLUMNS)
    series = _fingerprint(club_like, "series")
    tags = _all(club_like, "SELECT work_id, tag_id FROM work_tags ORDER BY 1, 2")
    command.upgrade(alembic_config(club_like), "0017")
    assert _differences(club_like) == []
    assert {table: _fingerprint(club_like, table) for table in UNTOUCHED} == before
    assert _fingerprint(club_like, "works", WORK_COLUMNS) == works
    assert _fingerprint(club_like, "series", "id, public_id, title, title_sort, title_norm, parent_id, call_prefix,"
                        " next_call_sequence, status, notes, created_at, updated_at") == series  # fmt: skip
    assert _all(club_like, "SELECT work_id, tag_id FROM work_tags ORDER BY 1, 2") == tags
    # Aucun public n'est hérité d'office : l'harmonisation se propose ensuite, à l'écran
    assert _all(club_like, "SELECT DISTINCT audience_inherited FROM works") == [(0,)]
    assert _all(club_like, "SELECT DISTINCT inherited FROM work_tags") == [(0,)]
    assert _all(club_like, "SELECT COUNT(*) FROM series WHERE audience IS NOT NULL OR summary IS NOT NULL") == [(0,)]
    assert _all(club_like, "SELECT COUNT(*) FROM series_tags") == [(0,)]
    assert _all(club_like, "SELECT COUNT(*) FROM catalogue_runs") == [(0,)]
    assert _all(club_like, "SELECT COUNT(*), MIN(barcode), MAX(barcode) FROM copies") == [
        (30, "EX-000001", "EX-000030")
    ]


def test_new_columns_are_checked(club_like):
    command.upgrade(alembic_config(club_like), "0017")
    connection = _connect(club_like)
    try:
        for statement in (
            "UPDATE series SET audience = 'everyone' WHERE id = 1",
            "UPDATE works SET audience_inherited = 2 WHERE id = 1",
            "UPDATE work_tags SET inherited = 5 WHERE work_id = 1",
            "INSERT INTO series_tags (series_id, tag_id, created_at) VALUES (1, 99, 'x')",
            "INSERT INTO catalogue_runs (public_id, user_id, entity, label, items, created_at)"
            " VALUES ('r', 999, 'work', 'x', '[]', 'x')",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(statement)
    finally:
        connection.close()


def test_backup_and_restore_after_migration(club_like):
    command.upgrade(alembic_config(club_like), "0017")
    connection = _connect(club_like)
    connection.execute("UPDATE series SET audience = 'children', summary = 'Une présentation.' WHERE id = 1")
    connection.execute("INSERT INTO series_tags (series_id, tag_id, created_at) VALUES (1, 2, 'x')")
    connection.commit()
    connection.close()
    info = create_backup(club_like, "test")
    manifest = verify_backup(info.path)
    assert manifest["schema_revision"] == "0017"
    connection = _connect(club_like)
    connection.execute("DELETE FROM series_tags")
    connection.execute("UPDATE series SET audience = NULL, summary = NULL")
    connection.commit()
    connection.close()
    restore_backup(club_like, info.path)
    assert _all(club_like, "SELECT series_id, tag_id FROM series_tags") == [(1, 2)]
    assert _all(club_like, "SELECT audience, summary FROM series WHERE id = 1") == [("children", "Une présentation.")]
    assert _differences(club_like) == []


def test_descent_is_exact_without_new_data(club_like):
    ddl = _ddl(club_like)
    data = {table: _fingerprint(club_like, table) for table in (*UNTOUCHED, "works", "work_tags", "series")}
    command.upgrade(alembic_config(club_like), "0017")
    # Un parcours en cours n'est qu'une liste de travail : il ne retient pas la descente
    connection = _connect(club_like)
    connection.execute(
        "INSERT INTO users (id, username, display_name, password_hash, is_active, must_change_password,"
        " failed_logins, created_at, updated_at)"
        " VALUES (50, 'essai', 'Essai', 'x', 1, 0, 0, 'x', 'x')"
    )
    connection.execute(
        "INSERT INTO catalogue_runs (public_id, user_id, entity, label, items, created_at)"
        " VALUES ('r1', 50, 'work', 'Sélection', '[1, 2, 3]', 'x')"
    )
    connection.commit()
    connection.close()
    command.downgrade(alembic_config(club_like), "0016")
    assert _ddl(club_like) == ddl
    after = {table: _fingerprint(club_like, table) for table in (*UNTOUCHED, "works", "work_tags", "series")}
    assert after == data


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE series SET audience = 'children' WHERE id = 1",
        "UPDATE series SET summary = 'Une présentation.' WHERE id = 2",
        "INSERT INTO series_tags (series_id, tag_id, created_at) VALUES (1, 1, 'x')",
        "UPDATE works SET audience_inherited = 1 WHERE id = 3",
        "UPDATE work_tags SET inherited = 1 WHERE work_id = 4",
    ],
)
def test_descent_is_refused_once_new_data_exists(club_like, statement):
    command.upgrade(alembic_config(club_like), "0017")
    connection = _connect(club_like)
    connection.execute(statement)
    connection.commit()
    connection.close()
    with pytest.raises(RuntimeError, match="Descente refusée"):
        command.downgrade(alembic_config(club_like), "0016")
    assert _all(club_like, "SELECT version_num FROM alembic_version") == [("0017",)]
