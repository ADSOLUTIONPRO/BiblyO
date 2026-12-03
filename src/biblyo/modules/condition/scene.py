# SPDX-License-Identifier: EUPL-1.2
"""Le livre en 3D du carnet d'état (lot L11-O) : la carte du livre, ses faces, les parties qu'on y choisit, les repères
des anomalies, et la comparaison prêt / retour.

Rien n'est dessiné ici : le gabarit pose des éléments HTML en 3D (CSS `preserve-3d`), la feuille de style les place et
`carnet3d.js` les fait tourner. Ce module dit **quelle zone** porte chaque partie du livre et **où** poser le repère
d'une anomalie (une face et une position, en classes : la politique de sécurité interdit les styles en ligne).

Une zone sans partie en 3D (jaquette, éléments joints, garde arrière…) se choisit dans les onglets « Zones » (les vues
2D) et « Liste » ; ses anomalies y sont repérées, et la vue 3D le dit. Rien n'est inventé : les repères viennent des
anomalies enregistrées, la comparaison des constats validés.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from markupsafe import Markup, escape
from sqlalchemy import select
from sqlalchemy.orm import Session

from biblyo.core.i18n import _
from biblyo.modules.catalogue.models import (
    Agent,
    Copy,
    DocumentType,
    Edition,
    EditionIdentifier,
    MediaFile,
    Publisher,
    Series,
    Work,
    WorkContributor,
    WorkSeries,
)
from biblyo.modules.catalogue.rules import code_of, cover_color

from . import catalog, service
from .illustration import MARK_PRIORITY, MARK_SHAPES, mark_shape
from .models import ConditionReport, DefectType
from .views import FindingView, ReportView, report_views

COMICS = frozenset({"bd", "manga", "comics"})


# --- La carte du livre ------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class BookCard:
    copy_id: int
    work_id: int
    title: str
    authors: str
    publisher: str
    year: int | None
    isbn: str
    barcode: str
    series: str
    volume: str
    cover: str  # empreinte de la couverture déjà rangée, ou rien
    shape: str  # proportions du livre en 3D : « bd », « livre », « revue »

    @property
    def cover_url(self) -> str:
        return f"/medias/{self.cover}-v.webp" if self.cover else ""

    @property
    def thumbnail(self) -> str:
        return f"/medias/{self.cover}-m.webp" if self.cover else ""

    @property
    def color(self) -> int:
        return cover_color(self.series or self.title)


def _volume(number: float | None) -> str:
    if number is None:
        return ""
    return str(int(number)) if float(number).is_integer() else f"{number:g}"


def book_card(session: Session, copy_id: int) -> BookCard | None:
    """Le livre tel que le carnet le présente : titre, auteurs, éditeur, année, ISBN, code, couverture de **son**
    édition (sinon celle de l'édition principale de l'œuvre), toutes déjà rangées ; aucune image extérieure."""
    row = session.execute(
        select(Copy, Edition, Work, DocumentType.code, DocumentType.profile, Publisher.name)
        .join(Edition, Edition.id == Copy.edition_id)
        .join(Work, Work.id == Edition.work_id)
        .join(DocumentType, DocumentType.id == Work.document_type_id)
        .outerjoin(Publisher, Publisher.id == Edition.publisher_id)
        .where(Copy.id == copy_id)
    ).first()
    if row is None:
        return None
    copy, edition, work, type_code, profile, publisher = row
    authors = list(
        session.scalars(
            select(Agent.display_name)
            .join(WorkContributor, WorkContributor.agent_id == Agent.id)
            .where(WorkContributor.work_id == work.id)
            .order_by(WorkContributor.position)
            .limit(4)
        )
    )
    authors = list(dict.fromkeys(authors))
    isbn = session.scalar(
        select(EditionIdentifier.value)
        .where(EditionIdentifier.edition_id == edition.id, EditionIdentifier.scheme.in_(("isbn13", "isbn10")))
        .order_by(EditionIdentifier.scheme.desc())
        .limit(1)
    )
    cover = None
    if edition.cover_media_id is not None:
        cover = session.scalar(select(MediaFile.sha256).where(MediaFile.id == edition.cover_media_id))
    if cover is None:
        cover = session.scalar(
            select(MediaFile.sha256)
            .join(Edition, Edition.cover_media_id == MediaFile.id)
            .where(Edition.work_id == work.id, Edition.status == "active")
            .order_by(Edition.is_primary.desc(), Edition.id)
            .limit(1)
        )
    series = session.execute(
        select(Series.title, WorkSeries.volume_number)
        .join(WorkSeries, WorkSeries.series_id == Series.id)
        .where(WorkSeries.work_id == work.id)
        .order_by(WorkSeries.is_primary.desc(), WorkSeries.series_id)
        .limit(1)
    ).first()
    shape = "revue" if profile == "periodical" else "bd" if type_code in COMICS else "livre"
    return BookCard(
        copy.id,
        work.id,
        work.title,
        " · ".join(authors[:3]) + (" …" if len(authors) > 3 else ""),
        publisher or "",
        edition.publication_year,
        isbn or "",
        code_of(copy.barcode, copy.inventory_number),
        series[0] if series else "",
        _volume(series[1]) if series else "",
        cover or "",
        shape,
    )


# --- Les parties du livre en 3D ---------------------------------------------------------------------------------------
#: Les faces du modèle : première et quatrième, dos, les trois tranches, l'intérieur de la première (contre-plat) et
#: la première page, visibles quand on ouvre le livre.
FACES = ("front", "inside", "page", "back", "spine", "fore", "top", "bottom")


@dataclass(frozen=True)
class Part:
    """Une partie cliquable du livre en 3D : sa zone (code stable de `catalog.ZONES`), sa face et sa forme."""

    zone: str
    face: str
    shape: str  # « full », « corner-tr », « corner-br », « corner-tl », « corner-bl », « band-t », « band-b »,
    #             « strip-l », « strip-r »

    @property
    def label(self) -> str:
        return str(catalog.ZONES_BY_CODE[self.zone].label)


PARTS: tuple[Part, ...] = (
    Part("front_cover", "front", "full"),
    Part("front_corner_top", "front", "corner-tr"),
    Part("front_corner_bottom", "front", "corner-br"),
    Part("front_hinge", "front", "strip-l"),
    Part("front_endpaper", "inside", "full"),
    Part("page_right", "page", "full"),
    Part("gutter", "page", "strip-l"),
    Part("back_cover", "back", "full"),
    Part("back_corner_top", "back", "corner-tl"),
    Part("back_corner_bottom", "back", "corner-bl"),
    Part("back_hinge", "back", "strip-r"),
    Part("spine", "spine", "full"),
    Part("spine_head", "spine", "band-t"),
    Part("spine_tail", "spine", "band-b"),
    Part("fore_edge", "fore", "full"),
    Part("top_edge", "top", "full"),
    Part("bottom_edge", "bottom", "full"),
)
PART_ZONES = frozenset(part.zone for part in PARTS)

#: Où poser le repère d'une anomalie : (face, x %, y %) de la zone, puis l'écart propre à sa position précise.
_PLACES: dict[str, tuple[str, int, int]] = {
    "front_cover": ("front", 50, 50),
    "front_corner_top": ("front", 90, 10),
    "front_corner_bottom": ("front", 90, 90),
    "front_hinge": ("front", 10, 50),
    "front_border_top": ("front", 50, 10),
    "front_border_fore": ("front", 90, 50),
    "front_border_bottom": ("front", 50, 90),
    "corner_front_top": ("front", 90, 10),
    "corner_front_bottom": ("front", 90, 90),
    "front_endpaper": ("inside", 50, 50),
    "page_right": ("page", 55, 50),
    "page_left": ("page", 30, 50),
    "gutter": ("page", 10, 50),
    "back_cover": ("back", 50, 50),
    "back_corner_top": ("back", 10, 10),
    "back_corner_bottom": ("back", 10, 90),
    "corner_back_top": ("back", 10, 10),
    "corner_back_bottom": ("back", 10, 90),
    "back_hinge": ("back", 90, 50),
    "spine": ("spine", 50, 50),
    "spine_head": ("spine", 50, 5),
    "spine_tail": ("spine", 50, 95),
    "fore_edge": ("fore", 50, 50),
    "top_edge": ("top", 50, 50),
    "bottom_edge": ("bottom", 50, 50),
    # Les ensembles : sur leur partie principale, un peu à l'écart de ses propres repères.
    "whole_book": ("front", 15, 15),
    "cover_all": ("front", 50, 30),
    "spine_all": ("spine", 50, 35),
    "binding_all": ("spine", 50, 65),
    "edges_all": ("fore", 50, 30),
    "pages_all": ("fore", 50, 70),
}
_GRID = {
    "top_left": (-28, -32), "top": (0, -32), "top_right": (28, -32), "left": (-28, 0), "center": (0, 0),
    "right": (28, 0), "bottom_left": (-28, 32), "bottom": (0, 32), "bottom_right": (28, 32),
}  # fmt: skip
_VERTICAL = {"head": -42, "upper": -25, "middle": 0, "lower": 25, "tail": 42}
#: Tranches de tête et de queue : « côté première » ou « côté quatrième », selon le sens de la face.
_ALONG = {"top": {"front": 25, "middle": 0, "back": -25}, "bottom": {"front": -25, "middle": 0, "back": 25}}


def _snap(value: float) -> int:
    """Au pas de 5 % : les classes de placement vont de x5 à x95 (et y5 à y95)."""
    return max(5, min(95, round(value / 5.0) * 5))


def place_of(zone: str, position: str | None) -> tuple[str, int, int] | None:
    found = _PLACES.get(zone)
    if found is None:
        return None
    face, x, y = found
    if position in _GRID and zone not in ("front_corner_top", "front_corner_bottom"):
        dx, dy = _GRID[position]
        x, y = x + dx, y + dy
    elif position in _VERTICAL:
        y = y + _VERTICAL[position]
    elif position in ("front", "middle", "back") and face in _ALONG:
        y = y + _ALONG[face][position]
    return face, _snap(x), _snap(y)


@dataclass(frozen=True)
class Pin:
    """Un repère sur le livre en 3D : une ou plusieurs anomalies au même endroit. La forme dit l'évolution (losange :
    nouvelle, triangle : aggravée, cercle : déjà connue, anneau : atténuée), jamais la couleur seule."""

    face: str
    x: int
    y: int
    change: str
    severity: str
    label: str
    title: str
    numbers: tuple[int, ...]

    @property
    def svg(self) -> Markup:
        shift = 3 if self.change == "worsened" else 4
        return Markup(  # noqa: S704 : formes produites ici ; le seul texte variable est échappé
            f'<svg viewBox="0 0 36 36" width="30" height="30" aria-hidden="true" focusable="false">'
            f'<g class="bm bm-{self.change} bm-{self.severity}">{mark_shape(self.change, 18, 18, 12)}'
            f'<text x="18" y="{18 + shift}" text-anchor="middle">{escape(self.label)}</text></g></svg>'
        )


def pins_of(findings: Iterable[FindingView]) -> tuple[dict[str, tuple[Pin, ...]], tuple[FindingView, ...]]:
    """Les repères par face, et les anomalies sans place sur le modèle 3D (montrées en 2D et dans la liste)."""
    grouped: dict[tuple[str, int, int], list[FindingView]] = {}
    off: list[FindingView] = []
    for item in findings:
        if item.closed:
            continue
        where = place_of(item.zone, item.position)
        if where is None:
            off.append(item)
            continue
        grouped.setdefault(where, []).append(item)
    faces: dict[str, list[Pin]] = {}
    for (face, x, y), items in grouped.items():
        top = max(items, key=lambda item: MARK_PRIORITY.get(item.change, 0))
        change = top.change if top.change in MARK_SHAPES else "existing"
        severity = max(items, key=lambda item: catalog.SEVERITY_RANK.get(item.severity, 0)).severity
        numbers = tuple(item.number for item in items)
        label = ", ".join(str(n) for n in numbers) if len(numbers) < 3 else f"{numbers[0]}+"
        title = " ; ".join(f"{item.number}. {item.defect_label} — {item.where}" for item in items)
        faces.setdefault(face, []).append(Pin(face, x, y, change, severity, label, title, numbers))
    return {face: tuple(pins) for face, pins in faces.items()}, tuple(off)


@dataclass(frozen=True)
class Scene:
    """Ce que le gabarit du livre en 3D affiche : la carte, les repères par face, ce qui n'a pas de place en 3D."""

    card: BookCard
    pins: dict[str, tuple[Pin, ...]]
    off_model: tuple[FindingView, ...]
    findings: tuple[FindingView, ...]
    interactive: bool
    prefix: str
    spine_missing: bool  # « Dos absent » : le dos se montre manquant, le corps d'ouvrage à nu

    def face_pins(self, face: str) -> tuple[Pin, ...]:
        return self.pins.get(face, ())

    @property
    def parts(self) -> tuple[Part, ...]:
        return PARTS

    def parts_of(self, face: str) -> tuple[Part, ...]:
        return tuple(part for part in PARTS if part.face == face)

    @property
    def summary(self) -> str:
        """Le nom accessible du livre en 3D : ce qu'il montre, en une phrase."""
        count = len(self.findings)
        if not count:
            return _("Livre en 3D, sans anomalie repérée.")
        return _("Livre en 3D : {n} anomalie(s) repérée(s), détaillées dans la liste.").format(n=count)


def scene_of(card: BookCard, findings: Sequence[FindingView], *, interactive: bool, prefix: str) -> Scene:
    active = tuple(item for item in findings if not item.closed)
    pins, off = pins_of(active)
    missing = any(
        item.defect_code == "spine.missing" and item.zone in ("spine", "spine_all", "whole_book") for item in active
    )
    return Scene(card, pins, off, active, interactive, prefix, missing)


# --- Ce qu'on choisit dans la déclaration -----------------------------------------------------------------------------
@dataclass(frozen=True)
class ZoneChoice:
    code: str
    label: str
    families: str  # familles d'anomalies, séparées par des espaces (pour le filtrage dans la page)
    members: str  # pour un ensemble : ses parties, séparées par des espaces
    in_3d: bool


def _choice(code: str) -> ZoneChoice:
    zone = catalog.ZONES_BY_CODE[code]
    return ZoneChoice(
        code, str(zone.label), " ".join(zone.families), " ".join(catalog.GROUPS.get(code, ())), code in PART_ZONES
    )


def zone_groups() -> list[tuple[str, list[ZoneChoice]]]:
    """La liste des parties, comme dans la vue « Liste » : les ensembles d'abord, puis chaque vue du livre."""
    groups = [(str(_("Ensembles")), [_choice(code) for code in catalog.GROUP_ORDER])]
    for view, label in catalog.VIEWS.items():
        codes = [zone.code for zone in catalog.ZONES if zone.view == view and zone.code not in catalog.GROUPS]
        groups.append((str(label), [_choice(code) for code in codes]))
    return groups


@dataclass(frozen=True)
class DefectChoice:
    code: str
    label: str
    family: str
    family_label: str
    pages: bool  # porte des numéros de page
    proposed: bool = False  # remarque en attente de validation (utilisable, comme dans l'éditeur du lot L9)


def defect_choices(types: Sequence[DefectType]) -> tuple[list[DefectChoice], list[tuple[str, list[DefectChoice]]]]:
    """Les plus fréquentes d'abord (celles du référentiel qui sont actives), les autres par famille."""
    choices = {
        item.code: DefectChoice(
            item.code,
            item.label,
            item.family,
            str(catalog.FAMILIES.get(item.family, "")),
            item.family in catalog.PAGE_FAMILIES,
            item.status == "proposed",
        )
        for item in types
        if item.status in ("active", "proposed")
    }
    frequent = [choices[code] for code in catalog.FREQUENT if code in choices]
    shown = {item.code for item in frequent}
    others: dict[str, list[DefectChoice]] = {}
    for item in choices.values():
        if item.code not in shown:
            others.setdefault(item.family, []).append(item)
    grouped = [(str(catalog.FAMILIES[family]), others[family]) for family in catalog.FAMILIES if family in others]
    return frequent, grouped


# --- Comparaison prêt / retour ----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class LoanStates:
    """Le dernier prêt de l'exemplaire dont l'état a été constaté : au départ, au retour. Rien n'est supposé : sans
    constat, la case le dit."""

    loan_id: int
    departure: ReportView | None
    back: ReportView | None
    reader: str

    @property
    def news(self) -> int:
        if self.back is None:
            return 0
        return sum(1 for item in self.back.findings if item.change in ("new", "worsened"))

    @property
    def back_label(self) -> str:
        if self.back is None:
            return _("Pas encore rendu, ou rendu sans constat")
        if self.back.unchanged:
            return _("Aucun changement")
        if self.back.initial_undocumented and self.news:
            return _("{n} anomalie(s) constatée(s), sans état de départ connu").format(n=self.news)
        if self.news:
            return _("{n} anomalie(s) nouvelle(s) ou aggravée(s)").format(n=self.news)
        return self.back.overall_label

    @property
    def updated_at(self) -> str:
        latest = self.back or self.departure
        return latest.observed_at if latest else ""


def loan_states(session: Session, copy_id: int, *, readers: bool) -> LoanStates | None:
    loan_id = session.scalar(
        select(ConditionReport.loan_id)
        .where(
            ConditionReport.copy_id == copy_id,
            ConditionReport.status == "validated",
            ConditionReport.kind.in_(("departure", "return")),
            ConditionReport.loan_id.is_not(None),
        )
        .order_by(ConditionReport.observed_at.desc(), ConditionReport.id.desc())
        .limit(1)
    )
    if loan_id is None:
        return None
    departure = service.departure_of(session, loan_id)
    back = service.return_of(session, loan_id)
    found = {
        view.id: view
        for view in report_views(session, [item for item in (departure, back) if item is not None], readers=readers)
    }
    first = found.get(departure.id) if departure else None
    second = found.get(back.id) if back else None
    latest = second or first
    reader = latest.reader if latest else ""
    return LoanStates(int(loan_id), first, second, reader)
