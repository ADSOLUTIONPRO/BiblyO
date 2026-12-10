# SPDX-License-Identifier: EUPL-1.2
"""Tableau de bord d'un livre et images (lots L12-D à L12-I) dans un vrai navigateur : ajout rapide sans changer de
page, modification rapide d'un exemplaire, « Contrôler l'état » aller et retour, menu « ⋯ » au clavier, recherche
d'un portrait dans les sources libres (réponses inventées) et import après validation. Données inventées."""

from __future__ import annotations

import re
import sqlite3

import pytest
from playwright.sync_api import Page, expect

from biblyo.core.db import Database
from biblyo.core.settings_store import set_setting
from biblyo.modules.catalogue import images
from biblyo.modules.catalogue import service as catalogue

from ..factories import make_notice
from .conftest import Server, watch

pytestmark = pytest.mark.e2e


def _rows(server: Server, query: str, *params):
    connection = sqlite3.connect(server.settings.database_path)
    try:
        return connection.execute(query, params).fetchall()
    finally:
        connection.close()


def _book(server: Server, title: str, copies: int = 1, **options) -> tuple[int, list[int]]:
    work = make_notice(server.settings, title, **options)
    edition = _rows(server, "SELECT id FROM editions WHERE work_id = ?", work)[0][0]
    database = Database(server.settings.database_path)
    try:
        ids = catalogue.add_copies(database, edition, copies, "", None)
    finally:
        database.dispose()
    return work, ids


def test_quick_add_stays_on_the_page_and_focuses_the_result(admin_page: Page, server: Server) -> None:
    problems = watch(admin_page)
    work, _ids = _book(server, "La Lanterne d’essai")
    admin_page.goto(f"{server.base_url}/catalogue/notices/{work}")
    address = admin_page.url
    admin_page.locator(".hero-acts").get_by_role("link", name="Ajouter un exemplaire").click()
    expect(admin_page.locator("#qa-quantite")).to_be_focused()
    admin_page.fill("#qa-quantite", "2")
    admin_page.get_by_role("button", name="Ajouter", exact=True).click()
    result = admin_page.locator("#exemplaires-livre [role=status]")
    expect(result).to_contain_text("2 exemplaires ajoutés")
    expect(result).to_be_focused()
    assert admin_page.url == address
    expect(admin_page.locator("#exemplaires-livre .xc")).to_have_count(3)
    expect(admin_page.locator("#entete-dispo")).to_contain_text("3")
    assert len(set(re.findall(r"EX-\d{6}", result.inner_text()))) == 2
    assert problems == []


def test_quick_edit_and_check_state_round_trip(admin_page: Page, server: Server) -> None:
    problems = watch(admin_page)
    work, (copy,) = _book(server, "Le Carnet d’essai")
    admin_page.goto(f"{server.base_url}/catalogue/notices/{work}")
    card = admin_page.locator(f"#ex-{copy}")
    expect(card.get_by_role("link", name=re.compile("Contrôler l’état"))).to_be_visible()  # jamais dans le menu
    card.get_by_role("button", name=re.compile("^Modifier")).click()
    dialog = admin_page.locator(f"#modif-ex-{copy}")
    expect(dialog).to_be_visible()
    dialog.locator(f"#me-cote-{copy}").fill("R ESS 2")
    dialog.get_by_role("button", name="Enregistrer").click()
    admin_page.wait_for_url(re.compile(rf"/catalogue/notices/{work}#ex-{copy}$"))
    expect(card).to_contain_text("R ESS 2")
    card.get_by_role("link", name=re.compile("Contrôler l’état")).click()
    admin_page.wait_for_url(re.compile(rf"/exemplaires/{copy}/etat"))
    admin_page.get_by_role("link", name="Retour à la fiche du livre").click()
    admin_page.wait_for_url(re.compile(rf"/catalogue/notices/{work}#ex-{copy}$"))
    assert problems == []


def test_more_menu_opens_and_closes_with_the_keyboard(admin_page: Page, server: Server) -> None:
    work, _ids = _book(server, "Le Menu d’essai")
    admin_page.goto(f"{server.base_url}/catalogue/notices/{work}")
    button = admin_page.get_by_role("button", name="Autres actions sur ce livre")
    button.focus()
    admin_page.keyboard.press("Enter")
    menu = admin_page.locator(".hero-acts .menu")
    expect(menu).to_be_visible()
    expect(menu.get_by_role("link", name="Enrichir")).to_be_visible()
    admin_page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    expect(button).to_be_focused()


def test_a_portrait_found_in_free_sources_is_imported_after_validation(admin_page: Page, server: Server) -> None:
    problems = watch(admin_page)
    make_notice(server.settings, "Le Phare", authors=("Lou Marée",))
    database = Database(server.settings.database_path)
    try:
        with database.session(write=True) as session:
            set_setting(session, images.SEARCH_SETTING, True)
            set_setting(session, images.CONTACT_SETTING, "essai@example.org")
    finally:
        database.dispose()
    agent = _rows(server, "SELECT id FROM agents WHERE display_name = 'Lou Marée'")[0][0]
    admin_page.goto(f"{server.base_url}/catalogue/contributeurs/{agent}")
    admin_page.get_by_role("link", name="Chercher dans les sources libres").click()
    expect(admin_page.get_by_text("Licence non reconnue : cette image ne peut pas être importée.")).to_be_visible()
    candidate = admin_page.locator(".cand").filter(has_text="Licence CC BY 4.0")
    preview = candidate.locator("img")
    expect(preview).to_be_visible()
    assert admin_page.evaluate("img => img.complete && img.naturalWidth > 0", preview.element_handle())
    candidate.get_by_role("checkbox").check()
    candidate.get_by_role("button", name="Importer cette image").click()
    admin_page.wait_for_url(re.compile(rf"/catalogue/contributeurs/{agent}#image$"))
    expect(admin_page.locator(".im-cap")).to_contain_text("Atelier d’essai · licence CC BY 4.0")
    assert problems == []


def test_new_edition_then_copy_and_full_history(admin_page: Page, server: Server) -> None:
    """Lot L12-I, proposition B : la nouvelle édition ramène à l'ajout rapide déplié, elle-même choisie ; rien n'est
    créé avant « Ajouter ». Puis l'historique complet, depuis les derniers mouvements."""
    problems = watch(admin_page)
    work, _ids = _book(server, "Le Quai des essais")
    admin_page.goto(f"{server.base_url}/catalogue/notices/{work}/editions/nouvelle")
    admin_page.get_by_label("Éditeur", exact=True).fill("Éditions de la Jetée")
    admin_page.get_by_label("Année", exact=True).fill("2004")
    admin_page.get_by_role("button", name="Enregistrer et ajouter un exemplaire").click()
    expect(admin_page).to_have_url(re.compile(rf"/catalogue/notices/{work}\?ajout_edition=\d+#ajout-rapide$"))
    expect(admin_page.locator("#qa-edition option:checked")).to_contain_text("Jetée")
    expect(admin_page.locator("#exemplaires-livre .xc")).to_have_count(1)  # rien sans confirmation
    admin_page.locator("#ajout-rapide").get_by_role("button", name="Ajouter", exact=True).click()
    expect(admin_page.locator("#exemplaires-livre [role=status]")).to_contain_text("1 exemplaire ajouté")
    admin_page.get_by_role("link", name="Voir l’historique complet").click()
    expect(admin_page.locator("h1")).to_contain_text("Historique")
    expect(admin_page.get_by_text("Entrée au fonds").first).to_be_visible()
    assert problems == []


def test_missing_information_button_opens_the_assistant_search(admin_page: Page, server: Server) -> None:
    """Lot L12-I, proposition A : depuis le bloc Complétude, la recherche de l'assistant « Enrichir », sans « ⋯ »."""
    work = make_notice(server.settings, "Le Petit Prince", isbn="9782070612758", publisher="Galimard")
    admin_page.goto(f"{server.base_url}/catalogue/notices/{work}")
    admin_page.locator("#bloc-qualite").get_by_role("button", name="Chercher les informations manquantes").click()
    expect(admin_page.locator("#propositions")).to_be_visible()
    expect(admin_page.locator("h1")).to_contain_text("Enrichir un livre")
