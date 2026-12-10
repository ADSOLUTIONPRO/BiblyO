#!/usr/bin/env python3
# SPDX-License-Identifier: EUPL-1.2
"""Galerie de recette visuelle de la 1.6.0 (lot L12-H) : captures réelles de la nouvelle fiche, sur l'instance de
recette complétée par `recette_l12.py` (données inventées), et page HTML qui les présente avec la comparaison
avant/après des écrans et des parcours (mesures de `audit_l12_captures.py`, versions 1.5.0 et 1.6.0).

Usage :
  uv run --frozen python scripts/recette_l12_galerie.py --instance <instance 0019> --sortie <dossier> \\
      --avant <dossier de l'audit 1.5.0> [--apres-parcours <mesures/parcours.json de la 1.6.0>]
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from playwright.sync_api import sync_playwright

from audit_l12_captures import Campagne, demarrer, stabiliser


@dataclass(frozen=True)
class Exemple:
    ident: str
    titre: str
    chemin: str
    geste: str = ""  # « ajout », « metadonnees », « exemplaire », « recherche » : un état intermédiaire montré
    avant: str = ""  # capture de la référence 1.5.0 à mettre en regard


EXEMPLES = (
    Exemple(
        "R01", "BD appartenant à une série (exemplaire en prêt)", "/catalogue/notices/2", avant="A04b-fiche-apercu.webp"
    ),
    Exemple(
        "R02", "Roman indépendant, un seul exemplaire à réparer", "/catalogue/notices/5", avant="A04c-fiche-apercu.webp"
    ),
    Exemple("R03", "Manga en série", "/catalogue/notices/11"),
    Exemple(
        "R04",
        "Livre jeunesse, deux éditions, quatorze exemplaires",
        "/catalogue/notices/9",
        avant="A04f-fiche-apercu.webp",
    ),
    Exemple("R05", "Magazine", "/catalogue/notices/6", avant="A04d-fiche-apercu.webp"),
    Exemple(
        "R06",
        "Livre ancien, sans couverture, consultation sur place",
        "/catalogue/notices/7",
        avant="A04e-fiche-apercu.webp",
    ),
    Exemple("R07", "Livre sans couverture ni exemplaire", "/catalogue/notices/8"),
    Exemple("R08", "Album à plusieurs auteurs", "/catalogue/notices/13"),
    Exemple("R09", "Auteur sans portrait (initiales)", "/catalogue/contributeurs/3"),
    Exemple("R10", "Éditeur avec logo", "/catalogue/editeurs/1"),
    Exemple("R11", "Plusieurs exemplaires (cartes)", "/catalogue/notices/1", avant="A04a-fiche-apercu.webp"),
    Exemple(
        "R12",
        "Ajout rapide d’exemplaire (formulaire ouvert, puis résultat)",
        "/catalogue/notices/5",
        "ajout",
        avant="A17-ajout-dun-exemplaire-formulaire.webp",
    ),
    Exemple(
        "R13",
        "Modification rapide des métadonnées (carte « Année »)",
        "/catalogue/notices/2",
        "metadonnees",
        avant="A06-modification-directe-dune-information-annee.webp",
    ),
    Exemple(
        "R14",
        "Modification rapide d’un exemplaire",
        "/catalogue/notices/11",
        "exemplaire",
        avant="A20-modification-dun-exemplaire.webp",
    ),
    Exemple(
        "R15",
        "Recherche d’un portrait dans les sources libres (réponses inventées)",
        "/catalogue/contributeurs/1/image/recherche",
    ),
    Exemple("R16", "Catalogue en grille : pictogrammes et classes", "/catalogue", avant="A01-catalogue-en-grille.webp"),
    Exemple("R17", "Série avec son illustration", "/catalogue/series/1"),
)
APPAREILS = ("ordinateur", "telephone")
SOMBRE = ("R01", "R04", "R10", "R16")


def _geste(page: Any, geste: str) -> None:
    if geste == "ajout":
        page.locator(".hero-acts").get_by_role("link", name="Ajouter un exemplaire").click()
        page.fill("#qa-quantite", "2")
    elif geste == "metadonnees":
        page.locator("#info-annee summary").click()
    elif geste == "exemplaire":
        page.locator("#exemplaires-livre").get_by_role("button", name=re.compile("^Modifier")).first.click()


def _capturer(campagne: Campagne, serveur: Any, navigateur: Any, sortie: Path) -> list[dict[str, Any]]:
    lignes = []
    for appareil in APPAREILS:
        for theme in ("clair", "sombre"):
            contexte = campagne.contexte(navigateur, serveur, appareil)
            page = contexte.new_page()
            for exemple in EXEMPLES:
                if theme == "sombre" and exemple.ident not in SOMBRE:
                    continue
                page.goto(serveur.adresse + exemple.chemin)
                if theme == "sombre":
                    page.evaluate("() => document.documentElement.setAttribute('data-theme', 'dark')")
                stabiliser(page)
                nom = f"{exemple.ident}-{appareil}-{theme}"
                fichiers = []
                if exemple.geste:
                    _geste(page, exemple.geste)
                    stabiliser(page)
                    fichiers.append(f"{nom}-geste.png")
                    page.screenshot(path=str(sortie / fichiers[-1]), full_page=False, caret="initial")
                    if exemple.geste == "ajout":
                        page.locator("#ajout-rapide").get_by_role("button", name="Ajouter").click()
                        page.locator("#exemplaires-livre [role=status]").wait_for()
                        stabiliser(page)
                        fichiers.append(f"{nom}-resultat.png")
                        page.locator("#exemplaires-livre").screenshot(path=str(sortie / fichiers[-1]))
                else:
                    fichiers.append(f"{nom}.png")
                    page.screenshot(path=str(sortie / fichiers[-1]), full_page=True, caret="initial")
                debord = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                lignes.append(
                    {
                        "exemple": exemple.ident,
                        "appareil": appareil,
                        "theme": theme,
                        "fichiers": fichiers,
                        "debordement": debord,
                    }
                )
                print(f"  {nom} : {', '.join(fichiers)} (débordement {debord} px)", flush=True)
            contexte.close()
    return lignes


def _bilans(chemin: Path | None) -> dict[tuple[str, str], dict[str, Any]]:
    if chemin is None or not chemin.is_file():
        return {}
    return {(item["id"], item["appareil"]): item for item in json.loads(chemin.read_text(encoding="utf-8"))}


def _page(lignes: list[dict[str, Any]], avant_dir: Path, avant: dict, apres: dict) -> str:
    e = html.escape
    parties = [
        "<!doctype html><html lang='fr'><head><meta charset='utf-8'><title>biblyO 1.6.0 — recette visuelle"
        "</title><style>body{font:16px/1.5 system-ui,sans-serif;margin:2rem;max-width:1500px;color:#1b1f22}"
        "h2{margin-top:3rem;border-top:1px solid #ddd;padding-top:1rem}figure{margin:0}"
        ".r{display:flex;gap:1rem;flex-wrap:wrap;align-items:flex-start}.r img{max-width:100%;border:1px solid"
        " #ccc;border-radius:6px}.o{width:58%}.t{width:20%}.av{width:45%}table{border-collapse:collapse}"
        "td,th{border:1px solid #ccc;padding:.3rem .6rem;text-align:right}td:first-child,th:first-child{"
        "text-align:left}.mieux{background:#e3f4e8}.pire{background:#fbe4dc}</style></head><body>"
        "<h1>biblyO 1.6.0 — recette visuelle de la nouvelle fiche</h1><p>Captures réelles sur l’instance "
        "locale de recette (données inventées). Avant : référence 1.5.0 du même fonds.</p>"
    ]
    if avant and apres:
        parties.append(
            "<h2>Parcours : avant / après (ordinateur)</h2><table><tr><th>Parcours</th><th>Clics 1.5.0"
            "</th><th>Clics 1.6.0</th><th>Pages 1.5.0</th><th>Pages 1.6.0</th><th>Écrans défilés 1.5.0</th>"
            "<th>1.6.0</th></tr>"
        )
        for (ident, appareil), ref in avant.items():
            if appareil != "ordinateur" or (ident, appareil) not in apres:
                continue
            a, b = ref["bilan"], apres[(ident, appareil)]["bilan"]
            css = "mieux" if b["clics"] < a["clics"] else ("pire" if b["clics"] > a["clics"] else "")
            erreur = apres[(ident, appareil)]["erreur"]
            echec = f" (ÉCHEC : {e(erreur)})" if erreur else ""
            parties.append(
                f"<tr class='{css}'><td>{e(ident)} — {e(ref['titre'])}{echec}"
                f"</td><td>{a['clics']}</td><td>{b['clics']}</td><td>{a['pages']}</td><td>{b['pages']}</td>"
                f"<td>{a['defilement_ecrans']}</td><td>{b['defilement_ecrans']}</td></tr>"
            )
        parties.append("</table>")
    for exemple in EXEMPLES:
        parties.append(f"<h2>{e(exemple.ident)} — {e(exemple.titre)}</h2><p><code>{e(exemple.chemin)}</code></p>")
        if exemple.avant and (avant_dir / "ordinateur" / exemple.avant).is_file():
            parties.append(
                f"<div class='r'><figure class='av'><figcaption>Avant (1.5.0)</figcaption><img loading='lazy'"
                f" src='avant/{e(exemple.avant)}'></figure>"
            )
        else:
            parties.append("<div class='r'>")
        for ligne in (item for item in lignes if item["exemple"] == exemple.ident):
            classe = "o" if ligne["appareil"] == "ordinateur" else "t"
            for fichier in ligne["fichiers"]:
                parties.append(
                    f"<figure class='{classe}'><figcaption>Après — {e(ligne['appareil'])}, "
                    f"{e(ligne['theme'])}</figcaption><img loading='lazy' src='{e(fichier)}'></figure>"
                )
        parties.append("</div>")
    parties.append("</body></html>")
    return "\n".join(parties)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--instance", required=True, type=Path)
    parser.add_argument("--sortie", required=True, type=Path)
    parser.add_argument("--avant", required=True, type=Path, help="dossier de l'audit 1.5.0")
    parser.add_argument("--apres-parcours", type=Path, help="mesures/parcours.json de la 1.6.0")
    options = parser.parse_args()
    sortie = options.sortie.expanduser().resolve()
    (sortie / "avant").mkdir(parents=True, exist_ok=True)
    avant_dir = options.avant / "captures" / "avant"
    for exemple in EXEMPLES:
        source = avant_dir / "ordinateur" / exemple.avant
        if exemple.avant and source.is_file():
            (sortie / "avant" / exemple.avant).write_bytes(source.read_bytes())
    instance = options.instance.expanduser().resolve()
    campagne = Campagne(instance, sortie, json.loads((instance / "instance.json").read_text(encoding="utf-8")))
    serveur = demarrer(instance, sortie / "travail")
    try:
        with sync_playwright() as playwright:
            navigateur = playwright.chromium.launch()
            lignes = _capturer(campagne, serveur, navigateur, sortie)
            navigateur.close()
    finally:
        serveur.arreter()
    avant = _bilans(options.avant / "mesures" / "parcours.json")
    apres = _bilans(options.apres_parcours)
    (sortie / "galerie.html").write_text(_page(lignes, avant_dir, avant, apres), encoding="utf-8")
    (sortie / "galerie.json").write_text(json.dumps(lignes, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Galerie : {sortie / 'galerie.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
