# SPDX-License-Identifier: EUPL-1.2
"""Vocabulaire illustré de biblyO (lot L12-C) : quel dessin pour quelle valeur réelle.

Les dessins vivent dans `static/illustrations/`, produits par `scripts/illustrations.py` ; ce module dit seulement
quel dessin accompagne une valeur de biblyO. Il ne crée aucune valeur : types de document, publics, statuts et
catégories restent ceux de la base. Une valeur inconnue reçoit un pictogramme générique, jamais une fausse
correspondance. La couleur n'est jamais la seule distinction : chaque dessin accompagne un libellé.

Charte et mode d'emploi : docs/design/illustrations.md.
"""

from __future__ import annotations

from dataclasses import dataclass

from biblyo.core.i18n import _
from biblyo.core.text import normalize

#: Feuille des pictogrammes (une couleur, `currentColor`) et feuille des illustrations (deux palettes).
PICTOS_SPRITE = "illustrations/pictos.svg"
SCENES_SPRITE = "illustrations/scenes.svg"

#: Pictogrammes des informations bibliographiques (B2) : identifiant → libellé.
BIBLIOGRAPHIC: dict[str, str] = {
    "titre": _("Titre"),
    "auteur": _("Auteur"),
    "scenariste": _("Scénariste"),
    "dessinateur": _("Dessinateur"),
    "illustrateur": _("Illustrateur"),
    "traducteur": _("Traducteur"),
    "editeur": _("Éditeur"),
    "annee": _("Année"),
    "date-publication": _("Date de publication"),
    "date-impression": _("Date d’impression"),
    "depot-legal": _("Dépôt légal"),
    "isbn": _("ISBN"),
    "issn": _("ISSN"),
    "ean": _("EAN"),
    "identifiants": _("Autres identifiants"),
    "public": _("Public"),
    "type-document": _("Type de document"),
    "serie": _("Série"),
    "tome": _("Tome"),
    "collection": _("Collection"),
    "resume": _("Résumé"),
    "classification": _("Classification"),
    "genre": _("Genre"),
    "mots-cles": _("Mots-clés"),
    "pages": _("Pages"),
    "format": _("Format"),
    "dimensions": _("Dimensions"),
    "langue": _("Langue"),
    "provenance": _("Provenance"),
    "acquisition": _("Acquisition"),
}

#: Gestion physique (B6) : identifiant → libellé.
PHYSICAL: dict[str, str] = {
    "exemplaire": _("Exemplaire"),
    "code-barres": _("Code-barres"),
    "inventaire": _("Inventaire"),
    "etiquette": _("Étiquette"),
    "etagere": _("Étagère"),
    "meuble": _("Meuble"),
    "rayonnage": _("Rayonnage"),
    "rangement": _("Rangement"),
    "deplacement": _("Déplacement"),
    "pret": _("Prêt"),
    "retour": _("Retour"),
    "reservation": _("Réservation"),
    "disponible": _("Disponible"),
    "emprunte": _("Emprunté"),
    "a-controler": _("À contrôler"),
    "a-nettoyer": _("À nettoyer"),
    "a-reparer": _("À réparer"),
    "deteriore": _("Détérioré"),
    "manquant": _("Manquant"),
    "retire": _("Retiré"),
    "carnet-etat": _("Carnet d’état"),
    "photo-anomalie": _("Photo d’anomalie"),
    "historique": _("Historique"),
}

#: Types de document (B3) : le code de la table `document_types` → pictogramme. Un type créé par
#: l'administration reçoit le pictogramme générique.
DOCUMENT_TYPES: dict[str, str] = {
    "livre": "doc-livre",
    "bd": "doc-bd",
    "manga": "doc-manga",
    "comics": "doc-comics",
    "revue": "doc-revue",
    "magazine": "doc-magazine",
    "journal": "doc-journal",
    "documentaire": "doc-documentaire",
    "album": "doc-album",
    "livre_ancien": "doc-ancien",
    "partition": "doc-partition",
}
DOCUMENT_TYPE_FALLBACK = "doc-autre"

#: Publics (B5) : les quatre valeurs de biblyO, aucune tranche d'âge ajoutée.
AUDIENCES: dict[str, str] = {
    "children": "public-enfants",
    "teen": "public-ados",
    "adult": "public-adultes",
    "all": "public-tous",
}

#: Statut d'un exemplaire (`COPY_STATUSES`) → pictogramme ; le prêt en cours est porté à part (« emprunte »).
COPY_STATUSES: dict[str, str] = {
    "in_processing": "etiquette",
    "available": "disponible",
    "in_repair": "a-reparer",
    "missing": "manquant",
    "lost": "manquant",
    "withdrawn": "retire",
}

#: Décisions d'entretien du carnet (`CARE_ACTIONS`) → pictogramme.
CARE_ACTIONS: dict[str, str] = {
    "to_clean": "a-nettoyer",
    "cleaned": "a-nettoyer",
    "to_examine": "a-controler",
    "repair_possible": "a-reparer",
    "repair_done": "a-reparer",
    "cleared": "disponible",
}


@dataclass(frozen=True, slots=True)
class Classification:
    """Une classe illustrée (B4) : jamais une catégorie de la base, seulement le dessin qu'on lui associe."""

    key: str
    label: str
    hue: str
    #: Libellés de catégorie ou de genre reconnus, normalisés (sans accents ni casse).
    terms: tuple[str, ...]

    @property
    def picto(self) -> str:
        return f"cl-{self.key}"

    @property
    def scene(self) -> str:
        return f"illus-{self.key}"


def _c(key: str, label: str, hue: str, *terms: str) -> Classification:
    return Classification(key, label, hue, tuple(normalize(term) for term in (label, *terms)))


#: Les 24 classes illustrées, chacune avec sa teinte de référence (12 teintes, jetons `--hue-*` de tokens.css).
CLASSIFICATIONS: tuple[Classification, ...] = (
    _c("bd", _("Bande dessinée"), "coral", "BD", "bandes dessinées", "roman graphique", "manga", "comics"),
    _c("humour", _("Humour"), "butter", "humoristique", "comique", "gags"),
    _c("aventure", _("Aventure"), "teal", "aventures", "roman d’aventures", "action"),
    _c("fantastique", _("Fantastique"), "violet", "fantasy", "merveilleux", "magie", "heroic fantasy"),
    _c("sf", _("Science-fiction"), "indigo", "SF", "anticipation", "space opera", "dystopie"),
    _c("policier", _("Policier"), "slate", "polar", "thriller", "enquête", "roman policier", "roman noir"),
    _c("histoire", _("Histoire"), "ochre", "historique", "roman historique", "antiquité", "moyen âge"),
    _c("nature", _("Nature"), "green", "environnement", "écologie", "jardin", "plantes"),
    _c("animaux", _("Animaux"), "peach", "animal", "faune", "animalier"),
    _c("sciences", _("Sciences"), "sky", "science", "physique", "chimie", "biologie", "astronomie"),
    _c("technologie", _("Technologie"), "slate", "techniques", "bricolage", "inventions"),
    _c("informatique", _("Informatique"), "indigo", "numérique", "programmation", "internet"),
    _c("jeunesse", _("Jeunesse"), "butter", "enfance", "premières lectures", "album jeunesse"),
    _c("conte", _("Contes"), "violet", "conte", "contes et légendes", "légendes", "fables"),
    _c("cuisine", _("Cuisine"), "peach", "recettes", "gastronomie", "pâtisserie"),
    _c("arts", _("Arts"), "rose", "art", "beaux-arts", "peinture", "dessin", "photographie", "architecture"),
    _c("musique", _("Musique"), "plum", "musical", "chanson", "partitions"),
    _c("sport", _("Sport"), "green", "sports", "football", "randonnée"),
    _c("voyage", _("Voyage"), "teal", "voyages", "géographie", "récit de voyage", "tourisme"),
    _c("biographie", _("Biographie"), "ochre", "biographies", "autobiographie", "mémoires", "témoignage"),
    _c("poesie", _("Poésie"), "rose", "poèmes", "poésies", "poètes"),
    _c("philosophie", _("Philosophie"), "plum", "philosophique", "spiritualité", "essai"),
    _c("theatre", _("Théâtre"), "coral", "pièce de théâtre", "théâtral"),
    _c("documentaire", _("Documentaire"), "sky", "documentaires", "encyclopédie", "société", "vie pratique"),
)
CLASSIFICATION_FALLBACK = "cl-autre"
_BY_TERM = {term: item for item in CLASSIFICATIONS for term in item.terms}


def classify(label: str | None) -> Classification | None:
    """La classe illustrée d'un libellé de catégorie ou de genre ; `None` si aucune ne correspond exactement."""
    return _BY_TERM.get(normalize(label))


@dataclass(frozen=True, slots=True)
class Universe:
    """Un univers littéraire (B8) : une bannière d'ambiance appliquée à une œuvre d'après ses classes."""

    key: str
    label: str
    classes: tuple[str, ...]

    @property
    def scene(self) -> str:
        return f"univers-{self.key}"


#: L'ordre compte : la première classe reconnue d'une œuvre choisit son univers.
UNIVERSES: tuple[Universe, ...] = (
    Universe("maritime", _("Aventure maritime"), ("aventure", "voyage")),
    Universe("merveilleux", _("Monde merveilleux"), ("fantastique", "conte")),
    Universe("spatial", _("Espace et futur"), ("sf", "informatique", "technologie")),
    Universe("enquete", _("Enquête en ville"), ("policier",)),
    Universe("nature", _("Nature sauvage"), ("nature", "animaux", "sport")),
    Universe("histoire", _("Traces du passé"), ("histoire", "biographie")),
    Universe("rire", _("Bonne humeur"), ("humour", "bd")),
    Universe("enfance", _("Enfance et école"), ("jeunesse",)),
    Universe("savoirs", _("Savoirs et découvertes"), ("sciences", "documentaire", "philosophie")),
    Universe("scene", _("Scène et arts"), ("theatre", "arts", "musique", "poesie", "cuisine")),
)
_UNIVERSE_OF = {key: universe for universe in UNIVERSES for key in universe.classes}

#: Teintes des initiales d'une personne (aucun portrait inventé, D2) : choisie par son identifiant, toujours la même.
AVATAR_HUES: tuple[str, ...] = (
    "coral", "teal", "violet", "indigo", "ochre", "green", "peach", "sky", "rose", "plum", "butter", "slate",
)  # fmt: skip

#: Ambiances (B7) : identifiant → libellé. Fonds discrets pour les en-têtes et les écrans vides.
AMBIANCES: dict[str, str] = {
    "bibliotheque": _("Bibliothèque calme"),
    "lecture-soir": _("Lecture du soir"),
    "jardin": _("Jardin de lecture"),
    "bord-de-mer": _("Bord de mer"),
    "montagne": _("Montagne"),
    "ville-nuit": _("Ville la nuit"),
    "foret": _("Forêt"),
    "pluie": _("Pluie douce"),
    "atelier": _("Atelier"),
    "carte": _("Carte au trésor"),
    "ciel-etoile": _("Ciel étoilé"),
    "hiver": _("Hiver"),
    "printemps": _("Printemps"),
    "cafe": _("Café lecture"),
}


def universe_for(labels: list[str] | tuple[str, ...]) -> Universe | None:
    """L'univers d'une œuvre : celui de la première de ses catégories ou de ses genres qui a une classe illustrée."""
    for label in labels:
        item = classify(label)
        if item is not None and item.key in _UNIVERSE_OF:
            return _UNIVERSE_OF[item.key]
    return None


def document_type_picto(code: str | None) -> str:
    return DOCUMENT_TYPES.get(code or "", DOCUMENT_TYPE_FALLBACK)


def classification_picto(label: str | None) -> str:
    item = classify(label)
    return item.picto if item is not None else CLASSIFICATION_FALLBACK


def classification_hue(label: str | None) -> str:
    """Teinte de référence d'une catégorie : celle de sa classe illustrée, sinon la teinte neutre."""
    item = classify(label)
    return item.hue if item is not None else "neutral"
