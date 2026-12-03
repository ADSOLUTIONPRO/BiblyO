# SPDX-License-Identifier: EUPL-1.2
"""Couvertures des séries (lot L11-A) : bande de miniatures dans la liste, grille de couvertures dans le détail, sans
image extérieure ; manquants confirmés et numéros à vérifier distingués ; visuel de remplacement ; plusieurs éditions ;
longues séries limitées. Données inventées."""

from __future__ import annotations

import io
import re
import sqlite3

import pytest
from PIL import Image

from biblyo.core.db import Database
from biblyo.modules.catalogue import service

from ..factories import make_notice


def _png(color) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (200, 300), color).save(buffer, "PNG")
    return buffer.getvalue()


def _edition(settings, work, primary=True):
    connection = sqlite3.connect(settings.database_path)
    try:
        return connection.execute(
            "SELECT id FROM editions WHERE work_id = ? AND is_primary = ?", (work, 1 if primary else 0)
        ).fetchone()[0]
    finally:
        connection.close()


def _series_id(settings, title):
    connection = sqlite3.connect(settings.database_path)
    try:
        return connection.execute("SELECT id FROM series WHERE title = ?", (title,)).fetchone()[0]
    finally:
        connection.close()


@pytest.fixture
def saga(settings):
    """Tomes 1 (couverture, 3 exemplaires), 2 (sans couverture), 4 (deux éditions avec couverture) ; 3 à vérifier ;
    5 manquant confirmé."""
    database = Database(settings.database_path)
    try:
        one = make_notice(settings, "Marée haute", series="Saga des marées", volume="1")
        service.set_cover(database, _edition(settings, one), _png((180, 40, 40)), settings.media_dir, None)
        service.add_copies(database, _edition(settings, one), 3, "", None)
        make_notice(settings, "Marée basse", series="Saga des marées", volume="2")
        four = make_notice(settings, "Grande marée", series="Saga des marées", volume="4")
        service.set_cover(database, _edition(settings, four), _png((40, 40, 180)), settings.media_dir, None)
        service.add_edition(database, four, service.EditionInput(publisher="Poche"), None)
        service.set_cover(
            database, _edition(settings, four, primary=False), _png((40, 180, 40)), settings.media_dir, None
        )
    finally:
        database.dispose()
    return _series_id(settings, "Saga des marées")


def test_list_shows_a_cover_band_with_states(client_as, settings, saga):
    browser = client_as("admin")
    browser.post(f"/catalogue/series/{saga}/tomes-confirmes", data={"premier": "5"})
    html = client_as("viewer").get("/catalogue/series").text
    band = html[html.index('class="sc-strip"') : html.index("</ol>", html.index('class="sc-strip"'))]
    assert band.count('class="sc-t sc-present"') == 3
    assert band.count('class="sc-t sc-missing"') == 1  # 5 : manquant confirmé
    assert band.count('class="sc-t sc-unverified"') == 1  # 3 : à vérifier
    assert re.search(r'src="/medias/[0-9a-f]{64}-m\.webp"', band)  # miniature adaptée, jamais la grande image
    assert 'loading="lazy"' in band and "http" not in band  # rien d'extérieur
    assert "×3" in band and "2 éd." in band
    assert 'data-apercu="/medias/' in band  # aperçu agrandi
    assert "Tome 3 : à vérifier" in band and "Tome 5 : manquant confirmé" in band
    assert "tome gap" in html  # la frise existante reste


def test_a_long_series_shows_its_first_tiles_and_a_link(client_as, settings):
    for number in range(1, 26):
        make_notice(settings, f"Épisode {number}", series="Feuilleton", volume=str(number))
    html = client_as("viewer").get("/catalogue/series?q=feuilleton").text
    band = html[html.index('class="sc-strip"') : html.index("</ol>", html.index('class="sc-strip"'))]
    assert band.count('class="sc-t sc-present"') == 18
    assert "+7" in band and "?vue=couvertures" in band


def test_detail_cover_grid_is_the_default_with_management(client_as, settings, saga):
    browser = client_as("admin")
    browser.post(f"/catalogue/series/{saga}/tomes-confirmes", data={"premier": "5", "note": "Éditeur"})
    html = browser.get(f"/catalogue/series/{saga}").text
    assert 'class="sc-grid"' in html and 'aria-current="true"' in html
    assert html.count('class="sc-card sc-present"') == 3
    assert "Tome manquant confirmé" in html and "Éditeur" in html
    assert "/tomes-confirmes/retirer" in html and 'name="premier" value="3"' in html  # gérer depuis les couvertures
    assert 'alt="Autre édition"' in html  # tome 4 : la couverture de l'autre édition


def test_detail_list_and_strip_views(client_as, settings, saga):
    browser = client_as("viewer")
    listed = browser.get(f"/catalogue/series/{saga}?vue=liste").text
    assert "<table" in listed and 'class="sc-grid"' not in listed
    strip = browser.get(f"/catalogue/series/{saga}?vue=frise").text
    assert "tl-lg" in strip and "<table" not in strip
    unknown = browser.get(f"/catalogue/series/{saga}?vue=autre").text
    assert 'class="sc-grid"' in unknown


def test_volunteer_sees_covers_without_management(client_as, settings, saga):
    html = client_as("volunteer").get(f"/catalogue/series/{saga}").text
    assert 'class="sc-grid"' in html and "/tomes-confirmes" not in html


def test_miniature_is_served_and_cached(client_as, settings, saga):
    html = client_as("viewer").get("/catalogue/series").text
    mini = re.search(r'src="(/medias/[0-9a-f]{64}-m\.webp)"', html).group(1)
    response = client_as("viewer").get(mini)
    assert response.status_code == 200 and response.headers["content-type"] == "image/webp"
    assert "immutable" in response.headers["cache-control"]
    with Image.open(io.BytesIO(response.content)) as image:
        assert max(image.size) <= 200
