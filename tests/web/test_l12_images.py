# SPDX-License-Identifier: EUPL-1.2
"""Portraits, logos et illustrations de série (lot L12-F) : rattachement manuel avec nature, origine, crédit et
confirmation ; refus de ce qui n'est pas dit ; réemploi sur toutes les fiches associées ; repli sans image ; droits ;
fusion d'éditeurs ; complétude inchangée. Données et images inventées."""

from __future__ import annotations

import io
import sqlite3

import pytest
from PIL import Image

from biblyo.core.db import Database
from biblyo.modules.catalogue import taxonomy

from ..factories import make_notice


def _rows(settings, query, *params):
    connection = sqlite3.connect(settings.database_path)
    try:
        return connection.execute(query, params).fetchall()
    finally:
        connection.close()


def _png(color=(40, 110, 160), size=(300, 300)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def _send(browser, path, *, data=None, image=None):
    fields = {"nature": "dessin", "droits": "club", "confirmation": "1", **(data or {})}
    files = {"fichier": ("portrait.png", image if image is not None else _png(), "image/png")}
    return browser.post(path, data=fields, files=files)


def _agent(settings, name):
    return _rows(settings, "SELECT id FROM agents WHERE display_name = ?", name)[0][0]


@pytest.fixture
def shelf(settings):
    first = make_notice(settings, "Le Phare", authors=("Lou Marée",), publisher="Éditions du Port", series="Les Îles",
                        volume="1")  # fmt: skip
    second = make_notice(settings, "La Marée", authors=("Lou Marée",), publisher="Éditions du Port", series="Les Îles",
                         volume="2")  # fmt: skip
    return {"first": first, "second": second, "agent": _agent(settings, "Lou Marée")}


def test_a_portrait_is_attached_with_its_provenance_and_shown_on_every_book(client_as, settings, shelf):
    browser = client_as("librarian")
    agent = shelf["agent"]
    answer = _send(
        browser, f"/catalogue/contributeurs/{agent}/image",
        data={"nature": "photo", "droits": "licence_libre", "credit": "Atelier Brume", "licence": "CC BY 4.0",
              "source": "https://commons.wikimedia.org/wiki/File:Essai.jpg"},
    )  # fmt: skip
    assert answer.status_code == 303 and answer.headers["location"] == f"/catalogue/contributeurs/{agent}#image"
    (row,) = _rows(settings, "SELECT nature, rights, credit, license, source_url FROM entity_images")
    assert row == ("photo", "licence_libre", "Atelier Brume", "CC BY 4.0",
                   "https://commons.wikimedia.org/wiki/File:Essai.jpg")  # fmt: skip
    page = browser.get(f"/catalogue/contributeurs/{agent}").text
    assert "Photographie : Atelier Brume · licence CC BY 4.0 · sous licence libre" in page
    (sha,) = _rows(settings, "SELECT m.sha256 FROM entity_images i JOIN media_files m ON m.id = i.media_id")[0]
    for work in (shelf["first"], shelf["second"]):  # un seul fichier, sur chaque livre de la personne
        assert f'src="/medias/{sha}-m.webp"' in browser.get(f"/catalogue/notices/{work}").text


def test_without_portrait_the_initials_stand_in(client_as, shelf):
    html = client_as("viewer").get(f"/catalogue/notices/{shelf['first']}").text
    assert '<span class="bk-ava hue-' in html and ">LM</span>" in html
    assert "bk-ava is-img" not in html


@pytest.mark.parametrize(
    ("data", "field"),
    [
        ({"confirmation": ""}, "Confirmez que le Club peut utiliser cette image."),
        ({"droits": "trouvee"}, "Indiquez l’origine de l’image."),
        ({"droits": "licence_libre", "credit": "x", "licence": ""}, "Indiquez la licence"),
        ({"droits": "ayant_droit", "credit": ""}, "Indiquez qui a réalisé ou autorisé cette image."),
        ({"nature": "logo"}, "Dites ce qu’est cette image."),  # un portrait n'est pas un logo
        ({"source": "javascript:alert(1)"}, "L’adresse d’origine commence par https://."),
    ],
)
def test_what_is_not_said_is_refused_and_nothing_is_written(client_as, settings, shelf, data, field):
    answer = _send(client_as("librarian"), f"/catalogue/contributeurs/{shelf['agent']}/image", data=data)
    assert answer.status_code == 400 and field in answer.text
    assert '<details class="im-add" open>' in answer.text  # le formulaire reste ouvert, la saisie aussi
    assert _rows(settings, "SELECT COUNT(*) FROM entity_images") == [(0,)]


def test_a_file_that_is_not_an_image_is_refused(client_as, settings, shelf):
    answer = _send(client_as("librarian"), f"/catalogue/contributeurs/{shelf['agent']}/image", image=b"<html></html>")
    assert answer.status_code == 400
    assert _rows(settings, "SELECT COUNT(*) FROM entity_images") == [(0,)]


def test_only_catalogue_editors_attach_or_remove(client_as, shelf):
    path = f"/catalogue/contributeurs/{shelf['agent']}/image"
    assert _send(client_as("volunteer"), path).status_code == 403
    assert client_as("viewer").post(path + "/retirer").status_code == 403
    assert "im-add" not in client_as("volunteer").get(f"/catalogue/contributeurs/{shelf['agent']}").text


def test_replace_then_remove_keeps_the_file(client_as, settings, shelf):
    browser = client_as("librarian")
    path = f"/catalogue/contributeurs/{shelf['agent']}/image"
    _send(browser, path)
    _send(browser, path, image=_png((200, 60, 60)))
    assert _rows(settings, "SELECT COUNT(*) FROM entity_images") == [(1,)]
    assert _rows(settings, "SELECT COUNT(*) FROM media_files") == [(2,)]
    answer = browser.post(path + "/retirer")
    assert answer.status_code == 303
    assert _rows(settings, "SELECT COUNT(*) FROM entity_images") == [(0,)]
    assert _rows(settings, "SELECT COUNT(*) FROM media_files") == [(2,)]
    actions = [action for (action,) in _rows(settings, "SELECT action FROM audit_log WHERE action LIKE 'image.%'")]
    assert actions == ["image.attach", "image.attach", "image.remove"]


def test_a_publisher_logo_is_shown_on_its_page_and_on_each_book(client_as, settings, shelf):
    publisher = _rows(settings, "SELECT id FROM publishers WHERE name = 'Éditions du Port'")[0][0]
    browser = client_as("librarian")
    page = browser.get(f"/catalogue/editeurs/{publisher}").text
    assert "Éditions du Port" in page and "Le Phare" in page and "La Marée" in page
    answer = _send(browser, f"/catalogue/editeurs/{publisher}/image", data={"nature": "logo"})
    assert answer.status_code == 303
    board = browser.get(f"/catalogue/notices/{shelf['second']}").text
    assert 'class="bd-logo"' in board and f'href="/catalogue/editeurs/{publisher}"' in board


def test_a_series_illustration_heads_the_series_and_each_volume(client_as, settings, shelf):
    series = _rows(settings, "SELECT id FROM series WHERE title = 'Les Îles'")[0][0]
    browser = client_as("librarian")
    answer = _send(browser, f"/catalogue/series/{series}/image", data={"nature": "dessin"})
    assert answer.status_code == 303 and answer.headers["location"] == f"/catalogue/series/{series}#image"
    assert "series-band is-image" in browser.get(f"/catalogue/series/{series}").text
    assert 'class="bd-series-ill"' in browser.get(f"/catalogue/notices/{shelf['first']}").text


def test_unknown_targets_are_not_found(client_as, shelf):
    assert _send(client_as("librarian"), f"/catalogue/notices/{shelf['first']}/image").status_code == 404
    assert _send(client_as("librarian"), "/catalogue/contributeurs/9999/image").status_code == 404


def test_images_never_change_completeness(client_as, settings, shelf):
    before = _rows(settings, "SELECT id, completeness FROM works ORDER BY id")
    browser = client_as("librarian")
    _send(browser, f"/catalogue/contributeurs/{shelf['agent']}/image")
    series = _rows(settings, "SELECT id FROM series")[0][0]
    _send(browser, f"/catalogue/series/{series}/image")
    assert _rows(settings, "SELECT id, completeness FROM works ORDER BY id") == before


def test_merging_publishers_keeps_the_logo(client_as, settings, shelf):
    make_notice(settings, "Autre", publisher="Éditions du Port (doublon)")
    source = _rows(settings, "SELECT id FROM publishers WHERE name = 'Éditions du Port (doublon)'")[0][0]
    target = _rows(settings, "SELECT id FROM publishers WHERE name = 'Éditions du Port'")[0][0]
    _send(client_as("librarian"), f"/catalogue/editeurs/{source}/image", data={"nature": "logo"})
    database = Database(settings.database_path)
    try:
        taxonomy.merge(database, taxonomy.KINDS["editeurs"], source, target, None)
    finally:
        database.dispose()
    assert _rows(settings, "SELECT publisher_id FROM entity_images") == [(target,)]
