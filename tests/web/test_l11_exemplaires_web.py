# SPDX-License-Identifier: EUPL-1.2
"""« Tous les exemplaires » à l'écran (lot L11) : grille et tableau, filtres et pastilles, statistiques, droits, retour
vers les filtres depuis une fiche. Données inventées."""

from __future__ import annotations

import re
import sqlite3
from urllib.parse import quote

import pytest

from biblyo.core.db import Database
from biblyo.modules.catalogue import service as catalogue
from biblyo.modules.condition import care
from biblyo.modules.condition import service as condition
from biblyo.modules.condition.service import Actor, FindingInput

from ..factories import make_notice

ALL = Actor(None, frozenset({"*"}))
HX = {"HX-Request": "true"}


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


@pytest.fixture
def fonds(settings):
    database = Database(settings.database_path)
    try:
        work = make_notice(settings, "Les Hirondelles", series="Oiseaux", volume="1", isbn="978-2-07-040850-4")
        edition = _rows(settings, "SELECT id FROM editions WHERE work_id = ?", work)[0][0]
        first, second = catalogue.add_copies(database, edition, 2, "", None)
        lone_work = make_notice(settings, "Le Phare")
        lone_edition = _rows(settings, "SELECT id FROM editions WHERE work_id = ?", lone_work)[0][0]
        (lone,) = catalogue.add_copies(database, lone_edition, 1, "", None)
        _sql(settings, "UPDATE copies SET status = 'available'")
        report = condition.open_draft(database, first, "initial", ALL)
        condition.add_finding(database, report, FindingInput("cover.scratch", "front_cover", "top", "", "minor"), ALL)
        condition.validate(database, report, ALL)
        care.record_decision(database, second, "to_clean", "", ALL)
    finally:
        database.dispose()
    return {"work": work, "first": first, "second": second, "lone": lone, "lone_work": lone_work}


def _without_condition_view(settings):
    _sql(settings, "DELETE FROM role_permissions WHERE permission = 'condition.view'")
    _sql(settings, "DELETE FROM role_permissions WHERE permission LIKE 'condition.%'")


def test_grid_shows_one_card_per_copy_and_two_measures(client_as, fonds):
    page = client_as("librarian").get("/catalogue/exemplaires")
    assert page.status_code == 200
    html = page.text
    assert html.count('class="ccard"') == 3  # deux exemplaires du même livre : deux cartes
    assert "Fiche" in html and "Carnet" in html and "Jamais contrôlé" in html
    assert "Couverture des contrôles" in html and "Tout le fonds" in html
    assert f'href="/exemplaires/{fonds["first"]}?retour=' in html


def test_list_view_sortable_headers_and_hidden_columns(client_as, fonds):
    page = client_as("librarian").get("/catalogue/exemplaires?view=list&tri=carnet&masquer=couverture")
    assert page.status_code == 200
    assert 'aria-sort="ascending"' in page.text
    assert "td-cv" not in page.text  # colonne masquée
    assert "Colonnes" in page.text


def test_filters_chips_and_counts_are_updated(client_as, fonds):
    browser = client_as("librarian")
    page = browser.get("/catalogue/exemplaires?carnet=jamais&carnet=brouillon", headers=HX)
    assert page.status_code == 200
    assert page.headers["HX-Push-Url"].startswith("/catalogue/exemplaires?carnet=jamais")
    assert page.text.count('class="ccard"') == 2  # le Phare et le second exemplaire, jamais constatés
    assert "Carnet : Jamais contrôlé" in page.text and "Tout effacer" in page.text
    # retirer une seule valeur
    chip = re.search(r'href="(/catalogue/exemplaires\?carnet=brouillon)"', page.text)
    assert chip is not None
    assert "Sélection filtrée" in page.text


def test_quick_filters_toggle(client_as, fonds):
    page = client_as("librarian").get("/catalogue/exemplaires")
    assert 'href="/catalogue/exemplaires?entretien=to_clean"' in page.text
    active = client_as("librarian").get("/catalogue/exemplaires?entretien=to_clean")
    assert active.text.count('class="ccard"') == 1
    assert re.search(r'<a class="chip" aria-current="true" href="/catalogue/exemplaires">À nettoyer</a>', active.text)


def test_without_condition_view_no_carnet_data_leaks(client_as, settings, fonds):
    _without_condition_view(settings)
    browser = client_as("viewer")
    page = browser.get("/catalogue/exemplaires?carnet=jamais&tri=carnet&entretien=to_clean")
    assert page.status_code == 200
    html = page.text
    assert html.count('class="ccard"') == 3  # filtres du carnet ignorés : rien ne se devine
    for secret in ("Jamais contrôlé", "À nettoyer", "Couverture des contrôles", "Carnet :", "/etat"):
        assert secret not in html, secret
    assert 'name="carnet"' not in html


def test_volunteer_sees_carnet_and_can_complete_it_but_no_assistant(client_as, fonds):
    page = client_as("volunteer").get("/catalogue/exemplaires")
    assert "Compléter le carnet" in page.text
    assert "/assistant" not in page.text  # pas de droit de modifier les notices


def test_complete_carnet_opens_the_entry_screen(client_as, fonds):
    browser = client_as("volunteer")
    response = browser.post(f"/exemplaires/{fonds['lone']}/etat/constat", data={"type": "initial"})
    assert response.status_code == 303 and response.headers["location"].startswith("/etat/constats/")


def test_return_link_back_to_filters(client_as, fonds):
    browser = client_as("librarian")
    back = quote("/catalogue/exemplaires?carnet=jamais&view=list", safe="")
    page = browser.get(f"/exemplaires/{fonds['lone']}?retour={back}")
    assert page.status_code == 200
    assert 'href="/catalogue/exemplaires?carnet=jamais&amp;view=list"' in page.text
    hostile = browser.get(f"/exemplaires/{fonds['lone']}?retour={quote('https://exemple.invalid/', safe='')}")
    assert "exemple.invalid" not in hostile.text


def test_saved_filters_are_personal_and_page_scoped(client_as, fonds):
    browser = client_as("librarian")
    saved = browser.post(
        "/catalogue/exemplaires/recherches", data={"nom": "Ma sélection L11", "criteres": "carnet=jamais&view=list"}
    )
    assert saved.status_code == 303
    page = browser.get("/catalogue/exemplaires")
    assert "Ma sélection L11" in page.text and 'href="/catalogue/exemplaires?carnet=jamais&amp;view=list"' in page.text
    assert "Ma sélection L11" not in browser.get("/catalogue").text  # la page des notices garde les siennes
    assert "Ma sélection L11" not in client_as("librarian").get("/catalogue/exemplaires").text  # propre au compte


def test_work_scope_from_a_catalogue_card(client_as, fonds):
    page = client_as("librarian").get(f"/catalogue/exemplaires?oeuvre={fonds['work']}")
    assert page.text.count('class="ccard"') == 2
    assert "Exemplaires de « Les Hirondelles »" in page.text


def test_navigation_entry(client_as, fonds):
    page = client_as("viewer").get("/catalogue")
    assert 'href="/catalogue/exemplaires"' in page.text


# --- Catalogue des notices (L11-D et L11-F) -------------------------------------------------------------------------
def test_cards_show_notice_and_carnet_measures_without_a_whole_work_100(client_as, fonds):
    html = client_as("librarian").get("/catalogue?q=Hirondelles").text
    assert "Fiche" in html and "Carnets <b>1/2</b>" in html  # un exemplaire sur deux contrôlé, jamais « 100 % »
    assert "1 non contrôlé" in html and "1 à nettoyer" in html
    assert f'href="/catalogue/exemplaires?oeuvre={fonds["work"]}"' in html


def test_cards_without_condition_view_show_no_carnet(client_as, settings, fonds):
    _without_condition_view(settings)
    html = client_as("viewer").get("/catalogue?q=Hirondelles").text
    assert "Fiche" in html and "Carnets" not in html and "à nettoyer" not in html and "non contrôlé" not in html


def test_catalogue_facets_apply_per_copy_from_the_screen(client_as, settings, fonds):
    browser = client_as("librarian")
    both = browser.get("/catalogue?dispo=available&entretien=to_clean").text
    assert "Les Hirondelles" in both and "Le Phare" not in both
    assert "Disponibilité : Disponible" in both and "Entretien : À nettoyer" in both  # pastilles
    never = browser.get("/catalogue?carnet=jamais").text
    assert "Le Phare" in never and "Les Hirondelles" in never  # le second exemplaire n'a jamais été constaté


def test_catalogue_facets_survive_pagination_and_saving(client_as, settings, fonds):
    browser = client_as("librarian")
    page = browser.get("/catalogue?carnet=jamais&carnet=brouillon&view=list")
    assert 'name="criteres" value="view=list&amp;carnet=jamais&amp;carnet=brouillon"' in page.text
    saved = browser.post(
        "/catalogue/recherches", data={"nom": "Carnets à faire", "criteres": "carnet=jamais&carnet=brouillon"}
    )
    assert saved.status_code == 303 and "carnet=jamais" in saved.headers["location"]
    listing = browser.get("/catalogue").text
    assert 'href="/catalogue?carnet=jamais&amp;carnet=brouillon"' in listing


def test_catalogue_ignores_carnet_facets_without_the_right(client_as, settings, fonds):
    _without_condition_view(settings)
    html = client_as("viewer").get("/catalogue?carnet=jamais").text
    assert "Les Hirondelles" in html and "Le Phare" in html  # filtre ignoré, rien ne se devine
    assert "Carnet : Jamais" not in html
