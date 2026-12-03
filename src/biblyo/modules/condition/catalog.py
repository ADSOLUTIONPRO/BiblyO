# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état des livres (lot L9-B) : le vocabulaire, en **valeurs stables**, indépendantes des libellés affichés.

Ce qui est ici ne change jamais de sens : un code écrit en base (`cover.scratch`, `front_cover`, `top_right`) garde la
même signification d'une version à l'autre. Les libellés peuvent être reformulés ; les types d'anomalie eux-mêmes sont
un **référentiel administrable** (table `condition_defect_types`, amorcée par la révision 0015 depuis `DEFECTS`).

Cinq notions distinctes, jamais confondues :

1. le **statut administratif** de l'exemplaire (disponible, en réparation, perdu, retiré…) : `copies.status`, inchangé ;
2. l'**état général** (`OVERALL`) d'un constat ;
3. les **anomalies** localisées (`DEFECTS` × `ZONES` × `POSITIONS`, avec une gravité et une évolution) ;
4. les **constats** datés, liés ou non à un prêt (`REPORT_KINDS`) ;
5. l'**historique** : constats successifs, révisions journalisées, réparations.
"""

from __future__ import annotations

from dataclasses import dataclass

from biblyo.core.i18n import _

# --- État général -----------------------------------------------------------------------------------------------------
OVERALL: dict[str, str] = {
    "as_new": _("Comme neuf"),
    "very_good": _("Très bon"),
    "good": _("Bon"),
    "acceptable": _("Acceptable"),
    "poor": _("Mauvais"),
    "very_damaged": _("Très abîmé"),
    "not_assessed": _("Non évalué"),
}
#: Variante de pastille : la couleur souligne, le libellé porte le sens.
OVERALL_BADGES: dict[str, str] = {
    "as_new": "ok",
    "very_good": "ok",
    "good": "ok",
    "acceptable": "info",
    "poor": "due",
    "very_damaged": "late",
    "not_assessed": "neutral",
}
#: Ancien champ `copies.condition` (lot L2) : affiché tel quel, jamais converti en constat daté.
LEGACY_CONDITIONS: dict[str, str] = {
    "new": _("Neuf"),
    "good": _("Bon"),
    "fair": _("Correct"),
    "worn": _("Usé"),
    "damaged": _("Abîmé"),
}

# --- Constats ---------------------------------------------------------------------------------------------------------
REPORT_KINDS: dict[str, str] = {
    "initial": _("Constat initial"),
    "departure": _("Départ en prêt"),
    "return": _("Retour de prêt"),
    "inspection": _("Contrôle hors prêt"),
    "repair": _("Réparation"),
}
#: Au retour : ce que la personne a constaté. `reserve` : retour enregistré, inspection à faire.
RETURN_OUTCOMES: dict[str, str] = {
    "unchanged": _("Aucun changement constaté"),
    "changed": _("Modification signalée"),
    "needs_repair": _("Nécessite une réparation"),
    "reserve": _("Retour avec réserve"),
}
#: Motif d'un départ sans contrôle (droit `condition.skip`).
SKIP_REASONS: dict[str, str] = {
    "rush": _("Affluence au comptoir : contrôle reporté"),
    "sealed": _("Livre sous film ou emballé"),
    "remote": _("Prêt enregistré à distance"),
    "other": _("Autre motif"),
}

# --- Anomalies --------------------------------------------------------------------------------------------------------
SEVERITIES: dict[str, str] = {
    "minor": _("Léger"),
    "moderate": _("Modéré"),
    "major": _("Important"),
    "critical": _("Grave"),
}
SEVERITY_RANK = {"minor": 1, "moderate": 2, "major": 3, "critical": 4}
SEVERITY_BADGES = {"minor": "info", "moderate": "due", "major": "late", "critical": "late"}
#: Évolution d'une anomalie dans un constat, par rapport au constat précédent.
CHANGES: dict[str, str] = {
    "existing": _("Déjà connue, inchangée"),
    "new": _("Nouvelle"),
    "worsened": _("Aggravée"),
    "improved": _("Atténuée"),
    "repaired": _("Réparée"),
    "resolved": _("Résolue"),
}
#: Une anomalie réparée ou résolue n'est plus portée par les constats suivants.
CLOSING_CHANGES = frozenset({"repaired", "resolved"})

FAMILIES: dict[str, str] = {
    "cover": _("Couvertures"),
    "spine": _("Dos"),
    "binding": _("Reliure"),
    "corner": _("Coins"),
    "pages": _("Pages"),
    "edges": _("Tranches"),
    "annex": _("Éléments annexes"),
    "sanitary": _("État sanitaire"),
}


@dataclass(frozen=True)
class Defect:
    code: str
    family: str
    label: str
    sanitary: bool = False  # signalement pour inspection proposé


#: Amorce du référentiel (révision 0015). Ensuite, la table fait foi : on renomme, on retire, on ajoute.
DEFECTS: tuple[Defect, ...] = (
    Defect("cover.scratch", "cover", _("Rayure")),
    Defect("cover.crease", "cover", _("Pli")),
    Defect("cover.dog_ear", "cover", _("Coin corné")),
    Defect("cover.tear", "cover", _("Déchirure")),
    Defect("cover.hole", "cover", _("Perforation")),
    Defect("cover.writing", "cover", _("Écriture")),
    Defect("cover.stain", "cover", _("Tache")),
    Defect("cover.rub", "cover", _("Frottement")),
    Defect("cover.fading", "cover", _("Décoloration")),
    Defect("cover.dent", "cover", _("Choc")),
    Defect("cover.lamination", "cover", _("Pelliculage abîmé")),
    Defect("cover.damp", "cover", _("Humidité")),
    Defect("spine.tear", "spine", _("Déchirure")),
    Defect("spine.crack", "spine", _("Fissure")),
    Defect("spine.crush", "spine", _("Écrasement")),
    Defect("spine.crease", "spine", _("Pliure")),
    Defect("spine.cap", "spine", _("Coiffe endommagée")),
    Defect("spine.faded_title", "spine", _("Marquage effacé")),
    Defect("spine.detached", "spine", _("Dos décollé")),
    Defect("binding.glue", "binding", _("Colle détachée")),
    Defect("binding.hinge", "binding", _("Charnière rompue")),
    Defect("binding.staples", "binding", _("Agrafes dégradées")),
    Defect("binding.sewing", "binding", _("Couture défaite")),
    Defect("binding.loose_gathering", "binding", _("Cahier desserré")),
    Defect("binding.loose_pages", "binding", _("Pages désolidarisées")),
    Defect("corner.dog_ear", "corner", _("Coin corné")),
    Defect("corner.bent", "corner", _("Coin plié")),
    Defect("corner.crushed", "corner", _("Coin écrasé")),
    Defect("corner.torn", "corner", _("Coin déchiré")),
    Defect("corner.missing", "corner", _("Coin manquant")),
    Defect("corner.delaminated", "corner", _("Coin délaminé")),
    Defect("pages.crease", "pages", _("Pliure")),
    Defect("pages.stain", "pages", _("Tache")),
    Defect("pages.annotation", "pages", _("Annotation")),
    Defect("pages.highlight", "pages", _("Surlignage")),
    Defect("pages.scribble", "pages", _("Griffonnage")),
    Defect("pages.tear", "pages", _("Déchirure")),
    Defect("pages.detached", "pages", _("Page détachée")),
    Defect("pages.missing", "pages", _("Page manquante")),
    Defect("pages.wavy", "pages", _("Page gondolée")),
    Defect("pages.stuck", "pages", _("Pages collées")),
    Defect("pages.illustration", "pages", _("Illustration abîmée")),
    Defect("edges.dirt", "edges", _("Salissure")),
    Defect("edges.stain", "edges", _("Tache")),
    Defect("edges.yellowing", "edges", _("Jaunissement")),
    Defect("edges.dent", "edges", _("Choc")),
    Defect("edges.warp", "edges", _("Déformation")),
    Defect("edges.damp", "edges", _("Trace d’humidité")),
    Defect("annex.jacket_missing", "annex", _("Jaquette manquante")),
    Defect("annex.jacket_damaged", "annex", _("Jaquette endommagée")),
    Defect("annex.poster_missing", "annex", _("Poster manquant")),
    Defect("annex.poster_damaged", "annex", _("Poster endommagé")),
    Defect("annex.map_missing", "annex", _("Carte manquante")),
    Defect("annex.map_damaged", "annex", _("Carte endommagée")),
    Defect("annex.booklet_missing", "annex", _("Livret manquant")),
    Defect("annex.booklet_damaged", "annex", _("Livret endommagé")),
    Defect("annex.disc_missing", "annex", _("CD ou DVD manquant")),
    Defect("annex.disc_damaged", "annex", _("CD ou DVD endommagé")),
    Defect("annex.other_missing", "annex", _("Autre élément manquant")),
    Defect("annex.other_damaged", "annex", _("Autre élément endommagé")),
    Defect("sanitary.odour", "sanitary", _("Odeur"), sanitary=True),
    Defect("sanitary.damp", "sanitary", _("Humidité"), sanitary=True),
    Defect("sanitary.mould", "sanitary", _("Traces suspectes de moisissure"), sanitary=True),
    Defect("sanitary.insects", "sanitary", _("Insectes"), sanitary=True),
    Defect("sanitary.heavy_dirt", "sanitary", _("Salissure importante"), sanitary=True),
)

#: Révision 0018 (lot L11-O) : quatre types de plus, amorcés dans leur famille par la révision ; ensuite, la table fait
#: foi, comme pour les autres. Aucun libellé existant ne change.
DEFECTS_0018: tuple[Defect, ...] = (
    Defect("spine.missing", "spine", _("Dos absent")),
    Defect("pages.torn_out", "pages", _("Page arrachée")),
    Defect("binding.torn_off", "binding", _("Reliure arrachée")),
    Defect("cover.damaged", "cover", _("Couverture abîmée")),
)
#: Les anomalies proposées d'abord dans la déclaration (les plus fréquentes au Club) ; les autres, par famille.
FREQUENT: tuple[str, ...] = (
    "pages.tear",
    "spine.missing",
    "pages.detached",
    "pages.missing",
    "pages.torn_out",
    "binding.torn_off",
    "corner.dog_ear",
    "cover.damaged",
)
#: Les familles dont une anomalie porte des numéros de page (« 12, 13, 47 », « 12-15 »), propres à chaque anomalie.
PAGE_FAMILIES = frozenset({"pages"})
#: Suite à donner, choisie à la déclaration (révision 0018). « Réparable » et « À nettoyer » deviennent, à la
#: validation du constat, une décision d'entretien de l'exemplaire, datée et signée ; « À surveiller » reste une note
#: de l'anomalie. Jamais déduite : une personne la choisit.
FOLLOW_UPS: dict[str, str] = {
    "monitor": _("À surveiller"),
    "repair_possible": _("Réparable"),
    "to_clean": _("À nettoyer"),
}

# --- Zones et positions -----------------------------------------------------------------------------------------------
GRID: dict[str, str] = {
    "top_left": _("en haut à gauche"),
    "top": _("en haut, au centre"),
    "top_right": _("en haut à droite"),
    "left": _("à gauche, au milieu"),
    "center": _("au centre"),
    "right": _("à droite, au milieu"),
    "bottom_left": _("en bas à gauche"),
    "bottom": _("en bas, au centre"),
    "bottom_right": _("en bas à droite"),
}
VERTICAL: dict[str, str] = {
    "head": _("en tête (haut)"),
    "upper": _("partie haute"),
    "middle": _("au milieu"),
    "lower": _("partie basse"),
    "tail": _("en queue (bas)"),
}
SIDES: dict[str, str] = {"outer": _("face extérieure"), "inner": _("face intérieure")}
ALONG: dict[str, str] = {
    "front": _("côté première de couverture"),
    "middle": _("au milieu"),
    "back": _("côté quatrième de couverture"),
}
CORNER_PARTS: dict[str, str] = {"tip": _("pointe du coin"), "edge": _("bord du coin"), "whole": _("tout le coin")}
WHOLE: dict[str, str] = {"whole": _("l’ensemble")}
POSITIONS: dict[str, str] = {**GRID, **VERTICAL, **SIDES, **ALONG, **CORNER_PARTS, **WHOLE}


@dataclass(frozen=True)
class Zone:
    code: str
    label: str
    view: str
    families: tuple[str, ...]
    positions: tuple[str, ...]


def _zone(code: str, label: str, view: str, families: tuple[str, ...], positions: dict[str, str]) -> Zone:
    return Zone(code, label, view, families, tuple(positions))


#: Vues de l'illustration, dans l'ordre des onglets.
VIEWS: dict[str, str] = {
    "front": _("Première de couverture"),
    "back": _("Quatrième de couverture"),
    "spine": _("Dos"),
    "open": _("Livre ouvert"),
    "edges": _("Tranches"),
    "binding": _("Reliure et charnières"),
    "corners": _("Coins et bordures"),
    "annex": _("Jaquette et éléments annexes"),
}
_COVER = ("cover", "sanitary")
ZONES: tuple[Zone, ...] = (
    _zone("front_cover", _("Première de couverture"), "front", _COVER, GRID),
    _zone(
        "front_corner_top", _("Coin supérieur droit de la première de couverture"), "front", ("corner",), CORNER_PARTS
    ),
    _zone(
        "front_corner_bottom",
        _("Coin inférieur droit de la première de couverture"),
        "front",
        ("corner",),
        CORNER_PARTS,
    ),
    _zone("back_cover", _("Quatrième de couverture"), "back", _COVER, GRID),
    _zone(
        "back_corner_top", _("Coin supérieur gauche de la quatrième de couverture"), "back", ("corner",), CORNER_PARTS
    ),
    _zone(
        "back_corner_bottom",
        _("Coin inférieur gauche de la quatrième de couverture"),
        "back",
        ("corner",),
        CORNER_PARTS,
    ),
    _zone("spine", _("Dos"), "spine", ("spine", "sanitary"), VERTICAL),
    _zone("spine_head", _("Coiffe de tête (haut du dos)"), "spine", ("spine",), WHOLE),
    _zone("spine_tail", _("Coiffe de queue (bas du dos)"), "spine", ("spine",), WHOLE),
    _zone("front_endpaper", _("Contre-plat et garde avant"), "open", ("pages", "binding"), GRID),
    _zone("page_left", _("Page de gauche"), "open", ("pages",), GRID),
    _zone("page_right", _("Page de droite"), "open", ("pages",), GRID),
    _zone("gutter", _("Pli central (gouttière intérieure)"), "open", ("binding", "pages"), VERTICAL),
    _zone("back_endpaper", _("Contre-plat et garde arrière"), "open", ("pages", "binding"), GRID),
    _zone("top_edge", _("Tranche de tête (dessus)"), "edges", ("edges", "sanitary"), ALONG),
    _zone("fore_edge", _("Tranche de gouttière (face)"), "edges", ("edges", "sanitary"), VERTICAL),
    _zone("bottom_edge", _("Tranche de queue (dessous)"), "edges", ("edges", "sanitary"), ALONG),
    _zone("front_hinge", _("Charnière avant"), "binding", ("binding", "spine"), {**SIDES, **VERTICAL}),
    _zone("back_hinge", _("Charnière arrière"), "binding", ("binding", "spine"), {**SIDES, **VERTICAL}),
    _zone("text_block", _("Corps d’ouvrage (cahiers, couture, agrafes)"), "binding", ("binding",), VERTICAL),
    _zone("front_border_top", _("Bordure supérieure de la première"), "corners", ("cover", "corner"), WHOLE),
    _zone("front_border_fore", _("Bordure extérieure de la première"), "corners", ("cover", "corner"), WHOLE),
    _zone("front_border_bottom", _("Bordure inférieure de la première"), "corners", ("cover", "corner"), WHOLE),
    _zone("corner_front_top", _("Coin supérieur, côté première"), "corners", ("corner",), CORNER_PARTS),
    _zone("corner_front_bottom", _("Coin inférieur, côté première"), "corners", ("corner",), CORNER_PARTS),
    _zone("corner_back_top", _("Coin supérieur, côté quatrième"), "corners", ("corner",), CORNER_PARTS),
    _zone("corner_back_bottom", _("Coin inférieur, côté quatrième"), "corners", ("corner",), CORNER_PARTS),
    _zone("jacket_front", _("Jaquette : face avant"), "annex", ("cover", "annex"), GRID),
    _zone("jacket_flap_front", _("Jaquette : rabat avant"), "annex", ("cover", "annex"), VERTICAL),
    _zone("jacket_flap_back", _("Jaquette : rabat arrière"), "annex", ("cover", "annex"), VERTICAL),
    _zone("annex_items", _("Éléments joints (poster, carte, livret, disque)"), "annex", ("annex",), WHOLE),
    _zone("whole_book", _("Livre complet"), "annex", ("sanitary", "annex", "edges"), WHOLE),
    # Lot L11-O : des ensembles complets, choisis d'un geste. Une anomalie sur un ensemble (« Dos absent » sur le dos
    # complet) est une seule anomalie, qui recouvre toutes ses parties.
    _zone("cover_all", _("Couverture complète (1re et 4e)"), "front", ("cover", "corner", "sanitary"), WHOLE),
    _zone("spine_all", _("Dos complet"), "spine", ("spine", "binding", "sanitary"), WHOLE),
    _zone("binding_all", _("Reliure complète"), "binding", ("binding", "spine"), WHOLE),
    _zone("edges_all", _("Toutes les tranches"), "edges", ("edges", "sanitary"), WHOLE),
    _zone("pages_all", _("Ensemble des pages"), "open", ("pages", "binding", "sanitary"), WHOLE),
)
ZONES_BY_CODE: dict[str, Zone] = {zone.code: zone for zone in ZONES}
#: Les ensembles et les parties qu'ils recouvrent : choisir « Dos complet » montre le dos et ses coiffes sur le livre.
GROUPS: dict[str, tuple[str, ...]] = {
    "cover_all": (
        "front_cover", "back_cover", "front_corner_top", "front_corner_bottom", "back_corner_top",
        "back_corner_bottom", "front_border_top", "front_border_fore", "front_border_bottom",
    ),
    "spine_all": ("spine", "spine_head", "spine_tail"),
    "binding_all": ("front_hinge", "back_hinge", "text_block", "gutter"),
    "edges_all": ("top_edge", "fore_edge", "bottom_edge"),
    "pages_all": ("page_left", "page_right", "text_block", "gutter", "top_edge", "fore_edge", "bottom_edge"),
}  # fmt: skip
GROUPS["whole_book"] = tuple(zone.code for zone in ZONES if zone.code not in GROUPS and zone.code != "whole_book")
#: L'ordre des ensembles proposés au-dessus du livre, comme dans la maquette validée.
GROUP_ORDER: tuple[str, ...] = ("whole_book", "cover_all", "spine_all", "binding_all", "edges_all", "pages_all")
#: Où dessiner, sur les vues 2D, le repère d'une anomalie posée sur un ensemble.
GROUP_ANCHORS: dict[str, str] = {
    "whole_book": "whole_book",
    "cover_all": "front_cover",
    "spine_all": "spine",
    "binding_all": "text_block",
    "edges_all": "fore_edge",
    "pages_all": "page_right",
}

# --- Droits -----------------------------------------------------------------------------------------------------------
VIEW = "condition.view"  # voir l'état, les constats et les photos (jamais le lecteur)
RECORD = "condition.record"  # faire un constat : départ, retour, contrôle, photos
SKIP = "condition.skip"  # laisser partir un livre sans contrôle, avec motif
CORRECT = "condition.correct"  # corriger un constat validé (révision), retirer une photo
PROPOSE = "condition.propose"  # proposer un type d'anomalie (remarque) en attente de validation
MANAGE = "condition.manage"  # administrer le référentiel, la conservation des photos et les réglages du carnet
#: Lire le lecteur d'un prêt dans l'historique : le droit existant des historiques de prêt, rien de plus.
READER = "circulation.history"

#: Réglages (table `settings`) : le contrôle au départ et au retour est « proposé » ou « obligatoire ».
SETTING_DEPARTURE = "condition.departure_check"
SETTING_RETURN = "condition.return_check"
CHECK_MODES: dict[str, str] = {"proposed": _("Proposé"), "required": _("Obligatoire")}
DEFAULT_CHECK = "proposed"
SETTING_CATALOG_VERSION = "condition.catalog_version"
SETTING_PHOTO_RETENTION = "condition.photo_retention_months"
DEFAULT_PHOTO_RETENTION = 36  # mois après la clôture du prêt (ou la validation d'un constat hors prêt)
UNDOCUMENTED = _("État initial non documenté")
