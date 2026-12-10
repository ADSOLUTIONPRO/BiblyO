# SPDX-License-Identifier: EUPL-1.2
"""Lot L10 dans un navigateur : assistant de saisie (interrompu puis repris, garde contre la perte), dates selon leur
précision, fiches de magazine et de livre ancien, série à deux indicateurs, pictogrammes des cartes. Ordinateur et
téléphone, contrôles d'accessibilité axe. Données inventées."""

from __future__ import annotations

import pytest
from playwright.sync_api import Browser, Page, expect

from biblyo.core.db import Database
from biblyo.modules.catalogue import metadata, service
from biblyo.modules.catalogue.metadata import DateInput, IdentifierInput
from biblyo.modules.condition import care
from biblyo.modules.condition import service as condition
from biblyo.modules.condition.service import Actor

from ..factories import make_notice
from .conftest import Server, watch
from .test_labels_scan import CAPTURES, _axe, _context, _sql

pytestmark = pytest.mark.e2e
EVERYTHING = Actor(None, frozenset({"*"}))


def _capture(page: Page, name: str, *, full: bool = True) -> None:
    """Capture une fois les animations terminées (une fenêtre qui s'ouvre serait à demi transparente). Sur téléphone,
    une fenêtre fixe se capture à l'écran, pas sur toute la hauteur de la page."""
    if not CAPTURES:
        return
    from pathlib import Path

    page.evaluate("() => Promise.all(document.getAnimations().map((animation) => animation.finished))")
    folder = Path(CAPTURES)
    folder.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(folder / f"{name}.png"), full_page=full, caret="initial")


def _edition(server: Server, work: int) -> int:
    return _sql(server, "SELECT id FROM editions WHERE work_id = ? AND is_primary = 1", work)[0][0]


def _available(server: Server) -> None:
    _sql(server, "UPDATE copies SET status = 'available' WHERE status = 'in_processing'")


def _book(server: Server, title: str, **options) -> int:
    return make_notice(server.settings, title, **options)


def test_assistant_interrompu_puis_repris(browser: Browser, server: Server) -> None:
    work = _book(server, "Le Phare des Brumes", isbn="978-2-203-00119-0", year="1961", authors=("Auteur Fictif",))
    context = _context(browser, server)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/catalogue/notices/{work}")
    expect(page.get_by_role("heading", name="Complétude de la notice")).to_be_visible()  # lot L12-D
    _capture(page, "l10-01-fiche-qualite")
    page.get_by_role("link", name="Compléter avec l’assistant").click()
    dialog = page.locator("#assistant-dialogue")
    expect(dialog).to_be_visible()
    expect(dialog.get_by_role("navigation", name="Étapes de l’assistant")).to_be_visible()
    assert _axe(page) == []
    _capture(page, "l10-02-assistant-ouvert", full=False)
    dialog.get_by_role("link", name="Couverture et description").click()
    expect(dialog.locator("[data-step=description]")).to_be_visible()
    dialog.get_by_label("Résumé").fill("Un phare, des brumes, et un gardien qui note tout.")
    # Échap sur une saisie en cours : on demande avant de fermer ; refuser garde la fenêtre et la saisie
    page.once("dialog", lambda box: box.dismiss())
    page.keyboard.press("Escape")
    expect(dialog).to_be_visible()
    expect(dialog.get_by_label("Résumé")).to_have_value("Un phare, des brumes, et un gardien qui note tout.")
    dialog.get_by_role("button", name="Mettre de côté").click()
    expect(dialog.get_by_text("Saisie mise de côté")).to_be_visible()
    assert _sql(server, "SELECT summary FROM works WHERE id = ?", work) == [(None,)]
    # Reprise : nouvelle page, l'assistant rouvre l'étape mise de côté avec la saisie
    page.goto(f"{server.base_url}/catalogue/notices/{work}")
    page.get_by_role("link", name="Compléter avec l’assistant").click()
    expect(dialog.get_by_text("Saisie reprise")).to_be_visible()
    expect(dialog.get_by_label("Résumé")).to_have_value("Un phare, des brumes, et un gardien qui note tout.")
    _capture(page, "l10-03-assistant-repris", full=False)
    dialog.get_by_role("button", name="Enregistrer et continuer").click()
    expect(dialog.get_by_text("Étape « Couverture et description » enregistrée.")).to_be_visible()
    assert _sql(server, "SELECT summary FROM works WHERE id = ?", work) == [
        ("Un phare, des brumes, et un gardien qui note tout.",)
    ]
    assert problems == []
    context.close()


def test_assistant_sur_telephone(browser: Browser, server: Server) -> None:
    work = _book(server, "Le Phare des Brumes (téléphone)")
    context = _context(browser, server, width=390)
    page = context.new_page()
    page.goto(f"{server.base_url}/catalogue/notices/{work}")
    page.get_by_role("link", name="Compléter avec l’assistant").click()
    dialog = page.locator("#assistant-dialogue")
    expect(dialog).to_be_visible()
    width = page.evaluate("() => document.documentElement.scrollWidth")
    assert width <= 390
    _capture(page, "l10-tel-assistant", full=False)
    context.close()


def test_date_selon_sa_precision(browser: Browser, server: Server) -> None:
    work = _book(server, "Almanach des Saisons", year="1891")
    context = _context(browser, server)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/catalogue/notices/{work}?onglet=notice")
    page.get_by_role("button", name="Ajouter une date").click()
    box = page.locator("#date-nouvelle")
    expect(box).to_be_visible()
    box.get_by_label("Type de date").select_option("legal_deposit")
    box.get_by_role("radio", name="Trimestre").check()
    expect(box.get_by_label("Quel trimestre")).to_be_visible()
    expect(box.get_by_label("Jour")).to_be_hidden()
    expect(box.get_by_label("Dépôt légal : nature de la date")).to_be_visible()
    box.get_by_label("Année", exact=True).fill("1891")
    box.get_by_label("Quel trimestre").select_option("2")
    box.get_by_label("Dépôt légal : nature de la date").select_option("printed")
    box.get_by_label("Source ou justification").fill("verso de la page de titre")
    assert _axe(page) == []
    _capture(page, "l10-04-ajout-date", full=False)
    box.get_by_role("button", name="Ajouter la date").click()
    expect(page.locator("#sec-dates").get_by_text("2e trimestre 1891")).to_be_visible()
    expect(page.locator("#sec-dates").get_by_text("Mention imprimée sur l’ouvrage")).to_be_visible()
    _capture(page, "l10-05-chronologie")
    assert problems == []
    context.close()


def test_fiche_magazine_sans_isbn(browser: Browser, server: Server) -> None:
    database = Database(server.settings.database_path)
    work = _book(
        server,
        "Le Journal des Curieux n° 312",
        document_type="magazine",
        series="Le Journal des Curieux",
        volume="312",
        publisher="Éditions du Belvédère",
    )
    edition = _edition(server, work)
    service.update_edition(
        database,
        edition,
        service.EditionInput(
            isbn=None, publisher="Éditions du Belvédère", issue_number="312", year="2024", date="03/2024"
        ),
        None,
        None,
    )
    metadata.add_identifier(database, edition, IdentifierInput("issn", "0395-2037"), None)
    metadata.add_identifier(database, edition, IdentifierInput("ean", "3770018520100"), None)
    database.dispose()
    context = _context(browser, server)
    page = context.new_page()
    page.goto(f"{server.base_url}/catalogue/notices/{work}?onglet=notice")
    section = page.locator(f"#sec-identifiants-{edition}")
    expect(section.get_by_text("0395-2037")).to_be_visible()
    expect(page.get_by_text("ISBN-13")).to_have_count(0)
    assert _axe(page) == []
    _capture(page, "l10-06-fiche-magazine")
    page.goto(f"{server.base_url}/catalogue/notices/{work}")
    expect(page.get_by_text("ISBN — à renseigner")).to_have_count(0)
    _capture(page, "l10-06b-magazine-apercu")
    context.close()


def test_fiche_livre_ancien(browser: Browser, server: Server) -> None:
    database = Database(server.settings.database_path)
    work = _book(server, "Traité des petites bibliothèques", document_type="livre_ancien", authors=("Auteur Ancien",))
    edition = _edition(server, work)
    service.update_edition(
        database,
        edition,
        service.EditionInput(isbn=None, printer="Imprimerie Fictive", publication_place="Lyon"),
        None,
        None,
    )
    metadata.add_date(
        database,
        "edition",
        edition,
        DateInput("publication", "year", year="1750", qualifier="circa", source="page de titre, date restituée"),
        None,
    )
    metadata.add_identifier(database, edition, IdentifierInput("bib_reference", "Répertoire fictif, II, 123"), None)
    database.dispose()
    context = _context(browser, server)
    page = context.new_page()
    page.goto(f"{server.base_url}/catalogue/notices/{work}?onglet=notice")
    expect(page.locator("#sec-dates").get_by_text("vers 1750")).to_be_visible()
    expect(page.locator(f"#sec-identifiants-{edition}").get_by_text("Répertoire fictif, II, 123")).to_be_visible()
    assert _axe(page) == []
    _capture(page, "l10-07-fiche-livre-ancien")
    context.close()


def test_serie_a_deux_indicateurs_et_cartes(browser: Browser, server: Server) -> None:
    database = Database(server.settings.database_path)
    works = [
        _book(server, f"Les Lanternes {n}", series="Les Lanternes", volume=str(n), authors=("Auteur Fictif",))
        for n in (1, 2, 4)
    ]
    copies = []
    for work in works:
        copies += service.add_copies(database, _edition(server, work), 1, "", None)
    copies += service.add_copies(database, _edition(server, works[0]), 2, "", None)
    _available(server)
    report = condition.open_draft(database, copies[0], "initial", EVERYTHING)
    condition.set_summary(database, report, EVERYTHING, overall="good")
    condition.validate(database, report, EVERYTHING)
    care.record_decision(database, copies[3], "to_clean", "", EVERYTHING)
    care.record_decision(database, copies[1], "repair_possible", "coiffe déchirée", EVERYTHING)
    database.dispose()
    series_id = _sql(server, "SELECT id FROM series WHERE title = 'Les Lanternes'")[0][0]
    context = _context(browser, server)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/catalogue/series/{series_id}")
    expect(page.get_by_role("img", name="Présence physique de la série")).to_be_visible()
    expect(page.get_by_role("img", name="Informations bibliographiques complétées")).to_be_visible()
    expect(page.get_by_text("1 à nettoyer")).to_be_visible()
    assert _axe(page) == []
    _capture(page, "l10-08-serie-deux-indicateurs")
    page.goto(f"{server.base_url}/catalogue?q=Lanternes")
    card = page.locator(".bcard-w").filter(has_text="Les Lanternes 1")
    summary = card.locator("summary.pico")
    expect(summary).to_have_attribute(
        "aria-label",
        "3 exemplaires physiques : 1 à nettoyer, 1 contrôle d’état manquant, 1 bon état. Afficher la liste",
    )
    summary.click()
    expect(card.locator(".pico-pop table")).to_be_visible()
    assert _axe(page) == []
    _capture(page, "l10-09-cartes-pictogrammes")
    assert problems == []
    context.close()
    phone = _context(browser, server, width=390)
    small = phone.new_page()
    small.goto(f"{server.base_url}/catalogue/series/{series_id}")
    assert small.evaluate("() => document.documentElement.scrollWidth") <= 390
    _capture(small, "l10-tel-serie")
    small.goto(f"{server.base_url}/catalogue?q=Lanternes")
    small.locator(".bcard-w").filter(has_text="Les Lanternes 1").locator("summary.pico").click()
    _capture(small, "l10-tel-cartes")
    phone.close()


def test_theme_sombre_et_liste(browser: Browser, server: Server) -> None:
    for number in (1, 2):
        _book(server, f"Les Ombres {number}", series="Les Ombres", volume=str(number), authors=("Auteur Fictif",))
    series_id = _sql(server, "SELECT id FROM series WHERE title = 'Les Ombres'")[0][0]
    context = browser.new_context(
        storage_state=server.storage["camille"], viewport={"width": 1440, "height": 900}, color_scheme="dark"
    )
    page = context.new_page()
    page.goto(f"{server.base_url}/catalogue/series/{series_id}")
    expect(page.get_by_role("img", name="Informations bibliographiques complétées")).to_be_visible()
    assert _axe(page) == []
    _capture(page, "l10-10-serie-theme-sombre")
    page.goto(f"{server.base_url}/catalogue/series?filtre=metadonnees")
    expect(page.get_by_text("Les Ombres")).to_be_visible()
    assert _axe(page) == []
    _capture(page, "l10-11-series-metadonnees-incompletes")
    page.goto(f"{server.base_url}/catalogue?vue=list&q=Ombres")
    assert _axe(page) == []
    _capture(page, "l10-12-liste-catalogue")
    context.close()
