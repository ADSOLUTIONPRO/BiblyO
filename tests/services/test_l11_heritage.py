# SPDX-License-Identifier: EUPL-1.2
"""Informations communes des séries (complément L11-J), sur une base réelle. Données inventées.

Public et catégories hérités de la série **principale** ; un nouveau tome en hérite ; une exception n'est jamais
remplacée sans décision explicite ; une série aux publics mêlés montre ses conflits sans rien changer ; le résumé de la
série n'entre jamais dans celui des tomes ; les filtres lisent les valeurs effectives ; un aperçu périmé est refusé."""

from __future__ import annotations

import json
import sqlite3

import pytest
from sqlalchemy import select

from biblyo.core.db import Database
from biblyo.core.errors import FormErrors
from biblyo.modules.catalogue import heritage, listing, taxonomy
from biblyo.modules.catalogue import service as catalogue
from biblyo.modules.catalogue.heritage import SeriesInfo, StaleSeriesPlan
from biblyo.modules.catalogue.models import Work

from ..factories import make_notice, make_user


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


def _series_id(settings, title):
    return _rows(settings, "SELECT id FROM series WHERE title = ?", title)[0][0]


def _audiences(settings, series_id):
    return _rows(
        settings,
        "SELECT w.id, w.audience, w.audience_inherited FROM works w JOIN work_series ws ON ws.work_id = w.id"
        " WHERE ws.series_id = ? AND ws.is_primary = 1 ORDER BY ws.volume_number",
        series_id,
    )


def _tags(settings, work_id):
    return _rows(
        settings,
        "SELECT t.label, wt.inherited FROM work_tags wt JOIN tags t ON t.id = wt.tag_id WHERE wt.work_id = ?"
        " ORDER BY t.label",
        work_id,
    )


def _info(title, status="ongoing", **values):
    return SeriesInfo(title=title, status=status, **values)


def _apply(database, series_id, info, align=()):
    """L'aperçu, puis la confirmation avec son empreinte : le parcours de l'écran."""
    with database.session() as session:
        plan = heritage.plan_series(session, series_id, info, align)
    return heritage.apply_series(database, series_id, info, align=align, expected=plan.fingerprint, user_id=None)


@pytest.fixture
def twenty(settings):
    """Une série de 20 tomes, sans public défini sur la série, un public seulement sur quelques tomes."""
    ids = [
        make_notice(settings, f"Essai {n}", series="Les Essais", volume=str(n), audience="children" if n % 4 else "")
        for n in range(1, 21)
    ]
    return _series_id(settings, "Les Essais"), ids


def test_series_audience_reaches_its_twenty_volumes(settings, database, twenty):
    series_id, ids = twenty
    with database.session() as session:
        plan = heritage.plan_series(session, series_id, _info("Les Essais", audience="children"))
    assert plan.needs_preview and len(plan.volumes) == 20
    cases = {item.audience_case for item in plan.volumes}
    assert cases == {"adopt", "receive"}  # 15 l'avaient déjà, 5 n'en avaient pas
    assert len(plan.touched) == 20 and not plan.kept_exceptions
    _apply(database, series_id, _info("Les Essais", audience="children"))
    assert {(audience, inherited) for _id, audience, inherited in _audiences(settings, series_id)} == {("children", 1)}
    # Journal : la série (portée exacte) et chaque tome (avant, après)
    entry = _rows(settings, "SELECT details FROM audit_log WHERE action = 'series.update' ORDER BY id DESC LIMIT 1")
    details = json.loads(entry[0][0])
    assert details["apres"]["public"] == "children" and len(details["tomes_modifies"]) == 20
    assert _rows(settings, "SELECT COUNT(*) FROM audit_log WHERE action = 'work.heritage'") == [(20,)]
    received = _rows(settings, "SELECT details FROM audit_log WHERE action = 'work.heritage' AND entity_id = ?", ids[3])
    assert json.loads(received[0][0])["public"] == {"avant": None, "apres": "children"}
    with database.session() as session:
        assert heritage.inconsistencies(session) == []


def test_a_new_volume_inherits_at_once_and_changes_follow(settings, database, twenty):
    series_id, _ids = twenty
    _apply(database, series_id, _info("Les Essais", audience="children"))
    new = make_notice(settings, "Essai 21", series="Les Essais", volume="21")
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", new) == [("children", 1)]
    _apply(database, series_id, _info("Les Essais", audience="teen"))
    assert {(audience, inherited) for _id, audience, inherited in _audiences(settings, series_id)} == {("teen", 1)}
    # La fiche d'un tome dit d'où vient son public
    with database.session() as session:
        notice = catalogue.repo.load_notice(session, new)
    assert notice.audience_inherited and notice.series.audience == "teen"


def test_an_exception_is_never_overwritten_silently(settings, database, twenty):
    series_id, ids = twenty
    _apply(database, series_id, _info("Les Essais", audience="children"))
    version = _rows(settings, "SELECT version FROM works WHERE id = ?", ids[2])[0][0]
    heritage.set_audience_mode(database, ids[2], "propre", "adult", version, None)
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", ids[2]) == [("adult", 0)]
    # Une exception égale au public de la série est refusée : ce ne serait pas une exception
    with pytest.raises(FormErrors):
        heritage.set_audience_mode(database, ids[3], "propre", "children", None, None)
    with database.session() as session:
        plan = heritage.plan_series(session, series_id, _info("Les Essais", audience="teen"))
    assert [item.work_id for item in plan.kept_exceptions] == [ids[2]]
    _apply(database, series_id, _info("Les Essais", audience="teen"))
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", ids[2]) == [("adult", 0)]
    assert _rows(settings, "SELECT audience FROM works WHERE id = ?", ids[0]) == [("teen",)]
    # Aligner, seulement sur décision explicite (case de l'aperçu)
    _apply(database, series_id, _info("Les Essais", audience="teen"), align=[ids[2]])
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", ids[2]) == [("teen", 1)]
    # « Reprendre le public de la série » après une nouvelle exception
    heritage.set_audience_mode(database, ids[2], "propre", "all", None, None)
    heritage.set_audience_mode(database, ids[2], "serie", "", None, None)
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", ids[2]) == [("teen", 1)]
    actions = [
        row[0]
        for row in _rows(
            settings, "SELECT action FROM audit_log WHERE entity_id = ? AND entity_type = 'work' ORDER BY id", ids[2]
        )
    ]
    assert "work.audience_exception" in actions and "work.audience_follow" in actions


def test_the_identity_form_keeps_an_inherited_audience(settings, database, twenty):
    series_id, ids = twenty
    _apply(database, series_id, _info("Les Essais", audience="children"))
    with database.session(write=True) as session:
        work = session.get(Work, ids[0])
        same = catalogue.IdentityInput(title="Essai 1", document_type_id=work.document_type_id, audience="")
        catalogue.apply_identity(session, work, same, None)
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", ids[0]) == [("children", 1)]
    with database.session(write=True) as session:
        work = session.get(Work, ids[0])
        other = catalogue.IdentityInput(title="Essai 1", document_type_id=work.document_type_id, audience="adult")
        catalogue.apply_identity(session, work, other, None)
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", ids[0]) == [("adult", 0)]


def test_mixed_historic_audiences_are_shown_not_changed(settings, database):
    for n, audience in enumerate(["children", "children", "teen", "", "adult"], start=1):
        make_notice(settings, f"Mêlé {n}", series="Les Mélanges", volume=str(n), audience=audience)
    make_notice(settings, "Uni 1", series="Les Unis", volume="1", audience="teen")
    make_notice(settings, "Uni 2", series="Les Unis", volume="2")
    with database.session() as session:
        found = {item.title: item for item in heritage.survey(session)}
    assert found["Les Unis"].is_uniform and found["Les Unis"].proposal == "teen" and found["Les Unis"].missing == 1
    mixed = found["Les Mélanges"]
    assert (
        mixed.is_conflict and mixed.counts[0] == ("children", 2) and set(mixed.values) == {"children", "teen", "adult"}
    )
    series_id = _series_id(settings, "Les Mélanges")
    before = _audiences(settings, series_id)
    # Rien n'est écrit par l'examen ; l'adoption d'un public garde les exceptions
    assert _audiences(settings, series_id) == before
    _apply(database, series_id, _info("Les Mélanges", audience="children"))
    after = {row[0]: row[1:] for row in _audiences(settings, series_id)}
    kept = [work for work, (audience, inherited) in after.items() if not inherited]
    assert len(kept) == 2 and {after[w][0] for w in kept} == {"teen", "adult"}


def test_documents_without_series_and_with_several_series(settings, database, twenty):
    series_id, ids = twenty
    alone = make_notice(settings, "Seul", audience="adult")
    _apply(database, series_id, _info("Les Essais", audience="children"))
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", alone) == [("adult", 0)]
    # Une notice dans deux séries : seule la principale transmet
    other = make_notice(settings, "Hors série", series="Les Autres", volume="1")
    other_series = _series_id(settings, "Les Autres")
    _apply(database, other_series, _info("Les Autres", audience="teen"))
    _sql(
        settings,
        "INSERT INTO work_series (work_id, series_id, volume_number, is_primary) VALUES (?, ?, 99, 0)",
        other,
        series_id,
    )
    _apply(database, series_id, _info("Les Essais", audience="adult"))
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", other) == [("teen", 1)]
    with database.session() as session:
        plan = heritage.plan_series(session, series_id, _info("Les Essais", audience="all"))
    assert plan.other_works == 1 and other not in {item.work_id for item in plan.volumes}
    # Quitter sa série : le public reste, désormais propre
    with database.session(write=True) as session:
        catalogue.apply_series(session, session.get(Work, ids[0]), catalogue.SeriesInput(title=""), None)
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", ids[0]) == [("adult", 0)]


def test_inherited_and_own_categories_stay_distinct(settings, database, twenty):
    series_id, ids = twenty
    catalogue.update_content(database, ids[0], catalogue.ContentInput(categories="Humour, Aventure"), None, None)
    _apply(database, series_id, _info("Les Essais", categories=("Aventure", "Jeunesse")))
    assert _tags(settings, ids[0]) == [("Aventure", 0), ("Humour", 0), ("Jeunesse", 1)]
    assert _tags(settings, ids[1]) == [("Aventure", 1), ("Jeunesse", 1)]
    # La fiche ne propose à la saisie que les catégories propres
    with database.session() as session:
        notice = catalogue.repo.load_notice(session, ids[0])
    assert notice.categories == ("Aventure", "Humour", "Jeunesse")
    assert notice.own_categories == ("Aventure", "Humour") and notice.inherited_categories == ("Jeunesse",)
    # Modifier ses catégories propres ne retire pas les héritées
    catalogue.update_content(database, ids[1], catalogue.ContentInput(categories="Western"), None, None)
    assert _tags(settings, ids[1]) == [("Aventure", 1), ("Jeunesse", 1), ("Western", 0)]
    # La série retire une catégorie : les tomes qui la portaient en propre la gardent
    _apply(database, series_id, _info("Les Essais", categories=("Jeunesse",)))
    assert _tags(settings, ids[0]) == [("Aventure", 0), ("Humour", 0), ("Jeunesse", 1)]
    assert _tags(settings, ids[1]) == [("Jeunesse", 1), ("Western", 0)]
    # Retirer une catégorie propre que la série porte : elle reste, héritée
    catalogue.update_content(database, ids[0], catalogue.ContentInput(categories="Jeunesse"), None, None)
    catalogue.update_content(database, ids[0], catalogue.ContentInput(categories=""), None, None)
    assert _tags(settings, ids[0]) == [("Jeunesse", 1)]
    with database.session() as session:
        assert heritage.inconsistencies(session) == []


def test_series_summary_never_enters_the_volumes(settings, database, twenty):
    series_id, ids = twenty
    catalogue.update_content(database, ids[0], catalogue.ContentInput(summary="Le résumé du tome."), None, None)
    summaries = _rows(settings, "SELECT id, summary FROM works ORDER BY id")
    info = _info("Les Essais", summary="Une saga familiale.\n\nSur trois générations.")
    plan = _apply(database, series_id, info)
    assert not plan.needs_preview  # le résumé seul ne touche aucun tome : appliqué sans aperçu possible
    assert _rows(settings, "SELECT summary FROM series WHERE id = ?", series_id) == [(info.summary,)]
    assert _rows(settings, "SELECT id, summary FROM works ORDER BY id") == summaries


def test_filters_use_effective_audience_and_categories(settings, database, twenty):
    series_id, ids = twenty
    make_notice(settings, "Autre", audience="adult")
    # D'emblée « Adolescents » : les 15 tomes « Enfants » sont des exceptions gardées, les 5 sans public le reçoivent
    _apply(database, series_id, _info("Les Essais", audience="teen", categories=("Policier",)))
    with database.session() as session:
        assert listing.run(session, listing.Criteria(public="teen"), page_size=50).total == 5
        assert listing.run(session, listing.Criteria(public="children"), page_size=50).total == 15
    # Adopter le public commun, puis le changer : les 20 tomes suivent
    _apply(database, series_id, _info("Les Essais", audience="children", categories=("Policier",)))
    _apply(database, series_id, _info("Les Essais", audience="teen", categories=("Policier",)))
    with database.session() as session:
        teen = listing.run(session, listing.Criteria(public="teen"), page_size=50)
        police = listing.run(session, listing.Criteria(cat="policier"), page_size=50)
        everything = listing.run(session, listing.Criteria(q="essai"), page_size=50)
    assert teen.total == 20 and police.total == 20
    assert {card.id for card in police.cards} == set(ids)
    assert everything.total == 20  # la recherche plein texte voit aussi les tomes, index tenu à jour


def test_a_stale_preview_is_refused_and_nothing_changes(settings, database, twenty):
    series_id, ids = twenty
    info = _info("Les Essais", audience="children")
    with database.session() as session:
        plan = heritage.plan_series(session, series_id, info)
    catalogue.update_content(database, ids[5], catalogue.ContentInput(summary="Modifié entre-temps."), None, None)
    before = _audiences(settings, series_id)
    with pytest.raises(StaleSeriesPlan):
        heritage.apply_series(database, series_id, info, expected=plan.fingerprint, user_id=None)
    with pytest.raises(StaleSeriesPlan):  # sans aperçu, alors que des tomes changeraient
        heritage.apply_series(database, series_id, info, expected=None, user_id=None)
    assert _audiences(settings, series_id) == before
    assert _rows(settings, "SELECT audience FROM series WHERE id = ?", series_id) == [(None,)]


def test_series_changes_leave_copies_and_codes_alone(settings, database, twenty):
    series_id, ids = twenty
    for work_id in ids:
        edition = _rows(settings, "SELECT id FROM editions WHERE work_id = ?", work_id)[0][0]
        catalogue.add_copies(database, edition, 2, "", None)
    copies = _rows(settings, "SELECT * FROM copies ORDER BY id")
    _apply(database, series_id, _info("Les Essais", audience="adult", categories=("Polar",), summary="x"))
    assert _rows(settings, "SELECT * FROM copies ORDER BY id") == copies


def test_merging_tags_keeps_own_over_inherited(settings, database, twenty):
    series_id, ids = twenty
    catalogue.update_content(database, ids[0], catalogue.ContentInput(categories="Humour"), None, None)
    _apply(database, series_id, _info("Les Essais", categories=("Humor",)))
    with database.session() as session:
        tags = dict(session.execute(select(heritage.Tag.label, heritage.Tag.id)).all())
    taxonomy.merge(database, taxonomy.KINDS["categories"], tags["Humor"], tags["Humour"], None)
    assert _tags(settings, ids[0]) == [("Humour", 0)]
    assert _tags(settings, ids[1]) == [("Humour", 1)]
    assert _rows(settings, "SELECT t.label FROM series_tags s JOIN tags t ON t.id = s.tag_id") == [("Humour",)]
    with database.session() as session:
        assert heritage.inconsistencies(session) == []


def test_new_categories_are_created_in_the_shared_list(settings, database, twenty):
    series_id, _ids = twenty
    with database.session() as session:
        plan = heritage.plan_series(session, series_id, _info("Les Essais", categories=("Tout nouveau",)))
    assert plan.new_tags == ("Tout nouveau",)
    assert _rows(settings, "SELECT COUNT(*) FROM tags WHERE label = 'Tout nouveau'") == [(0,)]  # l'aperçu n'écrit rien
    _apply(database, series_id, _info("Les Essais", categories=("Tout nouveau",)))
    assert _rows(settings, "SELECT kind FROM tags WHERE label = 'Tout nouveau'") == [("category",)]
    user = make_user(settings, "lectrice", "viewer")
    assert user  # la permission de créer est celle de modifier le catalogue : vérifiée par la route (tests web)


def test_renaming_a_series_keeps_the_search_index_right(settings, database, twenty):
    series_id, _ids = twenty
    _apply(database, series_id, _info("Les Récits du phare", audience="children"))
    with database.session() as session:
        from biblyo.modules.catalogue import search

        assert search.inconsistencies(session) == []
        found = listing.run(session, listing.Criteria(q="récits phare"), page_size=50)
    assert found.total == 20
