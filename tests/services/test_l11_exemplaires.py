# SPDX-License-Identifier: EUPL-1.2
"""« Tous les exemplaires » et filtres avancés (lot L11), sur une base réelle. Données inventées.

Une ligne par exemplaire physique ; ET entre familles, OU entre valeurs ; « disponible ET à nettoyer » porte sur **le
même** exemplaire ; les familles du carnet n'existent pas sans le droit de le voir ; un livre jamais contrôlé n'est
jamais « sans défaut » ; statistiques sur toute la sélection."""

from __future__ import annotations

import sqlite3
from datetime import date

import pytest
from starlette.datastructures import QueryParams

from biblyo.core.db import Database
from biblyo.modules.catalogue import copies, facets, listing
from biblyo.modules.catalogue import service as catalogue
from biblyo.modules.circulation import rules
from biblyo.modules.circulation import service as circulation
from biblyo.modules.circulation.service import Actor as LoanActor
from biblyo.modules.circulation.service import LendItem, LendRequest
from biblyo.modules.condition import care, carnet
from biblyo.modules.condition import service as condition
from biblyo.modules.condition.service import Actor, FindingInput

from ..factories import make_notice
from ..web.test_circulation_counter import RIGHTS, _adult

ALL = Actor(None, frozenset({"*"}))
TODAY = date(2026, 12, 2)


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


def _sql(settings, query, *params):
    connection = sqlite3.connect(settings.database_path)
    try:
        connection.execute(query, params)
        connection.commit()
    finally:
        connection.close()


def _book(settings, database, title, count=1, **values):
    work = make_notice(settings, title, **values)
    edition = _rows(settings, "SELECT id FROM editions WHERE work_id = ?", work)[0][0]
    ids = catalogue.add_copies(database, edition, count, "", None)
    for copy_id in ids:
        _sql(settings, "UPDATE copies SET status = 'available' WHERE id = ?", copy_id)
    return work, ids


def _check(database, copy_id, *findings, overall="good"):
    report = condition.open_draft(database, copy_id, "initial", ALL)
    for item in findings:
        condition.add_finding(database, report, item, ALL)
    condition.set_summary(database, report, ALL, overall=overall)
    condition.validate(database, report, ALL)
    return report


def _query(private=True, **params):
    pairs = []
    for key, value in params.items():
        for item in value if isinstance(value, list | tuple) else [value]:
            pairs.append((key, str(item)))
    return copies.CopyQuery.from_params(QueryParams(pairs), private=private)


def _run(database, private=True, **params):
    with database.session() as session:
        return copies.run(session, _query(private, **params), private=private, today=TODAY)


@pytest.fixture
def fonds(settings, database):
    """Un livre en deux exemplaires aux états différents, un livre sans contrôle, un brouillon, un livre abîmé."""
    hirondelles, (first, second) = _book(settings, database, "Les Hirondelles", 2, series="Oiseaux", volume="1")
    _check(database, first)  # bon état, aucun défaut constaté
    care.record_decision(database, second, "to_clean", "", ALL)  # à nettoyer, jamais constaté
    _check(database, second, FindingInput("cover.scratch", "front_cover", "top_right", severity="minor"))
    phare, (alone,) = _book(settings, database, "Le Phare", 1)
    brouillon, (draft_copy,) = _book(settings, database, "Brouillons", 1)
    condition.open_draft(database, draft_copy, "initial", ALL)
    abime, (damaged,) = _book(settings, database, "Abîmé", 1)
    _check(database, damaged, FindingInput("spine.tear", "spine", "middle", severity="major"), overall="poor")
    return {
        "works": {"hirondelles": hirondelles, "phare": phare, "brouillon": brouillon, "abime": abime},
        "copies": {"first": first, "second": second, "alone": alone, "draft": draft_copy, "damaged": damaged},
    }


def test_one_row_per_physical_copy(fonds, database):
    result = _run(database)
    assert result.total == 5
    titles = [row.title for row in result.rows]
    assert titles.count("Les Hirondelles") == 2  # deux exemplaires, deux entrées
    assert result.stats.whole and result.stats.fonds == 5


def test_carnet_states_never_and_explicit_no_defect(fonds, database):
    result = _run(database)
    by_id = {row.id: row for row in result.rows}
    ids = fonds["copies"]
    assert by_id[ids["alone"]].carnet.status == "never" and not by_id[ids["alone"]].carnet.no_defect
    assert by_id[ids["first"]].carnet.no_defect and by_id[ids["first"]].carnet.percent == 100
    assert by_id[ids["draft"]].carnet.status == "draft"
    never = _run(database, carnet="jamais")
    assert [row.id for row in never.rows] == [ids["alone"]]
    none = _run(database, anomalies="sans-defaut")
    assert [row.id for row in none.rows] == [ids["first"]]  # jamais un livre non contrôlé


def test_and_between_families_or_within(fonds, database):
    ids = fonds["copies"]
    both = _run(database, carnet=["jamais", "brouillon"])
    assert {row.id for row in both.rows} == {ids["alone"], ids["draft"]}
    narrowed = _run(database, carnet=["jamais", "brouillon"], q="Phare")
    assert [row.id for row in narrowed.rows] == [ids["alone"]]
    severities = _run(database, gravite=["major", "critical"])
    assert [row.id for row in severities.rows] == [ids["damaged"]]


def test_same_copy_semantics_on_the_notice_catalogue(fonds, settings, database):
    """« Disponible ET à nettoyer » : le même exemplaire. Les Hirondelles ont un exemplaire disponible et un exemplaire
    à nettoyer : on prête le second, plus aucun exemplaire n'est à la fois disponible et à nettoyer."""
    ids = fonds["copies"]
    selection = facets.parse(
        QueryParams([("dispo", "available"), ("entretien", "to_clean")]), page="works", private=True
    )
    with database.session() as session:
        assert copies.works_matching(session, selection, private=True, today=TODAY) == [fonds["works"]["hirondelles"]]
    patron = _adult(database)
    circulation.lend(
        database, LendRequest(patron, (LendItem(ids["second"]),), rules.MODE_SELF), LoanActor(None, RIGHTS)
    )
    with database.session() as session:
        assert copies.works_matching(session, selection, private=True, today=TODAY) == []
        # séparément, chaque condition est toujours satisfaite par un exemplaire de l'œuvre
        alone = facets.parse(QueryParams([("entretien", "to_clean")]), page="works", private=True)
        assert copies.works_matching(session, alone, private=True, today=TODAY) == [fonds["works"]["hirondelles"]]
    lent = _run(database, pret="en-cours")
    assert [row.id for row in lent.rows] == [ids["second"]] and lent.rows[0].state.state == "on_loan"


def test_notice_catalogue_applies_copy_families_per_copy(fonds, database):
    criteria = listing.Criteria.from_params({})
    selection = facets.parse(QueryParams([("carnet", "jamais")]), page="works", private=True)
    with database.session() as session:
        found = listing.run(session, criteria, selection=selection, private=True)
    assert [card.id for card in found.cards] == [fonds["works"]["phare"]]


def test_carnet_families_do_not_exist_without_the_right(fonds, database):
    hidden = _run(database, private=False, carnet="jamais", gravite="major", tri="carnet")
    assert hidden.total == 5  # paramètres ignorés : rien ne se devine
    assert all(row.carnet is None and row.health is None for row in hidden.rows)
    assert hidden.stats.carnet is None
    query = _query(False, tri="carnet", carnet="jamais")
    assert query.tri == "titre" and not query.selection


def test_stats_cover_the_whole_selection_and_separate_coverage_from_filling(fonds, database):
    result = _run(database, view="list")
    summary = result.stats.carnet
    assert summary.total == 5 and summary.never == 1 and summary.checked == 3
    assert summary.coverage == 60  # trois exemplaires sur cinq ont un constat validé
    assert result.stats.needs_care == 1  # à nettoyer
    filtered = _run(database, q="Hirondelles")
    assert not filtered.stats.whole and filtered.stats.total == 2


def test_lost_and_withdrawn_only_on_explicit_selection(fonds, settings, database):
    _sql(settings, "UPDATE copies SET status = 'lost' WHERE id = ?", fonds["copies"]["alone"])
    assert _run(database).total == 4
    lost = _run(database, administratif="lost")
    assert [row.id for row in lost.rows] == [fonds["copies"]["alone"]]


def test_sort_by_least_filled_carnet_and_by_inventory(fonds, database):
    least = _run(database, tri="carnet")
    assert least.rows[0].carnet.percent == 0
    most = _run(database, tri="carnet", ordre="desc")
    assert most.rows[0].carnet.percent == 100
    by_number = _run(database, tri="inventaire")
    numbers = [row.inventory for row in by_number.rows]
    assert numbers == sorted(numbers, key=lambda value: (not value.isdigit(), int(value) if value.isdigit() else 0))


def test_repair_done_and_stale_after_maintenance(fonds, database):
    damaged = fonds["copies"]["damaged"]
    care.record_decision(database, damaged, "repair_done", "", ALL)
    done = _run(database, entretien="repair_done")
    assert [row.id for row in done.rows] == [damaged]
    stale = _run(database, carnet="a-actualiser")
    assert [row.id for row in stale.rows] == [damaged]
    assert stale.rows[0].carnet.stale_reason == "care"


def test_query_url_round_trip_and_saved_form(fonds):
    query = _query(
        q="Phare", carnet=["jamais", "brouillon"], tri="carnet", ordre="desc", view="list", masquer="couverture"
    )
    again = copies.CopyQuery.from_params(QueryParams(query.pairs()), private=True)
    assert again == query
    assert query.saved()["_page"] == "exemplaires"
    assert query.sort_url("carnet").endswith("ordre=asc") or "ordre=desc" not in query.sort_url("carnet")
    assert "masquer" not in query.column_url("couverture")


def test_carnet_batch_reads_a_large_fonds_in_few_queries(settings, database):
    ids = [copy_id for index in range(3) for copy_id in _book(settings, database, f"Fonds {index}", 40)[1]]
    for copy_id in ids[:10]:
        _check(database, copy_id)
    with database.session() as session:
        found = carnet.carnets(session, ids, today=TODAY)
    assert sum(1 for item in found.values() if item.is_checked) == 10
    assert sum(1 for item in found.values() if item.status == "never") == 110


def test_stale_signal_survives_missing_data(settings, database):
    """Un carnet incomplet **et** à actualiser : le manque est le statut, « à actualiser » reste un signal filtrable."""
    _work, (copy_id,) = _book(settings, database, "Incomplet", 1)
    _check(database, copy_id, FindingInput("spine.tear", "spine", "", severity="minor"))  # sans position
    care.record_decision(database, copy_id, "cleaned", "", ALL)
    result = _run(database, carnet="a-actualiser")
    assert [row.id for row in result.rows] == [copy_id]
    assert result.rows[0].carnet.status == "missing" and result.rows[0].carnet.is_stale
