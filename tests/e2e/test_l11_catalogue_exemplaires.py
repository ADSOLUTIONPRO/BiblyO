# SPDX-License-Identifier: EUPL-1.2
"""Lot L11 dans un navigateur : couvertures des séries (bande, aperçu agrandi au survol, au clavier et à l'appui long,
grille du détail), étagères illustrées (option dos classiques, Rangement et glisser-déposer intacts), page « Tous les
exemplaires » (grille, tableau, filtres avancés, statistiques des carnets, retour depuis une fiche), cartes du catalogue
enrichies. Ordinateur et téléphone, thème sombre, contrôles d'accessibilité axe. Données inventées, titres propres à ce
lot : le serveur des parcours est partagé."""

from __future__ import annotations

import io
import re
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw
from playwright.sync_api import Browser, expect

from biblyo.core.db import Database
from biblyo.modules.catalogue import service as catalogue
from biblyo.modules.condition import care
from biblyo.modules.condition import service as condition
from biblyo.modules.condition.service import Actor, FindingInput
from biblyo.modules.holdings import repository as places
from biblyo.modules.holdings import service as holdings
from biblyo.modules.holdings.service import LocationInput

from ..factories import make_notice
from .conftest import ENGINE, VOLUNTEER, Server, watch
from .test_catalogage_l10 import _capture
from .test_labels_scan import _axe, _context, _sql

pytestmark = pytest.mark.e2e
EVERYTHING = Actor(None, frozenset({"*"}))
COLORS = [(176, 64, 52), (38, 98, 140), (52, 128, 84), (196, 142, 40), (112, 70, 140), (30, 120, 120), (150, 90, 60)]


def _cover(index: int) -> bytes:
    """Une couverture inventée : un aplat, des bandes, un cartouche. Aucune image réelle."""
    color = COLORS[index % len(COLORS)]
    image = Image.new("RGB", (400, 600), color)
    draw = ImageDraw.Draw(image)
    light = tuple(min(255, value + 70) for value in color)
    for row in range(0, 600, 60):
        draw.rectangle((0, row, 400, row + 18), fill=light)
    draw.rectangle((40, 220, 360, 380), fill=(245, 240, 230))
    draw.rectangle((60, 250, 340, 270), fill=color)
    draw.rectangle((60, 300, 280, 316), fill=color)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def _edition(server: Server, work: int) -> int:
    return _sql(server, "SELECT id FROM editions WHERE work_id = ? AND is_primary = 1", work)[0][0]


def _saga(server: Server, name: str, volumes: tuple[int, ...], covered: tuple[int, ...], copies: int = 1) -> dict:
    """Une série inventée : les tomes donnés, une couverture pour certains ; chaque tome a ses exemplaires."""
    database = Database(server.settings.database_path)
    works, all_copies = {}, []
    try:
        for number in volumes:
            work = make_notice(server.settings, f"{name} {number}", series=name, volume=str(number))
            edition = _edition(server, work)
            if number in covered:
                catalogue.set_cover(database, edition, _cover(number), server.settings.media_dir, None)
            all_copies += catalogue.add_copies(database, edition, copies if number == volumes[0] else 1, "", None)
            works[number] = work
    finally:
        database.dispose()
    _sql(server, "UPDATE copies SET status = 'available' WHERE status = 'in_processing'")
    series = _sql(server, "SELECT id FROM series WHERE title = ?", name)[0][0]
    return {"works": works, "copies": all_copies, "series": series}


def test_series_list_cover_band_and_enlarged_preview(browser: Browser, server: Server) -> None:
    saga = _saga(server, "L11 Gardiens du Phare", (1, 2, 4, 5, 6), covered=(1, 4, 5, 6), copies=3)
    context = _context(browser, server)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/catalogue/series/{saga['series']}")
    page.locator("summary", has_text="Confirmer des tomes parus").click()
    page.fill("#premier", "7")
    page.get_by_role("button", name="Confirmer", exact=True).first.click()
    page.wait_for_load_state("networkidle")
    page.goto(f"{server.base_url}/catalogue/series?q=L11+Gardiens")
    band = page.locator(".sc-strip").first
    expect(band.locator(".sc-t.sc-present")).to_have_count(5)
    expect(band.locator(".sc-t.sc-unverified")).to_have_count(1)  # le tome 3
    expect(band.locator(".sc-t.sc-missing")).to_have_count(1)  # le tome 7, confirmé
    expect(band.locator("img.sc-img")).to_have_count(4)  # couvertures réelles, miniatures
    expect(band.get_by_text("×3")).to_be_visible()  # exemplaires multiples
    # Aperçu agrandi au survol
    band.locator(".sc-a").first.hover()
    preview = page.locator(".cover-preview")
    expect(preview).to_be_visible()
    expect(preview.locator("img")).to_have_attribute("src", re.compile(r"/medias/[0-9a-f]{64}-v\.webp$"))
    _capture(page, "l11-01-series-miniatures", full=False)
    # Au clavier : le focus ouvre l'aperçu, Échap le referme
    page.mouse.move(0, 0)
    band.locator(".sc-a").nth(3).focus()
    expect(preview).to_be_visible()
    page.keyboard.press("Escape")
    expect(preview).to_be_hidden()
    assert _axe(page) == []
    assert problems == []
    context.close()


def test_series_detail_cover_grid_list_and_strip(browser: Browser, server: Server) -> None:
    saga = _saga(server, "L11 Îles du Vent", (1, 2, 3, 5), covered=(1, 2, 5))
    context = _context(browser, server)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/catalogue/series/{saga['series']}")
    grid = page.locator(".sc-grid")
    expect(grid.locator(".sc-card.sc-present")).to_have_count(4)
    expect(grid.locator(".sc-card.sc-unverified")).to_have_count(1)
    expect(grid.get_by_role("button", name="Confirmer")).to_be_visible()  # gérer depuis les couvertures
    assert _axe(page) == []
    _capture(page, "l11-02-serie-couvertures")
    page.get_by_role("link", name="Liste détaillée").click()
    expect(page.locator("table").first).to_be_visible()
    page.get_by_role("link", name="Frise").click()
    expect(page.locator(".tl-lg .tl")).to_be_visible()
    assert problems == []
    context.close()


def _shelf(server: Server, name: str, count: int) -> SimpleNamespace:
    saga = _saga(server, name, tuple(range(1, count + 1)), covered=tuple(range(1, count + 1, 1)))
    database = Database(server.settings.database_path)
    try:
        room = holdings.create_location(database, "room", None, LocationInput(f"Salle {name}"), None)
        furniture = holdings.create_location(database, "furniture", room, LocationInput(f"Meuble {name}"), None)
        levels = holdings.create_levels(database, furniture, 2, "12", None)
        holdings.shelve(database, saga["copies"], levels[0], user_id=None)
    finally:
        database.dispose()
    return SimpleNamespace(furniture=furniture, levels=levels, copies=saga["copies"])


def _order(server: Server, level: int) -> list[int]:
    database = Database(server.settings.database_path)
    try:
        with database.session() as session:
            return places.shelf_order(session, level)
    finally:
        database.dispose()


def test_illustrated_shelf_classic_option_and_drag_and_drop(browser: Browser, server: Server) -> None:
    shelf = _shelf(server, "L11 Récifs", 7)
    context = _context(browser, server)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/emplacements/{shelf.furniture}?dos=illustres")
    spines = page.locator(".spn.has-cv")
    expect(spines).to_have_count(7)
    # Le titre reste écrit sur le dos ; l'aperçu de la couverture entière au survol
    expect(spines.first.locator(".tx")).to_contain_text("L11 Récifs")
    spines.nth(2).hover()
    expect(page.locator(".cover-preview")).to_be_visible()
    assert _axe(page) == []
    _capture(page, "l11-03-etagere-illustree", full=False)
    page.get_by_role("link", name="Dos classiques").click()
    expect(page.locator(".spn.has-cv")).to_have_count(0)
    page.reload()
    expect(page.locator(".spn.has-cv")).to_have_count(0)  # le choix est gardé
    _capture(page, "l11-04-etagere-classique", full=False)
    page.get_by_role("link", name="Couvertures illustrées").click()
    # Rangement : les couvertures restent, l'aperçu s'efface, le glisser-déposer fonctionne
    before = _order(server, shelf.levels[0])
    page.goto(f"{server.base_url}/emplacements/{shelf.levels[0]}?mode=rangement")
    expect(page.locator(".spn.has-cv").first).to_be_visible()
    assert page.locator("[data-apercu]").count() == 0
    page.drag_and_drop(f"#dos-{before[4]} a.spn", f"#dos-{before[0]} a.spn")
    expect(page.locator(".toast").first).to_be_visible()
    assert _order(server, shelf.levels[0]) == [before[4], *before[:4], *before[5:]]
    _capture(page, "l11-05-etagere-rangement", full=False)
    assert problems == []
    context.close()


def _fonds(server: Server, name: str) -> dict:
    """Trois livres, cinq exemplaires aux carnets variés : jamais contrôlé, brouillon, validé sans défaut, validé avec
    anomalies, à nettoyer, réparation possible."""
    saga = _saga(server, name, (1, 2, 3), covered=(1, 2), copies=3)
    first, second, third, two, _three = saga["copies"]
    database = Database(server.settings.database_path)
    try:
        report = condition.open_draft(database, first, "initial", EVERYTHING)
        condition.set_summary(database, report, EVERYTHING, overall="very_good")
        condition.validate(database, report, EVERYTHING)
        report = condition.open_draft(database, second, "initial", EVERYTHING)
        condition.add_finding(
            database, report, FindingInput("cover.scratch", "front_cover", "top_right", "", "moderate"), EVERYTHING
        )
        condition.validate(database, report, EVERYTHING)
        care.record_decision(database, second, "repair_possible", "coin à recoller", EVERYTHING)
        care.record_decision(database, third, "to_clean", "", EVERYTHING)
        condition.open_draft(database, two, "initial", EVERYTHING)
    finally:
        database.dispose()
    return saga


def test_all_copies_grid_list_filters_and_return(browser: Browser, server: Server) -> None:
    _fonds(server, "L11 Cartographes")
    context = _context(browser, server)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/catalogue/exemplaires?q=L11+Cartographes")
    expect(page.locator(".ccard")).to_have_count(5)  # cinq exemplaires, cinq cartes
    expect(page.locator(".ccard .measures").first).to_contain_text("Fiche")
    expect(page.locator(".ex-stats")).to_contain_text("Couverture des contrôles")
    assert _axe(page) == []
    _capture(page, "l11-06-exemplaires-grille")
    # Filtres avancés : jamais contrôlé OU brouillon, mis à jour sans recharger la page
    page.locator("details.facets > summary").click()
    page.locator("details.fc-group > summary", has_text="Carnet d’état").click()  # groupes repliables
    page.get_by_label("Jamais contrôlé").check()
    expect(page.locator(".ccard")).to_have_count(2)
    page.get_by_label("Brouillon en cours").check()
    expect(page.locator(".ccard")).to_have_count(3)
    expect(page.locator(".fc-chips .chip").first).to_contain_text("Carnet : Jamais contrôlé")
    page.locator("details.fc-group[open]").first.scroll_into_view_if_needed()
    _capture(page, "l11-07-filtres-avances", full=False)
    expect(page).to_have_url(re.compile(r"carnet=jamais.*carnet=brouillon"))
    # Une seule pastille retirée
    page.locator(".fc-chips .chip", has_text="Brouillon en cours").click()
    expect(page.locator(".ccard")).to_have_count(2)
    filtered = page.url
    # Tableau dense, tri par carnet le moins renseigné
    page.get_by_role("link", name="Liste").click()
    expect(page.locator("table.tbl-ex")).to_be_visible()
    page.get_by_role("link", name="Carnet", exact=True).click()
    expect(page.locator("th[aria-sort]")).to_have_attribute("aria-sort", "ascending")
    assert _axe(page) == []
    _capture(page, "l11-08-exemplaires-liste")
    # Ouvrir une fiche, puis revenir aux mêmes filtres
    page.locator("table.tbl-ex a.t").first.click()
    expect(page.get_by_role("link", name="Retour à la liste")).to_be_visible()
    page.get_by_role("link", name="Retour à la liste").click()
    expect(page).to_have_url(re.compile(r"carnet=jamais"))
    expect(page.locator("table.tbl-ex tbody tr")).to_have_count(2)
    assert "carnet=jamais" in filtered
    assert problems == []
    context.close()


def test_stats_and_quick_filters(browser: Browser, server: Server) -> None:
    _fonds(server, "L11 Météores")
    context = _context(browser, server)
    page = context.new_page()
    page.goto(f"{server.base_url}/catalogue/exemplaires?q=L11+Météores")
    stats = page.locator(".ex-stats")
    expect(stats.get_by_text("Sélection filtrée")).to_be_visible()
    expect(stats.locator(".kpi", has_text="Jamais commencés")).to_contain_text("2")
    expect(stats.locator(".kpi", has_text="Carnets validés")).to_contain_text("2")
    _capture(page, "l11-09-statistiques-carnets", full=False)
    page.get_by_role("link", name="À nettoyer").click()
    expect(page.locator(".ccard")).to_have_count(1)
    context.close()


def test_catalogue_cards_and_dark_theme(browser: Browser, server: Server) -> None:
    _fonds(server, "L11 Astrolabes")
    context = browser.new_context(
        storage_state=server.storage["camille"], viewport={"width": 1440, "height": 900}, color_scheme="dark"
    )
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/catalogue?q=L11+Astrolabes")
    expect(page.locator(".bcard-x").first).to_contain_text("Carnets")
    assert _axe(page) == []
    _capture(page, "l11-10-cartes-catalogue-sombre", full=False)
    page.goto(f"{server.base_url}/catalogue/exemplaires?q=L11+Astrolabes")
    assert _axe(page) == []
    _capture(page, "l11-11-exemplaires-sombre", full=False)
    assert problems == []
    context.close()


def test_phone_grid_list_and_long_press_preview(browser: Browser, server: Server) -> None:
    _fonds(server, "L11 Hirondelles")
    # `is_mobile` n'existe pas pour Firefox : le toucher (`has_touch`) suffit à l'appui long
    context = browser.new_context(
        storage_state=server.storage["camille"],
        viewport={"width": 390, "height": 844},
        has_touch=True,
        **({} if ENGINE == "firefox" else {"is_mobile": True}),
    )
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/catalogue/exemplaires?q=L11+Hirondelles")
    expect(page.locator(".ccard").first).to_be_visible()
    assert page.evaluate("() => document.documentElement.scrollWidth") <= 390
    _capture(page, "l11-tel-exemplaires")
    page.goto(f"{server.base_url}/catalogue/exemplaires?q=L11+Hirondelles&view=list")
    assert page.evaluate("() => document.documentElement.scrollWidth") <= 390
    page.goto(f"{server.base_url}/catalogue/series?q=L11+Hirondelles")
    tile = page.locator(".sc-a[data-apercu]").first
    box = tile.bounding_box()
    assert box is not None
    # Appui long : l'aperçu s'ouvre, et le doigt levé n'ouvre pas la fiche
    tile.dispatch_event("pointerdown", {"pointerType": "touch", "clientX": box["x"] + 5, "clientY": box["y"] + 5})
    page.wait_for_timeout(650)
    expect(page.locator(".cover-preview")).to_be_visible()
    tile.dispatch_event("pointerup", {"pointerType": "touch"})
    tile.dispatch_event("click")
    expect(page).to_have_url(re.compile(r"/catalogue/series\?"))
    _capture(page, "l11-tel-series", full=False)
    assert problems == []
    context.close()


def test_volunteer_completes_a_carnet_but_has_no_assistant(browser: Browser, server: Server) -> None:
    saga = _fonds(server, "L11 Mouettes")
    context = _context(browser, server, user=VOLUNTEER)
    page = context.new_page()
    page.goto(f"{server.base_url}/catalogue/exemplaires?q=L11+Mouettes&carnet=jamais")
    expect(page.get_by_role("link", name="Assistant")).to_have_count(0)  # pas le droit de modifier les notices
    page.get_by_role("button", name=re.compile("Compléter le carnet")).first.click()
    expect(page).to_have_url(re.compile(r"/etat/constats/\d+"))
    assert saga["copies"]
    context.close()
