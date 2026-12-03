# SPDX-License-Identifier: EUPL-1.2
"""Dos illustrés des étagères (lot L11-B) : la couverture de l'édition de l'exemplaire, jamais une autre ; le visuel
d'origine sans couverture ; option « Couvertures illustrées / Dos classiques » gardée ; mode Rangement et
glisser-déposer intacts ; positions inchangées. Données inventées."""

from __future__ import annotations

import io
import re
import sqlite3
from types import SimpleNamespace

import pytest
from PIL import Image

from biblyo.core.db import Database
from biblyo.modules.catalogue import service as catalogue
from biblyo.modules.holdings import repository as repo
from biblyo.modules.holdings import service as holdings
from biblyo.modules.holdings.service import LocationInput

from ..factories import make_notice


def _png(color) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (200, 300), color).save(buffer, "PNG")
    return buffer.getvalue()


def _rows(settings, query, *params):
    connection = sqlite3.connect(settings.database_path)
    try:
        return connection.execute(query, params).fetchall()
    finally:
        connection.close()


@pytest.fixture
def shelf(settings):
    """Un meuble, un niveau ; trois exemplaires rangés : l'un de l'édition illustrée, l'autre d'une édition sans
    couverture du même livre, le troisième d'un livre sans couverture."""
    database = Database(settings.database_path)
    try:
        room = holdings.create_location(database, "room", None, LocationInput("Salle"), None)
        furniture = holdings.create_location(database, "furniture", room, LocationInput("Meuble"), None)
        level = holdings.create_location(database, "shelf", furniture, LocationInput("Étagère 1"), None)
        work = make_notice(settings, "Le Phare", series="Côtes", volume="1")
        primary = _rows(settings, "SELECT id FROM editions WHERE work_id = ?", work)[0][0]
        catalogue.add_edition(database, work, catalogue.EditionInput(publisher="Poche"), None)
        pocket = _rows(settings, "SELECT id FROM editions WHERE work_id = ? AND is_primary = 0", work)[0][0]
        catalogue.set_cover(database, pocket, _png((30, 90, 160)), settings.media_dir, None)
        (from_primary,) = catalogue.add_copies(database, primary, 1, "", None)
        (from_pocket,) = catalogue.add_copies(database, pocket, 1, "", None)
        other = make_notice(settings, "Sans image")
        other_edition = _rows(settings, "SELECT id FROM editions WHERE work_id = ?", other)[0][0]
        (plain,) = catalogue.add_copies(database, other_edition, 1, "", None)
        holdings.shelve(database, [from_pocket, from_primary, plain], level, user_id=None)
        sha = _rows(settings, "SELECT m.sha256 FROM editions e JOIN media_files m ON m.id = e.cover_media_id")[0][0]
    finally:
        database.dispose()
    return SimpleNamespace(
        furniture=furniture, level=level, pocket=from_pocket, primary=from_primary, plain=plain, sha=sha
    )


def _spine(html: str, copy_id: int) -> str:
    start = html.index(f'id="dos-{copy_id}"')
    return html[start : html.index("</li>", start)]


def test_the_cover_of_the_copy_own_edition_only(client_as, shelf):
    html = client_as("viewer").get(f"/emplacements/{shelf.furniture}").text
    illustrated = _spine(html, shelf.pocket)
    assert f'src="/medias/{shelf.sha}-m.webp"' in illustrated and "has-cv" in illustrated
    assert f'data-apercu="/medias/{shelf.sha}-v.webp"' in illustrated
    assert 'draggable="false"' in illustrated  # l'image ne détourne pas le glisser-déposer
    # même livre, autre édition sans couverture : le visuel d'origine, jamais la couverture d'une autre édition
    assert "spn-cv" not in _spine(html, shelf.primary) and "has-cv" not in _spine(html, shelf.primary)
    assert "spn-cv" not in _spine(html, shelf.plain)
    assert 'class="tx" aria-hidden="true">Le Phare' in illustrated  # le titre reste écrit
    assert "Couverture de l’édition" in html  # légende


def test_classic_spines_option_is_remembered(client_as, shelf):
    browser = client_as("viewer")
    response = browser.get(f"/emplacements/{shelf.furniture}?dos=classiques")
    assert "spn-cv" not in response.text
    assert "biblyo_dos=classiques" in response.headers.get("set-cookie", "")
    assert "spn-cv" not in browser.get(f"/emplacements/{shelf.furniture}").text  # gardé par le navigateur
    again = browser.get(f"/emplacements/{shelf.furniture}?dos=illustres")
    assert "spn-cv" in again.text
    assert re.search(r'href="/emplacements/\d+\?dos=classiques"', again.text)


def test_arrange_mode_keeps_drag_and_drop_and_positions(client_as, settings, shelf):
    browser = client_as("librarian")
    page = browser.get(f"/emplacements/{shelf.furniture}?mode=rangement")
    spine = _spine(page.text, shelf.pocket)
    assert 'draggable="true"' in spine and f'data-copy="{shelf.pocket}"' in spine
    assert "spn-cv" in spine and "data-apercu" not in spine  # aperçu désactivé en mode Rangement
    assert 'id="f-drag"' in page.text
    database = Database(settings.database_path)
    try:
        with database.session() as session:
            before = repo.shelf_order(session, shelf.level)
    finally:
        database.dispose()
    assert list(before) == [shelf.pocket, shelf.primary, shelf.plain]
    # Afficher les couvertures ne déplace rien
    browser.get(f"/emplacements/{shelf.furniture}?dos=illustres")
    database = Database(settings.database_path)
    try:
        with database.session() as session:
            assert repo.shelf_order(session, shelf.level) == before
    finally:
        database.dispose()


def test_list_view_is_unchanged(client_as, shelf):
    html = client_as("viewer").get(f"/emplacements/{shelf.furniture}?vue=liste").text
    assert "spn-cv" not in html and "Dos des livres" not in html
