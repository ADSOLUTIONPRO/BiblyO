#!/usr/bin/env python3
# SPDX-License-Identifier: EUPL-1.2
"""Design system : contrastes AA sur les jetons, aucune couleur en dur hors de `tokens.css`, typographie en rem.

Typographie (lot L12-B, docs/design/typographie.md) : la racine reste à 100 %, l'échelle vit dans `tokens.css` et
aucune taille de police n'est écrite en px, sauf pour le logo et les objets physiques dessinés en miniature.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STYLES = ROOT / "src" / "biblyo" / "static" / "src"
TOKENS = STYLES / "tokens.css"
HARD_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|oklch)\(")

#: L'échelle typographique attendue (16 px par défaut, la préférence du navigateur sinon).
TYPE_SCALE = {
    "fs-xs": ".875rem",  # lot L12-F : le plancher ; plus rien d'ordinaire sous 14 px
    "fs-sm": ".875rem",
    "fs-md": "1rem",
    "fs-h4": "1.125rem",
    "fs-h3": "1.25rem",
    "fs-h2": "1.5rem",
    "fs-h1": "2rem",
}
#: Seules tailles en px admises : le mot-symbole du logo, et le texte des objets dessinés à l'échelle (couvertures de
#: remplacement, tomes et dos des étagères, livre 3D du carnet, vignettes de série, initiales des avatars).
PX_FONT_ALLOWED = re.compile(
    r"\.wm\b|^\.cover \.|\.cover \.nu|\.tome\b|\.spn\b|\.level-lab|\.lvl-over|\.more-free|^\.ins\b|"
    r"\.sc-(?:n|x|e|ph)\b|\.sc-more \.sc-ph|\.b3-(?:page|art|spine|ico|cmp-arrow)|\.b3\.is-spine|"
    r"^\.ini\b|\.ini\.(?:sm|lg)"
)
PX_FONT = re.compile(r"(?:^|[;{\s])font(?:-size)?\s*:[^;}]*?\d(?:\.\d+)?px")

TEXT = 4.5  # WCAG AA, texte courant
GRAPHIC = 3.0  # WCAG AA, composants d'interface et icônes

_MODULES = ("cat", "ser", "she", "loan", "rdr", "enr", "inv", "io", "sta", "ok", "late", "due", "info")
#: Teintes des classes illustrées (lot L12-C).
_HUES = (
    *("coral", "butter", "teal", "violet", "indigo", "slate", "ochre", "green", "peach", "sky", "rose", "plum"),
    "neutral",
)
#: (premier plan, fond, seuil)
PAIRS: list[tuple[str, str, float]] = [
    ("text", "bg", TEXT),
    ("text", "surface", TEXT),
    ("text", "surface-2", TEXT),
    ("muted", "bg", TEXT),
    ("muted", "surface", TEXT),
    ("muted", "surface-2", TEXT),
    ("due-ink", "surface", TEXT),
    ("faint", "bg", TEXT),
    ("faint", "surface", TEXT),
    ("accent", "bg", TEXT),
    ("accent", "surface", TEXT),
    ("on-accent", "accent", TEXT),
    ("on-accent", "accent-hover", TEXT),
    ("accent-ink", "accent-soft", TEXT),
    ("on-late", "late", TEXT),
    ("late-ink", "bg", TEXT),
    ("late-ink", "surface", TEXT),
    ("on-avatar", "avatar", TEXT),
    *(("on-avatar", f"ini-{index}", TEXT) for index in range(6)),
    ("on-coral", "brand-coral", TEXT),
    ("on-brand", "brand-ink", TEXT),
    ("side-text", "side-bg", TEXT),
    ("side-text", "side-hover", TEXT),
    ("side-text", "side-on", TEXT),
    ("side-muted", "side-bg", TEXT),
    ("side-strong", "side-on", TEXT),
    ("pick-ink", "pick-soft", TEXT),
    ("pick-ink", "surface", TEXT),
    ("pick", "surface", GRAPHIC),
    ("pick", "surface-2", GRAPHIC),
    ("line-strong", "surface", GRAPHIC),
    ("line-strong", "bg", GRAPHIC),
    ("brand-coral", "bg", GRAPHIC),
    ("brand-coral", "surface", GRAPHIC),
    ("brand-coral", "side-bg", GRAPHIC),
    *((f"{module}-ink", f"{module}-soft", TEXT) for module in _MODULES),
    *((module, f"{module}-soft", GRAPHIC) for module in _MODULES),
    *((module, "surface", GRAPHIC) for module in _MODULES),
    *(("on-spine", f"cv-{index}", TEXT) for index in range(9)),
    # étagères : en-tête du meuble, étiquette des niveaux, dos en préparation, dépassement, places en plus
    ("on-wood", "wood", TEXT),
    ("she-ink", "wood-back", TEXT),
    ("she-ink", "wood-back-2", TEXT),
    ("text", "wood-back", TEXT),
    ("text", "wood-back-2", TEXT),
    ("late-ink", "wood-back", TEXT),
    ("hit", "wood-back", GRAPHIC),
    ("hit", "wood-back-2", GRAPHIC),
    ("accent", "wood-back", GRAPHIC),
    ("spine-edge", "wood-back", GRAPHIC),
    ("she", "surface-3", GRAPHIC),
    ("late", "surface-3", GRAPHIC),
    *((f"side-{m}", "side-bg", GRAPHIC) for m in ("cat", "ser", "she", "loan", "rdr", "enr", "inv", "io", "sta")),
    # classes illustrées : pictogramme sur son fond doux et sur la carte, texte sur le fond doux
    *((f"hue-{hue}", f"hue-{hue}-soft", GRAPHIC) for hue in _HUES),
    *((f"hue-{hue}", "surface", GRAPHIC) for hue in _HUES),
    *((f"hue-{hue}-ink", f"hue-{hue}-soft", TEXT) for hue in _HUES),
]


def parse_tokens(css: str) -> tuple[dict[str, str], dict[str, str]]:
    """Valeurs hexadécimales des jetons, thème clair puis surcharges du thème sombre."""
    declaration = re.compile(r"--([\w-]+)\s*:\s*(#[0-9a-fA-F]{6})\b")
    light = re.search(r":root\s*\{(.*?)\n\}", css, re.S)
    dark = re.search(r'\[data-theme="dark"\]\s*\{(.*?)\n\}', css, re.S)
    light_values = dict(declaration.findall(light.group(1))) if light else {}
    dark_values = {**light_values, **(dict(declaration.findall(dark.group(1))) if dark else {})}
    return light_values, dark_values


def luminance(color: str) -> float:
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(first: str, second: str) -> float:
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def check_contrasts(css: str) -> list[str]:
    problems = []
    for theme, values in zip(("clair", "sombre"), parse_tokens(css), strict=True):
        for foreground, background, minimum in PAIRS:
            if foreground not in values or background not in values:
                problems.append(f"thème {theme} : jeton absent ({foreground} ou {background})")
                continue
            ratio = contrast(values[foreground], values[background])
            if ratio < minimum:
                problems.append(f"thème {theme} : {foreground} sur {background} = {ratio:.2f} (minimum {minimum})")
    return problems


def check_hard_colors(styles: Path = STYLES) -> list[str]:
    problems = []
    for path in sorted(styles.glob("*.css")):
        if path.name == TOKENS.name:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if HARD_COLOR.search(line):
                problems.append(f"{path.name}:{number}: couleur en dur")
    return problems


def check_typography(styles: Path = STYLES) -> list[str]:
    """Racine à 100 %, échelle en rem dans les jetons, aucune taille de police en px hors des exceptions."""
    problems = []
    tokens = (styles / TOKENS.name).read_text(encoding="utf-8")
    for name, value in TYPE_SCALE.items():
        if not re.search(rf"--{name}\s*:\s*{re.escape(value)}\s*;", tokens):
            problems.append(f"tokens.css : --{name} doit valoir {value}")
    base = (styles / "base.css").read_text(encoding="utf-8")
    if not re.search(r"html\{[^}]*font-size:100%", base):
        problems.append("base.css : la racine doit rester à font-size:100 %")
    body = re.search(r"body\{([^}]*)\}", base)
    if body is None or "var(--fs-md)" not in body.group(1):
        problems.append("base.css : le corps du texte doit valoir var(--fs-md)")
    for path in sorted(styles.glob("*.css")):
        if path.name in (TOKENS.name, "fonts.css"):
            continue
        css = path.read_text(encoding="utf-8")
        for rule in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
            selector = rule.group(1).strip().splitlines()[-1].strip()
            if PX_FONT.search("{" + rule.group(2)) and not PX_FONT_ALLOWED.search(selector):
                number = css.count("\n", 0, rule.start(2)) + 1
                problems.append(f"{path.name}:{number}: taille de police en px ({selector}) : utiliser un jeton --fs-*")
    return problems


def check() -> list[str]:
    return [*check_contrasts(TOKENS.read_text(encoding="utf-8")), *check_hard_colors(), *check_typography()]


def main() -> int:
    problems = check()
    for problem in problems:
        print(problem)
    if problems:
        return 1
    print(
        f"Design : {len(PAIRS)} paires de contraste conformes dans les deux thèmes, aucune couleur en dur, "
        "typographie en rem sur une racine à 100 %."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
