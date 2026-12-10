# SPDX-License-Identifier: EUPL-1.2
"""Tableau de bord d'un livre (lots L12-D et L12-E) : l'aperçu de la fiche, lu d'un coup d'œil.

Rien n'y est calculé qui ne le soit déjà ailleurs : la circulation des exemplaires (règle commune), leur état physique
et leur carnet (seulement avec le droit de voir le carnet), la complétude de la notice (inchangée : une image absente ne
la pénalise jamais), les mouvements tirés des journaux existants (rangements, statuts, prêts, constats, entretien).
Aucune donnée n'est inventée : une information absente cache sa carte, elle n'est jamais remplacée par une valeur
fictive. Le code-barres dessiné encode exactement le code de l'exemplaire (`EX-000041`), jamais un ISBN.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from markupsafe import Markup
from sqlalchemy.orm import Session

from biblyo.core import illustrations
from biblyo.core.i18n import _
from biblyo.modules.catalogue import copies as copy_facts
from biblyo.modules.catalogue import series_view
from biblyo.modules.catalogue.repository import CopyView, EditionView, NoticeView

#: Au-delà, les exemplaires passent en tableau paginé ; jusque-là, une carte chacun (E2).
CARDS_UP_TO = 3
COPIES_PER_PAGE = 12
MAX_MOVEMENTS = 6
SUMMARY_SHORT = 420


@dataclass(frozen=True)
class InfoCard:
    """Une information clé sous l'en-tête : pictogramme, libellé, valeur, et sa modification directe."""

    key: str
    label: str
    picto: str
    value: str
    hue: str = ""
    mono: bool = False
    note: str = ""  # « hérité de la série », « date approximative »
    field: str = ""  # champ de saisie directe (`/champ`) ; vide : modification par `edit_href`
    kind: str = "text"  # text, year, publisher, audience
    edit_href: str = ""
    href: str = ""  # la valeur mène quelque part (le catalogue filtré)
    link_href: str = ""  # lien de plus, sous la valeur (« Voir ses livres »)
    link_label: str = ""


@dataclass(frozen=True)
class CopyCard:
    """Un exemplaire physique sur le tableau de bord : codes, place, circulation, état, carnet."""

    copy: CopyView
    edition_label: str
    health: Any = None  # condition.care.CopyHealth, avec le droit de voir le carnet
    carnet: Any = None  # condition.carnet.Carnet, avec le droit de voir le carnet
    barcode: Markup | None = None  # Code 128 du code de l'exemplaire ; rien si ce code n'est pas imprimable

    @property
    def state(self) -> Any:
        return self.copy.state

    @property
    def status_picto(self) -> str:
        if self.copy.state.is_out:
            return "emprunte"
        return illustrations.COPY_STATUSES.get(self.copy.status, "exemplaire")


@dataclass(frozen=True)
class Movement:
    """Un fait daté : rangement, statut, prêt, retour, constat, entretien, entrée au fonds.

    `count` : le même fait, le même jour, pour plusieurs exemplaires (« Entrée au fonds · 14 exemplaires »)."""

    at: str
    picto: str
    text: str
    copy_id: int | None = None
    code: str = ""
    count: int = 1
    order: int = 0  # à la même seconde : l'ordre réel des faits (entrée au fonds, rangement, constat, prêt, retour)
    who: str = ""  # l'emprunteur, seulement quand le module des prêts l'accorde à ce compte (circulation.history)

    @property
    def day(self) -> str:
        return f"{self.at[8:10]}/{self.at[5:7]}/{self.at[:4]}" if len(self.at) >= 10 else ""

    @property
    def label(self) -> str:
        if self.count == 1:
            return self.text
        return str(_("{text} · {n} exemplaires").format(text=self.text, n=self.count))


@dataclass(frozen=True)
class SeriesBlock:
    """La série du livre : couverture réelle du premier tome possédé, tomes possédés et connus, place de ce tome."""

    id: int
    title: str
    status_label: str
    owned: int  # numéros présents dans le fonds
    known: int  # numéros connus : possédés, manquants confirmés, à vérifier
    missing: int
    unverified: int
    first_cover: str  # vignette du premier tome possédé qui a une couverture ; vide sinon
    first_label: str
    tiles: tuple[series_view.CoverTile, ...]
    color: int
    summary: str = ""
    is_periodical: bool = False

    @property
    def href(self) -> str:
        return f"/catalogue/series/{self.id}"


@dataclass(frozen=True)
class Board:
    """Tout ce que l'aperçu affiche, prêt pour le gabarit."""

    infos: tuple[InfoCard, ...]
    copies: tuple[CopyCard, ...]
    copies_total: int
    layout: str  # single, cards, table
    page: int
    pages: int
    movements: tuple[Movement, ...]
    series: SeriesBlock | None
    universe: illustrations.Universe | None
    classes: tuple[tuple[str, bool], ...]  # (libellé, hérité de la série) : catégories puis genres
    summary_short: str
    private: bool  # le carnet et l'état physique sont visibles
    resume_scene: str = ""  # lot L12-I : l'illustration d'ambiance du Résumé (par univers), ou rien
    resume_label: str = ""
    resume_key: str = ""  # lot L12-J : la clé d'univers, pour son illustration peinte quand le pack en a une

    @property
    def summary_is_long(self) -> bool:
        return bool(self.summary_short) and self.summary_short.endswith("…")


def short_text(text: str | None, limit: int = SUMMARY_SHORT) -> str:
    """Le début d'un texte, jamais coupé en plein mot, terminé par « … » s'il est raccourci."""
    clean = " ".join((text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[:limit].rsplit(" ", 1)[0].rstrip(",;:.") + "…"


def edition_label(edition: EditionView) -> str:
    parts = [edition.publisher.label if edition.publisher else str(_("Éditeur non renseigné"))]
    if edition.year:
        parts.append(str(edition.year))
    if edition.statement:
        parts.append(edition.statement)
    return ", ".join(parts)


# --- Cartes d'information (C2) ---------------------------------------------------------------------------------------
def info_cards(notice: NoticeView, edition: EditionView, *, panel: Any = None, date_view: Any = None) -> list[InfoCard]:
    """Année ou date, ISBN, ISSN, public, éditeur : seulement ce qui est renseigné et pertinent."""
    base = f"/catalogue/notices/{notice.id}"
    suffix = f"&edition={edition.id}" if edition.id != notice.primary.id else ""
    cards: list[InfoCard] = []
    if date_view is not None and date_view.display and date_view.display != str(edition.year or ""):
        note = str(_("date approximative")) if date_view.is_uncertain or date_view.qualifier else ""
        cards.append(
            InfoCard(
                "date", str(_("Publication")), "date-publication", date_view.display, "sky", note=note,
                edit_href=f"{base}?onglet=notice{suffix}#sec-dates",
            )
        )  # fmt: skip
    elif edition.year:
        cards.append(InfoCard("annee", str(_("Année")), "annee", str(edition.year), "sky", field="annee", kind="year"))
    families = {item.family: item for item in panel.families} if panel is not None else {}
    for family, label in (("isbn", _("ISBN")), ("issn", _("ISSN"))):
        found = families.get(family)
        if found is not None and found.values:
            cards.append(
                InfoCard(
                    family, str(label), family, found.values[0].value, "slate", mono=True,
                    note=str(_("+ {n} autre(s)").format(n=len(found.values) - 1)) if len(found.values) > 1 else "",
                    edit_href=f"{base}?onglet=notice{suffix}#sec-identifiants-{edition.id}",
                )
            )  # fmt: skip
    if notice.audience_label:
        note = ""
        if notice.audience_inherited:
            note = str(_("hérité de la série"))
        elif notice.audience_exception:
            note = str(_("propre à ce tome"))
        cards.append(
            InfoCard(
                "public", str(_("Public")), illustrations.AUDIENCES.get(notice.audience or "", "public"),
                notice.audience_label, "green", note=note, kind="audience",
                field="" if notice.series and notice.series.audience else "public",
            )
        )  # fmt: skip
    # Lot L12-I : la classification n'a plus de carte ici ; le bloc à badges illustrés la montre en entier.
    if edition.publisher:
        cards.append(
            InfoCard(
                "editeur", str(_("Éditeur")), "editeur", edition.publisher.label, "ochre", field="editeur",
                kind="publisher", link_href=f"/catalogue/editeurs/{edition.publisher.id}",
                link_label=str(_("Voir ses livres")),
            )
        )  # fmt: skip
    return cards


# --- Exemplaires (E1, E2) --------------------------------------------------------------------------------------------
def _barcode(code: str | None) -> Markup | None:
    if not code:
        return None
    from biblyo.core.barcodes import BarcodeError
    from biblyo.modules.labels.render import barcode_svg

    try:
        return barcode_svg(code)
    except BarcodeError:  # un ancien code saisi à la main hors du jeu imprimable : montré sans dessin
        return None


def copy_cards(
    session: Session, notice: NoticeView, *, private: bool, today: date, page: int = 1
) -> tuple[list[CopyCard], int, int]:
    """Les exemplaires de la page demandée, et le nombre de pages. L'état et le carnet ne sont lus qu'avec le droit."""
    rows = list(notice.copies)
    pages = max(1, -(-len(rows) // COPIES_PER_PAGE)) if len(rows) > CARDS_UP_TO else 1
    page = min(max(page, 1), pages)
    shown = rows[(page - 1) * COPIES_PER_PAGE : page * COPIES_PER_PAGE] if pages > 1 else rows
    facts = copy_facts.derived_facts(session, shown, private=private, today=today)
    labels = {edition.id: edition_label(edition) for edition in notice.editions}
    cards = [
        CopyCard(
            copy,
            labels.get(copy.edition_id, ""),
            facts[copy.id].health if private else None,
            facts[copy.id].carnet if private else None,
            _barcode(copy.barcode),
        )
        for copy in shown
    ]
    return cards, page, pages


def layout_for(count: int) -> str:
    """Un exemplaire : la carte complète ; deux ou trois : des cartes ; davantage : un tableau paginé."""
    if count <= 1:
        return "single"
    return "cards" if count <= CARDS_UP_TO else "table"


# --- Derniers mouvements (F4) ----------------------------------------------------------------------------------------
#: À la même seconde (horodatages à la seconde), l'ordre dans lequel les faits se produisent.
_AUDIT, _CARE, _OUT, _BACK = 10, 1_000_000, 2_000_000, 3_000_000
_MOVE_PICTOS = {
    "copy.shelve": "rangement",
    "copy.shelve_scan": "rangement",
    "copy.shelve_undo": "deplacement",
    "copy.unshelve": "deplacement",
    "copy.status": "historique",
}


def movements(
    session: Session,
    notice: NoticeView,
    *,
    loans: Any = None,
    private: bool = False,
    limit: int = MAX_MOVEMENTS,
    grouped: bool = True,
) -> list[Movement]:
    """Les derniers faits connus des exemplaires du livre, les plus récents d'abord.

    `loans` : ce que le module des prêts accorde à ce compte (`book_loans`), ou rien ; les constats et l'entretien ne
    figurent qu'avec le droit de voir le carnet. Jamais d'emprunteur : seulement les dates."""
    from biblyo.modules.holdings.repository import recent_events

    wide = limit * 8  # de quoi regrouper les faits répétés et garder `limit` lignes
    codes = {copy.id: copy.barcode or "" for copy in notice.copies}
    found = [
        Movement(copy.created_at, "exemplaire", str(_("Entrée au fonds")), copy.id, codes[copy.id])
        for copy in notice.copies
        if copy.created_at
    ]
    events = recent_events(session, list(codes), wide)  # du plus récent au plus ancien
    found += [
        Movement(event.at, _MOVE_PICTOS.get(event.action, "historique"), event.text, event.copy_id,
                 codes.get(event.copy_id, ""), order=_AUDIT + len(events) - index)
        for index, event in enumerate(events)
    ]  # fmt: skip
    if loans is not None:
        for row in (*loans.current, *loans.finished):
            if row.cancelled_at or not row.loaned_at:
                continue  # un prêt annulé n'a pas eu lieu
            # Le module des prêts ne donne l'emprunteur qu'avec le droit de voir l'historique et si sa fiche est visible
            who = row.borrower.name if getattr(row, "borrower", None) is not None else ""
            found.append(
                Movement(row.loaned_at, "pret", str(_("Sorti en prêt")), row.copy_id, row.barcode, order=_OUT, who=who)
            )
            if row.returned_at:
                found.append(
                    Movement(row.returned_at, "retour", str(_("Rendu")), row.copy_id, row.barcode, order=_BACK, who=who)
                )
    if private:
        from biblyo.modules.condition.care import recent_facts

        for fact in recent_facts(session, list(codes), wide):
            picto = "carnet-etat" if fact.kind == "report" else illustrations.CARE_ACTIONS.get(fact.code, "carnet-etat")
            found.append(Movement(fact.at, picto, fact.text, fact.copy_id, codes.get(fact.copy_id, ""), order=_CARE))
    found.sort(key=lambda item: (item.at, item.order), reverse=True)
    return (_grouped(found) if grouped else found)[:limit]


def _grouped(items: list[Movement]) -> list[Movement]:
    """Les faits identiques et successifs d'un même jour, réunis en une ligne qui dit combien d'exemplaires."""
    out: list[Movement] = []
    for item in items:
        last = out[-1] if out else None
        if last is not None and (last.picto, last.text, last.at[:10], last.who) == (
            item.picto,
            item.text,
            item.at[:10],
            item.who,
        ):
            out[-1] = Movement(last.at, last.picto, last.text, None, "", last.count + 1, last.order, last.who)
        else:
            out.append(item)
    return out


# --- Série (C6) ------------------------------------------------------------------------------------------------------
def series_block(session: Session, notice: NoticeView) -> SeriesBlock | None:
    if notice.series is None:
        return None
    card = series_view.card(session, notice.series.series_id)
    if card is None:
        return None
    first = next((tile for tile in card.tiles if tile.state == "present" and tile.cover), None)
    counts = card.counts
    return SeriesBlock(
        id=card.id,
        title=card.title,
        status_label=card.status_label,
        owned=counts.present,
        known=counts.present + counts.missing + counts.unverified,
        missing=counts.missing,
        unverified=counts.unverified,
        first_cover=first.thumbnail if first else "",
        first_label=first.label if first else "",
        tiles=card.tiles,
        color=card.color,
        summary=short_text(card.summary),
        is_periodical=notice.profile == "periodical",
    )


#: Lot L12-I : faute d'univers reconnu, l'ambiance du Résumé suit le type de document ; sinon pas d'illustration.
_RESUME_BY_TYPE = {
    "bd": "rire", "manga": "rire", "comics": "rire", "album": "enfance", "documentaire": "savoirs", "revue": "savoirs",
    "magazine": "savoirs", "journal": "savoirs", "livre_ancien": "histoire", "partition": "scene",
}  # fmt: skip


def resume_universe(classes: tuple[tuple[str, bool], ...], type_code: str, audience: str | None) -> Any:
    """L'univers dont l'illustration accompagne le Résumé : celui de la classification, sinon celui du type de
    document, sinon l'enfance pour un public d'enfants ; rien d'autre n'est deviné."""
    found = illustrations.universe_for([label for label, _inherited in classes])
    if found is not None:
        return found
    key = _RESUME_BY_TYPE.get(type_code) or ("enfance" if audience == "children" else "")
    return next((item for item in illustrations.UNIVERSES if item.key == key), None)


def classes_of(notice: NoticeView) -> tuple[tuple[str, bool], ...]:
    """Catégories puis genres, chacun avec son origine : propre au livre, ou hérité de sa série."""
    inherited = notice.inherited_tags
    return tuple(
        [(label, ("category", label) in inherited) for label in notice.categories]
        + [(label, ("genre", label) in inherited) for label in notice.genres]
    )


def build(
    session: Session,
    notice: NoticeView,
    edition: EditionView,
    *,
    private: bool,
    today: date,
    page: int = 1,
    loans: Any = None,
    panel: Any = None,
    date_view: Any = None,
    type_code: str = "",
) -> Board:
    cards, page, pages = copy_cards(session, notice, private=private, today=today, page=page)
    classes = classes_of(notice)
    ambiance = resume_universe(classes, type_code, notice.audience)
    return Board(
        infos=tuple(info_cards(notice, edition, panel=panel, date_view=date_view)),
        copies=tuple(cards),
        copies_total=len(notice.copies),
        layout=layout_for(len(notice.copies)),
        page=page,
        pages=pages,
        movements=tuple(movements(session, notice, loans=loans, private=private)),
        series=series_block(session, notice),
        universe=illustrations.universe_for([label for label, _inherited in classes]),
        classes=classes,
        summary_short=short_text(notice.summary),
        private=private,
        resume_scene=f"resume-{ambiance.key}" if ambiance else "",
        resume_label=str(ambiance.label) if ambiance else "",
        resume_key=ambiance.key if ambiance else "",
    )


def principal_date(chronology: Any, edition_id: int) -> Any:
    """La date de publication principale de cette édition (celle que reprend l'année), ou rien."""
    for group in getattr(chronology, "groups", ()):
        if group.kind != "publication":
            continue
        for item in group.dates:
            if item.scope == "edition" and item.owner_id == edition_id and item.is_legacy_mirror:
                return item
    return None
