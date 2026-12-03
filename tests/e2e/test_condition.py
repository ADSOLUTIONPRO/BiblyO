# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état (lot L9-B) dans un vrai navigateur, sur ordinateur et téléphone. Données inventées.

Le livre illustré (zones cliquables et au clavier, repères), le constat de départ préparé dans la fenêtre du comptoir
puis validé avec le prêt, la comparaison au retour en contrôle obligatoire, l'accessibilité et la largeur du téléphone.
Avec `BIBLYO_CAPTURES=<dossier>`, chaque étape est enregistrée en image."""

from __future__ import annotations

import pytest
from playwright.sync_api import Browser, Page, expect

from biblyo.core.db import Database
from biblyo.modules.condition import service as condition

from .conftest import ADMIN, VOLUNTEER, Server, watch
from .test_l11o_carnet_3d import _defect, _zones
from .test_labels_scan import _axe, _books, _capture, _context, _sql

pytestmark = pytest.mark.e2e


def _book(server: Server, title: str, code: str) -> int:
    (copy_id,) = _books(server, title, 1)
    _sql(server, "UPDATE copies SET barcode = ? WHERE id = ?", code, copy_id)
    return copy_id


def _reader(server: Server, card: str) -> None:
    from biblyo.modules.patrons import service as patrons
    from biblyo.modules.patrons.service import PersonInput, Registration

    database = Database(server.settings.database_path)
    person = PersonInput(first_name="Lina", last_name="Essai", category="adult", card_number=card,
                         email="lina@example.org", phone="0601020306")  # fmt: skip
    patrons.register(database, Registration(person=person, homonyms_confirmed=True), None)
    database.dispose()


def _set_modes(server: Server, departure: str, back: str) -> None:
    database = Database(server.settings.database_path)
    condition.set_check_modes(database, departure, back, condition.Actor(None, frozenset({"*"})))
    database.dispose()


def _declare_page(
    page: Page, zone: str, position: str, code: str, severity: str = "Modéré", view: str = ""
) -> None:
    """Page entière du constat (lot L11-O) : la partie choisie sur une vue 2D (onglet « Zones », position précise
    comprise), l'anomalie cochée dans la déclaration en quatre étapes, sa gravité, puis l'enregistrement."""
    page.get_by_role("tab", name="Zones", exact=True).click()
    views = page.locator('[data-b3-pan="2d"]')
    if view:
        views.get_by_role("tab", name=view, exact=True).click()
    views.locator(f'.bz[data-zone="{zone}"][data-position="{position}"]').first.click()
    row = page.locator(f'[data-dz-defect="{code}"]').first
    if not row.is_visible():
        page.locator(".dz-more summary").first.click()
    row.locator("input[name=anomalies]").check()
    page.locator(f'[data-dz-card="{code}"]').get_by_role("radio", name=severity, exact=True).check()
    page.locator("[data-dz-submit]").click()
    expect(page.locator("[data-cond-notice]")).to_contain_text("au constat en cours")


def test_premier_constat_sur_le_livre_illustre(browser: Browser, server: Server) -> None:
    copy_id = _book(server, "Carnet illustré", "CSN700001")
    context = _context(browser, server, ADMIN)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/exemplaires/{copy_id}/etat")
    expect(page.get_by_text("Aucun constat d’état pour cet exemplaire")).to_be_visible()
    page.get_by_role("button", name="Faire le premier constat").click()
    # Depuis L11-O, la page entière du constat montre le livre en 3D et la déclaration en quatre étapes ; les vues 2D
    # du lot L9 sont sous l'onglet « Zones » (les fenêtres du comptoir et des retours gardent l'éditeur L9).
    expect(page.get_by_role("tab", name="Vue interactive")).to_have_attribute("aria-selected", "true")
    _capture(page, "l9b-01-editeur-vierge")
    _declare_page(page, "front_cover", "top_right", "cover.scratch")
    expect(page.locator(".cond-item").first).to_contain_text("Rayure")
    expect(page.locator('[data-b3-pan="2d"] .bm-moderate')).to_have_count(1)  # le repère sur le dessin 2D
    expect(page.locator(".b3-pin")).to_have_count(1)  # et sur le livre en 3D
    assert _sql(server, "SELECT position FROM condition_findings ORDER BY id DESC LIMIT 1") == [("top_right",)]
    # Au clavier : dans les vues 2D, flèche droite jusqu'au dos, puis une zone choisie par Entrée
    page.get_by_role("tab", name="Zones", exact=True).click()
    views = page.locator('[data-b3-pan="2d"]')
    views.get_by_role("tab", name="Première de couverture").focus()
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    expect(views.get_by_role("tab", name="Dos", exact=True)).to_be_focused()
    zone = views.locator('.bz[data-zone="spine"][data-position="middle"]')
    zone.focus()
    page.keyboard.press("Enter")
    expect(page.locator('input[name=zones][value="spine"]')).to_be_checked()
    page.locator(".dz-more summary").first.click()
    page.locator('[data-dz-defect="spine.crack"] input[name=anomalies]').check()
    page.locator("[data-dz-submit]").click()
    expect(page.locator(".cond-item")).to_have_count(2)
    page.get_by_label("Très bon", exact=True).check()
    page.get_by_role("button", name="Enregistrer l’état général").click()
    _capture(page, "l9b-02-editeur-deux-anomalies")
    assert _axe(page) == []
    page.get_by_role("button", name="Valider le constat").click()
    # Le message de validation ; depuis L11, le carnet porte aussi un badge « Constat validé »
    expect(page.get_by_text("Constat validé. Il ne se modifie plus")).to_be_visible()
    expect(page.locator(".cond-timeline li")).to_have_count(1)
    _capture(page, "l9b-03-carnet-de-l-exemplaire")
    assert _axe(page) == []
    assert problems == []
    context.close()


def test_depart_au_comptoir_constat_prepare_puis_pret(browser: Browser, server: Server) -> None:
    copy_id = _book(server, "Au départ", "CSN700101")
    _reader(server, "CARTE-ETAT")
    context = _context(browser, server, VOLUNTEER)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/comptoir")
    field = page.locator("#cp-saisie")
    expect(field).to_be_focused()
    page.keyboard.type("CARTE-ETAT", delay=2)
    page.keyboard.press("Enter")
    expect(page.get_by_text("Lina Essai").first).to_be_visible()
    page.keyboard.type("CSN700101", delay=2)
    page.keyboard.press("Enter")
    expect(page.get_by_text("Aucun constat d’état")).to_be_visible()
    page.get_by_role("button", name="Contrôle détaillé").click()
    dialog = page.locator("dialog#etat-dialogue")
    expect(dialog).to_be_visible()
    # Depuis L11-O, la fenêtre du comptoir prend le même éditeur que la page d'un constat (livre en 3D, déclaration)
    _zones(dialog, "front_corner_bottom")
    _defect(dialog, "corner.dog_ear", severity="Léger")
    dialog.locator("[data-dz-submit]").click()
    expect(dialog.locator(".cond-item")).to_have_count(1)
    _capture(page, "l9b-04-comptoir-fenetre-constat")
    assert _axe(page) == []
    dialog.get_by_role("button", name="Garder ce constat pour le prêt").click()
    expect(dialog).to_be_hidden()
    expect(page.get_by_text("Constat préparé : 1 anomalie")).to_be_visible()
    _capture(page, "l9b-05-comptoir-constat-garde")
    page.get_by_role("button", name="Confirmer le prêt du livre").click()
    expect(page.get_by_role("heading", name="Prêt enregistré")).to_be_visible()
    linked = "SELECT r.status, l.copy_id FROM condition_reports r JOIN loans l ON l.id = r.loan_id WHERE l.copy_id = ?"
    assert _sql(server, linked, copy_id) == [("validated", copy_id)]  # ce livre seul : la base est partagée
    assert problems == []
    context.close()


def test_retour_obligatoire_comparaison_et_modification(browser: Browser, server: Server) -> None:
    copy_id = _book(server, "Au retour", "CSN700201")
    _reader(server, "CARTE-RET")
    context = _context(browser, server, ADMIN)
    page = context.new_page()
    problems = watch(page)
    # Un constat initial, puis un prêt « État vérifié, inchangé »
    page.goto(f"{server.base_url}/exemplaires/{copy_id}/etat")
    page.get_by_role("button", name="Faire le premier constat").click()
    _declare_page(page, "front_cover", "center", "cover.stain", "Léger")
    page.get_by_role("button", name="Valider le constat").click()
    page.goto(f"{server.base_url}/comptoir")
    expect(page.locator("#cp-saisie")).to_be_focused()
    for code in ("CARTE-RET", "CSN700201"):
        page.keyboard.type(code, delay=2)
        page.keyboard.press("Enter")
        page.wait_for_timeout(300)
    page.get_by_role("button", name="État vérifié, inchangé").click()
    expect(page.locator(".cond-line.is-done")).to_be_visible()
    page.get_by_role("button", name="Confirmer le prêt du livre").click()
    expect(page.get_by_role("heading", name="Prêt enregistré")).to_be_visible()
    _set_modes(server, "proposed", "required")
    page.goto(f"{server.base_url}/comptoir/retours")
    expect(page.locator("#cp-saisie")).to_be_focused()
    page.keyboard.type("CSN700201", delay=2)
    page.keyboard.press("Enter")
    panel = page.locator(".cond-return")
    expect(panel.get_by_text("Constat de départ du prêt")).to_be_visible()
    expect(panel.get_by_role("button", name="État vérifié, inchangé")).to_be_visible()
    active = "SELECT COUNT(*) FROM loans WHERE returned_at IS NULL AND copy_id = ?"
    assert _sql(server, active, copy_id) == [(1,)]  # pas encore rendu
    _capture(page, "l9b-06-retour-comparaison")
    assert _axe(page) == []
    panel.get_by_role("button", name="Contrôle détaillé").click()
    dialog = page.locator("dialog#etat-dialogue")
    expect(dialog).to_be_visible()
    dialog.locator("select[name=evolution]").first.select_option("worsened")
    expect(dialog.locator(".cond-item.is-new")).to_have_count(1)
    _zones(dialog, "page_right")
    _defect(dialog, "pages.tear", severity="Important")
    dialog.locator("[data-dz-submit]").click()
    expect(dialog.locator(".cond-item")).to_have_count(2)
    _capture(page, "l9b-07-retour-modification")
    dialog.get_by_role("button", name="Enregistrer le retour avec ce constat").click()
    expect(dialog).to_be_hidden()
    expect(page.get_by_text("Anomalies nouvelles ou aggravées constatées au retour du prêt")).to_be_visible()
    _capture(page, "l9b-08-retour-enregistre")
    assert _sql(server, active, copy_id) == [(0,)]
    page.goto(f"{server.base_url}/exemplaires/{copy_id}/etat")
    expect(page.locator(".cond-timeline li")).to_have_count(3)
    _capture(page, "l9b-09-chronologie")
    assert problems == []
    context.close()


@pytest.mark.parametrize("what", ["carnet", "editeur"])
def test_telephone(browser: Browser, server: Server, what: str) -> None:
    copy_id = _book(server, f"Téléphone {what}", f"CSN7003{len(what):02d}")
    context = _context(browser, server, ADMIN, width=390)
    page = context.new_page()
    page.goto(f"{server.base_url}/exemplaires/{copy_id}/etat")
    if what == "editeur":
        page.get_by_role("button", name="Faire le premier constat").click()
        page.locator('.b3-part[data-zone="front_cover"]').click()
        expect(page.locator(".dz-chip")).to_have_count(1)
        expect(page.locator("input[type=file][capture=environment]")).to_have_count(1)  # appareil photo du téléphone
    page.wait_for_load_state("networkidle")
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    culprits = page.evaluate(
        "[...document.querySelectorAll('main *')].filter(e => e.getBoundingClientRect().right > innerWidth + 1)"
        ".slice(0, 5).map(e => e.tagName + '.' + e.className + ' ' + Math.round(e.getBoundingClientRect().right))"
    )
    assert overflow <= 1, f"{what} déborde de {overflow} px : {culprits}"
    _capture(page, f"l9b-tel-{what}")
    context.close()


def _scan(page: Page, code: str, suffix: str = "Enter") -> None:
    page.keyboard.type(code, delay=2)
    for key in suffix.split("+"):
        page.keyboard.press(key)


def test_parcours_complet_sur_telephone(browser: Browser, server: Server) -> None:
    """Sur un téléphone (390 px) : la fiche scannée mène au carnet ; départ au comptoir avec une anomalie déclarée
    du doigt ; retour obligatoire avec comparaison et repères distincts."""
    copy_id = _book(server, "Au téléphone", "CSN700401")
    _reader(server, "CARTE-TEL")
    context = browser.new_context(storage_state=server.storage[ADMIN], viewport={"width": 390, "height": 844},
                                  has_touch=True)  # fmt: skip
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/scanner")
    expect(page.locator("#scan-page-code")).to_be_focused()
    _scan(page, "CSN700401", "Tab+Enter")
    result = page.locator("#scan-page-resultat")
    expect(result.get_by_text("aucun constat d’état")).to_be_visible()
    _capture(page, "l9b-tel-01-fiche-scannee")
    result.get_by_role("link", name="Modifier l’état physique").click()
    expect(page.get_by_role("heading", name="Carnet d’état", level=1)).to_be_visible()
    page.goto(f"{server.base_url}/comptoir")
    expect(page.locator("#cp-saisie")).to_be_focused()
    _scan(page, "CARTE-TEL")
    expect(page.get_by_text("Lina Essai").first).to_be_visible()
    _scan(page, "CSN700401")
    page.get_by_role("button", name="Contrôle détaillé").click()
    dialog = page.locator("dialog#etat-dialogue")
    expect(dialog).to_be_visible()
    dialog.locator('.b3-part[data-zone="front_cover"]').tap()  # du doigt, sur le livre en 3D
    expect(dialog.locator(".dz-chip")).to_have_count(1)
    _defect(dialog, "cover.crease", severity="Léger")
    dialog.locator("[data-dz-submit]").click()
    expect(dialog.locator(".cond-item")).to_have_count(1)
    _capture(page, "l9b-tel-02-comptoir-anomalie")
    dialog.get_by_role("button", name="Garder ce constat pour le prêt").click()
    expect(page.get_by_text("Constat préparé : 1 anomalie")).to_be_visible()
    page.get_by_role("button", name="Confirmer le prêt du livre").click()
    expect(page.get_by_role("heading", name="Prêt enregistré")).to_be_visible()
    _set_modes(server, "required", "required")
    try:
        page.goto(f"{server.base_url}/comptoir/retours")
        expect(page.locator("#cp-saisie")).to_be_focused()
        _scan(page, "CSN700401")
        panel = page.locator(".cond-return")
        expect(panel.get_by_role("button", name="État vérifié, inchangé")).to_be_visible()
        _capture(page, "l9b-tel-03-retour-comparaison")
        panel.get_by_role("button", name="Contrôle détaillé").click()
        expect(dialog).to_be_visible()
        dialog.locator("select[name=evolution]").first.select_option("worsened")
        expect(dialog.locator(".b3-pin .bm-worsened")).to_have_count(1)  # triangle sur le livre : aggravée
        _zones(dialog, "spine")
        _defect(dialog, "spine.crack", severity="Modéré")
        dialog.locator("[data-dz-submit]").click()
        expect(dialog.locator(".cond-item")).to_have_count(2)
        _capture(page, "l9b-tel-04-retour-reperes")
        dialog.get_by_role("button", name="Enregistrer le retour avec ce constat").click()
        expect(page.get_by_text("Anomalies nouvelles ou aggravées constatées au retour du prêt")).to_be_visible()
        _capture(page, "l9b-tel-05-retour-enregistre")
        overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        assert overflow <= 1, f"déborde de {overflow} px"
    finally:
        _set_modes(server, "proposed", "proposed")
    assert copy_id and problems == []
    context.close()


def test_retour_d_un_ancien_pret_etat_initial_non_documente(browser: Browser, server: Server) -> None:
    from biblyo.modules.circulation import rules, service
    from biblyo.modules.circulation.service import Actor, LendItem, LendRequest

    copy_id = _book(server, "Ancien prêt", "CSN700501")
    _reader(server, "CARTE-ANC")
    database = Database(server.settings.database_path)
    patron = _sql(server, "SELECT patron_id FROM patron_cards WHERE number = 'CARTE-ANC'")[0][0]
    service.lend(database, LendRequest(patron, (LendItem(copy_id),), rules.MODE_SELF),
                 Actor(None, frozenset({rules.LEND})))  # avant le carnet : aucun constat de départ  # fmt: skip
    database.dispose()
    _set_modes(server, "required", "required")
    try:
        context = _context(browser, server, VOLUNTEER)
        page = context.new_page()
        page.goto(f"{server.base_url}/comptoir/retours")
        expect(page.locator("#cp-saisie")).to_be_focused()
        _scan(page, "CSN700501")
        panel = page.locator(".cond-return")
        expect(panel.get_by_text("État initial non documenté")).to_be_visible()
        expect(panel.get_by_role("button", name="État vérifié, inchangé")).to_have_count(0)
        _capture(page, "l9b-10-retour-etat-initial-non-documente")
        assert _axe(page) == []
        panel.get_by_role("button", name="Aucune anomalie visible").click()
        expect(page.get_by_text("Constat de retour du prêt")).to_be_visible()  # « … — État initial non documenté »
        assert _sql(server, "SELECT initial_undocumented FROM condition_reports WHERE copy_id = ?", copy_id) == [(1,)]
        context.close()
    finally:
        _set_modes(server, "proposed", "proposed")


def test_remarque_proposee_puis_validee(browser: Browser, server: Server) -> None:
    from ..factories import make_user
    from .conftest import login

    copy_id = _book(server, "Remarque", "CSN700601")
    make_user(server.settings, "bibliothecaire-l9", "librarian")
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    login(page, server.base_url, "bibliothecaire-l9")
    page.goto(f"{server.base_url}/exemplaires/{copy_id}/etat")
    page.get_by_role("button", name="Faire le premier constat").click()
    page.locator('.b3-part[data-zone="front_cover"]').click()
    page.get_by_text("L’anomalie n’est pas dans la liste ? Proposer une remarque").click()
    page.get_by_label("Ce que vous voyez").fill("Étiquette de prix collée")
    page.get_by_role("button", name="Ajouter la remarque").click()
    found = page.get_by_label("Anomalies de ce constat").get_by_text("Étiquette de prix collée (remarque, en attente")
    expect(found).to_be_visible()
    _capture(page, "l9b-11-remarque-proposee")
    context.close()
    admin = _context(browser, server, ADMIN).new_page()
    admin.goto(f"{server.base_url}/etat/referentiel")
    expect(admin.get_by_role("heading", name="Propositions à valider")).to_be_visible()
    expect(admin.get_by_role("heading", name="Conservation des photos")).to_be_visible()
    _capture(admin, "l9b-12-referentiel-propositions-conservation")
    assert _axe(admin) == []
    admin.get_by_role("button", name="Valider").first.click()
    expect(admin.get_by_text("Référentiel des anomalies mis à jour")).to_be_visible()
    status = _sql(server, "SELECT status FROM condition_defect_types WHERE label = 'Étiquette de prix collée'")
    assert status == [("active",)]
    admin.context.close()
