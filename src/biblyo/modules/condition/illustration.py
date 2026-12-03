# SPDX-License-Identifier: EUPL-1.2
"""Le livre illustré du carnet d'état (lot L9-B) : huit vues originales, dessinées ici en SVG, dont chaque partie est
une **zone** (code stable de `catalog.ZONES`) et, pour les grandes surfaces, une **position** précise (« en haut à
droite », « en queue », « face intérieure »…).

Chaque zone est un bouton (`role="button"`, `tabindex="0"`, nom accessible complet) : un clic ou Entrée ouvre les
anomalies de cette partie. Les anomalies présentes s'y affichent en repères numérotés, de la couleur de leur gravité ;
une anomalie nouvelle ou aggravée est cerclée. Aucune couleur n'est écrite ici : tout passe par des classes, que la
feuille de style relie aux jetons du thème (clair et sombre). Une liste équivalente existe toujours à côté du dessin,
pour le clavier et les lecteurs d'écran.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from markupsafe import Markup, escape

from . import catalog


@dataclass(frozen=True)
class Hit:
    """Une partie cliquable : zone, position éventuelle, forme SVG et point d'ancrage des repères."""

    zone: str
    position: str
    shape: str
    anchor: tuple[float, float]


@dataclass(frozen=True)
class Mark:
    """Une anomalie à montrer sur le dessin."""

    zone: str
    position: str | None
    severity: str
    change: str
    number: int


def _f(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".")


def _rect(x: float, y: float, w: float, h: float, extra: str = "") -> str:
    return f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}"{extra}/>'


def _grid(zone: str, x: float, y: float, w: float, h: float) -> list[Hit]:
    """Une surface en neuf positions : haut, milieu, bas × gauche, centre, droite."""
    rows, cols = ("top", "", "bottom"), ("left", "", "right")
    names = {
        ("top", "left"): "top_left",
        ("top", ""): "top",
        ("top", "right"): "top_right",
        ("", "left"): "left",
        ("", ""): "center",
        ("", "right"): "right",
        ("bottom", "left"): "bottom_left",
        ("bottom", ""): "bottom",
        ("bottom", "right"): "bottom_right",
    }
    hits = []
    for row_index, row in enumerate(rows):
        for col_index, col in enumerate(cols):
            cx, cy = x + col_index * w / 3, y + row_index * h / 3
            hits.append(
                Hit(zone, names[(row, col)], _rect(cx, cy, w / 3, h / 3, ' class="bz-hit"'), (cx + w / 6, cy + h / 6))
            )
    return hits


def _bands(zone: str, x: float, y: float, w: float, h: float, positions: Sequence[str], *, vertical: bool) -> list[Hit]:
    """Une surface en bandes : de haut en bas (`vertical`) ou de gauche à droite."""
    hits = []
    count = len(positions)
    for index, position in enumerate(positions):
        if vertical:
            by, bh = y + index * h / count, h / count
            hits.append(Hit(zone, position, _rect(x, by, w, bh, ' class="bz-hit"'), (x + w / 2, by + bh / 2)))
        else:
            bx, bw = x + index * w / count, w / count
            hits.append(Hit(zone, position, _rect(bx, y, bw, h, ' class="bz-hit"'), (bx + bw / 2, y + h / 2)))
    return hits


def _corner(zone: str, points: str, anchor: tuple[float, float]) -> Hit:
    return Hit(zone, "", f'<polygon points="{points}" class="bz-hit bz-corner"/>', anchor)


def _whole(zone: str, shape: str, anchor: tuple[float, float]) -> Hit:
    return Hit(zone, "", shape, anchor)


# --- Dessins (décor, non cliquable) -----------------------------------------------------------------------------------
def _cover_art(x: float, y: float, w: float, h: float, *, back: bool = False) -> str:
    """Une couverture d'album inventée : bandeau de titre, médaillon du tome, paysage aux hirondelles."""
    if back:
        lines = "".join(
            _rect(x + 28, y + 70 + i * 16, w - 56 - (i % 3) * 30, 6, ' class="bk-ink-soft" rx="3"') for i in range(9)
        )
        return (
            _rect(x + 18, y + 22, w - 36, 30, ' class="bk-band" rx="6"')
            + lines
            + _rect(x + w / 2 - 54, y + h - 120, 108, 40, ' class="bk-cartouche" rx="4"')
            + _rect(x + w - 112, y + h - 64, 86, 40, ' class="bk-paper"')
            + "".join(
                _rect(x + w - 106 + i * 5.5, y + h - 60, 2.2 if i % 3 else 3.4, 26, ' class="bk-ink"')
                for i in range(14)
            )
        )
    # Toutes les mesures suivent la taille de la couverture : le même dessin sert à la jaquette, plus petite.
    k = w / 290
    band = 78 * k
    sky_top = y + 18 + band + 16 * k
    sky_h = h - (sky_top - y) - 20 * k
    sky = _rect(x + 16 * k, sky_top, w - 32 * k, sky_h, ' class="bk-sky" rx="6"')
    sun = f'<circle cx="{_f(x + w - 70 * k)}" cy="{_f(sky_top + 56 * k)}" r="{_f(26 * k)}" class="bk-sun"/>'
    base = sky_top + sky_h
    rise = min(150 * k, sky_h * 0.55)
    left, right = x + 16 * k, x + w - 16 * k
    hill_back = (
        f'<path class="bk-hill-back" d="M{_f(left)} {_f(base - rise * 0.47)} Q {_f(x + w * 0.35)} {_f(base - rise)} '
        f"{_f(x + w * 0.62)} {_f(base - rise * 0.53)} T {_f(right)} {_f(base - rise * 0.64)} V {_f(base)} "
        f'H {_f(left)} Z"/>'
    )
    hill_front = (
        f'<path class="bk-hill" d="M{_f(left)} {_f(base - rise * 0.2)} Q {_f(x + w * 0.4)} {_f(base - rise * 0.62)} '
        f'{_f(right)} {_f(base - rise * 0.27)} V {_f(base)} H {_f(left)} Z"/>'
    )
    birds = "".join(
        f'<path class="bk-bird" d="M{_f(x + w * fx)} {_f(sky_top + sky_h * fy)} q {_f(9 * k)} {_f(-8 * k)} '
        f'{_f(18 * k)} 0 q {_f(9 * k)} {_f(-8 * k)} {_f(18 * k)} 0"/>'
        for fx, fy in ((0.2, 0.25), (0.41, 0.15), (0.33, 0.36))
    )
    title = (
        _rect(x + 16 * k, y + 18 * k, w - 32 * k, band, ' class="bk-band" rx="8"')
        + _rect(x + 34 * k, y + 36 * k, w - 120 * k, 14 * k, ' class="bk-title" rx="4"')
        + _rect(x + 34 * k, y + 60 * k, w - 160 * k, 10 * k, ' class="bk-title-soft" rx="4"')
        + f'<circle cx="{_f(x + w - 52 * k)}" cy="{_f(y + 57 * k)}" r="{_f(17 * k)}" class="bk-medal"/>'
        + f'<text x="{_f(x + w - 52 * k)}" y="{_f(y + 64 * k)}" class="bk-medal-n{" bk-medal-sm" if k < 1 else ""}" '
        'text-anchor="middle">7</text>'
    )
    return title + sky + sun + hill_back + hill_front + birds


def _page_block(x: float, y: float, w: float, h: float) -> str:
    lines = "".join(
        f'<line x1="{_f(x)}" y1="{_f(y + i)}" x2="{_f(x + w)}" y2="{_f(y + i)}" class="bk-leaf"/>'
        for i in range(4, int(h), 5)
    )
    return _rect(x, y, w, h, ' class="bk-paper"') + lines


def _panels(x: float, y: float, w: float, h: float, *, bubble: bool) -> str:
    """Une planche de BD : six cases, et un phylactère."""
    out = []
    gap = 8
    cw, ch = (w - gap * 3) / 2, (h - gap * 4) / 3
    for row in range(3):
        for col in range(2):
            span = 2 if (row == 1 and bubble) else 1
            if span == 2 and col == 1:
                continue
            cx, cy = x + gap + col * (cw + gap), y + gap + row * (ch + gap)
            out.append(_rect(cx, cy, cw * span + gap * (span - 1), ch, ' class="bk-frame" rx="2"'))
    if bubble:
        out.append(f'<ellipse cx="{_f(x + w * 0.62)}" cy="{_f(y + h * 0.43)}" rx="30" ry="15" class="bk-bubble"/>')
    return "".join(out)


# --- Vues -------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class View:
    code: str
    width: int
    height: int
    decor: str
    hits: tuple[Hit, ...]
    captions: tuple[tuple[float, float, str], ...] = ()


def _front() -> View:
    x, y, w, h = 62, 30, 290, 450
    decor = (
        '<ellipse cx="210" cy="496" rx="170" ry="10" class="bk-shadow"/>'
        + _rect(40, y + 4, 24, h - 4, ' class="bk-spine" rx="5"')
        + _page_block(x + w - 6, y + 6, 16, h - 10)
        + f'<path d="M{x} {y} H{x + w - 10} Q{x + w} {y} {x + w} {y + 10} V{y + h - 10} Q{x + w} {y + h} '
        f'{x + w - 10} {y + h} H{x} Z" class="bk-board"/>' + _cover_art(x, y, w, h)
    )
    hits = [
        *_grid("front_cover", x, y, w, h),
        _corner(
            "front_corner_top",
            f"{x + w - 46},{y} {x + w},{y} {x + w},{y + 46} {x + w - 46},{y + 46}",
            (x + w - 14, y + 14),
        ),
        _corner(
            "front_corner_bottom",
            f"{x + w - 46},{y + h} {x + w},{y + h} {x + w},{y + h - 46} {x + w - 46},{y + h - 46}",
            (x + w - 14, y + h - 14),
        ),
    ]
    return View("front", 420, 520, decor, tuple(hits))


def _back() -> View:
    x, y, w, h = 68, 30, 290, 450
    decor = (
        '<ellipse cx="210" cy="496" rx="170" ry="10" class="bk-shadow"/>'
        + _rect(x + w - 2, y + 4, 24, h - 4, ' class="bk-spine" rx="5"')
        + _page_block(x - 10, y + 6, 16, h - 10)
        + f'<path d="M{x + 10} {y} H{x + w} V{y + h} H{x + 10} Q{x} {y + h} {x} {y + h - 10} V{y + 10} '
        f'Q{x} {y} {x + 10} {y} Z" class="bk-board bk-board-back"/>' + _cover_art(x, y, w, h, back=True)
    )
    hits = [
        *_grid("back_cover", x, y, w, h),
        _corner("back_corner_top", f"{x},{y} {x + 46},{y} {x + 46},{y + 46} {x},{y + 46}", (x + 14, y + 14)),
        _corner(
            "back_corner_bottom",
            f"{x},{y + h} {x + 46},{y + h} {x + 46},{y + h - 46} {x},{y + h - 46}",
            (x + 14, y + h - 14),
        ),
    ]
    return View("back", 420, 520, decor, tuple(hits))


def _spine() -> View:
    x, y, w, h = 172, 20, 76, 480
    decor = (
        '<ellipse cx="210" cy="508" rx="70" ry="7" class="bk-shadow"/>'
        + _rect(x, y, w, h, ' class="bk-spine" rx="10"')
        + _rect(x + 6, y + 4, w - 12, 26, ' class="bk-cap" rx="6"')
        + _rect(x + 6, y + h - 30, w - 12, 26, ' class="bk-cap" rx="6"')
        + f'<circle cx="{x + w / 2}" cy="{y + 70}" r="18" class="bk-medal"/>'
        + f'<text x="{x + w / 2}" y="{y + 77}" class="bk-medal-n" text-anchor="middle">7</text>'
        + "".join(_rect(x + w / 2 - 6, y + 112 + i * 34, 12, 26, ' class="bk-title" rx="3"') for i in range(7))
        + _rect(x + w / 2 - 14, y + h - 74, 28, 28, ' class="bk-band" rx="14"')
    )
    hits = [
        _whole("spine_head", _rect(x, y, w, 34, ' class="bz-hit"'), (x + w / 2, y + 17)),
        *_bands("spine", x, y + 34, w, h - 68, ("upper", "middle", "lower"), vertical=True),
        _whole("spine_tail", _rect(x, y + h - 34, w, 34, ' class="bz-hit"'), (x + w / 2, y + h - 17)),
    ]
    captions = (
        (x + w + 40, y + 22, "coiffe de tête"),
        (x + w + 40, y + h - 12, "coiffe de queue"),
        (x - 44, y + h / 2, "dos"),
    )
    return View("spine", 420, 520, decor, tuple(hits), captions)


def _open() -> View:
    top, bottom = 34, 384
    left = f"M20 {top + 14} Q 110 {top - 6} 206 {top + 10} V {bottom} Q 110 {bottom - 14} 20 {bottom + 6} Z"
    right = f"M214 {top + 10} Q 310 {top - 6} 400 {top + 14} V {bottom + 6} Q 310 {bottom - 14} 214 {bottom} Z"
    decor = (
        f'<path d="M8 {top + 22} H412 V{bottom + 14} H8 Z" class="bk-board" />'
        + f'<path d="{left}" class="bk-paper bk-page"/><path d="{right}" class="bk-paper bk-page"/>'
        + _panels(30, top + 26, 166, bottom - top - 40, bubble=False)
        + _panels(224, top + 26, 166, bottom - top - 40, bubble=True)
        + f'<path d="M206 {top + 10} Q 210 {top + 30} 214 {top + 10} V{bottom} Q 210 {bottom + 12} 206 {bottom} Z" '
        'class="bk-gutter"/>'
        + _rect(30, 420, 170, 110, ' class="bk-board" rx="6"')
        + _rect(40, 428, 150, 94, ' class="bk-endpaper" rx="3"')
        + _rect(220, 420, 170, 110, ' class="bk-board" rx="6"')
        + _rect(230, 428, 150, 94, ' class="bk-endpaper" rx="3"')
    )
    hits = (
        _grid("page_left", 20, top, 186, bottom - top)
        + _grid("page_right", 214, top, 186, bottom - top)
        + _bands("gutter", 204, top, 12, bottom - top, ("head", "upper", "middle", "lower", "tail"), vertical=True)
        + _grid("front_endpaper", 30, 420, 170, 110)
        + _grid("back_endpaper", 220, 420, 170, 110)
    )
    captions = ((115, 413, "garde et contre-plat avant"), (305, 413, "garde et contre-plat arrière"))
    return View("open", 420, 560, decor, tuple(hits), captions)


def _edges() -> View:
    decor = (
        _page_block(30, 40, 250, 64)
        + _rect(30, 40, 250, 64, ' class="bk-edge-frame" rx="4"')
        + _page_block(30, 416, 250, 64)
        + _rect(30, 416, 250, 64, ' class="bk-edge-frame" rx="4"')
        + _rect(320, 40, 64, 440, ' class="bk-paper" rx="4"')
        + "".join(f'<line x1="{326 + i * 4}" y1="44" x2="{326 + i * 4}" y2="476" class="bk-leaf"/>' for i in range(14))
        + _rect(320, 40, 64, 440, ' class="bk-edge-frame" rx="4"')
        + _rect(70, 150, 170, 220, ' class="bk-board" rx="6"')
        + _rect(70, 150, 18, 220, ' class="bk-spine" rx="4"')
    )
    hits = (
        _bands("top_edge", 30, 40, 250, 64, ("front", "middle", "back"), vertical=True)
        + _bands("bottom_edge", 30, 416, 250, 64, ("front", "middle", "back"), vertical=True)
        + _bands("fore_edge", 320, 40, 64, 440, ("head", "upper", "middle", "lower", "tail"), vertical=True)
    )
    captions = (
        (155, 30, "tranche de tête"),
        (155, 500, "tranche de queue"),
        (352, 500, "gouttière"),
        (155, 392, "le livre, vu de face"),
    )
    return View("edges", 420, 520, decor, tuple(hits), captions)


def _binding() -> View:
    decor = (
        _rect(40, 40, 86, 440, ' class="bk-board bk-board-open" rx="6"')
        + _rect(294, 40, 86, 440, ' class="bk-board bk-board-open" rx="6"')
        + _rect(150, 40, 120, 440, ' class="bk-paper" rx="6"')
        + "".join(
            f'<path d="M154 {58 + i * 30} Q 210 {50 + i * 30} 266 {58 + i * 30}" class="bk-gathering"/>'
            for i in range(14)
        )
        + "".join(
            f'<line x1="210" y1="{62 + i * 30}" x2="210" y2="{72 + i * 30}" class="bk-thread"/>' for i in range(14)
        )
        + _rect(126, 40, 24, 440, ' class="bk-hinge" rx="4"')
        + _rect(270, 40, 24, 440, ' class="bk-hinge" rx="4"')
    )
    hits = (
        _bands("front_hinge", 124, 40, 28, 440, ("upper", "middle", "lower"), vertical=True)
        + _bands("text_block", 152, 40, 116, 440, ("head", "upper", "middle", "lower", "tail"), vertical=True)
        + _bands("back_hinge", 268, 40, 28, 440, ("upper", "middle", "lower"), vertical=True)
    )
    captions = ((83, 30, "plat avant"), (337, 30, "plat arrière"), (210, 504, "cahiers et couture"))
    return View("binding", 420, 520, decor, tuple(hits), captions)


def _corners() -> View:
    bx, by, w, h = 56, 60, 250, 420
    fx, fy = 96, 36
    decor = (
        _rect(bx, by, w, h, ' class="bk-board bk-board-back" rx="8"')
        + _page_block(fx + w - 8, fy + 8, 14, h - 14)
        + _rect(fx, fy, w, h, ' class="bk-board" rx="8"')
        + _rect(fx + 20, fy + 20, w - 40, h - 40, ' class="bk-sky" rx="6"')
        + _rect(fx + 4, fy + 4, w - 8, h - 8, ' class="bk-guide" rx="6"')
        + "".join(
            f'<path d="{d}" class="bk-guide"/>'
            for d in (
                f"M{fx + w - 40} {fy} v40 h40",
                f"M{fx + w - 40} {fy + h} v-40 h40",
                f"M{fx} {by + 40} h-40",
                f"M{fx} {by + h - 40} h-40",
            )
        )
    )
    hits = [
        _whole("front_border_top", _rect(fx + 40, fy, w - 80, 20, ' class="bz-hit"'), (fx + w / 2, fy + 10)),
        _whole(
            "front_border_fore", _rect(fx + w - 20, fy + 40, 20, h - 80, ' class="bz-hit"'), (fx + w - 10, fy + h / 2)
        ),
        _whole(
            "front_border_bottom", _rect(fx + 40, fy + h - 20, w - 80, 20, ' class="bz-hit"'), (fx + w / 2, fy + h - 10)
        ),
        _corner(
            "corner_front_top",
            f"{fx + w - 40},{fy} {fx + w},{fy} {fx + w},{fy + 40} {fx + w - 40},{fy + 40}",
            (fx + w - 20, fy + 20),
        ),
        _corner(
            "corner_front_bottom",
            f"{fx + w - 40},{fy + h} {fx + w},{fy + h} {fx + w},{fy + h - 40} {fx + w - 40},{fy + h - 40}",
            (fx + w - 20, fy + h - 20),
        ),
        _corner("corner_back_top", f"{bx},{by} {fx},{by} {fx},{by + 40} {bx},{by + 40}", (bx + 20, by + 20)),
        _corner(
            "corner_back_bottom",
            f"{bx},{by + h} {fx},{by + h} {fx},{by + h - 40} {bx},{by + h - 40}",
            (bx + 20, by + h - 20),
        ),
    ]
    captions = ((fx + w / 2, 506, "première de couverture, et derrière, la quatrième"),)
    return View("corners", 420, 520, decor, tuple(hits), captions)


def _annex() -> View:
    top, height = 30, 250
    decor = (
        _rect(20, top, 52, height, ' class="bk-jacket bk-jacket-flap" rx="3"')
        + _rect(72, top, 112, height, ' class="bk-jacket bk-jacket-dim"')
        + _rect(184, top, 22, height, ' class="bk-spine"')
        + _rect(206, top, 150, height, ' class="bk-jacket"')
        + _cover_art(206, top, 150, height)
        + _rect(356, top, 48, height, ' class="bk-jacket bk-jacket-flap" rx="3"')
        + '<path d="M40 322 h70 v52 h-70 z M40 340 h70 M75 322 v52" class="bk-annex"/>'
        + '<path d="M128 322 l26 8 l26 -8 l26 8 v52 l-26 -8 l-26 8 l-26 -8 z" class="bk-annex"/>'
        + _rect(226, 322, 46, 56, ' class="bk-annex" rx="3"')
        + '<circle cx="320" cy="350" r="28" class="bk-annex"/><circle cx="320" cy="350" r="7" class="bk-annex-hole"/>'
        + _rect(150, 420, 120, 80, ' class="bk-board" rx="6"')
        + _rect(150, 420, 16, 80, ' class="bk-spine" rx="4"')
    )
    hits = [
        *_bands("jacket_flap_back", 20, top, 52, height, ("upper", "middle", "lower"), vertical=True),
        *_grid("jacket_front", 206, top, 150, height),
        *_bands("jacket_flap_front", 356, top, 48, height, ("upper", "middle", "lower"), vertical=True),
        _whole("annex_items", _rect(30, 308, 330, 84, ' class="bz-hit" rx="8"'), (195, 350)),
        _whole("whole_book", _rect(140, 410, 140, 100, ' class="bz-hit" rx="8"'), (210, 460)),
    ]
    captions = (
        (46, 296, "rabat"),
        (128, 296, "dos de la jaquette"),
        (281, 296, "face avant"),
        (380, 296, "rabat"),
        (195, 404, "poster, carte, livret, disque"),
        (210, 525, "le livre entier"),
    )
    return View("annex", 420, 540, decor, tuple(hits), captions)


VIEWS: dict[str, View] = {
    view.code: view for view in (_front(), _back(), _spine(), _open(), _edges(), _binding(), _corners(), _annex())
}


def view_of_zone(zone: str) -> str:
    found = catalog.ZONES_BY_CODE.get(zone)
    return found.view if found else "front"


def hit_label(hit: Hit) -> str:
    zone = catalog.ZONES_BY_CODE[hit.zone]
    position = catalog.POSITIONS.get(hit.position, "")
    return f"{zone.label}, {position}" if position else str(zone.label)


def _anchor(view: View, mark: Mark) -> tuple[float, float] | None:
    candidates = [hit for hit in view.hits if hit.zone == mark.zone]
    if not candidates and mark.zone in catalog.GROUP_ANCHORS:
        # Un ensemble (« Dos complet »…) : son repère se pose sur sa partie principale.
        candidates = [hit for hit in view.hits if hit.zone == catalog.GROUP_ANCHORS[mark.zone]]
    if not candidates:
        return None
    exact = next((hit for hit in candidates if mark.position and hit.position == mark.position), None)
    if exact is not None:
        return exact.anchor
    xs = [hit.anchor[0] for hit in candidates]
    ys = [hit.anchor[1] for hit in candidates]
    return (sum(xs) / len(xs), sum(ys) / len(ys))


#: Ordre d'importance quand plusieurs anomalies partagent un repère : la plus parlante donne la forme.
MARK_PRIORITY = {"new": 4, "worsened": 3, "improved": 2, "existing": 1}
#: Une forme par évolution, jamais la couleur seule : cercle (déjà connue), losange (nouvelle), triangle (aggravée),
#: anneau (atténuée). La légende sous le dessin le dit.
MARK_SHAPES = ("existing", "new", "worsened", "improved")


def mark_shape(change: str, x: float, y: float, size: float = 13) -> str:
    if change == "new":
        r = size + 3
        return f'<path d="M{_f(x)} {_f(y - r)} L{_f(x + r)} {_f(y)} L{_f(x)} {_f(y + r)} L{_f(x - r)} {_f(y)} Z"/>'
    if change == "worsened":
        return (
            f'<path d="M{_f(x)} {_f(y - size - 4)} L{_f(x + size + 3)} {_f(y + size - 1)} '
            f'L{_f(x - size - 3)} {_f(y + size - 1)} Z"/>'
        )
    return f'<circle cx="{_f(x)}" cy="{_f(y)}" r="{_f(size)}"/>'


def _markers(view: View, marks: Iterable[Mark]) -> str:
    grouped: dict[tuple[float, float], list[Mark]] = {}
    for mark in marks:
        anchor = _anchor(view, mark)
        if anchor is not None:
            grouped.setdefault(anchor, []).append(mark)
    out = []
    for (x, y), items in grouped.items():
        top = max(items, key=lambda item: MARK_PRIORITY.get(item.change, 0))
        change = top.change if top.change in MARK_SHAPES else "existing"
        numbers = ", ".join(str(item.number) for item in items)
        label = numbers if len(items) < 3 else f"{items[0].number}+"
        shift = 3 if change == "worsened" else 4
        out.append(
            f'<g class="bm bm-{change} bm-{top.severity}" aria-hidden="true">{mark_shape(change, x, y)}'
            f'<text x="{_f(x)}" y="{_f(y + shift)}" text-anchor="middle">{escape(label)}</text>'
            f"<title>{escape(numbers)}</title></g>"
        )
    return "".join(out)


def legend_svg(change: str) -> Markup:
    """Le repère d'une évolution, en petit, pour la légende sous le dessin."""
    return Markup(  # noqa: S704 : formes produites ici, sans texte variable
        f'<svg class="bm-legend" viewBox="0 0 36 36" width="22" height="22" aria-hidden="true">'
        f'<g class="bm bm-{change}">{mark_shape(change, 18, 18, 11)}</g></svg>'
    )


def book_svg(view_code: str, marks: Sequence[Mark] = (), *, interactive: bool = True, title: str = "") -> Markup:
    """Une vue du livre. `marks` : les anomalies à repérer. Non interactive : un simple dessin (historique, retour)."""
    view = VIEWS.get(view_code, VIEWS["front"])
    label = title or str(catalog.VIEWS[view.code])
    counts: dict[tuple[str, str], int] = {}
    zone_counts: dict[str, int] = {}
    for mark in marks:
        counts[(mark.zone, mark.position or "")] = counts.get((mark.zone, mark.position or ""), 0) + 1
        zone_counts[mark.zone] = zone_counts.get(mark.zone, 0) + 1
    hits = []
    for hit in view.hits:
        if not interactive:
            continue
        here = counts.get((hit.zone, hit.position), 0)
        suffix = f" : {here} anomalie" + ("s" if here > 1 else "") if here else ""
        hits.append(
            f'<g class="bz" role="button" tabindex="0" data-zone="{hit.zone}" data-position="{hit.position}" '
            f'aria-label="{escape(hit_label(hit) + suffix)}">{hit.shape}</g>'
        )
    captions = "".join(
        f'<text x="{_f(x)}" y="{_f(y)}" class="bk-caption" text-anchor="middle">{escape(text)}</text>'
        for x, y, text in view.captions
    )
    role = 'role="group"' if interactive else 'role="img"'
    return Markup(  # noqa: S704 : tout texte variable est échappé ; les formes sont produites ici
        f'<svg class="book-svg book-{view.code}" viewBox="0 0 {view.width} {view.height}" {role} '
        f'aria-label="{escape(label)}" xmlns="http://www.w3.org/2000/svg">'
        f'<g class="bk-decor" aria-hidden="true">{view.decor}{captions}</g>'
        f"{''.join(hits)}{_markers(view, marks)}</svg>"
    )


def views_with_marks(marks: Sequence[Mark]) -> list[tuple[str, str, int]]:
    """Les vues, avec le nombre d'anomalies qu'elles montrent : pour les onglets."""
    out = []
    for code, label in catalog.VIEWS.items():
        zones = {hit.zone for hit in VIEWS[code].hits}
        out.append(
            (code, str(label), sum(1 for mark in marks if catalog.GROUP_ANCHORS.get(mark.zone, mark.zone) in zones))
        )
    return out
