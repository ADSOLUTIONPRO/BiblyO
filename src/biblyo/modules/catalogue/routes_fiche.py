# SPDX-License-Identifier: EUPL-1.2
"""Fiche compacte d'une notice, navigation de tome en tome et parcours « Compléter » (complément L11-N) ; commandes
du public hérité d'une série (L11-J1) ; saisie directe d'un champ depuis la fiche de consultation (L11-N4).

Toutes les écritures passent par `fiche.save`, c'est-à-dire par les fonctions des formulaires classiques. Une erreur
de validation ou une modification concurrente laisse sur le même tome, saisie conservée ; « Enregistrer et suivant »
ne change de tome qu'après un enregistrement réussi."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Annotated, Any
from urllib.parse import urlencode

from fastapi import HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from starlette.datastructures import FormData, QueryParams

from biblyo.core import flash
from biblyo.core.back import safe_return
from biblyo.core.errors import BusinessError, FormErrors
from biblyo.core.i18n import _
from biblyo.core.security.sessions import AuthContext
from biblyo.modules.catalogue import fiche, forms, heritage, runs, volumes
from biblyo.modules.catalogue import repository as repo
from biblyo.modules.catalogue.models import DocumentType, Work
from biblyo.modules.catalogue.routes import CanEdit, Form, _choices, _go, _go_with_flash, _render, router
from biblyo.modules.catalogue.series_view import covers_of
from biblyo.modules.catalogue.service import ConflictError

MODES = ("", "completer")


# --- Contexte de navigation -------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Context:
    """Où l'on navigue : une série (la principale par défaut) ou un parcours ; en mode « Compléter » ou non ; la
    rubrique ouverte. Tout passe par l'adresse : rien n'est gardé côté serveur hors du parcours lui-même."""

    series_id: int | None = None
    run_id: str = ""
    mode: str = ""
    zone: str = "essentiel"
    edition_id: int | None = None

    @classmethod
    def read(cls, params: QueryParams | FormData) -> Context:
        def text(name: str) -> str:
            value = params.get(name, "")
            return value.strip()[:64] if isinstance(value, str) else ""

        series = text("serie")
        edition = text("edition")
        zone = text("zone")
        mode = text("mode")
        return cls(
            series_id=int(series) if series.isdigit() and len(series) < 10 else None,
            run_id=text("parcours") if text("parcours").replace("-", "").isalnum() else "",
            mode=mode if mode in MODES else "",
            zone=zone if zone in fiche.ZONE_CODES else "essentiel",
            edition_id=int(edition) if edition.isdigit() and len(edition) < 10 else None,
        )

    def pairs(self, *, with_edition: bool = False) -> list[tuple[str, str]]:
        found: list[tuple[str, str]] = []
        if self.run_id:
            found.append(("parcours", self.run_id))
        elif self.series_id:
            found.append(("serie", str(self.series_id)))
        if self.mode:
            found.append(("mode", self.mode))
        if self.zone != "essentiel":
            found.append(("zone", self.zone))
        if with_edition and self.edition_id:
            found.append(("edition", str(self.edition_id)))
        return found

    def fiche_url(self, work_id: int, **changes: Any) -> str:
        context = replace(self, **changes)
        query = urlencode(context.pairs(with_edition=bool(changes.get("edition_id"))))
        return f"/catalogue/notices/{work_id}/modifier" + (f"?{query}" if query else "")

    def notice_url(self, work_id: int) -> str:
        pairs = [("parcours", self.run_id)] if self.run_id else []
        if self.series_id and not self.run_id:
            pairs.append(("serie", str(self.series_id)))
        return f"/catalogue/notices/{work_id}" + (f"?{urlencode(pairs)}" if pairs else "")


@dataclass(frozen=True)
class NavLink:
    work_id: int
    title: str
    label: str
    thumbnail: str
    preview: str
    href: str
    to_complete: bool = False
    percent: int = 0

    @property
    def caption(self) -> str:
        return _("{label} : {title}").format(label=self.label, title=self.title) if self.label else self.title


@dataclass(frozen=True)
class Chip:
    label: str
    href: str
    state: str  # complete, incomplete, missing, unverified
    current: bool
    title: str


@dataclass(frozen=True)
class NavBar:
    """La barre « précédent · série ou parcours · suivant », pour la fiche, la saisie et l'assistant."""

    kind: str  # serie, parcours
    title: str
    home_href: str
    home_label: str
    current_label: str
    position_text: str
    percent: int
    previous: tuple[NavLink, ...]  # vide : début ; plusieurs : choix explicite
    next: tuple[NavLink, ...]
    gaps_before: tuple[str, ...] = ()
    gaps_after: tuple[str, ...] = ()
    siblings: tuple[NavLink, ...] = ()
    contexts: tuple[tuple[str, str, bool], ...] = ()  # (adresse, série, choisie)
    chips: tuple[Chip, ...] = ()
    done: int = 0  # mode « Compléter » : fiches complètes
    total: int = 0
    mode: str = ""
    end_href: str = ""
    end_label: str = ""

    @property
    def is_first(self) -> bool:
        return not self.previous

    @property
    def is_last(self) -> bool:
        return not self.next


def _links(session: Any, work_ids: list[int], href: Any, labels: dict[int, str] | None = None) -> list[NavLink]:
    if not work_ids:
        return []
    rows = {
        work_id: (title, percent, missing, review)
        for work_id, title, percent, missing, review in session.execute(
            select(Work.id, Work.title, Work.completeness, Work.completeness_missing, Work.completeness_review).where(
                Work.id.in_(work_ids)
            )
        )
    }
    covers = covers_of(session, work_ids)
    found = []
    for work_id in work_ids:
        if work_id not in rows:
            continue
        title, percent, missing, review = rows[work_id]
        sha = (covers.get(work_id) or ("",))[0]
        found.append(
            NavLink(
                work_id,
                title,
                (labels or {}).get(work_id, ""),
                f"/medias/{sha}-m.webp" if sha else "",
                f"/medias/{sha}-v.webp" if sha else "",
                href(work_id),
                percent < 100 or missing > 0 or review > 0,
                percent,
            )
        )
    return found


def _entry_link(entry: volumes.Entry, href: Any) -> NavLink:
    label = _("Tome {label}").format(label=entry.label) if entry.label else _("Sans numéro")
    return NavLink(
        entry.work_id,
        entry.title,
        label,
        entry.thumbnail,
        entry.preview,
        href(entry.work_id),
        entry.to_complete,
        entry.completeness,
    )


def build_nav(
    session: Any, work_id: int, context: Context, user_id: int | None, *, target: str = "notice"
) -> NavBar | None:
    """La barre de navigation d'une notice : dans son parcours s'il y en a un, sinon dans sa série."""

    def href(other: int) -> str:
        if target == "fiche":
            return context.fiche_url(other)
        if target == "assistant":
            pairs = context.pairs()
            return f"/catalogue/notices/{other}/assistant" + (f"?{urlencode(pairs)}" if pairs else "")
        return context.notice_url(other)

    if context.run_id:
        run = runs.load(session, context.run_id, user_id)
        if run is None or run.entity != "work":
            return None
        wanted = None
        if context.mode == "completer":
            wanted = {
                item
                for item, percent, missing, review in session.execute(
                    select(Work.id, Work.completeness, Work.completeness_missing, Work.completeness_review).where(
                        Work.id.in_(run.items)
                    )
                )
                if percent < 100 or missing > 0 or review > 0
            } | {work_id}
        nav = runs.navigation(run, work_id, wanted=wanted)
        previous = _links(session, [nav.previous] if nav.previous else [], href)
        following = _links(session, [nav.next] if nav.next else [], href)
        done = 0
        if context.mode == "completer" and wanted is not None:
            done = len(run.items) - len(wanted - {work_id}) - (1 if work_id in wanted else 0)
        source = run.source or "/catalogue"
        return NavBar(
            kind="parcours",
            title=run.label,
            home_href=source,
            home_label=_("Retour à la liste"),
            current_label=_("Notice {index}").format(index=nav.index) if nav.index else _("Hors du parcours"),
            position_text=_("{index} sur {total}").format(index=nav.index, total=nav.total),
            percent=nav.percent,
            previous=tuple(previous),
            next=tuple(following),
            done=max(done, 0),
            total=nav.total,
            mode=context.mode,
            end_href=source,
            end_label=_("Terminer le parcours"),
        )
    nav_series = volumes.navigation(session, work_id, context.series_id, only_incomplete=context.mode == "completer")
    if nav_series is None:
        return None
    series_href = f"/catalogue/series/{nav_series.series_id}#{nav_series.anchor}"
    chips: list[Chip] = []
    done = total = 0
    if context.mode == "completer":
        order = volumes.series_order(session, nav_series.series_id)
        if order is not None:
            for stop in order.stops:
                if not stop.is_present:
                    chips.append(Chip(stop.label or "·", "", stop.state, False, stop.text))
                    continue
                for entry in stop.entries:
                    state = "incomplete" if entry.to_complete else "complete"
                    chips.append(
                        Chip(stop.label or "·", href(entry.work_id), state, entry.work_id == work_id, entry.caption)
                    )
            total = len(order.entries)
            done = total - order.to_complete
    contexts: tuple[tuple[str, str, bool], ...] = ()
    if nav_series.others:
        current = (
            context.notice_url(work_id)
            if target == "notice"
            else (context.fiche_url(work_id) if target == "fiche" else href(work_id))
        )
        base = current.split("?")[0]
        contexts = (
            (base + f"?serie={nav_series.series_id}", nav_series.series_title, True),
            *((base + f"?serie={series_id}", title, False) for series_id, title in nav_series.others),
        )
    before = nav_series.previous
    after = nav_series.next
    return NavBar(
        kind="serie",
        title=nav_series.series_title,
        home_href=series_href,
        home_label=_("Voir la série"),
        current_label=nav_series.stop.text,
        position_text=nav_series.position_text,
        percent=nav_series.percent,
        previous=tuple(_entry_link(entry, href) for entry in before.entries) if before else (),
        next=tuple(_entry_link(entry, href) for entry in after.entries) if after else (),
        gaps_before=tuple(stop.text for stop in before.gaps) if before else (),
        gaps_after=tuple(stop.text for stop in after.gaps) if after else (),
        siblings=tuple(_entry_link(entry, href) for entry in nav_series.siblings),
        contexts=contexts,
        chips=tuple(chips),
        done=done,
        total=total,
        mode=context.mode,
        end_href=series_href,
        end_label=_("Terminer la série"),
    )


# --- Fiche compacte ---------------------------------------------------------------------------------------------------
def _type_code(session: Any, type_id: int) -> str:
    return session.scalar(select(DocumentType.code).where(DocumentType.id == type_id)) or ""


def _default_rows(roles: tuple[str, ...]) -> list[dict[str, Any]]:
    return [{"nom": "", "role": role, "choix": "", "dates": "", "matches": []} for role in roles]


def _fiche_page(
    request: Request,
    work_id: int,
    auth: AuthContext,
    context: Context,
    *,
    errors: dict[str, str] | None = None,
    form: FormData | None = None,
    message: str = "",
    status: int = 200,
) -> HTMLResponse:
    database = request.app.state.database
    draft_values, draft_at, draft_stale = fiche.drafts(database, work_id, auth.user_id)
    with database.session() as session:
        notice = repo.load_notice(session, work_id)
        if notice is None:
            raise HTTPException(status_code=404)
        edition = next((item for item in notice.editions if item.id == context.edition_id), notice.primary)
        layout = fiche.layout_for(notice.profile, _type_code(session, notice.document_type.id))
        current = fiche.values_of(notice, edition)
        if form is not None:
            values: dict[str, Any] = {**current, **forms.form_values(form)}
            rows = {
                "work": forms.rows_from_form(session, form, forms.WORK_PREFIX),
                "edition": forms.rows_from_form(session, form, forms.EDITION_PREFIX),
            }
        elif draft_values:
            values = {**current, **draft_values}
            draft_form = _as_form(draft_values)
            rows = {
                "work": (
                    forms.rows_from_form(session, draft_form, forms.WORK_PREFIX)
                    if f"{forms.WORK_PREFIX}_nom" in draft_values
                    else forms.rows_from_people(session, notice.contributors)
                ),
                "edition": (
                    forms.rows_from_form(session, draft_form, forms.EDITION_PREFIX)
                    if f"{forms.EDITION_PREFIX}_nom" in draft_values
                    else forms.rows_from_people(session, edition.contributors)
                ),
            }
        else:
            values = current
            rows = {
                "work": (
                    forms.rows_from_people(session, notice.contributors)
                    if notice.contributors
                    else _default_rows(layout.roles)
                ),
                "edition": forms.rows_from_people(session, edition.contributors),
            }
        nav = build_nav(session, work_id, context, auth.user_id, target="fiche")
        priorities = fiche.priorities(notice, layout)
        from biblyo.modules.catalogue import routes_metadata

        page = {
            "notice": notice,
            "edition": edition,
            "disposition": layout,
            "zones": fiche.ZONES,
            "ctx": context,
            "hidden": context.pairs(),
            "tomes": nav,
            "values": values,
            "rows": rows,
            "errors": errors or {},
            "message": message,
            "priorities": priorities,
            "draft_at": draft_at if form is None and draft_values else "",
            "draft_stale": draft_stale,
            "notice_href": context.notice_url(work_id),
            **routes_metadata.metadata_context(session, notice),
            **_choices(
                session, keep_type=notice.document_type.id, keep_section=notice.section.id if notice.section else None
            ),
        }
    return _render(request, "catalogue/pages/fiche.html", page, status)


def _as_form(values: dict[str, Any]) -> FormData:
    items: list[tuple[str, Any]] = []
    for name, value in values.items():
        for item in value if isinstance(value, list) else [value]:
            items.append((name, str(item)))
    return FormData(items)


@router.get("/catalogue/notices/{work_id}/modifier", include_in_schema=False)
def fiche_page(request: Request, work_id: int, auth: CanEdit) -> HTMLResponse:
    return _fiche_page(request, work_id, auth, Context.read(request.query_params))


def _target(request: Request, work_id: int, context: Context, aller: str) -> str:
    """Où aller après un enregistrement réussi : la notice choisie (même rubrique, même contexte), la série, la fin
    du parcours, ou la même fiche."""
    if aller.isdigit() and len(aller) < 10 and int(aller) != work_id:
        with request.app.state.database.session() as session:
            exists = session.scalar(select(Work.id).where(Work.id == int(aller), Work.status == "active"))
        if exists is not None:
            return context.fiche_url(int(aller))
    if aller in ("serie", "fin"):
        with request.app.state.database.session() as session:
            nav = build_nav(session, work_id, context, get_user(request))
        if nav is not None:
            return nav.end_href
    return context.fiche_url(work_id, edition_id=context.edition_id)


def _local_path(value: str) -> str:
    """Une adresse de ce site seulement (« Mettre de côté et continuer » vers le lien cliqué) : jamais ailleurs."""
    text = value.strip()
    if not text.startswith("/") or text.startswith("//") or "\\" in text or len(text) > 2000:
        return ""
    if any(ord(char) < 32 for char in text):
        return ""
    return text


def get_user(request: Request) -> int | None:
    from biblyo.core.security.sessions import get_auth

    auth = get_auth(request)
    return auth.user_id if auth is not None else None


@router.post("/catalogue/notices/{work_id}/modifier", include_in_schema=False)
def fiche_save(request: Request, work_id: int, auth: CanEdit, form: Form) -> Response:
    database = request.app.state.database
    context = Context.read(form)
    aller = forms.first(form, "aller")
    if forms.first(form, "action") == "brouillon":
        if auth.user_id is None:
            raise HTTPException(status_code=403)
        try:
            fiche.put_drafts(database, work_id, form, auth.user_id)
        except BusinessError as exc:
            return _fiche_page(request, work_id, auth, context, form=form, message=exc.message, status=400)
        after = _local_path(forms.first(form, "apres"))
        return _go_with_flash(request, after or _target(request, work_id, context, aller), "fiche_drafted")
    with database.session() as session:
        notice = repo.load_notice(session, work_id)
    if notice is None:
        raise HTTPException(status_code=404)
    if notice.is_archived:
        return _fiche_page(
            request, work_id, auth, context, message=_("Cette notice est archivée : réactivez-la d’abord."), status=400
        )
    edition_id = forms.optional_int(forms.first(form, "edition_id"))
    edition = next((item for item in notice.editions if item.id == edition_id), notice.primary)
    try:
        saved = fiche.save(database, notice, edition, form, auth.user_id)
    except FormErrors as exc:
        return _fiche_page(request, work_id, auth, context, errors=exc.fields, form=form, status=400)
    except ConflictError as exc:
        return _fiche_page(request, work_id, auth, context, form=form, message=exc.message, status=409)
    except BusinessError as exc:
        return _fiche_page(request, work_id, auth, context, form=form, message=exc.message, status=400)
    code = "fiche_saved" if saved.changed else "fiche_unchanged"
    if aller == "fin":
        code = "series_end" if not context.run_id else "run_end"
    return _go_with_flash(request, _target(request, work_id, replace(context, edition_id=edition.id), aller), code)


@router.post("/catalogue/notices/{work_id}/modifier/brouillon/abandonner", include_in_schema=False)
def fiche_drop_draft(request: Request, work_id: int, auth: CanEdit, form: Form) -> Response:
    if auth.user_id is not None:
        fiche.drop_drafts(request.app.state.database, work_id, auth.user_id)
    return _go_with_flash(request, Context.read(form).fiche_url(work_id), "fiche_draft_dropped")


# --- Saisie directe d'un champ, depuis la fiche de consultation (L11-N4) ----------------------------------------------
#: Champs modifiables un par un depuis la fiche, et leur rubrique (pour revenir au bon endroit).
DIRECT = {
    "titre": "sec-identification",
    "sous_titre": "sec-identification",
    "public": "sec-identification",  # lot L12-D : seulement hors héritage (une série au public défini a ses commandes)
    "editeur": "sec-publication",
    "annee": "sec-publication",
    "pages": "sec-publication",
    "collection": "sec-publication",
    "resume": "sec-contenu",
    "categories": "sec-contenu",
    "genres": "sec-contenu",
    "mots_cles": "sec-contenu",
}


@router.post("/catalogue/notices/{work_id}/champ", include_in_schema=False)
def direct_field(request: Request, work_id: int, auth: CanEdit, form: Form) -> Response:
    """Un seul champ, par le même enregistrement que la fiche compacte : les autres restent tels quels."""
    name = forms.first(form, "champ")
    if name not in DIRECT:
        raise HTTPException(status_code=404)
    database = request.app.state.database
    with database.session() as session:
        notice = repo.load_notice(session, work_id)
    if notice is None:
        raise HTTPException(status_code=404)
    edition_id = forms.optional_int(forms.first(form, "edition_id"))
    edition = next((item for item in notice.editions if item.id == edition_id), notice.primary)
    value = forms.first(form, "valeur")
    if name in ("categories", "genres", "mots_cles") and "choix" in form:
        # Sélection multiple : les cases cochées, plus ce qui est tapé (nouvelles étiquettes)
        value = ", ".join([*forms.strings(form, "choix"), value])
    single = FormData(
        [
            (name, value),
            ("version", forms.first(form, "version")),
            ("version_edition", forms.first(form, "version_edition")),
        ]
    )
    suffix = f"&edition={edition.id}" if edition.id != notice.primary.id else ""
    board = forms.first(form, "retour") == "apercu"  # lot L12-D : depuis le tableau de bord, on y revient
    tab = "apercu" if board else "notice"
    if board:
        back = f"/catalogue/notices/{work_id}{'?' + suffix[1:] if suffix else ''}#{_BOARD_ANCHORS.get(name, 'infos')}"
    else:
        back = f"/catalogue/notices/{work_id}?onglet=notice{suffix}#{DIRECT[name]}"
    try:
        saved = fiche.save(database, notice, edition, single, auth.user_id)
    except FormErrors as exc:
        from biblyo.modules.catalogue.routes import _notice_page

        message = next(iter(exc.fields.values()), _("Cette valeur n’est pas valable."))
        return _notice_page(request, work_id, tab=tab, edition_id=edition.id, message=message, status=400)
    except (ConflictError, BusinessError) as exc:
        from biblyo.modules.catalogue.routes import _notice_page

        return _notice_page(request, work_id, tab=tab, edition_id=edition.id, message=exc.message, status=409)
    return _go_with_flash(request, back, "fiche_saved" if saved.changed else "fiche_unchanged")


#: Sur le tableau de bord, l'endroit où revenir après une saisie directe : la carte ou le bloc du champ.
_BOARD_ANCHORS = {
    "annee": "info-annee",
    "editeur": "info-editeur",
    "public": "info-public",
    "resume": "bloc-resume",
    "categories": "bloc-classification",
    "genres": "bloc-classification",
}


# --- Public hérité de la série : les deux commandes explicites d'un tome (L11-J1) -------------------------------------
@router.post("/catalogue/notices/{work_id}/public", include_in_schema=False)
def audience_mode(request: Request, work_id: int, auth: CanEdit, form: Form) -> Response:
    mode = forms.first(form, "mode")
    back = forms.first(form, "retour")
    context = Context.read(form)
    if back == "fiche":
        target = context.fiche_url(work_id)
    elif back == "apercu":  # lot L12-D : la carte « Public » du tableau de bord
        target = f"/catalogue/notices/{work_id}#info-public"
    else:
        target = f"/catalogue/notices/{work_id}?onglet=notice#sec-identification"
    try:
        heritage.set_audience_mode(
            request.app.state.database,
            work_id,
            mode,
            forms.first(form, "public"),
            forms.form_version(form),
            auth.user_id,
        )
    except (FormErrors, ConflictError, BusinessError) as exc:
        from biblyo.modules.catalogue.routes import _notice_page

        message = (next(iter(exc.fields.values()), "") if isinstance(exc, FormErrors) else exc.message) or _(
            "Choisissez un public."
        )
        tab = "apercu" if back == "apercu" else "notice"
        return _notice_page(request, work_id, tab=tab, message=message, status=400)
    return _go_with_flash(request, target, "audience_exception" if mode == "propre" else "audience_follow")


# --- Parcours « Compléter » : une série, une sélection, un filtre (L11-N6, L11-K5) ------------------------------------
@router.get("/catalogue/series/{series_id}/completer", include_in_schema=False)
def complete_series(request: Request, series_id: int, _auth: CanEdit, depart: Annotated[str, Query()] = "") -> Response:
    start = int(depart) if depart.isdigit() and len(depart) < 10 else None
    with request.app.state.database.session() as session:
        if volumes.series_order(session, series_id) is None:
            raise HTTPException(status_code=404)
        first = start if start is not None else volumes.first_to_complete(session, series_id)
    if first is None:
        return _go_with_flash(request, f"/catalogue/series/{series_id}", "series_all_complete")
    return _go(Context(series_id=series_id, mode="completer").fiche_url(first))


@router.post("/catalogue/parcours", include_in_schema=False)
def start_run(request: Request, auth: CanEdit, form: Form) -> Response:
    """Lance un parcours sur des notices choisies (cases cochées) ou sur tous les résultats d'un filtre."""
    from biblyo.modules.catalogue import selection

    if auth.user_id is None:
        raise HTTPException(status_code=403)
    try:
        chosen = selection.resolve_works(request, auth, form)
        public_id = runs.create(
            request.app.state.database,
            auth.user_id,
            "work",
            chosen.label,
            chosen.ids,
            chosen.source,
        )
    except BusinessError as exc:
        back = safe_return(forms.first(form, "source")) or "/catalogue"
        return _render(request, "catalogue/pages/selection_error.html", {"message": exc.message, "back": back}, 400)
    return _go(f"/catalogue/parcours/{public_id}")


@router.get("/catalogue/parcours/{public_id}", include_in_schema=False)
def open_run(request: Request, public_id: str, auth: CanEdit) -> Response:
    with request.app.state.database.session() as session:
        run = runs.load(session, public_id, auth.user_id)
        if run is None or run.entity != "work":
            raise HTTPException(status_code=404)
        pending = [
            item
            for item, percent, missing, review in session.execute(
                select(Work.id, Work.completeness, Work.completeness_missing, Work.completeness_review).where(
                    Work.id.in_(run.items)
                )
            )
            if percent < 100 or missing > 0 or review > 0
        ]
    order = [item for item in run.items if item in set(pending)]
    if not order:
        response = RedirectResponse(run.source or "/catalogue", status_code=303)
        flash.set_flash(response, "run_all_complete", request.app.state.settings)
        return response
    return _go(Context(run_id=public_id, mode="completer").fiche_url(order[0]))
