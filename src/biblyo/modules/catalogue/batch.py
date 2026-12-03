# SPDX-License-Identifier: EUPL-1.2
"""Modification groupée de notices (L11-K2, K3, L2, L3, L4).

Champs proposés : public, catégories, genres, mots-clés, section, type de document. Chacun a son mode : **Ne pas
modifier**, **Ajouter**, **Remplacer**, **Retirer** ; un champ laissé vide n'efface jamais rien. Jamais de titre,
d'ISBN, ni de résumé en lot.

Trois temps : le **plan** (aperçu : chaque notice, ses valeurs avant et après, les inchangées, les exceptions et
conflits, les séries concernées et leurs tomes non sélectionnés) ; la **confirmation** ; l'**application**, dans une
seule transaction, qui revérifie chaque notice (version vue à l'aperçu, notice archivée) et rend un rapport : réussies,
ignorées, refusées. Chaque notice modifiée a son entrée de journal (avant, après, lot) ; le lot a la sienne (portée
exacte, nombre, champs). Les étiquettes héritées d'une série ne sont jamais touchées : on modifie les **propres**.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from biblyo.core import audit
from biblyo.core.db import Database
from biblyo.core.errors import FormErrors
from biblyo.core.i18n import _
from biblyo.core.ids import new_public_id
from biblyo.core.text import normalize, split_terms
from biblyo.modules.catalogue import forms, heritage
from biblyo.modules.catalogue.models import DocumentType, Section, Series, Tag, Work, WorkSeries, WorkTag
from biblyo.modules.catalogue.rules import AUDIENCES, format_volume

TAG_FIELDS: dict[str, tuple[str, str]] = {  # champ → (type d'étiquette, libellé)
    "categories": ("category", _("Catégories")),
    "genres": ("genre", _("Genres")),
    "mots_cles": ("keyword", _("Mots-clés")),
}
MODES: dict[str, str] = {
    "": _("Ne pas modifier"),
    "ajouter": _("Ajouter"),
    "remplacer": _("Remplacer"),
    "retirer": _("Retirer"),
}
LABELS = {
    "public": _("Public"),
    "section": _("Section"),
    "type": _("Type de document"),
    **{key: label for key, (_kind, label) in TAG_FIELDS.items()},
}
MAX_TERMS = 30


@dataclass(frozen=True)
class Request:
    """Ce que le formulaire de lot demande, champ par champ : (mode, valeur)."""

    audience: tuple[str, str] = ("", "")
    section: tuple[str, str] = ("", "")
    doc_type: tuple[str, str] = ("", "")
    tags: dict[str, tuple[str, tuple[str, ...]]] = field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        return not (self.audience[0] or self.section[0] or self.doc_type[0] or any(m for m, _v in self.tags.values()))

    def fields(self) -> list[str]:
        found = [
            name
            for name, (mode, _v) in (("public", self.audience), ("section", self.section), ("type", self.doc_type))
            if mode
        ]
        return found + [name for name, (mode, _v) in self.tags.items() if mode]

    def hidden(self) -> list[tuple[str, str]]:
        """Les mêmes demandes, pour l'écran de confirmation."""
        found = [
            ("public_mode", self.audience[0]),
            ("public", self.audience[1]),
            ("section_mode", self.section[0]),
            ("section", self.section[1]),
            ("type_mode", self.doc_type[0]),
            ("type", self.doc_type[1]),
        ]
        for name, (mode, values) in self.tags.items():
            found.append((f"{name}_mode", mode))
            found.append((name, ", ".join(values)))
        return found


def read_request(session: Session, form: FormData) -> Request:
    """Lit et valide le formulaire. Un mode sans valeur est une erreur : rien n'est jamais effacé par un champ vide."""
    errors: dict[str, str] = {}
    audience_mode = forms.first(form, "public_mode")
    audience = forms.first(form, "public")
    if audience_mode not in ("", "remplacer"):
        audience_mode = ""
    if audience_mode and audience not in AUDIENCES:
        errors["public"] = _("Choisissez le public à donner.")
    section_mode = forms.first(form, "section_mode")
    section = forms.first(form, "section")
    if section_mode not in ("", "remplacer", "retirer"):
        section_mode = ""
    if section_mode == "remplacer" and (
        not section.isdigit()
        or session.get(Section, int(section)) is None
        or not session.get(Section, int(section)).is_active  # type: ignore[union-attr]
    ):
        errors["section"] = _("Choisissez la section à donner.")
    type_mode = forms.first(form, "type_mode")
    doc_type = forms.first(form, "type")
    if type_mode not in ("", "remplacer"):
        type_mode = ""
    if type_mode and (
        not doc_type.isdigit()
        or session.get(DocumentType, int(doc_type)) is None
        or not session.get(DocumentType, int(doc_type)).is_active  # type: ignore[union-attr]
    ):
        errors["type"] = _("Choisissez le type de document à donner.")
    tags: dict[str, tuple[str, tuple[str, ...]]] = {}
    for name in TAG_FIELDS:
        mode = forms.first(form, f"{name}_mode")
        if mode not in ("ajouter", "remplacer", "retirer"):
            mode = ""
        values = tuple(split_terms(", ".join([*forms.strings(form, name), *forms.strings(form, f"{name}_choix")])))
        if mode and not values:
            errors[name] = _("Indiquez au moins une valeur : un champ vide n’efface rien.")
        if len(values) > MAX_TERMS:
            errors[name] = _("Trop de valeurs à la fois.")
        tags[name] = (mode, values)
    result = Request((audience_mode, audience), (section_mode, section), (type_mode, doc_type), tags)
    if not errors and result.is_empty:
        errors["lot"] = _("Choisissez au moins une modification.")
    if errors:
        raise FormErrors(errors)
    return result


# --- Plan -------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Change:
    field: str
    label: str
    before: str
    after: str


@dataclass(frozen=True)
class Item:
    work_id: int
    title: str
    series: str
    volume: str
    version: int
    state: str  # change, same, refused
    changes: tuple[Change, ...] = ()
    notes: tuple[str, ...] = ()  # exceptions et conflits, dits en clair
    reason: str = ""


@dataclass(frozen=True)
class SeriesScope:
    series_id: int
    title: str
    selected: int
    total: int

    @property
    def others(self) -> int:
        return self.total - self.selected


@dataclass(frozen=True)
class Plan:
    request: Request
    items: tuple[Item, ...]
    series: tuple[SeriesScope, ...]
    fingerprint: str

    @property
    def changes(self) -> tuple[Item, ...]:
        return tuple(item for item in self.items if item.state == "change")

    @property
    def same(self) -> tuple[Item, ...]:
        return tuple(item for item in self.items if item.state == "same")

    @property
    def refused(self) -> tuple[Item, ...]:
        return tuple(item for item in self.items if item.state == "refused")

    @property
    def with_notes(self) -> tuple[Item, ...]:
        return tuple(item for item in self.items if item.notes)

    @property
    def single_series(self) -> SeriesScope | None:
        return self.series[0] if len(self.series) == 1 else None

    @property
    def versions_text(self) -> str:
        """Les versions vues à l'aperçu, en un seul champ caché : « notice:version,… »."""
        return ",".join(f"{item.work_id}:{item.version}" for item in self.changes)


def _names(session: Session, model: type, ids: set[int], column: str = "label") -> dict[int, str]:
    if not ids:
        return {}
    return dict(session.execute(select(model.id, getattr(model, column)).where(model.id.in_(ids))).all())  # type: ignore[attr-defined]


def _tags_of(session: Session, work_ids: Sequence[int]) -> dict[int, dict[str, dict[str, bool]]]:
    """Œuvre → type → {libellé : hérité}."""
    found: dict[int, dict[str, dict[str, bool]]] = defaultdict(lambda: defaultdict(dict))
    for start in range(0, len(work_ids), 500):
        chunk = list(work_ids[start : start + 500])
        for work_id, kind, label, inherited in session.execute(
            select(WorkTag.work_id, Tag.kind, Tag.label, WorkTag.inherited)
            .join(Tag, Tag.id == WorkTag.tag_id)
            .where(WorkTag.work_id.in_(chunk))
        ):
            found[work_id][kind][label] = bool(inherited)
    return found


def _join(labels: Sequence[str]) -> str:
    return ", ".join(labels) if labels else "—"


def plan(session: Session, work_ids: Sequence[int], request: Request) -> Plan:
    """Ce que le lot ferait, notice par notice, sans rien écrire. Lectures groupées : quelques requêtes en tout."""
    ids = list(dict.fromkeys(work_ids))
    works: dict[int, Work] = {}
    for start in range(0, len(ids), 500):
        works.update({w.id: w for w in session.scalars(select(Work).where(Work.id.in_(ids[start : start + 500])))})
    links: dict[int, tuple[int, str, str | None, str]] = {}
    for start in range(0, len(ids), 500):
        for work_id, series_id, title, audience, number, label in session.execute(
            select(
                WorkSeries.work_id,
                Series.id,
                Series.title,
                Series.audience,
                WorkSeries.volume_number,
                WorkSeries.volume_label,
            )
            .join(Series, Series.id == WorkSeries.series_id)
            .where(WorkSeries.work_id.in_(ids[start : start + 500]), WorkSeries.is_primary == True)  # noqa: E712
        ):
            links[work_id] = (series_id, title, audience, format_volume(number, label))
    tags = _tags_of(session, ids)
    sections = _names(
        session,
        Section,
        {w.section_id for w in works.values() if w.section_id}
        | ({int(request.section[1])} if request.section[1].isdigit() else set()),
    )
    types = _names(
        session,
        DocumentType,
        {w.document_type_id for w in works.values()}
        | ({int(request.doc_type[1])} if request.doc_type[1].isdigit() else set()),
    )
    asked = {normalize(label) for _mode, values in request.tags.values() for label in values}
    existing = (
        {
            (kind, key)
            for kind, key in session.execute(select(Tag.kind, Tag.label_norm).where(Tag.label_norm.in_(asked)))
        }
        if asked
        else set()
    )
    items: list[Item] = []
    for work_id in ids:
        work = works.get(work_id)
        if work is None:
            continue
        _series_id, series_title, series_audience, volume = links.get(work_id, (0, "", None, ""))
        if work.status != "active":
            reason = _("Notice archivée : réactivez-la avant de la modifier.")
            items.append(Item(work_id, work.title, series_title, volume, work.version, "refused", reason=reason))
            continue
        changes: list[Change] = []
        notes: list[str] = []
        mode, value = request.audience
        if mode:
            before = AUDIENCES.get(work.audience or "", _("Non renseigné"))
            after = AUDIENCES[value]
            if work.audience_inherited and value != work.audience:
                notes.append(
                    _("Public hérité de la série « {serie} » : deviendra une exception propre à ce tome.").format(
                        serie=series_title
                    )
                )
            elif not work.audience_inherited and series_audience == value and work.audience != value:
                notes.append(
                    _("Même public que la série « {serie} » : il en sera désormais hérité.").format(serie=series_title)
                )
            if (work.audience or "") != value:
                changes.append(Change("public", LABELS["public"], before, after))
        mode, value = request.section
        if mode:
            after_id = int(value) if mode == "remplacer" else None
            if work.section_id != after_id:
                changes.append(
                    Change(
                        "section",
                        LABELS["section"],
                        sections.get(work.section_id or 0, "—"),
                        sections.get(after_id or 0, "—"),
                    )
                )
        mode, value = request.doc_type
        if mode and work.document_type_id != int(value):
            changes.append(
                Change("type", LABELS["type"], types.get(work.document_type_id, "—"), types.get(int(value), "—"))
            )
            notes.append(_("Le type change : la complétude de la notice sera recalculée selon son profil."))
        for name, (mode, values) in request.tags.items():
            if not mode:
                continue
            kind, label = TAG_FIELDS[name]
            current = tags.get(work_id, {}).get(kind, {})
            own = [tag for tag, inherited in current.items() if not inherited]
            inherited = [tag for tag, flag in current.items() if flag]
            own_keys = {normalize(tag): tag for tag in own}
            wanted = list(values)
            if mode == "ajouter":
                after_own = own + [tag for tag in wanted if normalize(tag) not in own_keys]
            elif mode == "retirer":
                drop = {normalize(tag) for tag in wanted}
                after_own = [tag for tag in own if normalize(tag) not in drop]
                for tag in inherited:
                    if normalize(tag) in drop:
                        notes.append(
                            _("« {tag} » reste : elle est héritée de la série « {serie} ».").format(
                                tag=tag, serie=series_title
                            )
                        )
            else:
                after_own = list(dict.fromkeys(wanted))
                if inherited:
                    notes.append(
                        _("{champ} héritées de la série gardées : {liste}.").format(
                            champ=label, liste=", ".join(inherited)
                        )
                    )
            new_tags = [
                tag for tag in after_own if (kind, normalize(tag)) not in existing and normalize(tag) not in own_keys
            ]
            if new_tags and mode != "retirer":
                notes.append(_("Nouvelle(s) étiquette(s) créée(s) : {liste}.").format(liste=", ".join(new_tags)))
            if sorted(map(normalize, after_own)) != sorted(map(normalize, own)):
                changes.append(
                    Change(name, label, _join(sorted(own, key=normalize)), _join(sorted(after_own, key=normalize)))
                )
        state = "change" if changes else "same"
        items.append(Item(work_id, work.title, series_title, volume, work.version, state, tuple(changes), tuple(notes)))
    scopes: dict[int, list[int]] = defaultdict(list)
    for work_id in ids:
        if work_id in links:
            scopes[links[work_id][0]].append(work_id)
    counts: dict[int, int] = defaultdict(int)
    if scopes:
        for (series_id,) in session.execute(
            select(WorkSeries.series_id).where(WorkSeries.series_id.in_(scopes), WorkSeries.is_primary == True)  # noqa: E712
        ):
            counts[series_id] += 1
    series = tuple(
        sorted(
            (
                SeriesScope(series_id, links[members[0]][1], len(members), counts[series_id])
                for series_id, members in scopes.items()
            ),
            key=lambda scope: normalize(scope.title),
        )
    )
    digest = hashlib.sha256(
        json.dumps([(item.work_id, item.version, item.state) for item in items]).encode()
    ).hexdigest()[:24]
    return Plan(request, tuple(items), series, digest)


# --- Application ------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Report:
    batch_id: str
    done: tuple[Item, ...]
    same: tuple[Item, ...]
    refused: tuple[Item, ...]


def apply(
    database: Database,
    work_ids: Sequence[int],
    request: Request,
    versions: dict[int, int],
    *,
    scope: str,
    criteria: str,
    user_id: int | None,
) -> Report:
    """Applique le lot dans une seule transaction. Une notice modifiée depuis l'aperçu (sa version a changé) ou
    archivée entre-temps est **refusée et signalée**, jamais écrasée ; les autres sont modifiées."""
    from biblyo.modules.catalogue import service

    batch_id = new_public_id()
    with database.session(write=True) as session:
        current = plan(session, work_ids, request)
        done: list[Item] = []
        refused = list(current.refused)
        same = list(current.same)
        for item in current.changes:
            seen = versions.get(item.work_id)
            if seen is None or seen != item.version:
                refused.append(
                    Item(
                        item.work_id,
                        item.title,
                        item.series,
                        item.volume,
                        item.version,
                        "refused",
                        item.changes,
                        item.notes,
                        _("Modifiée par ailleurs depuis l’aperçu : rien n’a été changé sur cette notice."),
                    )
                )
                continue
            work = session.get(Work, item.work_id)
            assert work is not None
            for change in item.changes:
                if change.field == "public":
                    work.audience = request.audience[1]
                    work.audience_inherited = False
                    heritage.sync_works(session, [work.id])  # même public que la série : de nouveau hérité
                elif change.field == "section":
                    work.section_id = int(request.section[1]) if request.section[0] == "remplacer" else None
                elif change.field == "type":
                    work.document_type_id = int(request.doc_type[1])
                elif change.field in TAG_FIELDS:
                    kind = TAG_FIELDS[change.field][0]
                    mode, values = request.tags[change.field]
                    own = list(
                        session.scalars(
                            select(Tag.label)
                            .join(WorkTag, WorkTag.tag_id == Tag.id)
                            .where(WorkTag.work_id == work.id, Tag.kind == kind, WorkTag.inherited == False)  # noqa: E712
                        )
                    )
                    keys = {normalize(tag) for tag in own}
                    if mode == "ajouter":
                        labels = own + [tag for tag in values if normalize(tag) not in keys]
                    elif mode == "retirer":
                        drop = {normalize(tag) for tag in values}
                        labels = [tag for tag in own if normalize(tag) not in drop]
                    else:
                        labels = list(values)
                    heritage.write_own_tags(session, work.id, kind, labels)
            service.touch_and_refresh(session, work, user_id)
            audit.record(
                session,
                "work.batch",
                "work",
                work.id,
                user_id=user_id,
                details={
                    "lot": batch_id,
                    "champs": {c.field: {"avant": c.before, "apres": c.after} for c in item.changes},
                },
            )
            done.append(item)
        audit.record(
            session,
            "catalogue.batch",
            "work",
            None,
            user_id=user_id,
            details={
                "lot": batch_id,
                "portee": scope,
                "criteres": criteria[:500],
                "notices": len(current.items),
                "modifiees": [item.work_id for item in done],
                "inchangees": len(same),
                "refusees": [item.work_id for item in refused],
                "champs": request.fields(),
            },
        )
        return Report(batch_id, tuple(done), tuple(same), tuple(refused))
