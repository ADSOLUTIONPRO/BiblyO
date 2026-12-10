# SPDX-License-Identifier: EUPL-1.2
"""Parcours de l'audit L12 rejoués sur la version 1.6.0 (lots L12-H et L12-I) : mêmes identifiants, mêmes intitulés,
mêmes documents et mêmes mesures que la référence 1.5.0 (`audit_l12_captures.py`), mais les gestes de la nouvelle
fiche : tableau de bord, cartes d'exemplaires, ajout rapide sans changer de page, menu « ⋯ », « Contrôler l'état ».

Les parcours dont les gestes n'ont pas changé (J01, J03b, J08, J11, J16, J16b, J17, J18) sont repris tels quels.
Usage : `audit_l12_captures.py --version apres …` sur une instance migrée en 0019.
"""

from __future__ import annotations

import re

from audit_l12_captures import (
    PARCOURS,
    Campagne,
    Definition,
    Parcours,
    _tab,
    j01,
    j03b,
    j08,
    j11,
    j16,
    j16b,
    j17,
    j18,
)

#: Le code d'un exemplaire, tel que l'écrit la confirmation de l'ajout rapide.
CODE = re.compile(r"EX-\d{6}")


def _carte(p: Parcours, code: str):
    return p.page.locator(".xc, tr").filter(has_text=code).first


def _menu(p: Parcours, code: str, entree: str) -> None:
    p.clic(_carte(p, code).get_by_role("button", name=re.compile("^Autres actions")), f"Menu « ⋯ » de {code}")
    p.clic(_carte(p, code).get_by_role("link", name=entree), f"« {entree} »")


def a02(p: Parcours, c: Campagne) -> None:
    tome = c.ids["serie"]["tomes"]["1"]
    p.depart(f"/catalogue/notices/{tome['work']}", "Tableau de bord du livre")
    p.lire(p.page.locator("#infos"), "Lire les cartes d’information (année, ISBN, public, classification, éditeur)")
    p.lire(p.page.locator("#exemplaires-livre"), "Lire les exemplaires : code, cote, emplacement, état, carnet")
    p.lire(p.page.locator("#bloc-resume"), "Lire le résumé")
    p.lire(p.page.locator("#bloc-classification"), "Lire la classification")


def a03(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['serie']['tomes']['1']['work']}", "Tableau de bord du livre")
    p.clic(p.page.locator("#info-annee summary"), "Cliquer sur la carte « Année »")
    p.saisie(p.page.locator("#bd-annee"), "2019", "Corriger l’année", capture=True)
    p.clic(p.page.locator("#info-annee").get_by_role("button", name="Enregistrer"), "Enregistrer", formulaire=True)


def a04(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['phare']['work']}", "Tableau de bord du livre")
    p.clic(p.page.locator("#bloc-resume summary.linkish"), "« Modifier le résumé »")
    p.saisie(p.page.locator("#bd-resume"), "Un gardien de phare tient le journal des bateaux qui ne passent plus.",
             "Réécrire le résumé", capture=True)  # fmt: skip
    p.clic(p.page.locator("#bloc-resume").get_by_role("button", name="Enregistrer"), "Enregistrer le résumé",
           formulaire=True)  # fmt: skip
    p.clic(p.page.locator("#bloc-classification summary.linkish"), "« Modifier les catégories »")
    p.saisie(p.page.locator("#bd-categories"), "Littérature maritime", "Ajouter une catégorie", capture=True)
    p.clic(p.page.locator("#bloc-classification").get_by_role("button", name="Enregistrer"),
           "Enregistrer les catégories", formulaire=True)  # fmt: skip


def _ajout_rapide(p: Parcours, quantite: str, emplacement: str = "") -> list[str]:
    p.clic(p.page.locator(".hero-acts").get_by_role("link", name="Ajouter un exemplaire"),
           "« Ajouter un exemplaire » (le formulaire s’ouvre sur place)")  # fmt: skip
    if quantite != "1":
        p.saisie(p.page.locator("#qa-quantite"), quantite, f"Nombre : {quantite}")
    if emplacement:
        p.choix(p.page.locator("#qa-emplacement"), {"label": re.compile(emplacement)}, "Choisir l’emplacement")
    p.clic(p.page.locator("#ajout-rapide").get_by_role("button", name="Ajouter"), "Ajouter (sans changer de page)")
    confirmation = p.page.locator("#exemplaires-livre [role=status]")
    confirmation.wait_for()
    p.lire(confirmation, "Lire les codes attribués")
    return CODE.findall(confirmation.inner_text())


def a05(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['phare']['work']}", "Tableau de bord du livre (1 exemplaire)")
    (nouveau,) = _ajout_rapide(p, "1", "Romans.*1")  # rangé dès l'ajout
    _menu(p, nouveau, "Imprimer l’étiquette")
    p.clic(p.page.get_by_role("button", name="Voir l’aperçu"), "Voir l’aperçu", formulaire=True)
    p.clic(p.page.get_by_role("button", name="Préparer le PDF"), "Préparer le PDF", formulaire=True)
    # Comme en 1.5.0, rien ne ramène de la planche d'étiquettes au livre : la personne repasse par le catalogue
    menu = (
        p.page.locator("nav.side, nav.bnav").get_by_role("link", name=re.compile("^Catalogue")).locator("visible=true")
    )
    p.clic(menu, "Menu « Catalogue »")
    p.saisie(p.page.locator("#cat-q"), "Phare des brumes", "Rechercher le livre")
    p.clic(p.page.locator("main a", has_text="Le Phare des brumes"), "Rouvrir la fiche du livre")
    p.clic(
        _carte(p, nouveau).get_by_role("link", name=re.compile("Contrôler l’état")),
        f"« Contrôler l’état » de {nouveau}",
    )
    p.clic(p.page.get_by_role("button", name="Faire le premier constat"), "Faire le premier constat", formulaire=True)
    p.coche(p.page.get_by_role("radio", name="Comme neuf", exact=True), "Choisir l’état général « Comme neuf »")
    p.clic(p.page.get_by_role("button", name="Enregistrer l’état général"), "Enregistrer l’état général",
           formulaire=True)  # fmt: skip
    p.clic(p.page.get_by_role("button", name="Valider le constat"), "Valider le constat", formulaire=True)


def a06(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['serie']['tomes']['1']['work']}", "Tableau de bord (3 exemplaires)")
    _ajout_rapide(p, "3")
    p.clic(p.page.get_by_role("link", name="Catalogue", exact=True).first, "Menu « Catalogue »")
    p.clic(p.page.get_by_role("link", name="Codes-barres et étiquettes"), "« Codes-barres et étiquettes »")
    p.clic(p.page.get_by_role("link", name=re.compile("Imprimer les étiquettes à faire")),
           "« Imprimer les étiquettes à faire »")  # fmt: skip
    p.saisie(p.page.get_by_label("Recherche", exact=True), "falots", "Filtrer sur le titre")
    p.clic(p.page.get_by_role("button", name="Afficher"), "Afficher", formulaire=True)
    p.clic(p.page.get_by_role("button", name="Imprimer leurs étiquettes"), "« Imprimer leurs étiquettes »",
           formulaire=True)  # fmt: skip
    p.clic(p.page.get_by_role("button", name="Voir l’aperçu"), "Voir l’aperçu", formulaire=True)


def a07(p: Parcours, c: Campagne) -> None:
    tome = c.ids["serie"]["tomes"]["1"]
    code = c.description["codes"][str(tome["copies"][1])]
    p.depart(f"/catalogue/notices/{tome['work']}", "Tableau de bord du livre")
    p.clic(_carte(p, code).get_by_role("link", name=re.compile("Contrôler l’état")), f"« Contrôler l’état » de {code}")
    p.clic(p.page.get_by_role("link", name="Retour à la fiche du livre"), "« Retour à la fiche du livre »")


def a09(p: Parcours, c: Campagne) -> None:
    tome = c.ids["serie"]["tomes"]["1"]
    code = c.description["codes"][str(tome["copies"][0])]
    p.depart(f"/catalogue/notices/{tome['work']}", "Tableau de bord du livre")
    _menu(p, code, "Imprimer l’étiquette")
    p.clic(p.page.get_by_role("button", name="Voir l’aperçu"), "Voir l’aperçu", formulaire=True)
    p.clic(p.page.get_by_role("button", name="Préparer le PDF"), "Préparer le PDF", formulaire=True)


def a10(p: Parcours, c: Campagne) -> None:
    tome = c.ids["serie"]["tomes"]["1"]
    code = c.description["codes"][str(tome["copies"][2])]
    p.depart(f"/catalogue/notices/{tome['work']}", "Tableau de bord (3 exemplaires)")
    _menu(p, code, "Déplacer")
    p.choix(p.page.get_by_label("Emplacement"), {"label": re.compile("Bacs BD.*1")}, "Choisir le bac")
    p.clic(p.page.get_by_role("button", name="Ranger ici"), "Ranger ici", formulaire=True)
    p.clic(p.page.get_by_role("link", name="Retour à la notice"), "« Retour à la notice »")


def a12(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['serie']['tomes']['2']['work']}", "Tableau de bord (exemplaire en prêt)")
    p.clic(p.page.locator(".hero-acts").get_by_role("link", name="Enregistrer le retour", exact=True),
           "« Enregistrer le retour »")  # fmt: skip
    p.clic(p.page.get_by_role("button", name="Enregistrer le retour"), "Bouton « Enregistrer le retour »")
    dialogue = p.page.get_by_role("dialog")
    controle = dialogue.get_by_role("button", name="État vérifié, inchangé")
    if controle.count():
        p.clic(controle, "État vérifié, inchangé (contrôle au retour)")
    p.clic(dialogue.get_by_role("button", name="Confirmer le retour"), "Confirmer le retour", formulaire=True)


def a13(p: Parcours, c: Campagne) -> None:
    """Proposition B (lot L12-I) : « Enregistrer et ajouter un exemplaire » ramène à l'ajout rapide, édition choisie."""
    p.depart(f"/catalogue/notices/{c.ids['phare']['work']}", "Tableau de bord du livre")
    p.clic(_tab(p, "Éditions"), "Onglet Éditions")
    p.clic(p.page.get_by_role("link", name="Ajouter une édition"), "« Ajouter une édition »")
    p.saisie(p.page.get_by_label("Éditeur", exact=True), "Éditions de la Jetée", "Éditeur")
    p.saisie(p.page.get_by_label("Année", exact=True), "2004", "Année", capture=True)
    p.clic(p.page.get_by_role("button", name="Enregistrer et ajouter un exemplaire"),
           "« Enregistrer et ajouter un exemplaire »", formulaire=True)  # fmt: skip
    p.clic(p.page.locator("#ajout-rapide").get_by_role("button", name="Ajouter"), "Ajouter (édition déjà choisie)")
    p.page.locator("#exemplaires-livre [role=status]").wait_for()


def a15(p: Parcours, c: Campagne) -> None:
    """Proposition A (lot L12-I) : la recherche part du bloc « Complétude », sans passer par « ⋯ »."""
    p.depart(f"/catalogue/notices/{c.ids['enrichissement']['work']}", "Tableau de bord du livre à enrichir")
    p.clic(p.page.locator("#bloc-qualite").get_by_role("button", name="Chercher les informations manquantes"),
           "« Chercher les informations manquantes » (bloc Complétude)", formulaire=True)  # fmt: skip
    p.page.locator("#propositions").wait_for()
    p.clic(p.page.get_by_role("link", name="Choisir cette proposition"), "« Choisir cette proposition »")
    p.clic(p.page.get_by_role("button", name="Ajouter les informations manquantes"),
           "« Ajouter les informations manquantes »", formulaire=True)  # fmt: skip


def a19(p: Parcours, c: Campagne) -> None:
    p.depart(f"/catalogue/notices/{c.ids['serie']['tomes']['3']['work']}", "Tableau de bord du tome 3")
    p.clic(p.page.locator(".bk-series"), "La série, sous le titre")
    p.clic(p.page.get_by_role("link", name=re.compile(r"^Tome 5 : Les Feux")), "Ouvrir le tome 5 (couverture)")


_APRES = {
    "J01": j01, "J02": a02, "J03": a03, "J03b": j03b, "J04": a04, "J05": a05, "J06": a06, "J07": a07, "J08": j08,
    "J09": a09, "J10": a10, "J11": j11, "J12": a12, "J13": a13, "J15": a15, "J16": j16, "J16b": j16b, "J17": j17,
    "J18": j18, "J19": a19,
}  # fmt: skip
#: Les mêmes parcours, mêmes intitulés et documents, rejoués avec les gestes de la 1.6.0.
PARCOURS_APRES: list[Definition] = [
    Definition(d.ident, d.titre, d.operation, d.document, _APRES[d.ident], d.appareils, d.note) for d in PARCOURS
]
