# SPDX-License-Identifier: EUPL-1.2
"""Ordre des tomes et navigation de tome en tome (complément L11-N1), sur une base réelle. Données inventées.

Ordre bibliographique stable : 1, 2, 2,5, 3… ; manquants confirmés et numéros à vérifier à leur place, jamais comme
notices ; hors-série et intégrale par libellé ; tomes sans numéro à la fin, par titre ; plusieurs notices au même
numéro : un seul arrêt, avec un choix ; série principale par défaut, autre série sur demande ; parcours d'un compte."""

from __future__ import annotations

import sqlite3

import pytest

from biblyo.core.db import Database
from biblyo.core.errors import BusinessError
from biblyo.modules.catalogue import runs, volumes
from biblyo.modules.catalogue import service as catalogue

from ..factories import make_notice, make_user


@pytest.fixture
def database(settings):
    instance = Database(settings.database_path)
    yield instance
    instance.dispose()


def _series_id(settings, title):
    connection = sqlite3.connect(settings.database_path)
    try:
        return connection.execute("SELECT id FROM series WHERE title = ?", (title,)).fetchone()[0]
    finally:
        connection.close()


def _labels(order):
    return [(stop.label, stop.state, len(stop.entries)) for stop in order.stops]


def test_twenty_volumes_in_order_with_ends(settings, database):
    ids = [make_notice(settings, f"Essai {n}", series="Les Essais", volume=str(n)) for n in range(20, 0, -1)][::-1]
    series_id = _series_id(settings, "Les Essais")
    with database.session() as session:
        order = volumes.series_order(session, series_id)
        first = volumes.navigation(session, ids[0])
        last = volumes.navigation(session, ids[-1])
        middle = volumes.navigation(session, ids[9])
    assert [stop.label for stop in order.stops] == [str(n) for n in range(1, 21)]
    assert first.previous is None and first.next.first.work_id == ids[1] and first.position_text == "1 sur 20"
    assert last.next is None and last.previous.first.work_id == ids[-2] and last.is_last
    assert middle.index == 10 and middle.total == 20 and middle.anchor == "tome-10"
    # Du premier au dernier en suivant « suivant » : les vingt, dans l'ordre, une seule fois
    seen, current = [], ids[0]
    with database.session() as session:
        while current is not None:
            seen.append(current)
            step = volumes.navigation(session, current).next
            current = step.first.work_id if step else None
    assert seen == ids


def test_decimals_specials_gaps_and_unnumbered_are_stable(settings, database):
    for volume in ("3", "1", "2,5", "2", "Intégrale 1", "HS 1", "5"):
        make_notice(settings, f"Tome {volume}", series="Ordre", volume=volume)
    loose = make_notice(settings, "Album sans numéro", series="Ordre")
    series_id = _series_id(settings, "Ordre")
    with database.session() as session:
        order = volumes.series_order(session, series_id)
        again = volumes.series_order(session, series_id)
        nav = volumes.navigation(session, order.stops[3].entries[0].work_id)  # tome 3
        tail = volumes.navigation(session, loose)
    assert _labels(order) == [
        ("1", "present", 1),
        ("2", "present", 1),
        ("2,5", "present", 1),
        ("3", "present", 1),
        ("4", "unverified", 0),  # numéro à vérifier : visible, jamais une notice
        ("5", "present", 1),
        ("HS 1", "present", 1),
        ("Intégrale 1", "present", 1),
        ("", "present", 1),
    ]
    assert _labels(again) == _labels(order)  # même ordre à chaque lecture
    assert nav.next.stop.label == "5" and [gap.text for gap in nav.next.gaps] == ["t. 4 à vérifier"]
    assert tail.is_last and tail.stop.text == "Sans numéro" and tail.anchor == f"notice-{loose}"


def test_confirmed_missing_volume_is_shown_not_opened(settings, database):
    one = make_notice(settings, "Un", series="Manques", volume="1")
    three = make_notice(settings, "Trois", series="Manques", volume="3")
    series_id = _series_id(settings, "Manques")
    catalogue.confirm_volumes(database, series_id, "2", "", "Éditeur", None)
    with database.session() as session:
        nav = volumes.navigation(session, one)
    assert nav.next.first.work_id == three and [gap.text for gap in nav.next.gaps] == ["t. 2 manquant"]
    assert nav.total == 2  # deux tomes présents : le manquant n'est pas une notice


def test_two_notices_for_one_volume_is_one_stop_with_a_choice(settings, database):
    five = make_notice(settings, "Cinq", series="Doubles", volume="5")
    six_a = make_notice(settings, "Six (première)", series="Doubles", volume="6")
    six_b = make_notice(settings, "Six (seconde)", series="Doubles", volume="6")
    with database.session() as session:
        nav = volumes.navigation(session, five)
        inside = volumes.navigation(session, six_b)
    assert nav.next.is_choice and {entry.work_id for entry in nav.next.entries} == {six_a, six_b}
    assert nav.total == 2
    assert [entry.work_id for entry in inside.siblings] == [six_a]
    assert inside.anchor == f"notice-{six_b}"  # le second porte sa propre ancre dans la page de la série


def test_primary_series_by_default_other_series_on_request(settings, database):
    work = make_notice(settings, "Croisé", series="Principale", volume="2")
    make_notice(settings, "Avant", series="Principale", volume="1")
    other = make_notice(settings, "Autre 1", series="Secondaire", volume="1")
    secondary = _series_id(settings, "Secondaire")
    connection = sqlite3.connect(settings.database_path)
    connection.execute(
        "INSERT INTO work_series (work_id, series_id, volume_number, is_primary) VALUES (?, ?, 2, 0)", (work, secondary)
    )
    connection.commit()
    connection.close()
    with database.session() as session:
        default = volumes.navigation(session, work)
        chosen = volumes.navigation(session, work, secondary)
    assert default.series_title == "Principale" and default.is_primary
    assert [title for _id, title in default.others] == ["Secondaire"]
    assert chosen.series_title == "Secondaire" and not chosen.is_primary
    assert chosen.previous.first.work_id == other


def test_only_incomplete_volumes_in_completion_mode(settings, database):
    ids = [make_notice(settings, f"C {n}", series="Compléter", volume=str(n)) for n in range(1, 5)]
    connection = sqlite3.connect(settings.database_path)
    connection.execute(
        "UPDATE works SET completeness = 100, completeness_missing = 0, completeness_review = 0 WHERE id = ?", (ids[1],)
    )
    connection.commit()
    connection.close()
    series_id = _series_id(settings, "Compléter")
    with database.session() as session:
        nav = volumes.navigation(session, ids[0], only_incomplete=True)
        assert volumes.first_to_complete(session, series_id) == ids[0]
        assert volumes.first_to_complete(session, series_id, ids[1]) == ids[2]
    assert nav.next.first.work_id == ids[2]  # le tome 2, complet, est sauté


def test_runs_belong_to_their_account_and_skip_archived(settings, database):
    owner = make_user(settings, "owner", "librarian")
    other = make_user(settings, "other", "librarian")
    ids = [make_notice(settings, f"P {n}") for n in range(3)]
    public_id = runs.create(database, owner, "work", "Sélection", [ids[2], ids[0], ids[1], ids[0]], "/catalogue?q=p")
    with database.session() as session:
        run = runs.load(session, public_id, owner)
        assert runs.load(session, public_id, other) is None
    assert run.items == (ids[2], ids[0], ids[1]) and run.source == "/catalogue?q=p"
    nav = runs.navigation(run, ids[0])
    assert (nav.index, nav.total, nav.previous, nav.next) == (2, 3, ids[2], ids[1])
    catalogue.archive_work(database, ids[0], None)
    with database.session() as session:
        assert runs.load(session, public_id, owner).items == (ids[2], ids[1])
    with pytest.raises(BusinessError):
        runs.create(database, owner, "work", "Vide", [], "")
    assert runs.create(database, owner, "work", "x", [1], "https://ailleurs.example/") != ""
    with database.session() as session:
        unsafe = [r for r in (runs.load(session, pid, owner) for pid in [public_id]) if r]
    assert all(item.source.startswith("/catalogue") for item in unsafe)


def test_old_runs_are_forgotten(settings, database):
    owner = make_user(settings, "busy", "librarian")
    work = make_notice(settings, "Une")
    created = [runs.create(database, owner, "work", f"P{n}", [work]) for n in range(runs.KEEP + 3)]
    with database.session() as session:
        assert runs.load(session, created[0], owner) is None
        assert runs.load(session, created[-1], owner) is not None
