# SPDX-License-Identifier: EUPL-1.2
"""BiblyO Illustration Pack 1.0 (lot L12-J) : les illustrations peintes validées par le Club, en WebP.

Images raster créées dans ChatGPT pour biblyO, découpées dans les planches validées puis optimisées ; il n'en
existe pas de source vectorielle. Elles complètent les dessins SVG du lot I (`illustrations.py`), qui restent le
repli : petites tailles, classifications non couvertes, libellé différent du texte peint dans le badge.

Règles (docs/design/illustrations-pack.md) :
- un badge peint porte un libellé français ; il ne remplace un dessin que si ce texte est exactement le vrai
  libellé (accents et casse mis à part), ou par une équivalence validée par le Club (« BD » pour « Bande
  dessinée », « Art » pour « Arts », « Conte » pour « Contes ») ; le vrai libellé reste alors écrit ;
- les illustrations sont des décorations, jamais des données ; les personnages sont fictifs et ne représentent
  jamais un auteur ;
- aucune image n'est recolorée selon le thème : les fonds incorporés se présentent en vignettes.
"""

from __future__ import annotations

from dataclasses import dataclass

from biblyo.core import i18n
from biblyo.core.i18n import _
from biblyo.core.text import normalize

#: Dossier des fichiers dans `static/`, distinct des feuilles SVG du lot I.
PACK_DIR = "illustrations/pack"


@dataclass(frozen=True, slots=True)
class PackImage:
    """Une illustration du pack : son fichier, ses dimensions natives, le texte peint dedans s'il y en a un."""

    family: str
    ident: str
    label: str
    width: int
    height: int
    transparent: bool
    painted_text: str = ""

    @property
    def path(self) -> str:
        return f"{PACK_DIR}/{self.family}/{self.ident}.webp"


def _i(family: str, ident: str, label: str, size: tuple[int, int], *, transparent: bool, text: str = "") -> PackImage:
    return PackImage(family, ident, label, size[0], size[1], transparent, text)


#: Badges de classification : le texte peint sur le ruban, relevé sur chaque image.
BADGES: tuple[PackImage, ...] = (
    _i("badges", "bd", _("Bande dessinée"), (240, 255), transparent=True, text="BD"),
    _i("badges", "roman", _("Roman"), (237, 255), transparent=True, text="Roman"),
    _i("badges", "album-jeunesse", _("Album jeunesse"), (247, 255), transparent=True, text="Album jeunesse"),
    _i("badges", "documentaire", _("Documentaire"), (243, 255), transparent=True, text="Documentaire"),
    _i("badges", "magazine", _("Magazine"), (242, 255), transparent=True, text="Magazine"),
    _i("badges", "journal", _("Journal"), (239, 255), transparent=True, text="Journal"),
    _i("badges", "manga", _("Manga"), (244, 254), transparent=True, text="Manga"),
    _i("badges", "poesie", _("Poésie"), (241, 256), transparent=True, text="Poésie"),
    _i("badges", "theatre", _("Théâtre"), (246, 256), transparent=True, text="Théâtre"),
    _i("badges", "partition", _("Partition"), (243, 256), transparent=True, text="Partition"),
    _i("badges", "conte", _("Conte"), (245, 255), transparent=True, text="Conte"),
    _i("badges", "humour", _("Humour"), (242, 255), transparent=True, text="Humour"),
    _i("badges", "aventure", _("Aventure"), (239, 251), transparent=True, text="Aventure"),
    _i("badges", "histoire", _("Histoire"), (247, 252), transparent=True, text="Histoire"),
    _i("badges", "sciences", _("Sciences"), (248, 253), transparent=True, text="Sciences"),
    _i("badges", "nature", _("Nature"), (245, 254), transparent=True, text="Nature"),
    _i("badges", "art", _("Art"), (244, 250), transparent=True, text="Art"),
    _i("badges", "cuisine", _("Cuisine"), (240, 251), transparent=True, text="Cuisine"),
    _i("badges", "fantastique", _("Fantastique"), (247, 263), transparent=True, text="Fantastique"),
    _i("badges", "policier", _("Policier"), (247, 262), transparent=True, text="Policier"),
    _i("badges", "biographie", _("Biographie"), (250, 262), transparent=True, text="Biographie"),
    _i("badges", "patrimoine", _("Patrimoine"), (247, 263), transparent=True, text="Patrimoine"),
    _i("badges", "periodique", _("Périodique"), (250, 263), transparent=True, text="Périodique"),
    _i("badges", "serie", _("Série"), (242, 264), transparent=True, text="Série"),
    _i("badges-complementaires", "science-fiction", _("Science-fiction"), (233, 219), transparent=False,
       text="Science-fiction"),
    _i("badges-complementaires", "musique", _("Musique"), (232, 216), transparent=False, text="Musique"),
    _i("badges-complementaires", "voyage", _("Voyage"), (237, 218), transparent=False, text="Voyage"),
    _i("badges-complementaires", "livre-ancien", _("Livre ancien"), (236, 231), transparent=False,
       text="Livre ancien"),
    _i("badges-complementaires", "classique", _("Classique"), (237, 231), transparent=False, text="Classique"),
)  # fmt: skip
_BADGE_BY_TEXT = {normalize(item.painted_text): item for item in BADGES}
_BADGE_BY_ID = {item.ident: item for item in BADGES}

#: Équivalences validées par le Club le 9 décembre 2026 : libellé métier (normalisé) → badge peint. Le libellé
#: métier et les filtres du catalogue ne changent pas ; il reste écrit sous le badge.
EQUIVALENTS: dict[str, str] = {"bande dessinee": "bd", "arts": "art", "contes": "conte"}

#: Univers littéraires (fond incorporé) : la clé d'univers de `illustrations.UNIVERSES` → illustration peinte.
#: « Aventure maritime » (aventure, voyage) reçoit « Aventure et mystère », sa légende dit ce qu'on voit ;
#: « Enquête en ville » et « Scène et arts » n'ont pas d'équivalent peint et gardent leur dessin SVG.
UNIVERSES: dict[str, PackImage] = {
    "maritime": _i("univers", "aventure-mystere", _("Aventure et mystère"), (466, 203), transparent=False),
    "merveilleux": _i("univers", "merveilleux", _("Monde merveilleux"), (466, 204), transparent=False),
    "spatial": _i("univers", "spatial", _("Espace et futur"), (463, 192), transparent=False),
    "nature": _i("univers", "nature", _("Nature sauvage"), (463, 197), transparent=False),
    "histoire": _i("univers", "histoire", _("Traces du passé"), (463, 202), transparent=False),
    "enfance": _i("univers", "enfance", _("Enfance et lecture"), (457, 212), transparent=False),
    "savoirs": _i("univers", "savoirs", _("Savoirs et découvertes"), (461, 213), transparent=False),
    "rire": _i("univers", "rire", _("Bonne humeur"), (460, 215), transparent=False),
}

#: Ambiances détourées (fond transparent) : décors de la barre latérale, de l'en-tête et des écrans vides.
AMBIANCES: dict[str, PackImage] = {
    item.ident: item
    for item in (
        _i("ambiances", "coin-lecture", _("Coin lecture"), (441, 409), transparent=True),
        _i("ambiances", "paysage-livres", _("Paysage et livres"), (948, 360), transparent=True),
        _i("ambiances", "bibliotheque", _("Bibliothèque"), (489, 368), transparent=True),
        _i("ambiances", "etagere", _("Étagère"), (490, 353), transparent=True),
        _i("ambiances", "loupe-livre", _("Recherche"), (480, 316), transparent=True),
        _i("ambiances", "livres-lanterne", _("Livres et lanterne"), (450, 324), transparent=True),
    )
}

#: Personnages entièrement fictifs (fond incorporé) : décor des écrans vides, jamais le portrait d'un auteur.
CHARACTERS: dict[str, PackImage] = {
    item.ident: item
    for item in (
        _i("personnages", "personnage-06", _("Personnage fictif"), (220, 212), transparent=False),
        _i("personnages", "personnage-09", _("Personnage fictif"), (227, 212), transparent=False),
    )
}


def enabled() -> bool:
    """Les badges peints sont en français : une autre langue d'interface garde les dessins SVG."""
    return i18n.LOCALE.startswith("fr")


def badge(label: str | None) -> PackImage | None:
    """Le badge peint dont le texte est ce libellé (accents et casse mis à part) ou son équivalent validé, sinon
    `None`."""
    if not enabled() or not label:
        return None
    key = normalize(label)
    return _BADGE_BY_TEXT.get(key) or _BADGE_BY_ID.get(EQUIVALENTS.get(key, ""))


def says(image: PackImage | None, label: str | None) -> bool:
    """Vrai si le texte peint est exactement ce libellé : il tient alors lieu de libellé visible (lu à part)."""
    return image is not None and normalize(image.painted_text) == normalize(label)


def series_badge(periodical: bool = False) -> PackImage | None:
    """Le badge « Série » ou « Périodique » : son texte est le genre de la pastille, le titre s'écrit dessous."""
    return _BADGE_BY_ID["periodique" if periodical else "serie"] if enabled() else None


def universe(key: str | None) -> PackImage | None:
    return UNIVERSES.get(key or "")


def ambiance(key: str) -> PackImage:
    return AMBIANCES[key]


def character(key: str) -> PackImage:
    return CHARACTERS[key]


def used_files() -> list[str]:
    """Tous les fichiers du pack que biblyO affiche : ceux livrés dans `static/`, ni plus ni moins."""
    items = [*BADGES, *UNIVERSES.values(), *AMBIANCES.values(), *CHARACTERS.values()]
    return sorted({item.path for item in items})
