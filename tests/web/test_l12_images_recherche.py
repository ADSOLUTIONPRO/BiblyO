# SPDX-License-Identifier: EUPL-1.2
"""Recherche de portraits et de logos dans les sources libres (lot L12-F), sur des réponses **inventées** au format de
Wikidata et de Wikimedia Commons : désactivée par défaut ; candidats avec leurs conditions ; une image aux droits
inconnus ne s'importe jamais ; import seulement après confirmation, avec licence, auteur et source ; homonymes
écartés quand ce n'est pas une personne."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from biblyo.core.db import Database
from biblyo.core.settings_store import set_setting
from biblyo.modules.catalogue import images
from biblyo.modules.enrichment import portraits
from biblyo.modules.enrichment.connectors.transport import RecordedTransport

from ..factories import make_notice

FIXTURES = Path("tests/fixtures/sources/enregistrees")


def _rows(settings, query, *params):
    connection = sqlite3.connect(settings.database_path)
    try:
        return connection.execute(query, params).fetchall()
    finally:
        connection.close()


def _enable(settings, contact="club@example.org"):
    database = Database(settings.database_path)
    try:
        with database.session(write=True) as session:
            set_setting(session, images.SEARCH_SETTING, True)
            set_setting(session, images.CONTACT_SETTING, contact)
    finally:
        database.dispose()


@pytest.fixture
def subjects(app, settings):
    app.state.image_transport = RecordedTransport(FIXTURES)
    make_notice(settings, "Le Phare", authors=("Lou Marée",), publisher="Éditions du Port")
    return {
        "agent": _rows(settings, "SELECT id FROM agents WHERE display_name = 'Lou Marée'")[0][0],
        "publisher": _rows(settings, "SELECT id FROM publishers WHERE name = 'Éditions du Port'")[0][0],
    }


def _keys(html):
    return re.findall(r'name="cle" value="([0-9a-f]{32})"', html)


def test_the_search_is_off_by_default(client_as, subjects):
    browser = client_as("librarian")
    agent = subjects["agent"]
    assert "Chercher dans les sources libres" not in browser.get(f"/catalogue/contributeurs/{agent}").text
    assert browser.get(f"/catalogue/contributeurs/{agent}/image/recherche").status_code == 404


def test_without_contact_address_it_stays_off(client_as, settings, subjects):
    _enable(settings, contact="")
    assert (
        client_as("librarian").get(f"/catalogue/contributeurs/{subjects['agent']}/image/recherche").status_code == 404
    )


def test_candidates_show_their_conditions_and_only_free_ones_import(client_as, settings, subjects):
    _enable(settings)
    browser = client_as("librarian")
    agent = subjects["agent"]
    assert "Chercher dans les sources libres" in browser.get(f"/catalogue/contributeurs/{agent}").text
    page = browser.get(f"/catalogue/contributeurs/{agent}/image/recherche").text
    assert "Licence CC BY 4.0, auteur : Atelier d’essai" in page
    assert "Licence non reconnue : cette image ne peut pas être importée." in page
    assert "Voilier" not in page  # l'homonyme n'est pas une personne
    assert "Trouvé par le nom : vérifiez la description" in page
    assert len(_keys(page)) == 1  # un seul formulaire d'import : celui de l'image libre


def test_previews_are_reencoded_by_biblyo(client_as, settings, subjects):
    _enable(settings)
    browser = client_as("librarian")
    page = browser.get(f"/catalogue/contributeurs/{subjects['agent']}/image/recherche").text
    (key,) = _keys(page)
    preview = browser.get(f"/images/candidats/{key}")
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/webp"
    assert browser.get("/images/candidats/" + "0" * 32).status_code == 404


def test_import_needs_confirmation_then_keeps_licence_author_and_source(client_as, settings, subjects):
    _enable(settings)
    browser = client_as("librarian")
    agent = subjects["agent"]
    (key,) = _keys(browser.get(f"/catalogue/contributeurs/{agent}/image/recherche").text)
    path = f"/catalogue/contributeurs/{agent}/image/candidat"
    refused = browser.post(path, data={"cle": key, "nature": "dessin"})
    assert refused.status_code == 400 and _rows(settings, "SELECT COUNT(*) FROM entity_images") == [(0,)]
    answer = browser.post(path, data={"cle": key, "nature": "dessin", "confirmation": "1"})
    assert answer.status_code == 303 and answer.headers["location"] == f"/catalogue/contributeurs/{agent}#image"
    (row,) = _rows(settings, "SELECT agent_id, nature, rights, credit, license, source_url FROM entity_images")
    assert row[:5] == (agent, "dessin", "licence_libre", "Atelier d’essai", "CC BY 4.0")
    assert row[5].startswith("https://commons.wikimedia.org/wiki/File:Lou_Mar")
    page = browser.get(f"/catalogue/contributeurs/{agent}").text
    assert "Dessin ou illustration : Atelier d’essai · licence CC BY 4.0" in page


def test_an_unknown_or_expired_proposal_is_refused(client_as, settings, subjects):
    _enable(settings)
    browser = client_as("librarian")
    answer = browser.post(
        f"/catalogue/contributeurs/{subjects['agent']}/image/candidat",
        data={"cle": "f" * 32, "nature": "photo", "confirmation": "1"},
    )
    assert answer.status_code == 400 and "a expiré" in answer.text
    assert _rows(settings, "SELECT COUNT(*) FROM entity_images") == [(0,)]


def test_a_publisher_logo_says_it_is_a_trademark(client_as, settings, subjects):
    _enable(settings)
    browser = client_as("librarian")
    publisher = subjects["publisher"]
    page = browser.get(f"/catalogue/editeurs/{publisher}/image/recherche").text
    assert "Marque déposée : la licence de l’image ne donne aucun droit sur la marque" in page
    (key,) = _keys(page)
    answer = browser.post(
        f"/catalogue/editeurs/{publisher}/image/candidat", data={"cle": key, "nature": "logo", "confirmation": "1"}
    )
    assert answer.status_code == 303
    assert _rows(settings, "SELECT publisher_id, nature, rights FROM entity_images") == [
        (publisher, "logo", "domaine_public")
    ]


def test_only_those_who_may_search_and_edit(client_as, settings, subjects):
    _enable(settings)
    path = f"/catalogue/contributeurs/{subjects['agent']}/image/recherche"
    assert client_as("volunteer").get(path).status_code == 403
    assert client_as("viewer").post(path.replace("recherche", "candidat"), data={"cle": "x"}).status_code == 403


def test_the_bnf_identifier_finds_the_person_first():
    transport = RecordedTransport(FIXTURES)
    outcome = portraits.search(transport, "agent", "Nom sans importance", ark="ark:/12148/cb11907966z")
    assert outcome.by_identifier and any("haswbstatement%3AP268%3D11907966z" in url for url in transport.calls)
    assert [candidate.importable for candidate in outcome.candidates] == [True, False]


@pytest.mark.parametrize(
    ("code", "short", "artist", "expected"),
    [
        ("cc-by-sa-4.0", "CC BY-SA 4.0", "Atelier", "licence_libre"),
        ("cc-by-4.0", "CC BY 4.0", "", ""),  # attribution exigée, auteur inconnu : refusé
        ("pd", "Public domain", "", "domaine_public"),
        ("cc0", "CC0", "", "domaine_public"),
        ("cc-by-nc-4.0", "CC BY-NC 4.0", "Atelier", ""),  # usage non commercial seulement : non reconnu
        ("", "", "Atelier", ""),
        ("fair use", "Fair use", "Atelier", ""),
    ],
)
def test_only_recognised_licences_are_importable(code, short, artist, expected):
    candidate = portraits.ImageCandidate(
        item="Q1", label="", description="", file_title="File:x.png", page_url="", mime="image/png",
        thumb_url="https://upload.wikimedia.org/x.png", license=short, license_code=code, artist=artist, credit="",
        restrictions="", usage_terms="", target="agent",
    )  # fmt: skip
    assert candidate.rights == expected and candidate.importable == bool(expected)


# --- Défaut D1 (recette L12) : hôtes d'image exacts, états distincts -------------------------------------------------
@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://upload.wikimedia.org/wikipedia/commons/a/ab/x.png",
            "https://upload.wikimedia.org/wikipedia/commons/a/ab/x.png",
        ),
        (
            "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/x.png/960px-x.png?utm_source=commons",
            "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/x.png/960px-x.png",
        ),
        ("http://upload.wikimedia.org/x.png", ""),  # HTTPS seulement
        ("https://evil.thumb.wikimedia.org/x.png", ""),  # aucun sous-domaine générique
        ("https://wikimedia.org.evil.example/x.png", ""),
        ("https://upload.wikimedia.org:8443/x.png", ""),
        ("https://user:pw@upload.wikimedia.org/x.png", ""),
        ("https://commons.wikimedia.org/wiki/File:x.png", ""),  # une page, pas un fichier d'image
    ],
)
def test_only_exact_wikimedia_image_hosts_are_followed(url, expected):
    assert portraits.image_url(url) == expected


def _candidate(**changes):
    values = {
        "item": "Q1",
        "label": "",
        "description": "",
        "file_title": "File:x.png",
        "page_url": "",
        "mime": "image/png",
        "thumb_url": "https://thumb.wikimedia.org/x.png",
        "license": "Public domain",
        "license_code": "pd",
        "artist": "",
        "credit": "",
        "restrictions": "",
        "usage_terms": "",
        "target": "agent",
    }
    return portraits.ImageCandidate(**{**values, **changes})


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({}, "importable"),
        ({"license": "CC BY 4.0", "license_code": "cc-by-4.0"}, "droits_insuffisants"),
        ({"license": "CC BY-NC 4.0", "license_code": "cc-by-nc-4.0", "artist": "X"}, "licence_non_reconnue"),
        ({"thumb_url": ""}, "image_indisponible"),
        ({"restrictions": "trademarked", "target": "publisher"}, "importable"),  # la marque n'est pas la licence
    ],
)
def test_each_situation_has_its_own_status(changes, status):
    assert _candidate(**changes).status == status


def test_a_logo_served_by_the_new_thumbnail_host_is_importable(client_as, settings, subjects):
    _enable(settings)
    page = client_as("librarian").get(f"/catalogue/editeurs/{subjects['publisher']}/image/recherche").text
    assert len(_keys(page)) == 1 and "Domaine public" in page and "Marque déposée" in page


def test_a_download_error_is_not_presented_as_a_rights_refusal():
    class Panne:
        def get(self, url, **_options):
            raise OSError("délai dépassé")

    with pytest.raises(portraits.DownloadError, match="Erreur de téléchargement"):
        portraits.fetch_image(Panne(), _candidate())
