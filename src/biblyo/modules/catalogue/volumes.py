# SPDX-License-Identifier: EUPL-1.2
"""Ordre des tomes d'une série et navigation de tome en tome (complément L11-N).

Ordre bibliographique, le même que la frise et le détail de la série : les numéros croissants (1, 2, 2,5, 3…), avec
les tomes manquants confirmés et les numéros à vérifier **à leur place** (visibles, jamais comme des notices) ; puis
les tomes sans numéro mais avec un libellé (hors-série, intégrale, numéro spécial), par libellé ; puis ceux sans rien,
par titre. À libellé égal, par titre puis par notice : un ordre stable, jamais arbitraire.

Plusieurs notices au même numéro forment **un seul arrêt** : la navigation propose alors un choix explicite, elle ne
passe jamais silencieusement de l'une à l'autre.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from biblyo.core.i18n import _
from biblyo.core.text import normalize
from biblyo.modules.catalogue.models import Edition, Series, SeriesExpectedVolume, Work, WorkSeries
from biblyo.modules.catalogue.rules import series_strip
from biblyo.modules.catalogue.series_view import covers_of


@dataclass(frozen=True)
class Entry:
    """Une notice dans l'ordre de la série."""

    work_id: int
    title: str
    label: str
    cover: str  # empreinte de la couverture (édition principale d'abord), ou vide
    completeness: int
    to_complete: bool
    editions: int = 1

    @property
    def thumbnail(self) -> str:
        return f"/medias/{self.cover}-m.webp" if self.cover else ""

    @property
    def preview(self) -> str:
        return f"/medias/{self.cover}-v.webp" if self.cover else ""

    @property
    def caption(self) -> str:
        """« Tome 5 : Le titre » : ce que lit un lecteur d'écran, ce qu'affiche l'aperçu."""
        if self.label:
            return _("Tome {label} : {title}").format(label=self.label, title=self.title)
        return self.title


@dataclass(frozen=True)
class Stop:
    """Un arrêt de l'ordre : un tome présent (une ou plusieurs notices), manquant confirmé, ou à vérifier."""

    number: float | None
    label: str
    state: str  # present, missing, unverified
    entries: tuple[Entry, ...] = ()
    note: str | None = None

    @property
    def is_present(self) -> bool:
        return self.state == "present"

    @property
    def is_choice(self) -> bool:
        return len(self.entries) > 1

    @property
    def anchor(self) -> str:
        """L'ancre du tome dans la page de la série : on y revient exactement au tome consulté."""
        return f"tome-{self.label}" if self.label else (f"notice-{self.entries[0].work_id}" if self.entries else "")

    @property
    def text(self) -> str:
        if self.state == "missing":
            return _("t. {label} manquant").format(label=self.label)
        if self.state == "unverified":
            return _("t. {label} à vérifier").format(label=self.label)
        return _("Tome {label}").format(label=self.label) if self.label else _("Sans numéro")


@dataclass(frozen=True)
class SeriesOrder:
    series_id: int
    title: str
    stops: tuple[Stop, ...]

    @property
    def present(self) -> tuple[Stop, ...]:
        return tuple(stop for stop in self.stops if stop.is_present)

    def index_of(self, work_id: int) -> int | None:
        for index, stop in enumerate(self.stops):
            if any(entry.work_id == work_id for entry in stop.entries):
                return index
        return None

    @property
    def entries(self) -> tuple[Entry, ...]:
        return tuple(entry for stop in self.stops for entry in stop.entries)

    @property
    def to_complete(self) -> int:
        return sum(1 for entry in self.entries if entry.to_complete)


def series_order(session: Session, series_id: int) -> SeriesOrder | None:
    """Les tomes d'une série, dans l'ordre bibliographique. Les notices archivées n'y sont pas."""
    series = session.get(Series, series_id)
    if series is None:
        return None
    rows = session.execute(
        select(
            Work.id,
            Work.title,
            Work.title_sort,
            WorkSeries.volume_number,
            WorkSeries.volume_label,
            Work.completeness,
            Work.completeness_missing,
            Work.completeness_review,
        )
        .join(Work, Work.id == WorkSeries.work_id)
        .where(WorkSeries.series_id == series_id, Work.status == "active")
        .order_by(Work.title_sort, Work.id)
    ).all()
    work_ids = [row[0] for row in rows]
    covers = covers_of(session, work_ids)
    editions: dict[int, int] = defaultdict(int)
    if work_ids:
        for (work_id,) in session.execute(
            select(Edition.work_id).where(Edition.work_id.in_(work_ids), Edition.status == "active")
        ):
            editions[work_id] += 1
    confirmed = dict(
        session.execute(
            select(SeriesExpectedVolume.volume_number, SeriesExpectedVolume.source_note).where(
                SeriesExpectedVolume.series_id == series_id
            )
        ).all()
    )
    numbered: dict[float, list[Entry]] = defaultdict(list)
    labelled: dict[str, list[Entry]] = defaultdict(list)
    loose: list[Entry] = []
    for work_id, title, _sort, number, label, percent, missing, review in rows:
        text = label or (_number(number) if number is not None else "")
        entry = Entry(
            work_id=work_id,
            title=title,
            label=text,
            cover=(covers.get(work_id) or ("",))[0],
            completeness=percent,
            to_complete=percent < 100 or missing > 0 or review > 0,
            editions=editions.get(work_id, 0),
        )
        if number is not None:
            numbered[number].append(entry)
        elif label:
            labelled[label].append(entry)
        else:
            loose.append(entry)
    stops: list[Stop] = []
    for state in series_strip(set(numbered), set(confirmed)):
        if state.state == "present":
            stops.append(Stop(state.number, numbered[state.number][0].label, "present", tuple(numbered[state.number])))
        else:
            stops.append(Stop(state.number, state.label, state.state, note=confirmed.get(state.number)))
    for label in sorted(labelled, key=lambda item: (normalize(item), item)):
        stops.append(Stop(None, label, "present", tuple(labelled[label])))
    stops += [Stop(None, "", "present", (entry,)) for entry in loose]
    return SeriesOrder(series.id, series.title, tuple(stops))


def _number(number: float) -> str:
    from biblyo.modules.catalogue.rules import format_number

    return format_number(number)


# --- Navigation d'une notice ------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Step:
    """Un arrêt voisin, et les tomes manquants ou à vérifier qu'on saute pour y aller (affichés, jamais ouverts)."""

    stop: Stop
    gaps: tuple[Stop, ...] = ()

    @property
    def entries(self) -> tuple[Entry, ...]:
        return self.stop.entries

    @property
    def is_choice(self) -> bool:
        return self.stop.is_choice

    @property
    def first(self) -> Entry:
        return self.stop.entries[0]


@dataclass(frozen=True)
class VolumeNav:
    """Barre « Tome précédent · Série · Tome suivant » d'une notice, dans une série choisie."""

    series_id: int
    series_title: str
    stop: Stop
    entry: Entry
    index: int  # rang parmi les tomes présents, à partir de 1
    total: int  # tomes présents (plusieurs notices au même numéro comptent pour un)
    previous: Step | None
    next: Step | None
    others: tuple[tuple[int, str], ...] = ()  # autres séries de la notice : (série, titre), pour changer de contexte
    is_primary: bool = True

    @property
    def siblings(self) -> tuple[Entry, ...]:
        """Les autres notices au même numéro : proposées, jamais ouvertes d'elles-mêmes."""
        return tuple(entry for entry in self.stop.entries if entry.work_id != self.entry.work_id)

    @property
    def percent(self) -> int:
        return round(100 * self.index / self.total) if self.total else 0

    @property
    def position_text(self) -> str:
        return _("{index} sur {total}").format(index=self.index, total=self.total)

    @property
    def anchor(self) -> str:
        """L'ancre de cette notice dans la page de la série (la même règle que son détail)."""
        if self.stop.label and self.stop.entries[0].work_id == self.entry.work_id:
            return f"tome-{self.stop.label}"
        return f"notice-{self.entry.work_id}"

    @property
    def is_first(self) -> bool:
        return self.previous is None

    @property
    def is_last(self) -> bool:
        return self.next is None


def _step(order: SeriesOrder, start: int, direction: int, wanted: set[int] | None = None) -> Step | None:
    """Le prochain arrêt présent dans une direction (`wanted` : seulement les arrêts ayant une de ces notices)."""
    gaps: list[Stop] = []
    index = start + direction
    while 0 <= index < len(order.stops):
        stop = order.stops[index]
        if stop.is_present and (wanted is None or any(entry.work_id in wanted for entry in stop.entries)):
            if wanted is not None:
                stop = Stop(stop.number, stop.label, stop.state, tuple(e for e in stop.entries if e.work_id in wanted))
            return Step(stop, tuple(gaps if direction > 0 else reversed(gaps)))
        if not stop.is_present:
            gaps.append(stop)
        index += direction
    return None


def series_of(session: Session, work_id: int) -> list[tuple[int, str, bool]]:
    """Les séries d'une notice : (série, titre, principale), la principale d'abord."""
    rows = session.execute(
        select(Series.id, Series.title, WorkSeries.is_primary)
        .join(WorkSeries, WorkSeries.series_id == Series.id)
        .where(WorkSeries.work_id == work_id)
        .order_by(WorkSeries.is_primary.desc(), Series.title_sort)
    ).all()
    return [(series_id, title, bool(primary)) for series_id, title, primary in rows]


def navigation(
    session: Session, work_id: int, series_id: int | None = None, *, only_incomplete: bool = False
) -> VolumeNav | None:
    """La navigation d'une notice dans sa série principale, ou dans la série demandée si la notice en fait partie.
    `only_incomplete` : les voisins sont les tomes à compléter (mode « Compléter une série »)."""
    linked = series_of(session, work_id)
    if not linked:
        return None
    chosen = next((item for item in linked if item[0] == series_id), linked[0])
    order = series_order(session, chosen[0])
    if order is None:
        return None
    index = order.index_of(work_id)
    if index is None:  # notice archivée : elle n'est pas dans l'ordre
        return None
    stop = order.stops[index]
    entry = next(entry for entry in stop.entries if entry.work_id == work_id)
    present = order.present
    rank = next(i for i, item in enumerate(present, start=1) if item is stop)
    wanted = {entry.work_id for entry in order.entries if entry.to_complete} if only_incomplete else None
    return VolumeNav(
        series_id=order.series_id,
        series_title=order.title,
        stop=stop,
        entry=entry,
        index=rank,
        total=len(present),
        previous=_step(order, index, -1, wanted),
        next=_step(order, index, 1, wanted),
        others=tuple((item[0], item[1]) for item in linked if item[0] != chosen[0]),
        is_primary=chosen[2],
    )


def first_to_complete(session: Session, series_id: int, start: int | None = None) -> int | None:
    """La première notice à compléter de la série, à partir d'une notice choisie (comprise) si on en donne une."""
    order = series_order(session, series_id)
    if order is None:
        return None
    entries = order.entries
    begin = next((i for i, entry in enumerate(entries) if entry.work_id == start), 0) if start else 0
    for entry in entries[begin:]:
        if entry.to_complete:
            return entry.work_id
    return None
