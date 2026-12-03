# SPDX-License-Identifier: EUPL-1.2
"""Compléments L11-J, K et N dans un navigateur : navigation de tome en tome (barre, miniatures, clavier, téléphone),
fiche compacte (« Enregistrer et suivant », saisie protégée, saisie mise de côté), mode « Compléter une série »,
informations communes d'une série avec aperçu, sélection multiple et lot, visionneuse des couvertures, et la mesure de
l'encombrement des formulaires avant et après. Données inventées, titres propres à ce lot (serveur partagé)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, expect

from biblyo.core.db import Database
from biblyo.modules.catalogue import service as catalogue

from ..factories import make_notice
from .conftest import Server, watch
from .test_catalogage_l10 import _capture
from .test_l11_catalogue_exemplaires import _cover, _edition
from .test_labels_scan import _axe, _context, _sql

pytestmark = pytest.mark.e2e
CAPTURES = os.environ.get("BIBLYO_CAPTURES", "")


def _series(server: Server, name: str, count: int, covered: tuple[int, ...] = ()) -> dict:
    database = Database(server.settings.database_path)
    works: dict[int, int] = {}
    try:
        for number in range(1, count + 1):
            work = make_notice(
                server.settings,
                f"{name} — tome {number}",
                series=name,
                volume=str(number),
                authors=("Camille Exemple",),
            )
            if number in covered:
                catalogue.set_cover(database, _edition(server, work), _cover(number), server.settings.media_dir, None)
            works[number] = work
    finally:
        database.dispose()
    series = _sql(server, "SELECT id FROM series WHERE title = ?", name)[0][0]
    return {"works": works, "series": series}


def _no_horizontal_scroll(page: Page) -> None:
    assert page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1")


def test_volume_navigation_bar_keyboard_and_phone(browser: Browser, server: Server) -> None:
    saga = _series(server, "L11N Archipel", 20, covered=(4, 5, 6))
    context = _context(browser, server)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/catalogue/notices/{saga['works'][5]}")
    bar = page.locator(".tome-nav")
    expect(bar).to_be_visible()
    expect(bar.locator(".tn-pos")).to_contain_text("Tome 5")
    expect(bar.locator(".tn-pos")).to_contain_text("5 sur 20")
    expect(bar.locator(".tn-prev img.tn-cv")).to_have_attribute("src", re.compile(r"-m\.webp$"))  # miniature du t. 4
    bar.locator(".tn-next").hover()
    expect(page.locator(".cover-preview")).to_be_visible()  # aperçu : numéro et titre
    _capture(page, "l11n-01-navigation-tomes", full=False)
    page.mouse.move(0, 0)
    page.keyboard.press(">")
    expect(page).to_have_url(re.compile(rf"/catalogue/notices/{saga['works'][6]}$"))
    page.keyboard.press("<")
    expect(page).to_have_url(re.compile(rf"/catalogue/notices/{saga['works'][5]}$"))
    page.goto(f"{server.base_url}/catalogue/notices/{saga['works'][1]}")
    expect(page.locator(".tn-prev.is-off")).to_have_attribute("aria-disabled", "true")
    home = page.locator(".tn-home")
    expect(home).to_have_attribute("href", re.compile(r"/catalogue/series/\d+#tome-1$"))
    home.click()
    expect(page.locator("#tome-1")).to_be_visible()  # retour à la série, au tome consulté
    assert _axe(page) == []
    phone = _context(browser, server, width=390)
    mobile = phone.new_page()
    watch_mobile = watch(mobile)
    mobile.goto(f"{server.base_url}/catalogue/notices/{saga['works'][10]}")
    expect(mobile.locator(".tn-next")).to_be_visible()
    box = mobile.locator(".tn-next").bounding_box()
    assert box and box["height"] >= 44  # assez grand pour le doigt
    _no_horizontal_scroll(mobile)
    _capture(mobile, "l11n-tel-navigation", full=False)
    assert problems == [] and watch_mobile == []
    phone.close()
    context.close()


def test_compact_form_save_next_guard_and_draft(browser: Browser, server: Server) -> None:
    saga = _series(server, "L11N Comètes", 6, covered=(2,))
    context = _context(browser, server)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/catalogue/notices/{saga['works'][2]}/modifier")
    expect(page.locator("#titre-page")).to_be_focused()  # le focus sur le titre du tome
    expect(page.locator(".fiche-zones .fz")).to_have_count(4)
    _capture(page, "l11n-02-fiche-compacte")
    # Saisie protégée : quitter par la barre des tomes demande d'abord
    page.fill("#annee", "1999")
    page.locator(".tome-nav .tn-next").click()
    dialog = page.locator("#garde-saisie")
    expect(dialog).to_be_visible()
    _capture(page, "l11n-03-saisie-protegee", full=False)
    dialog.get_by_role("button", name="Rester sur la fiche").click()
    expect(page).to_have_url(re.compile(rf"/notices/{saga['works'][2]}/modifier"))
    page.locator(".tome-nav .tn-next").click()
    dialog.get_by_role("button", name="Mettre de côté et continuer").click()
    expect(page).to_have_url(re.compile(rf"/notices/{saga['works'][3]}/modifier"))
    assert _sql(server, "SELECT publication_year FROM editions WHERE work_id = ?", saga["works"][2]) == [(None,)]
    page.goto(f"{server.base_url}/catalogue/notices/{saga['works'][2]}/modifier")
    expect(page.get_by_text("Saisie mise de côté reprise")).to_be_visible()
    expect(page.locator("#annee")).to_have_value("1999")
    # Une erreur ne change pas de tome
    page.fill("#annee", "vers 1999")
    page.get_by_role("button", name="Enregistrer et suivant").click()
    expect(page.locator("#erreurs")).to_be_focused()
    expect(page).to_have_url(re.compile(rf"/notices/{saga['works'][2]}/modifier"))
    # Enregistrer et suivant : même rubrique, message bref, complétude recalculée
    page.fill("#annee", "1999")
    page.locator("#editeur").focus()
    page.fill("#editeur", "Éditions L11N")
    page.get_by_role("button", name="Enregistrer et suivant").click()
    expect(page).to_have_url(re.compile(rf"/notices/{saga['works'][3]}/modifier"))
    expect(page.get_by_text("Modifications enregistrées.")).to_be_visible()
    assert _sql(server, "SELECT publication_year FROM editions WHERE work_id = ?", saga["works"][2]) == [(1999,)]
    # Ctrl + Entrée : enregistrer et passer au suivant
    page.fill("#annee", "2000")
    page.locator("#annee").press("Control+Enter")
    expect(page).to_have_url(re.compile(rf"/notices/{saga['works'][4]}/modifier"))
    assert _axe(page) == []
    phone = _context(browser, server, width=390)
    mobile = phone.new_page()
    mobile.goto(f"{server.base_url}/catalogue/notices/{saga['works'][2]}/modifier")
    expect(mobile.get_by_role("button", name="Enregistrer et suivant")).to_be_visible()
    _no_horizontal_scroll(mobile)
    _capture(mobile, "l11n-tel-fiche", full=False)
    assert problems == []
    phone.close()
    context.close()


def test_complete_a_series_mode(browser: Browser, server: Server) -> None:
    saga = _series(server, "L11N Constellations", 8, covered=(1, 3))
    _sql(
        server,
        "UPDATE works SET completeness = 100, completeness_missing = 0, completeness_review = 0 WHERE id = ?",
        saga["works"][1],
    )
    context = _context(browser, server)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/catalogue/series/{saga['series']}")
    page.get_by_role("link", name="Compléter les fiches de cette série").click()
    expect(page).to_have_url(re.compile(rf"/notices/{saga['works'][2]}/modifier\?serie=\d+&mode=completer"))
    expect(page.locator(".run-card")).to_contain_text("Tome 2")
    expect(page.locator(".run-chip.rc-complete")).to_have_count(1)
    expect(page.locator(".fz-prio")).to_contain_text("À compléter en priorité")
    _capture(page, "l11n-04-completer-serie")
    page.get_by_role("link", name="Ignorer ce tome").click()
    expect(page).to_have_url(re.compile(rf"/notices/{saga['works'][3]}/modifier"))
    page.fill("#annee", "2010")
    page.get_by_role("button", name="Enregistrer et suivant").click()
    expect(page).to_have_url(re.compile(rf"/notices/{saga['works'][4]}/modifier.*mode=completer"))
    assert _axe(page) == []
    assert problems == []
    context.close()


def test_series_information_preview_and_sheet(browser: Browser, server: Server) -> None:
    saga = _series(server, "L11N Marées", 5, covered=(1, 2))
    _sql(server, "UPDATE works SET audience = 'children' WHERE id IN (?, ?, ?)", *[saga["works"][n] for n in (1, 2, 3)])
    _sql(server, "UPDATE works SET audience = 'adult' WHERE id = ?", saga["works"][5])
    context = _context(browser, server)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/catalogue/series/{saga['series']}")
    expect(page.get_by_text("Les tomes n’ont pas tous le même public")).to_be_visible()
    page.get_by_role("link", name="Modifier les informations de la série").click()
    page.select_option("#public", "children")
    page.fill("#categories_nouvelles", "Aventure, Mer")
    page.fill("#resume", "Une saga maritime inventée pour les essais : cinq tomes, des îles et des tempêtes.")
    page.get_by_role("button", name="Voir l’aperçu et enregistrer").click()
    expect(page.get_by_role("heading", name=re.compile("Aperçu avant modification"))).to_be_visible()
    expect(page.get_by_text("Exception gardée : public propre différent")).to_be_visible()
    _capture(page, "l11n-05-apercu-serie")
    page.get_by_role("button", name=re.compile("Confirmer : modifier la série")).click()
    expect(page.get_by_text("Les informations de la série ont été enregistrées.")).to_be_visible()
    expect(page.locator(".series-common-lg")).to_contain_text("Enfants")
    expect(page.locator(".series-common-lg")).to_contain_text("1 exception")
    _capture(page, "l11n-06-fiche-serie")
    page.goto(f"{server.base_url}/catalogue/notices/{saga['works'][4]}/modifier")
    expect(page.get_by_text("Hérité de la série")).to_be_visible()
    expect(page.locator(".chip-inh", has_text="Mer")).to_be_visible()
    assert _axe(page) == []
    assert problems == []
    context.close()


def test_multi_selection_bar_and_batch(browser: Browser, server: Server) -> None:
    for number in range(1, 61):
        make_notice(server.settings, f"L11N Lot {number:02d}", categories="Ancienne")
    context = _context(browser, server)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/catalogue?q=L11N+Lot&view=list")
    bar = page.locator("#selection-lot")
    expect(bar).to_be_visible()
    boxes = page.locator('input[data-sel][form="selection-lot"]')
    for index in range(3):
        boxes.nth(index).check()
    expect(bar.locator("[data-sel-count]")).to_have_text("✓ 3 notices sélectionnées")
    page.locator(".pager a[rel=next]").click()
    page.locator('input[data-sel][form="selection-lot"]').first.check()
    expect(bar.locator("[data-sel-count]")).to_have_text("✓ 4 notices sélectionnées, dont 1 sur cette page")
    _capture(page, "l11n-07-selection-barre", full=False)
    bar.locator("[data-sel-all]").click()
    expect(bar.locator("[data-sel-count]")).to_contain_text("Les 60 notices du filtre sont sélectionnées")
    bar.locator("[data-sel-all]").click()  # retour aux notices cochées
    bar.get_by_role("button", name="Catégories").click()
    expect(page.get_by_text("4 notices cochées")).to_be_visible()
    page.locator("#lot-categories input[value=ajouter]").check()
    page.fill("#lot-in-categories", "Nouvelle")
    page.get_by_role("button", name="Voir l’aperçu").click()
    expect(page.get_by_role("heading", name="Aperçu du lot")).to_be_visible()
    _capture(page, "l11n-08-lot-apercu")
    page.get_by_role("button", name=re.compile("Confirmer : modifier 4 notices")).click()
    expect(page.get_by_role("heading", name="Lot appliqué")).to_be_visible()
    page.get_by_role("link", name="Revenir à la liste").click()
    expect(page.locator("[data-sel-count]")).to_contain_text("Sélection multiple")  # sélection vidée après le lot
    assert _axe(page) == []
    assert problems == []
    context.close()


def test_series_cover_viewer_and_strip_arrows(browser: Browser, server: Server) -> None:
    saga = _series(server, "L11N Phares", 30, covered=(1, 2, 3))
    context = _context(browser, server, width=820)  # la frise de 30 tomes déborde : ses flèches servent
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/catalogue/series/{saga['series']}")
    page.get_by_role("button", name="Parcourir les couvertures").click()
    viewer = page.locator("#visionneuse")
    expect(viewer).to_be_visible()
    expect(viewer.locator("[data-v-legende]")).to_contain_text("Tome 1")
    page.keyboard.press("ArrowRight")
    expect(viewer.locator("[data-v-legende]")).to_contain_text("Tome 2")
    expect(viewer.locator("[data-v-position]")).to_have_text("2 / 30")
    _capture(page, "l11n-09-visionneuse", full=False)
    viewer.get_by_role("link", name="Ouvrir la fiche du tome").click()
    expect(page).to_have_url(re.compile(rf"/catalogue/notices/{saga['works'][2]}$"))
    page.go_back()
    scroller = page.locator(".tl-scroll").first
    assert scroller.evaluate("(element) => element.scrollLeft") == 0
    page.locator(".tl-arrow[data-defile='1']").first.click()
    expect(scroller).not_to_have_js_property("scrollLeft", 0)  # la frise a défilé vers les derniers tomes
    expect(page.locator(".tl-arrow[data-defile='-1']").first).to_be_enabled()
    assert problems == []
    context.close()


def test_form_clutter_before_and_after(browser: Browser, server: Server) -> None:
    """Mesure de l'encombrement : les quatre formulaires de section d'avant, ouverts l'un après l'autre, contre la
    fiche compacte. Hauteur à parcourir, champs visibles d'emblée, pages à ouvrir pour une fiche entière."""
    work = make_notice(
        server.settings,
        "L11N Mesure — tome 1",
        series="L11N Mesure",
        volume="1",
        authors=("Camille Exemple",),
        publisher="Éditions Essai",
        year="2001",
    )
    context = _context(browser, server)
    page = context.new_page()
    measures: dict[str, object] = {}
    heights, fields = [], []
    for section in ("identification", "serie", "publication", "contenu"):
        page.goto(f"{server.base_url}/catalogue/notices/{work}?onglet=notice&modifier={section}#sec-{section}")
        form = page.locator(f"#sec-{section} form")
        heights.append(form.evaluate("(element) => element.getBoundingClientRect().height"))
        fields.append(form.locator("input:visible, select:visible, textarea:visible").count())
        if section == "identification":
            _capture(page, "l11n-10-avant-formulaire")
    measures["avant"] = {"pages": 4, "hauteur_px": round(sum(heights)), "champs": sum(fields)}
    page.goto(f"{server.base_url}/catalogue/notices/{work}/modifier")
    compact = page.locator("#fiche")
    measures["apres"] = {
        "pages": 1,
        "hauteur_px": round(compact.evaluate("(element) => element.getBoundingClientRect().height")),
        "champs_visibles": compact.locator("input:visible, select:visible, textarea:visible").count(),
        "champs_au_total": compact.locator("input:not([type=hidden]), select, textarea").count(),
    }
    above = page.evaluate(
        "() => [...document.querySelectorAll('#fiche input:not([type=hidden]), #fiche select, #fiche textarea')]"
        ".filter((el) => { const r = el.getBoundingClientRect(); return r.height > 0 && r.bottom <= innerHeight; })"
        ".length"
    )
    measures["apres"]["champs_sans_defiler"] = above  # type: ignore[index]
    _capture(page, "l11n-11-apres-formulaire")
    assert measures["apres"]["pages"] < measures["avant"]["pages"]  # type: ignore[index]
    if CAPTURES:
        Path(CAPTURES).mkdir(parents=True, exist_ok=True)
        (Path(CAPTURES) / "mesures-formulaires.json").write_text(json.dumps(measures, indent=2), encoding="utf-8")
    context.close()
