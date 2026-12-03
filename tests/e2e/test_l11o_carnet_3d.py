# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état en 3D (lot L11-O) dans un vrai navigateur, sur ordinateur et téléphone. Données et couvertures
inventées.

Le livre en 3D (rotation à la souris et au clavier, zoom, vues prédéfinies), la sélection de plusieurs parties et
d'ensembles complets, la déclaration en quatre étapes (anomalies, pages propres à chacune, gravité, suite, note), le dos
absent, la comparaison prêt / retour, « État vérifié, inchangé », les vues 2D et la liste, et le carnet ouvert depuis
« Tous les exemplaires » et depuis la fiche d'un tome. Avec `BIBLYO_CAPTURES=<dossier>`, chaque étape est enregistrée.
"""

from __future__ import annotations

import io
import os
import re
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from playwright.sync_api import Browser, Page, expect

from biblyo.core.db import Database
from biblyo.modules.catalogue import service as catalogue
from biblyo.modules.condition import service as condition

from ..factories import make_notice
from ..web.test_circulation_counter import _adult
from ..web.test_condition_service import _lend, _return
from .conftest import ADMIN, ENGINE, VOLUNTEER, Server, watch
from .test_labels_scan import _axe, _capture, _context, _sql

pytestmark = pytest.mark.e2e
EVERYTHING = condition.Actor(None, frozenset({"*"}))
CAPTURES = os.environ.get("BIBLYO_CAPTURES")


def _cover(color: tuple[int, int, int]) -> bytes:
    """Une couverture inventée : ciel, soleil, collines, un cartouche de titre. Aucune image réelle."""
    image = Image.new("RGB", (400, 560), color)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 330, 400, 560), fill=tuple(max(0, value - 50) for value in color))
    draw.ellipse((250, 90, 340, 180), fill=(246, 206, 92))
    draw.polygon([(0, 420), (120, 300), (240, 400), (400, 290), (400, 560), (0, 560)], fill=(64, 112, 70))
    draw.rectangle((30, 30, 370, 120), fill=(250, 246, 236))
    draw.rectangle((50, 52, 330, 76), fill=color)
    draw.rectangle((50, 88, 240, 100), fill=(90, 90, 90))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def _album(
    server: Server, title: str, *, series: str = "", volume: str = "", cover: bool = True, kind: str = "bd"
) -> int:
    """Un album inventé, avec une couverture inventée, et un exemplaire disponible au code CSN inventé."""
    work = make_notice(
        server.settings, title, document_type=kind, series=series, volume=volume, authors=("Lune Essai", "Pio Croquis"),
        publisher="Éditions de l’Essai", year="2019", isbn="9782000000013" if cover else "",
    )  # fmt: skip
    edition = _sql(server, "SELECT id FROM editions WHERE work_id = ? AND is_primary = 1", work)[0][0]
    database = Database(server.settings.database_path)
    try:
        if cover:
            catalogue.set_cover(database, edition, _cover((58, 104, 160)), server.settings.media_dir, None)
        (copy_id,) = catalogue.add_copies(database, edition, 1, "", None)
    finally:
        database.dispose()
    _sql(server, "UPDATE copies SET status = 'available', barcode = ? WHERE id = ?", f"CSN8{copy_id:05d}", copy_id)
    return copy_id


def _first_report(server: Server, copy_id: int) -> None:
    """Un premier constat validé, sans anomalie : le livre a été regardé, en bon état."""
    database = Database(server.settings.database_path)
    try:
        report = condition.open_draft(database, copy_id, "initial", EVERYTHING)
        condition.set_summary(database, report, EVERYTHING, overall="good")
        condition.validate(database, report, EVERYTHING)
    finally:
        database.dispose()


def _still(page: Page) -> None:
    page.evaluate("() => Promise.all(document.getAnimations().map((animation) => animation.finished))")


def _shot(page: Page, name: str) -> None:
    """Une capture une fois le livre immobile (rotation et ouverture sont animées), la page remise en haut : l'en-tête
    collant reste à sa place dans la capture pleine page."""
    if not CAPTURES:
        return
    page.evaluate("() => window.scrollTo(0, 0)")
    _still(page)
    _capture(page, name)


def _shot_window(page: Page, name: str) -> None:
    """Une capture de la fenêtre du carnet (comptoir, retours), remise en haut : le livre et les premières étapes."""
    if not CAPTURES:
        return
    page.locator("#etat-dialogue .modal-b").evaluate("(element) => { element.scrollTop = 0; }")
    _still(page)
    folder = Path(CAPTURES)
    folder.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(folder / f"{name}.png"), full_page=False, caret="initial")


def _animation(page: Page, name: str, steps: int = 24) -> None:
    """Une démonstration animée (images successives du livre qui pivote au clavier, 15° par image), assemblée ensuite
    en WebP animé. Seulement quand on demande les captures."""
    if not CAPTURES:
        return
    folder = Path(CAPTURES)
    folder.mkdir(parents=True, exist_ok=True)
    stage = page.locator("[data-b3-stage]")
    stage.evaluate("(element) => element.scrollIntoView({ block: 'center' })")
    stage.focus()
    for index in range(steps):
        _still(page)
        page.locator("[data-b3-pan='3d']").screenshot(path=str(folder / f"{name}-{index:02d}.png"))
        page.keyboard.press("ArrowRight")
    _still(page)


def _choose(page: Page, *zones: str) -> None:
    for zone in zones:
        page.locator(f'.b3-part[data-zone="{zone}"]').first.click()


def _corner(page: Page, zone: str) -> None:
    """Un coin (triangle) : cliqué à l'intérieur de sa pointe, le livre vu de face et centré à l'écran."""
    page.locator("[data-b3-stage]").evaluate("(element) => element.scrollIntoView({ block: 'center' })")
    part = page.locator(f'.b3-part[data-zone="{zone}"]')
    box = part.bounding_box()
    assert box is not None
    tip_x = 0.82 if zone.startswith("front") else 0.18
    tip_y = 0.82 if zone.endswith("bottom") else 0.18
    part.click(position={"x": box["width"] * tip_x, "y": box["height"] * tip_y})


def _defect(scope, code: str, pages: str = "", *, severity: str = "", follow_up: str = "", note: str = "") -> None:
    """Cocher une anomalie, puis remplir sa carte (étape 3) : pages, gravité, suite, note — propres à elle."""
    row = scope.locator(f'[data-dz-defect="{code}"]').first
    if not row.is_visible():
        scope.locator(".dz-more summary").first.click()
    row.locator("input[name=anomalies]").check()
    card = scope.locator(f'[data-dz-card="{code}"]').first
    expect(card).to_be_visible()
    if pages:
        card.locator("input[name^=pages_]").fill(pages)
    if severity:
        card.get_by_role("radio", name=severity, exact=True).check()
    if follow_up:
        card.get_by_role("radio", name=follow_up, exact=True).check()
    if note:
        card.get_by_label("Note (facultatif)").fill(note)


def _zones(scope, *codes: str) -> None:
    """Choisir des parties par l'onglet « Liste » (la même vérité que le livre et les vues 2D)."""
    scope.get_by_role("tab", name="Liste", exact=True).click()
    for code in codes:
        scope.locator(f'input[name=zones][value="{code}"]').check()


def _no_overflow(page: Page) -> None:
    width = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert width <= 1, f"la page déborde de {width} px"


def test_carnet_3d_plusieurs_parties_plusieurs_pages_puis_validation(browser: Browser, server: Server) -> None:
    copy_id = _album(server, "Les Voyages de Mirelle", series="Les Voyages de Mirelle", volume="3")
    _first_report(server, copy_id)
    context = _context(browser, server, ADMIN)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/exemplaires/{copy_id}/etat")
    expect(page.get_by_role("heading", name="Les Voyages de Mirelle", level=2)).to_be_visible()
    expect(page.get_by_role("tab", name="Vue interactive")).to_have_attribute("aria-selected", "true")
    expect(page.locator("[data-b3-stage]")).to_be_visible()
    expect(page.locator(".b3-cover")).to_have_attribute("src", re.compile(r"^/medias/.+-v\.webp$"))
    _shot(page, "l11o-01-carnet-3d")
    # Plusieurs parties à la fois : la première de couverture sur le livre, deux ensembles complets d'un geste
    _choose(page, "front_cover")
    page.locator("[data-b3-set='spine_all']").click()
    page.locator("[data-b3-set='pages_all']").click()
    expect(page.locator(".dz-chip")).to_have_count(3)
    expect(page.locator('.b3-part[data-zone="spine_head"]')).to_have_class(re.compile(r"\bis-grp\b"))
    expect(page.locator('.b3-part[data-zone="front_cover"]')).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".b3-call").first).to_be_visible()
    _shot(page, "l11o-02-selection-multiple")
    _animation(page, "l11o-anim")  # démonstration : le livre pivote, les parties choisies restent désignées
    # Les anomalies, avec leurs pages propres ; gravité, suite, note
    # Trois anomalies différentes, chacune avec sa gravité, ses pages, sa suite et sa note
    _defect(page, "spine.missing", severity="Important", follow_up="Réparable", note="Vu au rangement, rayon jeunesse.")
    _defect(page, "pages.tear", "12, 13, 47", severity="Léger")
    _defect(page, "pages.missing", "88-91", severity="Important")
    summary = page.locator("[data-dz-sum]")
    expect(summary).to_contain_text("3 anomalies seront enregistrées")
    expect(summary).to_contain_text("p. 12, 13, 47")
    expect(summary).to_contain_text("Rien ne sera déclaré sur : Première de couverture")
    expect(page.locator("[data-dz-submit]")).to_have_text("Enregistrer les 3 anomalies")
    _shot(page, "l11o-03-formulaire-quatre-etapes")
    assert _axe(page) == []
    expect(summary).to_contain_text("Important · Réparable")
    expect(summary).to_contain_text("Léger · p. 12, 13, 47")
    page.locator("[data-dz-submit]").click()
    expect(page.get_by_text("Anomalies ajoutées au constat en cours")).to_be_visible()
    found = (
        "SELECT f.zone, f.defect_code, f.page, f.severity, f.follow_up FROM condition_findings f"
        " JOIN condition_reports r ON r.id = f.report_id WHERE r.status = 'draft' AND r.copy_id = ?"
    )  # ce livre seul : la base des parcours est partagée
    assert sorted(_sql(server, found, copy_id)) == [
        ("pages_all", "pages.missing", "88–91", "major", None),
        ("pages_all", "pages.tear", "12, 13, 47", "minor", None),
        ("spine_all", "spine.missing", None, "major", "repair_possible"),
    ]  # aucune sur la première de couverture : aucune anomalie cochée ne la concerne
    # Le constat en brouillon : le livre en 3D montre les repères, le dos absent, la liste dit les pages
    expect(page.locator(".b3.is-spine-missing")).to_have_count(1)
    expect(page.locator(".b3-pin")).not_to_have_count(0)
    draft = _sql(server, "SELECT id FROM condition_reports WHERE status = 'draft' AND copy_id = ?", copy_id)[0][0]
    expect(page.locator(f"#anomalies-{draft}")).to_contain_text("p. 88–91")
    page.locator("[data-b3-zoom='1']").click()
    expect(page.locator("[data-b3-pct]")).to_have_text("115 %")
    _shot(page, "l11o-04-dos-absent-et-reperes")
    page.locator("[data-b3-view='dos']").click()
    expect(page.locator("[data-b3-view='dos']")).to_have_attribute("aria-pressed", "true")
    _shot(page, "l11o-04b-dos-absent-de-face")
    page.get_by_role("button", name="Valider le constat").click()
    expect(page.get_by_text("Constat validé. Il ne se modifie plus")).to_be_visible()
    # « Réparable » est devenu une décision d'entretien, au nom de la personne, liée au constat
    care = "SELECT action, report_id IS NOT NULL FROM copy_care_decisions WHERE copy_id = ?"
    assert _sql(server, care, copy_id) == [("repair_possible", 1)]
    expect(page.locator(".b3.is-spine-missing")).to_have_count(1)
    _shot(page, "l11o-05-carnet-apres-validation")
    assert _axe(page) == []
    assert problems == []
    context.close()


def test_livre_3d_au_clavier_zoom_vues_et_onglets(browser: Browser, server: Server) -> None:
    copy_id = _album(server, "Le Phare des Brumes", cover=False, kind="livre")
    context = _context(browser, server, ADMIN)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/exemplaires/{copy_id}/etat")
    stage = page.locator("[data-b3-stage]")
    root = page.locator("[data-b3]").first
    stage.focus()
    before = root.evaluate("(element) => element.style.getPropertyValue('--ry')")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    expect(root).not_to_have_js_property("style", None)
    assert root.evaluate("(element) => element.style.getPropertyValue('--ry')") != before
    page.keyboard.press("+")
    expect(page.locator("[data-b3-pct]")).to_have_text("115 %")
    page.get_by_role("button", name="Réduire").click()
    page.get_by_role("button", name="Réduire").click()
    expect(page.locator("[data-b3-pct]")).to_have_text("90 %")
    page.get_by_role("button", name="Réinitialiser").click()
    expect(page.locator("[data-b3-pct]")).to_have_text("100 %")
    page.locator("[data-b3-view='ouvert']").click()
    expect(root).to_have_class(re.compile(r"\bis-open\b"))
    # Une partie choisie au clavier : Entrée sur le contre-plat (visible, livre ouvert)
    page.locator('.b3-part[data-zone="front_endpaper"]').focus()
    page.keyboard.press("Enter")
    expect(page.locator(".dz-chip")).to_have_count(1)
    # Une partie cachée qui reçoit le focus : le livre se tourne vers elle
    page.locator('.b3-part[data-zone="back_cover"]').focus()
    expect(page.locator("[data-b3-view='quatrieme']")).to_have_attribute("aria-pressed", "true")
    # Les onglets : vues 2D (une zone y coche la même case), puis la liste
    page.get_by_role("tab", name="Zones").click()
    page.locator('[data-b3-pan="2d"] .bz[data-zone="front_cover"][data-position="top_right"]').click()
    expect(page.locator('input[name=zones][value="front_cover"]')).to_be_checked()
    expect(page.locator('input[name="position_front_cover"]')).to_have_value("top_right")
    _shot(page, "l11o-06-vues-2d")
    tab = page.get_by_role("tab", name="Zones")
    tab.focus()
    page.keyboard.press("ArrowRight")
    expect(page.get_by_role("tab", name="Liste")).to_be_focused()
    expect(page.get_by_role("checkbox", name="Contre-plat et garde avant")).to_be_checked()
    page.get_by_role("checkbox", name="Toutes les tranches").check()
    expect(page.locator(".dz-chip")).to_have_count(3)
    _shot(page, "l11o-07-liste")
    # « Coin corné » ne concerne aucune des parties choisies : le récapitulatif le dit, le serveur le refuse
    _defect(page, "corner.dog_ear")
    expect(page.locator("[data-dz-sum]")).to_contain_text("ne concerne aucune des parties retenues")
    page.locator("[data-dz-submit]").click()
    expect(page.locator("#erreurs")).to_be_focused()
    expect(page.locator("#erreurs")).to_contain_text("ne concerne aucune des parties choisies")
    expect(page.locator('input[name=zones][value="edges_all"]')).to_be_checked()  # rien de perdu
    assert _sql(server, "SELECT COUNT(*) FROM condition_reports WHERE copy_id = ?", copy_id) == [(0,)]
    assert _axe(page) == []
    assert problems == []
    context.close()


def test_comparaison_pret_retour_et_etat_verifie_inchange(browser: Browser, server: Server) -> None:
    copy_id = _album(server, "La Cité des Lanternes", series="La Cité des Lanternes", volume="1")
    other = _album(server, "La Cité des Lanternes 2", cover=False)
    _first_report(server, copy_id)
    context = _context(browser, server, ADMIN)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/exemplaires/{other}/etat")
    expect(page.get_by_text("Aucun prêt dont l’état a été constaté")).to_be_visible()
    expect(page.get_by_role("button", name="État vérifié, inchangé")).to_have_count(0)  # jamais constaté
    # Un vrai prêt, contrôlé au départ et au retour (services du comptoir), à une lectrice inventée
    database = Database(server.settings.database_path)
    try:
        patron = _adult(database, card="CARTE-3D")
        _lend(database, patron, [copy_id], {copy_id: "unchanged"})
        _return(database, copy_id, "unchanged")
    finally:
        database.dispose()
    page.goto(f"{server.base_url}/exemplaires/{copy_id}/etat")
    comparison = page.locator("section", has=page.get_by_role("heading", name="Comparaison des états"))
    expect(comparison).to_contain_text("État au prêt")
    expect(comparison).to_contain_text("Aucun changement")
    expect(comparison).to_contain_text("prêt n°")
    _shot(page, "l11o-09-comparaison-pret-retour")
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="État vérifié, inchangé").click()
    expect(page.get_by_text("État vérifié, inchangé : le contrôle est enregistré et validé.")).to_be_visible()
    kinds = "SELECT kind, status, unchanged FROM condition_reports WHERE copy_id = ? ORDER BY id"
    assert _sql(server, kinds, copy_id)[-1] == ("inspection", "validated", 1)
    count = len(_sql(server, kinds, copy_id))
    # Refusé dans la boîte de confirmation : rien n'est enregistré
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.get_by_role("button", name="État vérifié, inchangé").click()
    assert len(_sql(server, kinds, copy_id)) == count
    assert problems == []
    context.close()


def test_carnet_3d_au_telephone(browser: Browser, server: Server) -> None:
    copy_id = _album(server, "Le Jardin d’Orage", series="Le Jardin d’Orage", volume="2")
    options = {"viewport": {"width": 390, "height": 844}, "has_touch": True, "device_scale_factor": 2}
    if ENGINE != "firefox":
        options["is_mobile"] = True
    context = browser.new_context(storage_state=server.storage[VOLUNTEER], **options)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/exemplaires/{copy_id}/etat")
    expect(page.locator("[data-b3-stage]")).to_be_visible()
    _no_overflow(page)
    page.locator("[data-b3-set='spine_all']").click()
    page.locator("[data-b3-view='face']").click()
    page.evaluate("() => Promise.all(document.getAnimations().map((animation) => animation.finished))")
    _corner(page, "front_corner_bottom")
    expect(page.locator(".dz-chip")).to_have_count(2)
    _defect(page, "spine.missing")
    _defect(page, "corner.dog_ear")
    expect(page.locator("[data-dz-sum]")).to_contain_text("2 anomalies seront enregistrées")
    _no_overflow(page)
    _shot(page, "l11o-08-telephone")
    page.locator("[data-dz-submit]").click()
    expect(page.get_by_text("Anomalies ajoutées au constat en cours")).to_be_visible()
    _no_overflow(page)
    found = (
        "SELECT f.zone, f.defect_code FROM condition_findings f JOIN condition_reports r ON r.id = f.report_id"
        " WHERE r.copy_id = ? ORDER BY f.zone"
    )
    assert _sql(server, found, copy_id) == [("front_corner_bottom", "corner.dog_ear"), ("spine_all", "spine.missing")]
    assert problems == []
    context.close()


def test_carnet_ouvert_depuis_les_exemplaires_et_depuis_la_fiche_du_tome(browser: Browser, server: Server) -> None:
    copy_id = _album(server, "Les Îles Basses", series="Les Îles Basses", volume="4")
    context = _context(browser, server, ADMIN)
    page = context.new_page()
    problems = watch(page)
    # Depuis « Tous les exemplaires » : le carnet de la ligne, puis retour à la liste
    page.goto(f"{server.base_url}/catalogue/exemplaires")
    page.locator(f'a[href^="/exemplaires/{copy_id}/etat?retour="]').first.click()
    expect(page).to_have_url(re.compile(rf"/exemplaires/{copy_id}/etat\?retour="))
    expect(page.locator("[data-b3-stage]")).to_be_visible()
    page.locator("[data-b3-set='edges_all']").click()
    _defect(page, "edges.dirt")
    page.locator("[data-dz-submit]").click()
    expect(page.get_by_text("Anomalies ajoutées au constat en cours")).to_be_visible()
    page.get_by_role("link", name="Carnet de l’exemplaire").click()
    page.get_by_role("link", name="Retour à la liste").click()
    expect(page).to_have_url(re.compile(r"/catalogue/exemplaires"))
    # Depuis la fiche du tome (notice), son exemplaire, puis le carnet
    work = _sql(server, "SELECT e.work_id FROM copies c JOIN editions e ON e.id = c.edition_id WHERE c.id = ?", copy_id)
    page.goto(f"{server.base_url}/catalogue/notices/{work[0][0]}?onglet=exemplaires")
    page.locator(f'a[href="/exemplaires/{copy_id}"]').first.click()
    expect(page).to_have_url(re.compile(rf"/exemplaires/{copy_id}$"))
    page.get_by_role("link", name=re.compile("Carnet d’état", re.I)).first.click()
    expect(page).to_have_url(re.compile(rf"/exemplaires/{copy_id}/etat"))
    page.get_by_role("link", name="Retour au livre").click()
    expect(page).to_have_url(re.compile(rf"/exemplaires/{copy_id}($|\?)"))
    assert problems == []
    context.close()


def test_controle_rapide_au_pret_puis_controle_detaille_au_retour(browser: Browser, server: Server) -> None:
    """Le comptoir prend les composants du carnet : au prêt, le contrôle rapide « État vérifié, inchangé » (validé à
    la confirmation du prêt) ; au retour, le contrôle détaillé dans la fenêtre — livre en 3D, déclaration de plusieurs
    anomalies aux gravités et pages différentes — puis la comparaison avant / après."""
    from .test_condition import _reader, _scan, _set_modes

    copy_id = _album(server, "Le Grenier aux Lucioles", series="Le Grenier aux Lucioles", volume="1")
    code = _sql(server, "SELECT barcode FROM copies WHERE id = ?", copy_id)[0][0]
    _first_report(server, copy_id)
    _reader(server, "CARTE-L11O")
    context = _context(browser, server, ADMIN)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/comptoir")
    expect(page.locator("#cp-saisie")).to_be_focused()
    _scan(page, "CARTE-L11O")
    expect(page.get_by_text("Lina Essai").first).to_be_visible()
    _scan(page, code)
    line = page.locator(".cond-line").first
    expect(line.get_by_role("button", name="Contrôle détaillé")).to_be_visible()
    line.get_by_role("button", name="État vérifié, inchangé").click()
    expect(page.locator(".cond-line.is-done")).to_contain_text("validé à la confirmation du prêt")
    _shot(page, "l11o-11-pret-controle-rapide")
    page.get_by_role("button", name="Confirmer le prêt du livre").click()
    expect(page.get_by_role("heading", name="Prêt enregistré")).to_be_visible()
    linked = (
        "SELECT r.kind, r.status, r.unchanged FROM condition_reports r JOIN loans l ON l.id = r.loan_id"
        " WHERE l.copy_id = ?"
    )
    assert _sql(server, linked, copy_id) == [("departure", "validated", 1)]
    _set_modes(server, "proposed", "required")
    try:
        page.goto(f"{server.base_url}/comptoir/retours")
        expect(page.locator("#cp-saisie")).to_be_focused()
        _scan(page, code)
        panel = page.locator(".cond-return")
        expect(panel.get_by_role("button", name="État vérifié, inchangé")).to_be_visible()
        expect(panel.locator("[data-b3-stage]")).to_be_visible()  # l'état au départ, sur le livre en 3D
        panel.get_by_role("button", name="Contrôle détaillé").click()
        dialog = page.locator("dialog#etat-dialogue")
        expect(dialog).to_be_visible()
        expect(dialog.locator("[data-b3-stage]")).to_be_visible()
        _zones(dialog, "spine_all", "pages_all")
        _defect(dialog, "spine.missing", severity="Important", follow_up="Réparable")
        _defect(dialog, "pages.tear", "12", severity="Léger")
        _defect(dialog, "pages.missing", "47", severity="Important")
        expect(dialog.locator("[data-dz-sum]")).to_contain_text("3 anomalies seront enregistrées")
        dialog.get_by_role("tab", name="Vue interactive").click()
        expect(dialog.locator(".b3-call").first).to_be_visible()  # les parties choisies, reliées au livre
        _shot_window(page, "l11o-12-retour-controle-detaille")
        dialog.locator("[data-dz-submit]").click()
        expect(dialog.get_by_text("3 anomalies ajoutées au constat en cours")).to_be_visible()
        expect(dialog.locator(".cond-item")).to_have_count(3)
        expect(dialog.locator(".b3-pin")).not_to_have_count(0)
        assert _axe(page) == []
        dialog.get_by_role("button", name="Enregistrer le retour avec ce constat").click()
        expect(dialog).to_be_hidden()
        expect(page.get_by_text("Anomalies nouvelles ou aggravées constatées au retour du prêt")).to_be_visible()
    finally:
        _set_modes(server, "proposed", "proposed")
    back = (
        "SELECT f.defect_code, f.page, f.severity, f.follow_up FROM condition_findings f JOIN condition_reports r"
        " ON r.id = f.report_id WHERE r.copy_id = ? AND r.kind = 'return' ORDER BY f.defect_code"
    )
    assert _sql(server, back, copy_id) == [
        ("pages.missing", "47", "major", None),
        ("pages.tear", "12", "minor", None),
        ("spine.missing", None, "major", "repair_possible"),
    ]
    # Avant / après : la carte du carnet compare le départ et le retour de ce prêt
    page.goto(f"{server.base_url}/exemplaires/{copy_id}/etat")
    comparison = page.locator("section", has=page.get_by_role("heading", name="Comparaison des états"))
    expect(comparison).to_contain_text("3 anomalie(s) nouvelle(s) ou aggravée(s)")
    _shot(page, "l11o-13-comparaison-avant-apres")
    assert problems == []
    context.close()


def test_gestes_tactiles_pincer_pivoter_toucher_deux_fois(browser: Browser, server: Server) -> None:
    """Au doigt : un doigt fait pivoter le livre, deux doigts le zooment, deux tapes sur le fond le recentrent ; un
    toucher bref sur une partie la choisit ; sur le livre, la page ne défile pas (pas de conflit de gestes)."""
    copy_id = _album(server, "Les Phares du Nord", series="Les Phares du Nord", volume="2")
    options = {"viewport": {"width": 390, "height": 844}, "has_touch": True, "device_scale_factor": 2}
    if ENGINE != "firefox":
        options["is_mobile"] = True
    context = browser.new_context(storage_state=server.storage[ADMIN], **options)
    page = context.new_page()
    problems = watch(page)
    page.goto(f"{server.base_url}/exemplaires/{copy_id}/etat")
    stage = page.locator("[data-b3-stage]")
    stage.evaluate("(element) => element.scrollIntoView({ block: 'center' })")
    assert stage.evaluate("(element) => getComputedStyle(element).touchAction") == "none"
    root = page.locator("[data-b3]").first
    box = stage.bounding_box()
    assert box is not None
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    def touch(kind: str, pointer: int, at_x: float, at_y: float) -> None:
        pressed = 0 if kind == "pointerup" else 1
        init = {"pointerId": pointer, "pointerType": "touch", "isPrimary": pointer == 1, "clientX": at_x,
                "clientY": at_y, "button": 0, "buttons": pressed, "bubbles": True}  # fmt: skip
        stage.dispatch_event(kind, init)

    # Deux doigts qui s'écartent : zoom de 100 à 150 %
    touch("pointerdown", 1, x - 60, y)
    touch("pointerdown", 2, x + 60, y)
    touch("pointermove", 2, x + 120, y)
    touch("pointerup", 2, x + 120, y)
    touch("pointerup", 1, x - 60, y)
    expect(page.locator("[data-b3-pct]")).to_have_text("150 %")
    # Un doigt qui glisse : le livre pivote
    before = root.evaluate("(element) => element.style.getPropertyValue('--ry')")
    touch("pointerdown", 3, x, y)
    touch("pointermove", 3, x + 80, y + 10)
    touch("pointerup", 3, x + 80, y + 10)
    assert root.evaluate("(element) => element.style.getPropertyValue('--ry')") != before
    _shot(page, "l11o-14-telephone-gestes")
    # Deux tapes rapides sur le fond : recentré (vue 3/4, 100 %)
    corner_x, corner_y = box["x"] + 12, box["y"] + 12
    for _tap in range(2):
        touch("pointerdown", 4, corner_x, corner_y)
        touch("pointerup", 4, corner_x, corner_y)
    expect(page.locator("[data-b3-pct]")).to_have_text("100 %")
    expect(page.locator("[data-b3-view='trois-quarts']")).to_have_attribute("aria-pressed", "true")
    # Un toucher bref sur une partie la choisit (et ne fait pas pivoter le livre)
    page.locator("[data-b3-view='face']").click()
    page.evaluate("() => Promise.all(document.getAnimations().map((animation) => animation.finished))")
    cover = page.locator('.b3-part[data-zone="front_cover"]').bounding_box()
    assert cover is not None
    page.touchscreen.tap(cover["x"] + cover["width"] / 2, cover["y"] + cover["height"] / 2)
    expect(page.locator('.b3-part[data-zone="front_cover"]')).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".dz-chip")).to_have_count(1)
    _no_overflow(page)
    assert problems == []
    context.close()
