#!/usr/bin/env python3
# SPDX-License-Identifier: EUPL-1.2
"""Campagne de captures et mesure des parcours de la mission L12 (phase A, audit ergonomique).

Rejoue dans un vrai navigateur (Chromium) les écrans et les opérations courantes de biblyO, sur l'instance de recette
fictive préparée par `scripts/audit_l12_instance.py`, sur ordinateur, tablette et téléphone. Chaque étape est capturée
et mesurée : clics, champs saisis, pages chargées, formulaires remplis, fenêtres ouvertes, champs visibles, défilement
nécessaire pour atteindre la commande, tailles réelles des caractères.

L'instance préparée n'est jamais modifiée : chaque passage (écrans, puis parcours de chaque appareil) travaille sur une
copie neuve de ses données, servie par un serveur local lancé ici. Aucun appel réseau : l'enrichissement lit les
réponses enregistrées des tests.

Usage (depuis le dépôt) :
  uv run --frozen python scripts/audit_l12_captures.py --instance <dossier préparé> --sortie <dossier>
  … --appareils ordinateur,telephone --seulement parcours --filtre J05
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import traceback
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image
from playwright.sync_api import BrowserContext, Locator, Page, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeout

DEPOT = Path(__file__).resolve().parents[1]
FIXTURES = DEPOT / "tests" / "fixtures" / "sources" / "enregistrees"
PROGRAM = "from biblyo.cli import main; main()"
ADMIN = "recette-admin"

APPAREILS: dict[str, dict[str, Any]] = {
    "ordinateur": {"viewport": {"width": 1440, "height": 900}, "device_scale_factor": 1},
    "tablette": {"viewport": {"width": 820, "height": 1180}, "device_scale_factor": 2, "has_touch": True,
                 "is_mobile": True},
    "telephone": {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "has_touch": True,
                  "is_mobile": True},
}  # fmt: skip
#: Un WebP ne dépasse pas 16 383 px de côté : une page de téléphone très longue est réduite pour tenir.
WEBP_MAX = 16000

MESURE_JS = """(needles) => {
  const visible = (el) => {
    if (!el) return false;
    const style = getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none') return false;
    const box = el.getBoundingClientRect();
    return box.width > 1 && box.height > 1;
  };
  const roots = [...document.querySelectorAll('main, dialog[open]')];
  const all = (selector) => [...new Set(roots.flatMap((root) => [...root.querySelectorAll(selector)]))];
  const onScreen = (el) => { const box = el.getBoundingClientRect(); return box.bottom > 0 && box.top < innerHeight; };
  const fields = all(
    'input:not([type=hidden]):not([type=submit]):not([type=button]):not([type=search]), select, textarea'
  ).filter(visible);
  const commands = all('a[href], button, summary, [role=button]').filter(visible);
  const sizes = {};
  const seen = new Set();
  let total = 0;
  for (const root of roots) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      if (seen.has(node)) continue;
      seen.add(node);
      const text = node.textContent.replace(/\\s+/g, ' ').trim();
      if (!text) continue;
      const el = node.parentElement;
      if (!el || el.closest('svg, script, style, template') || !visible(el)) continue;
      const size = parseFloat(getComputedStyle(el).fontSize);
      const key = (Math.round(size * 2) / 2).toFixed(1);
      sizes[key] = (sizes[key] || 0) + text.length;
      total += text.length;
    }
  }
  const text = roots.map((root) => root.innerText).join('\\n');
  const mentions = {};
  for (const needle of needles) {
    if (!needle) continue;
    let count = 0, at = 0;
    while ((at = text.indexOf(needle, at)) !== -1) { count++; at += needle.length; }
    mentions[needle] = count;
  }
  return {
    hauteur: document.documentElement.scrollHeight, fenetre: innerHeight, largeur: innerWidth,
    debordement: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    champs: fields.length, champs_ecran: fields.filter(onScreen).length,
    commandes: commands.length, commandes_ecran: commands.filter(onScreen).length,
    fenetres: document.querySelectorAll('dialog[open]').length,
    tailles: sizes, caracteres: total, mentions,
  };
}"""

FINIR_ANIMATIONS = (
    "() => document.getAnimations()"
    ".filter((item) => item.effect && Number.isFinite(item.effect.getComputedTiming().endTime))"
    ".forEach((item) => item.finish())"
)


def slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


def stats_polices(tailles: dict[str, int]) -> dict[str, Any]:
    """Répartition des caractères visibles par taille de police calculée (px), pondérée par le nombre de caractères."""
    total = sum(tailles.values()) or 1
    ordered = sorted((float(size), count) for size, count in tailles.items())
    cumulative, median = 0, 0.0
    for size, count in ordered:
        cumulative += count
        if cumulative >= total / 2:
            median = size
            break

    def share(predicate: Callable[[float], bool]) -> float:
        return round(100 * sum(count for size, count in ordered if predicate(size)) / total, 1)

    return {
        "min": ordered[0][0] if ordered else 0,
        "mediane": median,
        "moins_de_12": share(lambda size: size < 12),
        "moins_de_14": share(lambda size: size < 14),
        "moins_de_16": share(lambda size: size < 16),
        "au_moins_16": share(lambda size: size >= 16),
    }


# --- Serveur sur une copie des données --------------------------------------------------------------------------------
@dataclass
class Serveur:
    racine: Path
    adresse: str
    processus: subprocess.Popen

    def arreter(self) -> None:
        self.processus.terminate()
        try:
            self.processus.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.processus.kill()


def demarrer(instance: Path, travail: Path, preparer: Callable[[Path], None] | None = None) -> Serveur:
    if travail.exists():
        shutil.rmtree(travail)
    travail.mkdir(parents=True)
    shutil.copytree(instance / "data", travail / "data")
    (travail / "sauvegardes").mkdir()
    if preparer is not None:
        preparer(travail / "data")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    adresse = f"http://127.0.0.1:{port}"
    environment = {
        **os.environ,
        "BIBLYO_ENV": "development",
        "BIBLYO_DATA_DIR": str(travail / "data"),
        "BIBLYO_BACKUP_DIR": str(travail / "sauvegardes"),
        "BIBLYO_BASE_URL": adresse,
        "BIBLYO_ENRICHMENT_FIXTURES": str(FIXTURES),
    }
    journal = (travail / "serveur.log").open("w")
    processus = subprocess.Popen(
        [sys.executable, "-c", PROGRAM, "serve", "--host", "127.0.0.1", "--port", str(port)],
        env=environment,
        stdout=journal,
        stderr=subprocess.STDOUT,
    )
    limite = time.monotonic() + 30
    while time.monotonic() < limite:
        try:
            urllib.request.urlopen(f"{adresse}/sante", timeout=1)
            return Serveur(travail, adresse, processus)
        except urllib.error.HTTPError:
            return Serveur(travail, adresse, processus)
        except OSError:
            time.sleep(0.2)
    processus.terminate()
    raise RuntimeError(f"Le serveur de recette ne répond pas : {travail / 'serveur.log'}")


def sql(base: Path, requete: str, *params: Any) -> list[tuple]:
    connexion = sqlite3.connect(base / "biblyo.sqlite")
    try:
        lignes = connexion.execute(requete, params).fetchall()
        connexion.commit()
        return lignes
    finally:
        connexion.close()


# --- Campagne ---------------------------------------------------------------------------------------------------------
@dataclass
class Campagne:
    instance: Path
    sortie: Path
    description: dict[str, Any]
    ecrans: list[dict[str, Any]] = field(default_factory=list)
    parcours: list[dict[str, Any]] = field(default_factory=list)
    erreurs: list[str] = field(default_factory=list)

    @property
    def ids(self) -> dict[str, Any]:
        return self.description["ids"]

    @property
    def mot_de_passe(self) -> str:
        return self.description["comptes"][ADMIN]

    def contexte(self, navigateur: Any, serveur: Serveur, appareil: str) -> BrowserContext:
        options = dict(APPAREILS[appareil])
        contexte = navigateur.new_context(locale="fr-FR", timezone_id="Europe/Paris", **options)
        page = contexte.new_page()
        page.goto(f"{serveur.adresse}/connexion")
        page.fill("#identifiant", ADMIN)
        page.fill("#mot_de_passe", self.mot_de_passe)
        page.click("button[type=submit]")
        page.wait_for_url(f"{serveur.adresse}/")
        page.close()
        return contexte

    def image(self, page: Page, chemin: Path, *, pleine: bool, cible: Locator | None = None) -> tuple[int, int]:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        stabiliser(page)
        if cible is not None:
            donnees = cible.screenshot(animations="disabled", caret="initial")
        else:
            donnees = page.screenshot(full_page=pleine, animations="disabled", caret="initial")
        image = Image.open(io.BytesIO(donnees))
        if image.height > WEBP_MAX:
            ratio = WEBP_MAX / image.height
            image = image.resize((max(1, int(image.width * ratio)), WEBP_MAX), Image.Resampling.LANCZOS)
        image.save(chemin, "WEBP", quality=80, method=5)
        return image.size

    def mesurer(self, page: Page, mentions: list[str] | None = None) -> dict[str, Any]:
        mesures = page.evaluate(MESURE_JS, mentions or [])
        mesures["polices"] = stats_polices(mesures.pop("tailles"))
        return mesures


def stabiliser(page: Page) -> None:
    # Une requête longue (aperçu, recherche) n'empêche pas la capture.
    with contextlib.suppress(PlaywrightTimeout):
        page.wait_for_load_state("networkidle", timeout=8000)
    page.evaluate("() => document.fonts.ready.then(() => true)")
    page.evaluate(FINIR_ANIMATIONS)
    page.wait_for_timeout(120)


# --- Écrans -----------------------------------------------------------------------------------------------------------
@dataclass
class Ecran:
    ident: str
    groupe: str
    titre: str
    document: str
    chemin: str | Callable[[Campagne], str]
    appareils: tuple[str, ...] = ("ordinateur",)
    action: Callable[[Page, Campagne], Locator | None] | None = None
    pleine: bool = True
    mentions: Callable[[Campagne], list[str]] | None = None
    note: str = ""


def run_ecrans(campagne: Campagne, navigateur: Any, appareils: list[str], filtre: str) -> None:
    for appareil in appareils:
        serveur = demarrer(
            campagne.instance,
            campagne.sortie / "travail" / f"ecrans-{appareil}",
            lambda data: sans_code(campagne, data),
        )
        try:
            contexte = campagne.contexte(navigateur, serveur, appareil)
            for ecran in ECRANS:
                if appareil not in ecran.appareils or (filtre and not ecran.ident.startswith(filtre)):
                    continue
                page = contexte.new_page()
                page.on("dialog", lambda dialog: dialog.accept())
                chemin = ecran.chemin(campagne) if callable(ecran.chemin) else ecran.chemin
                nom = f"{ecran.ident}-{slug(ecran.titre)}"
                fichier = campagne.sortie / "captures" / "avant" / appareil / f"{nom}.webp"
                try:
                    page.goto(serveur.adresse + chemin)
                    stabiliser(page)
                    cible = ecran.action(page, campagne) if ecran.action else None
                    stabiliser(page)
                    mesures = campagne.mesurer(page, ecran.mentions(campagne) if ecran.mentions else None)
                    taille = campagne.image(page, fichier, pleine=ecran.pleine, cible=cible)
                    campagne.ecrans.append({
                        "id": ecran.ident, "groupe": ecran.groupe, "titre": ecran.titre, "document": ecran.document,
                        "appareil": appareil, "url": page.url.replace(serveur.adresse, ""), "note": ecran.note,
                        "fichier": str(fichier.relative_to(campagne.sortie)), "taille": taille, "mesures": mesures,
                    })  # fmt: skip
                    print(f"  écran {appareil} {nom}", flush=True)
                except Exception as exc:
                    campagne.erreurs.append(f"écran {appareil} {nom} : {exc}")
                    print(f"  ÉCHEC écran {appareil} {nom} : {exc}", flush=True)
                    traceback.print_exc()
                finally:
                    page.close()
            contexte.close()
        finally:
            serveur.arreter()


def sans_code(campagne: Campagne, data: Path) -> None:
    """Un exemplaire sans code-barres (comme avant l'étiquetage) pour montrer l'attribution du code."""
    dernier = campagne.ids["plusieurs_editions"]["copies"][-1]
    sql(data, "UPDATE copies SET barcode = NULL WHERE id = ?", dernier)


def _onglet(nom: str) -> Callable[[Page, Campagne], None]:
    def action(page: Page, _campagne: Campagne) -> None:
        page.get_by_role("navigation", name="Parties de la fiche").get_by_role("link", name=re.compile(nom)).click()

    return action


def _section(selecteur: str) -> Callable[[Page, Campagne], Locator]:
    def action(page: Page, _campagne: Campagne) -> Locator:
        cible = page.locator(selecteur).first
        cible.scroll_into_view_if_needed()
        return cible

    return action


def _annee_directe(page: Page, _campagne: Campagne) -> Locator:
    page.get_by_title("Modifier « Année »").click()
    page.locator("#dx-annee").fill("2019")
    cible = page.locator("#sec-publication")
    cible.scroll_into_view_if_needed()
    return cible


def _filtres(page: Page, _campagne: Campagne) -> None:
    page.locator("summary", has_text="Recherche avancée").first.click()
    resume = page.locator("summary", has_text="Filtres avancés")
    if resume.count():
        resume.first.click()


def _ajout_exemplaire(page: Page, _campagne: Campagne) -> Locator:
    cible = page.locator("#ajout-exemplaire")
    cible.scroll_into_view_if_needed()
    return cible


def _plusieurs_exemplaires(page: Page, _campagne: Campagne) -> None:
    page.locator("#quantite").fill("3")
    page.get_by_role("button", name="Ajouter", exact=True).click()
    page.wait_for_load_state("networkidle")


def _apercu_etiquette(page: Page, _campagne: Campagne) -> None:
    page.get_by_role("button", name="Voir l’aperçu").click()
    page.wait_for_load_state("networkidle")


def _declaration(page: Page, _campagne: Campagne) -> None:
    page.locator("[data-b3-set='pages_all']").click()
    ligne = page.locator('[data-dz-defect="pages.tear"]').first
    ligne.locator("input[name=anomalies]").check()
    carte = page.locator('[data-dz-card="pages.tear"]').first
    carte.locator("input[name^=pages_]").fill("24, 25")
    carte.get_by_role("radio", name="Léger", exact=True).check()


def _constat_brouillon(campagne: Campagne) -> str:
    return f"/exemplaires/{campagne.ids['serie']['tomes']['3']['copies'][0]}/etat"


def _valider_brouillon(page: Page, _campagne: Campagne) -> None:
    page.get_by_role("link", name=re.compile("le reprendre")).first.click()
    page.wait_for_load_state("networkidle")


def _historique(page: Page, _campagne: Campagne) -> Locator:
    cible = page.locator("section", has=page.locator("#carnet-histoire")).first
    cible.scroll_into_view_if_needed()
    return cible


def _tome_suivant(page: Page, _campagne: Campagne) -> None:
    page.locator("[data-tome-nav='next']").first.click()
    page.wait_for_load_state("networkidle")


def _lot(page: Page, _campagne: Campagne) -> None:
    cases = page.locator('input[data-sel][form="selection-lot"]')
    for index in range(3):
        cases.nth(index).check()
    page.locator("#selection-lot").get_by_role("button", name="Catégories").click()
    page.locator("#lot-categories input[value=ajouter]").check()
    page.fill("#lot-in-categories", "Sélection du mois")
    page.get_by_role("button", name="Voir l’aperçu").click()
    page.wait_for_load_state("networkidle")


def _comptoir_lecteur(page: Page, _campagne: Campagne) -> None:
    page.locator("#cp-lecteurs").get_by_role("button", name=re.compile("Lina Essai")).first.click()
    page.wait_for_load_state("networkidle")


def _retour_fenetre(page: Page, _campagne: Campagne) -> None:
    page.get_by_role("button", name="Enregistrer le retour").first.click()
    page.wait_for_timeout(400)


def _enrichir(page: Page, _campagne: Campagne) -> None:
    page.get_by_role("button", name="Rechercher la couverture et les informations").click()
    page.locator("#propositions").wait_for()
    page.wait_for_load_state("networkidle")


def _comparer(page: Page, campagne: Campagne) -> None:
    _enrichir(page, campagne)
    page.get_by_role("link", name="Choisir cette proposition").first.click()
    page.wait_for_load_state("networkidle")


def _assistant(page: Page, _campagne: Campagne) -> None:
    page.get_by_role("link", name="Compléter avec l’assistant").first.click()
    page.locator("#assistant-dialogue[open]").wait_for()
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(500)


def _mentions_bd(campagne: Campagne) -> list[str]:
    tome = campagne.ids["serie"]["tomes"]["1"]
    codes = [campagne.description["codes"][str(copy)] for copy in tome["copies"]]
    return ["La Nuit des falots", "Les Lanternes du port", "Éditions du Belvédère", "2018", "9782000001010", *codes]


def _w(cle: str, *chemin: str) -> Callable[[Campagne], str]:
    """Adresse construite sur les identifiants de l'instance : `_w("phare", "work")` → /catalogue/notices/5."""

    def build(campagne: Campagne) -> str:
        value: Any = campagne.ids[cle]
        for part in chemin:
            value = value[part]
        return f"/catalogue/notices/{value}"

    return build


def _wq(cle: str, query: str, *chemin: str) -> Callable[[Campagne], str]:
    return lambda campagne: _w(cle, *chemin)(campagne) + query


def _bd(suffixe: str = "", tome: str = "1") -> Callable[[Campagne], str]:
    return lambda campagne: f"/catalogue/notices/{campagne.ids['serie']['tomes'][tome]['work']}{suffixe}"


def _copie(index: int, suffixe: str = "", tome: str = "1") -> Callable[[Campagne], str]:
    return lambda campagne: f"/exemplaires/{campagne.ids['serie']['tomes'][tome]['copies'][index]}{suffixe}"


TOUS = ("ordinateur", "tablette", "telephone")
BD = "BD d’une série — tome 1, 3 exemplaires"
LIVRE = "Livre indépendant — 1 exemplaire"
MAG = "Magazine (numéro)"
ANCIEN = "Livre ancien"
SANS = "Notice sans exemplaire"
EDITIONS = "Notice à 2 éditions et 14 exemplaires"
ECRANS: list[Ecran] = [
    # Catalogue
    Ecran("A01", "Catalogue", "Catalogue en grille", "Tout le fonds", "/catalogue?view=grid", TOUS),
    Ecran("A02", "Catalogue", "Catalogue en liste", "Tout le fonds", "/catalogue?view=list", TOUS),
    Ecran("A03", "Catalogue", "Filtres avancés", "Tout le fonds", "/catalogue", TOUS, _filtres),
    # Fiche du livre et ses onglets
    Ecran("A04a", "Fiche du livre", "Fiche — Aperçu", BD, _bd(), TOUS, mentions=_mentions_bd),
    Ecran("A04b", "Fiche du livre", "Fiche — Aperçu", LIVRE, _w("phare", "work"), TOUS),
    Ecran("A04c", "Fiche du livre", "Fiche — Aperçu", MAG, _w("magazine", "work")),
    Ecran("A04d", "Fiche du livre", "Fiche — Aperçu", ANCIEN, _w("ancien", "work")),
    Ecran("A04e", "Fiche du livre", "Fiche — Aperçu", SANS, _w("sans_exemplaire", "work"), TOUS),
    Ecran("A04f", "Fiche du livre", "Fiche — Aperçu", EDITIONS, _w("plusieurs_editions", "work")),
    Ecran("A05a", "Fiche du livre", "Onglet Notice", BD, _bd("?onglet=notice"), TOUS, mentions=_mentions_bd),
    Ecran("A05b", "Fiche du livre", "Onglet Éditions", BD, _bd("?onglet=editions")),
    Ecran("A05c", "Fiche du livre", "Onglet Exemplaires", BD, _bd("?onglet=exemplaires"), TOUS, mentions=_mentions_bd),
    Ecran("A05d", "Fiche du livre", "Onglet Prêts", BD, _bd("?onglet=prets")),
    Ecran("A05e", "Fiche du livre", "Onglet Enrichissement", BD, _bd("?onglet=enrichissement")),
    Ecran("A05f", "Fiche du livre", "Onglet Notice", MAG, _wq("magazine", "?onglet=notice", "work")),
    Ecran("A05g", "Fiche du livre", "Onglet Notice", ANCIEN, _wq("ancien", "?onglet=notice", "work")),
    Ecran("A05h", "Fiche du livre", "Onglet Prêts", LIVRE, _wq("phare", "?onglet=prets", "work")),
    # Modifier
    Ecran(
        "A06",
        "Modifier",
        "Modification directe d’une information (Année)",
        BD,
        _bd("?onglet=notice"),
        ("ordinateur", "telephone"),
        _annee_directe,
        pleine=False,
    ),
    Ecran("A07a", "Modifier", "Formulaire de modification complet", BD, _bd("/modifier"), TOUS),
    Ecran("A07b", "Modifier", "Formulaire de modification complet", MAG, _wq("magazine", "/modifier", "work")),
    Ecran("A07c", "Modifier", "Formulaire de modification complet", ANCIEN, _wq("ancien", "/modifier", "work")),
    Ecran(
        "A08a",
        "Modifier",
        "Assistant de saisie (fenêtre depuis la fiche)",
        SANS,
        _w("sans_exemplaire", "work"),
        TOUS,
        _assistant,
        pleine=False,
    ),
    Ecran("A08b", "Modifier", "Assistant de saisie (page)", SANS, _wq("sans_exemplaire", "/assistant", "work")),
    Ecran("A09", "Modifier", "Modification d’une couverture", BD, _bd("/couverture"), TOUS),
    Ecran(
        "A10",
        "Modifier",
        "Informations bibliographiques (Identification, Série, Publication)",
        BD,
        _bd("?onglet=notice"),
        action=_section("#sec-publication"),
        pleine=False,
    ),
    Ecran(
        "A11a",
        "Modifier",
        "Dates et identifiants",
        LIVRE,
        _wq("phare", "?onglet=notice", "work"),
        action=_section("#sec-dates"),
    ),
    Ecran(
        "A11b",
        "Modifier",
        "Dates et identifiants",
        MAG,
        _wq("magazine", "?onglet=notice", "work"),
        action=_section("[id^=sec-identifiants]"),
    ),
    Ecran(
        "A12",
        "Enrichir",
        "Enrichissement d’un livre",
        "Notice à enrichir (réponses enregistrées)",
        _wq("enrichissement", "/enrichir", "work"),
        TOUS,
    ),
    Ecran(
        "A13a",
        "Enrichir",
        "Propositions d’enrichissement",
        "Notice à enrichir (réponses enregistrées)",
        _wq("enrichissement", "/enrichir", "work"),
        action=_enrichir,
    ),
    Ecran(
        "A13b",
        "Enrichir",
        "Comparaison d’une proposition",
        "Notice à enrichir (réponses enregistrées)",
        _wq("enrichissement", "/enrichir", "work"),
        TOUS,
        _comparer,
    ),
    # Éditions
    Ecran(
        "A14", "Éditions", "Liste des éditions", EDITIONS, _wq("plusieurs_editions", "?onglet=editions", "work"), TOUS
    ),
    Ecran(
        "A15",
        "Éditions",
        "Ajout d’une édition",
        EDITIONS,
        _wq("plusieurs_editions", "/editions/nouvelle", "work"),
        TOUS,
    ),
    # Exemplaires
    Ecran(
        "A16a",
        "Exemplaires",
        "Liste des exemplaires",
        EDITIONS,
        _wq("plusieurs_editions", "?onglet=exemplaires", "work"),
        TOUS,
    ),
    Ecran("A16b", "Exemplaires", "Liste des exemplaires", SANS, _wq("sans_exemplaire", "?onglet=exemplaires", "work")),
    Ecran(
        "A17",
        "Exemplaires",
        "Ajout d’un exemplaire (formulaire)",
        LIVRE,
        _wq("phare", "?onglet=exemplaires", "work"),
        TOUS,
        _ajout_exemplaire,
    ),
    Ecran("A19a", "Exemplaires", "Fiche individuelle d’un exemplaire", BD, _copie(1), TOUS),
    Ecran(
        "A19b",
        "Exemplaires",
        "Fiche individuelle d’un exemplaire",
        ANCIEN,
        lambda c: f"/exemplaires/{c.ids['ancien']['copy']}",
    ),
    Ecran(
        "A20",
        "Exemplaires",
        "Modification d’un exemplaire",
        BD,
        _copie(1),
        action=_section("section:has(#titre-fiche)"),
    ),
    Ecran(
        "A21a", "Exemplaires", "Code-barres de l’exemplaire", BD, _copie(1), action=_section("section:has(#titre-code)")
    ),
    Ecran(
        "A21b",
        "Exemplaires",
        "Attribution du code-barres (exemplaire sans code)",
        EDITIONS,
        lambda c: f"/exemplaires/{c.ids['plusieurs_editions']['copies'][-1]}",
        action=_section("section:has(#titre-code)"),
    ),
    Ecran(
        "A22a",
        "Exemplaires",
        "Impression de l’étiquette — planche",
        BD,
        lambda c: f"/etiquettes/imprimer?exemplaire={c.ids['serie']['tomes']['1']['copies'][1]}&origine=copy",
        TOUS,
    ),
    Ecran(
        "A22b",
        "Exemplaires",
        "Impression de l’étiquette — aperçu",
        BD,
        lambda c: f"/etiquettes/imprimer?exemplaire={c.ids['serie']['tomes']['1']['copies'][1]}&origine=copy",
        action=_apercu_etiquette,
    ),
    Ecran("A23", "Exemplaires", "Déplacement d’un exemplaire", BD, _copie(2, "/deplacer"), TOUS),
    Ecran("A24a", "Carnet d’état", "Carnet d’état (anomalies et photo)", BD, _copie(1, "/etat"), TOUS),
    Ecran("A24b", "Carnet d’état", "Carnet d’état (jamais contrôlé)", BD, _copie(2, "/etat")),
    Ecran(
        "A24c",
        "Carnet d’état",
        "Carnet d’état (livre ancien très abîmé)",
        ANCIEN,
        lambda c: f"/exemplaires/{c.ids['ancien']['copy']}/etat",
    ),
    Ecran("A25", "Carnet d’état", "Déclaration d’une anomalie", BD, _copie(0, "/etat"), TOUS, _declaration),
    Ecran(
        "A26",
        "Carnet d’état",
        "Validation d’un constat (brouillon)",
        "BD — tome 3",
        _constat_brouillon,
        ("ordinateur", "telephone"),
        _valider_brouillon,
    ),
    Ecran("A27", "Carnet d’état", "Historique du carnet", BD, _copie(1, "/etat"), action=_historique),
    # Séries
    Ecran("A28", "Séries", "Liste des séries", "Toutes les séries", "/catalogue/series", TOUS),
    Ecran("A29a", "Séries", "Fiche d’une série", BD, lambda c: f"/catalogue/series/{c.ids['serie']['id']}", TOUS),
    Ecran(
        "A29b",
        "Séries",
        "Informations communes de la série",
        BD,
        lambda c: f"/catalogue/series/{c.ids['serie']['id']}/informations",
    ),
    Ecran("A30a", "Séries", "Navigation entre tomes (tome 1)", BD, _bd(), TOUS, pleine=False),
    Ecran("A30b", "Séries", "Navigation entre tomes (tome suivant)", BD, _bd(), action=_tome_suivant, pleine=False),
    # Lots, étagères, circulation
    Ecran(
        "A31", "Lots", "Modification groupée — aperçu du lot", "3 notices cochées", "/catalogue?view=list", action=_lot
    ),
    Ecran("A32a", "Étagères", "Étagères — lieux", "Tout le fonds", "/emplacements", TOUS),
    Ecran(
        "A32b",
        "Étagères",
        "Étagères — meuble des BD",
        BD,
        lambda c: f"/emplacements/{c.ids['emplacements']['bd']}",
        TOUS,
    ),
    Ecran(
        "A33a",
        "Prêt et retour",
        "Prêt depuis la fiche — comptoir",
        "BD — tome 5",
        lambda c: (
            f"/comptoir?exemplaire={c.ids['serie']['tomes']['5']['copies'][0]}"
            f"&livre={c.ids['serie']['tomes']['5']['work']}"
        ),
        TOUS,
    ),
    Ecran(
        "A33b",
        "Prêt et retour",
        "Prêt — lectrice choisie",
        "BD — tome 5",
        lambda c: (
            f"/comptoir?exemplaire={c.ids['serie']['tomes']['5']['copies'][0]}"
            f"&livre={c.ids['serie']['tomes']['5']['work']}"
        ),
        action=_comptoir_lecteur,
    ),
    Ecran(
        "A33c",
        "Prêt et retour",
        "Retour depuis la fiche",
        "BD — tome 2 (en prêt)",
        lambda c: f"/comptoir/livre/{c.ids['serie']['tomes']['2']['work']}",
        TOUS,
    ),
    Ecran(
        "A33d",
        "Prêt et retour",
        "Retour — fenêtre de confirmation",
        "BD — tome 2 (en prêt)",
        lambda c: f"/comptoir/livre/{c.ids['serie']['tomes']['2']['work']}",
        ("ordinateur", "telephone"),
        _retour_fenetre,
        pleine=False,
    ),
    Ecran("A33e", "Prêt et retour", "Retours (comptoir)", "Tout le fonds", "/comptoir/retours"),
    # En dernier : ces écrans modifient les données de la copie de travail
    Ecran(
        "A18",
        "Exemplaires",
        "Ajout de plusieurs exemplaires (après « Ajouter » × 3)",
        LIVRE,
        _wq("phare", "?onglet=exemplaires", "work"),
        ("ordinateur",),
        _plusieurs_exemplaires,
    ),
]


# --- Parcours ---------------------------------------------------------------------------------------------------------
class Parcours:
    """Une opération rejouée pas à pas : chaque action est comptée, mesurée et capturée."""

    def __init__(self, campagne: Campagne, page: Page, serveur: Serveur, appareil: str, definition: Definition):
        self.campagne, self.page, self.serveur, self.appareil, self.definition = (
            campagne, page, serveur, appareil, definition,
        )  # fmt: skip
        self.etapes: list[dict[str, Any]] = []
        self.chargements = 0
        self.fenetres_natives = 0
        self.formulaires: set[str] = set()
        self.dossier = campagne.sortie / "captures" / "parcours" / appareil / definition.ident
        page.on("load", lambda _page: self._charge())
        page.on("dialog", self._natif)

    def _charge(self) -> None:
        self.chargements += 1

    def _natif(self, dialog: Any) -> None:
        self.fenetres_natives += 1
        dialog.accept()

    @property
    def base(self) -> str:
        return self.serveur.adresse

    def _url(self) -> str:
        return self.page.url.replace(self.base, "").split("#")[0]

    def _distance(self, cible: Locator) -> int:
        """Défilement qu'une personne ferait pour voir la commande, mesuré avant l'action (Playwright, lui, défile)."""
        try:
            cible.wait_for(state="attached", timeout=8000)
            boite = cible.bounding_box()
        except Exception:
            return 0
        if boite is None:
            return 0
        hauteur = self.page.viewport_size["height"] if self.page.viewport_size else 900
        if boite["y"] + boite["height"] > hauteur:
            return int(boite["y"] + boite["height"] - hauteur + 24)
        if boite["y"] < 0:
            return int(-boite["y"] + 24)
        return 0

    def _formulaire(self, cible: Locator) -> None:
        try:
            nom = cible.evaluate(
                "(el) => { const form = el.form || el.closest('form'); if (!form) return '';"
                " return (form.getAttribute('action') || location.pathname) + '|' + (form.id || '') }"
            )
        except Exception:
            nom = ""
        if nom and not nom.startswith("/ui/recherche"):
            self.formulaires.add(nom)

    def _etape(self, genre: str, libelle: str, *, defilement: int = 0, avant: dict[str, Any] | None = None,
               capture: bool = True) -> None:  # fmt: skip
        stabiliser(self.page)
        mesures = self.campagne.mesurer(self.page)
        precedent = self.etapes[-1] if self.etapes else None
        nouvelle_fenetre = mesures["fenetres"] > (precedent["mesures"]["fenetres"] if precedent else 0)
        numero = len(self.etapes)
        fichier = self.dossier / f"{numero:02d}-{slug(libelle)}.webp"
        if capture:
            self.campagne.image(self.page, fichier, pleine=False)
        self.etapes.append({
            "numero": numero, "genre": genre, "action": libelle, "url": self._url(),
            "page_changee": bool(precedent) and (avant or {}).get("url") != self._url(),
            "chargements": self.chargements - (avant or {}).get("chargements", self.chargements),
            "fenetre_ouverte": nouvelle_fenetre, "defilement": defilement, "mesures": mesures,
            "capture": str(fichier.relative_to(self.campagne.sortie)) if capture else "",
        })  # fmt: skip

    def _avant(self) -> dict[str, Any]:
        return {"url": self._url(), "chargements": self.chargements}

    # Actions
    def depart(self, chemin: str, libelle: str = "Point de départ") -> None:
        self.page.goto(self.base + chemin)
        stabiliser(self.page)
        self.chargements = 0
        self._etape("depart", libelle, avant=self._avant())

    def clic(self, cible: Locator, libelle: str, *, capture: bool = True, formulaire: bool = False) -> None:
        cible = cible.first
        avant = self._avant()
        defilement = self._distance(cible)
        if formulaire:
            self._formulaire(cible)
        cible.click()
        self._etape("clic", libelle, defilement=defilement, avant=avant, capture=capture)

    def saisie(self, cible: Locator, valeur: str, libelle: str, *, capture: bool = False) -> None:
        cible = cible.first
        avant = self._avant()
        defilement = self._distance(cible)
        self._formulaire(cible)
        cible.fill(valeur)
        self._etape("saisie", libelle, defilement=defilement, avant=avant, capture=capture)

    def choix(self, cible: Locator, valeur: str | dict[str, str], libelle: str, *, capture: bool = False) -> None:
        cible = cible.first
        avant = self._avant()
        defilement = self._distance(cible)
        self._formulaire(cible)
        if isinstance(valeur, dict) and isinstance(valeur.get("label"), re.Pattern):
            options = cible.locator("option").evaluate_all(
                "(els) => els.map((el) => [el.value, el.textContent.trim()])"
            )
            trouvee = next(value for value, text in options if valeur["label"].search(text))
            cible.select_option(value=trouvee)
        elif isinstance(valeur, dict):
            cible.select_option(**valeur)
        else:
            cible.select_option(valeur)
        self._etape("choix", libelle, defilement=defilement, avant=avant, capture=capture)

    def coche(self, cible: Locator, libelle: str, *, capture: bool = False) -> None:
        cible = cible.first
        avant = self._avant()
        defilement = self._distance(cible)
        self._formulaire(cible)
        cible.check()
        self._etape("coche", libelle, defilement=defilement, avant=avant, capture=capture)

    def precedent(self, libelle: str = "Bouton « Précédent » du navigateur") -> None:
        avant = self._avant()
        self.page.go_back()
        self._etape("retour", libelle, avant=avant)

    def lire(self, cible: Locator, libelle: str) -> None:
        """Lire une information : la personne défile jusqu'à elle, sans cliquer."""
        cible = cible.first
        avant = self._avant()
        defilement = self._distance(cible)
        cible.scroll_into_view_if_needed()
        self._etape("lecture", libelle, defilement=defilement, avant=avant)

    def bilan(self) -> dict[str, Any]:
        actions = self.etapes[1:]
        fenetre = self.page.viewport_size["height"] if self.page.viewport_size else 900
        return {
            "etapes": len(actions),
            "clics": sum(1 for item in actions if item["genre"] in ("clic", "coche", "retour"))
            + 2 * sum(1 for item in actions if item["genre"] == "choix"),
            "saisies": sum(1 for item in actions if item["genre"] == "saisie"),
            "pages": sum(1 for item in actions if item["chargements"] > 0),
            "changements_adresse": sum(1 for item in actions if item["page_changee"]),
            "formulaires": len(self.formulaires),
            "fenetres": sum(1 for item in actions if item["fenetre_ouverte"]) + self.fenetres_natives,
            "champs_max": max((item["mesures"]["champs"] for item in self.etapes), default=0),
            "defilement_px": sum(item["defilement"] for item in actions),
            "defilement_ecrans": round(sum(item["defilement"] for item in actions) / fenetre, 1),
            "lectures": sum(1 for item in actions if item["genre"] == "lecture"),
        }


@dataclass
class Definition:
    ident: str
    titre: str
    operation: str
    document: str
    jouer: Callable[[Parcours, Campagne], None]
    appareils: tuple[str, ...] = ("ordinateur",)
    note: str = ""


def run_parcours(
    campagne: Campagne, navigateur: Any, appareils: list[str], filtre: str, definitions: list[Definition] | None = None
) -> None:
    for appareil in appareils:
        for definition in definitions if definitions is not None else PARCOURS:
            if appareil not in definition.appareils or (filtre and not definition.ident.startswith(filtre)):
                continue
            # Chaque parcours part du même fonds : une copie neuve des données, un serveur à lui
            serveur = demarrer(campagne.instance, campagne.sortie / "travail" / f"{definition.ident}-{appareil}")
            try:
                contexte = campagne.contexte(navigateur, serveur, appareil)
                page = contexte.new_page()
                parcours = Parcours(campagne, page, serveur, appareil, definition)
                erreur = ""
                try:
                    definition.jouer(parcours, campagne)
                except Exception as exc:
                    erreur = f"{type(exc).__name__} : {exc}".splitlines()[0][:300]
                    traceback.print_exc()
                    campagne.image(page, parcours.dossier / "zz-echec.webp", pleine=False)
                    campagne.erreurs.append(f"parcours {appareil} {definition.ident} : {erreur}")
                campagne.parcours.append({
                    "id": definition.ident, "titre": definition.titre, "operation": definition.operation,
                    "document": definition.document, "appareil": appareil, "note": definition.note,
                    "erreur": erreur, "bilan": parcours.bilan(), "etapes": parcours.etapes,
                })  # fmt: skip
                bilan = parcours.bilan()
                print(f"  parcours {appareil} {definition.ident} : {bilan['clics']} clics, {bilan['pages']} pages"
                      f"{' — ÉCHEC ' + erreur if erreur else ''}", flush=True)  # fmt: skip
                contexte.close()
            finally:
                serveur.arreter()


def _tab(p: Parcours, nom: str) -> Locator:
    return p.page.get_by_role("navigation", name="Parties de la fiche").get_by_role("link", name=re.compile(f"^{nom}"))


def j01(p: Parcours, c: Campagne) -> None:
    p.depart("/catalogue", "Catalogue ouvert")
    p.saisie(p.page.locator("#cat-q"), "falots", "Taper « falots » dans la recherche", capture=True)
    p.clic(p.page.locator("main a", has_text="La Nuit des falots"), "Ouvrir la fiche du livre")


def _carnet_par_exemplaire(p: Parcours, code: str, retour: bool = True) -> None:
    p.clic(p.page.locator("tr", has_text=code).get_by_role("link", name="Fiche"), f"Ouvrir la fiche de {code}")
    p.clic(p.page.get_by_role("link", name="Carnet d’état"), f"Ouvrir le carnet d’état de {code}")
    p.lire(p.page.locator("#carnet-remplissage"), f"Lire la complétude du carnet de {code}")
    if retour:
        p.clic(p.page.get_by_role("link", name="Retour au livre"), "« Retour au livre » (mène à l’exemplaire)")
        p.clic(p.page.get_by_role("link", name="Retour à la notice"), "« Retour à la notice »")


def j02(p: Parcours, c: Campagne) -> None:
    tome = c.ids["serie"]["tomes"]["1"]
    codes = [c.description["codes"][str(copy)] for copy in tome["copies"]]
    p.depart(f"/catalogue/notices/{tome['work']}", "Fiche du livre (Aperçu)")
    p.lire(p.page.locator("section", has_text="Où le trouver"), "Lire « Où le trouver »")
    p.clic(_tab(p, "Notice"), "Onglet Notice (éditeur, public, identifiants)")
    p.lire(p.page.locator("#sec-publication"), "Lire la publication (éditeur, année, ISBN)")
    p.lire(p.page.locator("#sec-contenu"), "Lire le contenu (résumé, catégories)")
    p.clic(_tab(p, "Exemplaires"), "Onglet Exemplaires (cote, emplacement, statut)")
    for index, code in enumerate(codes):
        _carnet_par_exemplaire(p, code, retour=index < len(codes) - 1)


def j03(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['serie']['tomes']['1']['work']}", "Fiche du livre")
    p.clic(_tab(p, "Notice"), "Onglet Notice")
    p.clic(p.page.get_by_title("Modifier « Année »"), "Cliquer sur l’année (saisie directe)")
    p.saisie(p.page.locator("#dx-annee"), "2019", "Corriger l’année", capture=True)
    p.clic(p.page.locator("#dx-annee").locator("xpath=ancestor::form").get_by_role("button", name="Enregistrer"),
           "Enregistrer", formulaire=True)  # fmt: skip


def j03b(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['serie']['tomes']['1']['work']}", "Fiche du livre")
    p.clic(p.page.locator(".hero-acts").get_by_role("link", name="Modifier"), "Bouton « Modifier »")
    p.saisie(p.page.get_by_label("Année", exact=True), "2019", "Corriger l’année", capture=True)
    p.clic(p.page.locator(".save-bar, form").get_by_role("button", name="Enregistrer", exact=True), "Enregistrer",
           formulaire=True)  # fmt: skip


def j04(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['phare']['work']}", "Fiche du livre")
    p.clic(_tab(p, "Notice"), "Onglet Notice")
    p.clic(p.page.get_by_title("Modifier « Résumé »"), "Cliquer sur le résumé")
    p.saisie(p.page.locator("#dx-resume"), "Un gardien de phare tient le journal des bateaux qui ne passent plus.",
             "Réécrire le résumé", capture=True)  # fmt: skip
    p.clic(p.page.locator("#dx-resume").locator("xpath=ancestor::form").get_by_role("button", name="Enregistrer"),
           "Enregistrer le résumé", formulaire=True)  # fmt: skip
    p.clic(p.page.get_by_title(re.compile("Modifier « Catégories")), "Cliquer sur les catégories")
    p.saisie(p.page.locator("#dx-categories"), "Littérature maritime", "Ajouter une catégorie", capture=True)
    p.clic(p.page.locator("#dx-categories").locator("xpath=ancestor::form").get_by_role("button", name="Enregistrer"),
           "Enregistrer les catégories", formulaire=True)  # fmt: skip


def _ajouter(p: Parcours, quantite: str) -> None:
    p.clic(p.page.locator(".hero-acts").get_by_role("link", name="Exemplaire"), "Bouton « + Exemplaire »")
    if quantite != "1":
        p.saisie(p.page.locator("#quantite"), quantite, f"Nombre : {quantite}")
    p.clic(p.page.locator("#ajout-exemplaire").get_by_role("button", name="Ajouter"), "Ajouter", formulaire=True)


def j05(p: Parcours, c: Campagne) -> None:
    """Ajouter un exemplaire, puis les trois suites naturelles : étiquette, rangement, premier constat."""
    p.depart(f"/catalogue/notices/{c.ids['phare']['work']}", "Fiche du livre (1 exemplaire)")
    _ajouter(p, "1")
    nouveau = "EX-000024"
    p.lire(p.page.locator("tr", has_text=nouveau), f"Repérer le nouvel exemplaire {nouveau}")
    p.clic(p.page.locator("tr", has_text=nouveau).get_by_role("link", name="Fiche"), f"Ouvrir la fiche de {nouveau}")
    p.clic(p.page.get_by_role("link", name="Imprimer son étiquette"), "« Imprimer son étiquette »")
    p.clic(p.page.get_by_role("button", name="Voir l’aperçu"), "Voir l’aperçu", formulaire=True)
    p.clic(p.page.get_by_role("button", name="Préparer le PDF"), "Préparer le PDF", formulaire=True)
    # Aucune commande ne ramène de la planche d'étiquettes à l'exemplaire, et « Précédent » renverrait un formulaire :
    # la personne repasse par le catalogue.
    # La barre latérale sur grand écran, la barre du bas sur téléphone : le menu que la personne voit.
    menu = (
        p.page.locator("nav.side, nav.bnav").get_by_role("link", name=re.compile("^Catalogue")).locator("visible=true")
    )
    p.clic(menu, "Menu « Catalogue »")
    p.saisie(p.page.locator("#cat-q"), "Phare des brumes", "Rechercher le livre")
    p.clic(p.page.locator("main a", has_text="Le Phare des brumes"), "Rouvrir la fiche du livre")
    p.clic(_tab(p, "Exemplaires"), "Onglet Exemplaires")
    p.clic(p.page.locator("tr", has_text=nouveau).get_by_role("link", name="Déplacer"), f"« Déplacer » de {nouveau}")
    p.choix(p.page.get_by_label("Emplacement"), {"label": re.compile("Romans.*1")}, "Choisir l’étagère")
    p.clic(p.page.get_by_role("button", name="Ranger ici"), "Ranger ici", formulaire=True)
    p.clic(p.page.get_by_role("link", name="Carnet d’état"), "« Carnet d’état »")
    p.clic(p.page.get_by_role("button", name="Faire le premier constat"), "Faire le premier constat", formulaire=True)
    p.coche(p.page.get_by_role("radio", name="Comme neuf", exact=True), "Choisir l’état général « Comme neuf »")
    p.clic(p.page.get_by_role("button", name="Enregistrer l’état général"), "Enregistrer l’état général",
           formulaire=True)  # fmt: skip
    p.clic(p.page.get_by_role("button", name="Valider le constat"), "Valider le constat", formulaire=True)


def j06(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['serie']['tomes']['1']['work']}", "Fiche du livre (3 exemplaires)")
    _ajouter(p, "3")
    p.lire(p.page.locator("tr", has_text="EX-000026"), "Repérer les trois nouveaux exemplaires")
    p.clic(p.page.get_by_role("link", name="Catalogue", exact=True).first, "Menu « Catalogue »")
    p.clic(p.page.get_by_role("link", name="Codes-barres et étiquettes"), "« Codes-barres et étiquettes »")
    p.clic(p.page.get_by_role("link", name=re.compile("Imprimer les étiquettes à faire")),
           "« Imprimer les étiquettes à faire »")  # fmt: skip
    # Rien ne désigne « les exemplaires que je viens d'ajouter » : on filtre sur le titre (les anciens suivent).
    p.saisie(p.page.get_by_label("Recherche", exact=True), "falots", "Filtrer sur le titre")
    p.clic(p.page.get_by_role("button", name="Afficher"), "Afficher", formulaire=True)
    p.clic(p.page.get_by_role("button", name="Imprimer leurs étiquettes"), "« Imprimer leurs étiquettes »",
           formulaire=True)  # fmt: skip
    p.clic(p.page.get_by_role("button", name="Voir l’aperçu"), "Voir l’aperçu", formulaire=True)


def j07(p: Parcours, c: Campagne) -> None:
    tome = c.ids["serie"]["tomes"]["1"]
    code = c.description["codes"][str(tome["copies"][1])]
    p.depart(f"/catalogue/notices/{tome['work']}", "Fiche du livre")
    p.clic(_tab(p, "Exemplaires"), "Onglet Exemplaires")
    p.clic(p.page.locator("tr", has_text=code).get_by_role("link", name="Fiche"), f"« Fiche » de {code}")
    p.clic(p.page.get_by_role("link", name="Carnet d’état"), "« Carnet d’état »")
    p.clic(p.page.get_by_role("link", name="Retour au livre"), "« Retour au livre » : on arrive sur l’exemplaire")
    p.clic(p.page.get_by_role("link", name="Retour à la notice"), "« Retour à la notice »")


def j08(p: Parcours, c: Campagne) -> None:
    copie = c.ids["serie"]["tomes"]["1"]["copies"][0]
    p.depart(f"/exemplaires/{copie}/etat", "Carnet d’état de l’exemplaire")
    p.clic(p.page.get_by_role("link", name="Ajouter une anomalie"), "« Ajouter une anomalie »")
    p.clic(p.page.locator("[data-b3-set='pages_all']"), "Choisir « Ensemble des pages »")
    p.coche(p.page.locator('[data-dz-defect="pages.tear"] input[name=anomalies]'), "Cocher « Déchirure »",
            capture=True)  # fmt: skip
    carte = p.page.locator('[data-dz-card="pages.tear"]')
    p.saisie(carte.locator("input[name^=pages_]"), "24, 25", "Indiquer les pages")
    p.coche(carte.get_by_role("radio", name="Léger", exact=True), "Gravité « Léger »", capture=True)
    p.clic(p.page.locator("[data-dz-submit]"), "Enregistrer l’anomalie", formulaire=True)
    p.clic(p.page.get_by_role("button", name="Valider le constat"), "Valider le constat", formulaire=True)


def j09(p: Parcours, c: Campagne) -> None:
    tome = c.ids["serie"]["tomes"]["1"]
    code = c.description["codes"][str(tome["copies"][0])]
    p.depart(f"/catalogue/notices/{tome['work']}", "Fiche du livre")
    p.clic(_tab(p, "Exemplaires"), "Onglet Exemplaires")
    p.clic(p.page.locator("tr", has_text=code).get_by_role("link", name="Fiche"), f"« Fiche » de {code}")
    p.clic(p.page.get_by_role("link", name="Imprimer son étiquette"), "« Imprimer son étiquette »")
    p.clic(p.page.get_by_role("button", name="Voir l’aperçu"), "Voir l’aperçu", formulaire=True)
    p.clic(p.page.get_by_role("button", name="Préparer le PDF"), "Préparer le PDF", formulaire=True)


def j10(p: Parcours, c: Campagne) -> None:
    tome = c.ids["serie"]["tomes"]["1"]
    code = c.description["codes"][str(tome["copies"][2])]
    p.depart(f"/catalogue/notices/{tome['work']}", "Fiche du livre (3 exemplaires)")
    p.clic(p.page.locator(".hero-acts").get_by_role("link", name="Déplacer"), "Bouton « Déplacer »")
    p.clic(p.page.locator("tr", has_text=code).get_by_role("link", name="Déplacer"), f"« Déplacer » de {code}")
    p.choix(p.page.get_by_label("Emplacement"), {"label": re.compile("Bacs BD.*1")}, "Choisir le bac")
    p.clic(p.page.get_by_role("button", name="Ranger ici"), "Ranger ici", formulaire=True)
    p.clic(p.page.get_by_role("link", name="Retour à la notice"), "« Retour à la notice »")


def j11(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['serie']['tomes']['5']['work']}", "Fiche du livre (1 exemplaire disponible)")
    p.clic(p.page.locator(".hero-acts").get_by_role("link", name="Prêter"), "Bouton « Prêter »")
    p.clic(p.page.locator("#cp-lecteurs").get_by_role("button", name=re.compile("Lina Essai")),
           "Choisir la lectrice")  # fmt: skip
    p.clic(p.page.locator(".cond-line").get_by_role("button", name="État vérifié, inchangé"),
           "État vérifié, inchangé (contrôle au départ)")  # fmt: skip
    p.clic(p.page.get_by_role("button", name=re.compile("Confirmer le prêt")), "Confirmer le prêt", formulaire=True)


def j12(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['serie']['tomes']['2']['work']}", "Fiche du livre (exemplaire en prêt)")
    p.clic(p.page.locator(".hero-acts").get_by_role("link", name="Enregistrer le retour"), "« Enregistrer le retour »")
    p.clic(p.page.get_by_role("button", name="Enregistrer le retour"), "Bouton « Enregistrer le retour »")
    dialogue = p.page.get_by_role("dialog")
    controle = dialogue.get_by_role("button", name="État vérifié, inchangé")
    if controle.count():
        p.clic(controle, "État vérifié, inchangé (contrôle au retour)")
    p.clic(dialogue.get_by_role("button", name="Confirmer le retour"), "Confirmer le retour", formulaire=True)


def j13(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['phare']['work']}", "Fiche du livre")
    p.clic(_tab(p, "Éditions"), "Onglet Éditions")
    p.clic(p.page.get_by_role("link", name="Ajouter une édition"), "« Ajouter une édition »")
    p.saisie(p.page.get_by_label("Éditeur", exact=True), "Éditions de la Jetée", "Éditeur")
    p.saisie(p.page.get_by_label("Année", exact=True), "2004", "Année", capture=True)
    p.clic(p.page.get_by_role("button", name="Ajouter l’édition"), "Ajouter l’édition", formulaire=True)
    p.clic(_tab(p, "Exemplaires"), "Onglet Exemplaires (pour ajouter un exemplaire de cette édition)")
    p.choix(p.page.locator("#edition_id"), {"label": re.compile("Jetée")}, "Choisir la nouvelle édition")
    p.clic(p.page.locator("#ajout-exemplaire").get_by_role("button", name="Ajouter"), "Ajouter", formulaire=True)


def j15(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['enrichissement']['work']}", "Fiche du livre à enrichir")
    p.clic(p.page.locator(".hero-acts").get_by_role("link", name="Enrichir"), "Bouton « Enrichir »")
    p.clic(p.page.get_by_role("button", name="Rechercher la couverture et les informations"), "Rechercher",
           formulaire=True)  # fmt: skip
    p.page.locator("#propositions").wait_for()
    p.clic(p.page.get_by_role("link", name="Choisir cette proposition"), "« Choisir cette proposition »")
    p.clic(p.page.get_by_role("button", name="Ajouter les informations manquantes"),
           "« Ajouter les informations manquantes »", formulaire=True)  # fmt: skip


def j16(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['serie']['tomes']['1']['work']}", "Fiche du tome 1")
    for numero in ("2", "3", "5"):
        p.clic(p.page.locator("[data-tome-nav='next']"), f"Tome suivant (tome {numero})")


def j16b(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['serie']['tomes']['1']['work']}/modifier", "Formulaire du tome 1")
    p.saisie(p.page.get_by_label("Année", exact=True), "2018", "Vérifier l’année")
    p.clic(p.page.get_by_role("button", name="Enregistrer et suivant"), "Enregistrer et suivant", formulaire=True)
    p.clic(p.page.get_by_role("button", name="Enregistrer et suivant"), "Enregistrer et suivant", formulaire=True)


def j17(p: Parcours, c: Campagne) -> None:
    p.depart("/catalogue?view=list", "Catalogue en liste")
    cases = p.page.locator('input[data-sel][form="selection-lot"]')
    for index in range(3):
        p.coche(cases.nth(index), f"Cocher la notice {index + 1}")
    p.clic(p.page.locator("#selection-lot").get_by_role("button", name="Catégories"), "Action « Catégories »")
    p.coche(p.page.locator("#lot-categories input[value=ajouter]"), "Choisir « ajouter »")
    p.saisie(p.page.locator("#lot-in-categories"), "Sélection du mois", "Nom de la catégorie")
    p.clic(p.page.get_by_role("button", name="Voir l’aperçu"), "Voir l’aperçu", formulaire=True)
    p.clic(p.page.get_by_role("button", name=re.compile("Confirmer : modifier")), "Confirmer", formulaire=True)


def j18(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['sans_exemplaire']['work']}", "Fiche d’une notice incomplète")
    p.clic(p.page.get_by_role("link", name="Compléter avec l’assistant"), "« Compléter avec l’assistant »")
    p.page.locator("#assistant-dialogue[open]").wait_for()
    p.saisie(p.page.locator("#assistant-dialogue input:visible").first, "Les vents du large", "Première saisie",
             capture=True)  # fmt: skip
    p.clic(p.page.locator("#assistant-dialogue").get_by_role("button", name="Enregistrer et continuer"),
           "Enregistrer et continuer", formulaire=True)  # fmt: skip


def j19(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['serie']['tomes']['3']['work']}", "Fiche du tome 3")
    p.clic(p.page.locator(".hero-series"), "« voir la série »")
    p.clic(p.page.get_by_role("link", name=re.compile(r"^Tome 5 : Les Feux")), "Ouvrir le tome 5 (couverture)")


PARCOURS: list[Definition] = [
    Definition("J01", "Retrouver un livre et ouvrir sa fiche", "Recherche", BD, j01, TOUS),
    Definition(
        "J02",
        "Consulter toutes les données essentielles d’un livre",
        "Consultation",
        BD,
        j02,
        TOUS,
        note="Données essentielles : bibliographie, résumé, exemplaires, emplacement, disponibilité, état "
        "physique et complétude du carnet de chaque exemplaire.",
    ),
    Definition(
        "J03", "Modifier une information courante (l’année) par la saisie directe", "Modification", BD, j03, TOUS
    ),
    Definition(
        "J03b", "Modifier une information courante (l’année) par le formulaire complet", "Modification", BD, j03b, TOUS
    ),
    Definition("J04", "Modifier le résumé et les catégories", "Modification", LIVRE, j04),
    Definition(
        "J05",
        "Ajouter un exemplaire, imprimer son étiquette, le ranger, contrôler son état",
        "Exemplaires",
        LIVRE,
        j05,
        TOUS,
    ),
    Definition("J06", "Ajouter trois exemplaires et préparer leurs étiquettes", "Exemplaires", BD, j06),
    Definition(
        "J07", "Ouvrir le carnet d’état d’un exemplaire depuis la fiche, puis revenir", "Carnet d’état", BD, j07, TOUS
    ),
    Definition("J08", "Déclarer une anomalie et valider le constat", "Carnet d’état", BD, j08, TOUS),
    Definition("J09", "Imprimer l’étiquette d’un exemplaire existant", "Exemplaires", BD, j09, TOUS),
    Definition("J10", "Déplacer un exemplaire puis revenir au livre", "Exemplaires", BD, j10, TOUS),
    Definition("J11", "Prêter un exemplaire depuis la fiche", "Circulation", "BD — tome 5", j11, TOUS),
    Definition("J12", "Enregistrer un retour depuis la fiche", "Circulation", "BD — tome 2 (en prêt)", j12, TOUS),
    Definition("J13", "Ajouter une édition puis un exemplaire de cette édition", "Éditions", LIVRE, j13),
    Definition(
        "J15",
        "Enrichir un livre en comparant les propositions",
        "Enrichissement",
        "Notice à enrichir (réponses enregistrées)",
        j15,
    ),
    Definition("J16", "Parcourir les tomes d’une série", "Séries", BD, j16, TOUS),
    Definition("J16b", "Corriger les tomes à la suite (Enregistrer et suivant)", "Séries", BD, j16b),
    Definition("J17", "Ajouter une catégorie à trois notices (modification groupée)", "Lots", "3 notices", j17),
    Definition("J18", "Compléter une notice avec l’assistant (première étape)", "Modification", SANS, j18),
    Definition("J19", "Passer par la série pour ouvrir un autre tome", "Séries", BD, j19),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--instance", required=True, type=Path, help="dossier préparé par audit_l12_instance.py")
    parser.add_argument("--sortie", required=True, type=Path, help="dossier des captures et des mesures")
    parser.add_argument("--appareils", default="ordinateur,tablette,telephone")
    parser.add_argument("--seulement", choices=("ecrans", "parcours"), default="")
    parser.add_argument("--filtre", default="", help="préfixe d'identifiant : A24, J05…")
    parser.add_argument(
        "--version",
        choices=("avant", "apres"),
        default="avant",
        help="gestes de la 1.5.0 (référence) ou de la 1.6.0 (lot L12-H, audit_l12_apres.py)",
    )
    options = parser.parse_args()
    instance = options.instance.expanduser().resolve()
    sortie = options.sortie.expanduser().resolve()
    sortie.mkdir(parents=True, exist_ok=True)
    description = json.loads((instance / "instance.json").read_text(encoding="utf-8"))
    campagne = Campagne(instance, sortie, description)
    appareils = [item for item in options.appareils.split(",") if item]
    with sync_playwright() as playwright:
        navigateur = playwright.chromium.launch()
        if options.seulement in ("", "ecrans"):
            print("Écrans…", flush=True)
            run_ecrans(campagne, navigateur, appareils, options.filtre)
        if options.seulement in ("", "parcours"):
            print("Parcours…", flush=True)
            choisis = None
            if options.version == "apres":
                from audit_l12_apres import PARCOURS_APRES

                choisis = PARCOURS_APRES
            run_parcours(campagne, navigateur, appareils, options.filtre, choisis)
        navigateur.close()
    mesures = sortie / "mesures"
    mesures.mkdir(exist_ok=True)
    suffixe = f"-{options.filtre}" if options.filtre else ""
    if campagne.ecrans:
        (mesures / f"ecrans{suffixe}.json").write_text(json.dumps(campagne.ecrans, ensure_ascii=False, indent=1))
    if campagne.parcours:
        (mesures / f"parcours{suffixe}.json").write_text(json.dumps(campagne.parcours, ensure_ascii=False, indent=1))
    if campagne.erreurs:
        print("\nErreurs :\n- " + "\n- ".join(campagne.erreurs))
    shutil.rmtree(sortie / "travail", ignore_errors=True)
    return 1 if campagne.erreurs else 0


if __name__ == "__main__":
    sys.exit(main())
