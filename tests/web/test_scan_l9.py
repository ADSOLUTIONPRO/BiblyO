# SPDX-License-Identifier: EUPL-1.2
"""Lot L9-A : correctif du scanner, côté serveur. Données inventées.

Défaut reproduit (L9-A1) : une douchette qui envoie deux touches finales (Tab puis Entrée, ou CR+LF) faisait partir une
seconde requête avec un code vide ; la fiche ne s'affichait pas. Le navigateur n'envoie plus de code vide ; s'il en
arrive un, le serveur le dit au lieu de répondre une page vide. L'assistant mesure la double touche finale et la
cadence, et un code d'essai du clavier vérifie lettres, chiffres et tiret."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from biblyo.core.identifiers import from_qwerty
from biblyo.modules.scan import diagnosis

from .test_scan import _book, _identify, _snapshot, database  # noqa: F401 : fixture

ROOT = Path(__file__).resolve().parents[2]


def _essai(browser, text, suffix="enter", **cadence):
    data = {"essai": text, "suffixe": suffix, "intervalle": "6", **cadence}
    response = browser.post("/scanner/douchette/essai", data=data, headers={"HX-Request": "true"})
    assert response.status_code == 200
    return response.text


def test_un_code_vide_est_dit_jamais_rendu_en_page_vide(client_as, settings, database):  # noqa: F811
    _book(settings, database)
    html = _identify(client_as("volunteer"), "")
    assert "Aucun code reçu" in html and "Configurer ma douchette" in html


def test_la_fiche_scannee_montre_tout_et_toutes_les_actions_permises(client_as, settings, database):  # noqa: F811
    work, (copy_id,) = _book(settings, database)
    before = _snapshot(settings)
    html = _identify(client_as("admin"), "EX-000001")
    for text in ("Le Lotus bleu", "Tintin", "tome 5", "EX-000001", "Inventaire", "Disponible", "Non rangé"):
        assert text in html, text
    for href in (
        f"/comptoir?exemplaire={copy_id}&amp;livre={work}",  # Prêter
        f'href="/exemplaires/{copy_id}"',  # Ouvrir la fiche
        f'href="/catalogue/notices/{work}"',  # Voir la notice
        f"/exemplaires/{copy_id}#titre-fiche",  # Modifier l'exemplaire, état physique
        f"/catalogue/notices/{work}?onglet=notice&amp;modifier=identification",  # Modifier la notice
        f"/catalogue/notices/{work}/enrichir",
        f"/exemplaires/{copy_id}#titre-statut",
        f"/exemplaires/{copy_id}/deplacer",
        f"/etiquettes/imprimer?exemplaire={copy_id}",
    ):
        assert href in html, href
    assert "Modifier l’état physique" in html and "Autres actions sur cet exemplaire" in html
    assert _snapshot(settings) == before  # identifier n'écrit toujours rien


def test_les_actions_supplementaires_suivent_les_droits(client_as, settings, database):  # noqa: F811
    _work, (copy_id,) = _book(settings, database)
    viewer = _identify(client_as("viewer"), "EX-000001")
    assert f'href="/exemplaires/{copy_id}"' in viewer and "Voir l’état physique" in viewer
    assert "Modifier la notice" not in viewer and "Modifier l’exemplaire" not in viewer
    assert "#titre-statut" not in viewer and "/comptoir?exemplaire" not in viewer
    volunteer = _identify(client_as("volunteer"), "EX-000001")
    assert "/comptoir?exemplaire" in volunteer and "Modifier l’état physique" in volunteer


def test_un_code_mal_transmis_est_suggere_jamais_applique(client_as, settings, database):  # noqa: F811
    _book(settings, database)
    browser = client_as("volunteer")
    before = _snapshot(settings)
    for received in ("]C1EX-000001", "EX-000001EX-000001"):  # préfixe de symbologie ; deux lectures collées
        html = _identify(browser, received)
        assert "Code inconnu" in html and "Chercher « EX-000001 »" in html, received
        assert "Le Lotus bleu" not in html  # rien n'est ouvert à la place de la personne
    assert "Chercher" not in _identify(browser, "EX-999999")
    assert _snapshot(settings) == before


def test_assistant_double_touche_finale(client_as, settings, database):  # noqa: F811
    browser = client_as("volunteer")
    html = _essai(browser, "BIBLYO-TEST", "tab+enter")
    assert "Douchette prête" in html and "Deux touches finales reçues : Tabulation puis entrée" in html
    assert "Suffixe : Entrée" in html  # le réglage conseillé
    assert "Douchette prête" in _essai(browser, "BIBLYO-TEST", "enter+enter")
    assert "Touche finale non mesurée" in _essai(browser, "BIBLYO-TEST", "enter+entrer")  # valeur inconnue : ignorée


def test_assistant_mesure_la_cadence(client_as, settings, database):  # noqa: F811
    browser = client_as("volunteer")
    fast = _essai(browser, "BIBLYO-TEST", intervalle="4", ecart_max="9", duree="40")
    assert "Cadence : 4 ms en moyenne entre deux caractères, 9 ms au plus ; code reçu en 40 ms." in fast
    assert "Assez rapide pour la lecture partout" in fast
    slow = _essai(browser, "BIBLYO-TEST", intervalle="50", ecart_max="100", duree="500")
    assert "Un peu lente" in slow and "Douchette lente" in slow
    tolerated = _essai(browser, "BIBLYO-TEST", intervalle="50", ecart_max="100", duree="500", lente="oui")
    assert "avec le réglage « douchette lente »" in tolerated
    hand = _essai(browser, "BIBLYO-TEST", intervalle="200", ecart_max="400", duree="2000")
    assert "Trop lente pour la lecture partout" in hand and "lentement" in hand


def test_assistant_code_d_essai_du_clavier(client_as, settings, database):  # noqa: F811
    browser = client_as("volunteer")
    good = _essai(browser, diagnosis.TEST_KEYS)
    assert "Douchette prête" in good and 'name="fait" value="clavier"' in good
    typed_in_qwerty = "QWAZ?)à&é\"'(§è!ç"  # ce qu'écrit une douchette QWERTY sur un poste AZERTY
    assert from_qwerty(typed_in_qwerty) == diagnosis.TEST_KEYS
    bad = _essai(browser, typed_in_qwerty)
    assert "Code non reconnu" in bad and "AZERTY" in bad and 'value="clavier"' not in bad
    other = _essai(browser, "AZQWM-0123456798")  # autre disposition : deux chiffres échangés
    assert "Code non reconnu" in other and "disposition du clavier" in other


def test_codes_d_essai_lisibles_a_l_ecran_et_a_imprimer(client_as, settings, database):  # noqa: F811
    for role in ("viewer", "volunteer"):  # sans droit d'impression d'étiquettes : une feuille A4 ordinaire suffit
        page = client_as(role).get("/scanner/douchette/codes")
        assert page.status_code == 200
        sizes = re.findall(r'<svg class="code-svg code-fixed" width="([\d.]+)mm"', page.text)
        assert len(sizes) == 4 and all(float(size) >= 50 for size in sizes), sizes
        assert diagnosis.TEST_KEYS in page.text and "BIBLYO-INCONNU" in page.text
    setup = client_as("volunteer").get("/scanner/douchette").text
    widths = [float(width) for width in re.findall(r'<svg class="code-svg code-fixed" width="([\d.]+)"', setup)]
    assert len(widths) == 4 and min(widths) >= 2 * 95  # au moins 2 pixels par barre élémentaire
    assert "/scanner/douchette/codes" in setup and "data-scan-slow-toggle" in setup


def test_les_seuils_de_lecture_partout_sont_les_memes_des_deux_cotes() -> None:
    script = (ROOT / "src/biblyo/static/js/components/scanner.js").read_text(encoding="utf-8")
    standard = re.search(r"var STANDARD = \{ gap: (\d+), average: (\d+),", script)
    slow = re.search(r"var SLOW = \{ gap: (\d+), average: (\d+),", script)
    assert standard and slow
    assert (int(standard[1]), int(standard[2])) == diagnosis.BURST_STANDARD
    assert (int(slow[1]), int(slow[2])) == diagnosis.BURST_SLOW


def test_les_formulaires_de_scan_ne_sont_plus_envoyes_par_htmx_sur_submit(client_as, settings, database):  # noqa: F811
    """Le code part du composant (pris à la touche finale) ; un `hx-post` sur le formulaire renverrait le champ vide."""
    _book(settings, database)
    browser = client_as("librarian")
    for path in ("/scanner", "/scanner/inventaire", "/scanner/douchette", "/catalogue"):
        page = browser.get(path).text
        for form in re.findall(r"<form[^>]*data-scan-(?:form|test)[^>]*>", page):
            assert "hx-post" not in form and "data-scan-target" in form, (path, form)
        assert "data-scan-status" in page or (path == "/catalogue" and 'id="scan-etat"' in page), path


def _codes(html: str) -> set[str]:
    """Les actions proposées par la fiche scannée, d'après le libellé exact de leur bouton."""
    labels = {
        "lend": "Prêter", "return": "Enregistrer le retour", "open": "Ouvrir la fiche", "notice": "Voir la notice",
        "edit": "Modifier l’exemplaire", "edit_notice": "Modifier la notice", "enrich": "Enrichir les informations",
        "status": "Changer le statut", "move": ("Ranger", "Déplacer"), "presence": "Vérifier sa présence",
        "label": "Imprimer son étiquette",
    }  # fmt: skip
    found = set()
    for code, label in labels.items():
        for text in (label,) if isinstance(label, str) else label:
            if f'<span class="lbl">{text}</span>' in html:
                found.add(code)
    return found


@pytest.mark.parametrize(
    ("status", "expected_absent"),
    [("available", {"return"}), ("in_repair", {"lend", "return"}), ("missing", {"lend", "return", "move"}),
     ("lost", {"lend", "return", "move"}), ("withdrawn", {"lend", "return", "move"})],
)  # fmt: skip
def test_actions_selon_le_statut(client_as, settings, database, status, expected_absent):  # noqa: F811
    from .test_scan import _execute

    _work, (copy_id,) = _book(settings, database)
    _execute(settings, "UPDATE copies SET status = ? WHERE id = ?", status, copy_id)
    html = _identify(client_as("admin"), "EX-000001")
    shown = _codes(html)
    assert not shown & expected_absent, (status, shown)
    assert {"open", "notice"} <= shown
    if status == "available":
        assert {"lend", "status", "move", "label"} <= shown


def test_actions_d_un_livre_en_pret_et_selon_les_roles(client_as, settings, database):  # noqa: F811
    from .test_circulation_counter import _adult, _form, _scan, _state

    _book(settings, database)
    _adult(database, card="CARTE-ROLES")
    librarian = client_as("librarian")
    html = _scan(librarian, _scan(librarian, None, "CARTE-ROLES"), "EX-000001")
    assert librarian.post("/comptoir/valider", data=_form(_state(html))).status_code == 200
    on_loan = _codes(_identify(librarian, "EX-000001"))
    assert "return" in on_loan and "lend" not in on_loan and "status" not in on_loan  # le statut attend le retour
    expected = {
        "viewer": ({"open", "notice"}, {"return", "lend", "edit", "edit_notice", "status", "move", "label", "enrich"}),
        "volunteer": ({"open", "notice", "return", "edit"}, {"edit_notice", "label", "status"}),
        "librarian": ({"return", "edit", "edit_notice", "enrich"}, {"lend"}),
    }
    for role, (present, absent) in expected.items():
        shown = _codes(_identify(client_as(role), "EX-000001"))
        assert present <= shown and not shown & absent, (role, shown)
