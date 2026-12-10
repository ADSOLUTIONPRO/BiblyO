# SPDX-License-Identifier: EUPL-1.2
"""Tableau de bord d'un livre (lots L12-D et L12-E) : cartes d'information, exemplaires avec leur vrai code-barres,
« Contrôler l'état » toujours visible et son retour, ajout et modification rapides, mouvements, série, droits.
Données inventées."""

from __future__ import annotations

import re
import sqlite3
from urllib.parse import quote

import pytest

from biblyo.core.back import safe_return
from biblyo.core.db import Database
from biblyo.modules.catalogue import service as catalogue
from biblyo.modules.circulation import rules
from biblyo.modules.circulation import service as circulation
from biblyo.modules.circulation.service import LendItem, LendRequest
from biblyo.modules.condition import care
from biblyo.modules.condition import service as condition
from biblyo.modules.condition.service import Actor, FindingInput
from biblyo.modules.holdings import service as holdings
from biblyo.modules.holdings.service import LocationInput
from biblyo.modules.labels.render import barcode_svg
from biblyo.modules.patrons import service as patrons
from biblyo.modules.patrons.service import PersonInput, Registration

from ..factories import make_notice

ALL = Actor(None, frozenset({"*"}))
HX = {"HX-Request": "true"}
HOLDER = ("Hortense", "Valmont")
ISBN = "978-2-07-040850-4"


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


def _edition(settings, work):
    return _rows(settings, "SELECT id FROM editions WHERE work_id = ?", work)[0][0]


def _code(settings, copy_id):
    return _rows(settings, "SELECT barcode FROM copies WHERE id = ?", copy_id)[0][0]


@pytest.fixture
def database(settings):
    instance = Database(settings.database_path)
    yield instance
    instance.dispose()


@pytest.fixture
def book(settings, database):
    """Un tome illustré : année, ISBN, éditeur, public, catégorie ; un exemplaire constaté, rangé sur une étagère."""
    work = make_notice(
        settings, "Les Hirondelles", authors=("Lou Marée",), series="Oiseaux", volume="1", isbn=ISBN,
        publisher="Éditions du Belvédère", year="2019", audience="children", categories="Aventure",
        summary="Une hirondelle cherche le printemps.",
    )  # fmt: skip
    (copy,) = catalogue.add_copies(database, _edition(settings, work), 1, "", None)
    room = holdings.create_location(database, "room", None, LocationInput("Salle"), None)
    furniture = holdings.create_location(database, "furniture", room, LocationInput("Meuble"), None)
    shelf = holdings.create_location(database, "shelf", furniture, LocationInput("Étagère 1"), None)
    holdings.shelve(database, [copy], shelf, user_id=None)
    report = condition.open_draft(database, copy, "initial", ALL)
    condition.add_finding(database, report, FindingInput("cover.scratch", "front_cover", "top", "", "minor"), ALL)
    condition.validate(database, report, ALL)
    care.record_decision(database, copy, "to_clean", "", ALL)
    return {"work": work, "copy": copy, "shelf": shelf}


# --- Cartes d'information (C2) ---------------------------------------------------------------------------------------
def test_board_shows_the_key_facts_with_their_pictograms(client_as, book):
    html = client_as("librarian").get(f"/catalogue/notices/{book['work']}").text
    for key in ("annee", "isbn", "public", "editeur"):
        assert f'id="info-{key}"' in html, key
    # Lot L12-I : la classification n'a plus de carte en double, son bloc à badges la porte avec ses liens.
    assert 'id="info-classification"' not in html and 'id="bloc-classification"' in html
    assert "2019" in html and "9782070408504" in html and "Éditions du Belvédère" in html
    assert "illustrations/pictos.svg" in html  # pictogrammes locaux, jamais une ressource externe
    assert "#public-enfants" in html  # le public réel, jamais une tranche d'âge inventée
    assert 'href="/catalogue?cat=Aventure"' in html


def test_classification_badges_and_keywords_really_filter_the_catalogue(client_as, settings, book):
    """Le lien d'un badge ou d'un mot-clé doit mener au catalogue filtré, pas au catalogue entier."""
    tagged = make_notice(settings, "Le Phare tagué", categories="Aventure", genres="Conte", keywords="phare")
    make_notice(settings, "Un autre livre", categories="Poésie")
    browser = client_as("librarian")
    html = browser.get(f"/catalogue/notices/{tagged}").text
    for link in ("/catalogue?cat=Aventure", "/catalogue?genre=Conte", "/catalogue?mot=phare"):
        assert f'href="{link}"' in html, link
        found = browser.get(link).text
        assert "Le Phare tagué" in found and "Un autre livre" not in found, link
    # Lot L12-I : le catalogue filtré montre le badge du classement, avec de quoi retirer le filtre.
    found = browser.get("/catalogue?cat=Aventure").text
    # Lot L12-J : le badge peint « Aventure » (son texte est le libellé), le libellé reste lu.
    assert 'class="cat-cl is-painted"' in found and "illustrations/pack/badges/aventure.webp" in found
    assert '<b class="sr">Aventure</b>' in found and "Retirer ce filtre" in found
    assert 'class="cat-cl' not in browser.get("/catalogue").text


def test_a_painted_badge_for_its_label_or_a_validated_equivalent(client_as, settings):
    """Lot L12-J : un badge peint quand son texte est le libellé (il en tient lieu) ou son équivalent validé
    (« Conte » pour « Contes » : le vrai libellé reste écrit) ; sinon le dessin SVG."""
    work = make_notice(settings, "Le Phare peint", categories="Contes, Roman, Jeunesse", genres="Aventure")
    html = client_as("librarian").get(f"/catalogue/notices/{work}").text
    block = html[html.index('id="bloc-classification"') : html.index('id="titre-resume"')]
    assert "illustrations/pack/badges/roman.webp" in block and "illustrations/pack/badges/aventure.webp" in block
    assert "illustrations/pack/badges/conte.webp" in block and "illustrations/pack/badges/bd.webp" in block
    assert '<span class="bdg-l sr">Roman</span>' in block  # le texte peint tient lieu de libellé visible
    assert '<span class="bdg-l">Contes</span>' in block  # « Conte » peint : le vrai libellé reste écrit
    assert '<span class="bdg-l">Bande dessinée</span>' in block  # type : « BD » peint
    assert "#badge-jeunesse" in block  # pas de badge peint : le dessin SVG
    assert 'href="/catalogue?cat=Contes"' in block  # filtres inchangés


def test_the_board_reads_in_one_order_copies_first(client_as, book):
    """Lot L12-J : exemplaires, informations, complétude, classification, résumé, série, historique ; le même
    ordre pour la lecture, le clavier et le téléphone."""
    html = client_as("librarian").get(f"/catalogue/notices/{book['work']}").text
    marks = ['id="exemplaires-livre"', 'id="infos"', 'id="bloc-qualite"', 'id="bloc-classification"',
             'id="bloc-resume"', 'id="mouvements-livre"']  # fmt: skip
    positions = [html.index(mark) for mark in marks]
    assert positions == sorted(positions)


def test_an_unknown_fact_hides_its_card(client_as, settings):
    sparse = make_notice(settings, "Presque rien")
    html = client_as("librarian").get(f"/catalogue/notices/{sparse}").text
    for key in ("annee", "isbn", "issn", "editeur", "classification", "public"):
        assert f'id="info-{key}"' not in html, key
    assert 'id="infos"' not in html  # rien de connu : aucune carte vide, aucun « Non renseigné »


def test_direct_edit_from_the_board_comes_back_to_its_card(client_as, settings, book):
    browser = client_as("librarian")
    version = _rows(settings, "SELECT version FROM works WHERE id = ?", book["work"])[0][0]
    answer = browser.post(
        f"/catalogue/notices/{book['work']}/champ",
        data={"champ": "annee", "valeur": "2021", "version": version, "retour": "apercu"},
    )
    assert answer.status_code == 303
    assert answer.headers["location"] == f"/catalogue/notices/{book['work']}#info-annee"
    assert _rows(settings, "SELECT publication_year FROM editions WHERE work_id = ?", book["work"])[0][0] == 2021


def test_the_audience_of_a_book_without_series_is_edited_directly(client_as, settings):
    work = make_notice(settings, "Seul au monde", audience="adult")
    browser = client_as("librarian")
    html = browser.get(f"/catalogue/notices/{work}").text
    assert 'name="champ" value="public"' in html
    version = _rows(settings, "SELECT version FROM works WHERE id = ?", work)[0][0]
    answer = browser.post(
        f"/catalogue/notices/{work}/champ",
        data={"champ": "public", "valeur": "teen", "version": version, "retour": "apercu"},
    )
    assert answer.status_code == 303 and answer.headers["location"].endswith("#info-public")
    assert _rows(settings, "SELECT audience FROM works WHERE id = ?", work)[0][0] == "teen"


def test_a_viewer_reads_the_board_without_edit_controls(client_as, book):
    html = client_as("viewer").get(f"/catalogue/notices/{book['work']}").text
    assert 'id="infos"' in html and "/champ" not in html and 'data-open-dialog="modif-ex-' not in html
    assert 'id="ajout-rapide"' not in html


# --- Exemplaires : le vrai code, l'état, « Contrôler l'état » (E1, F1) -----------------------------------------------
def test_the_copy_card_draws_the_real_copy_code_never_the_isbn(client_as, settings, book):
    code = _code(settings, book["copy"])
    assert re.fullmatch(r"EX-\d{6}", code)
    html = client_as("volunteer").get(f"/catalogue/notices/{book['work']}").text
    assert 'class="xc is-single m-' in html
    assert str(barcode_svg(code)) in html  # le Code 128 de l'identifiant exact de l'exemplaire
    assert str(barcode_svg("9782070408504")) not in html


def test_check_state_is_always_visible_and_brings_back_to_the_book(client_as, settings, book):
    work, copy = book["work"], book["copy"]
    browser = client_as("volunteer")
    html = browser.get(f"/catalogue/notices/{work}").text
    back = quote(f"/catalogue/notices/{work}#ex-{copy}", safe="/")
    link = f'href="/exemplaires/{copy}/etat?retour={back}"'
    assert link in html
    menus = re.findall(r'<div class="menu".*?</div>', html, re.S)
    assert all(link not in menu for menu in menus)  # jamais caché dans le menu « ⋯ »
    carnet = browser.get(f"/exemplaires/{copy}/etat?retour={back}").text
    assert "Retour à la fiche du livre" in carnet
    assert f'href="/catalogue/notices/{work}#ex-{copy}"' in carnet


def test_the_board_shows_physical_state_and_carnet_to_those_who_may_see_them(client_as, book):
    html = client_as("volunteer").get(f"/catalogue/notices/{book['work']}").text
    assert "État physique" in html and "Dernier contrôle" in html and "Constat initial" in html
    assert "Entretien — à nettoyer" in html


def test_without_condition_view_nothing_of_the_carnet_leaks(client_as, settings, book):
    _sql(settings, "DELETE FROM role_permissions WHERE permission LIKE 'condition.%'")
    html = client_as("viewer").get(f"/catalogue/notices/{book['work']}").text
    for secret in ("État physique", "Dernier contrôle", "Contrôler l’état", "Constat initial", "Entretien —", "/etat"):
        assert secret not in html, secret


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("/catalogue/notices/12", "/catalogue/notices/12"),
        ("/catalogue/notices/12#ex-41", "/catalogue/notices/12#ex-41"),
        ("/catalogue/notices/12?onglet=exemplaires", "/catalogue/notices/12?onglet=exemplaires"),
        ("/catalogue/exemplaires?carnet=jamais", "/catalogue/exemplaires?carnet=jamais"),
        ("//exemple.org/catalogue/notices/12", ""),
        ("https://exemple.org/", ""),
        ("/catalogue/notices/12/../../admin", ""),
        ("/catalogue/notices/abc", ""),
        ("/catalogue/notices/12#<script>", ""),
    ],
)
def test_only_local_lists_and_book_pages_are_followed_back(value, expected):
    assert safe_return(value) == expected


# --- Disposition des exemplaires (E2) --------------------------------------------------------------------------------
@pytest.mark.parametrize(("count", "layout"), [(2, 'class="xc-grid is-cards"'), (5, 'class="tbl xc-tbl"')])
def test_copies_switch_from_cards_to_a_table(client_as, settings, database, count, layout):
    work = make_notice(settings, f"Le Livre aux {count} exemplaires")
    catalogue.add_copies(database, _edition(settings, work), count, "", None)
    html = client_as("volunteer").get(f"/catalogue/notices/{work}").text
    assert layout in html
    assert html.count(">Contrôler l’état<") == count


def test_many_copies_are_paginated(client_as, settings, database):
    work = make_notice(settings, "Le Grand Fonds")
    catalogue.add_copies(database, _edition(settings, work), 14, "", None)
    browser = client_as("volunteer")
    first = browser.get(f"/catalogue/notices/{work}").text
    second = browser.get(f"/catalogue/notices/{work}?pex=2").text
    assert "Page 1 sur 2" in first and "Page 2 sur 2" in second
    shown = set(re.findall(r'<tr id="ex-(\d+)"', first)) | set(re.findall(r'<tr id="ex-(\d+)"', second))
    assert len(shown) == 14
    assert "Entrée au fonds · 14 exemplaires" in first  # un même fait, regroupé


# --- Ajout rapide, sans changer de page (E4) -------------------------------------------------------------------------
def test_quick_add_answers_with_the_copies_block(client_as, settings, book):
    work = book["work"]
    browser = client_as("volunteer")
    answer = browser.post(
        f"/catalogue/notices/{work}/exemplaires",
        data={"edition_id": _edition(settings, work), "quantite": "2", "retour": "apercu", "note": "Don"},
        headers=HX,
    )
    assert answer.status_code == 200
    html = answer.text
    assert 'id="exemplaires-livre"' in html and 'id="entete-dispo"' in html and 'id="mouvements-livre"' in html
    codes = [code for (code,) in _rows(settings, "SELECT barcode FROM copies ORDER BY id DESC LIMIT 2")]
    assert "2 exemplaires ajoutés" in html and all(code in html for code in codes)


def test_quick_add_can_shelve_at_once(client_as, settings, book):
    work = book["work"]
    answer = client_as("volunteer").post(
        f"/catalogue/notices/{work}/exemplaires",
        data={
            "edition_id": _edition(settings, work),
            "quantite": "1",
            "retour": "apercu",
            "emplacement": book["shelf"],
        },
    )
    assert answer.status_code == 303 and answer.headers["location"] == f"/catalogue/notices/{work}#exemplaires-livre"
    (row,) = _rows(settings, "SELECT location_id, status FROM copies ORDER BY id DESC LIMIT 1")
    assert row == (book["shelf"], "available")


def test_quick_add_errors_stay_in_the_block(client_as, settings, book):
    work = book["work"]
    answer = client_as("volunteer").post(
        f"/catalogue/notices/{work}/exemplaires",
        data={"edition_id": _edition(settings, work), "quantite": "0", "retour": "apercu"},
        headers=HX,
    )
    assert answer.status_code == 200
    assert 'aria-invalid="true"' in answer.text and "entre 1 et 50" in answer.text
    assert '<details class="bd-add" id="ajout-rapide" open>' in answer.text


def test_quick_add_is_refused_to_a_viewer(client_as, settings, book):
    work = book["work"]
    answer = client_as("viewer").post(
        f"/catalogue/notices/{work}/exemplaires",
        data={"edition_id": _edition(settings, work), "quantite": "1", "retour": "apercu"},
        headers=HX,
    )
    assert answer.status_code == 403


# --- Modification rapide (E3) ----------------------------------------------------------------------------------------
def test_quick_edit_changes_only_the_fields_it_shows(client_as, settings, book):
    copy, work = book["copy"], book["work"]
    browser = client_as("volunteer")
    full = {"code_barres": _code(settings, copy), "inventaire": "INV-7", "cote": "R HIR", "prix": "12,5"}
    version = _rows(settings, "SELECT version FROM copies WHERE id = ?", copy)[0][0]
    assert browser.post(f"/exemplaires/{copy}", data={**full, "version": version}).status_code == 303
    version = _rows(settings, "SELECT version FROM copies WHERE id = ?", copy)[0][0]
    answer = browser.post(
        f"/exemplaires/{copy}",
        data={
            "partiel": "1", "sur_place_affiche": "1", "sur_place": "1", "cote": "R HIR 2", "notes": "Coin corné",
            "version": version, "retour": f"/catalogue/notices/{work}#ex-{copy}",
        },
    )  # fmt: skip
    assert answer.status_code == 303 and answer.headers["location"] == f"/catalogue/notices/{work}#ex-{copy}"
    row = _rows(settings, "SELECT call_number, notes, is_loanable, price_cents, inventory_number, barcode FROM copies "
                          "WHERE id = ?", copy)[0]  # fmt: skip
    assert row[:5] == ("R HIR 2", "Coin corné", 0, 1250, "INV-7")
    assert re.fullmatch(r"EX-\d{6}", row[5])  # le code de l'exemplaire n'a pas bougé


def test_quick_edit_of_an_outdated_copy_is_refused(client_as, settings, book):
    copy = book["copy"]
    browser = client_as("volunteer")
    version = _rows(settings, "SELECT version FROM copies WHERE id = ?", copy)[0][0]
    data = {"partiel": "1", "cote": "R HIR 3", "version": version}
    assert browser.post(f"/exemplaires/{copy}", data=data).status_code == 303
    assert browser.post(f"/exemplaires/{copy}", data={**data, "cote": "R HIR 4"}).status_code == 409


def test_quick_edit_never_follows_a_foreign_return_address(client_as, settings, book):
    copy = book["copy"]
    version = _rows(settings, "SELECT version FROM copies WHERE id = ?", copy)[0][0]
    answer = client_as("volunteer").post(
        f"/exemplaires/{copy}", data={"partiel": "1", "notes": "x", "version": version, "retour": "https://exemple.org"}
    )
    assert answer.status_code == 303 and answer.headers["location"] == f"/exemplaires/{copy}"


# --- Derniers mouvements (F4) et série (C6) --------------------------------------------------------------------------
def _lent(database, book):
    person = PersonInput(first_name=HOLDER[0], last_name=HOLDER[1], category="adult", email="hv@example.org")
    patron = patrons.register(database, Registration(person=person, homonyms_confirmed=True), None)
    request = LendRequest(patron, (LendItem(book["copy"]),), rules.MODE_SELF)
    circulation.lend(database, request, circulation.Actor(None, frozenset({rules.LEND, rules.RENEW})))


def test_movements_name_the_borrower_only_with_the_loan_history_right(client_as, database, book):
    _lent(database, book)
    work = book["work"]

    def moves(role):
        html = client_as(role).get(f"/catalogue/notices/{work}").text
        return html.split('id="mouvements-livre"')[1].split("</section>")[0]

    librarian = moves("librarian")  # circulation.history
    assert "Sorti en prêt" in librarian and "Rangé" in librarian and "Entrée au fonds" in librarian
    assert "Valmont" in librarian
    volunteer = moves("volunteer")  # prête, mais sans l'historique : les dates, jamais le nom
    assert "Sorti en prêt" in volunteer and HOLDER[1] not in volunteer
    assert "Sorti en prêt" not in moves("viewer")


def test_the_full_history_lists_every_fact_with_the_same_rights(client_as, database, book):
    _lent(database, book)
    work = book["work"]
    assert f'href="/catalogue/notices/{work}/historique"' in client_as("viewer").get(f"/catalogue/notices/{work}").text
    full = client_as("librarian").get(f"/catalogue/notices/{work}/historique")
    assert full.status_code == 200
    for fact in ("Entrée au fonds", "Rangé", "Sorti en prêt", "Constat initial", "Entretien —", "Valmont"):
        assert fact in full.text, fact
    volunteer = client_as("volunteer").get(f"/catalogue/notices/{work}/historique").text
    assert "Sorti en prêt" in volunteer and "Valmont" not in volunteer
    assert "Les emprunteurs ne sont nommés qu’avec le droit" in volunteer
    viewer = client_as("viewer").get(f"/catalogue/notices/{work}/historique").text
    assert "Sorti en prêt" not in viewer and "Valmont" not in viewer
    assert client_as("viewer").get("/catalogue/notices/9999/historique").status_code == 404


def test_missing_information_opens_the_enrichment_search(client_as, settings):
    work = make_notice(settings, "Presque rien")
    html = client_as("librarian").get(f"/catalogue/notices/{work}").text
    assert "Chercher les informations manquantes" in html
    # La recherche de l'assistant « Enrichir » : mêmes sources, comparaison, validation et provenance.
    assert f'action="/catalogue/notices/{work}/enrichir/assistant"' in html
    assert "Chercher les informations manquantes" not in client_as("volunteer").get(f"/catalogue/notices/{work}").text


def test_save_edition_then_add_a_copy_opens_the_quick_add_on_it(client_as, settings, book):
    work = book["work"]
    browser = client_as("librarian")
    form = browser.get(f"/catalogue/notices/{work}/editions/nouvelle").text
    assert "Enregistrer et ajouter un exemplaire" in form
    copies = _rows(settings, "SELECT COUNT(*) FROM copies")[0][0]
    answer = browser.post(
        f"/catalogue/notices/{work}/editions/nouvelle",
        data={"editeur": "Éditions de la Jetée", "annee": "2004", "langue": "fre", "suite": "exemplaire"},
    )
    assert answer.status_code == 303
    edition = _rows(settings, "SELECT MAX(id) FROM editions WHERE work_id = ?", work)[0][0]
    assert answer.headers["location"] == f"/catalogue/notices/{work}?ajout_edition={edition}#ajout-rapide"
    assert _rows(settings, "SELECT COUNT(*) FROM copies")[0][0] == copies  # aucun exemplaire sans confirmation
    page = browser.get(f"/catalogue/notices/{work}?ajout_edition={edition}").text
    assert '<details class="bd-add" id="ajout-rapide" open>' in page
    assert f'<option value="{edition}" selected>' in page


def test_a_refused_edition_keeps_what_was_typed(client_as, book):
    answer = client_as("librarian").post(
        f"/catalogue/notices/{book['work']}/editions/nouvelle",
        data={"editeur": "Éditions de la Jetée", "annee": "deux mille", "langue": "fre", "suite": "exemplaire"},
    )
    assert answer.status_code == 400 and "Éditions de la Jetée" in answer.text


def test_series_block_tells_owned_and_known_volumes(client_as, settings):
    first = make_notice(settings, "Tome un", series="Les Saisons", volume="1")
    make_notice(settings, "Tome trois", series="Les Saisons", volume="3")
    html = client_as("viewer").get(f"/catalogue/notices/{first}").text
    block = html.split('id="bloc-serie"')[1].split("</section>")[0]
    assert "2 possédés" in block and "sur 3 connus" in block and "1 à vérifier" in block
    assert "Ce livre : tome 1" in block


def test_the_universe_scene_is_decorative_and_comes_from_the_real_classification(client_as, book):
    html = client_as("viewer").get(f"/catalogue/notices/{book['work']}").text
    # Lot L12-J : l'en-tête porte un décor peint commun, décoratif ; l'univers du livre est dans le Résumé.
    assert re.search(r'<div class="bk-amb is-painted">\s*<img class="pk" src="/static/illustrations/pack/ambiances/'
                     r'paysage-livres.webp\?v=\w+" width="948" height="360" alt=""', html)
    resume = html[html.index('id="bloc-resume"') :]
    # « Aventure » : l'univers d'aventure, d'après la catégorie réelle, légendé pour ce qu'il montre
    assert "illustrations/pack/univers/aventure-mystere.webp" in resume
    assert "Ambiance : Aventure et mystère" in resume
    assert "aventure-mystere.webp" not in html[: html.index('id="bloc-resume"')]
