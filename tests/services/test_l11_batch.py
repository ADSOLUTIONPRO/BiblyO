# SPDX-License-Identifier: EUPL-1.2
"""Modifications groupées (complément L11-K, L), sur une base réelle. Données inventées.

Les valeurs héritées d'une série ne sont jamais touchées par un lot sur les notices : un public hérité remplacé devient
une exception (signalée) ; une catégorie héritée retirée reste (signalée). Sur 928 exemplaires aux codes `EX-`, ni
l'héritage, ni un lot de notices, ni des décisions d'entretien ne changent un exemplaire, un code, un inventaire ou un
constat."""

from __future__ import annotations

import hashlib
import sqlite3

import pytest

from biblyo.core.db import Database
from biblyo.modules.catalogue import batch, batch_copies, heritage
from biblyo.modules.catalogue import service as catalogue
from biblyo.modules.condition.service import Actor

from ..factories import make_notice


@pytest.fixture
def database(settings):
    instance = Database(settings.database_path)
    yield instance
    instance.dispose()


def _rows(settings, query, *params):
    connection = sqlite3.connect(settings.database_path)
    try:
        return connection.execute(query, params).fetchall()
    finally:
        connection.close()


def _digest(settings, query):
    return hashlib.sha256(repr(_rows(settings, query)).encode()).hexdigest()


def _series(settings, title):
    return _rows(settings, "SELECT id FROM series WHERE title = ?", title)[0][0]


def _apply_series(database, series_id, info):
    with database.session() as session:
        plan = heritage.plan_series(session, series_id, info)
    return heritage.apply_series(database, series_id, info, expected=plan.fingerprint, user_id=None)


def _run(database, ids, request):
    with database.session() as session:
        plan = batch.plan(session, ids, request)
    versions = {item.work_id: item.version for item in plan.items}
    return plan, batch.apply(database, ids, request, versions, scope="selection", criteria="", user_id=None)


def test_inherited_values_are_flagged_and_never_silently_lost(settings, database):
    ids = [make_notice(settings, f"Hérité {n}", series="Héritière", volume=str(n)) for n in range(1, 4)]
    series_id = _series(settings, "Héritière")
    _apply_series(
        database, series_id, heritage.SeriesInfo("Héritière", "ongoing", audience="children", categories=("Jeunesse",))
    )
    plan, report = _run(database, ids[:2], batch.Request(audience=("remplacer", "teen")))
    assert all("deviendra une exception" in " ".join(item.notes) for item in plan.changes)
    assert len(report.done) == 2
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", ids[0]) == [("teen", 0)]
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", ids[2]) == [("children", 1)]
    # Le même public que la série : la notice en hérite de nouveau
    plan, _report = _run(database, [ids[0]], batch.Request(audience=("remplacer", "children")))
    assert "il en sera désormais hérité" in " ".join(plan.changes[0].notes)
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", ids[0]) == [("children", 1)]
    # Retirer une catégorie héritée : elle reste, et c'est dit
    request = batch.Request(tags={"categories": ("retirer", ("Jeunesse",))})
    plan, report = _run(database, ids, request)
    assert not plan.changes and all("héritée de la série" in " ".join(item.notes) for item in plan.same)
    assert _rows(settings, "SELECT COUNT(*) FROM work_tags WHERE inherited = 1") == [(3,)]
    # Remplacer les catégories : les propres seulement, les héritées gardées
    plan, report = _run(database, ids, batch.Request(tags={"categories": ("remplacer", ("Policier",))}))
    assert len(report.done) == 3 and "héritées de la série gardées" in " ".join(plan.changes[0].notes)
    labels = _rows(
        settings,
        "SELECT t.label, w.inherited FROM work_tags w JOIN tags t ON t.id = w.tag_id"
        " WHERE w.work_id = ? ORDER BY t.label",
        ids[1],
    )
    assert labels == [("Jeunesse", 1), ("Policier", 0)]
    with database.session() as session:
        assert heritage.inconsistencies(session) == []


def test_928_copies_and_their_codes_are_preserved(settings, database):
    connection = sqlite3.connect(settings.database_path)
    connection.execute("UPDATE sequences SET prefix = 'EX-' WHERE name = 'copy_barcode'")
    connection.commit()
    connection.close()
    works = []
    for n in range(116):
        work = make_notice(
            settings,
            f"Fonds {n:03d}",
            series=f"Série {n % 12}",
            volume=str(n // 12 + 1),
            audience="children" if n % 3 else "",
        )
        edition = _rows(settings, "SELECT id FROM editions WHERE work_id = ?", work)[0][0]
        catalogue.add_copies(database, edition, 8, "", None)
        works.append(work)
    assert _rows(settings, "SELECT COUNT(*), MIN(barcode), MAX(barcode) FROM copies") == [
        (928, "EX-000001", "EX-000928")
    ]
    copies = (
        "SELECT id, public_id, edition_id, barcode, inventory_number, call_number, location_id, shelf_position,"
        " status, version FROM copies ORDER BY id"
    )
    before = _digest(settings, copies)
    reports = _digest(settings, "SELECT * FROM condition_reports ORDER BY id")
    # 1. L'héritage de douze séries
    for index in range(12):
        series_id = _series(settings, f"Série {index}")
        _apply_series(
            database,
            series_id,
            heritage.SeriesInfo(
                f"Série {index}", "ongoing", audience="children", categories=("Fonds",), summary="Présentation."
            ),
        )
    # 2. Un lot sur toutes les notices
    _plan, report = _run(database, works, batch.Request(tags={"genres": ("ajouter", ("Classique",))}, section=("", "")))
    assert len(report.done) == 116
    assert _digest(settings, copies) == before  # ni code, ni inventaire, ni place, ni statut, ni version
    # 3. Des décisions d'entretien sur les 928 exemplaires : des décisions, jamais des constats
    ids = [row[0] for row in _rows(settings, "SELECT id FROM copies ORDER BY id")]
    actor = Actor(None, frozenset({"*"}))
    with database.session() as session:
        plan = batch_copies.plan(session, ids, "entretien", "to_examine", "")
    versions = {item.copy_id: item.version for item in plan.items}
    done = batch_copies.apply(
        database, ids, "entretien", "to_examine", "", versions, actor=actor, user_id=None, scope="filtre"
    )
    assert len(done.done) == 928
    assert _digest(settings, copies) == before
    assert _digest(settings, "SELECT * FROM condition_reports ORDER BY id") == reports
    assert _rows(settings, "SELECT COUNT(*) FROM copy_care_decisions WHERE action = 'to_examine'") == [(928,)]
    assert _rows(settings, "SELECT COUNT(*) FROM audit_log WHERE action = 'condition.care'") == [(928,)]
    with database.session() as session:
        assert heritage.inconsistencies(session) == []
