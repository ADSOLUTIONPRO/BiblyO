# SPDX-License-Identifier: EUPL-1.2
"""Fiche compacte et navigation de tome en tome (complément L11-N), par les écrans. Données inventées.

Barre « Tome précédent · Série · Tome suivant » ; « Enregistrer et suivant / précédent », « Terminer la série » ;
une erreur ou une modification concurrente ne change pas de tome ; saisie mise de côté (brouillon de l'assistant) ;
public hérité affiché, exception discrète ; formulaires BD, magazine, livre ancien ; mode « Compléter une série » ;
parcours d'une sélection et d'un filtre ; saisie directe ; rien d'autre ne bouge (autres tomes, exemplaires, codes,
carnets)."""

from __future__ import annotations

import re
import sqlite3
from urllib.parse import parse_qs, urlparse

import pytest

from biblyo.core.db import Database
from biblyo.modules.catalogue import heritage
from biblyo.modules.catalogue import service as catalogue

from ..factories import make_notice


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


def _form(html: str, form_id: str = "fiche") -> dict[str, list[str]]:
    """Les champs d'un formulaire, comme le navigateur les enverrait (valeurs actuelles, options choisies)."""
    start = html.index(f'id="{form_id}"')
    body = html[start : html.index("</form>", start)]
    fields: dict[str, list[str]] = {}
    for tag in re.findall(r"<input[^>]*>", body):
        name = re.search(r'name="([^"]+)"', tag)
        kind = re.search(r'type="([^"]+)"', tag)
        if not name or (kind and kind.group(1) in ("checkbox", "radio") and "checked" not in tag):
            continue
        value = re.search(r'value="([^"]*)"', tag)
        fields.setdefault(name.group(1), []).append(_unescape(value.group(1)) if value else "")
    for name, inner in re.findall(r'<select[^>]*name="([^"]+)"[^>]*>(.*?)</select>', body, re.S):
        chosen = re.search(r'<option value="([^"]*)" selected', inner) or re.search(r'<option value="([^"]*)"', inner)
        fields.setdefault(name, []).append(_unescape(chosen.group(1)) if chosen else "")
    for name, inner in re.findall(r'<textarea[^>]*name="([^"]+)"[^>]*>(.*?)</textarea>', body, re.S):
        fields.setdefault(name, []).append(_unescape(inner))
    return fields


def _unescape(text: str) -> str:
    return (
        text.replace("&#39;", "'")
        .replace("&quot;", '"')
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&amp;", "&")
    )


def _post(browser, url, fields, **changes):
    data = {**fields}
    for key, value in changes.items():
        data[key] = value if isinstance(value, list) else [value]
    return browser.post(url, data=data)


@pytest.fixture
def twenty(settings):
    return [make_notice(settings, f"Essai {n}", series="Les Essais", volume=str(n)) for n in range(1, 21)]


def _series(settings, title="Les Essais"):
    return _rows(settings, "SELECT id FROM series WHERE title = ?", title)[0][0]


def test_volume_bar_on_the_notice(client_as, twenty):
    browser = client_as("viewer")
    first = browser.get(f"/catalogue/notices/{twenty[0]}").text
    assert 'class="tome-nav"' in first and "Début de la série" in first and 'aria-disabled="true"' in first
    assert f'href="/catalogue/notices/{twenty[1]}"' in first and "1 sur 20" in first
    last = browser.get(f"/catalogue/notices/{twenty[19]}").text
    assert "Fin de la série" in last and "20 sur 20" in last
    middle = browser.get(f"/catalogue/notices/{twenty[9]}").text
    assert 'href="/catalogue/series/' in middle and "#tome-10" in middle  # retour au tome consulté
    assert 'aria-label="Navigation entre les tomes de la série"' in middle
    assert 'value="50"' in middle  # progression : 10 sur 20


def test_first_to_last_by_the_next_links(client_as, twenty):
    browser = client_as("viewer")
    seen, url = [], f"/catalogue/notices/{twenty[0]}"
    while url:
        html = browser.get(url).text
        seen.append(int(re.search(r"/catalogue/notices/(\d+)", url).group(1)))
        found = re.search(r'href="([^"]+)" data-tome-nav="next"', html)
        url = found.group(1) if found else ""
    assert seen == twenty


def test_choice_for_two_notices_of_one_volume(client_as, settings):
    five = make_notice(settings, "Cinq", series="Doubles", volume="5")
    a = make_notice(settings, "Six A", series="Doubles", volume="6")
    b = make_notice(settings, "Six B", series="Doubles", volume="6")
    browser = client_as("librarian")
    html = browser.get(f"/catalogue/notices/{five}/modifier").text
    assert 'class="tn-choice"' in html and "Plusieurs notices portent ce numéro" in html
    buttons = re.findall(r'name="aller" value="(\d+)"[^>]*>.*?Enregistrer et ouvrir « ([^»]+) »', html)
    assert {int(value) for value, _title in buttons} == {a, b}  # un choix explicite, jamais un passage silencieux
    sixth = browser.get(f"/catalogue/notices/{b}").text
    assert "Même numéro :" in sixth and f'/catalogue/notices/{a}"' in sixth


def test_several_editions_unnumbered_and_secondary_series(client_as, settings):
    database = Database(settings.database_path)
    one = make_notice(settings, "Premier", series="Mixte", volume="1")
    catalogue.add_edition(database, one, catalogue.EditionInput(publisher="Poche"), None)
    loose = make_notice(settings, "Hors numéro", series="Mixte")
    other = make_notice(settings, "Ailleurs 1", series="Ailleurs", volume="1")
    _sql(
        settings,
        "INSERT INTO work_series (work_id, series_id, volume_number, is_primary) VALUES (?, ?, 2, 0)",
        one,
        _series(settings, "Ailleurs"),
    )
    database.dispose()
    browser = client_as("librarian")
    html = browser.get(f"/catalogue/notices/{one}").text
    assert "1 sur 2" in html and "Changer de série" in html  # deux éditions : un seul tome
    fiche = browser.get(f"/catalogue/notices/{one}/modifier").text
    assert fiche.count('class="chip" href="/catalogue/notices/') == 2  # choisir l'édition à modifier
    tail = browser.get(f"/catalogue/notices/{loose}").text
    assert "Sans numéro" in tail and "Fin de la série" in tail
    elsewhere = browser.get(f"/catalogue/notices/{one}?serie={_series(settings, 'Ailleurs')}").text
    assert f'href="/catalogue/notices/{other}?serie=' in elsewhere and "2 sur 2" in elsewhere


def test_save_and_next_keeps_the_zone_and_touches_only_this_volume(client_as, settings, twenty):
    browser = client_as("librarian")
    database = Database(settings.database_path)
    edition = _rows(settings, "SELECT id FROM editions WHERE work_id = ?", twenty[5])[0][0]
    catalogue.add_copies(database, edition, 2, "", None)
    database.dispose()
    before_copies = _rows(settings, "SELECT * FROM copies ORDER BY id")
    others = _rows(settings, "SELECT id, version, title FROM works WHERE id != ? ORDER BY id", twenty[4])
    html = browser.get(f"/catalogue/notices/{twenty[4]}/modifier?zone=publication").text
    response = _post(
        browser,
        f"/catalogue/notices/{twenty[4]}/modifier",
        _form(html),
        annee="1987",
        editeur="Éditions du Test",
        aller=str(twenty[5]),
        zone="publication",
    )
    assert response.status_code == 303
    target = urlparse(response.headers["location"])
    assert target.path == f"/catalogue/notices/{twenty[5]}/modifier"
    assert parse_qs(target.query)["zone"] == ["publication"]  # la même rubrique, au tome suivant
    assert response.cookies.get("biblyo_flash") == "fiche_saved" or "fiche_saved" in response.headers.get(
        "set-cookie", ""
    )
    assert _rows(settings, "SELECT e.publication_year FROM editions e WHERE e.work_id = ?", twenty[4]) == [(1987,)]
    assert _rows(settings, "SELECT id, version, title FROM works WHERE id != ? ORDER BY id", twenty[4]) == others
    assert _rows(settings, "SELECT * FROM copies ORDER BY id") == before_copies
    # La complétude est recalculée tout de suite (année et éditeur renseignés)
    assert (
        _rows(settings, "SELECT completeness FROM works WHERE id = ?", twenty[4])[0][0]
        > _rows(settings, "SELECT completeness FROM works WHERE id = ?", twenty[3])[0][0]
    )


def test_an_error_or_a_conflict_never_changes_volume(client_as, settings, twenty):
    browser = client_as("librarian")
    html = browser.get(f"/catalogue/notices/{twenty[4]}/modifier").text
    fields = _form(html)
    response = _post(
        browser,
        f"/catalogue/notices/{twenty[4]}/modifier",
        fields,
        annee="vers 1980",
        titre="Titre changé",
        aller=str(twenty[5]),
    )
    assert response.status_code == 400
    assert 'id="erreurs"' in response.text and "Essai 5" in response.text  # même tome, saisie gardée
    assert 'value="Titre changé"' in response.text
    assert _rows(settings, "SELECT title FROM works WHERE id = ?", twenty[4]) == [("Essai 5",)]  # rien d'écrit
    _sql(settings, "UPDATE works SET version = version + 1 WHERE id = ?", twenty[4])
    conflict = _post(browser, f"/catalogue/notices/{twenty[4]}/modifier", fields, titre="Autre", aller=str(twenty[5]))
    assert conflict.status_code == 409 and "modifiée par une autre personne" in conflict.text
    assert _rows(settings, "SELECT title FROM works WHERE id = ?", twenty[4]) == [("Essai 5",)]


def test_previous_and_finish_the_series(client_as, settings, twenty):
    browser = client_as("librarian")
    first = browser.get(f"/catalogue/notices/{twenty[0]}/modifier").text
    assert "data-save-prev" not in first  # pas de précédent au premier tome
    html = browser.get(f"/catalogue/notices/{twenty[19]}/modifier").text
    assert "Terminer la série" in html and 'value="fin"' in html
    done = _post(browser, f"/catalogue/notices/{twenty[19]}/modifier", _form(html), aller="fin")
    assert done.status_code == 303 and done.headers["location"].startswith(
        f"/catalogue/series/{_series(settings)}#tome-20"
    )
    back = _post(
        browser,
        f"/catalogue/notices/{twenty[10]}/modifier",
        _form(browser.get(f"/catalogue/notices/{twenty[10]}/modifier").text),
        aller=str(twenty[9]),
    )
    assert urlparse(back.headers["location"]).path == f"/catalogue/notices/{twenty[9]}/modifier"


def test_unsaved_input_can_be_set_aside_and_resumed(client_as, settings, twenty):
    browser = client_as("librarian")
    html = browser.get(f"/catalogue/notices/{twenty[2]}/modifier").text
    assert 'id="garde-saisie"' in html and "Mettre de côté et continuer" in html
    response = _post(
        browser,
        f"/catalogue/notices/{twenty[2]}/modifier",
        _form(html),
        titre="Brouillon de titre",
        action="brouillon",
        apres=f"/catalogue/notices/{twenty[3]}/modifier",
    )
    assert response.status_code == 303 and response.headers["location"] == f"/catalogue/notices/{twenty[3]}/modifier"
    assert _rows(settings, "SELECT title FROM works WHERE id = ?", twenty[2]) == [("Essai 3",)]  # rien d'appliqué
    again = browser.get(f"/catalogue/notices/{twenty[2]}/modifier").text
    assert "Saisie mise de côté reprise" in again and 'value="Brouillon de titre"' in again
    # Une adresse extérieure n'est jamais suivie
    hostile = _post(
        browser,
        f"/catalogue/notices/{twenty[2]}/modifier",
        _form(again),
        action="brouillon",
        apres="//ailleurs.example/",
    )
    assert hostile.headers["location"].startswith(f"/catalogue/notices/{twenty[2]}/modifier")
    browser.post(f"/catalogue/notices/{twenty[2]}/modifier/brouillon/abandonner", data={})
    assert "Saisie mise de côté reprise" not in browser.get(f"/catalogue/notices/{twenty[2]}/modifier").text


def test_inherited_audience_and_individual_exception(client_as, settings, twenty):
    database = Database(settings.database_path)
    series_id = _series(settings)
    info = heritage.SeriesInfo("Les Essais", "ongoing", audience="children", categories=("Jeunesse",))
    with database.session() as session:
        plan = heritage.plan_series(session, series_id, info)
    heritage.apply_series(database, series_id, info, expected=plan.fingerprint, user_id=None)
    database.dispose()
    browser = client_as("librarian")
    html = browser.get(f"/catalogue/notices/{twenty[1]}/modifier").text
    assert "Hérité de la série" in html and "Définir une exception" in html
    assert "Héritées de la série :" in html and "Jeunesse" in html
    # Enregistrer sans toucher : l'héritage reste
    _post(browser, f"/catalogue/notices/{twenty[1]}/modifier", _form(html), aller="")
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", twenty[1]) == [
        ("children", 1)
    ]
    # Une exception par la fiche compacte
    html = browser.get(f"/catalogue/notices/{twenty[1]}/modifier").text
    _post(browser, f"/catalogue/notices/{twenty[1]}/modifier", _form(html), public="adult", aller="")
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", twenty[1]) == [("adult", 0)]
    page = browser.get(f"/catalogue/notices/{twenty[1]}?onglet=notice").text
    assert "propre à ce tome" in page and "Reprendre le public de la série" in page
    version = _rows(settings, "SELECT version FROM works WHERE id = ?", twenty[1])[0][0]
    browser.post(f"/catalogue/notices/{twenty[1]}/public", data={"mode": "serie", "version": str(version)})
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", twenty[1]) == [
        ("children", 1)
    ]
    other = browser.get(f"/catalogue/notices/{twenty[2]}?onglet=notice").text
    assert "hérité de la série" in other and "Définir un public différent pour ce tome" in other


def test_forms_follow_the_document_type(client_as, settings):
    comic = make_notice(settings, "Une BD", series="BD", volume="1")
    magazine = make_notice(
        settings, "Numéro de printemps", document_type="magazine", series="Revue du Club", volume="12"
    )
    rare = make_notice(settings, "Traité ancien", document_type="livre_ancien", isbn="9782070408504")
    browser = client_as("librarian")
    bd = browser.get(f"/catalogue/notices/{comic}/modifier").text
    assert "Bande dessinée" in bd and 'value="scenarist" selected' in bd and 'value="artist" selected' in bd
    essential = bd[bd.index('id="zone-essentiel"') : bd.index('id="zone-publication"')]
    assert (
        essential.index('id="champ-serie"')
        < essential.index('id="champ-tome"')
        < essential.index('id="champ-contributeurs"')
    )
    mag = browser.get(f"/catalogue/notices/{magazine}/modifier").text
    shown = mag[mag.index('id="zone-essentiel"') : mag.index('class="fz-more"', mag.index('id="zone-essentiel"'))]
    assert "Titre du périodique" in shown and "Numéro</label>" in shown and "Titre de ce numéro" in shown
    publication = mag[mag.index('id="zone-publication"') : mag.index('id="zone-contenu"')]
    assert "ISSN" in publication and "Ajouter ou corriger un identifiant" in publication
    assert publication.index('id="champ-isbn"') > publication.index('class="fz-more"')  # l'ISBN, rangé
    old = browser.get(f"/catalogue/notices/{rare}/modifier").text
    pub = old[old.index('id="zone-publication"') : old.index('id="zone-contenu"')]
    assert "Éditeur ou libraire" in pub and "Imprimeur" in pub and "Dates, même approximatives" in pub
    # Changer de type ne retire rien : l'ISBN reste dans « Plus de champs », envoyé tel quel
    fields = _form(old)
    assert fields["isbn"] == ["9782070408504"]
    book_type = _rows(settings, "SELECT id FROM document_types WHERE code = 'livre'")[0][0]
    _post(browser, f"/catalogue/notices/{rare}/modifier", fields, type=str(book_type), aller="")
    assert _rows(
        settings,
        "SELECT value FROM edition_identifiers ei JOIN editions e ON e.id = ei.edition_id"
        " WHERE e.work_id = ? AND scheme = 'isbn13'",
        rare,
    ) == [("9782070408504",)]


def test_complete_a_series_from_the_first_incomplete(client_as, settings, twenty):
    _sql(
        settings,
        "UPDATE works SET completeness = 100, completeness_missing = 0, completeness_review = 0 WHERE id IN (?, ?)",
        twenty[0],
        twenty[2],
    )
    browser = client_as("librarian")
    series_id = _series(settings)
    page = browser.get(f"/catalogue/series/{series_id}").text
    assert "Compléter les fiches de cette série" in page and "Modifier les informations de la série" in page
    start = browser.get(f"/catalogue/series/{series_id}/completer")
    assert start.status_code == 303
    url = start.headers["location"]
    assert url.startswith(f"/catalogue/notices/{twenty[1]}/modifier") and "mode=completer" in url
    html = browser.get(url).text
    assert "Compléter la série" in html and "Tome 2</b> / 20" in html and "Fiche complète à" in html
    assert html.count('class="run-chip rc-complete') == 2 and "Ignorer ce tome" in html
    assert "À compléter en priorité" in html
    skip = re.search(r'<a class="btn btn-g" href="([^"]+)" data-skip>', html).group(1)
    assert f"/catalogue/notices/{twenty[3]}/modifier" in skip  # le tome 3, complet, est sauté
    saved = _post(browser, f"/catalogue/notices/{twenty[1]}/modifier", _form(html), annee="2001", aller=str(twenty[3]))
    assert "mode=completer" in saved.headers["location"]
    chosen = browser.get(f"/catalogue/series/{series_id}/completer?depart={twenty[10]}")
    assert chosen.headers["location"].startswith(f"/catalogue/notices/{twenty[10]}/modifier")


def test_the_same_run_for_a_selection_and_a_filter(client_as, settings, twenty):
    browser = client_as("librarian")
    response = browser.post(
        "/catalogue/lot",
        data={
            "ids": [str(twenty[7]), str(twenty[2]), str(twenty[5])],
            "action": "completer",
            "source": "/catalogue?q=essai",
        },
    )
    assert response.status_code == 303
    run_url = response.headers["location"]
    opened = browser.get(run_url)
    assert opened.headers["location"].startswith(f"/catalogue/notices/{twenty[7]}/modifier?parcours=")
    html = browser.get(opened.headers["location"]).text
    assert "Compléter le parcours" in html and "1 sur 3" in html and "Retour à la liste" in html
    assert f'name="aller" value="{twenty[2]}"' in html  # « Enregistrer et suivant » : l'ordre de la sélection
    assert client_as("librarian").get(run_url).status_code == 404  # le parcours d'un autre compte n'existe pas
    everything = browser.post(
        "/catalogue/parcours", data={"tous": "1", "criteres": "q=essai+1", "source": "/catalogue"}
    )
    first = browser.get(everything.headers["location"]).headers["location"]
    page = browser.get(first).text
    assert re.search(r"1 sur (\d+)", page).group(1) == str(len([n for n in range(1, 21) if "1" in str(n)]))


def test_direct_field_edit_from_the_notice(client_as, settings, twenty):
    browser = client_as("librarian")
    page = browser.get(f"/catalogue/notices/{twenty[0]}?onglet=notice").text
    assert 'action="/catalogue/notices/' in page and 'name="champ" value="annee"' in page
    version = _rows(settings, "SELECT version FROM works WHERE id = ?", twenty[0])[0][0]
    edition = _rows(settings, "SELECT id, version FROM editions WHERE work_id = ?", twenty[0])[0]
    common = {"version": str(version), "version_edition": str(edition[1]), "edition_id": str(edition[0])}
    done = browser.post(f"/catalogue/notices/{twenty[0]}/champ", data={**common, "champ": "annee", "valeur": "1999"})
    assert done.status_code == 303 and done.headers["location"].endswith("#sec-publication")
    assert _rows(settings, "SELECT publication_year FROM editions WHERE work_id = ?", twenty[0]) == [(1999,)]
    assert _rows(settings, "SELECT title FROM works WHERE id = ?", twenty[0]) == [("Essai 1",)]
    version = _rows(settings, "SELECT version FROM works WHERE id = ?", twenty[0])[0][0]
    stale = browser.post(
        f"/catalogue/notices/{twenty[0]}/champ",
        data={**common, "version": str(version), "champ": "categories", "valeur": "Humour"},
    )
    assert stale.status_code == 409  # l'édition a changé depuis l'affichage : refusé, rien n'est écrasé
    edition = _rows(settings, "SELECT id, version FROM editions WHERE work_id = ?", twenty[0])[0]
    browser.post(
        f"/catalogue/notices/{twenty[0]}/champ",
        data={
            **common,
            "version": str(version),
            "version_edition": str(edition[1]),
            "champ": "categories",
            "choix": ["Aventure"],
            "valeur": "Humour",
        },
    )
    assert sorted(
        _rows(settings, "SELECT t.label FROM work_tags w JOIN tags t ON t.id = w.tag_id WHERE w.work_id = ?", twenty[0])
    ) == [("Aventure",), ("Humour",)]
    assert browser.post(f"/catalogue/notices/{twenty[0]}/champ", data={**common, "champ": "isbn"}).status_code == 404
    assert (
        client_as("viewer")
        .post(f"/catalogue/notices/{twenty[0]}/champ", data={**common, "champ": "annee", "valeur": "2000"})
        .status_code
        == 403
    )


def test_assistant_separates_steps_and_volumes(client_as, twenty):
    html = client_as("librarian").get(f"/catalogue/notices/{twenty[4]}/assistant").text
    assert 'aria-label="Tomes de la série : changer de tome"' in html and "Tome suivant" in html
    assert f'href="/catalogue/notices/{twenty[5]}/assistant"' in html
    assert "Étapes de l’assistant" in html


def test_volunteer_and_reader_rights(client_as, twenty):
    assert client_as("viewer").get(f"/catalogue/notices/{twenty[0]}/modifier").status_code == 403
    page = client_as("viewer").get(f"/catalogue/notices/{twenty[0]}?onglet=notice").text
    assert 'class="tome-nav"' in page and 'name="champ"' not in page  # naviguer oui, modifier non
