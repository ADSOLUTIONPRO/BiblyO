# SPDX-License-Identifier: EUPL-1.2
"""Lot L10, écrans par HTTP : dates et chronologie, identifiants, qualité de la notice, assistant de saisie
(interrompu puis repris), pictogrammes et liste des exemplaires, séries à deux indicateurs, filtres.

Données inventées."""

from __future__ import annotations

import re
import sqlite3

import pytest

from biblyo.core.db import Database
from biblyo.modules.catalogue import service

from ..factories import make_notice

HX = {"HX-Request": "true"}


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


def _edition(settings, work):
    return _rows(settings, "SELECT id FROM editions WHERE work_id = ? AND is_primary = 1", work)[0][0]


def _version(settings, work):
    return _rows(settings, "SELECT version FROM works WHERE id = ?", work)[0][0]


def test_notice_shows_dates_identifiers_and_quality(client_as, settings):
    work = make_notice(settings, "Le Grand Voyage", isbn="978-2-07-040850-4", year="1961")
    page = client_as("librarian").get(f"/catalogue/notices/{work}?onglet=notice")
    assert page.status_code == 200
    html = page.text
    assert "Dates et chronologie" in html and "Ajouter une date" in html and 'id="date-nouvelle"' in html
    assert "Identifiants" in html and "9782070408504" in html and "(principal pour ce document)" in html
    overview = client_as("librarian").get(f"/catalogue/notices/{work}").text
    assert "Informations bibliographiques complétées à" in overview and "Compléter avec l’assistant" in overview
    assert "champs encore à renseigner" in overview


def test_add_edit_and_delete_a_date(client_as, settings):
    work = make_notice(settings, year="2003")
    edition = _edition(settings, work)
    browser = client_as("librarian")
    data = {
        "cible": f"edition:{edition}",
        "type_date": "legal_deposit",
        "precision": "quarter",
        "annee": "2003",
        "trimestre": "2",
        "base_depot": "printed",
        "source_date": "verso de la page de titre",
    }
    added = browser.post(f"/catalogue/notices/{work}/dates", data=data, follow_redirects=False)
    assert added.status_code == 303
    (date_id, display) = _rows(settings, "SELECT id, display FROM bibliographic_dates WHERE kind = 'legal_deposit'")[0]
    assert display == "2e trimestre 2003"
    page = browser.get(f"/catalogue/notices/{work}?onglet=notice").text
    assert "2e trimestre 2003" in page and "Mention imprimée sur l’ouvrage" in page
    # Saisie refusée : la fenêtre se rouvre avec le message, rien n'est écrit
    refused = browser.post(
        f"/catalogue/notices/{work}/dates", data={**data, "precision": "day", "mois": "2", "jour": "30"}
    )
    assert refused.status_code == 400 and "data-open-on-load" in refused.text and "Ce jour n’existe pas" in refused.text
    updated = browser.post(
        f"/catalogue/dates/{date_id}", data={**data, "annee": "2004", "version": "1"}, follow_redirects=False
    )
    assert updated.status_code == 303
    assert _rows(settings, "SELECT display FROM bibliographic_dates WHERE id = ?", date_id) == [("2e trimestre 2004",)]
    assert browser.post(f"/catalogue/dates/{date_id}/supprimer", follow_redirects=False).status_code == 303
    assert not _rows(settings, "SELECT 1 FROM bibliographic_dates WHERE id = ?", date_id)


def test_magazine_page_without_isbn(client_as, settings):
    work = make_notice(
        settings,
        "Le Journal des Curieux n° 312",
        document_type="magazine",
        series="Le Journal des Curieux",
        volume="312",
    )
    edition = _edition(settings, work)
    browser = client_as("librarian")
    assert (
        browser.post(
            f"/catalogue/editions/{edition}/identifiants",
            data={"famille": "issn", "valeur_identifiant": "0395-2037"},
            follow_redirects=False,
        ).status_code
        == 303
    )
    page = browser.get(f"/catalogue/notices/{work}?onglet=notice").text
    assert "0395-2037" in page and "Numéro du fascicule" in page
    assert "ISBN-13" not in page  # pas de case ISBN vide pour un périodique
    overview = browser.get(f"/catalogue/notices/{work}").text
    assert "ISBN — à renseigner" not in overview
    edit = browser.get(f"/catalogue/notices/{work}?onglet=notice&modifier=publication").text
    assert 'name="isbn"' not in edit and 'name="numero_fascicule"' in edit


def test_identifier_status_and_check_digit(client_as, settings):
    work = make_notice(settings)
    edition = _edition(settings, work)
    browser = client_as("librarian")
    wrong = browser.post(
        f"/catalogue/editions/{edition}/identifiants", data={"famille": "ean", "valeur_identifiant": "3770018520101"}
    )
    assert wrong.status_code == 400 and "clé de contrôle" in wrong.text and "data-open-on-load" in wrong.text
    assert (
        browser.post(
            f"/catalogue/editions/{edition}/identifiants/etat",
            data={"famille": "isbn", "etat": "to_search"},
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert _rows(settings, "SELECT family, status FROM edition_identifier_statuses") == [("isbn", "to_search")]


def test_viewers_and_volunteers_cannot_change_metadata(client_as, settings):
    work = make_notice(settings)
    edition = _edition(settings, work)
    viewer = client_as("viewer")
    page = viewer.get(f"/catalogue/notices/{work}?onglet=notice").text
    assert "Ajouter une date" not in page and "Ajouter un identifiant" not in page
    assert viewer.post(f"/catalogue/notices/{work}/dates", data={"cible": "work"}).status_code == 403
    assert viewer.post(f"/catalogue/editions/{edition}/identifiants", data={}).status_code == 403
    assert viewer.get(f"/catalogue/notices/{work}/assistant").status_code == 403


def test_assistant_steps_save_through_the_classic_logic(client_as, settings):
    work = make_notice(settings, "Brouillon de titre")
    browser = client_as("librarian")
    first = browser.get(f"/catalogue/notices/{work}/assistant", headers=HX)
    assert first.status_code == 200 and "Assistant de saisie" in first.text and "Étape" in first.text
    assert 'aria-current="step"' in first.text
    saved = browser.post(
        f"/catalogue/notices/{work}/assistant/identification",
        headers=HX,
        data={
            "version": _version(settings, work),
            "titre": "Titre corrigé",
            "type": _rows(settings, "SELECT document_type_id FROM works WHERE id = ?", work)[0][0],
            "public": "teen",
            "langue": "fre",
            "action": "enregistrer",
        },
    )
    assert saved.status_code == 200 and "Étape « Identification » enregistrée." in saved.text
    assert _rows(settings, "SELECT title, audience FROM works WHERE id = ?", work) == [("Titre corrigé", "teen")]
    assert 'data-step="people"' in saved.text  # l'étape suivante s'affiche
    journal = _rows(settings, "SELECT action FROM audit_log WHERE action = 'work.update'")
    assert journal  # même journal que les formulaires classiques


def test_assistant_interrupted_then_resumed(client_as, settings):
    work = make_notice(settings, "Interrompue")
    browser = client_as("librarian")
    put = browser.post(
        f"/catalogue/notices/{work}/assistant/description",
        headers=HX,
        data={"version": _version(settings, work), "resume": "Un résumé pas encore relu.", "action": "brouillon"},
    )
    assert put.status_code == 200 and "Saisie mise de côté" in put.text
    assert _rows(settings, "SELECT summary FROM works WHERE id = ?", work) == [(None,)]  # rien d'appliqué
    # Réouverture : l'assistant reprend à l'étape mise de côté, avec la saisie
    again = browser.get(f"/catalogue/notices/{work}/assistant", headers=HX).text
    assert 'data-step="description"' in again and "Un résumé pas encore relu." in again and "Saisie reprise" in again
    # Une autre personne ne voit pas ce brouillon
    other = client_as("librarian").get(f"/catalogue/notices/{work}/assistant?etape=description", headers=HX).text
    assert "Un résumé pas encore relu." not in other
    done = browser.post(
        f"/catalogue/notices/{work}/assistant/description",
        headers=HX,
        data={"version": _version(settings, work), "resume": "Un résumé relu.", "action": "enregistrer"},
    )
    assert done.status_code == 200
    assert _rows(settings, "SELECT summary FROM works WHERE id = ?", work) == [("Un résumé relu.",)]
    assert _rows(settings, "SELECT COUNT(*) FROM catalogue_drafts") == [(0,)]


def test_assistant_refuses_a_stale_version_without_losing_the_input(client_as, settings):
    work = make_notice(settings, "Concurrence")
    browser = client_as("librarian")
    stale = browser.post(
        f"/catalogue/notices/{work}/assistant/description",
        headers=HX,
        data={"version": "0", "resume": "Ma saisie", "action": "enregistrer"},
    )
    assert stale.status_code == 409 and "Ma saisie" in stale.text


def test_assistant_full_page_works_without_htmx(client_as, settings):
    work = make_notice(settings)
    page = client_as("librarian").get(f"/catalogue/notices/{work}/assistant?etape=identifiers")
    assert page.status_code == 200 and "<html" in page.text and "Ajouter l’identifiant" in page.text


def test_catalogue_cards_show_copies_and_state(client_as, settings, database):
    work = make_notice(settings, "Avec exemplaires")
    edition = _edition(settings, work)
    ids = service.add_copies(database, edition, 3, "", None)
    connection = sqlite3.connect(settings.database_path)
    connection.execute("UPDATE copies SET status = 'available'")
    connection.commit()
    connection.close()
    browser = client_as("librarian")
    grid = browser.get("/catalogue").text
    assert "3 exemplaires physiques" in grid and f"/catalogue/notices/{work}/exemplaires/apercu" in grid
    listing = browser.get("/catalogue?vue=list").text
    assert "3 exemplaires physiques" in listing
    preview = browser.get(f"/catalogue/notices/{work}/exemplaires/apercu", headers=HX)
    assert preview.status_code == 200
    codes = _rows(settings, "SELECT barcode FROM copies ORDER BY id")
    assert all(code in preview.text for (code,) in codes) and "Contrôle d’état manquant" in preview.text
    assert len(ids) == 3


def test_series_page_has_two_distinct_indicators_and_filter(client_as, settings):
    for n in (1, 2):
        make_notice(settings, f"Tome {n}", series="Deux Anneaux", volume=str(n))
    series_id = _rows(settings, "SELECT id FROM series WHERE title = 'Deux Anneaux'")[0][0]
    browser = client_as("librarian")
    page = browser.get(f"/catalogue/series/{series_id}").text
    assert "Présence physique de la série : 100" in page
    assert re.search(r"Informations bibliographiques complétées : \d+ % en moyenne sur 2 notices", page)
    assert "Compléter la prochaine fiche" in page and "notices prises en compte" in page
    listing = browser.get("/catalogue/series?filtre=metadonnees").text
    assert "Deux Anneaux" in listing
    assert "Métadonnées incomplètes" in browser.get("/catalogue").text


def test_isbn_filter_leaves_periodicals_out(client_as, settings):
    make_notice(settings, "Un livre sans ISBN")
    make_notice(settings, "Un magazine", document_type="magazine")
    page = client_as("librarian").get("/catalogue?meta=sans-isbn").text
    assert "Un livre sans ISBN" in page and "Un magazine" not in page


def test_care_decision_is_explicit_and_shown(client_as, settings, database):
    work = make_notice(settings, "À nettoyer")
    (copy_id,) = service.add_copies(database, _edition(settings, work), 1, "", None)
    librarian = client_as("librarian")
    page = librarian.get(f"/exemplaires/{copy_id}/etat").text
    assert "Contrôle d’état manquant" in page and "Enregistrer la décision" in page
    done = librarian.post(
        f"/exemplaires/{copy_id}/etat/entretien",
        data={"decision": "to_clean", "note": "traces"},
        follow_redirects=False,
    )
    assert done.status_code == 303
    page = librarian.get(f"/exemplaires/{copy_id}/etat").text
    assert "« traces »" in page and "À nettoyer" in page
    assert (
        client_as("viewer").post(f"/exemplaires/{copy_id}/etat/entretien", data={"decision": "to_clean"}).status_code
        == 403
    )
    assert librarian.post(f"/exemplaires/{copy_id}/etat/entretien", data={"decision": "devine"}).status_code == 400


def test_admin_sets_the_profile_of_a_document_type(client_as, settings):
    work = make_notice(settings, "Une revue savante", document_type="documentaire")
    type_id = _rows(settings, "SELECT id FROM document_types WHERE code = 'documentaire'")[0][0]
    admin = client_as("admin")
    page = admin.get("/admin/catalogue/types").text
    assert "Profil : ce qui s’applique à ces notices" in page
    done = admin.post(
        "/admin/catalogue/types",
        data={"action": "profil", "element": type_id, "profil": "periodical"},
        follow_redirects=False,
    )
    assert done.status_code == 303
    assert _rows(settings, "SELECT profile FROM document_types WHERE id = ?", type_id) == [("periodical",)]
    overview = admin.get(f"/catalogue/notices/{work}").text
    assert "ISSN" in overview and "ISBN — à renseigner" not in overview
    refused = admin.post("/admin/catalogue/types", data={"action": "profil", "element": type_id, "profil": "x"})
    assert refused.status_code == 400
