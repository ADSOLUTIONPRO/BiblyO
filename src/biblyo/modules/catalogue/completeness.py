# SPDX-License-Identifier: EUPL-1.2
"""Complétude contextuelle d'une notice (lot L10-C) : règles pures, sans base ni réseau.

Elle **remplace** l'ancienne pondération fixe (ISBN toujours 20 %) et garde ses points d'entrée : `Work.completeness`
(le pourcentage, en base, pour les listes et les filtres) et `rules.completeness` (appelé à chaque écriture).

Chaque champ a un **état** :

- ``filled`` : renseigné ;
- ``missing`` : manquant (inconnu, ou « recherche à effectuer ») ;
- ``uncertain`` : renseigné mais incertain, à vérifier (date approximative ou gardée en texte) ;
- ``na`` : sans objet pour ce document (profil, choix explicite, ou notice sans exemplaire pour les champs
  d'exemplaire).

**Calcul** : ``score = arrondi(100 × (Σ poids renseignés + ½ Σ poids incertains) / Σ poids applicables)``, où les
champs applicables sont tous ceux qui ne sont pas « sans objet ». Un champ sans objet sort du dénominateur ; un champ
inconnu y reste : une donnée inconnue ne passe jamais pour vérifiée. « Aucun identifiant attribué » est une
information vérifiée : elle compte comme renseignée.

Le titre et le type de document, toujours présents, ne comptent pas. Les poids, par étape de l'assistant :

=================================  =====  ===================================================================
Champ                              Poids  Profils où il s'applique
=================================  =====  ===================================================================
Langue                             3      tous
Public                             4      tous
Auteurs et contributeurs           12     livre, livre ancien, partition, autre (pas un périodique)
Numéro dans la série               6      notice rattachée à une série
Éditeur (ou imprimeur)             10     tous
Date de publication                12     tous (« incertaine » si approximative)
Lieu de publication                6      livre ancien
Numéro du fascicule (étape 2)      10     périodique
Pages                              5      livre, livre ancien, partition
Collection                         3      livre
Identifiant principal              16     ISBN (livre), ISSN (périodique), ISMN (partition), référence, ARK
                                          ou PPN (livre ancien) ; aucun pour « autre »
Couverture                         10     tous
Résumé                             10     livre, partition, autre ; 5 pour un périodique ; 4 livre ancien
Notes et particularités            8      livre ancien
Catégories                         6      tous
Cote des exemplaires               3      notice ayant au moins un exemplaire actif
Date d'acquisition                 3      notice ayant au moins un exemplaire actif
=================================  =====  ===================================================================

Le score est recalculé, dans la transaction de l'écriture, après toute modification de la notice, de son type, de ses
éditions, de ses identifiants, de ses dates ou de ses exemplaires, et après un enrichissement confirmé.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from biblyo.core.i18n import _

#: Version du référentiel : une notice calculée avec une version plus ancienne est à recalculer.
RULES_VERSION = 2

STEPS: dict[str, str] = {
    "identification": _("Identification"),
    "people": _("Auteur et série"),
    "publication": _("Publication et dates"),
    "identifiers": _("Identifiants"),
    "description": _("Couverture et description"),
    "complements": _("Informations complémentaires"),
    "review": _("Vérification finale"),
}
#: Libellés propres à un profil (un périodique n'a pas d'« auteur et série », mais un titre et un numéro).
STEP_LABELS: dict[str, dict[str, str]] = {
    "periodical": {"people": _("Périodique et numéro")},
    "rare_book": {"publication": _("Publication, impression et dates")},
}

ALL = frozenset({"book", "periodical", "rare_book", "score", "other"})


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    step: str
    weights: dict[str, int]  # profil → poids ; absent : sans objet pour ce profil

    def weight(self, profile: str) -> int:
        return self.weights.get(profile, 0)


def _all(weight: int) -> dict[str, int]:
    return dict.fromkeys(ALL, weight)


FIELDS: tuple[Field, ...] = (
    Field("language", _("Langue"), "identification", _all(3)),
    Field("audience", _("Public"), "identification", _all(4)),
    Field("contributors", _("Auteurs"), "people", {"book": 12, "rare_book": 12, "score": 12, "other": 12}),
    Field("volume", _("Numéro dans la série"), "people", _all(6)),
    Field("publisher", _("Éditeur"), "publication", _all(10)),
    Field("publication_date", _("Date de publication"), "publication", _all(12)),
    Field("place", _("Lieu de publication"), "publication", {"rare_book": 6}),
    Field("issue", _("Numéro du fascicule"), "people", {"periodical": 10}),
    Field("pages", _("Pages"), "publication", {"book": 5, "rare_book": 5, "score": 5}),
    Field("collection", _("Collection"), "publication", {"book": 3}),
    Field("identifier", _("Identifiant"), "identifiers", {"book": 16, "periodical": 16, "rare_book": 16, "score": 16}),
    Field("cover", _("Couverture"), "description", _all(10)),
    Field(
        "summary", _("Résumé"), "description", {"book": 10, "score": 10, "other": 10, "periodical": 5, "rare_book": 4}
    ),
    Field("notes", _("Notes et particularités"), "description", {"rare_book": 8}),
    Field("categories", _("Catégories"), "description", _all(6)),
    Field("call_number", _("Cote des exemplaires"), "complements", _all(3)),
    Field("acquisition", _("Date d’acquisition"), "complements", _all(3)),
)
FIELDS_BY_KEY: dict[str, Field] = {item.key: item for item in FIELDS}
#: Libellé du champ « identifiant » selon le profil.
IDENTIFIER_LABELS: dict[str, str] = {
    "book": _("ISBN"),
    "periodical": _("ISSN"),
    "rare_book": _("Référence bibliographique, ARK ou PPN"),
    "score": _("ISMN"),
}
STATES = ("filled", "missing", "uncertain", "na")


@dataclass(frozen=True)
class Item:
    key: str
    label: str
    step: str
    state: str
    weight: int
    note: str = ""


@dataclass(frozen=True)
class Result:
    profile: str
    score: int
    items: tuple[Item, ...] = field(default=())

    @property
    def applicable(self) -> tuple[Item, ...]:
        return tuple(item for item in self.items if item.state != "na")

    @property
    def missing(self) -> tuple[Item, ...]:
        """Les manques, les plus lourds d'abord : ce qu'il vaut le plus la peine de compléter."""
        found = [item for item in self.items if item.state == "missing"]
        return tuple(sorted(found, key=lambda item: -item.weight))

    @property
    def uncertain(self) -> tuple[Item, ...]:
        return tuple(item for item in self.items if item.state == "uncertain")

    @property
    def not_applicable(self) -> tuple[Item, ...]:
        """Sans objet **pour cette notice** (pas de série, pas d'exemplaire, identifiant déclaré sans objet). Les champs
        qu'un profil n'utilise jamais (le lieu d'un livre récent) ne sont pas énumérés."""
        return tuple(item for item in self.items if item.state == "na" and item.weight)

    @property
    def to_fill(self) -> int:
        """Champs encore à renseigner : manquants et incertains."""
        return len(self.missing) + len(self.uncertain)

    @property
    def is_complete(self) -> bool:
        return not self.missing and not self.uncertain

    @property
    def first_step(self) -> str:
        """L'étape de l'assistant où commencer : celle du manque le plus lourd, sinon la vérification."""
        pending = self.missing or self.uncertain
        if not pending:
            return "review"
        order = list(STEPS)
        return min((item.step for item in pending), key=order.index)

    def step_state(self, step: str) -> str:
        """done, incomplete, to_check, na : l'état d'une étape de l'assistant."""
        mine = [item for item in self.items if item.step == step and item.state != "na"]
        if not mine:
            return "na"
        if any(item.state == "missing" for item in mine):
            return "incomplete"
        if any(item.state == "uncertain" for item in mine):
            return "to_check"
        return "done"


def evaluate(profile: str, states: dict[str, str], notes: dict[str, str] | None = None) -> Result:
    """Le pourcentage et le détail. `states` : clé → filled, missing, uncertain ou na ; une clé absente vaut
    « manquant » si le champ s'applique au profil. Un champ que le profil n'utilise pas est toujours sans objet."""
    notes = notes or {}
    items: list[Item] = []
    total = 0.0
    earned = 0.0
    for spec in FIELDS:
        weight = spec.weight(profile)
        state = "na" if weight == 0 else states.get(spec.key, "missing")
        if state not in STATES:
            raise ValueError(f"État inconnu : {state}")
        label = IDENTIFIER_LABELS.get(profile, spec.label) if spec.key == "identifier" else spec.label
        items.append(Item(spec.key, str(label), spec.step, state, weight, notes.get(spec.key, "")))
        if state == "na":
            continue
        total += weight
        earned += weight if state == "filled" else (weight / 2 if state == "uncertain" else 0)
    score = round(100 * earned / total) if total else 100
    return Result(profile, max(0, min(100, score)), tuple(items))


def steps_for(profile: str) -> list[tuple[str, str]]:
    """Les étapes de l'assistant pour ce profil, avec leur libellé : l'ordre ne change pas, les libellés si."""
    labels = STEP_LABELS.get(profile, {})
    return [(code, str(labels.get(code, label))) for code, label in STEPS.items()]
