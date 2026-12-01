# SPDX-License-Identifier: EUPL-1.2
"""Lot L10 : dates bibliographiques, identifiants selon le document, complétude contextuelle, séries, état physique.

Scénarios de la mission (F2) : livre avec ISBN et plusieurs dates, magazine avec ISSN sans ISBN, magazine avec EAN et
ISSN, livre ancien sans ISBN, identifiant inconnu ou sans objet, date approximative et dépôt légal, complétude après
modification, série complète physiquement mais incomplète en métadonnées, tomes incertains, plusieurs exemplaires d'un
même tome, exemplaires aux états différents, compatibilité avec le carnet L9. Données inventées."""

from __future__ import annotations

import sqlite3

import pytest

from biblyo.core.db import Database
from biblyo.core.errors import FormErrors
from biblyo.modules.catalogue import metadata, series_view, service
from biblyo.modules.catalogue import repository as repo
from biblyo.modules.catalogue.metadata import DateInput, IdentifierInput
from biblyo.modules.catalogue.models import Work
from biblyo.modules.condition import care
from biblyo.modules.condition import service as condition
from biblyo.modules.condition.service import Actor

from ..factories import make_notice

EVERYTHING = Actor(None, frozenset({"*"}))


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


def _notice(database, work_id):
    with database.session() as session:
        return repo.load_notice(session, work_id)


def _edition(settings, work_id):
    return _rows(settings, "SELECT id FROM editions WHERE work_id = ? AND is_primary = 1", work_id)[0][0]


def _item(notice, key):
    return next(item for item in notice.quality.items if item.key == key)


# --- Dates -----------------------------------------------------------------------------------------------------------
def test_book_with_isbn_and_several_dates_of_the_same_kind(settings, database):
    work = make_notice(settings, "Le Grand Voyage", isbn="978-2-07-040850-4", year="1961", authors=("A. Fictif",))
    edition = _edition(settings, work)
    # La date reflet de l'ancien champ « Année » existe dès la création
    assert _rows(
        settings, "SELECT kind, display, legacy_field FROM bibliographic_dates WHERE edition_id = ?", edition
    ) == [("publication", "1961", "publication")]
    metadata.add_date(database, "edition", edition, DateInput("printing", "month", year="1961", month="9"), None)
    metadata.add_date(
        database,
        "edition",
        edition,
        DateInput("printing", "month", year="1962", month="2", source="achevé d’imprimer"),
        None,
    )
    metadata.add_date(database, "work", work, DateInput("first_publication", "year", year="1959"), None)
    with database.session() as session:
        chronology = metadata.chronology(session, work)
    groups = {group.kind: [item.display for item in group.dates] for group in chronology.groups}
    assert groups["printing"] == ["septembre 1961", "février 1962"]  # plusieurs dates du même type, dans l'ordre
    assert groups["first_publication"] == ["1959"] and groups["publication"] == ["1961"]
    assert _rows(settings, "SELECT publication_year FROM editions WHERE id = ?", edition) == [(1961,)]


def test_a_kind_is_refused_on_the_wrong_entity(settings, database):
    work = make_notice(settings)
    with pytest.raises(FormErrors) as caught:
        metadata.add_date(
            database, "edition", _edition(settings, work), DateInput("acquisition", "year", year="2020"), None
        )
    assert "type_date" in caught.value.fields
    connection = sqlite3.connect(settings.database_path)
    with pytest.raises(sqlite3.IntegrityError):  # et la base le refuse aussi, sans passer par le service
        connection.execute(
            "INSERT INTO bibliographic_dates (edition_id, kind, precision, start_date, qualifier, display, origin,"
            " version, created_at, updated_at) VALUES (?, 'acquisition', 'year', '2020-01-01', 'exact', '2020',"
            " 'manual', 1, 'x', 'x')",
            (_edition(settings, work),),
        )
    with pytest.raises(sqlite3.IntegrityError):  # une date sur deux entités à la fois
        connection.execute(
            "INSERT INTO bibliographic_dates (work_id, edition_id, kind, precision, start_date, qualifier, display,"
            " origin, version, created_at, updated_at) VALUES (?, ?, 'other', 'year', '2020-01-01', 'exact', '2020',"
            " 'manual', 1, 'x', 'x')",
            (work, _edition(settings, work)),
        )
    connection.close()


def test_approximate_date_and_legal_deposit_never_replace_publication(settings, database):
    work = make_notice(settings, "Almanach", year="1890")
    edition = _edition(settings, work)
    metadata.add_date(
        database,
        "edition",
        edition,
        DateInput("legal_deposit", "quarter", year="1891", quarter="2", legal_deposit_basis="printed"),
        None,
    )
    metadata.add_date(database, "edition", edition, DateInput("copyright", "year", year="1889"), None)
    assert _rows(settings, "SELECT publication_year, publication_date FROM editions WHERE id = ?", edition) == [
        (1890, None)
    ]
    with pytest.raises(FormErrors) as caught:  # « mention imprimée » ou « vérifié » : obligatoire, jamais deviné
        metadata.add_date(database, "edition", edition, DateInput("legal_deposit", "year", year="1891"), None)
    assert "base_depot" in caught.value.fields
    # La date de publication devient approximative : elle compte « à vérifier »
    (date_id,) = _rows(settings, "SELECT id FROM bibliographic_dates WHERE legacy_field = 'publication'")[0]
    metadata.update_date(
        database, date_id, DateInput("publication", "year", year="1890", qualifier="circa"), None, None
    )
    assert _rows(settings, "SELECT publication_year, publication_date FROM editions WHERE id = ?", edition) == [
        (1890, "vers 1890")
    ]
    assert _item(_notice(database, work), "publication_date").state == "uncertain"


def test_old_and_new_interfaces_never_diverge(settings, database):
    work = make_notice(settings, "Deux écrans", year="2003")
    edition = _edition(settings, work)
    notice = _notice(database, work)
    # Ancien formulaire « Publication » : la date reflet suit
    service.update_edition(
        database, edition, service.EditionInput(year="2004", date="05/2004", isbn=None), notice.primary.version, None
    )
    assert _rows(settings, "SELECT display, precision FROM bibliographic_dates WHERE edition_id = ?", edition) == [
        ("mai 2004", "month")
    ]
    # Nouvelle interface : l'ancien champ suit
    (date_id,) = _rows(settings, "SELECT id FROM bibliographic_dates WHERE edition_id = ?", edition)[0]
    metadata.update_date(database, date_id, DateInput("publication", "year", year="2005"), None, None)
    assert _rows(settings, "SELECT publication_year, publication_date FROM editions WHERE id = ?", edition) == [
        (2005, None)
    ]
    # Une seconde date de publication prend le relais quand la première est supprimée
    metadata.add_date(database, "edition", edition, DateInput("publication", "year", year="2006"), None)
    metadata.delete_date(database, date_id, None)
    assert _rows(settings, "SELECT publication_year FROM editions WHERE id = ?", edition) == [(2006,)]
    assert _rows(settings, "SELECT legacy_field FROM bibliographic_dates WHERE edition_id = ?", edition) == [
        ("publication",)
    ]


def test_acquisition_date_follows_the_copy_form(settings, database):
    from biblyo.modules.holdings import service as holdings
    from biblyo.modules.holdings.service import CopyInput

    work = make_notice(settings)
    (copy_id,) = service.add_copies(database, _edition(settings, work), 1, "", None)
    current = _rows(settings, "SELECT barcode, inventory_number, version FROM copies WHERE id = ?", copy_id)[0]
    holdings.update_copy(
        database,
        copy_id,
        CopyInput(barcode=current[0] or "", inventory_number=current[1], acquired_on="03/2021"),
        current[2],
        None,
    )
    assert _rows(
        settings, "SELECT kind, display, legacy_field FROM bibliographic_dates WHERE copy_id = ?", copy_id
    ) == [("acquisition", "mars 2021", "acquired_on")]
    (date_id,) = _rows(settings, "SELECT id FROM bibliographic_dates WHERE copy_id = ?", copy_id)[0]
    metadata.update_date(
        database, date_id, DateInput("acquisition", "day", year="2021", month="3", day="14"), None, None
    )
    assert _rows(settings, "SELECT acquired_on FROM copies WHERE id = ?", copy_id) == [("2021-03-14",)]


# --- Identifiants ----------------------------------------------------------------------------------------------------
def test_magazine_with_issn_and_no_isbn_is_not_missing_an_isbn(settings, database):
    work = make_notice(
        settings,
        "Le Journal des Curieux n° 312",
        document_type="magazine",
        series="Le Journal des Curieux",
        volume="312",
    )
    edition = _edition(settings, work)
    notice = _notice(database, work)
    assert notice.profile == "periodical"
    assert _item(notice, "identifier").label == "ISSN" and _item(notice, "identifier").state == "missing"
    assert "ISBN" not in notice.missing
    metadata.add_identifier(database, edition, IdentifierInput("issn", "0395-2037"), None)
    metadata.add_identifier(database, edition, IdentifierInput("ean", "3770018520100"), None)
    notice = _notice(database, work)
    assert _item(notice, "identifier").state == "filled"
    with database.session() as session:
        panel = metadata.identifier_panels(session, "periodical", [edition])[edition]
    states = {family.family: family.state for family in panel.families}
    assert states["isbn"] == "not_applicable" and states["issn"] == "present" and states["ean"] == "present"
    assert "ISBN" not in [family.label for family in panel.relevant]


def test_rare_book_without_isbn_uses_its_reference(settings, database):
    work = make_notice(settings, "Traité des bibliothèques", document_type="livre_ancien", authors=("Auteur Ancien",))
    edition = _edition(settings, work)
    service.update_edition(
        database,
        edition,
        service.EditionInput(isbn=None, publication_place="Lyon", printer="Imprimeur Fictif", year=""),
        None,
        None,
    )
    metadata.add_date(
        database,
        "edition",
        edition,
        DateInput("publication", "year", year="1750", qualifier="circa", source="page de titre"),
        None,
    )
    notice = _notice(database, work)
    assert notice.profile == "rare_book"
    assert _item(notice, "identifier").state == "missing" and _item(notice, "place").state == "filled"
    assert _item(notice, "publisher").state == "filled"  # l'imprimeur suffit
    assert _item(notice, "publication_date").state == "uncertain"
    metadata.add_identifier(database, edition, IdentifierInput("bib_reference", "Répertoire fictif, II, 123"), None)
    assert _item(_notice(database, work), "identifier").state == "filled"
    assert not _rows(settings, "SELECT 1 FROM edition_identifiers WHERE scheme LIKE 'isbn%'")  # aucun ISBN inventé


def test_unknown_to_search_none_and_not_applicable_are_distinct(settings, database):
    work = make_notice(settings, "Sans numéro")
    edition = _edition(settings, work)
    base = _notice(database, work).completeness
    metadata.set_identifier_status(database, edition, "isbn", "to_search", "", None)
    notice = _notice(database, work)
    assert notice.completeness == base and _item(notice, "identifier").note == "Recherche à effectuer"
    metadata.set_identifier_status(database, edition, "isbn", "none_assigned", "", None)
    assert _notice(database, work).completeness > base  # une information vérifiée : renseignée
    metadata.set_identifier_status(database, edition, "isbn", "not_applicable", "", None)
    notice = _notice(database, work)
    assert _item(notice, "identifier").state == "na" and "ISBN" not in notice.missing
    metadata.add_identifier(database, edition, IdentifierInput("isbn", "2070408507"), None)
    assert _rows(settings, "SELECT COUNT(*) FROM edition_identifier_statuses") == [(0,)]  # la valeur remplace l'état


def test_check_digits_are_verified_and_values_never_invented(settings, database):
    work = make_notice(settings)
    edition = _edition(settings, work)
    for family, value in (("issn", "0395-2038"), ("ean", "3770018520101"), ("isbn", "978-2-07-040850-5")):
        with pytest.raises(FormErrors):
            metadata.add_identifier(database, edition, IdentifierInput(family, value), None)
    assert _rows(settings, "SELECT COUNT(*) FROM edition_identifiers") == [(0,)]


def test_the_isbn_field_keeps_rows_and_other_identifiers(settings, database):
    work = make_notice(settings, isbn="978-2-07-040850-4")
    edition = _edition(settings, work)
    metadata.add_identifier(database, edition, IdentifierInput("ark_bnf", "ark:/12148/cb40096539h"), None)
    before = _rows(settings, "SELECT id, scheme, value FROM edition_identifiers ORDER BY id")
    notice = _notice(database, work)
    service.update_edition(
        database,
        edition,
        service.EditionInput(isbn="978-2-07-040850-4", publisher="Éditeur"),
        notice.primary.version,
        None,
    )
    assert _rows(settings, "SELECT id, scheme, value FROM edition_identifiers ORDER BY id") == before


# --- Complétude ------------------------------------------------------------------------------------------------------
def test_completeness_is_recalculated_after_every_change(settings, database):
    work = make_notice(settings, "Changements")
    first = _notice(database, work).completeness
    notice = _notice(database, work)
    service.update_content(database, work, service.ContentInput(summary="Un résumé."), notice.version, None)
    second = _notice(database, work).completeness
    assert second > first
    stored = _rows(settings, "SELECT completeness, completeness_rules FROM works WHERE id = ?", work)[0]
    assert stored == (second, 2)
    # Changer le type de document change ce qui s'applique : un magazine n'attend ni ISBN ni auteur
    notice = _notice(database, work)
    magazine = _rows(settings, "SELECT id FROM document_types WHERE code = 'magazine'")[0][0]
    service.update_identity(
        database, work, service.IdentityInput(title="Changements", document_type_id=magazine), notice.version, None
    )
    after = _notice(database, work)
    assert after.profile == "periodical" and "Auteurs" not in after.missing


def test_refresh_all_recalculates_only_outdated_notices(settings, database):
    work = make_notice(settings, "Ancienne règle")
    connection = sqlite3.connect(settings.database_path)
    connection.execute("UPDATE works SET completeness = 77, completeness_rules = 0 WHERE id = ?", (work,))
    connection.commit()
    connection.close()
    version = _rows(settings, "SELECT version, updated_at FROM works WHERE id = ?", work)
    assert metadata.refresh_all(database) == (1, 1)
    assert metadata.refresh_all(database) == (0, 0)
    assert _rows(settings, "SELECT version, updated_at FROM works WHERE id = ?", work) == version  # ni version ni date


# --- Séries et exemplaires -------------------------------------------------------------------------------------------
def _series_id(settings, title):
    return _rows(settings, "SELECT id FROM series WHERE title = ?", title)[0][0]


def test_series_physically_complete_with_incomplete_metadata(settings, database):
    works = [make_notice(settings, f"Tome {n}", series="Les Hirondelles", volume=str(n)) for n in (1, 2, 3)]
    for work in works:
        service.add_copies(database, _edition(settings, work), 1, "", None)
    service.add_copies(database, _edition(settings, works[0]), 2, "", None)  # trois exemplaires du tome 1
    with database.session() as session:
        detail = series_view.detail(session, _series_id(settings, "Les Hirondelles"))
    card = detail.card
    assert card.present == 3 and card.percent == 100 and card.is_complete  # trois tomes, pas cinq
    assert card.info.works == 3 and card.info.average < 100 and card.info.complete == 0
    assert card.info.next_work_id in works
    assert card.health.total == 5  # cinq exemplaires physiques, chacun compté une fois
    with database.session() as session:
        assert _series_id(settings, "Les Hirondelles") in series_view.metadata_incomplete_ids(session)


def test_series_with_uncertain_numbers_is_not_called_incomplete(settings, database):
    for n in (1, 4):
        make_notice(settings, f"Tome {n}", series="Les Trous", volume=str(n))
    with database.session() as session:
        card = series_view.detail(session, _series_id(settings, "Les Trous")).card
    assert card.unverified == 2 and card.missing == 0 and card.percent == 100 and card.is_uncertain


def test_each_work_counts_once_in_the_information_average(settings, database):
    work = make_notice(settings, "Seul", series="Une Série", volume="1")
    edition = _edition(settings, work)
    service.add_copies(database, edition, 4, "", None)
    service.add_edition(database, work, service.EditionInput(publisher="Autre"), None)
    with database.session() as session:
        info = series_view.info_by_series(session, [_series_id(settings, "Une Série")])
        stored = session.get(Work, work).completeness
    item = next(iter(info.values()))
    assert item.works == 1 and item.average == stored


def test_copies_with_different_states_and_carnet_compatibility(settings, database):
    work = make_notice(settings, "États", series="États", volume="1")
    edition = _edition(settings, work)
    first, second, third = service.add_copies(database, edition, 3, "", None)
    connection = sqlite3.connect(settings.database_path)
    connection.execute("UPDATE copies SET status = 'available'")
    connection.commit()
    connection.close()
    # Un constat du carnet L9 « Très abîmé » sur le premier ; une décision explicite « à nettoyer » sur le second
    report = condition.open_draft(database, first, "initial", EVERYTHING)
    condition.set_summary(database, report, EVERYTHING, overall="very_damaged")
    condition.validate(database, report, EVERYTHING)
    care.record_decision(database, second, "to_clean", "taches de café", EVERYTHING)
    with database.session() as session:
        states = care.healths(session, [first, second, third])
    assert states[first].state == "very_damaged"
    assert states[second].state == "to_clean" and "unchecked" in states[second].flags
    assert states[third].state == "unchecked"  # aucun constat : « contrôle d'état manquant », jamais « bon »
    care.record_decision(database, second, "cleaned", "", EVERYTHING)
    with database.session() as session:
        assert care.healths(session, [second])[second].state == "unchecked"
        summary = care.summarize(care.healths(session, [first, second, third]).values())
    assert summary.total == 3 and summary.counts == {"very_damaged": 1, "unchecked": 2}


def test_care_decisions_need_the_right_to_record(settings, database):
    from biblyo.core.errors import BusinessError

    work = make_notice(settings)
    (copy_id,) = service.add_copies(database, _edition(settings, work), 1, "", None)
    with pytest.raises(BusinessError):
        care.record_decision(database, copy_id, "to_clean", "", Actor(1, frozenset({"condition.view"})))
    with pytest.raises(BusinessError):
        care.record_decision(database, copy_id, "deviné d'une note", "", EVERYTHING)


def test_the_command_recalculates_outdated_notices(settings, run_cli):
    work = make_notice(settings, "Avant la mise à jour")
    connection = sqlite3.connect(settings.database_path)
    connection.execute("UPDATE works SET completeness = 40, completeness_rules = 0 WHERE id = ?", (work,))
    connection.commit()
    connection.close()
    result = run_cli(settings, "biblyo catalogue completude")
    assert result.exit_code == 0 and "1 notice(s)" in result.output
    assert _rows(settings, "SELECT completeness_rules FROM works WHERE id = ?", work) == [(2,)]
    again = run_cli(settings, "biblyo catalogue completude")
    assert "0 notice(s)" in again.output
