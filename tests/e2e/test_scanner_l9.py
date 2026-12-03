# SPDX-License-Identifier: EUPL-1.2
"""Lot L9-A : correctif du scanner dans un vrai navigateur, avec une douchette HID simulée. Données inventées.

Le défaut reproduit (L9-A1) : avec deux touches finales (Tab puis Entrée, ou CR+LF), le premier envoi était abandonné
par le second, le champ vidé entre les deux, et le second partait avec un code vide : la fiche ne s'affichait jamais.
Ces parcours le vérifient partout où l'on scanne, ainsi que les échecs (réseau, serveur, session), qui gardent
désormais le code à l'écran avec « Réessayer ». Avec `BIBLYO_CAPTURES=<dossier>`, chaque étape est enregistrée."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Browser, Page, Route, expect

from .conftest import ADMIN, VOLUNTEER, Server, watch
from .test_labels_scan import _axe, _books, _capture, _context, _sql

pytestmark = pytest.mark.e2e
SCANNER_DELAY = 2  # ms entre deux caractères : une douchette USB rapide
# Douchette lente (Bluetooth) simulée : 55 ms demandés, que la page reçoit à 60-70 ms selon le moteur et la charge
# (Playwright ajoute 5 à 10 ms par touche, mesuré sur les trois moteurs) : trop lent pour le réglage standard (45 ms
# en moyenne au plus), au milieu de la plage du réglage lent (80 ms au plus). À 70 ms demandés, la page en recevait
# 75 à 80 : la lecture tombait au bord du seuil, et une machine chargée la faisait passer au-delà (A21).
SLOW_SCANNER_DELAY = 55
SUFFIXES = ("Enter", "Tab", "Tab+Enter", "Enter+Enter", "Enter+Tab")


def _read(page: Page, code: str, suffix: str = "Enter") -> None:
    page.keyboard.type(code, delay=SCANNER_DELAY)
    for key in suffix.split("+"):
        page.keyboard.press(key)


def _posts(page: Page, path: str) -> list[str]:
    """Les codes envoyés à `path`, dans l'ordre : un code vide serait le défaut L9."""
    sent: list[str] = []

    def on_request(request) -> None:
        if request.method == "POST" and request.url.endswith(path):
            fields = dict(item.split("=", 1) for item in (request.post_data or "").split("&") if "=" in item)
            sent.append(fields.get("code", fields.get("essai", "?")))

    page.on("request", on_request)
    return sent


def _csn_book(server: Server, prefix: str, code: str) -> int:
    (copy_id,) = _books(server, prefix, 1)
    _sql(server, "UPDATE copies SET barcode = ? WHERE id = ?", code, copy_id)
    return copy_id


def test_double_touche_finale_fenetre_page_et_lecture_partout(browser: Browser, server: Server) -> None:
    _csn_book(server, "Les Double Touche", "CSN900101")
    context = _context(browser, server)
    page = context.new_page()
    problems = watch(page)
    sent = _posts(page, "/scanner/identifier")
    page.goto(f"{server.base_url}/catalogue")
    page.evaluate("localStorage.setItem('biblyo.scanner.partout', 'oui')")
    dialog = page.locator("dialog#scanner")
    heading = "Les Double Touche 1"
    for suffix in SUFFIXES:
        # Fenêtre ouverte par le bouton permanent
        page.goto(f"{server.base_url}/catalogue")
        page.locator("[data-scan-open]").first.click()
        expect(page.locator("#scan-code")).to_be_focused()
        sent.clear()
        _read(page, "CSN900101", suffix)
        expect(dialog.get_by_role("heading", name=heading)).to_be_visible()
        expect(page.locator("#scan-code")).to_be_focused()
        expect(page.locator("#scan-code")).to_have_value("")
        assert sent == ["CSN900101"], (suffix, sent)
        # Page « Scanner »
        page.goto(f"{server.base_url}/scanner")
        expect(page.locator("#scan-page-code")).to_be_focused()  # WebKit : autofocus posé après le chargement
        sent.clear()
        _read(page, "CSN900101", suffix)
        expect(page.locator("#scan-page-resultat").get_by_role("heading", name=heading)).to_be_visible()
        expect(page.locator("#scan-page-code")).to_be_focused()
        assert sent == ["CSN900101"], (suffix, sent)
        # Lecture partout, hors de tout champ
        page.goto(f"{server.base_url}/catalogue")
        page.locator("h1").click()
        sent.clear()
        _read(page, "CSN900101", suffix)
        expect(dialog.get_by_role("heading", name=heading)).to_be_visible()
        expect(page.locator("#scan-code")).to_be_focused()
        assert sent == ["CSN900101"], (suffix, sent)
        page.wait_for_timeout(350)
        assert page.url.endswith("/catalogue"), suffix  # aucune touche finale n'a suivi un lien
    _capture(page, "l9-01-fiche-apres-tab-entree")
    for label in ("Prêter", "Ouvrir la fiche", "Voir la notice", "Modifier l’exemplaire", "Modifier la notice",
                  "Modifier l’état physique", "Changer le statut", "Ranger"):  # fmt: skip
        expect(dialog.get_by_role("link", name=label)).to_be_visible()
    assert _axe(page) == []
    assert problems == []
    context.close()


def test_scans_enchaines_et_meme_code_relu(browser: Browser, server: Server) -> None:
    _csn_book(server, "Enchaînés A", "CSN900201")
    _csn_book(server, "Enchaînés B", "CSN900202")
    context = _context(browser, server, VOLUNTEER)
    page = context.new_page()
    sent = _posts(page, "/scanner/identifier")
    page.goto(f"{server.base_url}/scanner")
    expect(page.locator("#scan-page-code")).to_be_focused()
    _read(page, "CSN900201", "Tab+Enter")
    _read(page, "CSN900202", "Tab+Enter")  # le livre suivant, aussitôt : il arrive entier
    result = page.locator("#scan-page-resultat")
    expect(result.get_by_role("heading", name="Enchaînés B 1")).to_be_visible()
    assert sent == ["CSN900201", "CSN900202"]
    _read(page, "CSN900202")  # douchette en mode continu : la même étiquette relue tout de suite
    expect(page.get_by_text("la seconde lecture est ignorée")).to_be_visible()
    assert sent == ["CSN900201", "CSN900202"]
    expect(result.get_by_role("heading", name="Enchaînés B 1")).to_be_visible()  # la fiche reste affichée
    context.close()


@pytest.mark.parametrize(
    ("failure", "message"),
    [("network", "le serveur ne répond pas"), (500, "Erreur du serveur"), (403, "la session a expiré"),
     (503, "maintenance")],
)  # fmt: skip
def test_un_echec_garde_le_code_et_propose_de_reessayer(browser: Browser, server: Server, failure, message) -> None:
    code = {"network": "CSN900300", 500: "CSN900301", 403: "CSN900302", 503: "CSN900303"}[failure]
    _csn_book(server, f"Échec {failure}", code)
    context = _context(browser, server, VOLUNTEER)
    page = context.new_page()

    def broken(route: Route) -> None:
        if failure == "network":
            route.abort("failed")
        else:
            route.fulfill(status=int(failure), body="<html><body>erreur</body></html>", content_type="text/html")

    page.route("**/scanner/identifier", broken)
    page.goto(f"{server.base_url}/scanner")
    expect(page.locator("#scan-page-code")).to_be_focused()
    _read(page, code)
    status = page.locator("#scan-page-etat")
    expect(status).to_contain_text(code)
    expect(status).to_contain_text(message)
    expect(status).to_have_attribute("role", "alert")
    if failure == 500:
        _capture(page, "l9-02-echec-serveur-code-garde")
        assert _axe(page) == []
    page.unroute("**/scanner/identifier")
    if failure == 403:  # session expirée ou page trop ancienne : on recharge, réessayer ne servirait à rien
        expect(status.get_by_role("button", name="Recharger la page")).to_be_visible()
        context.close()
        return
    status.get_by_role("button", name="Réessayer").click()
    expect(page.locator("#scan-page-resultat").get_by_role("heading", name=f"Échec {failure} 1")).to_be_visible()
    expect(status).to_be_hidden()
    context.close()


def test_comptoir_entree_puis_tab_garde_le_focus_et_n_ecrit_rien(browser: Browser, server: Server) -> None:
    copies = [_csn_book(server, "Comptoir L9", f"CSN90040{n}") for n in (1, 2)]
    from biblyo.core.db import Database
    from biblyo.modules.patrons import service as patrons
    from biblyo.modules.patrons.service import PersonInput, Registration

    database = Database(server.settings.database_path)
    person = PersonInput(first_name="Noé", last_name="Essai", category="adult", card_number="CARTE-L9",
                         email="noe@example.org", phone="0601020305")  # fmt: skip
    patrons.register(database, Registration(person=person, homonyms_confirmed=True), None)
    database.dispose()
    context = _context(browser, server, VOLUNTEER)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/comptoir")
    field = page.locator("#cp-saisie")
    expect(field).to_be_focused()
    _read(page, "CARTE-L9", "Enter+Tab")
    expect(page.get_by_text("Noé Essai").first).to_be_visible()
    expect(field).to_be_focused()
    _read(page, "CSN900401", "Enter+Tab")
    _read(page, "CSN900402", "Tab+Enter")
    confirm = page.get_by_role("button", name="Confirmer le prêt de 2 livres")
    expect(confirm).to_be_visible()
    expect(field).to_be_focused()  # le Tab final n'a pas emmené le focus sur « Confirmer »
    page.keyboard.press("Enter")  # une Entrée de plus (touche finale en trop) : toujours rien d'enregistré
    page.wait_for_timeout(300)
    marks = ",".join("?" * len(copies))
    query = f"SELECT COUNT(*) FROM loans WHERE copy_id IN ({marks})"  # noqa: S608
    assert _sql(server, query, *copies) == [(0,)]  # un scan seul n'écrit jamais un prêt
    _capture(page, "l9-03-comptoir-double-touche")
    confirm.click()
    expect(page.get_by_text("Prêt enregistré")).to_be_visible()
    assert _sql(server, query, *copies) == [(2,)]
    assert problems == []
    context.close()


def test_comptoir_echec_reseau_dit_le_code(browser: Browser, server: Server) -> None:
    _csn_book(server, "Comptoir réseau", "CSN900501")
    context = _context(browser, server, VOLUNTEER)
    page = context.new_page()
    page.route("**/comptoir/retours/scan", lambda route: route.abort("failed"))
    page.goto(f"{server.base_url}/comptoir/retours")
    expect(page.locator("#cp-saisie")).to_be_focused()
    _read(page, "CSN900501")
    status = page.locator("#cp-envoi")
    expect(status).to_contain_text("CSN900501")
    expect(status).to_contain_text("n’a pas été traité")
    page.unroute("**/comptoir/retours/scan")
    status.get_by_role("button", name="Réessayer").click()
    expect(page.get_by_text("Rien à rendre").first).to_be_visible()
    expect(status).to_be_hidden()
    context.close()


def test_inventaire_double_touche_finale(browser: Browser, server: Server) -> None:
    _csn_book(server, "Inventaire L9", "CSN900601")
    context = _context(browser, server, VOLUNTEER)
    page = context.new_page()
    sent = _posts(page, "/scanner/inventaire")
    page.goto(f"{server.base_url}/scanner/inventaire")
    expect(page.locator("#inventaire-code")).to_be_focused()
    _read(page, "CSN900601", "Tab+Enter")
    expect(page.get_by_text("Compté : « Inventaire L9 1 »")).to_be_visible()
    assert sent == ["CSN900601"]
    context.close()


def test_assistant_double_touche_et_cadence(browser: Browser, server: Server) -> None:
    context = _context(browser, server, VOLUNTEER)
    page = context.new_page()
    problems = watch(page)
    sent = _posts(page, "/scanner/douchette/essai")
    page.goto(f"{server.base_url}/scanner/douchette")
    field = page.locator("#essai")
    result = page.locator("#douchette-resultat")
    field.focus()
    _read(page, "BIBLYO-TEST", "Tab+Enter")
    expect(result.get_by_text("Douchette prête")).to_be_visible()
    expect(result.get_by_text("Deux touches finales reçues")).to_be_visible()
    expect(result.get_by_text("Cadence :")).to_be_visible()
    assert sent == ["BIBLYO-TEST"]
    _capture(page, "l9-04-assistant-double-touche")
    field.focus()
    _read(page, "AZQWM-0123456789")
    expect(result.get_by_text("Code d’essai du clavier lu sans erreur")).to_be_visible()
    for code in ("BIBLYO-TEST", "9782123456803", "BIBLYO-INCONNU"):  # trois lectures sans attendre
        _read(page, code, "Enter+Enter")
    expect(result.get_by_text("Code inconnu")).to_be_visible()
    assert sent[-3:] == ["BIBLYO-TEST", "9782123456803", "BIBLYO-INCONNU"] and "" not in sent
    expect(field).to_have_value("")
    assert _axe(page) == []
    assert problems == []
    context.close()


def test_codes_d_essai_a_imprimer(browser: Browser, server: Server) -> None:
    for width in (1440, 390):
        context = _context(browser, server, VOLUNTEER, width=width)
        page = context.new_page()
        page.goto(f"{server.base_url}/scanner/douchette/codes")
        expect(page.locator(".test-code svg")).to_have_count(4)
        overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        assert overflow <= 1, f"déborde de {overflow} px"
        if width == 1440:
            page.emulate_media(media="print")
            _capture(page, "l9-05-codes-d-essai-impression")
            # 0,5 mm par barre élémentaire, à l'impression : le code 128 d'essai mesure plus de 80 mm
            widest = page.evaluate(
                "Math.max(...[...document.querySelectorAll('.test-code svg')]"
                ".map(s => s.getBoundingClientRect().width))"
            )
            assert widest > 80 / 25.4 * 96, widest
        context.close()


def test_lecture_partout_douchette_lente(browser: Browser, server: Server) -> None:
    _csn_book(server, "Bluetooth lente", "CSN900701")
    context = _context(browser, server, ADMIN)
    page = context.new_page()
    sent = _posts(page, "/scanner/identifier")
    page.goto(f"{server.base_url}/catalogue")
    page.evaluate("localStorage.setItem('biblyo.scanner.partout', 'oui')")
    page.reload()
    page.locator("h1").click()
    page.keyboard.type("CSN900701", delay=SLOW_SCANNER_DELAY)  # trop lent pour le réglage standard
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    expect(page.locator("dialog#scanner")).to_be_hidden()
    assert sent == []  # ni lecture ni morceau de code envoyé
    page.goto(f"{server.base_url}/scanner/douchette")
    page.get_by_label("Douchette lente").check()
    expect(page.get_by_text("Douchette lente : réglage actif sur ce poste.")).to_be_visible()
    page.goto(f"{server.base_url}/catalogue")
    page.locator("h1").click()
    page.keyboard.type("CSN900701", delay=SLOW_SCANNER_DELAY)
    page.keyboard.press("Enter")
    expect(page.locator("dialog#scanner").get_by_role("heading", name="Bluetooth lente 1")).to_be_visible()
    assert sent == ["CSN900701"]  # le code entier, une seule fois
    context.close()


def _own_session(browser: Browser, server: Server, username: str, role: str):
    """Un compte et une session à part : les supprimer ne gêne aucun autre test."""
    from ..factories import make_user
    from .conftest import login

    make_user(server.settings, username, role)
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = context.new_page()
    login(page, server.base_url, username)
    user_id = _sql(server, "SELECT id FROM users WHERE username = ?", username)[0][0]
    return context, page, user_id


def test_session_expiree_le_code_reste_affiche(browser: Browser, server: Server) -> None:
    _csn_book(server, "Session expirée", "CSN900801")
    context, page, user_id = _own_session(browser, server, "expiration", "volunteer")
    page.goto(f"{server.base_url}/catalogue")
    page.locator("[data-scan-open]").first.click()
    expect(page.locator("#scan-code")).to_be_focused()
    _sql(server, "DELETE FROM sessions WHERE user_id = ?", user_id)  # la session expire pendant le service
    _read(page, "CSN900801", "Tab+Enter")
    status = page.locator("#scan-etat")
    expect(status).to_contain_text("la session a expiré")
    expect(status).to_contain_text("CSN900801")  # le code reste écrit
    assert page.url.endswith("/catalogue")  # pas de départ silencieux
    _capture(page, "l9-06-session-expiree")
    status.get_by_role("button", name="Recharger la page").click()
    expect(page).to_have_url(re.compile(r"/connexion\?suivant=/catalogue$"))  # la connexion, à la demande
    context.close()


def test_session_expiree_au_comptoir(browser: Browser, server: Server) -> None:
    _csn_book(server, "Comptoir expiré", "CSN900901")
    context, page, user_id = _own_session(browser, server, "expiration2", "volunteer")
    page.goto(f"{server.base_url}/comptoir/retours")
    expect(page.locator("#cp-saisie")).to_be_focused()
    _sql(server, "DELETE FROM sessions WHERE user_id = ?", user_id)
    _read(page, "CSN900901")
    expect(page.locator("#cp-envoi")).to_contain_text("la session a expiré")
    expect(page.locator("#cp-envoi")).to_contain_text("CSN900901")
    assert page.url.endswith("/comptoir/retours")
    context.close()


def test_deux_scans_rapides_rien_n_est_ecrit_deux_fois(browser: Browser, server: Server) -> None:
    copies = [_csn_book(server, "Rapide", f"CSN90100{n}") for n in (1, 2)]
    from biblyo.core.db import Database
    from biblyo.modules.patrons import service as patrons
    from biblyo.modules.patrons.service import PersonInput, Registration

    database = Database(server.settings.database_path)
    person = PersonInput(first_name="Ida", last_name="Essai", category="adult", card_number="CARTE-RAPIDE",
                         email="ida@example.org", phone="0601020307")  # fmt: skip
    patrons.register(database, Registration(person=person, homonyms_confirmed=True), None)
    database.dispose()
    context = _context(browser, server, VOLUNTEER)
    page = context.new_page()
    posts: list[str] = []
    page.on("request", lambda r: posts.append(r.url.split("/", 3)[-1]) if r.method == "POST" else None)
    # Fenêtre « Scanner » : deux lectures rapides du même livre, seule l'identification part
    page.goto(f"{server.base_url}/catalogue")
    page.locator("[data-scan-open]").first.click()
    expect(page.locator("#scan-code")).to_be_focused()
    _read(page, "CSN901001", "Tab+Enter")
    _read(page, "CSN901001", "Tab+Enter")
    expect(page.locator("#scan-resultat").get_by_role("heading", name="Rapide 1")).to_be_visible()
    assert posts == ["scanner/identifier"], posts
    # Comptoir : le même livre lu deux fois aussitôt n'entre qu'une fois, et rien n'est prêté sans « Confirmer »
    page.goto(f"{server.base_url}/comptoir")
    expect(page.locator("#cp-saisie")).to_be_focused()
    for code in ("CARTE-RAPIDE", "CSN901001", "CSN901001", "CSN901002", "CSN901002"):
        _read(page, code, "Enter+Enter")
    expect(page.get_by_role("button", name="Confirmer le prêt de 2 livres")).to_be_visible()
    marks = ",".join("?" * len(copies))
    assert _sql(server, f"SELECT COUNT(*) FROM loans WHERE copy_id IN ({marks})", *copies) == [(0,)]  # noqa: S608
    page.get_by_role("button", name="Confirmer le prêt de 2 livres").click()
    expect(page.get_by_role("heading", name="Prêt enregistré")).to_be_visible()
    assert _sql(server, f"SELECT COUNT(*) FROM loans WHERE copy_id IN ({marks})", *copies) == [(2,)]  # noqa: S608
    # Retours : deux lectures rapides du même livre, un seul retour
    page.goto(f"{server.base_url}/comptoir/retours")
    expect(page.locator("#cp-saisie")).to_be_focused()
    _read(page, "CSN901001", "Tab+Enter")
    _read(page, "CSN901001", "Tab+Enter")
    expect(page.get_by_text("Même code lu deux fois de suite").first).to_be_visible()
    page.wait_for_timeout(300)
    assert [post.split()[0] for post in posts].count("comptoir/retours/scan") == 1, posts  # la 2ᵉ lecture ne part pas
    returned = _sql(server, "SELECT COUNT(*) FROM loan_events e JOIN loans l ON l.id = e.loan_id"
                            " WHERE l.copy_id = ? AND e.kind = 'returned'", copies[0])  # fmt: skip
    assert returned == [(1,)]
    context.close()
