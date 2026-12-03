# SPDX-License-Identifier: EUPL-1.2
"""« Tous les exemplaires » (lot L11-C) : une ligne par **exemplaire physique**, jamais par notice.

Deux exemplaires d'un même livre sont deux entrées. L'état tient dans l'adresse (recherche, familles de filtres, tri,
page, colonnes masquées) : une sélection se partage, se rejoue, s'enregistre, et on la retrouve en revenant d'une
fiche.

Lecture en trois temps, quel que soit le nombre d'exemplaires :

1. **SQL** : les familles de la notice et ce qui se lit sur la ligne de l'exemplaire (code, emplacement, statut,
   ancien champ « État », exemplaires multiples) ;
2. **faits dérivés**, lus une fois pour tous les exemplaires retenus : circulation (prêts en cours), état physique
   (lot L10-E) et carnet (lot L11-E), ces deux derniers seulement avec le droit ``condition.view`` ;
3. tri, statistiques (sur toute la sélection, pas la seule page), pagination ; seule la page affichée lit ses auteurs.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from math import ceil
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.orm import Session

from biblyo.core.i18n import _
from biblyo.modules.catalogue import facets, search
from biblyo.modules.catalogue.facets import CopyFacts, Selection
from biblyo.modules.catalogue.models import (
    Agent,
    Copy,
    DocumentType,
    Edition,
    MediaFile,
    Series,
    Work,
    WorkContributor,
    WorkSeries,
)
from biblyo.modules.catalogue.rules import COPY_STATUS_BADGES, COPY_STATUSES, code_of, cover_color, format_volume
from biblyo.modules.holdings.models import Location
from biblyo.modules.holdings.rules import CopyState, copy_state

PATH = "/catalogue/exemplaires"
PAGE_SIZE = 48
MAX_QUERY = 200
VIEWS = ("grid", "list")
ORDERS = ("asc", "desc")
SORTS: dict[str, str] = {
    "titre": _("Titre"),
    "serie": _("Série et tome"),
    "code": _("Code-barres"),
    "inventaire": _("Numéro d’inventaire"),
    "emplacement": _("Emplacement"),
    "dispo": _("Disponibilité"),
    "etat": _("État physique"),
    "carnet": _("Complétude du carnet"),
    "fiche": _("Complétude de la notice"),
    "controle": _("Dernier contrôle"),
    "ajout": _("Ajout au fonds"),
}
#: Tris qui lisent le carnet d'état : réservés au droit de le voir.
PRIVATE_SORTS = frozenset({"etat", "carnet", "controle"})
#: Colonnes facultatives du tableau : elles se masquent, sans retirer l'information de la fiche.
COLUMNS: dict[str, str] = {
    "couverture": _("Couverture"),
    "serie": _("Série / tome"),
    "inventaire": _("Inventaire"),
    "emplacement": _("Emplacement"),
    "etat": _("État physique"),
    "carnet": _("Carnet d’état"),
    "carnet_pct": _("Complétude du carnet"),
    "fiche": _("Complétude de la notice"),
    "controle": _("Dernier contrôle"),
}
PRIVATE_COLUMNS = frozenset({"etat", "carnet", "carnet_pct", "controle"})
_AVAILABILITY_ORDER = {"available": 0, "on_loan": 1, "overdue": 2, "unavailable": 3, "gone": 4}


def _int(value: str) -> int | None:
    return int(value) if value.isdigit() and len(value) < 10 else None


@dataclass(frozen=True)
class CopyQuery:
    """Ce que montre la page. Une valeur inconnue ou mal formée est ignorée : une adresse ne provoque pas d'erreur."""

    q: str = ""
    view: str = "grid"
    tri: str = "titre"
    ordre: str = "asc"
    page: int = 1
    oeuvre: int | None = None  # les exemplaires d'une notice : l'accès rapide depuis une carte du catalogue
    masquer: tuple[str, ...] = ()
    selection: Selection = field(default_factory=Selection)

    @classmethod
    def from_params(cls, params: Any, *, private: bool) -> CopyQuery:
        def read(name: str) -> str:
            return str(params.get(name) or "").strip()[:MAX_QUERY]

        def getlist(key: str) -> list[Any]:
            return list(params.getlist(key)) if hasattr(params, "getlist") else []

        tri = read("tri")
        allowed_sorts = SORTS if private else {key: label for key, label in SORTS.items() if key not in PRIVATE_SORTS}
        hidden = tuple(dict.fromkeys(str(value) for value in getlist("masquer") if str(value) in COLUMNS))
        page = _int(read("page"))
        return cls(
            q=read("q"),
            view=read("view") if read("view") in VIEWS else "grid",
            tri=tri if tri in allowed_sorts else "titre",
            ordre=read("ordre") if read("ordre") in ORDERS else "asc",
            page=max(page, 1) if page else 1,
            oeuvre=_int(read("oeuvre")),
            masquer=hidden,
            selection=facets.parse(params, page="copies", private=private),
        )

    @property
    def has_filters(self) -> bool:
        return bool(self.q or self.oeuvre or self.selection)

    def pairs(self, **changes: Any) -> list[tuple[str, str]]:
        """Les paramètres de l'adresse, sans les valeurs par défaut ni la page 1."""
        current = replace(self, **changes)
        out: list[tuple[str, str]] = []
        if current.q:
            out.append(("q", current.q))
        if current.oeuvre:
            out.append(("oeuvre", str(current.oeuvre)))
        out += current.selection.pairs()
        if current.view != "grid":
            out.append(("view", current.view))
        if current.tri != "titre":
            out.append(("tri", current.tri))
        if current.ordre != "asc":
            out.append(("ordre", current.ordre))
        out += [("masquer", column) for column in current.masquer]
        if current.page > 1:
            out.append(("page", str(current.page)))
        return out

    def query_string(self, **changes: Any) -> str:
        return urlencode(self.pairs(**{"page": 1, **changes}))

    def url(self, **changes: Any) -> str:
        query = urlencode(self.pairs(**changes))
        return f"{PATH}?{query}" if query else PATH

    def with_selection(self, selection: Selection) -> str:
        return self.url(selection=selection, page=1)

    def sort_url(self, key: str) -> str:
        """Le même tri inverse l'ordre ; un autre tri repart dans l'ordre croissant."""
        order = ("desc" if self.ordre == "asc" else "asc") if key == self.tri else "asc"
        return self.url(tri=key, ordre=order, page=1)

    def column_url(self, column: str) -> str:
        hidden = tuple(item for item in self.masquer if item != column)
        if column not in self.masquer:
            hidden = (*self.masquer, column)
        return self.url(masquer=hidden)

    def shows(self, column: str) -> bool:
        return column not in self.masquer

    def without_text(self) -> str:
        return self.url(q="", page=1)

    def without_work(self) -> str:
        return self.url(oeuvre=None, page=1)

    def reset(self) -> str:
        """Tous les filtres retirés ; l'affichage (grille ou tableau, colonnes) reste."""
        return self.url(q="", oeuvre=None, selection=Selection(), page=1, tri="titre", ordre="asc")

    def saved(self) -> dict[str, Any]:
        """Ce qui s'enregistre : la page, et ses paramètres (sauf la page de résultats)."""
        return {"_page": "exemplaires", "pairs": [list(pair) for pair in self.pairs(page=1)]}


@dataclass(frozen=True)
class CopyRow:
    """Un exemplaire, tel que la grille et le tableau le montrent."""

    id: int
    work_id: int
    edition_id: int
    title: str
    type_label: str
    authors: str
    series_title: str
    volume: str
    barcode: str | None
    inventory: str
    call_number: str | None
    location_id: int | None
    location_path: str | None
    position: int | None
    status: str
    state: CopyState
    cover: str  # empreinte de la couverture de **son** édition, ou vide
    completeness: int
    completeness_missing: int
    created_at: str
    health: Any = None  # condition.care.CopyHealth, avec le droit de voir le carnet
    carnet: Any = None  # condition.carnet.Carnet, avec le droit de voir le carnet

    @property
    def code(self) -> str:
        return code_of(self.barcode, self.inventory)

    @property
    def status_label(self) -> str:
        return str(COPY_STATUSES.get(self.status, self.status))

    @property
    def status_badge(self) -> str:
        return COPY_STATUS_BADGES.get(self.status, "neutral")

    @property
    def color(self) -> int:
        return cover_color(self.series_title or self.title)

    @property
    def thumbnail(self) -> str:
        return f"/medias/{self.cover}-m.webp" if self.cover else ""

    @property
    def preview(self) -> str:
        return f"/medias/{self.cover}-v.webp" if self.cover else ""

    @property
    def place(self) -> str:
        if not self.location_path:
            return ""
        return f"{self.location_path} · {self.position}" if self.position else self.location_path


@dataclass(frozen=True)
class CopyStats:
    """Les chiffres de la sélection entière (et non de la seule page)."""

    total: int  # exemplaires retenus
    whole: bool  # aucun filtre : les chiffres portent sur tout le fonds
    fonds: int  # exemplaires du fonds (ni perdus ni retirés), pour situer la sélection
    carnet: Any = None  # condition.carnet.CarnetSummary, avec le droit de voir le carnet
    needs_care: int = 0  # exemplaires qui demandent une action d'entretien (L10-E)


@dataclass(frozen=True)
class CopyListing:
    rows: list[CopyRow]
    total: int
    page: int
    pages: int
    stats: CopyStats

    @property
    def window(self) -> list[int | None]:
        from biblyo.modules.catalogue.listing import page_window

        return page_window(self.page, self.pages)


def _sort_key(sort: str, row: Any, facts: Mapping[int, CopyFacts]) -> tuple[Any, ...]:
    item = facts[row.id]
    title = (row.title_sort or "", row.volume_number or 0, row.id)
    if sort == "serie":
        return (row.series_sort is None, row.series_sort or "", row.volume_number or 0, *title)
    if sort == "code":
        return (row.barcode is None, row.barcode or "", row.id)
    if sort == "inventaire":
        number = row.inventory_number or ""
        return (0, int(number), "", row.id) if number.isdigit() else (1, 0, number, row.id)
    if sort == "emplacement":
        return (row.path is None, row.path or "", row.shelf_position or 0, row.id)
    if sort == "dispo":
        return (_AVAILABILITY_ORDER.get(item.state.state, 9), *title)
    if sort == "etat":
        from biblyo.modules.condition.care import PRIORITY

        state = item.health.state if item.health else "good"
        return (PRIORITY.index(state), *title)
    if sort == "carnet":
        from biblyo.modules.condition.carnet import PRIORITY as CARNET_PRIORITY

        carnet = item.carnet
        return (carnet.percent, CARNET_PRIORITY.index(carnet.status), *title) if carnet else title
    if sort == "fiche":
        return (row.completeness, *title)
    if sort == "controle":
        observed = item.carnet.observed_at if item.carnet else ""
        return (observed, *title)
    if sort == "ajout":
        return (row.created_at, row.id)
    return title


def _base(selection: Selection, query: CopyQuery, page: str = "copies") -> Any:
    primary_series = and_(WorkSeries.work_id == Work.id, WorkSeries.is_primary.is_(True))
    statement = (
        select(
            Copy.id,
            Copy.edition_id,
            Edition.work_id,
            Work.title,
            Work.title_sort,
            DocumentType.label.label("type_label"),
            Copy.barcode,
            Copy.inventory_number,
            Copy.call_number,
            Copy.location_id,
            Location.path,
            Copy.shelf_position,
            Copy.status,
            Copy.is_loanable,
            Copy.created_at,
            Work.completeness,
            Work.completeness_missing,
            MediaFile.sha256.label("cover"),
            Series.title.label("series_title"),
            Series.title_sort.label("series_sort"),
            WorkSeries.volume_number,
            WorkSeries.volume_label,
        )
        .join(Edition, Edition.id == Copy.edition_id)
        .join(Work, Work.id == Edition.work_id)
        .join(DocumentType, DocumentType.id == Work.document_type_id)
        .outerjoin(Location, Location.id == Copy.location_id)
        .outerjoin(MediaFile, MediaFile.id == Edition.cover_media_id)
        .outerjoin(WorkSeries, primary_series)
        .outerjoin(Series, Series.id == WorkSeries.series_id)
    )
    conditions = [*facets.work_conditions(selection), *facets.copy_conditions(selection, page=page)]
    if query.oeuvre:
        conditions.append(Edition.work_id == query.oeuvre)
    if query.q:
        conditions.append(_text_condition(query.q))
    return statement.where(*conditions)


def _text_condition(value: str) -> Any:
    """La recherche du catalogue (titre, auteur, ISBN, série…), **ou** le code, l'inventaire ou la cote."""
    code = value.strip().upper().replace(" ", "")
    on_copy = or_(
        func.upper(func.coalesce(Copy.barcode, "")).contains(code, autoescape=True),
        func.upper(Copy.inventory_number) == code,
        func.upper(func.coalesce(Copy.call_number, "")).contains(value.strip().upper(), autoescape=True),
    )
    match = search.build_match(value)
    if match is None:
        return on_copy
    in_text = Work.id.in_(
        select(text("rowid"))
        .select_from(text("works_search"))
        .where(text("works_search MATCH :copies_match").bindparams(copies_match=match))
    )
    return or_(in_text, on_copy)


def derived_facts(session: Session, rows: Sequence[Any], *, private: bool, today: date) -> dict[int, CopyFacts]:
    """Circulation, état physique et carnet de ces exemplaires, en quelques requêtes."""
    from biblyo.modules.holdings.repository import on_loan

    ids = [row.id for row in rows]
    loans: dict[int, Any] = {}
    for start in range(0, len(ids), 500):
        loans.update(on_loan(session, ids[start : start + 500]))
    healths: dict[int, Any] = {}
    carnets: dict[int, Any] = {}
    if private and ids:
        from biblyo.modules.condition import care, carnet

        for start in range(0, len(ids), 500):
            healths.update(care.healths(session, ids[start : start + 500]))
        carnets = carnet.carnets(session, ids, today=today)
    out: dict[int, CopyFacts] = {}
    for row in rows:
        loan = loans.get(row.id)
        state = copy_state(
            row.status, row.is_loanable, loan.due_on if loan else None, today, COPY_STATUSES.get(row.status)
        )
        out[row.id] = CopyFacts(state, loan is not None, healths.get(row.id), carnets.get(row.id))
    return out


def _authors(session: Session, work_ids: Sequence[int]) -> dict[int, str]:
    names: dict[int, list[str]] = defaultdict(list)
    for work_id, name in session.execute(
        select(WorkContributor.work_id, Agent.display_name)
        .join(Agent, Agent.id == WorkContributor.agent_id)
        .where(WorkContributor.work_id.in_(list(work_ids)))
        .order_by(WorkContributor.position)
    ):
        if name not in names[work_id]:
            names[work_id].append(name)
    return {work_id: ", ".join(found) for work_id, found in names.items()}


def fonds_count(session: Session) -> int:
    from biblyo.modules.catalogue.rules import ACTIVE_COPY_EXCLUDED

    return (
        session.scalar(
            select(func.count())
            .select_from(Copy)
            .join(Edition, Edition.id == Copy.edition_id)
            .join(Work, Work.id == Edition.work_id)
            .where(Copy.status.not_in(tuple(ACTIVE_COPY_EXCLUDED)), Work.status == "active")
        )
        or 0
    )


def matching(
    session: Session,
    selection: Selection,
    *,
    private: bool,
    today: date,
    query: CopyQuery | None = None,
    page: str = "copies",
) -> tuple[list[Any], dict[int, CopyFacts]]:
    """Les exemplaires qui satisfont **toutes** les familles, chacun pour lui-même, et leurs faits dérivés. Sur la page
    des notices (`page="works"`), l'état des notices (actives, archivées) reste celui de leurs propres filtres."""
    current = query or CopyQuery(selection=selection)
    rows = list(session.execute(_base(selection, current, page)).all())
    facts = derived_facts(session, rows, private=private, today=today)
    kept = [row for row in rows if facets.copy_matches(selection, facts[row.id])]
    return kept, facts


def all_ids(session: Session, query: CopyQuery, *, private: bool, today: date | None = None) -> list[tuple[int, int]]:
    """Tous les exemplaires du filtre, dans l'ordre de la page, sur toutes ses pages : (exemplaire, notice). Mêmes
    critères et mêmes droits que la page, recalculés ici (sélection « tous les résultats »)."""
    from biblyo.modules.holdings.availability import today as local_today

    day = today or local_today()
    kept, facts = matching(session, query.selection, private=private, today=day, query=query)
    kept.sort(key=lambda row: _sort_key(query.tri, row, facts), reverse=query.ordre == "desc")
    return [(row.id, row.work_id) for row in kept]


def run(
    session: Session, query: CopyQuery, *, private: bool, today: date | None = None, page_size: int = PAGE_SIZE
) -> CopyListing:
    from biblyo.modules.holdings.availability import today as local_today

    day = today or local_today()
    kept, facts = matching(session, query.selection, private=private, today=day, query=query)
    kept.sort(key=lambda row: _sort_key(query.tri, row, facts), reverse=query.ordre == "desc")
    total = len(kept)
    pages = max(1, ceil(total / page_size))
    page = min(query.page, pages)
    shown = kept[(page - 1) * page_size : page * page_size]
    authors = _authors(session, list(dict.fromkeys(row.work_id for row in shown)))
    rows = [
        CopyRow(
            id=row.id,
            work_id=row.work_id,
            edition_id=row.edition_id,
            title=row.title,
            type_label=row.type_label,
            authors=authors.get(row.work_id, ""),
            series_title=row.series_title or "",
            volume=format_volume(row.volume_number, row.volume_label) if row.series_title else "",
            barcode=row.barcode,
            inventory=row.inventory_number,
            call_number=row.call_number,
            location_id=row.location_id,
            location_path=row.path,
            position=row.shelf_position,
            status=row.status,
            state=facts[row.id].state,
            cover=row.cover or "",
            completeness=row.completeness,
            completeness_missing=row.completeness_missing,
            created_at=row.created_at,
            health=facts[row.id].health,
            carnet=facts[row.id].carnet,
        )
        for row in shown
    ]
    stats = _stats(session, kept, facts, private=private, whole=not query.has_filters)
    return CopyListing(rows, total, page, pages, stats)


def _stats(
    session: Session, kept: Sequence[Any], facts: Mapping[int, CopyFacts], *, private: bool, whole: bool
) -> CopyStats:
    if not private:
        return CopyStats(len(kept), whole, fonds_count(session))
    from biblyo.modules.condition import carnet
    from biblyo.modules.condition.care import NEEDS_ACTION

    summary = carnet.summarize(facts[row.id].carnet for row in kept if facts[row.id].carnet is not None)
    needs = sum(
        1 for row in kept if facts[row.id].health is not None and NEEDS_ACTION.intersection(facts[row.id].health.flags)
    )
    return CopyStats(len(kept), whole, fonds_count(session), summary, needs)


def works_matching(session: Session, selection: Selection, *, private: bool, today: date | None = None) -> list[int]:
    """Pour le catalogue des notices : les œuvres dont **un même exemplaire** satisfait toutes les familles
    d'exemplaire (« disponible ET à nettoyer » : le même livre, jamais deux livres différents de la même œuvre)."""
    from biblyo.modules.holdings.availability import today as local_today

    copy_only = Selection(tuple((key, found) for key, found in selection.values if facets.BY_KEY[key].level == "copy"))
    kept, _facts = matching(session, copy_only, private=private, today=today or local_today(), page="works")
    return list(dict.fromkeys(row.work_id for row in kept))
