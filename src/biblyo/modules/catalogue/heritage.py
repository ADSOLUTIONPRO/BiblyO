# SPDX-License-Identifier: EUPL-1.2
"""Informations communes d'une série, héritées par ses tomes (complément L11, révision 0017).

La source est la série **principale** d'une notice (`work_series.is_primary`) ; une notice sans série garde son public
et ses catégories. Le public hérité est rangé dans `works.audience`, que la recherche, les filtres et la complétude
lisent déjà, avec `works.audience_inherited` ; une catégorie héritée est une ligne `work_tags` marquée `inherited`.
Aucune seconde liste de catégories ou de publics : les étiquettes sont celles du catalogue (`tags`).

Règles, sans exception :

- **un tome dont le public est celui de la série le reçoit de la série** ; un tome sans public le reçoit aussi. Un
  public propre différent est une **exception** : il n'est jamais remplacé sans décision explicite (aperçu, case
  « Aligner sur la série », ou « Reprendre le public de la série ») ;
- une série qui perd son public : ses tomes gardent celui qu'ils avaient, comme public propre ;
- une catégorie propre reste propre même si la série la porte ; la série qui la retire ne l'enlève pas ;
- le résumé d'une série n'est jamais recopié dans les tomes.

Toute modification d'une série qui touche ses tomes passe par un **plan** (`plan_series`) : l'aperçu montre ce plan,
et l'application le recalcule dans sa transaction et refuse si la série ou un tome a changé entre-temps (empreinte).
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from biblyo.core import audit
from biblyo.core.clock import now_iso
from biblyo.core.db import Database
from biblyo.core.errors import BusinessError, FormErrors
from biblyo.core.i18n import _
from biblyo.core.text import normalize, split_terms, title_sort
from biblyo.modules.catalogue.models import Series, SeriesTag, Tag, Work, WorkSeries, WorkTag
from biblyo.modules.catalogue.rules import AUDIENCES, SERIES_STATUSES, format_volume

MAX_SUMMARY = 20_000
MAX_TITLE = 500
MAX_TAGS = 30


class StaleSeriesPlan(BusinessError):
    """La série ou un de ses tomes a changé depuis l'aperçu : rien n'est appliqué."""


# --- Lecture --------------------------------------------------------------------------------------------------------
def primary_series(session: Session, work_ids: Iterable[int]) -> dict[int, int]:
    """Œuvre → sa série principale. Une œuvre sans série n'y figure pas."""
    ids = list(work_ids)
    found: dict[int, int] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        rows = session.execute(
            select(WorkSeries.work_id, WorkSeries.series_id).where(
                WorkSeries.work_id.in_(chunk),
                WorkSeries.is_primary == True,  # noqa: E712
            )
        )
        found.update(dict(rows.all()))
    return found


def volumes_of(session: Session, series_id: int) -> list[int]:
    """Les notices dont cette série est la série principale : celles qui en héritent."""
    return list(
        session.scalars(
            select(WorkSeries.work_id).where(WorkSeries.series_id == series_id, WorkSeries.is_primary == True)  # noqa: E712
        )
    )


def series_tag_ids(session: Session, series_ids: Iterable[int]) -> dict[int, set[int]]:
    found: dict[int, set[int]] = defaultdict(set)
    ids = list(series_ids)
    if ids:
        for series_id, tag_id in session.execute(
            select(SeriesTag.series_id, SeriesTag.tag_id).where(SeriesTag.series_id.in_(ids))
        ):
            found[series_id].add(tag_id)
    return found


def _rows(session: Session, work_ids: Sequence[int]) -> dict[int, dict[int, bool]]:
    """Œuvre → {étiquette : héritée}."""
    found: dict[int, dict[int, bool]] = defaultdict(dict)
    for start in range(0, len(work_ids), 500):
        chunk = list(work_ids[start : start + 500])
        for work_id, tag_id, inherited in session.execute(
            select(WorkTag.work_id, WorkTag.tag_id, WorkTag.inherited).where(WorkTag.work_id.in_(chunk))
        ):
            found[work_id][tag_id] = bool(inherited)
    return found


# --- Synchronisation d'une notice avec sa série ----------------------------------------------------------------------
@dataclass
class Sync:
    """Ce qu'une synchronisation a changé : les notices touchées, et leurs valeurs avant et après."""

    audiences: dict[int, tuple[str | None, str | None]] = field(default_factory=dict)  # œuvre → (avant, après)
    flags: set[int] = field(default_factory=set)  # public inchangé, désormais reçu de la série (ou propre)
    added: dict[int, set[int]] = field(default_factory=lambda: defaultdict(set))  # étiquettes héritées ajoutées
    removed: dict[int, set[int]] = field(default_factory=lambda: defaultdict(set))  # étiquettes héritées retirées

    @property
    def changed(self) -> set[int]:
        return (
            set(self.audiences)
            | self.flags
            | {w for w, s in self.added.items() if s}
            | {w for w, s in self.removed.items() if s}
        )


def _target_audience(work: Work, series_audience: str | None) -> tuple[str | None, bool]:
    """(public, hérité) qu'une notice doit avoir, selon sa série principale. Une exception reste une exception."""
    if series_audience is None:
        return work.audience, False  # pas de public de série : la notice garde le sien, comme public propre
    if work.audience_inherited or work.audience is None or work.audience == series_audience:
        return series_audience, True
    return work.audience, False  # exception : public propre différent, jamais remplacé d'office


def sync_works(session: Session, work_ids: Iterable[int], *, report: Sync | None = None) -> Sync:
    """Accorde le public et les catégories héritées de ces notices avec leur série principale actuelle.

    Appelée après tout changement de rattachement (création, série modifiée, import) et après l'écriture des
    étiquettes propres. N'incrémente aucune version : l'appelant le fait pour les notices qu'il modifie."""
    report = report or Sync()
    ids = sorted(set(work_ids))
    if not ids:
        return report
    session.flush()
    primary = primary_series(session, ids)
    series_ids = set(primary.values())
    audiences = (
        dict(session.execute(select(Series.id, Series.audience).where(Series.id.in_(series_ids))).all())
        if series_ids
        else {}
    )
    wanted_tags = series_tag_ids(session, series_ids)
    rows = _rows(session, ids)
    for work in session.scalars(select(Work).where(Work.id.in_(ids))):
        series_id = primary.get(work.id)
        audience, inherited = _target_audience(work, audiences.get(series_id) if series_id else None)
        if audience != work.audience:
            report.audiences[work.id] = (work.audience, audience)
            work.audience = audience
        if inherited != bool(work.audience_inherited):
            if work.id not in report.audiences:
                report.flags.add(work.id)
            work.audience_inherited = inherited
        current = rows.get(work.id, {})
        own = {tag_id for tag_id, flag in current.items() if not flag}
        have = {tag_id for tag_id, flag in current.items() if flag}
        want = (wanted_tags.get(series_id, set()) if series_id else set()) - own
        for tag_id in sorted(have - want):
            session.execute(
                delete(WorkTag).where(WorkTag.work_id == work.id, WorkTag.tag_id == tag_id, WorkTag.inherited == True)  # noqa: E712
            )
            report.removed[work.id].add(tag_id)
        for tag_id in sorted(want - have):
            session.add(WorkTag(work_id=work.id, tag_id=tag_id, inherited=True))
            report.added[work.id].add(tag_id)
    session.flush()
    return report


def write_own_tags(session: Session, work_id: int, kind: str, labels: Iterable[str], *, sync: bool = True) -> None:
    """Les étiquettes **propres** d'une notice pour un type (catégorie, genre, mot-clé) : remplace les seules
    lignes propres. Une étiquette que la série porte déjà devient propre ; celles que la série seule porte restent
    héritées (la synchronisation qui suit les remet si besoin)."""
    kind_ids = select(Tag.id).where(Tag.kind == kind)
    session.execute(
        delete(WorkTag).where(
            WorkTag.work_id == work_id,
            WorkTag.tag_id.in_(kind_ids),
            WorkTag.inherited == False,  # noqa: E712
        )
    )
    for tag_id in tag_ids_for(session, kind, labels, create=True):
        row = session.get(WorkTag, (work_id, tag_id))
        if row is None:
            session.add(WorkTag(work_id=work_id, tag_id=tag_id, inherited=False))
        else:
            row.inherited = False
    session.flush()
    if sync:
        sync_works(session, [work_id])


def tag_ids_for(session: Session, kind: str, labels: Iterable[str], *, create: bool) -> list[int]:
    """Étiquettes du catalogue pour ces libellés, dans l'ordre et sans doublon. `create` : crée celles qui manquent
    (la permission de modifier le catalogue est vérifiée par la route)."""
    found: list[int] = []
    for label in labels:
        text = " ".join(label.split())
        key = normalize(text)
        if not key:
            continue
        tag = session.scalar(select(Tag).where(Tag.kind == kind, Tag.label_norm == key))
        if tag is None:
            if not create:
                continue
            tag = Tag(kind=kind, label=text, label_norm=key, created_at=now_iso())
            session.add(tag)
            session.flush()
        if tag.id not in found:
            found.append(tag.id)
    return found


# --- Commandes d'un tome ----------------------------------------------------------------------------------------------
def series_audience_of(session: Session, work_id: int) -> tuple[Series | None, str | None]:
    series_id = primary_series(session, [work_id]).get(work_id)
    series = session.get(Series, series_id) if series_id else None
    return series, series.audience if series else None


def make_exception(session: Session, work: Work, audience: str) -> tuple[str | None, str]:
    """« Définir un public différent pour ce tome » : un public propre, différent de celui de la série."""
    if audience not in AUDIENCES:
        raise FormErrors({"public": _("Choisissez un public dans la liste.")})
    _series, series_audience = series_audience_of(session, work.id)
    if series_audience is None:
        raise BusinessError(_("Cette notice n’hérite d’aucun public : modifiez-le directement."))
    if audience == series_audience:
        raise FormErrors({"public": _("C’est déjà le public de la série : choisissez un public différent.")})
    before = work.audience
    work.audience = audience
    work.audience_inherited = False
    return before, audience


def follow_series(session: Session, work: Work) -> tuple[str | None, str]:
    """« Reprendre le public de la série » : l'exception est abandonnée, explicitement."""
    _series, series_audience = series_audience_of(session, work.id)
    if series_audience is None:
        raise BusinessError(_("La série de cette notice n’a pas de public défini."))
    before = work.audience
    work.audience = series_audience
    work.audience_inherited = True
    return before, series_audience


def set_audience_mode(
    database: Database, work_id: int, mode: str, audience: str, expected_version: int | None, user_id: int | None
) -> None:
    """Les deux commandes explicites d'un tome : « Définir un public différent pour ce tome » (`mode` = `propre`)
    et « Reprendre le public de la série » (`mode` = `serie`). Version vérifiée, journalisée, complétude recalculée."""
    from biblyo.modules.catalogue import service

    with database.session(write=True) as session:
        work = session.get(Work, work_id)
        if work is None:
            raise BusinessError(_("Cette notice n’existe plus."))
        service._check_version(work.version, expected_version)
        if mode == "propre":
            before, after = make_exception(session, work, audience)
        elif mode == "serie":
            before, after = follow_series(session, work)
        else:
            raise BusinessError(_("Commande inconnue."))
        service.touch_and_refresh(session, work, user_id)
        audit.record(
            session,
            "work.audience_exception" if mode == "propre" else "work.audience_follow",
            "work",
            work_id,
            user_id=user_id,
            details={"avant": before, "apres": after, "herite": mode == "serie"},
        )


# --- Modification d'une série : plan, aperçu, application ------------------------------------------------------------
@dataclass(frozen=True)
class SeriesInfo:
    """Ce que le formulaire « Modifier les informations de la série » demande."""

    title: str
    status: str
    notes: str = ""
    summary: str = ""
    audience: str = ""
    categories: tuple[str, ...] = ()  # libellés : existants ou nouveaux


@dataclass(frozen=True)
class VolumePlan:
    work_id: int
    title: str
    volume: str
    audience_before: str | None
    audience_after: str | None
    audience_case: str  # same, follow, receive, adopt, exception, align, release, none
    tags_added: tuple[str, ...] = ()
    tags_removed: tuple[str, ...] = ()
    tags_own: tuple[str, ...] = ()  # catégories de la série que le tome porte déjà en propre

    @property
    def changes(self) -> bool:
        return (
            self.audience_case in ("follow", "receive", "align", "adopt", "release")
            or bool(self.tags_added)
            or bool(self.tags_removed)
        )

    @property
    def audience_before_label(self) -> str:
        return AUDIENCES.get(self.audience_before or "", _("Non renseigné"))

    @property
    def audience_after_label(self) -> str:
        return AUDIENCES.get(self.audience_after or "", _("Non renseigné"))


#: Ce que devient le public d'un tome, en clair.
CASES = {
    "same": _("Inchangé : suit déjà la série"),
    "follow": _("Suit la série"),
    "receive": _("Sans public : reçoit celui de la série"),
    "adopt": _("Avait déjà ce public : le reçoit désormais de la série"),
    "exception": _("Exception gardée : public propre différent"),
    "align": _("Exception alignée sur la série (votre choix)"),
    "release": _("Garde son public, désormais propre au tome"),
    "none": _("Inchangé"),
}


@dataclass(frozen=True)
class SeriesPlan:
    series_id: int
    title_before: str
    info: SeriesInfo
    audience_before: str | None
    audience_after: str | None
    tags_before: tuple[str, ...]
    tags_after: tuple[str, ...]
    new_tags: tuple[str, ...]  # catégories qui seront créées
    volumes: tuple[VolumePlan, ...]
    other_works: int  # notices rattachées à la série sans qu'elle soit leur série principale : n'héritent pas
    fingerprint: str
    errors: dict[str, str] = field(default_factory=dict)

    @property
    def touched(self) -> tuple[VolumePlan, ...]:
        return tuple(item for item in self.volumes if item.changes)

    @property
    def unchanged(self) -> tuple[VolumePlan, ...]:
        return tuple(item for item in self.volumes if not item.changes)

    @property
    def exceptions(self) -> tuple[VolumePlan, ...]:
        return tuple(item for item in self.volumes if item.audience_case in ("exception", "align"))

    @property
    def kept_exceptions(self) -> tuple[VolumePlan, ...]:
        return tuple(item for item in self.volumes if item.audience_case == "exception")

    @property
    def audience_changes(self) -> bool:
        return self.audience_before != self.audience_after

    @property
    def tags_change(self) -> bool:
        return tuple(sorted(self.tags_before)) != tuple(sorted(self.tags_after))

    @property
    def needs_preview(self) -> bool:
        """Un aperçu s'impose dès qu'un tome change, ou qu'une exception est gardée."""
        return bool(self.touched) or bool(self.kept_exceptions and self.audience_changes)

    @property
    def audience_before_label(self) -> str:
        return AUDIENCES.get(self.audience_before or "", _("Non renseigné"))

    @property
    def audience_after_label(self) -> str:
        return AUDIENCES.get(self.audience_after or "", _("Non renseigné"))


def _validate(info: SeriesInfo, session: Session, series_id: int) -> dict[str, str]:
    errors: dict[str, str] = {}
    label = " ".join(info.title.split())
    key = normalize(label)
    if not label or not key:
        errors["titre"] = _("Indiquez le titre de la série.")
    elif len(label) > MAX_TITLE:
        errors["titre"] = _("Le titre de la série est trop long.")
    elif session.scalar(select(Series.id).where(Series.title_norm == key, Series.id != series_id)) is not None:
        errors["titre"] = _("Une série porte déjà ce titre. Distinguez-la, par exemple « {titre} (2e série) ».").format(
            titre=label
        )
    if info.status not in SERIES_STATUSES:
        errors["statut"] = _("Choisissez un état.")
    if info.audience and info.audience not in AUDIENCES:
        errors["public"] = _("Choisissez un public dans la liste.")
    if len(info.summary) > MAX_SUMMARY:
        errors["resume"] = _("Le résumé est trop long.")
    if len(info.categories) > MAX_TAGS:
        errors["categories"] = _("Trop de catégories pour une série.")
    return errors


def fingerprint(session: Session, series_id: int) -> str:
    """Empreinte de ce qu'un plan lit : la série, ses catégories, ses tomes (version, public, étiquettes)."""
    series = session.get(Series, series_id)
    if series is None:
        return ""
    volumes = sorted(volumes_of(session, series_id))
    works = (
        session.execute(
            select(Work.id, Work.version, Work.audience, Work.audience_inherited)
            .where(Work.id.in_(volumes))
            .order_by(Work.id)
        ).all()
        if volumes
        else []
    )
    rows = _rows(session, volumes)
    payload = {
        "serie": [series.title, series.status, series.notes, series.summary, series.audience],
        "categories": sorted(series_tag_ids(session, [series_id]).get(series_id, set())),
        "tomes": [list(row) for row in works],
        "etiquettes": {str(k): sorted(v.items()) for k, v in sorted(rows.items())},
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:24]


def _labels(session: Session, tag_ids: Iterable[int]) -> dict[int, str]:
    ids = list(tag_ids)
    if not ids:
        return {}
    return dict(session.execute(select(Tag.id, Tag.label).where(Tag.id.in_(ids))).all())


def plan_series(session: Session, series_id: int, info: SeriesInfo, align: Iterable[int] = ()) -> SeriesPlan:
    """Ce que la modification ferait, tome par tome, sans rien écrire."""
    series = session.get(Series, series_id)
    if series is None:
        raise BusinessError(_("Cette série n’existe plus."))
    errors = _validate(info, session, series_id)
    aligned = set(align)
    current_tags = series_tag_ids(session, [series_id]).get(series_id, set())
    wanted_ids = tag_ids_for(session, "category", info.categories, create=False)
    known = {normalize(label) for label in _labels(session, wanted_ids).values()}
    new_tags = tuple(
        dict.fromkeys(" ".join(c.split()) for c in info.categories if normalize(c) and normalize(c) not in known)
    )
    # Les autres types d'étiquettes portés par la série (aucun aujourd'hui) restent tels quels.
    other_kinds = {
        tag_id
        for tag_id, kind in session.execute(select(Tag.id, Tag.kind).where(Tag.id.in_(current_tags))).all()
        if kind != "category"
    }
    target_tags = set(wanted_ids) | other_kinds
    labels = _labels(session, current_tags | target_tags)
    audience_after = info.audience or None
    volumes = volumes_of(session, series_id)
    links = {
        work_id: (number, label)
        for work_id, number, label in session.execute(
            select(WorkSeries.work_id, WorkSeries.volume_number, WorkSeries.volume_label).where(
                WorkSeries.series_id == series_id
            )
        )
    }
    rows = _rows(session, volumes)
    plans: list[VolumePlan] = []
    works = list(session.scalars(select(Work).where(Work.id.in_(volumes)))) if volumes else []
    for work in works:
        before, inherited = work.audience, bool(work.audience_inherited)
        if audience_after is None:
            case, after = ("release", before) if inherited else ("none", before)
        elif inherited:
            case, after = ("same", audience_after) if before == audience_after else ("follow", audience_after)
        elif before is None:
            case, after = "receive", audience_after
        elif before == audience_after:
            case, after = "adopt", audience_after
        elif work.id in aligned:
            case, after = "align", audience_after
        else:
            case, after = "exception", before
        current = rows.get(work.id, {})
        own = {tag_id for tag_id, flag in current.items() if not flag}
        have = {tag_id for tag_id, flag in current.items() if flag}
        want = target_tags - own
        number, label = links.get(work.id, (None, None))
        plans.append(
            VolumePlan(
                work_id=work.id,
                title=work.title,
                volume=format_volume(number, label),
                audience_before=before,
                audience_after=after,
                audience_case=case,
                tags_added=tuple(sorted((labels[t] for t in want - have), key=normalize))
                + tuple(f"{tag} ({_('nouvelle')})" for tag in new_tags),
                tags_removed=tuple(sorted((labels[t] for t in have - want), key=normalize)),
                tags_own=tuple(sorted((labels[t] for t in own & target_tags), key=normalize)),
            )
        )
    plans.sort(key=lambda item: (links.get(item.work_id, (None,))[0] is None, links.get(item.work_id, (0,))[0] or 0,
                                 normalize(item.title)))  # fmt: skip
    other = sum(1 for work_id in links if work_id not in set(volumes))
    return SeriesPlan(
        series_id=series_id,
        title_before=series.title,
        info=info,
        audience_before=series.audience,
        audience_after=audience_after,
        tags_before=tuple(sorted((labels[t] for t in current_tags), key=normalize)),
        tags_after=tuple(sorted((labels[t] for t in target_tags), key=normalize)) + new_tags,
        new_tags=new_tags,
        volumes=tuple(plans),
        other_works=other,
        fingerprint=fingerprint(session, series_id),
        errors=errors,
    )


def apply_series(
    database: Database,
    series_id: int,
    info: SeriesInfo,
    *,
    align: Iterable[int] = (),
    expected: str | None,
    user_id: int | None,
) -> SeriesPlan:
    """Applique le plan dans une seule transaction. `expected` : l'empreinte vue à l'aperçu (refus si elle a changé) ;
    `None` seulement quand aucun aperçu n'était nécessaire, ce qui est revérifié ici."""
    from biblyo.modules.catalogue.service import after_change

    aligned = set(align)
    with database.session(write=True) as session:
        plan = plan_series(session, series_id, info, aligned)
        if plan.errors:
            raise FormErrors(plan.errors)
        if expected is None and plan.needs_preview:
            raise StaleSeriesPlan(_("Cette modification touche des tomes : vérifiez l’aperçu avant de confirmer."))
        if expected is not None and expected != plan.fingerprint:
            raise StaleSeriesPlan(
                _(
                    "La série ou un de ses tomes a changé depuis l’aperçu : rien n’a été modifié. "
                    "Vérifiez le nouvel aperçu."
                )
            )
        series = session.get(Series, series_id)
        assert series is not None
        moment = now_iso()
        label = " ".join(info.title.split())
        before = {
            "titre": series.title,
            "etat": series.status,
            "public": series.audience,
            "categories": list(plan.tags_before),
            "resume": bool(series.summary),
        }
        series.title, series.title_sort, series.title_norm = label, title_sort(label), normalize(label)
        series.status = info.status
        series.notes = info.notes.replace("\r\n", "\n").strip() or None
        series.summary = info.summary.replace("\r\n", "\n").strip() or None
        series.audience = plan.audience_after
        series.updated_at = moment
        wanted = set(tag_ids_for(session, "category", info.categories, create=True))
        current = series_tag_ids(session, [series_id]).get(series_id, set())
        kinds = session.execute(select(Tag.id, Tag.kind).where(Tag.id.in_(current))).all()
        categories = {tag_id for tag_id, kind in kinds if kind == "category"}
        for tag_id in categories - wanted:
            session.execute(delete(SeriesTag).where(SeriesTag.series_id == series_id, SeriesTag.tag_id == tag_id))
        for tag_id in wanted - current:
            session.add(SeriesTag(series_id=series_id, tag_id=tag_id, created_at=moment, created_by=user_id))
        session.flush()
        # Décision explicite : les exceptions cochées « Aligner sur la série » reçoivent le public de la série.
        for item in plan.volumes:
            if item.audience_case == "align":
                session.execute(update(Work).where(Work.id == item.work_id).values(audience_inherited=True))
        session.flush()
        session.expire_all()
        volumes = [item.work_id for item in plan.volumes]
        report = sync_works(session, volumes)
        labels = _labels(session, {t for s in (*report.added.values(), *report.removed.values()) for t in s})
        for work_id in sorted(report.changed):
            work = session.get(Work, work_id)
            assert work is not None
            work.version += 1
            work.updated_at = moment
            work.updated_by = user_id
            after_change(session, work)
            details: dict[str, object] = {"serie": series_id}
            if work_id in report.audiences:
                details["public"] = {"avant": report.audiences[work_id][0], "apres": report.audiences[work_id][1]}
            elif work_id in report.flags:
                details["public_herite"] = bool(work.audience_inherited)
            if report.added.get(work_id):
                details["categories_ajoutees"] = sorted(labels[t] for t in report.added[work_id])
            if report.removed.get(work_id):
                details["categories_retirees"] = sorted(labels[t] for t in report.removed[work_id])
            audit.record(session, "work.heritage", "work", work_id, user_id=user_id, details=details)
        if before["titre"] != series.title:
            # Le titre de la série est dans l'index de recherche de toutes ses notices, principales ou non
            from biblyo.modules.catalogue import search

            linked = session.scalars(select(WorkSeries.work_id).where(WorkSeries.series_id == series_id)).all()
            search.index_works(session, sorted(set(linked) - report.changed))
        after = {
            "titre": series.title,
            "etat": series.status,
            "public": series.audience,
            "categories": list(plan.tags_after),
            "resume": bool(series.summary),
        }
        audit.record(
            session,
            "series.update",
            "series",
            series_id,
            user_id=user_id,
            details={
                "avant": before,
                "apres": after,
                "tomes_modifies": sorted(report.changed),
                "exceptions_gardees": [item.work_id for item in plan.kept_exceptions],
                "alignes": sorted(item.work_id for item in plan.volumes if item.audience_case == "align"),
                "tomes": len(plan.volumes),
            },
        )
        return plan


# --- Harmonisation des séries existantes ------------------------------------------------------------------------------
@dataclass(frozen=True)
class AudienceSurvey:
    """Le public des tomes d'une série sans public défini : uniforme (proposable) ou en conflit (à trancher)."""

    series_id: int
    title: str
    volumes: int
    counts: tuple[tuple[str | None, int], ...]  # public → nombre de tomes, le plus fréquent d'abord

    @property
    def values(self) -> tuple[str, ...]:
        return tuple(value for value, _count in self.counts if value)

    @property
    def is_uniform(self) -> bool:
        return len(self.values) == 1

    @property
    def is_conflict(self) -> bool:
        return len(self.values) > 1

    @property
    def proposal(self) -> str | None:
        return self.values[0] if self.is_uniform else None

    @property
    def proposal_label(self) -> str:
        return AUDIENCES.get(self.proposal or "", "")

    @property
    def missing(self) -> int:
        return sum(count for value, count in self.counts if value is None)

    @property
    def labelled(self) -> tuple[tuple[str, int], ...]:
        return tuple((AUDIENCES.get(value or "", _("Non renseigné")), count) for value, count in self.counts)


def survey(session: Session, series_ids: Sequence[int] | None = None) -> list[AudienceSurvey]:
    """Séries sans public défini dont au moins un tome a un public : à proposer (uniforme) ou à trancher (conflit).
    Rien n'est écrit : l'adoption passe par l'aperçu de la série."""
    statement = (
        select(Series.id, Series.title, Work.audience)
        .join(WorkSeries, WorkSeries.series_id == Series.id)
        .join(Work, Work.id == WorkSeries.work_id)
        .where(Series.audience.is_(None), WorkSeries.is_primary == True)  # noqa: E712
    )
    if series_ids is not None:
        statement = statement.where(Series.id.in_(list(series_ids)))
    counts: dict[int, dict[str | None, int]] = defaultdict(lambda: defaultdict(int))
    titles: dict[int, str] = {}
    for series_id, title, audience in session.execute(statement):
        titles[series_id] = title
        counts[series_id][audience] += 1
    found = []
    for series_id, values in counts.items():
        if not any(value for value in values):
            continue
        ordered = tuple(sorted(values.items(), key=lambda item: (-item[1], item[0] is None, item[0] or "")))
        found.append(AudienceSurvey(series_id, titles[series_id], sum(values.values()), ordered))
    found.sort(key=lambda item: (not item.is_uniform, normalize(item.title)))
    return found


def exceptions_of(session: Session, series_id: int) -> list[tuple[int, str, str | None]]:
    """Tomes au public propre différent de celui de la série : (œuvre, titre, public)."""
    series = session.get(Series, series_id)
    if series is None or series.audience is None:
        return []
    rows = session.execute(
        select(Work.id, Work.title, Work.audience)
        .join(WorkSeries, WorkSeries.work_id == Work.id)
        .where(
            WorkSeries.series_id == series_id,
            WorkSeries.is_primary == True,  # noqa: E712
            Work.audience_inherited == False,  # noqa: E712
        )
        .order_by(WorkSeries.volume_number, Work.title_sort)
    )
    return [(work_id, title, audience) for work_id, title, audience in rows]


# --- Contrôle -------------------------------------------------------------------------------------------------------
def inconsistencies(session: Session) -> list[str]:
    """Écarts entre l'héritage et les séries : public hérité différent de la série, catégories héritées en trop ou
    manquantes. Vide si tout concorde (`biblyo db check`)."""
    problems: list[str] = []
    rows = session.execute(
        select(Work.id, Work.audience, Series.audience)
        .join(WorkSeries, (WorkSeries.work_id == Work.id) & (WorkSeries.is_primary == True))  # noqa: E712
        .join(Series, Series.id == WorkSeries.series_id)
        .where(Work.audience_inherited == True)  # noqa: E712
    ).all()
    wrong = [work_id for work_id, mine, theirs in rows if theirs is None or mine != theirs]
    orphans = session.scalars(
        select(Work.id).where(
            Work.audience_inherited == True,  # noqa: E712
            ~Work.id.in_(select(WorkSeries.work_id).where(WorkSeries.is_primary == True)),  # noqa: E712
        )
    ).all()
    if wrong or orphans:
        ids = sorted({*wrong, *orphans})
        problems.append(f"héritage : {len(ids)} public(s) hérité(s) sans accord avec la série, dont {ids[:5]}")
    inherited = defaultdict(set)
    for work_id, tag_id in session.execute(
        select(WorkTag.work_id, WorkTag.tag_id).where(WorkTag.inherited == True)  # noqa: E712
    ):
        inherited[work_id].add(tag_id)
    primary = dict(
        session.execute(
            select(WorkSeries.work_id, WorkSeries.series_id).where(WorkSeries.is_primary == True)  # noqa: E712
        ).all()
    )
    wanted = series_tag_ids(session, set(primary.values()))
    own: dict[int, set[int]] = defaultdict(set)
    for work_id, tag_id in session.execute(
        select(WorkTag.work_id, WorkTag.tag_id).where(WorkTag.inherited == False)  # noqa: E712
    ):
        own[work_id].add(tag_id)
    off = [
        work_id
        for work_id in set(inherited) | {w for w, s in primary.items() if wanted.get(s)}
        if inherited.get(work_id, set()) != wanted.get(primary.get(work_id, -1), set()) - own.get(work_id, set())
    ]
    if off:
        problems.append(f"héritage : {len(off)} notice(s) aux catégories héritées en désaccord, dont {sorted(off)[:5]}")
    return problems


def split_categories(text: str) -> tuple[str, ...]:
    return tuple(split_terms(text))
