# SPDX-License-Identifier: EUPL-1.2
"""Métadonnées avancées d'une notice (lot L10) : dates bibliographiques, identifiants, complétude.

**Une seule logique d'enregistrement.** Les formulaires de la fiche, l'assistant et l'enrichissement passent tous par
ces fonctions (dates, identifiants) ou par celles de `service` (identité, série, publication, contenu). Chaque écriture
se termine par `service.after_change`, qui recalcule la complétude dans la même transaction.

**Les anciens champs restent la vérité de leurs anciens écrans.** `editions.publication_year`/`publication_date` et
`copies.acquired_on` sont reflétés par une ligne de date (`legacy_field`) : modifier l'un met l'autre à jour, dans la
même transaction, dans les deux sens. Les deux interfaces montrent toujours la même chose.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from biblyo.core import audit
from biblyo.core.clock import now_iso
from biblyo.core.db import Database
from biblyo.core.errors import BusinessError, FormErrors
from biblyo.core.i18n import _
from biblyo.modules.catalogue import bibliodates, completeness, documents
from biblyo.modules.catalogue.models import (
    BibliographicDate,
    Copy,
    DocumentType,
    Edition,
    EditionContributor,
    EditionIdentifier,
    EditionIdentifierStatus,
    Tag,
    Work,
    WorkContributor,
    WorkSeries,
    WorkTag,
)
from biblyo.modules.catalogue.rules import ACTIVE_COPY_EXCLUDED, COPY_STATUSES, code_of

MAX_NOTE = 500
MAX_LABEL = 80


# === Dates ============================================================================================================
@dataclass(frozen=True)
class DateInput:
    kind: str
    precision: str = "year"
    year: str = ""
    month: str = ""
    day: str = ""
    quarter: str = ""
    end_year: str = ""
    text: str = ""
    qualifier: str = "exact"
    custom_label: str = ""
    legal_deposit_basis: str = ""
    source: str = ""
    note: str = ""


def _clean(value: str | None, limit: int) -> str | None:
    text = " ".join((value or "").split())
    return text[:limit] or None


def parse_date_input(data: DateInput, scope: str) -> tuple[bibliodates.DateValue | None, dict[str, str]]:
    """La date analysée et les erreurs, par champ. Le type doit être admis sur l'entité."""
    errors: dict[str, str] = {}
    if data.kind not in bibliodates.KINDS:
        errors["type_date"] = _("Choisissez le type de date.")
    elif bibliodates.scope_of(data.kind) not in (scope, "any"):
        where = bibliodates.SCOPES[bibliodates.scope_of(data.kind)]
        errors["type_date"] = _("Cette date concerne : {entite}. Ajoutez-la à cet endroit.").format(entite=where)
    if data.kind == "other" and not _clean(data.custom_label, MAX_LABEL):
        errors["libelle_date"] = _("Nommez cette date (par exemple « Date de traduction »).")
    if data.kind == "legal_deposit" and data.legal_deposit_basis not in bibliodates.LEGAL_DEPOSIT_BASES:
        errors["base_depot"] = _("Précisez : mention imprimée sur l’ouvrage, ou dépôt vérifié.")
    if len(data.source) > bibliodates.MAX_SOURCE:
        errors["source_date"] = _("La source est trop longue.")
    value = None
    try:
        value = bibliodates.build(
            data.precision,
            year=data.year,
            month=data.month,
            day=data.day,
            quarter=data.quarter,
            end_year=data.end_year,
            text=data.text,
            qualifier=data.qualifier,
        )
    except bibliodates.InvalidDate as error:
        errors["valeur_date"] = str(error)
    return value, errors


def _owner_work(session: Session, scope: str, owner_id: int) -> Work:
    if scope == "work":
        work = session.get(Work, owner_id)
    elif scope == "edition":
        edition = session.get(Edition, owner_id)
        work = session.get(Work, edition.work_id) if edition else None
    else:
        copy = session.get(Copy, owner_id)
        edition = session.get(Edition, copy.edition_id) if copy else None
        work = session.get(Work, edition.work_id) if edition else None
    if work is None:
        raise BusinessError(_("Cette fiche n’existe plus."))
    return work


def _fill(row: BibliographicDate, value: bibliodates.DateValue, data: DateInput) -> None:
    row.precision = value.precision
    row.start_date = value.start
    row.end_date = value.end
    row.qualifier = value.qualifier
    row.display = value.display
    row.custom_label = _clean(data.custom_label, MAX_LABEL) if data.kind == "other" else None
    row.legal_deposit_basis = data.legal_deposit_basis if data.kind == "legal_deposit" else None
    row.source = _clean(data.source, bibliodates.MAX_SOURCE)
    row.note = _clean(data.note, MAX_NOTE)


def _value_of(row: BibliographicDate) -> bibliodates.DateValue:
    return bibliodates.DateValue(row.precision, row.start_date, row.end_date, row.qualifier, row.display)


def _push_legacy(
    session: Session, row: BibliographicDate | None, *, edition_id: int | None = None, copy_id: int | None = None
) -> None:
    """Reporte une ligne reflet vers son ancien champ (ou l'efface si la ligne disparaît)."""
    if edition_id is not None:
        edition = session.get(Edition, edition_id)
        if edition is None:
            return
        if row is None:
            edition.publication_year, edition.publication_date = None, None
        else:
            edition.publication_year, edition.publication_date = bibliodates.to_legacy(_value_of(row))
    if copy_id is not None:
        copy = session.get(Copy, copy_id)
        if copy is not None:
            copy.acquired_on = bibliodates.acquisition_to_legacy(_value_of(row)) if row is not None else None


def add_date(database: Database, scope: str, owner_id: int, data: DateInput, user_id: int | None) -> int:
    """Ajoute une date à une œuvre, une édition ou un exemplaire. Renvoie l'œuvre. Plusieurs dates du même type sont
    admises. La première date de publication d'une édition (ou d'acquisition d'un exemplaire) reflète l'ancien champ."""
    from biblyo.modules.catalogue import service

    if scope not in bibliodates.SCOPES:
        raise BusinessError(_("Cette fiche n’existe pas."))
    value, errors = parse_date_input(data, scope)
    if errors or value is None:
        raise FormErrors(errors)
    with database.session(write=True) as session:
        work = _owner_work(session, scope, owner_id)
        moment = now_iso()
        row = BibliographicDate(
            work_id=owner_id if scope == "work" else None,
            edition_id=owner_id if scope == "edition" else None,
            copy_id=owner_id if scope == "copy" else None,
            kind=data.kind,
            origin="manual",
            version=1,
            created_at=moment,
            created_by=user_id,
            updated_at=moment,
            updated_by=user_id,
        )
        _fill(row, value, data)
        mirrored = _mirror_field(scope, data.kind)
        if mirrored and _mirror(session, scope, owner_id, mirrored) is None:
            row.legacy_field = mirrored
        session.add(row)
        session.flush()
        if row.legacy_field:
            _push_legacy(session, row, **{f"{scope}_id": owner_id})
        audit.record(
            session,
            "catalogue.date.add",
            "work",
            work.id,
            user_id=user_id,
            details={"date": row.id, "type": row.kind, "valeur": row.display, "entite": scope},
        )
        service.touch_and_refresh(session, work, user_id)
        return work.id


def _mirror_field(scope: str, kind: str) -> str | None:
    if scope == "edition" and kind == "publication":
        return "publication"
    if scope == "copy" and kind == "acquisition":
        return "acquired_on"
    return None


def _mirror(session: Session, scope: str, owner_id: int, legacy_field: str) -> BibliographicDate | None:
    column = BibliographicDate.edition_id if scope == "edition" else BibliographicDate.copy_id
    return session.scalar(
        select(BibliographicDate).where(column == owner_id, BibliographicDate.legacy_field == legacy_field)
    )


def _get_date(session: Session, date_id: int) -> BibliographicDate:
    row = session.get(BibliographicDate, date_id)
    if row is None:
        raise BusinessError(_("Cette date n’existe plus."))
    return row


def _scope_of_row(row: BibliographicDate) -> tuple[str, int]:
    if row.work_id is not None:
        return "work", row.work_id
    if row.edition_id is not None:
        return "edition", row.edition_id
    assert row.copy_id is not None
    return "copy", row.copy_id


def update_date(
    database: Database, date_id: int, data: DateInput, expected_version: int | None, user_id: int | None
) -> int:
    from biblyo.modules.catalogue import service

    with database.session(write=True) as session:
        row = _get_date(session, date_id)
        if expected_version is not None and row.version != expected_version:
            raise service.ConflictError(service.CONFLICT_MESSAGE)
        scope, owner_id = _scope_of_row(row)
        if data.kind != row.kind and row.legacy_field:
            raise FormErrors(
                {"type_date": _("Cette date reflète le champ « Année » de l’édition : son type ne change pas.")}
            )
        value, errors = parse_date_input(data, scope)
        if errors or value is None:
            raise FormErrors(errors)
        before = row.display
        row.kind = data.kind
        _fill(row, value, data)
        if row.origin == "legacy":
            row.origin = "manual"  # corrigée à la main : sa provenance d'origine reste dans le journal
        row.version += 1
        row.updated_at = now_iso()
        row.updated_by = user_id
        session.flush()
        if row.legacy_field:
            _push_legacy(session, row, **{f"{scope}_id": owner_id})
        work = _owner_work(session, scope, owner_id)
        audit.record(
            session,
            "catalogue.date.update",
            "work",
            work.id,
            user_id=user_id,
            details={"date": row.id, "avant": before, "apres": row.display},
        )
        service.touch_and_refresh(session, work, user_id)
        return work.id


def delete_date(database: Database, date_id: int, user_id: int | None) -> int:
    from biblyo.modules.catalogue import service

    with database.session(write=True) as session:
        row = _get_date(session, date_id)
        scope, owner_id = _scope_of_row(row)
        work = _owner_work(session, scope, owner_id)
        legacy = row.legacy_field
        details = {"date": row.id, "type": row.kind, "valeur": row.display, "origine": row.origin}
        session.delete(row)
        session.flush()
        if legacy:
            # Une autre date du même type, s'il y en a, prend le relais de l'ancien champ.
            kind = "publication" if legacy == "publication" else "acquisition"
            column = BibliographicDate.edition_id if scope == "edition" else BibliographicDate.copy_id
            successor = session.scalar(
                select(BibliographicDate)
                .where(column == owner_id, BibliographicDate.kind == kind)
                .order_by(BibliographicDate.start_date, BibliographicDate.id)
            )
            if successor is not None:
                successor.legacy_field = legacy
                session.flush()
            _push_legacy(session, successor, **{f"{scope}_id": owner_id})
        audit.record(session, "catalogue.date.delete", "work", work.id, user_id=user_id, details=details)
        service.touch_and_refresh(session, work, user_id)
        return work.id


def sync_edition_publication(session: Session, edition: Edition, user_id: int | None, origin: str = "manual") -> None:
    """Après une écriture des anciens champs « Année » et « Date de publication » : la ligne reflet suit."""
    row = _mirror(session, "edition", edition.id, "publication")
    value = bibliodates.from_legacy(edition.publication_year, edition.publication_date)
    if value is None:
        if row is not None:
            session.delete(row)
        return
    moment = now_iso()
    if row is None:
        session.add(
            BibliographicDate(
                edition_id=edition.id,
                kind="publication",
                precision=value.precision,
                start_date=value.start,
                end_date=value.end,
                qualifier=value.qualifier,
                display=value.display,
                origin=origin,
                legacy_field="publication",
                version=1,
                created_at=moment,
                created_by=user_id,
                updated_at=moment,
                updated_by=user_id,
            )
        )
        return
    if bibliodates.to_legacy(_value_of(row)) == (edition.publication_year, edition.publication_date):
        return  # rien n'a changé : la date détaillée (qualificatif, source) reste telle quelle
    row.precision, row.start_date, row.end_date = value.precision, value.start, value.end
    row.qualifier, row.display = value.qualifier, value.display
    row.version += 1
    row.updated_at, row.updated_by = moment, user_id


def sync_copy_acquisition(session: Session, copy: Copy, user_id: int | None, origin: str = "manual") -> None:
    """Après une écriture de `copies.acquired_on` (fiche d'exemplaire) : la ligne reflet suit."""
    row = _mirror(session, "copy", copy.id, "acquired_on")
    value = bibliodates.acquisition_from_legacy(copy.acquired_on)
    if value is None:
        if row is not None and bibliodates.acquisition_to_legacy(_value_of(row)) is not None:
            session.delete(row)  # une date approximative, que l'ancien champ ne sait pas dire, reste
        return
    moment = now_iso()
    if row is None:
        session.add(
            BibliographicDate(
                copy_id=copy.id,
                kind="acquisition",
                precision=value.precision,
                start_date=value.start,
                end_date=value.end,
                qualifier=value.qualifier,
                display=value.display,
                origin=origin,
                legacy_field="acquired_on",
                version=1,
                created_at=moment,
                created_by=user_id,
                updated_at=moment,
                updated_by=user_id,
            )
        )
        return
    if bibliodates.acquisition_to_legacy(_value_of(row)) == copy.acquired_on:
        return
    row.precision, row.start_date, row.end_date = value.precision, value.start, value.end
    row.qualifier, row.display = value.qualifier, value.display
    row.version += 1
    row.updated_at, row.updated_by = moment, user_id


def record_enriched_publication(session: Session, edition: Edition, source_code: str, reference: str) -> None:
    """Un enrichissement confirmé a écrit l'année : la date reflet en garde la provenance (BnF, Sudoc)."""
    row = _mirror(session, "edition", edition.id, "publication")
    if row is None:
        return
    origin = source_code if source_code in ("bnf", "sudoc") else "enrichment"
    row.origin = origin
    row.source = _clean(reference, bibliodates.MAX_SOURCE)


@dataclass(frozen=True)
class DateView:
    id: int
    kind: str
    label: str
    display: str
    precision_label: str
    qualifier: str
    is_uncertain: bool
    basis_label: str
    source: str
    note: str
    origin_label: str
    is_legacy_mirror: bool
    version: int
    scope: str
    owner_id: int
    owner_label: str
    start: str | None
    form: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ChronologyGroup:
    kind: str
    label: str
    dates: tuple[DateView, ...]


@dataclass(frozen=True)
class Chronology:
    """Les dates d'une notice : celles de l'œuvre, de ses éditions et de ses exemplaires, regroupées par type."""

    groups: tuple[ChronologyGroup, ...]
    editions: tuple[tuple[int, str], ...]  # entités où l'on peut ajouter une date : (id, libellé)
    copies: tuple[tuple[int, str], ...]

    @property
    def count(self) -> int:
        return sum(len(group.dates) for group in self.groups)


def chronology(session: Session, work_id: int) -> Chronology:
    editions = list(
        session.execute(
            select(Edition.id, Edition.is_primary, Edition.publication_year)
            .where(Edition.work_id == work_id)
            .order_by(Edition.is_primary.desc(), Edition.id)
        )
    )
    edition_ids = [row[0] for row in editions]
    edition_labels = {
        row[0]: (_("Édition principale") if row[1] else _("Édition {n}").format(n=index + 1))
        for index, row in enumerate(editions)
    }
    copies = list(
        session.execute(
            select(Copy.id, Copy.barcode, Copy.inventory_number)
            .where(Copy.edition_id.in_(edition_ids))
            .order_by(Copy.id)
        )
    )
    copy_labels = {row[0]: _("Exemplaire {code}").format(code=code_of(row[1], row[2])) for row in copies}
    rows = list(
        session.scalars(
            select(BibliographicDate)
            .where(
                (BibliographicDate.work_id == work_id)
                | BibliographicDate.edition_id.in_(edition_ids)
                | BibliographicDate.copy_id.in_(list(copy_labels))
            )
            .order_by(BibliographicDate.start_date, BibliographicDate.id)
        )
    )
    grouped: dict[str, list[DateView]] = defaultdict(list)
    for row in rows:
        scope, owner_id = _scope_of_row(row)
        owner_label = (
            _("Œuvre")
            if scope == "work"
            else edition_labels.get(owner_id, "")
            if scope == "edition"
            else copy_labels.get(owner_id, "")
        )
        value = _value_of(row)
        form = bibliodates.parts_of(value) | {
            "type_date": row.kind,
            "libelle_date": row.custom_label or "",
            "base_depot": row.legal_deposit_basis or "",
            "source_date": row.source or "",
            "note_date": row.note or "",
        }
        grouped[row.kind].append(
            DateView(
                id=row.id,
                kind=row.kind,
                label=bibliodates.label_of(row.kind, row.custom_label),
                display=row.display,
                precision_label=str(bibliodates.PRECISIONS.get(row.precision, "")),
                qualifier=row.qualifier,
                is_uncertain=value.is_uncertain,
                basis_label=str(bibliodates.LEGAL_DEPOSIT_BASES.get(row.legal_deposit_basis or "", "")),
                source=row.source or "",
                note=row.note or "",
                origin_label=str(bibliodates.ORIGINS.get(row.origin, row.origin)),
                is_legacy_mirror=row.legacy_field is not None,
                version=row.version,
                scope=scope,
                owner_id=owner_id,
                owner_label=str(owner_label),
                start=row.start_date,
                form=form,
            )
        )
    groups = tuple(
        ChronologyGroup(kind, str(bibliodates.KINDS[kind][0]), tuple(grouped[kind]))
        for kind in bibliodates.GROUP_ORDER
        if grouped.get(kind)
    )
    return Chronology(
        groups,
        tuple((edition_id, str(edition_labels[edition_id])) for edition_id in edition_ids),
        tuple((copy_id, str(label)) for copy_id, label in copy_labels.items()),
    )


# === Identifiants =====================================================================================================
@dataclass(frozen=True)
class IdentifierInput:
    family: str
    value: str
    label: str = ""
    note: str = ""


def profile_of(session: Session, work: Work) -> str:
    return session.scalar(select(DocumentType.profile).where(DocumentType.id == work.document_type_id)) or "book"


def add_identifier(database: Database, edition_id: int, data: IdentifierInput, user_id: int | None) -> int:
    """Ajoute un identifiant à une édition : clé de contrôle vérifiée, jamais corrigée. Une valeur déjà présente
    n'est pas dupliquée. Renvoie l'œuvre."""
    from biblyo.modules.catalogue import service

    errors: dict[str, str] = {}
    if data.family not in documents.INPUT_SCHEMES:
        errors["famille"] = _("Choisissez le type d’identifiant.")
    label = _clean(data.label, MAX_LABEL)
    if data.family == "other" and not label:
        errors["libelle_identifiant"] = _("Nommez ce type d’identifiant (par exemple « Numéro d’éditeur »).")
    parsed = None
    if not errors:
        try:
            parsed = documents.parse(data.family, data.value)
        except documents.InvalidIdentifier as error:
            errors["valeur_identifiant"] = str(error)
    if errors or parsed is None:
        raise FormErrors(errors)
    with database.session(write=True) as session:
        edition = session.get(Edition, edition_id)
        if edition is None:
            raise BusinessError(_("Cette édition n’existe plus."))
        work = session.get(Work, edition.work_id)
        assert work is not None
        moment = now_iso()
        added = []
        for scheme, value in parsed.values:
            exists = session.scalar(
                select(EditionIdentifier.id).where(
                    EditionIdentifier.edition_id == edition_id,
                    EditionIdentifier.scheme == scheme,
                    EditionIdentifier.value == value,
                )
            )
            if exists:
                continue
            session.add(
                EditionIdentifier(
                    edition_id=edition_id,
                    scheme=scheme,
                    value=value,
                    label=label if scheme == "other" else None,
                    note=_clean(data.note, MAX_NOTE),
                    origin="manual",
                    created_at=moment,
                    created_by=user_id,
                )
            )
            added.append(value)
        if not added:
            raise FormErrors({"valeur_identifiant": _("Cet identifiant est déjà enregistré pour cette édition.")})
        status_family = parsed.family if parsed.family in documents.FAMILIES else None
        if status_family:  # une valeur saisie remplace « recherche à effectuer » ou « aucun attribué »
            session.execute(
                delete(EditionIdentifierStatus).where(
                    EditionIdentifierStatus.edition_id == edition_id, EditionIdentifierStatus.family == status_family
                )
            )
        audit.record(
            session,
            "catalogue.identifier.add",
            "work",
            work.id,
            user_id=user_id,
            details={"edition": edition_id, "type": parsed.family, "valeurs": added},
        )
        service.touch_and_refresh(session, work, user_id)
        return work.id


def remove_identifier(database: Database, identifier_id: int, user_id: int | None) -> int:
    """Retire un identifiant ; un ISBN se retire sous ses deux formes."""
    from biblyo.modules.catalogue import service

    with database.session(write=True) as session:
        row = session.get(EditionIdentifier, identifier_id)
        if row is None:
            raise BusinessError(_("Cet identifiant n’existe plus."))
        edition = session.get(Edition, row.edition_id)
        assert edition is not None
        work = session.get(Work, edition.work_id)
        assert work is not None
        removed = [row.value]
        if row.scheme in ("isbn13", "isbn10"):
            from biblyo.core.isbn import parse_isbn

            isbn = parse_isbn(row.value)
            twins = {isbn.isbn13, isbn.isbn10} - {None} if isbn else set()
            for twin in session.scalars(
                select(EditionIdentifier).where(
                    EditionIdentifier.edition_id == row.edition_id,
                    EditionIdentifier.scheme.in_(("isbn13", "isbn10")),
                    EditionIdentifier.value.in_(twins),
                    EditionIdentifier.id != row.id,
                )
            ):
                removed.append(twin.value)
                session.delete(twin)
        details = {"edition": row.edition_id, "type": row.scheme, "valeurs": removed}
        session.delete(row)
        session.flush()
        audit.record(session, "catalogue.identifier.remove", "work", work.id, user_id=user_id, details=details)
        service.touch_and_refresh(session, work, user_id)
        return work.id


def set_identifier_status(
    database: Database, edition_id: int, family: str, status: str, note: str, user_id: int | None
) -> int:
    """Pourquoi un identifiant manque. `unknown` efface l'état : « non renseigné »."""
    from biblyo.modules.catalogue import service

    if family not in documents.FAMILIES or status not in documents.STATUSES:
        raise FormErrors({"etat_identifiant": _("Choisissez un état dans la liste.")})
    with database.session(write=True) as session:
        edition = session.get(Edition, edition_id)
        if edition is None:
            raise BusinessError(_("Cette édition n’existe plus."))
        work = session.get(Work, edition.work_id)
        assert work is not None
        row = session.scalar(
            select(EditionIdentifierStatus).where(
                EditionIdentifierStatus.edition_id == edition_id, EditionIdentifierStatus.family == family
            )
        )
        before = row.status if row else "unknown"
        if status == "unknown":
            if row is not None:
                session.delete(row)
        else:
            if row is None:
                row = EditionIdentifierStatus(edition_id=edition_id, family=family, status=status, set_at=now_iso())
                session.add(row)
            row.status = status
            row.note = _clean(note, MAX_NOTE)
            row.set_by = user_id
            row.set_at = now_iso()
        session.flush()
        audit.record(
            session,
            "catalogue.identifier.status",
            "work",
            work.id,
            user_id=user_id,
            details={"edition": edition_id, "famille": family, "avant": before, "apres": status},
        )
        service.touch_and_refresh(session, work, user_id)
        return work.id


@dataclass(frozen=True)
class IdentifierValue:
    id: int
    scheme: str
    scheme_label: str
    value: str
    label: str
    note: str
    origin_label: str


@dataclass(frozen=True)
class IdentifierFamily:
    family: str
    label: str
    state: str  # present, unknown, to_search, none_assigned, not_applicable
    state_label: str
    values: tuple[IdentifierValue, ...]
    is_expected: bool
    explicit: bool  # l'état a été choisi, plutôt que déduit du profil


@dataclass(frozen=True)
class IdentifierPanel:
    edition_id: int
    profile: str
    families: tuple[IdentifierFamily, ...]
    others: tuple[IdentifierValue, ...]  # identifiants « autre », hors familles

    @property
    def relevant(self) -> tuple[IdentifierFamily, ...]:
        return tuple(item for item in self.families if item.state != "not_applicable" or item.explicit)

    @property
    def hidden(self) -> tuple[IdentifierFamily, ...]:
        return tuple(item for item in self.families if item not in self.relevant)


def identifier_panels(session: Session, profile: str, edition_ids: Sequence[int]) -> dict[int, IdentifierPanel]:
    ids = list(edition_ids)
    values: dict[int, list[EditionIdentifier]] = defaultdict(list)
    for row in session.scalars(
        select(EditionIdentifier).where(EditionIdentifier.edition_id.in_(ids)).order_by(EditionIdentifier.id)
    ):
        values[row.edition_id].append(row)
    statuses: dict[int, dict[str, str]] = defaultdict(dict)
    for edition_id, family, status in session.execute(
        select(
            EditionIdentifierStatus.edition_id, EditionIdentifierStatus.family, EditionIdentifierStatus.status
        ).where(EditionIdentifierStatus.edition_id.in_(ids))
    ):
        statuses[edition_id][family] = status
    order = documents.RELEVANT.get(profile, ()) + tuple(
        f for f in documents.FAMILIES if f not in documents.RELEVANT.get(profile, ())
    )
    panels: dict[int, IdentifierPanel] = {}
    for edition_id in ids:
        mine = values.get(edition_id, [])
        families = []
        for family in order:
            found = [row for row in mine if documents.FAMILY_OF.get(row.scheme) == family]
            chosen = statuses[edition_id].get(family)
            state = documents.family_state(family, profile, bool(found), chosen)
            families.append(
                IdentifierFamily(
                    family,
                    str(documents.FAMILIES[family]),
                    state,
                    "" if state == "present" else str(documents.STATUSES.get(state, "")),
                    tuple(_value_view(row) for row in found),
                    family in documents.EXPECTED.get(profile, ()),
                    chosen is not None,
                )
            )
        others = tuple(_value_view(row) for row in mine if row.scheme == "other")
        panels[edition_id] = IdentifierPanel(edition_id, profile, tuple(families), others)
    return panels


def _value_view(row: EditionIdentifier) -> IdentifierValue:
    return IdentifierValue(
        row.id,
        row.scheme,
        row.label if row.scheme == "other" and row.label else str(documents.SCHEMES.get(row.scheme, row.scheme)),
        row.value,
        row.label or "",
        row.note or "",
        str(documents.IDENTIFIER_ORIGINS.get(row.origin or "", _("Provenance non connue"))),
    )


# === Complétude =======================================================================================================
def _uncertain_date(row: BibliographicDate | None) -> bool:
    return row is not None and (row.qualifier != "exact" or row.precision in bibliodates.UNCERTAIN_PRECISIONS)


def completeness_states(session: Session, work: Work) -> tuple[str, dict[str, str], dict[str, str]]:
    """Le profil, l'état de chaque champ et les remarques (« recherche à effectuer »…), pour `completeness.evaluate`.

    Ce qui compte : l'œuvre, son édition principale, et ses exemplaires actifs (ni retirés ni perdus)."""
    profile = profile_of(session, work)
    states: dict[str, str] = {}
    notes: dict[str, str] = {}

    def mark(key: str, ok: bool) -> None:
        states[key] = "filled" if ok else "missing"

    edition = session.scalar(select(Edition).where(Edition.work_id == work.id, Edition.is_primary == True))  # noqa: E712
    mark("language", bool(edition and edition.language and edition.language != "und"))
    mark("audience", bool(work.audience))
    people = session.scalar(select(func.count()).select_from(WorkContributor).where(WorkContributor.work_id == work.id))
    if not people and edition is not None:
        people = session.scalar(
            select(func.count()).select_from(EditionContributor).where(EditionContributor.edition_id == edition.id)
        )
    mark("contributors", bool(people))
    link = session.scalar(select(WorkSeries).where(WorkSeries.work_id == work.id, WorkSeries.is_primary == True))  # noqa: E712
    if link is None:
        states["volume"] = "na"
    else:
        mark("volume", link.volume_number is not None or bool(link.volume_label))
    if profile == "rare_book":
        mark("publisher", bool(edition and (edition.publisher_id or edition.printer)))
    else:
        mark("publisher", bool(edition and edition.publisher_id))
    if edition is not None:
        date = session.scalar(
            select(BibliographicDate)
            .where(BibliographicDate.edition_id == edition.id, BibliographicDate.kind == "publication")
            .order_by(BibliographicDate.legacy_field.is_(None), BibliographicDate.id)
        )
        states["publication_date"] = "uncertain" if _uncertain_date(date) else ("filled" if date else "missing")
        if date is None and edition.publication_year:
            states["publication_date"] = "filled"  # ancien champ seul (avant toute synchronisation)
        mark("place", bool(edition.publication_place))
        mark("issue", bool(edition.issue_number or edition.special_issue))
        mark("pages", bool(edition.page_count))
        mark("collection", bool(edition.collection_id))
        mark("cover", bool(edition.cover_media_id))
        panel = identifier_panels(session, profile, [edition.id])[edition.id]
        expected = [item for item in panel.families if item.is_expected]
        if not expected:
            states["identifier"] = "na"
        elif any(item.state in ("present", "none_assigned") for item in expected):
            states["identifier"] = "filled"
        elif all(item.state == "not_applicable" for item in expected):
            states["identifier"] = "na"
        else:
            states["identifier"] = "missing"
            if any(item.state == "to_search" for item in expected):
                notes["identifier"] = str(documents.STATUSES["to_search"])
    else:
        for key in ("publication_date", "place", "issue", "pages", "collection", "cover", "identifier"):
            states[key] = "missing"
    mark("summary", bool(work.summary))
    mark("notes", bool(work.notes or (edition and (edition.notes or edition.physical_note))))
    categories = session.scalar(
        select(func.count())
        .select_from(WorkTag)
        .join(Tag, Tag.id == WorkTag.tag_id)
        .where(WorkTag.work_id == work.id, Tag.kind == "category")
    )
    mark("categories", bool(categories))
    copies = list(
        session.execute(
            select(Copy.id, Copy.call_number, Copy.acquired_on, Copy.acquisition_note)
            .join(Edition, Edition.id == Copy.edition_id)
            .where(Edition.work_id == work.id, Copy.status.not_in(tuple(ACTIVE_COPY_EXCLUDED)))
        )
    )
    if not copies:
        states["call_number"] = states["acquisition"] = "na"
    else:
        mark("call_number", all(row[1] for row in copies))
        dated = set(
            session.scalars(
                select(BibliographicDate.copy_id).where(
                    BibliographicDate.copy_id.in_([row[0] for row in copies]),
                    BibliographicDate.kind.in_(("acquisition", "accession", "donation")),
                )
            )
        )
        mark("acquisition", all(row[0] in dated or row[2] or row[3] for row in copies))
    return profile, states, notes


def evaluate(session: Session, work: Work) -> completeness.Result:
    profile, states, notes = completeness_states(session, work)
    return completeness.evaluate(profile, states, notes)


def refresh(session: Session, work: Work) -> completeness.Result:
    """Recalcule et range le pourcentage, le nombre de manques et d'incertitudes, et la version des règles."""
    session.flush()
    result = evaluate(session, work)
    work.completeness = result.score
    work.completeness_missing = len(result.missing)
    work.completeness_review = len(result.uncertain)
    work.completeness_rules = completeness.RULES_VERSION
    return result


def refresh_all(database: Database, *, only_outdated: bool = True, batch: int = 200) -> tuple[int, int]:
    """Recalcul explicite (`biblyo catalogue completude`) : les notices calculées avec d'anciennes règles, ou toutes.
    Ne touche ni la version des notices ni leur date de modification. Renvoie (recalculées, modifiées)."""
    done = changed = 0
    with database.session() as session:
        statement = select(Work.id).order_by(Work.id)
        if only_outdated:
            statement = statement.where(Work.completeness_rules < completeness.RULES_VERSION)
        ids = list(session.scalars(statement))
    for start in range(0, len(ids), batch):
        with database.session(write=True) as session:
            for work in session.scalars(select(Work).where(Work.id.in_(ids[start : start + batch]))):
                before = (work.completeness, work.completeness_missing, work.completeness_review)
                refresh(session, work)
                done += 1
                changed += before != (work.completeness, work.completeness_missing, work.completeness_review)
    return done, changed


# === Exemplaires : liste détaillée (pictogrammes) =====================================================================
@dataclass(frozen=True)
class CopyLine:
    id: int
    code: str
    inventory: str
    status: str
    status_label: str
    place: str
    out: bool
    due_on: str | None


def copy_lines(session: Session, work_ids: Iterable[int]) -> dict[int, list[CopyLine]]:
    """Les exemplaires physiques actifs de chaque œuvre (ni retirés ni perdus), avec leur disponibilité."""
    from biblyo.modules.holdings.models import Location
    from biblyo.modules.holdings.repository import on_loan

    ids = list(work_ids)
    rows = list(
        session.execute(
            select(Edition.work_id, Copy, Location.path)
            .join(Copy, Copy.edition_id == Edition.id)
            .outerjoin(Location, Location.id == Copy.location_id)
            .where(Edition.work_id.in_(ids), Copy.status.not_in(tuple(ACTIVE_COPY_EXCLUDED)))
            .order_by(Edition.work_id, Copy.id)
        )
    )
    out = on_loan(session, [copy.id for _work, copy, _path in rows])
    lines: dict[int, list[CopyLine]] = defaultdict(list)
    for work_id, copy, path in rows:
        loan = out.get(copy.id)
        lines[work_id].append(
            CopyLine(
                copy.id,
                code_of(copy.barcode, copy.inventory_number),
                copy.inventory_number,
                copy.status,
                str(COPY_STATUSES.get(copy.status, copy.status)),
                path or "",
                loan is not None,
                loan.due_on if loan is not None else None,
            )
        )
    return lines
