# SPDX-License-Identifier: EUPL-1.2
"""Révision 0019 (lot L12-F, portraits, logos et illustrations de série) sur une base remplie comme celle du Club :
rien d'existant ne change, la table des images naît vide, ses contraintes tiennent ; sauvegarde et restauration avec
une image rattachée (fichier compris) ; descente exacte, ou refusée dès qu'une image est rattachée."""

from __future__ import annotations

import hashlib
import sqlite3

import pytest
from alembic import command

from biblyo.core.backup import create_backup, restore_backup, verify_backup
from biblyo.core.migrate import alembic_config, schema_differences

UNTOUCHED = ("agents", "publishers", "series", "works", "editions", "copies", "media_files", "audit_log", "settings")
SHA = "a" * 64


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


def _fingerprint(settings, table: str) -> str:
    rows = _all(settings, f"SELECT * FROM {table} ORDER BY 1")  # noqa: S608
    return hashlib.sha256(repr(rows).encode()).hexdigest()


def _ddl(settings) -> dict[str, str]:
    return dict(
        _all(settings, "SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'")
    )


@pytest.fixture
def club_like(bare_settings):
    """Une base 0018 inventée : 20 notices, leurs exemplaires `EX-`, des personnes, un éditeur, une série, une
    couverture."""
    command.upgrade(alembic_config(bare_settings), "0018")
    connection = _connect(bare_settings)
    bd = connection.execute("SELECT id FROM document_types WHERE code = 'bd'").fetchone()[0]
    connection.execute(
        "INSERT INTO publishers (id, name, name_norm, created_at) VALUES (1, 'Éditions du Port', 'x', 'x')"
    )
    connection.execute(
        "INSERT INTO media_files (id, sha256, mime, bytes, origin, created_at) VALUES (1, ?, 'image/webp', 10,"
        " 'upload', 'x')",
        (SHA,),
    )
    for n in range(1, 21):
        connection.execute(
            "INSERT INTO agents (id, kind, display_name, sort_name, name_norm, created_at)"
            " VALUES (?, 'person', ?, ?, ?, 'x')",
            (n, f"Personne {n}", f"personne {n}", f"personne {n}"),
        )
        connection.execute(
            "INSERT INTO works (id, public_id, document_type_id, title, title_sort, title_norm, status, completeness,"
            " version, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'active', 61, 1, 'x', 'x')",
            (n, f"w{n}", bd, f"Essai {n}", f"essai {n}", f"essai {n}"),
        )
        connection.execute(
            "INSERT INTO editions (id, public_id, work_id, is_primary, language, status, origin, version,"
            " publisher_id, cover_media_id, created_at, updated_at)"
            " VALUES (?, ?, ?, 1, 'fre', 'active', 'import', 1, 1, ?, 'x', 'x')",
            (n, f"e{n}", n, 1 if n == 1 else None),
        )
        connection.execute(
            "INSERT INTO copies (id, public_id, edition_id, barcode, status, created_at, updated_at, inventory_number,"
            " version) VALUES (?, ?, ?, ?, 'available', 'x', 'x', ?, 1)",
            (n, f"c{n}", n, f"EX-{n:06d}", str(n)),
        )
    connection.commit()
    connection.close()
    return bare_settings


def test_upgrade_changes_nothing_and_creates_an_empty_table(club_like):
    before = {table: _fingerprint(club_like, table) for table in UNTOUCHED}
    completeness = _all(club_like, "SELECT id, completeness FROM works ORDER BY id")
    command.upgrade(alembic_config(club_like), "0019")
    assert schema_differences(club_like) == []
    assert {table: _fingerprint(club_like, table) for table in UNTOUCHED} == before
    assert _all(club_like, "SELECT COUNT(*) FROM entity_images") == [(0,)]
    assert _all(club_like, "SELECT id, completeness FROM works ORDER BY id") == completeness
    assert _all(club_like, "SELECT MIN(barcode), MAX(barcode) FROM copies") == [("EX-000001", "EX-000020")]


@pytest.mark.parametrize(
    "values",
    [
        (None, None, None, 1, "photo", "club"),  # aucun propriétaire
        (1, 1, None, 1, "photo", "club"),  # deux propriétaires
        (1, None, None, 1, "portrait réaliste", "club"),  # nature inconnue
        (1, None, None, 1, "photo", "trouvée sur internet"),  # origine inconnue
        (1, None, None, 99, "photo", "club"),  # image absente
    ],
)
def test_constraints_refuse_what_is_not_allowed(club_like, values):
    command.upgrade(alembic_config(club_like), "0019")
    connection = _connect(club_like)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO entity_images (agent_id, publisher_id, series_id, media_id, nature, rights, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'x')",
                values,
            )
    finally:
        connection.close()


def test_one_image_per_owner_and_cascade_with_the_owner(club_like):
    command.upgrade(alembic_config(club_like), "0019")
    insert = (
        "INSERT INTO entity_images (agent_id, media_id, nature, rights, created_at)"
        " VALUES (2, 1, 'dessin', 'club', 'x')"
    )
    _run(club_like, insert)
    with pytest.raises(sqlite3.IntegrityError):
        _run(club_like, insert)
    _run(club_like, "DELETE FROM agents WHERE id = 2")
    assert _all(club_like, "SELECT COUNT(*) FROM entity_images") == [(0,)]
    assert _all(club_like, "SELECT COUNT(*) FROM media_files") == [(1,)]  # le fichier reste rangé


def test_backup_and_restore_keep_the_image_and_its_file(club_like):
    command.upgrade(alembic_config(club_like), "0019")
    media = club_like.data_dir / "media"
    media.mkdir(parents=True, exist_ok=True)
    (media / f"{SHA}.webp").write_bytes(b"image")
    _run(
        club_like,
        "INSERT INTO entity_images (publisher_id, media_id, nature, rights, credit, license, created_at)"
        " VALUES (1, 1, 'logo', 'licence_libre', 'Atelier X', 'CC BY 4.0', 'x')",
    )
    info = create_backup(club_like, "test")
    manifest = verify_backup(info.path)
    assert manifest["schema_revision"] == "0019"
    assert f"media/{SHA}.webp" in manifest["files"]
    _run(club_like, "DELETE FROM entity_images")
    (media / f"{SHA}.webp").unlink()
    restore_backup(club_like, info.path)
    assert _all(club_like, "SELECT publisher_id, nature, rights, credit, license FROM entity_images") == [
        (1, "logo", "licence_libre", "Atelier X", "CC BY 4.0")
    ]
    assert (media / f"{SHA}.webp").read_bytes() == b"image"
    assert schema_differences(club_like) == []


def test_descent_is_exact_without_images(club_like):
    ddl = _ddl(club_like)
    data = {table: _fingerprint(club_like, table) for table in UNTOUCHED}
    command.upgrade(alembic_config(club_like), "0019")
    command.downgrade(alembic_config(club_like), "0018")
    assert _ddl(club_like) == ddl
    assert {table: _fingerprint(club_like, table) for table in UNTOUCHED} == data
    command.upgrade(alembic_config(club_like), "0019")
    assert schema_differences(club_like) == []


def test_descent_is_refused_once_an_image_is_attached(club_like):
    command.upgrade(alembic_config(club_like), "0019")
    _run(
        club_like,
        "INSERT INTO entity_images (agent_id, media_id, nature, rights, created_at)"
        " VALUES (3, 1, 'photo', 'club', 'x')",
    )
    with pytest.raises(RuntimeError, match="Descente refusée"):
        command.downgrade(alembic_config(club_like), "0018")
    assert _all(club_like, "SELECT version_num FROM alembic_version") == [("0019",)]
