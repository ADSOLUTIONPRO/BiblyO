# SPDX-License-Identifier: EUPL-1.2
"""Harmonisation (lot L12-G) : les cartes du catalogue portent le pictogramme de leur type et la classe illustrée de
leur première catégorie, sans répéter le type ; la liste des contributeurs montre leurs avatars. Données inventées."""

from __future__ import annotations

from ..factories import make_notice


def test_catalogue_cards_show_type_picto_and_class(client_as, settings):
    make_notice(settings, "Le Phare", document_type="livre", categories="Aventure")
    make_notice(settings, "Le Messager", document_type="manga", categories="Manga")
    html = client_as("viewer").get("/catalogue").text
    assert "#doc-livre" in html and "#doc-manga" in html
    assert 'class="cl-tag is-sm hue-teal"' in html  # Aventure
    assert html.count(">Manga</span>") == 1  # la catégorie qui répète le type n'est pas redite


def test_contributors_list_shows_avatars(client_as, settings):
    make_notice(settings, "Le Phare", authors=("Lou Marée",))
    html = client_as("viewer").get("/catalogue/contributeurs").text
    assert '<span class="bk-ava hue-' in html and ">LM</span>" in html
