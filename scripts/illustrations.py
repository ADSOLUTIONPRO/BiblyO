#!/usr/bin/env python3
# SPDX-License-Identifier: EUPL-1.2
"""Illustrations originales de biblyO (lot L12-C), dessinées ici en SVG : ce fichier est leur source éditable.

Aucune image n'est reprise d'ailleurs : chaque tracé est écrit ci-dessous, à partir de formes simples. La maquette
validée n'a servi que de référence d'ambiance ; ses personnages, couvertures, portraits et logos ne sont pas repris.

Dans le dépôt :
- `src/biblyo/static/illustrations/pictos.svg` : pictogrammes d'une couleur (`currentColor`), qui suivent le thème ;
- `src/biblyo/static/illustrations/scenes.svg` : illustrations en couleurs, chacune en deux palettes (`id`, `id--sombre`) ;
- `docs/design/illustrations/galerie.html` : la galerie, autonome.

Usage :
  uv run python scripts/illustrations.py                  # régénère les fichiers du dépôt
  uv run python scripts/illustrations.py --verifier       # échoue si les fichiers du dépôt ne sont plus à jour
  uv run python scripts/illustrations.py --exporter DIR   # un SVG par dessin et par thème, PNG, WebP, AVIF, galerie, ZIP
"""

# ruff: noqa: E501 — les tracés des dessins sont des données : une forme par ligne se relit mieux qu'un tracé coupé.

from __future__ import annotations

import argparse
import html
import io
import math
import shutil
import sys
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from biblyo.core import illustrations as vocab

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "src" / "biblyo" / "static" / "illustrations"
GALLERY = ROOT / "docs" / "design" / "illustrations" / "galerie.html"
HEADER = (
    "Illustrations originales de biblyO, créées pour le projet (lot L12-C). Licence EUPL-1.2, "
    "Copyright © 2026 Adrien Zerbib (AD SOLUTION PRO). Généré par scripts/illustrations.py : ne pas modifier à la main."
)

# --- Palettes -----------------------------------------------------------------------------------------------------
#: Couleurs des scènes : pastels chauds sur crème, contours d'encre adoucie. Le thème sombre garde les mêmes rôles.
LIGHT: dict[str, str] = {
    "bg": "#FBF6EE", "paper": "#FFFFFF", "cream": "#FFF8EC",
    "ink": "#2C4349", "ink2": "#6B7C80", "shade": "#13252A",
    "coral": "#F2A48A", "coral2": "#E8603C", "peach": "#F8D3BF", "sand": "#F1E2C6", "butter": "#F7E2A0",
    "ochre": "#E2B872", "mint": "#CFEBDC", "green": "#A9D4B5", "green2": "#7DB892", "teal": "#9ED6CF",
    "teal2": "#5FB3A9", "sky": "#D6E8F6", "blue": "#A8C7EA", "blue2": "#6F9BD1", "indigo": "#B9BFEF",
    "violet": "#D7CBF1", "violet2": "#B39DE3", "rose": "#F6CAD7", "plum": "#DCC0DF", "slate": "#C9D4DA",
    "slate2": "#93A6B0", "wood": "#D8B48A", "wood2": "#B98E5F", "night": "#2B3E63", "night2": "#41598A",
    "star": "#FFF1BF", "snow": "#FFFFFF", "glass": "#EAF4FB",
}  # fmt: skip
DARK: dict[str, str] = {
    "bg": "#1C2629", "paper": "#3B4A4C", "cream": "#2A3336",
    "ink": "#DCE5E2", "ink2": "#9AABAD", "shade": "#000000",
    "coral": "#B8705C", "coral2": "#E8603C", "peach": "#9A6E59", "sand": "#7A6C55", "butter": "#A08B4E",
    "ochre": "#9C7A45", "mint": "#3C6553", "green": "#4F7F5E", "green2": "#5F9670", "teal": "#3E7A72",
    "teal2": "#4E978D", "sky": "#2E4A5E", "blue": "#45658B", "blue2": "#5A82B3", "indigo": "#4B5290",
    "violet": "#55477A", "violet2": "#7460A8", "rose": "#8A5566", "plum": "#6E4D72", "slate": "#4A5A62",
    "slate2": "#6C8089", "wood": "#7D6043", "wood2": "#64492F", "night": "#141F36", "night2": "#22345A",
    "star": "#F3DE93", "snow": "#DDE6EA", "glass": "#2C4252",
}  # fmt: skip
PALETTES = {"clair": LIGHT, "sombre": DARK}

#: Teinte de référence des classes illustrées : (fond doux, remplissage) dans chaque palette.
HUES: dict[str, dict[str, tuple[str, str]]] = {
    "clair": {
        "coral": ("#FCE6DE", "#F2A48A"), "butter": ("#FCF1D2", "#F5D77E"), "teal": ("#DDF2EF", "#8FD0C6"),
        "violet": ("#EFE8FA", "#C3AEEC"), "indigo": ("#E7E9FA", "#AEB6EE"), "slate": ("#E7EDF0", "#B5C5CE"),
        "ochre": ("#F8ECD9", "#E5C08A"), "green": ("#E2F2E7", "#9FD1AE"), "peach": ("#FCE9DC", "#F4BE98"),
        "sky": ("#E0EFF9", "#9FCBEB"), "rose": ("#FAE4EC", "#EFA9C1"), "plum": ("#F4E5F5", "#D6AEDA"),
        "neutral": ("#F0ECE5", "#D9D2C6"),
    },
    "sombre": {
        "coral": ("#3A2620", "#8E5443"), "butter": ("#3A321E", "#8C7440"), "teal": ("#1C3532", "#3F7C73"),
        "violet": ("#2D2740", "#6A5893"), "indigo": ("#262A44", "#5A639E"), "slate": ("#263035", "#5A6D77"),
        "ochre": ("#382E1F", "#86663A"), "green": ("#1E3426", "#4E7F5C"), "peach": ("#3A2B20", "#8E6243"),
        "sky": ("#1D3240", "#4A7896"), "rose": ("#3B2530", "#8E5068"), "plum": ("#35263A", "#7B5682"),
        "neutral": ("#273033", "#56605F"),
    },
}  # fmt: skip


# --- Formes -------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Shape:
    """Une forme. Pictogramme : `role` t (teinté), l (trait), s (plein). Scène : couleurs nommées de la palette."""

    tag: str
    attrs: tuple[tuple[str, str], ...]
    role: str = "l"
    fill: str = ""
    stroke: str = ""
    width: float = 0.0
    opacity: float = 1.0


def _attrs(values: dict[str, object]) -> tuple[tuple[str, str], ...]:
    return tuple((key.rstrip("_").replace("_", "-"), _num(value)) for key, value in values.items())


def _num(value: object) -> str:
    if isinstance(value, float):
        return f"{value:.2f}".rstrip("0").rstrip(".")
    return str(value)


def T(tag: str, **attrs: object) -> Shape:
    return Shape(tag, _attrs(attrs), "t")


def L(tag: str, **attrs: object) -> Shape:
    return Shape(tag, _attrs(attrs), "l")


def S(tag: str, **attrs: object) -> Shape:
    return Shape(tag, _attrs(attrs), "s")


def F(tag: str, fill: str, stroke: str = "", sw: float = 0.0, opacity: float = 1.0, **attrs: object) -> Shape:
    """Forme de scène : remplissage et contour (`sw` : épaisseur) pris dans la palette (`none` pour aucun)."""
    return Shape(tag, _attrs(attrs), "f", fill, stroke, sw, opacity)


def _tag(shape: Shape, extra: Iterable[tuple[str, str]] = ()) -> str:
    attrs = " ".join(f'{key}="{html.escape(value)}"' for key, value in (*shape.attrs, *extra))
    return f"<{shape.tag} {attrs}/>"


def render_picto(shapes: list[Shape]) -> str:
    """Pictogramme d'une couleur : trait `currentColor`, aplats teintés à 18 %."""
    body = []
    for shape in shapes:
        if shape.role == "t":
            body.append(_tag(shape, (("fill", "currentColor"), ("fill-opacity", ".18"))))
        elif shape.role == "s":
            body.append(_tag(shape, (("fill", "currentColor"), ("stroke", "none"))))
        else:
            body.append(_tag(shape))
    return (
        '<g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        + "".join(body)
        + "</g>"
    )


def render_colored(shapes: list[Shape], palette: dict[str, str], fill: str, ink: str) -> str:
    """Pictogramme en couleurs (illustration riche) : aplats de la teinte, trait d'encre."""
    body = []
    for shape in shapes:
        if shape.role == "t":
            body.append(_tag(shape, (("fill", fill), ("stroke", ink))))
        elif shape.role == "s":
            body.append(_tag(shape, (("fill", ink), ("stroke", "none"))))
        elif shape.role == "f":
            body.append(render_scene_shape(shape, palette))
        else:
            body.append(_tag(shape, (("fill", "none"), ("stroke", ink))))
    return '<g stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + "".join(body) + "</g>"


def render_scene_shape(shape: Shape, palette: dict[str, str]) -> str:
    extra = [("fill", palette.get(shape.fill, shape.fill or "none"))]
    if shape.stroke:
        extra += [("stroke", palette.get(shape.stroke, shape.stroke)), ("stroke-width", _num(shape.width or 2.0))]
        extra += [("stroke-linecap", "round"), ("stroke-linejoin", "round")]
    if shape.opacity < 1:
        extra.append(("opacity", _num(shape.opacity)))
    return _tag(shape, extra)


# --- Pictogrammes (grille 32 × 32, trait de 2) ----------------------------------------------------------------------
def book(x: float, y: float, w: float, h: float, spine: float = 4) -> list[Shape]:
    return [T("rect", x=x, y=y, width=w, height=h, rx=2), L("path", d=f"M{x + spine} {y}v{h}")]


def person(cx: float, head: float, r: float, base: float, half: float) -> list[Shape]:
    return [
        T("circle", cx=cx, cy=head, r=r),
        T("path", d=f"M{cx - half} {base}c0-{half * 0.62:.1f} {half * 0.44:.1f}-{half:.1f} {half}-{half}"
                    f"s{half} {half * 0.38:.1f} {half} {half}z"),
    ]  # fmt: skip


def calendar() -> list[Shape]:
    return [T("rect", x=4, y=6, width=24, height=22, rx=3), L("path", d="M4 12h24M10 3v5M22 3v5")]


def gear(cx: float, cy: float, r_out: float, r_in: float, teeth: int) -> str:
    points = []
    for index in range(teeth * 2):
        angle = math.pi * index / teeth
        radius = r_out if index % 2 == 0 else r_in
        for offset in (-0.18, 0.18):
            a = angle + offset * math.pi / teeth * 2
            points.append(f"{cx + radius * math.cos(a):.1f},{cy + radius * math.sin(a):.1f}")
    return " ".join(points)


def star(cx: float, cy: float, r: float, inner: float = 0.45, points: int = 5) -> str:
    coords = []
    for index in range(points * 2):
        radius = r if index % 2 == 0 else r * inner
        angle = -math.pi / 2 + math.pi * index / points
        coords.append(f"{cx + radius * math.cos(angle):.1f},{cy + radius * math.sin(angle):.1f}")
    return " ".join(coords)


OPEN_BOOK = "M4 9c4-2 8-2 12 1c4-3 8-3 12-1v17c-4-2-8-2-12 1c-4-3-8-3-12-1z"
BUBBLE = "M6 5h20a3 3 0 0 1 3 3v12a3 3 0 0 1-3 3H15l-6 5v-5H6a3 3 0 0 1-3-3V8a3 3 0 0 1 3-3z"
GLOBE = [T("circle", cx=16, cy=16, r=12), L("path", d="M4 16h24M16 4c4.5 4 4.5 20 0 24M16 4c-4.5 4-4.5 20 0 24")]

PICTOS: dict[str, list[Shape]] = {
    # B2 — informations bibliographiques
    "titre": [T("rect", x=7, y=3, width=18, height=26, rx=2), L("path", d="M11 10h10M11 14.5h6"), L("path", d="M11 24h4")],
    "auteur": [*person(13, 10, 5, 28, 9), T("path", d="M22 15l6-6 2.2 2.2-6 6-3 .8z")],
    "scenariste": [T("path", d=BUBBLE), L("path", d="M9 11h14M9 15.5h9")],
    "dessinateur": [T("path", d="M7 23l2-6L20 6l4 4L13 21z"), L("path", d="M18 8l4 4M4 28c4-2 8 .5 12-1.5 3-1.5 6-1 9 0")],
    "illustrateur": [
        T("path", d="M16 4C9.4 4 4 9.2 4 15.6 4 22.4 9.2 28 15 28c2 0 2.6-1.4 2.6-2.8s.9-3.2 3-3.2H24c2.5 0 4-2 4-5C28 9.2 22.6 4 16 4z"),
        S("circle", cx=10, cy=14, r=1.8), S("circle", cx=15, cy=9.5, r=1.8), S("circle", cx=21, cy=10.5, r=1.8),
        S("circle", cx=10.5, cy=20, r=1.8),
    ],
    "traducteur": [
        T("rect", x=3, y=4, width=15, height=11, rx=2.5), T("rect", x=14, y=15, width=15, height=11, rx=2.5),
        L("path", d="M7 8.5h7M7 11.5h4M18 19.5h7M18 22.5h4M7 15v3.5l3-3.5M25 26v3l-3-3"),
    ],
    "editeur": [T("path", d="M4 13L16 4l12 9v15H4z"), L("path", d="M10 18.5c2-1 4-1 6 .5 2-1.5 4-1.5 6-.5v6c-2-1-4-1-6 .5-2-1.5-4-1.5-6-.5zM16 19v6")],
    "annee": [*calendar(), S("circle", cx=10, cy=17, r=1.5), S("circle", cx=16, cy=17, r=1.5), S("circle", cx=22, cy=17, r=1.5), S("circle", cx=10, cy=22.5, r=1.5), S("circle", cx=16, cy=22.5, r=1.5)],
    "date-publication": [*calendar(), L("path", d="M11 19.5l3.2 3.2 6.3-6.3")],
    "date-impression": [
        T("rect", x=8, y=3, width=16, height=8, rx=1), T("rect", x=3, y=11, width=26, height=12, rx=2.5),
        T("rect", x=9, y=18, width=14, height=10, rx=1), L("path", d="M12.5 22h7M12.5 25h4"), S("circle", cx=24.5, cy=15, r=1.3),
    ],
    "depot-legal": [T("circle", cx=16, cy=7, r=3.5), L("path", d="M14.2 10.3l-.7 4.2M17.8 10.3l.7 4.2"), T("rect", x=6, y=14.5, width=20, height=6.5, rx=2), L("path", d="M5 27h22M9 24h14")],
    "isbn": [T("rect", x=7, y=3, width=18, height=26, rx=2), L("path", d="M11 9v10M13.5 9v10M17 9v10M19.5 9v10M21 9v10M11 23.5h10")],
    "issn": [T("rect", x=6, y=3, width=20, height=26, rx=1.5), L("path", d="M10 8h12"), T("circle", cx=19.5, cy=15, r=3.2), L("path", d="M10 20v5M12.5 20v5M15 20v5")],
    "ean": [T("rect", x=3, y=4, width=26, height=24, rx=3), L("path", d="M7.5 8v12M10.5 8v12M14 8v12M17 8v12M20.5 8v12M24.5 8v12M7.5 24h4M14 24h4M20.5 24h4")],
    "identifiants": [L("path", d="M12.5 4l-3 24M22.5 4l-3 24M5 11.5h23M4 20.5h23")],
    "public": [*person(11, 9, 4, 27, 8), *person(23.5, 14.5, 3, 27, 5.5)],
    "type-document": [L("path", d="M12 5h16v17M8 8h16v17"), T("rect", x=4, y=11, width=16, height=17, rx=2), L("path", d="M8 17h8M8 21h5")],
    "serie": [
        T("rect", x=4, y=6, width=6, height=22, rx=1.5), T("rect", x=12, y=6, width=6, height=22, rx=1.5),
        T("path", d="M20.5 9.2l5.8-1.6 4.4 19.4-5.8 1.4z"), L("path", d="M4 11h6M12 11h6M21.6 13.8l5.8-1.4"),
    ],
    "tome": [T("rect", x=10, y=3, width=12, height=26, rx=2), L("path", d="M10 8h12M10 24h12M14.8 14l2-1.5V19")],
    "collection": [
        L("path", d="M3 27h26"), T("rect", x=5, y=8, width=5, height=19, rx=1), T("rect", x=11, y=8, width=5, height=19, rx=1),
        T("rect", x=17, y=8, width=5, height=19, rx=1), T("path", d="M23.5 26.6l3.7-17.5 3 .6-3.7 17.5z"), L("path", d="M5 12.5h17"),
    ],
    "resume": [T("path", d="M8 3h11l6 6v20H8z"), L("path", d="M19 3v6h6M11.5 14h10M11.5 18h10M11.5 22h6")],
    "classification": [
        T("rect", x=12, y=3, width=8, height=6, rx=1.5), T("rect", x=3, y=21, width=8, height=6, rx=1.5),
        T("rect", x=12, y=21, width=8, height=6, rx=1.5), T("rect", x=21, y=21, width=8, height=6, rx=1.5),
        L("path", d="M16 9v6M7 21v-6h18v6M16 15v6"),
    ],
    "genre": [T("path", d="M9 3h14v26l-7-6-7 6z"), L("polygon", points=star(16, 11.5, 4.2))],
    "mots-cles": [T("path", d="M4 6v9.2l12.6 12.6a2 2 0 0 0 2.8 0l8.4-8.4a2 2 0 0 0 0-2.8L15.2 4H6a2 2 0 0 0-2 2z"), S("circle", cx=10, cy=10, r=2.2)],
    "pages": [T("path", d=OPEN_BOOK), L("path", d="M16 10v17M7.5 13.5c2.5-1 5-1 7 0M7.5 17.5c2.5-1 5-1 7 0M17.5 13.5c2-1 4.5-1 7 0M17.5 17.5c2-1 4.5-1 7 0")],
    "format": [T("rect", x=10, y=10, width=12, height=16, rx=2), L("path", d="M4 9V4h5M4 4l5 5M28 23v5h-5M28 28l-5-5")],
    "dimensions": [T("rect", x=3, y=10, width=26, height=12, rx=2), L("path", d="M8 10v4.5M13 10v6.5M18 10v4.5M23 10v6.5")],
    "langue": GLOBE,
    "provenance": [T("path", d="M16 29s9-8.4 9-15a9 9 0 0 0-18 0c0 6.6 9 15 9 15z"), L("circle", cx=16, cy=14, r=3.3)],
    "acquisition": [T("path", d="M6 11h20l-1.8 17H7.8z"), L("path", d="M11 14V9a5 5 0 0 1 10 0v5")],
    # B6 — gestion physique
    "exemplaire": [*book(5, 4, 16, 24), T("rect", x=17, y=17, width=12, height=8, rx=1.5), L("path", d="M20.5 21h5")],
    "code-barres": [T("rect", x=3, y=7, width=26, height=18, rx=3), L("path", d="M8 11v10M11 11v10M15 11v10M18 11v10M22 11v10M24.5 11v10")],
    "inventaire": [T("rect", x=6, y=5, width=20, height=24, rx=2), T("rect", x=11, y=3, width=10, height=5, rx=1.5), L("path", d="M10 14l2 2 3.2-3.2M18 14.5h5M10 21l2 2 3.2-3.2M18 21.5h5")],
    "etiquette": [T("rect", x=9, y=3, width=14, height=26, rx=2), T("rect", x=9, y=16, width=14, height=8, rx=1), L("path", d="M12.5 20h7")],
    "etagere": [
        L("path", d="M3 13h26M3 27h26"), T("rect", x=5, y=5, width=4, height=8), T("rect", x=10, y=4, width=4, height=9),
        T("rect", x=15, y=6, width=4, height=7), T("path", d="M21 13l3.2-7.6 2.8 1.2-3.2 7.6z"), T("rect", x=5, y=18, width=4, height=9),
        T("rect", x=10, y=19, width=5, height=8), T("rect", x=16, y=17, width=4, height=10),
    ],
    "meuble": [T("rect", x=5, y=3, width=22, height=25, rx=1.5), L("path", d="M5 11.5h22M5 20h22M8 28v2M24 28v2M9 8v3.5M12 7v4.5M15 8.5v3M9 16.5V20M12.5 16V20")],
    "rayonnage": [L("path", d="M16 4v24M10 28h12"), T("rect", x=5, y=6, width=22, height=8, rx=1.5), L("path", d="M9 10h9")],
    "rangement": [T("path", d="M4 13h24v14H4z"), L("path", d="M4 13l3.5-6h17l3.5 6M13 18h6")],
    "deplacement": [*book(4, 9, 11, 16, 3), L("path", d="M19 17h10M25 13l4 4-4 4")],
    "pret": [*book(4, 6, 14, 20), L("path", d="M20 16h9M25 12l4 4-4 4")],
    "retour": [*book(14, 6, 14, 20), L("path", d="M3.5 20.5V17a5 5 0 0 1 5-5h7.5M12.5 8.5L16 12l-3.5 3.5")],
    "reservation": [T("path", d="M7 3h12v24l-6-5-6 5z"), T("circle", cx=23, cy=21, r=6.5), L("path", d="M23 18v3.3l2.3 1.4")],
    "disponible": [*book(4, 4, 15, 22), T("circle", cx=23, cy=22, r=6.5), L("path", d="M20.2 22l2 2 3.8-3.8")],
    "emprunte": [*book(4, 4, 15, 22), T("circle", cx=23, cy=22, r=6.5), L("path", d="M20.6 24.4l4.8-4.8M21.8 19.6h3.6v3.6")],
    "a-controler": [*book(4, 4, 14, 20, 3.5), T("circle", cx=20, cy=19, r=6), L("path", d="M24.4 23.4L29 28")],
    "a-nettoyer": [T("rect", x=4, y=15, width=16, height=12, rx=3), L("path", d="M4 21h16"), L("circle", cx=23.5, cy=9, r=3), L("circle", cx=27, cy=16, r=1.8), L("circle", cx=17, cy=7, r=1.8)],
    "a-reparer": [T("rect", x=3, y=11.5, width=26, height=9, rx=4.5, transform="rotate(-38 16 16)"), L("path", d="M13.8 13.8l4.4 4.4"), S("circle", cx=13.2, cy=17.4, r=1.1), S("circle", cx=18.8, cy=14.6, r=1.1)],
    "deteriore": [T("path", d="M7 3h13l5 5v6l-3 2 3 3-3 3 3 3v4H7z"), L("path", d="M11 11h7M11 16h5M11 21h6")],
    "manquant": [L("rect", x=8, y=4, width=16, height=24, rx=2, stroke_dasharray="3.2 3"), L("path", d="M13.3 13a2.8 2.8 0 1 1 4 2.5c-.8.4-1.3 1-1.3 1.9v.9"), S("circle", cx=16, cy=22.3, r=1.3)],
    "retire": [T("rect", x=4, y=6, width=24, height=7, rx=1.5), T("path", d="M6 13h20v14H6z"), L("path", d="M12 19.5h8")],
    "carnet-etat": [T("rect", x=8, y=3, width=19, height=26, rx=2), L("path", d="M5 8.5h5M5 14h5M5 19.5h5M5 25h5M12 16.5h3l2-4.5 3 9 2-4.5h2")],
    "photo-anomalie": [T("path", d="M4 10h5l2.2-3.5h9.6L23 10h5v16H4z"), L("circle", cx=16, cy=17.5, r=5), S("circle", cx=24.5, cy=13.5, r=1.2)],
    "historique": [T("circle", cx=17, cy=17, r=11), L("path", d="M6.2 15A11 11 0 1 1 9 24.8M4 9.5v5.5h5.5M17 11v6.5l4 2.5")],
    # B3 — types de document (codes de la table document_types)
    "doc-livre": [*book(7, 3, 18, 26), L("path", d="M15 9h6")],
    "doc-bd": [T("rect", x=4, y=8, width=16, height=21, rx=2), L("path", d="M4 18h16M12 8v10"), T("path", d="M17 3h11a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2h-5l-4 3v-3h-2a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z")],
    "doc-manga": [T("rect", x=10, y=4, width=18, height=24, rx=2), L("path", d="M24 4v24M3 11h4.5M2 16h6M3 21h4.5"), L("path", d="M13.5 13.5h6M13.5 17.5h4")],
    "doc-comics": [T("polygon", points=star(16, 16, 13, 0.62, 9)), L("path", d="M12.5 15.5l3 3 5-6")],
    "doc-revue": [L("path", d="M10 3h16v23"), T("rect", x=6, y=6, width=16, height=23, rx=1.5), L("path", d="M10 11h8M10 15h8M10 19h5")],
    "doc-magazine": [T("rect", x=7, y=3, width=18, height=26, rx=1.5), L("path", d="M10.5 8h11M10.5 25h6"), T("circle", cx=16, cy=16.5, r=4.5)],
    "doc-journal": [T("path", d="M4 6h19v19a3 3 0 0 0 3 3H7a3 3 0 0 1-3-3z"), L("path", d="M23 10h5v15a3 3 0 0 1-3 3M8 10.5h11M8 15h4.5M14.5 15H19M8 19h4.5M14.5 19H19M8 23h11")],
    "doc-documentaire": [*book(4, 3, 15, 22, 3.5), T("circle", cx=21, cy=19, r=5.5), L("path", d="M25 23l4 4")],
    "doc-album": [T("rect", x=3, y=8, width=26, height=18, rx=2), L("path", d="M16 8v18M19 22l3.2-4.2 4.3 4.7"), T("circle", cx=9.5, cy=14.5, r=2.6)],
    "doc-ancien": [*book(6, 4, 20, 24), T("rect", x=21, y=13, width=7, height=6, rx=1.5), L("path", d="M13.5 9h6M13.5 23h6")],
    "doc-partition": [T("rect", x=5, y=4, width=22, height=24, rx=2), L("path", d="M8 9.5h16M8 12.5h16M8 15.5h16M15.2 22V15l5.3 1.3"), S("circle", cx=13, cy=22, r=2.3)],
    "doc-autre": [T("path", d="M8 3h11l6 6v20H8z"), L("path", d="M19 3v6h6")],
    # B5 — publics (les quatre valeurs de biblyO)
    "public-enfants": [*person(13, 10, 4.5, 28, 8), T("circle", cx=25, cy=8, r=3.6), L("path", d="M25 11.6c0 3-2.2 4.2-2.2 7.4")],
    "public-ados": [*person(16, 11, 5, 28, 9), L("path", d="M10.2 11a5.8 5.8 0 0 1 11.6 0"), T("rect", x=8.6, y=10, width=3.2, height=5.4, rx=1.6), T("rect", x=20.2, y=10, width=3.2, height=5.4, rx=1.6)],
    "public-adultes": [*person(16, 9.5, 5, 28, 10), T("rect", x=11, y=20.5, width=10, height=6.5, rx=1), L("path", d="M16 20.5v6.5")],
    "public-tous": [
        *person(9, 10.5, 3.5, 27, 6), *person(23, 10.5, 3.5, 27, 6), T("circle", cx=16, cy=16, r=2.6),
        T("path", d="M12 27c0-3 1.8-5 4-5s4 2 4 5z"),
    ],
    # B4 — classes illustrées (pictogramme ; l'illustration riche est dans scenes.svg)
    "cl-bd": [T("path", d=BUBBLE), L("path", d="M16 9v6"), S("circle", cx=16, cy=19, r=1.4)],
    "cl-humour": [T("circle", cx=16, cy=16, r=12), S("circle", cx=12, cy=13, r=1.6), S("circle", cx=20, cy=13, r=1.6), L("path", d="M10.5 18.5a6 6 0 0 0 11 0")],
    "cl-aventure": [T("circle", cx=16, cy=16, r=12), T("path", d="M21 11l-3 7-7 3 3-7z"), L("path", d="M16 4v2.5M16 25.5V28M4 16h2.5M25.5 16H28")],
    "cl-fantastique": [L("path", d="M5 27L18.5 13.5"), T("polygon", points=star(22, 9.5, 6)), S("circle", cx=8, cy=9, r=1.4), S("circle", cx=27, cy=20, r=1.4), S("circle", cx=13, cy=5, r=1.1)],
    "cl-sf": [
        T("path", d="M16 3c5 3.2 7.2 9.4 6 16l-3 3h-6l-3-3c-1.2-6.6 1-12.8 6-16z"), L("circle", cx=16, cy=12, r=2.6),
        L("path", d="M10.4 17.5L6 21.5v4l4.8-3.2M21.6 17.5l4.4 4v4l-4.8-3.2M14 25.5l2 3.5 2-3.5"),
    ],
    "cl-policier": [T("circle", cx=13, cy=13, r=8.5), L("path", d="M19.3 19.3L28 28M9.5 11a4.5 4.5 0 0 1 3.5-3")],
    "cl-histoire": [T("path", d="M4 11L16 4l12 7z"), L("path", d="M8 13.5v10M13 13.5v10M19 13.5v10M24 13.5v10M6 23.5h20M4 27.5h24")],
    "cl-nature": [T("path", d="M6 26C6 13 14 5 27 5c0 13-8 21-21 21z"), L("path", d="M6 26L19 13")],
    "cl-animaux": [T("ellipse", cx=16, cy=21.5, rx=6.5, ry=5.5), T("circle", cx=8.5, cy=13.5, r=2.7), T("circle", cx=13.5, cy=8.5, r=2.7), T("circle", cx=19.5, cy=8.5, r=2.7), T("circle", cx=24.5, cy=13.5, r=2.7)],
    "cl-sciences": [T("path", d="M13 4v8.5L6 24.5A2.5 2.5 0 0 0 8.2 28h15.6a2.5 2.5 0 0 0 2.2-3.5L19 12.5V4z"), L("path", d="M11 4h10M9.2 20h13.6"), S("circle", cx=14, cy=24, r=1.2), S("circle", cx=18.5, cy=23, r=1)],
    "cl-technologie": [T("polygon", points=gear(16, 16, 12, 9, 8)), L("circle", cx=16, cy=16, r=3.6)],
    "cl-informatique": [T("rect", x=6, y=6, width=20, height=14, rx=2), L("path", d="M3 25h26l-2.5-5h-21zM13.5 10.5l-2.5 2.5 2.5 2.5M18.5 10.5l2.5 2.5-2.5 2.5")],
    "cl-jeunesse": [T("path", d="M16 3l8 9-8 12-8-12z"), L("path", d="M8 12h16M16 3v21M16 24c-2.2 1.6 2.2 3 0 5")],
    "cl-conte": [T("path", d="M5 24l-1.2-13 7.2 6 5-10 5 10 7.2-6L27 24z"), L("path", d="M5 28h22"), S("circle", cx=16, cy=19.5, r=1.4)],
    "cl-cuisine": [T("path", d="M9 18.5a6 6 0 0 1-1.2-11.8A7.5 7.5 0 0 1 22 6.2a6 6 0 0 1 1 12.3z"), T("rect", x=9, y=18.5, width=14, height=8.5, rx=1.5), L("path", d="M13 22.5h6")],
    "cl-arts": [T("rect", x=7, y=4, width=18, height=15, rx=1.5), L("path", d="M11 19l-4 9M21 19l4 9M16 19v9M10 15l4-5 3 3 2-2 3 4")],
    "cl-musique": [T("circle", cx=10, cy=23, r=4), T("circle", cx=23, cy=20, r=4), L("path", d="M14 23V7.5l13-3V20")],
    "cl-sport": [T("circle", cx=16, cy=16, r=12), L("path", d="M7.5 7.5c4 5 4 12 0 17M24.5 7.5c-4 5-4 12 0 17")],
    "cl-voyage": [T("rect", x=4, y=10, width=24, height=17, rx=3), L("path", d="M12 10V7.5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2V10M10 10v17M22 10v17")],
    "cl-biographie": [T("rect", x=6, y=3, width=20, height=26, rx=2), T("circle", cx=16, cy=12, r=4), L("path", d="M10 24c0-4 2.7-6 6-6s6 2 6 6")],
    "cl-poesie": [T("path", d="M26 4C16 5 9 12 8 22l-2 6 6-3c9-2 14-10 14-21z"), L("path", d="M8 24L19 13")],
    "cl-philosophie": [T("ellipse", cx=16, cy=18, rx=10, ry=10.5), L("circle", cx=12, cy=15.5, r=3), L("circle", cx=20, cy=15.5, r=3), S("circle", cx=12, cy=15.5, r=1.1), S("circle", cx=20, cy=15.5, r=1.1), L("path", d="M15 21l1 1.5 1-1.5M8 9.5l3.2 3M24 9.5l-3.2 3")],
    "cl-theatre": [
        T("path", d="M3 6c4 2 9 2 13 0v9c0 4-3 7-6.5 7S3 19 3 15z"), T("path", d="M16 13c4 1.5 9 1.5 13 0v8c0 4-3 7-6.5 7S16 25 16 21z"),
        L("path", d="M6.5 11h2M11 11h2M7 16.5c1.5 1.5 3.5 1.5 5 0M19.5 18h2M24 18h2M20 24c1.5-1.5 3.5-1.5 5 0"),
    ],
    "cl-documentaire": [T("circle", cx=16, cy=13, r=9), L("path", d="M7 13h18M16 4c2.6 2.6 2.6 15.4 0 18M9 22.5a10.5 10.5 0 0 0 14 0M16 24v4M11 28h10")],
    "cl-autre": [T("path", d="M4 6v9.2l12.6 12.6a2 2 0 0 0 2.8 0l8.4-8.4a2 2 0 0 0 0-2.8L15.2 4H6a2 2 0 0 0-2 2z"), S("circle", cx=10, cy=10, r=2.2)],
}  # fmt: skip


# --- Décors des illustrations riches -------------------------------------------------------------------------------
def dot(x: float, y: float, r: float, color: str, opacity: float = 1.0) -> Shape:
    return F("circle", color, cx=x, cy=y, r=r, opacity=opacity)


def sparkle(x: float, y: float, r: float, color: str) -> Shape:
    d = f"M{x} {y - r}C{x + r * 0.15} {y - r * 0.15} {x + r * 0.15} {y - r * 0.15} {x + r} {y}"
    d += f"C{x + r * 0.15} {y + r * 0.15} {x + r * 0.15} {y + r * 0.15} {x} {y + r}"
    d += f"C{x - r * 0.15} {y + r * 0.15} {x - r * 0.15} {y + r * 0.15} {x - r} {y}"
    d += f"C{x - r * 0.15} {y - r * 0.15} {x - r * 0.15} {y - r * 0.15} {x} {y - r}z"
    return F("path", color, d=d)


def leaf(x: float, y: float, s: float, color: str, angle: float = 0) -> Shape:
    d = f"M{x} {y}c{s * 0.2} -{s * 0.9} {s * 0.9} -{s * 1.1} {s * 1.4} -{s * 1.1}c0 {s * 0.6} -{s * 0.5} {s * 1.2} -{s * 1.4} {s * 1.1}z"
    return F("path", color, "ink", 1.4, d=d, transform=f"rotate({angle} {x} {y})")


def note(x: float, y: float, color: str) -> list[Shape]:
    return [F("path", "none", color, 2, d=f"M{x + 4} {y + 9}V{y}l6 2"), F("circle", color, cx=x + 2, cy=y + 9.5, r=2.6)]


def wave(x: float, y: float, w: float, color: str, width: float = 2) -> Shape:
    step = w / 4
    d = f"M{x} {y}" + "".join(f"q{step / 2} -{step / 3:.1f} {step} 0" for _ in range(4))
    return F("path", "none", color, width, d=d)


def trail(points: list[tuple[float, float]], color: str) -> Shape:
    d = "M" + " ".join(f"{x} {y}" for x, y in points)
    return F("path", "none", color, 2, d=d, stroke_dasharray="2 5")


#: Décor de chaque classe : quelques motifs autour du grand pictogramme (zone gauche de l'illustration 120 × 80).
DECORS: dict[str, Callable[[], list[Shape]]] = {
    "bd": lambda: [dot(18, 20, 3, "coral2", 0.5), dot(26, 20, 3, "coral2", 0.35), dot(22, 27, 3, "coral2", 0.25), F("polygon", "butter", "ink", 1.5, points=star(28, 56, 10, 0.55, 8))],
    "humour": lambda: [F("rect", "coral", x=16, y=18, width=6, height=6, rx=1, transform="rotate(20 19 21)"), dot(34, 30, 3, "teal2"), F("rect", "violet2", x=20, y=52, width=6, height=6, rx=1, transform="rotate(-15 23 55)"), dot(38, 60, 3.5, "butter")],
    "aventure": lambda: [trail([(14, 64), (26, 52), (22, 40), (36, 30), (44, 20)], "ink2"), F("path", "none", "coral2", 2.5, d="M42 14l6 6M48 14l-6 6")],
    "fantastique": lambda: [sparkle(20, 20, 7, "butter"), sparkle(36, 52, 5, "violet2"), sparkle(18, 60, 4, "star"), dot(40, 26, 2, "violet2")],
    "sf": lambda: [F("circle", "indigo", "ink", 1.5, cx=26, cy=48, r=10), F("ellipse", "none", "ink", 1.5, cx=26, cy=48, rx=17, ry=5, transform="rotate(-18 26 48)"), dot(16, 18, 1.6, "ink2"), dot(40, 16, 2, "butter"), dot(30, 26, 1.3, "ink2")],
    "policier": lambda: [F("ellipse", "ink2", cx=18, cy=58, rx=3, ry=4.6, opacity=0.55), F("ellipse", "ink2", cx=28, cy=48, rx=3, ry=4.6, opacity=0.55), F("ellipse", "ink2", cx=20, cy=36, rx=3, ry=4.6, opacity=0.55), F("ellipse", "ink2", cx=30, cy=26, rx=3, ry=4.6, opacity=0.55)],
    "histoire": lambda: [F("circle", "butter", cx=24, cy=24, r=9), F("path", "sand", "ink", 1.5, d="M10 66h34v-6H10z"), F("path", "none", "ink2", 1.5, d="M14 60v-8M22 60v-8M30 60v-8M38 60v-8")],
    "nature": lambda: [leaf(14, 30, 14, "green2", -20), leaf(30, 60, 12, "mint", 10), dot(38, 22, 3, "butter")],
    "animaux": lambda: [F("ellipse", "ochre", cx=20, cy=26, rx=4, ry=3.4, opacity=0.6), dot(16, 20, 1.6, "ochre", 0.6), dot(20, 18.5, 1.6, "ochre", 0.6), dot(24, 20, 1.6, "ochre", 0.6), F("ellipse", "ochre", cx=32, cy=56, rx=4, ry=3.4, opacity=0.6), dot(28, 50, 1.6, "ochre", 0.6), dot(32, 48.5, 1.6, "ochre", 0.6), dot(36, 50, 1.6, "ochre", 0.6)],
    "sciences": lambda: [F("ellipse", "none", "ink2", 1.5, cx=26, cy=34, rx=14, ry=5.5, transform="rotate(30 26 34)"), F("ellipse", "none", "ink2", 1.5, cx=26, cy=34, rx=14, ry=5.5, transform="rotate(-30 26 34)"), dot(26, 34, 3, "coral2"), dot(16, 62, 3, "blue", 0.8), dot(30, 60, 2, "blue", 0.8)],
    "technologie": lambda: [F("polygon", "slate", "ink", 1.5, points=gear(24, 26, 10, 7.5, 7)), F("circle", "paper", "ink", 1.5, cx=24, cy=26, r=3), F("path", "none", "butter", 3, d="M22 50l-6 10h8l-5 10")],
    "informatique": lambda: [F("path", "none", "ink2", 2, d="M22 20l-7 7 7 7M30 50h12"), dot(18, 58, 2.2, "violet2"), dot(26, 58, 2.2, "violet2"), dot(34, 58, 2.2, "violet2")],
    "jeunesse": lambda: [F("ellipse", "coral", "ink", 1.5, cx=20, cy=24, rx=7, ry=8.5), F("path", "none", "ink", 1.5, d="M20 32.5c-2 6 3 10 0 18"), F("ellipse", "teal", "ink", 1.5, cx=36, cy=40, rx=5.5, ry=6.8), F("path", "none", "ink", 1.5, d="M36 46.8c-1.5 5 2 8 0 14")],
    "conte": lambda: [sparkle(18, 22, 6, "butter"), F("path", "violet", "ink", 1.5, d="M10 68V52l6-6 6 6v16zM24 68V48l7-7 7 7v20z"), F("path", "none", "ink", 1.5, d="M16 68v-6M31 68v-8")],
    "cuisine": lambda: [F("path", "none", "ink2", 2, d="M18 34c-3-4 3-6 0-10M26 34c-3-4 3-6 0-10M34 34c-3-4 3-6 0-10"), F("path", "peach", "ink", 1.5, d="M10 40h32c0 10-7 16-16 16s-16-6-16-16z")],
    "arts": lambda: [F("path", "coral2", d="M18 18c4 6 6 9 6 12a6 6 0 0 1-12 0c0-3 2-6 6-12z", opacity=0.8), F("path", "teal2", d="M34 40c3 4.5 4.5 7 4.5 9a4.5 4.5 0 0 1-9 0c0-2 1.5-4.5 4.5-9z", opacity=0.8), dot(18, 60, 4, "butter")],
    "musique": lambda: [*note(14, 18, "violet2"), *note(30, 44, "ink2"), wave(10, 66, 34, "plum")],
    "sport": lambda: [F("path", "none", "ink2", 2.5, d="M10 30h14M6 40h16M10 50h12"), F("circle", "butter", "ink", 1.5, cx=34, cy=58, r=6)],
    "voyage": lambda: [trail([(10, 60), (22, 44), (38, 40), (46, 26)], "ink2"), F("path", "paper", "ink", 1.5, d="M44 18l8 6-5 1-2 5-2-4-4-1z")],
    "biographie": lambda: [F("path", "ochre", d="M14 20h8v8c0 5-3 8-8 9v-4c2-1 3-2.5 3-5h-3zM26 20h8v8c0 5-3 8-8 9v-4c2-1 3-2.5 3-5h-3z", opacity=0.8), wave(12, 60, 30, "ink2", 1.5)],
    "poesie": lambda: [F("ellipse", "rose", "ink", 1.2, cx=18, cy=24, rx=3.5, ry=6, transform="rotate(30 18 24)"), F("ellipse", "rose", "ink", 1.2, cx=34, cy=50, rx=3, ry=5.5, transform="rotate(-25 34 50)"), F("ellipse", "plum", "ink", 1.2, cx=20, cy=60, rx=2.6, ry=4.6, transform="rotate(70 20 60)")],
    "philosophie": lambda: [F("circle", "paper", "ink", 1.5, cx=19, cy=30, r=7), F("circle", "paper", "ink", 1.5, cx=29, cy=24, r=9), F("circle", "paper", "ink", 1.5, cx=38, cy=31, r=6.5), F("rect", "paper", x=19, y=28, width=19, height=9.5), F("path", "none", "ink", 1.5, d="M15 36.5h27"), F("circle", "paper", "ink", 1.5, cx=22, cy=46, r=3), F("circle", "paper", "ink", 1.5, cx=17, cy=54, r=2)],
    "theatre": lambda: [F("path", "coral", "ink", 1.5, d="M10 10h20c-2 16-8 28-20 36z"), F("path", "none", "ink", 1.5, d="M17 10c0 11-2 20-7 28"), F("rect", "coral2", x=10, y=8, width=22, height=4, rx=2)],
    "documentaire": lambda: [F("rect", "paper", "ink", 1.5, x=12, y=40, width=26, height=22, rx=2), F("path", "none", "ink2", 1.5, d="M17 47h16M17 52h16M17 57h9"), sparkle(24, 22, 6, "butter")],
}  # fmt: skip


def classification_scene(item: vocab.Classification, theme: str) -> str:
    """Illustration riche d'une classe : fond doux de sa teinte, décor à gauche, grand pictogramme à droite."""
    palette = PALETTES[theme]
    soft, mid = HUES[theme][item.hue]
    decor = DECORS[item.key]()
    body = [
        f'<rect width="120" height="80" rx="14" fill="{soft}"/>',
        f'<ellipse cx="84" cy="68" rx="24" ry="4.5" fill="{palette["shade"]}" opacity=".08"/>',
        *(render_scene_shape(shape, palette) for shape in decor),
        '<g transform="translate(58 10) scale(1.65)">',
        render_colored(PICTOS[item.picto], palette, mid, palette["ink"]),
        "</g>",
    ]
    return "".join(body)


# --- Scènes d'ambiance et univers (240 × 120) ---------------------------------------------------------------------
W, H = 240, 120


def sky(color: str) -> Shape:
    return F("rect", color, x=0, y=0, width=W, height=H)


def ground(color: str, y: float, curve: float = 8) -> Shape:
    return F("path", color, d=f"M0 {y}C60 {y - curve} 120 {y + curve} 240 {y - curve / 2}V{H}H0z")


def hill(color: str, x: float, y: float, w: float, h: float) -> Shape:
    return F("path", color, d=f"M{x} {y}C{x + w * 0.3} {y - h} {x + w * 0.7} {y - h} {x + w} {y}z")


def cloud(x: float, y: float, s: float, color: str = "paper") -> Shape:
    d = (
        f"M{x} {y}h{s * 2.2}a{s * 0.5} {s * 0.5} 0 0 0 0-{s}a{s * 0.7} {s * 0.7} 0 0 0-{s * 0.9}-{s * 0.5}"
        f"a{s * 0.8} {s * 0.8} 0 0 0-{s * 1.5} {s * 0.2}a{s * 0.55} {s * 0.55} 0 0 0 {0}{s * 1.3}z"
    )
    return F("path", color, opacity=0.9, d=d)


def sun(x: float, y: float, r: float, color: str = "butter") -> list[Shape]:
    return [F("circle", color, cx=x, cy=y, r=r * 1.6, opacity=0.35), F("circle", color, cx=x, cy=y, r=r)]


def moon(x: float, y: float, r: float, night: str) -> list[Shape]:
    return [F("circle", "star", cx=x, cy=y, r=r), F("circle", night, cx=x + r * 0.45, cy=y - r * 0.3, r=r * 0.85)]


def stars(points: list[tuple[float, float, float]]) -> list[Shape]:
    return [sparkle(x, y, r, "star") for x, y, r in points]


def tree(x: float, base: float, h: float, crown: str = "green", trunk: str = "wood2") -> list[Shape]:
    return [
        F("rect", trunk, x=x - 2.5, y=base - h * 0.45, width=5, height=h * 0.45, rx=2),
        F("circle", crown, "ink", 1.5, cx=x, cy=base - h * 0.62, r=h * 0.32),
    ]


def pine(x: float, base: float, h: float, color: str = "green2") -> list[Shape]:
    return [
        F("rect", "wood2", x=x - 2, y=base - h * 0.2, width=4, height=h * 0.2),
        F("path", color, "ink", 1.5, d=f"M{x} {base - h}l{h * 0.3} {h * 0.5}h-{h * 0.12}l{h * 0.2} {h * 0.3}h-{h * 0.76}"
                                       f"l{h * 0.2}-{h * 0.3}h-{h * 0.12}z"),
    ]  # fmt: skip


def books_row(x: float, base: float, colors: list[str], heights: list[float], width: float = 7) -> list[Shape]:
    shapes, cursor = [], x
    for color, height in zip(colors, heights, strict=False):
        shapes.append(F("rect", color, "ink", 1.3, x=cursor, y=base - height, width=width, height=height, rx=1))
        shapes.append(F("path", "none", "ink", 1, d=f"M{cursor} {base - height + 5}h{width}", opacity=0.5))
        cursor += width + 1.5
    return shapes


def shelf_unit(x: float, y: float, w: float, h: float, rows: int) -> list[Shape]:
    shapes = [F("rect", "wood", "ink", 1.5, x=x, y=y, width=w, height=h, rx=3)]
    inner = (h - 8) / rows
    palette = ["coral", "teal", "butter", "violet", "sky", "rose", "green", "peach", "indigo", "ochre"]
    for row in range(rows):
        base = y + 4 + inner * (row + 1)
        colors = [palette[(row * 3 + i) % len(palette)] for i in range(int((w - 12) // 8.5))]
        heights = [inner - 6 - ((i * 7 + row * 3) % 5) for i in range(len(colors))]
        shapes += books_row(x + 6, base - 1, colors, heights)
        shapes.append(F("path", "none", "wood2", 2.5, d=f"M{x + 3} {base}h{w - 6}"))
    return shapes


def lamp(x: float, base: float) -> list[Shape]:
    return [
        F("path", "none", "ink", 2, d=f"M{x} {base}v-46M{x - 10} {base}h20"),
        F("path", "butter", "ink", 1.5, d=f"M{x - 12} {base - 46}l5-14h14l5 14z"),
        F("path", "star", d=f"M{x - 14} {base - 44}h28l10 40h-48z", opacity=0.35),
    ]


def armchair(x: float, base: float, color: str = "coral") -> list[Shape]:
    return [
        F("rect", color, "ink", 1.5, x=x, y=base - 34, width=36, height=26, rx=9),
        F("rect", color, "ink", 1.5, x=x - 6, y=base - 22, width=48, height=16, rx=6),
        F("path", "none", "ink", 2, d=f"M{x} {base - 6}v6M{x + 36} {base - 6}v6"),
    ]


def open_book_shape(x: float, y: float, s: float) -> list[Shape]:
    d = f"M{x} {y}c{s * 4} -{s * 2} {s * 8} -{s * 2} {s * 12} {s}c{s * 4} -{s * 3} {s * 8} -{s * 3} {s * 12} -{s}v{s * 14}"
    d += f"c-{s * 4} -{s * 2} -{s * 8} -{s * 2} -{s * 12} {s}c-{s * 4} -{s * 3} -{s * 8} -{s * 3} -{s * 12} -{s}z"
    return [F("path", "paper", "ink", 1.5, d=d), F("path", "none", "ink", 1.5, d=f"M{x + s * 12} {y + s}v{s * 14}")]


def waves(y: float, color: str, rows: int = 3, gap: float = 9) -> list[Shape]:
    return [wave(-10 + (row % 2) * 14, y + row * gap, 270, color, 2) for row in range(rows)]


def lighthouse(x: float, base: float) -> list[Shape]:
    return [
        F("path", "paper", "ink", 1.5, d=f"M{x - 9} {base}l3-44h12l3 44z"),
        F("path", "coral", d=f"M{x - 8.1} {base - 13}h16.2l-.9-10h-14.4zM{x - 6.6} {base - 33}h13.2l-.7-8h-11.8z"),
        F("rect", "butter", "ink", 1.5, x=x - 6, y=base - 54, width=12, height=10, rx=1),
        F("path", "coral", "ink", 1.5, d=f"M{x - 8} {base - 54}l8-7 8 7z"),
        F("path", "star", d=f"M{x + 6} {base - 51}l40-10v14z", opacity=0.5),
    ]


def building(x: float, base: float, w: float, h: float, color: str, lit: bool) -> list[Shape]:
    shapes = [F("rect", color, "ink", 1.5, x=x, y=base - h, width=w, height=h, rx=1.5)]
    for row in range(int((h - 10) // 12)):
        for col in range(int((w - 6) // 9)):
            on = lit and (row + col * 2) % 3 != 1
            shapes.append(
                F(
                    "rect",
                    "star" if on else "night2",
                    x=x + 5 + col * 9,
                    y=base - h + 7 + row * 12,
                    width=4.5,
                    height=6,
                    rx=1,
                )
            )
    return shapes


def mountains(base: float, colors: tuple[str, str]) -> list[Shape]:
    return [
        F("path", colors[0], "ink", 1.5, d=f"M-10 {base}l60-62 34 30 30-22 52 54z"),
        F("path", colors[1], "ink", 1.5, d=f"M90 {base}l62-70 40 34 26-16 40 52z"),
        snowcap(50, base - 62, 10),
        snowcap(152, base - 70, 11),
    ]


def snowcap(x: float, y: float, s: float) -> Shape:
    """Neige au sommet (x, y) d'une pente à 45° : le bord bas ondule."""
    return F("path", "snow", d=f"M{x} {y}l{s} {s}l-{s * 0.4} -{s * 0.25}l-{s * 0.3} {s * 0.3}l-{s * 0.3} -{s * 0.35}"
                               f"l-{s * 0.3} {s * 0.35}l-{s * 0.3} -{s * 0.3}l-{s * 0.4} {s * 0.25}z")  # fmt: skip


def snowflakes(points: list[tuple[float, float]]) -> list[Shape]:
    return [F("circle", "snow", cx=x, cy=y, r=2.2) for x, y in points]


def flower(x: float, base: float, color: str) -> list[Shape]:
    head = base - 18
    shapes = [F("path", "none", "green2", 2, d=f"M{x} {base}v-18")]
    shapes += [F("circle", color, cx=x + dx, cy=head + dy, r=3.6) for dx, dy in ((0, -4), (4, 0), (0, 4), (-4, 0))]
    shapes.append(F("circle", "butter", cx=x, cy=head, r=2.6))
    return shapes


def cup(x: float, base: float) -> list[Shape]:
    return [
        F("path", "paper", "ink", 1.5, d=f"M{x} {base - 22}h26v10a12 12 0 0 1-12 12h-2a12 12 0 0 1-12-12z"),
        F("path", "none", "ink", 1.5, d=f"M{x + 26} {base - 18}h3a5 5 0 0 1 0 10h-4"),
        F("path", "none", "ink2", 2, d=f"M{x + 8} {base - 28}c-3-4 3-6 0-10M{x + 16} {base - 28}c-3-4 3-6 0-10"),
        F("ellipse", "sand", "ink", 1.5, cx=x + 13, cy=base + 1, rx=20, ry=3.5),
    ]


def rain(points: list[tuple[float, float]]) -> list[Shape]:
    return [F("path", "none", "blue2", 2, d=f"M{x} {y}l-3 8") for x, y in points]


def planet(x: float, y: float, r: float, color: str) -> list[Shape]:
    return [
        F("circle", color, "ink", 1.5, cx=x, cy=y, r=r),
        F("ellipse", "none", "ink", 1.5, cx=x, cy=y, rx=r * 1.8, ry=r * 0.5, transform=f"rotate(-15 {x} {y})"),
    ]


def rocket(x: float, y: float) -> list[Shape]:
    return [
        F("path", "paper", "ink", 1.5, d=f"M{x} {y}c9 6 12 18 10 30h-20c-2-12 1-24 10-30z"),
        F("circle", "sky", "ink", 1.5, cx=x, cy=y + 14, r=4),
        F("path", "coral", "ink", 1.5, d=f"M{x - 10} {y + 22}l-7 9v6l8-5zM{x + 10} {y + 22}l7 9v6l-8-5z"),
        F("path", "butter", d=f"M{x - 6} {y + 31}l6 12 6-12z"),
    ]


def castle(x: float, base: float) -> list[Shape]:
    return [
        F("path", "violet", "ink", 1.5, d=f"M{x} {base}v-30h6v-5h5v5h6v-5h5v5h6v30z"),
        F("path", "violet2", "ink", 1.5, d=f"M{x - 12} {base}v-44h12v44zM{x + 28} {base}v-44h12v44z"),
        F("path", "coral", "ink", 1.5, d=f"M{x - 14} {base - 44}l8-14 8 14zM{x + 26} {base - 44}l8-14 8 14z"),
        F("path", "night2", d=f"M{x + 9} {base}v-10a5 5 0 0 1 10 0v10z"),
    ]


def map_sheet(x: float, y: float) -> list[Shape]:
    return [
        F("path", "sand", "ink", 1.5, d=f"M{x} {y + 6}l26-6 26 6 26-6v52l-26 6-26-6-26 6z"),
        F("path", "none", "ink", 1, d=f"M{x + 26} {y}v52M{x + 52} {y + 6}v52", opacity=0.4),
        trail([(x + 10, y + 44), (x + 24, y + 34), (x + 40, y + 38), (x + 56, y + 22), (x + 66, y + 18)], "coral2"),
        F("path", "none", "coral2", 2.5, d=f"M{x + 64} {y + 12}l6 6M{x + 70} {y + 12}l-6 6"),
    ]


def columns(x: float, base: float) -> list[Shape]:
    shapes = [F("path", "sand", "ink", 1.5, d=f"M{x - 6} {base - 46}l38-16 38 16z")]
    shapes += [F("rect", "paper", "ink", 1.5, x=x + i * 16, y=base - 44, width=8, height=40) for i in range(5)]
    shapes.append(F("rect", "sand", "ink", 1.5, x=x - 8, y=base - 5, width=80, height=6))
    return shapes


def masks(x: float, y: float) -> list[Shape]:
    return [
        F("path", "paper", "ink", 1.5, d=f"M{x} {y}c8 4 18 4 26 0v18c0 8-6 14-13 14s-13-6-13-14z"),
        F("path", "butter", "ink", 1.5, d=f"M{x + 20} {y + 12}c8 3 18 3 26 0v16c0 8-6 14-13 14s-13-6-13-14z"),
        F("path", "none", "ink", 1.5, d=f"M{x + 6} {y + 10}h4M{x + 16} {y + 10}h4M{x + 7} {y + 20}c3 3 9 3 12 0"),
        F("path", "none", "ink", 1.5, d=f"M{x + 26} {y + 22}h4M{x + 36} {y + 22}h4M{x + 28} {y + 34}c3-3 9-3 12 0"),
    ]


def curtains(color: str) -> list[Shape]:
    return [
        F("path", color, "ink", 1.5, d="M0 0h50c-6 40-22 80-50 110z"),
        F("path", color, "ink", 1.5, d="M240 0h-50c6 40 22 80 50 110z"),
        F("rect", color, "ink", 1.5, x=0, y=0, width=240, height=12),
    ]


def school_board(x: float, y: float) -> list[Shape]:
    return [
        F("rect", "green2", "ink", 1.5, x=x, y=y, width=70, height=42, rx=3),
        F("path", "none", "snow", 2, d=f"M{x + 10} {y + 14}h20M{x + 10} {y + 24}h34M{x + 44} {y + 12}l6 6 10-10"),
        F("rect", "wood", "ink", 1.5, x=x - 4, y=y + 42, width=78, height=5, rx=2),
    ]


def footsteps(points: list[tuple[float, float]]) -> list[Shape]:
    return [F("ellipse", "ink2", cx=x, cy=y, rx=3, ry=4.5, opacity=0.45) for x, y in points]


def magnifier(x: float, y: float) -> list[Shape]:
    return [
        F("circle", "glass", "ink", 2.5, cx=x, cy=y, r=14),
        F("path", "none", "ink", 5, d=f"M{x + 10} {y + 10}l14 14"),
    ]


def globe_shape(x: float, y: float, r: float) -> list[Shape]:
    return [
        F("circle", "sky", "ink", 1.5, cx=x, cy=y, r=r),
        F("path", "green", d=f"M{x - r * 0.6} {y - r * 0.3}c{r * 0.4} -{r * 0.4} {r * 0.7} 0 {r * 0.5} {r * 0.4}s-{r * 0.6} {r * 0.4} -{r * 0.5} -{r * 0.4}zM{x + r * 0.2} {y + r * 0.2}c{r * 0.5} -{r * 0.2} {r * 0.7} {r * 0.3} {r * 0.3} {r * 0.6}s-{r * 0.6} 0 -{r * 0.3} -{r * 0.6}z"),
        F("path", "none", "ink", 1.2, d=f"M{x - r} {y}h{2 * r}M{x} {y - r}c{r * 0.6} {r * 0.5} {r * 0.6} {r * 1.5} 0 {2 * r}", opacity=0.5),
    ]  # fmt: skip


SCENES: dict[str, Callable[[], list[Shape]]] = {
    # B7 — ambiances
    "ambiance-bibliotheque": lambda: [sky("cream"), F("rect", "sand", x=0, y=96, width=W, height=24), *shelf_unit(16, 18, 92, 80, 3), *shelf_unit(132, 18, 92, 80, 3)],
    "ambiance-lecture-soir": lambda: [sky("night"), *moon(200, 26, 12, "night"), *stars([(30, 20, 3), (70, 34, 2), (150, 16, 2.5), (176, 46, 2)]), F("rect", "night2", x=0, y=100, width=W, height=20), *lamp(60, 100), *armchair(96, 100, "coral"), *open_book_shape(104, 58, 0.9)],
    "ambiance-jardin": lambda: [sky("sky"), *sun(200, 28, 12), cloud(40, 36, 12), ground("green", 92), *tree(52, 100, 70), F("rect", "wood", "ink", 1.5, x=120, y=80, width=60, height=6, rx=2), F("path", "none", "ink", 2, d="M126 86v12M174 86v12M120 74h60"), *open_book_shape(132, 64, 0.8), *flower(200, 106, "rose"), *flower(214, 108, "violet")],
    "ambiance-bord-de-mer": lambda: [sky("sky"), *sun(46, 30, 11), cloud(140, 30, 10), F("rect", "blue", x=0, y=72, width=W, height=48), *waves(80, "paper", 3, 11), F("path", "sand", "ink", 1.5, d="M150 120c10-20 40-34 90-38v38z"), *lighthouse(206, 84)],
    "ambiance-montagne": lambda: [sky("sky"), *sun(196, 26, 10), cloud(30, 30, 10), *mountains(112, ("slate", "slate2")), ground("green", 108, 6)],
    "ambiance-ville-nuit": lambda: [sky("night"), *moon(40, 26, 11, "night"), *stars([(90, 18, 2.5), (130, 30, 2), (210, 16, 2.5)]), *building(70, 120, 34, 70, "night2", True), *building(108, 120, 44, 92, "indigo", True), *building(156, 120, 30, 60, "night2", True), *building(190, 120, 40, 80, "violet", True)],
    "ambiance-foret": lambda: [sky("mint"), *sun(206, 24, 9), ground("green", 100), *pine(30, 104, 64), *pine(62, 108, 80, "green"), *tree(104, 108, 64, "green2"), *pine(140, 106, 70), *pine(176, 110, 84, "green"), *tree(214, 108, 56)],
    "ambiance-pluie": lambda: [sky("slate"), cloud(30, 40, 16, "paper"), cloud(130, 30, 18, "paper"), *rain([(40, 52), (60, 60), (80, 50), (140, 46), (160, 58), (180, 48), (200, 60), (110, 64)]), ground("green", 100), F("path", "coral", "ink", 1.5, d="M96 84a26 22 0 0 1 52 0z"), F("path", "none", "ink", 2, d="M122 84v22a4 4 0 0 1-8 0")],
    "ambiance-atelier": lambda: [sky("cream"), F("rect", "wood", "ink", 1.5, x=10, y=84, width=220, height=10, rx=2), F("rect", "paper", "ink", 1.5, x=40, y=40, width=60, height=44, rx=3, transform="rotate(-4 70 62)"), F("path", "none", "ink2", 2, d="M50 54h36M50 64h28M50 74h32"), F("path", "butter", "ink", 1.5, d="M130 82l40-40 6 6-40 40-9 3z"), F("rect", "teal", "ink", 1.5, x=186, y=56, width=22, height=28, rx=3), F("path", "none", "ink", 2, d="M190 56v-12M196 56v-16M202 56v-10")],
    "ambiance-carte": lambda: [sky("butter"), *map_sheet(60, 28), sparkle(36, 30, 6, "coral2"), sparkle(206, 90, 5, "coral2")],
    "ambiance-ciel-etoile": lambda: [sky("night"), *stars([(20, 20, 3), (52, 44, 2), (84, 14, 2.5), (118, 40, 3.5), (150, 22, 2), (186, 50, 2.5), (214, 18, 3), (100, 76, 2), (36, 82, 2.5)]), *planet(176, 86, 12, "violet2"), F("path", "night2", d="M0 104c50-12 120-10 240 4v12H0z")],
    "ambiance-hiver": lambda: [sky("sky"), *snowflakes([(20, 20), (60, 34), (100, 14), (140, 30), (180, 18), (220, 36), (40, 60), (200, 66)]), ground("snow", 90, 10), *pine(60, 100, 60, "green2"), *pine(90, 104, 72, "green"), F("path", "coral", "ink", 1.5, d="M150 100v-26h40v26zM144 76l26-20 26 20z"), F("rect", "butter", "ink", 1.5, x=164, y=84, width=12, height=10, rx=1)],
    "ambiance-printemps": lambda: [sky("mint"), *sun(200, 26, 10), cloud(36, 30, 11), ground("green", 92), *flower(40, 110, "rose"), *flower(64, 106, "butter"), *flower(92, 112, "violet"), *flower(150, 108, "coral"), *flower(178, 112, "rose"), *flower(206, 106, "sky"), sparkle(120, 50, 6, "coral")],
    "ambiance-cafe": lambda: [sky("peach"), F("rect", "wood", "ink", 1.5, x=0, y=92, width=W, height=28), *cup(60, 90), *open_book_shape(130, 66, 1.1), F("rect", "sky", "ink", 1.5, x=176, y=18, width=46, height=44, rx=3), F("path", "none", "ink", 1.5, d="M199 18v44M176 40h46"), F("path", "paper", d="M180 22h15v14h-15z", opacity=0.6)],
    # B8 — univers littéraires
    "univers-maritime": lambda: [sky("sky"), *sun(40, 28, 10), F("rect", "blue", x=0, y=70, width=W, height=50), *waves(78, "paper", 4, 10), F("path", "wood", "ink", 1.5, d="M120 86h70l-10 14h-50z"), F("path", "none", "ink", 2, d="M152 86V40"), F("path", "paper", "ink", 1.5, d="M154 42l26 38h-26z"), F("path", "coral", "ink", 1.5, d="M150 44l-22 36h22z"), F("path", "coral", d="M152 40l12 4-12 4z")],
    "univers-merveilleux": lambda: [sky("violet"), *stars([(26, 22, 4), (80, 40, 3), (210, 24, 4), (176, 54, 2.5)]), *moon(200, 30, 10, "violet"), ground("green", 102), *castle(100, 104), sparkle(60, 70, 6, "butter")],
    "univers-spatial": lambda: [sky("night"), *stars([(20, 24, 2.5), (60, 70, 2), (110, 20, 3), (150, 86, 2), (220, 40, 2.5), (200, 100, 2)]), *planet(60, 34, 14, "coral"), *planet(190, 82, 9, "teal"), *rocket(124, 30)],
    "univers-enquete": lambda: [sky("slate"), *building(10, 120, 40, 80, "slate2", False), *building(56, 120, 30, 60, "slate2", False), *building(190, 120, 44, 90, "slate2", False), F("rect", "sand", x=0, y=104, width=W, height=16), *footsteps([(96, 112), (110, 104), (124, 112), (138, 104)]), *magnifier(160, 56)],
    "univers-nature": lambda: [sky("mint"), *sun(206, 26, 10), *mountains(104, ("green", "green2")), ground("green", 100, 6), *pine(40, 112, 56), *tree(200, 112, 48)],
    "univers-histoire": lambda: [sky("butter"), *sun(204, 28, 10, "coral"), ground("sand", 104, 4), *columns(70, 108), hill("ochre", 170, 110, 70, 28)],
    "univers-rire": lambda: [sky("butter"), *[F("rect", color, x=x, y=y, width=7, height=7, rx=1.5, transform=f"rotate({angle} {x + 3.5} {y + 3.5})") for x, y, color, angle in ((20, 20, "coral", 20), (60, 60, "teal", -15), (200, 26, "violet2", 30), (170, 90, "coral", -10), (34, 86, "sky", 12), (220, 70, "teal", 25))], F("circle", "paper", "ink", 2, cx=120, cy=60, r=34), F("circle", "ink", cx=108, cy=52, r=3.5), F("circle", "ink", cx=132, cy=52, r=3.5), F("path", "none", "ink", 2.5, d="M100 68a22 22 0 0 0 40 0")],
    "univers-enfance": lambda: [sky("sky"), cloud(170, 30, 12), *school_board(30, 26), ground("green", 100), F("ellipse", "coral", "ink", 1.5, cx=160, cy=58, rx=10, ry=12), F("path", "none", "ink", 1.5, d="M160 70c-3 8 4 14 0 26"), F("ellipse", "teal", "ink", 1.5, cx=186, cy=66, rx=8, ry=10), F("path", "none", "ink", 1.5, d="M186 76c-2 7 3 12 0 22")],
    "univers-savoirs": lambda: [sky("sky"), *globe_shape(70, 58, 30), F("rect", "wood", "ink", 1.5, x=150, y=86, width=70, height=8, rx=2), *books_row(156, 86, ["coral", "teal", "butter", "violet", "rose", "indigo"], [40, 34, 44, 38, 30, 42], 8), sparkle(120, 30, 6, "butter")],
    "univers-scene": lambda: [sky("night2"), *curtains("coral"), F("rect", "wood", "ink", 1.5, x=0, y=100, width=W, height=20), *masks(96, 40), F("path", "star", d="M120 0l-40 100h80z", opacity=0.18)],
}  # fmt: skip


def scene_markup(name: str, theme: str) -> str:
    palette = PALETTES[theme]
    return "".join(render_scene_shape(shape, palette) for shape in SCENES[name]())


# --- Catalogue complet -----------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Entry:
    ident: str
    label: str
    family: str
    width: int
    height: int


def picto_entries() -> list[Entry]:
    entries = [Entry(key, label, "Informations bibliographiques", 32, 32) for key, label in vocab.BIBLIOGRAPHIC.items()]
    entries += [Entry(key, label, "Gestion physique", 32, 32) for key, label in vocab.PHYSICAL.items()]
    types = dict(_DOC_LABELS)
    entries += [
        Entry(picto, types[picto], "Types de document", 32, 32)
        for picto in (*vocab.DOCUMENT_TYPES.values(), vocab.DOCUMENT_TYPE_FALLBACK)
    ]
    entries += [Entry(picto, _AUDIENCE_LABELS[code], "Publics", 32, 32) for code, picto in vocab.AUDIENCES.items()]
    entries += [Entry(item.picto, item.label, "Classes illustrées", 32, 32) for item in vocab.CLASSIFICATIONS]
    entries.append(Entry(vocab.CLASSIFICATION_FALLBACK, "Autre catégorie", "Classes illustrées", 32, 32))
    return entries


def scene_entries() -> list[Entry]:
    entries = [Entry(item.scene, item.label, "Classes illustrées", 120, 80) for item in vocab.CLASSIFICATIONS]
    entries += [Entry(f"ambiance-{key}", label, "Ambiances", W, H) for key, label in vocab.AMBIANCES.items()]
    entries += [Entry(item.scene, item.label, "Univers littéraires", W, H) for item in vocab.UNIVERSES]
    # Lot L12-I : illustrations éditoriales
    entries += [Entry(ident, label, "Badges illustrés", BADGE, BADGE) for ident, label, _p, _h in BADGES]
    entries += [Entry(f"resume-{item.key}", item.label, "Illustrations du résumé", RW, RH) for item in vocab.UNIVERSES]
    entries.append(Entry("barre-coin-lecture", "Coin lecture", "Barre latérale", 240, 190))
    entries += [Entry(f"perso-{key}", label, "Personnages", PW, PH) for key, label in CHARACTERS.items()]
    return entries


_DOC_LABELS = (
    ("doc-livre", "Livre"), ("doc-bd", "Bande dessinée"), ("doc-manga", "Manga"), ("doc-comics", "Comics"),
    ("doc-revue", "Revue"), ("doc-magazine", "Magazine"), ("doc-journal", "Journal"), ("doc-documentaire", "Documentaire"),
    ("doc-album", "Album jeunesse"), ("doc-ancien", "Livre ancien"), ("doc-partition", "Partition"), ("doc-autre", "Autre type"),
)  # fmt: skip
_AUDIENCE_LABELS = {"children": "Enfants", "teen": "Adolescents", "adult": "Adultes", "all": "Tout public"}


# --- Lot L12-I : illustrations éditoriales (badges, résumés, coin lecture, personnages) ------------------------------
#: Style commun : contour d'encre, deux ou trois tons par objet (aplat, ombre propre, reflet), ombre portée au sol,
#: petits détails. Toujours dessiné à partir de formes simples, sans rien reprendre d'ailleurs.
def shadow(x: float, y: float, rx: float, ry: float = 0) -> Shape:
    return F("ellipse", "shade", cx=x, cy=y, rx=rx, ry=ry or rx * 0.18, opacity=0.16)


def gloss(d: str) -> Shape:
    """Reflet : un trait clair et doux sur le bord éclairé (en haut à gauche)."""
    return F("path", "none", "paper", 2.2, d=d, opacity=0.6)


def tone(d: str, color: str = "shade", opacity: float = 0.16) -> Shape:
    """Ombre propre d'un objet : la même couleur assombrie, du côté opposé à la lumière."""
    return F("path", color, d=d, opacity=opacity)


def frame(w: float, h: float, color: str) -> list[Shape]:
    return [F("rect", color, x=0, y=0, width=w, height=h)]  # coins arrondis par le CSS (débordements découpés)


def big_star(x: float, y: float, r: float, color: str) -> list[Shape]:
    return [F("polygon", color, "ink", 1.6, points=star(x, y, r)), gloss(f"M{x - r * 0.35} {y - r * 0.2}l{r * 0.25} -{r * 0.35}")]


def stack(x: float, base: float, colors: list[str], widths: list[float], h: float = 9) -> list[Shape]:
    """Pile de livres couchés, chacun avec sa tranche de pages et son ombre."""
    out: list[Shape] = [shadow(x + max(widths) / 2, base + 2, max(widths) * 0.6)]
    y = base
    for index, (color, width) in enumerate(zip(colors, widths, strict=True)):
        left = x + (max(widths) - width) / 2 + (3 if index % 2 else -2)
        y -= h
        out += [
            F("rect", color, "ink", 1.6, x=left, y=y, width=width, height=h, rx=2),
            F("rect", "paper", x=left + width - 7, y=y + 2, width=5, height=h - 4, rx=1),
            tone(f"M{left} {y + h * 0.62}h{width - 8}v{h * 0.38}h-{width - 8}z", "shade", 0.12),
        ]
    return out


# Badges illustrés des classifications, de la série et des types de document (96 × 96).
BADGE = 96
DOC_HUES = {
    "doc-livre": "teal", "doc-bd": "coral", "doc-manga": "rose", "doc-comics": "indigo", "doc-revue": "sky",
    "doc-magazine": "butter", "doc-journal": "slate", "doc-documentaire": "sky", "doc-album": "green",
    "doc-ancien": "ochre", "doc-partition": "plum", "doc-autre": "neutral",
}  # fmt: skip


def badge_markup(picto: str, hue: str, theme: str) -> str:
    """Un badge rond : anneau de la teinte et contour d'encre, disque doux, reflet, deux éclats, ombre au sol, et le
    pictogramme redessiné en couleurs avec son ombre portée."""
    palette = PALETTES[theme]
    soft, mid = HUES[theme][hue]
    ink = palette["ink"]
    scale = 1.75
    offset = 48 - 16 * scale
    motif = render_colored(PICTOS[picto], palette, mid, ink)
    shade_motif = render_colored(PICTOS[picto], palette, palette["shade"], palette["shade"])
    halo = render_colored(PICTOS[picto], palette, palette["paper"], palette["paper"]).replace(
        'stroke-width="2"', 'stroke-width="5"'
    )
    return "".join(
        [
            f'<ellipse cx="48" cy="89" rx="27" ry="5" fill="{palette["shade"]}" opacity=".16"/>',
            f'<circle cx="48" cy="46" r="40" fill="{mid}" stroke="{ink}" stroke-width="2.4"/>',
            f'<circle cx="48" cy="46" r="32" fill="{soft}"/>',
            f'<path d="M48 78a32 32 0 0 0 30-20a34 34 0 0 1-60 0a32 32 0 0 0 30 20z" fill="{palette["shade"]}" opacity=".07"/>',
            f'<path d="M17 34a33 33 0 0 1 25-22" fill="none" stroke="{palette["paper"]}" stroke-width="3" stroke-linecap="round" opacity=".7"/>',
            render_scene_shape(sparkle(82, 14, 6, "ochre"), palette),
            render_scene_shape(sparkle(13, 76, 4, "coral2"), palette),
            render_scene_shape(dot(86, 30, 1.8, "ochre"), palette),
            f'<g transform="translate({offset + 1.8} {offset + 2}) scale({scale})" opacity=".22">{shade_motif}</g>',
            f'<g transform="translate({offset} {offset}) scale({scale})">{halo}</g>',
            f'<g transform="translate({offset} {offset}) scale({scale})">{motif}</g>',
        ]
    )


# Résumé : une illustration par univers littéraire (200 × 130), discrète, à droite du texte.
RW, RH = 200, 130


def r_planet(x: float, y: float, r: float, color: str) -> list[Shape]:
    return [
        F("circle", color, "ink", 1.8, cx=x, cy=y, r=r),
        tone(f"M{x + r * 0.2} {y - r * 0.95}a{r} {r} 0 0 1 0 {r * 1.9}a{r * 0.75} {r} 0 0 0 0 -{r * 1.9}z", "shade", 0.18),
        F("circle", "paper", cx=x - r * 0.35, cy=y - r * 0.2, r=r * 0.16, opacity=0.5),
        F("circle", "shade", cx=x + r * 0.25, cy=y + r * 0.35, r=r * 0.12, opacity=0.18),
        F("ellipse", "none", "ink", 1.8, cx=x, cy=y + 2, rx=r * 1.65, ry=r * 0.42, transform=f"rotate(-14 {x} {y})"),
        F("ellipse", "none", "butter", 1.2, cx=x, cy=y + 2, rx=r * 1.5, ry=r * 0.34, transform=f"rotate(-14 {x} {y})"),
        gloss(f"M{x - r * 0.75} {y - r * 0.3}a{r} {r} 0 0 1 {r * 0.5} -{r * 0.55}"),
    ]


def r_rocket(x: float, y: float) -> list[Shape]:
    return [
        F("path", "coral2", d=f"M{x - 5} {y + 38}l5 16 5-16z", opacity=0.9),
        F("path", "butter", d=f"M{x - 3} {y + 38}l3 9 3-9z"),
        F("path", "coral", "ink", 1.6, d=f"M{x - 9} {y + 24}l-8 14h8zM{x + 9} {y + 24}l8 14h-8z"),
        F("path", "paper", "ink", 1.8, d=f"M{x} {y}c10 8 11 22 9 38h-18c-2-16-1-30 9-38z"),
        tone(f"M{x + 3} {y + 6}c6 8 7 18 6 32h-6z", "shade", 0.12),
        F("circle", "blue", "ink", 1.6, cx=x, cy=y + 18, r=4.5),
        F("circle", "paper", cx=x - 1.4, cy=y + 16.6, r=1.3, opacity=0.8),
        F("path", "coral", "ink", 1.6, d=f"M{x - 6} {y + 6}c3-3 9-3 12 0c-2-2-4-4-6-6c-2 2-4 4-6 6z"),
    ]


def r_magnifier(x: float, y: float, r: float = 18) -> list[Shape]:
    return [
        F("path", "wood2", "ink", 1.8, d=f"M{x + r * 0.7} {y + r * 0.7}l16 16a4 4 0 0 1-6 6l-16-16z"),
        F("circle", "glass", "ink", 2.2, cx=x, cy=y, r=r),
        F("circle", "none", "slate2", 3, cx=x, cy=y, r=r - 3),
        gloss(f"M{x - r * 0.55} {y - r * 0.15}a{r * 0.6} {r * 0.6} 0 0 1 {r * 0.45} -{r * 0.45}"),
    ]


def r_folder(x: float, y: float) -> list[Shape]:
    return [
        shadow(x + 36, y + 58, 40),
        F("path", "ochre", "ink", 1.8, d=f"M{x} {y + 8}h24l5-6h39v52h-68z"),
        F("rect", "paper", "ink", 1.4, x=x + 6, y=y + 4, width=52, height=40, rx=2, transform=f"rotate(-4 {x + 32} {y + 24})"),
        F("path", "none", "ink2", 1.5, d=f"M{x + 12} {y + 14}h34M{x + 12} {y + 21}h28M{x + 12} {y + 28}h32"),
        F("rect", "coral2", x=x + 36, y=y + 30, width=16, height=8, rx=2, transform=f"rotate(-12 {x + 44} {y + 34})", opacity=0.85),
        F("path", "sand", "ink", 1.8, d=f"M{x} {y + 18}h68v36h-68z"),
        tone(f"M{x} {y + 44}h68v10h-68z", "shade", 0.1),
    ]


def r_scroll(x: float, y: float) -> list[Shape]:
    return [
        shadow(x + 34, y + 50, 38),
        F("rect", "sand", "ink", 1.8, x=x, y=y, width=68, height=42, rx=3),
        F("path", "none", "ink2", 1.5, d=f"M{x + 10} {y + 12}h44M{x + 10} {y + 20}h36M{x + 10} {y + 28}h40"),
        F("rect", "ochre", "ink", 1.8, x=x - 5, y=y - 5, width=10, height=52, rx=5),
        F("rect", "ochre", "ink", 1.8, x=x + 63, y=y - 5, width=10, height=52, rx=5),
        F("circle", "coral2", "ink", 1.4, cx=x + 52, cy=y + 34, r=5),
    ]


def r_temple(x: float, base: float) -> list[Shape]:
    out = [shadow(x + 34, base + 2, 40), F("rect", "paper", "ink", 1.8, x=x - 4, y=base - 8, width=76, height=8, rx=1.5)]
    for col in range(4):
        cx = x + 6 + col * 18
        out += [F("rect", "paper", "ink", 1.6, x=cx, y=base - 46, width=8, height=38), tone(f"M{cx + 5} {base - 46}h3v38h-3z", "shade", 0.1)]
    out += [
        F("path", "paper", "ink", 1.8, d=f"M{x - 6} {base - 46}h80l-40-20z"),
        F("rect", "sand", "ink", 1.6, x=x - 6, y=base - 52, width=80, height=6, rx=1),
        F("circle", "butter", "ink", 1.2, cx=x + 34, cy=base - 58, r=3),
    ]
    return out


def r_open_book(x: float, y: float, s: float, cover: str) -> list[Shape]:
    w = 44 * s
    return [
        shadow(x, y + 30 * s, w * 1.05, 6 * s),
        F("path", cover, "ink", 1.8, d=f"M{x - w - 4} {y + 2}q{w / 2} -10 {w + 4} 4q{w / 2 + 2} -14 {w + 4} -4v{26 * s}q-{w / 2 + 2} -8 -{w + 4} 2q-{w / 2 + 2} -10 -{w + 4} -2z"),
        F("path", "paper", "ink", 1.6, d=f"M{x - w} {y}q{w / 2} -10 {w} 4v{24 * s}q-{w / 2} -12 -{w} -4z"),
        F("path", "paper", "ink", 1.6, d=f"M{x + w} {y}q-{w / 2} -10 -{w} 4v{24 * s}q{w / 2} -12 {w} -4z"),
        F("path", "none", "ink2", 1.3, d=f"M{x - w + 7} {y + 6}q{w / 3} -5 {w - 12} 1M{x - w + 7} {y + 12}q{w / 3} -5 {w - 12} 1M{x + 5} {y + 7}q{w / 3} -6 {w - 12} -1M{x + 5} {y + 13}q{w / 3} -6 {w - 12} -1"),
    ]


def r_bubble(x: float, y: float, w: float, h: float, mark: str, color: str = "paper") -> list[Shape]:
    return [
        F("path", color, "ink", 1.8, d=f"M{x} {y}h{w}a6 6 0 0 1 6 6v{h - 12}a6 6 0 0 1-6 6h-{w - 18}l-10 9 2-9h-{6}a6 6 0 0 1-6-6v-{h - 12}a6 6 0 0 1 6-6z"),
        *(_bang(x + w / 2, y + h / 2) if mark == "!" else _query(x + w / 2, y + h / 2)),
    ]


def _bang(x: float, y: float) -> list[Shape]:
    return [F("rect", "ink", x=x - 2.2, y=y - 9, width=4.4, height=12, rx=2.2), F("circle", "ink", cx=x, cy=y + 7, r=2.4)]


def _query(x: float, y: float) -> list[Shape]:
    return [F("path", "none", "ink", 3.2, d=f"M{x - 5} {y - 4}a5 5 0 1 1 7 4.6c-1.6.8-2 1.8-2 3.4"), F("circle", "ink", cx=x, cy=y + 8, r=2.2)]


def r_panels(x: float, y: float) -> list[Shape]:
    return [
        shadow(x + 50, y + 66, 54),
        F("rect", "paper", "ink", 1.8, x=x, y=y, width=100, height=62, rx=3),
        F("rect", "sky", "ink", 1.4, x=x + 6, y=y + 6, width=40, height=24, rx=2),
        F("rect", "butter", "ink", 1.4, x=x + 52, y=y + 6, width=42, height=24, rx=2),
        F("rect", "mint", "ink", 1.4, x=x + 6, y=y + 34, width=88, height=22, rx=2),
        F("circle", "coral", "ink", 1.2, cx=x + 20, cy=y + 22, r=5),
        F("path", "none", "ink", 1.4, d=f"M{x + 62} {y + 24}l8-10 8 10"),
        F("circle", "teal", "ink", 1.2, cx=x + 74, cy=y + 47, r=5),
        F("path", "none", "ink2", 1.4, d=f"M{x + 14} {y + 48}h40"),
    ]


def r_tree(x: float, base: float, h: float, crown: str = "green", dark: str = "green2") -> list[Shape]:
    r = h * 0.32
    return [
        shadow(x, base + 1, r * 0.9),
        F("path", "wood2", "ink", 1.6, d=f"M{x - 3} {base}l1-{h * 0.48}h4l1 {h * 0.48}z"),
        F("circle", crown, "ink", 1.8, cx=x, cy=base - h * 0.62, r=r),
        tone(f"M{x + r * 0.1} {base - h * 0.62 - r * 0.95}a{r} {r} 0 0 1 0 {r * 1.9}a{r * 0.8} {r} 0 0 0 0 -{r * 1.9}z", dark, 0.45),
        gloss(f"M{x - r * 0.6} {base - h * 0.62 - r * 0.2}a{r * 0.6} {r * 0.6} 0 0 1 {r * 0.45} -{r * 0.45}"),
    ]


def r_flower(x: float, base: float, color: str) -> list[Shape]:
    return [
        F("path", "none", "green2", 2, d=f"M{x} {base}v-14"),
        leaf(x, base - 5, 7, "green", -30),
        *[F("circle", color, "ink", 1.2, cx=x + dx, cy=base - 16 + dy, r=3.2) for dx, dy in ((0, -4), (4, 0), (0, 4), (-4, 0))],
        F("circle", "butter", "ink", 1, cx=x, cy=base - 16, r=2.4),
    ]


def r_lighthouse(x: float, base: float) -> list[Shape]:
    return [
        F("path", "star", d=f"M{x} {base - 66}l-60 -16v22z", opacity=0.35),
        F("path", "paper", "ink", 1.8, d=f"M{x - 9} {base}l3-56h12l3 56z"),
        F("path", "coral", "ink", 1.6, d=f"M{x - 8} {base - 16}h16l-0.8-10h-14.4zM{x - 7} {base - 36}h14l-0.8-10h-12.4z"),
        tone(f"M{x + 2} {base - 56}h4l3 56h-7z", "shade", 0.12),
        F("rect", "butter", "ink", 1.6, x=x - 7, y=base - 66, width=14, height=10, rx=2),
        F("path", "coral2", "ink", 1.6, d=f"M{x - 9} {base - 66}l9-8 9 8z"),
    ]


def r_boat(x: float, y: float) -> list[Shape]:
    return [
        F("path", "wood", "ink", 1.8, d=f"M{x - 28} {y}h56l-8 12h-40z"),
        tone(f"M{x - 24} {y + 6}h48l-4 6h-40z", "shade", 0.14),
        F("path", "none", "ink", 2, d=f"M{x} {y}v-40"),
        F("path", "paper", "ink", 1.6, d=f"M{x + 2} {y - 38}l22 34h-22z"),
        F("path", "coral", "ink", 1.6, d=f"M{x - 2} {y - 34}l-18 30h18z"),
        F("path", "coral2", d=f"M{x} {y - 42}l9 3-9 3z"),
    ]


def r_gull(x: float, y: float) -> Shape:
    return F("path", "none", "ink", 1.6, d=f"M{x - 7} {y}q3.5-5 7 0q3.5-5 7 0")


def r_globe(x: float, y: float, r: float) -> list[Shape]:
    return [
        shadow(x, y + r + 16, r * 0.9),
        F("path", "wood2", "ink", 1.6, d=f"M{x - 10} {y + r + 14}h20l-3-6h-14z"),
        F("path", "none", "ink", 2, d=f"M{x} {y + r}v8"),
        F("path", "none", "ochre", 2.5, d=f"M{x - r - 4} {y}a{r + 4} {r + 4} 0 0 0 {r + 4} {r + 4}"),
        F("circle", "blue", "ink", 1.8, cx=x, cy=y, r=r),
        F("path", "green", "ink", 1.2, d=f"M{x - r * 0.6} {y - r * 0.5}c6-4 12 0 10 6s-8 4-12 10c-3-5-4-11 2-16zM{x + r * 0.15} {y + r * 0.1}c6-2 10 3 8 8s-8 4-10-1z"),
        tone(f"M{x + r * 0.2} {y - r * 0.97}a{r} {r} 0 0 1 0 {r * 1.95}a{r * 0.75} {r} 0 0 0 0 -{r * 1.95}z", "shade", 0.15),
        gloss(f"M{x - r * 0.75} {y - r * 0.25}a{r * 0.8} {r * 0.8} 0 0 1 {r * 0.5} -{r * 0.55}"),
    ]


def r_flask(x: float, base: float) -> list[Shape]:
    return [
        shadow(x, base + 1, 14),
        F("path", "glass", "ink", 1.8, d=f"M{x - 5} {base - 34}h10v10l12 20a4 4 0 0 1-4 6h-26a4 4 0 0 1-4-6l12-20z"),
        F("path", "teal", d=f"M{x - 13} {base - 10}h26l3 5a3 3 0 0 1-3 4h-26a3 3 0 0 1-3-4z"),
        F("circle", "paper", cx=x - 3, cy=base - 14, r=1.8, opacity=0.8),
        F("circle", "paper", cx=x + 3, cy=base - 20, r=1.2, opacity=0.8),
    ]


def r_bulb(x: float, y: float) -> list[Shape]:
    return [
        F("circle", "butter", cx=x, cy=y, r=16, opacity=0.35),
        F("path", "butter", "ink", 1.8, d=f"M{x} {y - 11}a9 9 0 0 1 5 16.5v3.5h-10v-3.5a9 9 0 0 1 5-16.5z"),
        F("rect", "slate", "ink", 1.4, x=x - 5, y=y + 9, width=10, height=5, rx=1.5),
        gloss(f"M{x - 5} {y - 4}a5 5 0 0 1 3-4"),
    ]


def r_mask(x: float, y: float, color: str, sad: bool, angle: float) -> list[Shape]:
    mouth = f"M{x - 7} {y + 9}q7 -6 14 0" if sad else f"M{x - 7} {y + 6}q7 7 14 0"
    return [
        F("path", color, "ink", 1.8, d=f"M{x - 15} {y - 12}q15-6 30 0q2 22-15 30q-17-8-15-30z", transform=f"rotate({angle} {x} {y})"),
        F("path", "ink", d=f"M{x - 9} {y - 3}q4-4 7 0q-3 3-7 0zM{x + 2} {y - 3}q4-4 7 0q-3 3-7 0z", transform=f"rotate({angle} {x} {y})"),
        F("path", "none", "ink", 1.8, d=mouth, transform=f"rotate({angle} {x} {y})"),
    ]


def r_balloon(x: float, y: float, color: str) -> list[Shape]:
    return [
        F("path", "none", "ink", 1.2, d=f"M{x} {y + 13}c-3 8 4 12 0 22"),
        F("ellipse", color, "ink", 1.6, cx=x, cy=y, rx=9, ry=11.5),
        gloss(f"M{x - 5} {y - 3}a6 6 0 0 1 3-6"),
    ]


def resume_scene(univers: str) -> list[Shape]:
    """L'illustration du Résumé pour un univers : une ambiance, jamais une représentation de l'histoire du livre."""
    if univers == "spatial":
        return [*frame(RW, RH, "night"), *stars([(18, 18, 3), (46, 98, 2), (96, 14, 2.5), (172, 22, 3), (186, 104, 2), (130, 112, 2)]),
                *r_planet(62, 58, 22, "coral"), F("circle", "star", "ink", 1.4, cx=168, cy=46, r=9), F("circle", "shade", cx=165, cy=43, r=2, opacity=0.2), F("circle", "shade", cx=171, cy=50, r=1.4, opacity=0.2),
                *r_rocket(128, 34)]  # fmt: skip
    if univers == "enquete":
        return [*frame(RW, RH, "slate"), *footsteps([(16, 112), (30, 104), (44, 112), (58, 104)]), *r_folder(26, 30), *r_magnifier(140, 56, 22)]
    if univers == "histoire":
        return [*frame(RW, RH, "butter"), *sun(172, 24, 8, "coral"), ground("sand", 112, 3), *r_temple(26, 110), *r_scroll(112, 58)]
    if univers == "merveilleux":
        return [*frame(RW, RH, "violet"), *moon(170, 24, 10, "violet"), *stars([(22, 20, 4), (58, 34, 2.5), (128, 18, 3), (186, 70, 2.5)]),
                *r_open_book(100, 82, 1.0, "violet2"), *big_star(84, 44, 9, "butter"), sparkle(116, 34, 6, "star"), sparkle(100, 58, 4, "paper"), sparkle(132, 56, 3.5, "butter")]  # fmt: skip
    if univers == "rire":
        return [*frame(RW, RH, "butter"), *r_panels(14, 40), *r_bubble(122, 18, 40, 30, "!"), *r_bubble(150, 64, 32, 26, "?", "mint"),
                F("polygon", "coral", "ink", 1.6, points=star(136, 108, 11, 0.5, 9)), F("rect", "teal", x=170, y=104, width=6, height=6, rx=1, transform="rotate(20 173 107)")]  # fmt: skip
    if univers == "nature":
        return [*frame(RW, RH, "mint"), *sun(170, 26, 10), F("path", "green", "ink", 1.6, d="M0 92c40-26 80-26 120-6s60 8 80-4v48H0z"), tone("M0 104c40-14 90-12 130 2s50 6 70-2v26H0z", "green2", 0.5),
                *r_tree(44, 96, 62), *r_tree(150, 100, 48, "green2", "green"), *r_flower(92, 120, "rose"), *r_flower(108, 122, "butter"), *r_flower(124, 119, "violet"),
                r_gull(100, 30), r_gull(118, 22)]  # fmt: skip
    if univers == "enfance":
        return [*frame(RW, RH, "sky"), cloud(20, 30, 10), *r_open_book(100, 92, 1.05, "coral"),
                F("path", "violet", "ink", 1.6, d="M82 78V56l6-6 6 6v22zM106 78V50l7-7 7 7v28z"), F("path", "coral2", "ink", 1.4, d="M88 50v-8l6 3-6 3M113 43v-9l6 3-6 3"),
                *r_balloon(150, 34, "coral"), *r_balloon(166, 46, "teal"), *stars([(52, 40, 4), (36, 62, 2.5)])]  # fmt: skip
    if univers == "savoirs":
        return [*frame(RW, RH, "sky"), *r_globe(52, 56, 24), *stack(110, 116, ["coral", "teal", "butter"], [56, 50, 46], 10), *r_flask(170, 116), *r_bulb(144, 30)]
    if univers == "scene":
        return [*frame(RW, RH, "night2"), F("path", "star", d="M100 0l-46 130h92z", opacity=0.16),
                F("path", "coral", "ink", 1.6, d="M0 0h34c-4 30-2 70 8 130H0z"), F("path", "coral", "ink", 1.6, d="M200 0h-34c4 30 2 70-8 130h42z"),
                tone("M0 0h14c0 40 6 90 12 130H0z", "shade", 0.15), F("rect", "wood", "ink", 1.6, x=0, y=114, width=RW, height=16),
                *r_mask(88, 60, "butter", False, -12), *r_mask(114, 64, "teal", True, 12)]  # fmt: skip
    # maritime, par défaut : carte au trésor, boussole et bouteille à la mer (le bateau est déjà dans l'en-tête)
    return [*frame(RW, RH, "sand"), *waves(116, "blue", 2, 8),
            F("path", "paper", "ink", 1.8, d="M18 30l28-8 28 8 28-8v62l-28 8-28-8-28 8z"), tone("M46 22l28 8v62l-28-8z", "shade", 0.08),
            F("path", "none", "coral2", 2, d="M28 70q14-24 30-8t30-20", stroke_dasharray="3 4"), F("path", "none", "coral2", 2.6, d="M84 36l8 8m0-8l-8 8"),
            F("circle", "paper", "ink", 1.8, cx=150, cy=46, r=20), F("circle", "none", "ink2", 1.2, cx=150, cy=46, r=15),
            F("path", "coral2", "ink", 1.2, d="M150 30l5 16h-10z"), F("path", "slate", "ink", 1.2, d="M150 62l5-16h-10z"), F("circle", "ink", cx=150, cy=46, r=2),
            gloss("M136 38a16 16 0 0 1 8-8"), shadow(150, 70, 18),
            F("path", "glass", "ink", 1.8, d="M118 100l30-14a6 6 0 0 1 8 3l3 6a6 6 0 0 1-3 8l-30 14a6 6 0 0 1-8-3l-3-6a6 6 0 0 1 3-8z", opacity=0.95),
            F("rect", "wood2", "ink", 1.4, x=158, y=84, width=8, height=7, rx=1.5, transform="rotate(-25 162 88)"),
            F("path", "paper", d="M126 102l18-8", stroke="ink2", sw=1.2), sparkle(184, 20, 4, "paper"), sparkle(100, 18, 3, "paper")]  # fmt: skip


# Le coin lecture de la barre latérale (240 × 190) : dessiné pour le fond sombre de la barre, dans les deux thèmes.
def reading_corner() -> list[Shape]:
    return [
        F("ellipse", "butter", cx=112, cy=132, rx=86, ry=40, opacity=0.12),
        F("path", "butter", d="M58 70L88 80L168 157H34z", opacity=0.2),
        F("path", "paper", d="M66 76L84 82L132 157H58z", opacity=0.12),
        F("rect", "wood", "ink", 1.8, x=6, y=158, width=228, height=10, rx=3),
        tone("M6 163h228v5H6z", "shade", 0.25),
        F("path", "none", "ink", 2.2, d="M62 158v-74q0-12 12-20"),
        F("path", "teal", "ink", 1.8, d="M58 70l20-26 22 14-12 22z"),
        F("rect", "teal2", "ink", 1.6, x=50, y=154, width=24, height=6, rx=2),
        *stack(98, 158, ["coral", "teal", "butter", "violet2"], [64, 58, 62, 52], 10),
        F("path", "paper", "ink", 1.8, d="M178 124h26v26a8 8 0 0 1-8 8h-10a8 8 0 0 1-8-8z"),
        F("path", "none", "ink", 1.8, d="M204 130h4a6 6 0 0 1 0 12h-4"),
        F("rect", "coral2", x=182, y=132, width=18, height=4, rx=2, opacity=0.7),
        F("path", "none", "ink2", 1.6, d="M186 114c-3-5 3-7 0-12M194 116c-3-5 3-7 0-12", opacity=0.8),
        F("path", "coral", "ink", 1.6, d="M206 158l4-24h20l4 24z"),
        leaf(218, 134, 16, "green2", -110), leaf(218, 134, 14, "green", -60), leaf(218, 134, 12, "green2", -150), leaf(218, 134, 13, "green", -20),
        sparkle(30, 30, 4, "star"), sparkle(150, 40, 3, "star"), sparkle(206, 70, 3.5, "star"),
    ]  # fmt: skip


# Personnages originaux de biblyO (140 × 180) : facultatifs, génériques, jamais un personnage existant.
PW, PH = 140, 180


def p_head(x: float, y: float, skin: str, hair: str, style: str) -> list[Shape]:
    out: list[Shape] = []
    if style == "chignon":
        out.append(F("circle", hair, "ink", 1.8, cx=x + 2, cy=y - 26, r=9))
    if style == "longs":
        out.append(F("path", hair, "ink", 1.8, d=f"M{x - 22} {y + 14}c-4-26 4-42 22-42s26 16 22 42z"))
    out += [
        F("circle", skin, "ink", 1.8, cx=x, cy=y, r=20),
        tone(f"M{x + 6} {y - 19}a20 20 0 0 1 0 38a16 20 0 0 0 0 -38z", "shade", 0.12),
        F("circle", "coral", cx=x - 11, cy=y + 7, r=3.5, opacity=0.45),
        F("circle", "coral", cx=x + 11, cy=y + 7, r=3.5, opacity=0.45),
        F("circle", "ink", cx=x - 7, cy=y, r=2.2),
        F("circle", "ink", cx=x + 7, cy=y, r=2.2),
        F("path", "none", "ink", 1.8, d=f"M{x - 6} {y + 9}q6 5 12 0"),
    ]
    if style in ("court", "chignon", "longs"):
        out.append(F("path", hair, "ink", 1.8, d=f"M{x - 20} {y - 2}c0-14 8-22 20-22s20 8 20 22c-6-8-14-11-22-11s-12 4-18 11z"))
    if style == "boucles":
        out += [F("circle", hair, "ink", 1.6, cx=x + dx, cy=y + dy, r=6.5) for dx, dy in ((-16, -8), (-10, -17), (0, -21), (10, -17), (16, -8))]
    return out


def arm(d: str, sleeve: str) -> list[Shape]:
    """Un bras : contour encré, puis la manche par-dessus (traits arrondis)."""
    return [F("path", "none", "ink", 11, d=d, stroke_linecap="round"), F("path", "none", sleeve, 7.4, d=d, stroke_linecap="round")]


def hand(x: float, y: float, skin: str) -> Shape:
    return F("circle", skin, "ink", 1.6, cx=x, cy=y, r=5)


def character(kind: str) -> list[Shape]:
    cx = 70
    if kind == "bibliothecaire":
        return [shadow(cx, 172, 40), F("path", "teal", "ink", 1.8, d="M38 172c0-34 12-60 32-60s32 26 32 60z"), tone("M74 112c16 4 28 28 28 60H78z", "shade", 0.12),
                F("path", "paper", "ink", 1.4, d="M62 114l8 14 8-14"), F("path", "none", "coral2", 1.6, d="M64 116l6 24 6-24"),
                F("rect", "paper", "ink", 1.3, x=65, y=138, width=10, height=8, rx=1.5),
                *p_head(cx, 96, "peach", "wood2", "chignon"), gloss("M58 82a14 14 0 0 1 10-6"),
                F("circle", "glass", "ink", 1.6, cx=63, cy=96, r=6, opacity=0.6), F("circle", "glass", "ink", 1.6, cx=77, cy=96, r=6, opacity=0.6),
                F("path", "none", "ink", 1.6, d="M69 96h2"), F("path", "none", "paper", 1.2, d="M60 93l3-2M74 93l3-2"),
                *arm("M44 136q2 12 8 18", "teal"), *arm("M96 136q-2 12-8 18", "teal"),
                *stack(50, 166, ["coral", "butter", "violet2"], [40, 36, 38], 9), hand(52, 152, "peach"), hand(90, 152, "peach")]  # fmt: skip
    if kind == "lecteur":
        return [shadow(cx, 172, 40), F("path", "coral", "ink", 1.8, d="M36 172c0-32 14-58 34-58s34 26 34 58z"), tone("M74 114c18 4 30 26 30 58H80z", "shade", 0.12),
                F("path", "none", "paper", 2.4, d="M42 158h56", opacity=0.55), F("path", "none", "paper", 2.4, d="M40 164h60", opacity=0.55),
                F("path", "paper", "ink", 1.4, d="M60 116q10 8 20 0"), *p_head(cx, 98, "wood", "ink2", "court"), gloss("M58 82a14 14 0 0 1 12-5"),
                *r_open_book(70, 132, 0.62, "teal"), hand(44, 140, "wood"), hand(96, 140, "wood")]  # fmt: skip
    if kind == "jeune-lecteur":
        return [shadow(cx, 172, 30), F("rect", "violet2", "ink", 1.6, x=82, y=122, width=20, height=30, rx=6), tone("M94 122h2a6 6 0 0 1 6 6v18a6 6 0 0 1-6 6h-2z", "shade", 0.15),
                F("path", "butter", "ink", 1.8, d="M46 172c0-26 10-46 24-46s24 20 24 46z"), tone("M72 126c12 2 22 20 22 46H76z", "shade", 0.12),
                F("path", "none", "violet2", 3, d="M82 132q-6 10-6 24"), F("path", "none", "coral", 2.6, d="M52 166h36", opacity=0.6),
                *p_head(cx, 112, "ochre", "shade", "boucles"),
                F("rect", "coral", "ink", 1.6, x=52, y=134, width=22, height=28, rx=2, transform="rotate(-12 63 148)"), F("path", "none", "paper", 2, d="M58 140h10", transform="rotate(-12 63 148)"),
                tone("M54 136l4 26", "shade", 0.15), hand(58, 160, "ochre"), hand(76, 152, "ochre"),
                sparkle(30, 60, 6, "butter"), sparkle(112, 76, 4, "teal")]  # fmt: skip
    if kind == "explorateur":
        return [shadow(cx, 172, 40), F("rect", "green2", "ink", 1.8, x=84, y=118, width=26, height=36, rx=6), tone("M100 118h4a6 6 0 0 1 6 6v24a6 6 0 0 1-6 6h-4z", "shade", 0.15),
                F("path", "ochre", "ink", 1.8, d="M38 172c0-32 12-58 32-58s32 26 32 58z"), tone("M74 114c16 4 28 26 28 58H80z", "shade", 0.12),
                F("path", "none", "wood2", 3, d="M56 118l30 46"), F("rect", "paper", "ink", 1.2, x=46, y=150, width=10, height=8, rx=1.5),
                *p_head(cx, 96, "sand", "wood2", "court"), F("path", "wood", "ink", 1.8, d="M42 82c4-14 16-20 28-20s24 6 28 20z"),
                F("path", "none", "coral2", 2.2, d="M44 78h52"), F("rect", "wood2", "ink", 1.6, x=34, y=78, width=72, height=7, rx=3.5), gloss("M52 74a22 22 0 0 1 14-9"),
                *map_sheet_small(30, 128), hand(30, 142, "sand"), hand(72, 136, "sand")]  # fmt: skip
    # restauratrice : le pinceau est tenu, la loupe au cou, le livre réparé sur le tablier
    return [shadow(cx, 172, 40), F("path", "plum", "ink", 1.8, d="M38 172c0-32 12-58 32-58s32 26 32 58z"), tone("M74 114c16 4 28 26 28 58H80z", "shade", 0.12),
            F("path", "sand", "ink", 1.6, d="M52 122h36v50H52z"), F("path", "none", "ink", 1.4, d="M52 122l-6-8M88 122l6-8"), F("path", "none", "wood2", 1.2, d="M56 166h28", stroke_dasharray="2 3"),
            *p_head(cx, 98, "peach", "coral2", "longs"), gloss("M58 82a14 14 0 0 1 12-6"),
            F("path", "none", "ink2", 1.2, d="M60 118q10 10 20 0"), F("circle", "glass", "ink", 1.4, cx=70, cy=128, r=4.5, opacity=0.8),
            F("rect", "teal", "ink", 1.6, x=56, y=138, width=28, height=22, rx=2), F("path", "paper", "ink", 1.4, d="M62 144h16v6H62z"), F("path", "none", "butter", 3, d="M70 138v22", opacity=0.9),
            *arm("M94 132q8-6 10-18", "plum"),
            F("path", "wood2", "ink", 1.6, d="M100 116l10-22 4 2-8 22z"), F("path", "butter", "ink", 1.4, d="M108 92l6-10 4 2-4 10z"), hand(104, 114, "peach")]  # fmt: skip


def map_sheet_small(x: float, y: float) -> list[Shape]:
    return [
        F("path", "paper", "ink", 1.6, d=f"M{x} {y}l14-4 14 4 14-4v26l-14 4-14-4-14 4z"),
        F("path", "none", "coral2", 1.6, d=f"M{x + 6} {y + 16}q8-10 16 0t16-6", stroke_dasharray="2 3"),
        F("path", "none", "coral2", 2, d=f"M{x + 36} {y + 6}l4 4m0-4l-4 4"),
    ]


EDITORIAL_FAMILIES = ("Badges", "Résumés", "Barre latérale", "Personnages")
BADGES: list[tuple[str, str, str, str]] = [(f"badge-{c.key}", c.label, c.picto, c.hue) for c in vocab.CLASSIFICATIONS]  # (id, libellé, picto, teinte)
BADGES += [("badge-autre", "Autre catégorie", vocab.CLASSIFICATION_FALLBACK, "neutral"), ("badge-serie", "Série", "serie", "violet")]
BADGES += [(f"badge-{picto}", label, picto, DOC_HUES[picto]) for picto, label in _DOC_LABELS]
CHARACTERS = {"bibliothecaire": "Bibliothécaire", "lecteur": "Lecteur", "jeune-lecteur": "Jeune lectrice", "explorateur": "Explorateur de livres", "restauratrice": "Restauratrice de livres"}  # fmt: skip


def scene_body(entry: Entry, theme: str) -> str:
    if entry.ident.startswith("badge-"):
        _ident, _label, picto, hue = next(item for item in BADGES if item[0] == entry.ident)
        return badge_markup(picto, hue, theme)
    if entry.ident.startswith("resume-"):
        return "".join(render_scene_shape(shape, PALETTES[theme]) for shape in resume_scene(entry.ident[7:]))
    if entry.ident == "barre-coin-lecture":  # la barre latérale est sombre dans les deux thèmes
        return "".join(render_scene_shape(shape, PALETTES["sombre"]) for shape in reading_corner())
    if entry.ident.startswith("perso-"):
        return "".join(render_scene_shape(shape, PALETTES[theme]) for shape in character(entry.ident[6:]))
    if entry.ident.startswith("illus-"):
        item = next(c for c in vocab.CLASSIFICATIONS if c.scene == entry.ident)
        return classification_scene(item, theme)
    return scene_markup(entry.ident, theme)


def pictos_sprite() -> str:
    symbols = [
        f'<symbol id="{entry.ident}" viewBox="0 0 32 32">{render_picto(PICTOS[entry.ident])}</symbol>'
        for entry in picto_entries()
    ]
    return _sprite(symbols)


def scenes_sprite() -> str:
    symbols = []
    for entry in scene_entries():
        for theme, suffix in (("clair", ""), ("sombre", "--sombre")):
            body = scene_body(entry, theme)
            symbols.append(
                f'<symbol id="{entry.ident}{suffix}" viewBox="0 0 {entry.width} {entry.height}">{body}</symbol>'
            )
    return _sprite(symbols)


def _sprite(symbols: list[str]) -> str:
    return '<svg xmlns="http://www.w3.org/2000/svg">\n<!-- ' + HEADER + " -->\n" + "\n".join(symbols) + "\n</svg>\n"


def standalone(entry: Entry, theme: str, picto: bool) -> str:
    if picto:
        color = "#2C4349" if theme == "clair" else "#DCE5E2"
        body = render_picto(PICTOS[entry.ident]).replace("currentColor", color)
    else:
        body = scene_body(entry, theme)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {entry.width} {entry.height}" '
        f'width="{entry.width * (3 if picto else 2)}" height="{entry.height * (3 if picto else 2)}" role="img" '
        f'aria-label="{html.escape(entry.label)}"><!-- {HEADER} -->{body}</svg>\n'
    )


# --- Galerie ---------------------------------------------------------------------------------------------------------
def gallery(pictos: str, scenes: str) -> str:
    def section(title: str, items: list[Entry], picto: bool) -> str:
        cards = []
        for entry in items:
            if picto:
                art = f'<svg class="p" viewBox="0 0 32 32"><use href="#{entry.ident}"/></svg>'
            else:
                art = (
                    f'<svg class="s c" viewBox="0 0 {entry.width} {entry.height}"><use href="#{entry.ident}"/></svg>'
                    f'<svg class="s d" viewBox="0 0 {entry.width} {entry.height}"><use href="#{entry.ident}--sombre"/></svg>'
                )
            cards.append(f'<figure class="{"fp" if picto else "fs"}">{art}<figcaption><b>{html.escape(entry.label)}</b>'
                         f"<code>{entry.ident}</code></figcaption></figure>")  # fmt: skip
        return f'<h2>{html.escape(title)} <small>({len(items)})</small></h2><div class="grid {"gp" if picto else "gs"}">{"".join(cards)}</div>'

    families: dict[str, list[Entry]] = {}
    for entry in picto_entries():
        families.setdefault(entry.family, []).append(entry)
    parts = [section(f"Pictogrammes — {family}", items, True) for family, items in families.items()]
    scene_families: dict[str, list[Entry]] = {}
    for entry in scene_entries():
        scene_families.setdefault(entry.family, []).append(entry)
    parts += [section(f"Illustrations — {family}", items, False) for family, items in scene_families.items()]
    total = len(picto_entries()) + len(scene_entries())
    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><title>biblyO — illustrations originales (L12-C)</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{{--bg:#FBF6EE;--card:#fff;--text:#1B1F22;--muted:#5B605D;--line:#E4DED3;--ink:#2C4349;font:500 16px/1.5 system-ui,sans-serif}}
body.sombre{{--bg:#111618;--card:#182023;--text:#ECEFEC;--muted:#A8B2B0;--line:#2B373B;--ink:#DCE5E2}}
body{{margin:0;padding:24px 32px 64px;background:var(--bg);color:var(--text)}}
h1{{font-size:2rem;margin:0 0 4px}} h2{{font-size:1.25rem;margin:32px 0 12px}} h2 small{{color:var(--muted);font-weight:500}}
p{{color:var(--muted);max-width:70ch}}
.grid{{display:grid;gap:12px}} .gp{{grid-template-columns:repeat(auto-fill,minmax(150px,1fr))}} .gs{{grid-template-columns:repeat(auto-fill,minmax(260px,1fr))}}
figure{{margin:0;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px;display:flex;flex-direction:column;gap:10px;align-items:center}}
.p{{width:48px;height:48px;color:var(--ink)}} .fp .p{{background:color-mix(in srgb,var(--ink) 8%,transparent);border-radius:12px;padding:8px}}
.s{{width:100%;height:auto;border-radius:10px}} .s.d{{display:none}} body.sombre .s.c{{display:none}} body.sombre .s.d{{display:block}}
figcaption{{display:flex;flex-direction:column;align-items:center;text-align:center;font-size:.875rem}} code{{color:var(--muted);font-size:.75rem}}
button{{font:inherit;padding:8px 14px;border-radius:10px;border:1px solid var(--line);background:var(--card);color:var(--text);cursor:pointer}}
</style></head>
<body>
<h1>biblyO — illustrations originales</h1>
<p>{total} dessins créés pour biblyO (lot L12-C), générés par <code>scripts/illustrations.py</code>. Licence EUPL-1.2.
Aucun dessin n'est repris de la maquette ni d'une autre source. Les pictogrammes prennent la couleur du texte qui les entoure ;
les illustrations existent en palette claire et sombre.</p>
<p><button type="button" id="theme">Basculer clair / sombre</button></p>
<div hidden>{pictos}{scenes}</div>
{"".join(parts)}
<script>document.getElementById('theme').onclick=()=>document.body.classList.toggle('sombre')</script>
</body></html>
"""


def outputs() -> dict[Path, str]:
    pictos, scenes = pictos_sprite(), scenes_sprite()
    return {
        STATIC / "pictos.svg": pictos,
        STATIC / "scenes.svg": scenes,
        GALLERY: gallery(pictos, scenes),
    }


# --- Export (livrables hors dépôt) -------------------------------------------------------------------------------------
def export(target: Path) -> None:
    from PIL import Image
    from playwright.sync_api import sync_playwright

    if target.exists():
        shutil.rmtree(target)
    for path, content in outputs().items():
        destination = target / ("galerie.html" if path == GALLERY else f"feuilles/{path.name}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")
    shutil.copy(Path(__file__), target / "source-illustrations.py")
    jobs: list[tuple[Path, str, tuple[int, int]]] = []
    for picto, entries in ((True, picto_entries()), (False, scene_entries())):
        for entry in entries:
            for theme in ("clair", "sombre"):
                folder = target / "svg" / theme / ("pictogrammes" if picto else "illustrations")
                folder.mkdir(parents=True, exist_ok=True)
                svg = standalone(entry, theme, picto)
                (folder / f"{entry.ident}.svg").write_text(svg, encoding="utf-8")
                size = (entry.width * (3 if picto else 2), entry.height * (3 if picto else 2))
                jobs.append(
                    (
                        target / "raster" / theme / ("pictogrammes" if picto else "illustrations") / entry.ident,
                        svg,
                        size,
                    )
                )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(device_scale_factor=2)
        for base, svg, (width, height) in jobs:
            base.parent.mkdir(parents=True, exist_ok=True)
            page.set_viewport_size({"width": width, "height": height})
            page.set_content(f"<html><body style='margin:0;background:transparent'>{svg}</body></html>")
            png = page.screenshot(omit_background=True, clip={"x": 0, "y": 0, "width": width, "height": height})
            image = Image.open(io.BytesIO(png))
            image.save(base.with_suffix(".png"), optimize=True)
            image.save(base.with_suffix(".webp"), quality=90, method=6)
            image.save(base.with_suffix(".avif"), quality=70)
        browser.close()
    archive = target.parent / f"{target.name}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(target.rglob("*")):
            if path.is_file():
                bundle.write(path, path.relative_to(target.parent))
    print(f"{len(jobs)} fichiers SVG, autant en PNG, WebP et AVIF ; archive : {archive}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--verifier", action="store_true", help="échoue si les fichiers du dépôt ne sont plus à jour")
    parser.add_argument("--exporter", type=Path, help="dossier des livrables (SVG par thème, PNG, WebP, AVIF, ZIP)")
    options = parser.parse_args()
    files = outputs()
    if options.verifier:
        stale = [
            path for path, content in files.items() if not path.exists() or path.read_text(encoding="utf-8") != content
        ]
        for path in stale:
            print(f"{path.relative_to(ROOT)} : à régénérer (uv run python scripts/illustrations.py)")
        return 1 if stale else 0
    if options.exporter:
        export(options.exporter)
        return 0
    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    print(f"{len(picto_entries())} pictogrammes, {len(scene_entries())} illustrations (deux palettes chacune).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
