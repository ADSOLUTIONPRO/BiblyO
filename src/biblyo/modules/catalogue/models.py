# SPDX-License-Identifier: EUPL-1.2
"""Catalogue à trois niveaux : œuvre, édition, exemplaire (03-MODELE-DONNEES.md § 3.3, ADR 0003).

La recherche plein texte n'apparaît pas ici : elle est créée par sa révision, et sa présence est exigée par
`core.migrate.REQUIRED_OBJECTS`.
"""

from __future__ import annotations

from sqlalchemy import (
    REAL,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
    type_coerce,
)
from sqlalchemy.orm import Mapped, mapped_column

from biblyo.core.models_base import TABLE_OPTIONS, Base, IntBool

CONTRIBUTOR_ROLE_CHECK = (
    "role IN ('author','scenarist','artist','colorist','illustrator','translator','editor','adapter','other')"
)


PROFILE_CHECK = "profile IN ('book','periodical','rare_book','score','other')"


class DocumentType(Base):
    """Type de document. Son **profil** (révision 0016) dit ce qui s'applique à ses notices : ISBN, ISSN et numéro,
    référence d'un livre ancien, ISMN (`documents.PROFILES`)."""

    __tablename__ = "document_types"
    __table_args__ = (
        UniqueConstraint("code", name="uq_document_types_code"),
        CheckConstraint("is_active IN (0, 1)", name="is_active_bool"),
        CheckConstraint(PROFILE_CHECK, name="profile_values"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    icon: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(IntBool, nullable=False, default=True)
    profile: Mapped[str] = mapped_column(Text, nullable=False, default="book", server_default=text("'book'"))


class Section(Base):
    __tablename__ = "sections"
    __table_args__ = (
        UniqueConstraint("code", name="uq_sections_code"),
        CheckConstraint("is_active IN (0, 1)", name="is_active_bool"),
        Index("ix_sections_parent_id", "parent_id"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parent_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("sections.id", ondelete="RESTRICT"))
    code: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    call_prefix: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(IntBool, nullable=False, default=True)


class Tag(Base):
    """Catégorie, genre ou mot-clé : renommable et fusionnable sans perdre ses associations."""

    __tablename__ = "tags"
    __table_args__ = (
        UniqueConstraint("kind", "label_norm", name="uq_tags_kind_label"),
        CheckConstraint("kind IN ('category','genre','keyword')", name="kind_values"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    label_norm: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class Publisher(Base):
    __tablename__ = "publishers"
    __table_args__ = (UniqueConstraint("name_norm", name="uq_publishers_name_norm"), TABLE_OPTIONS)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    name_norm: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class Collection(Base):
    __tablename__ = "collections"
    __table_args__ = (
        UniqueConstraint("publisher_id", "name_norm", name="uq_collections_publisher_name"),
        Index("ux_collections_no_publisher", "name_norm", unique=True, sqlite_where=text("publisher_id IS NULL")),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    publisher_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("publishers.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    name_norm: Mapped[str] = mapped_column(Text, nullable=False)
    issn: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class MediaFile(Base):
    """Image dans /data/media, nommée par son empreinte : jamais d'après une saisie."""

    __tablename__ = "media_files"
    __table_args__ = (
        UniqueConstraint("sha256", name="uq_media_files_sha256"),
        CheckConstraint("mime IN ('image/jpeg','image/png','image/webp')", name="mime_values"),
        CheckConstraint("bytes > 0", name="bytes_positive"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    mime: Mapped[str] = mapped_column(Text, nullable=False)
    bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    origin: Mapped[str] = mapped_column(Text, nullable=False)
    origin_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    source_code: Mapped[str | None] = mapped_column(Text)  # révision 0009 : fournisseur d'une couverture de source
    external_id: Mapped[str | None] = mapped_column(Text)  # identifiant de la notice chez le fournisseur
    license_note: Mapped[str | None] = mapped_column(Text)  # conditions de réutilisation appliquées, telles que lues
    retrieved_at: Mapped[str | None] = mapped_column(Text)


COVER_CHANGE_KINDS = ("upload", "url", "source", "enrichment", "remove", "restore", "revert")


class CoverChange(Base):
    """Un changement de la couverture d'une édition (révision 0010) : d'où vient l'image, qui l'a posée, laquelle elle
    remplace. Un retrait n'a pas de nouvelle image ; un rétablissement remet la précédente."""

    __tablename__ = "cover_changes"
    __table_args__ = (
        CheckConstraint(
            "kind IN (" + ",".join(repr(k) for k in COVER_CHANGE_KINDS) + ")",
            name="kind_values",
        ),
        Index("ix_cover_changes_edition_id_id", "edition_id", "id"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    edition_id: Mapped[int] = mapped_column(Integer, ForeignKey("editions.id", ondelete="CASCADE"), nullable=False)
    previous_media_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("media_files.id", ondelete="SET NULL"))
    media_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("media_files.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    source_code: Mapped[str | None] = mapped_column(Text)
    reference: Mapped[str | None] = mapped_column(Text)
    rights_note: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    undone_at: Mapped[str | None] = mapped_column(Text)
    undone_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))


#: Révision 0019 (lot L12-F) : nature et origine d'un portrait, d'un logo, d'une illustration de série.
IMAGE_NATURES = ("photo", "dessin", "logo")
IMAGE_RIGHTS = ("club", "ayant_droit", "licence_libre", "domaine_public")


class EntityImage(Base):
    """Portrait d'une personne, logo d'un éditeur ou illustration d'une série (révision 0019, lot L12-F) : exactement
    un propriétaire, une image au plus chacun, avec sa nature, son origine, son crédit et sa licence. Jamais inventée :
    un fichier envoyé par une personne qui confirme que le Club peut l'utiliser."""

    __tablename__ = "entity_images"
    __table_args__ = (
        UniqueConstraint("agent_id", name="uq_entity_images_agent_id"),
        UniqueConstraint("publisher_id", name="uq_entity_images_publisher_id"),
        UniqueConstraint("series_id", name="uq_entity_images_series_id"),
        CheckConstraint(
            "(agent_id IS NOT NULL) + (publisher_id IS NOT NULL) + (series_id IS NOT NULL) = 1", name="one_owner"
        ),
        CheckConstraint("nature IN (" + ",".join(repr(k) for k in IMAGE_NATURES) + ")", name="nature_values"),
        CheckConstraint("rights IN (" + ",".join(repr(k) for k in IMAGE_RIGHTS) + ")", name="rights_values"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agent_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("agents.id", ondelete="CASCADE"))
    publisher_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("publishers.id", ondelete="CASCADE"))
    series_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("series.id", ondelete="CASCADE"))
    media_id: Mapped[int] = mapped_column(Integer, ForeignKey("media_files.id", ondelete="RESTRICT"), nullable=False)
    nature: Mapped[str] = mapped_column(Text, nullable=False)
    rights: Mapped[str] = mapped_column(Text, nullable=False)
    credit: Mapped[str | None] = mapped_column(Text)
    license: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class Agent(Base):
    """Personne ou collectivité. Aucune unicité sur le nom : deux homonymes restent deux personnes."""

    __tablename__ = "agents"
    __table_args__ = (
        UniqueConstraint("ark_bnf", name="uq_agents_ark_bnf"),
        CheckConstraint("kind IN ('person','organization')", name="kind_values"),
        Index("ix_agents_name_norm", "name_norm"),
        Index("ix_agents_sort_name", "sort_name"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False, default="person")
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    sort_name: Mapped[str] = mapped_column(Text, nullable=False)
    name_norm: Mapped[str] = mapped_column(Text, nullable=False)
    ark_bnf: Mapped[str | None] = mapped_column(Text)
    dates: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class Series(Base):
    __tablename__ = "series"
    __table_args__ = (
        UniqueConstraint("public_id", name="uq_series_public_id"),
        UniqueConstraint("title_norm", name="uq_series_title_norm"),
        UniqueConstraint("call_prefix", name="uq_series_call_prefix"),
        CheckConstraint("next_call_sequence >= 1", name="next_call_sequence_positive"),
        CheckConstraint("status IN ('ongoing','complete','stopped','unknown')", name="status_values"),
        CheckConstraint("audience IN ('children','teen','adult','all')", name="audience_values"),
        Index("ix_series_title_sort", "title_sort"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    title_sort: Mapped[str] = mapped_column(Text, nullable=False)
    title_norm: Mapped[str] = mapped_column(Text, nullable=False)
    parent_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("series.id", ondelete="SET NULL"))
    call_prefix: Mapped[str | None] = mapped_column(Text)
    next_call_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="unknown")
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    # --- Révision 0017 (complément L11) : informations communes, héritées par les tomes (`catalogue.heritage`)
    audience: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)  # présentation de la série, jamais recopiée dans les tomes


class SeriesTag(Base):
    """Catégorie d'une série (révision 0017) : une étiquette existante (`tags`), héritée par les tomes dont la série
    est la série principale (`work_tags.inherited`). Aucune liste de catégories à part."""

    __tablename__ = "series_tags"
    __table_args__ = (Index("ix_series_tags_tag_id", "tag_id"), TABLE_OPTIONS)

    series_id: Mapped[int] = mapped_column(Integer, ForeignKey("series.id", ondelete="CASCADE"), primary_key=True)
    tag_id: Mapped[int] = mapped_column(Integer, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))


class SeriesExpectedVolume(Base):
    """Tome dont la parution est confirmée. Un trou dans la numérotation, sans confirmation, n'est pas un manque."""

    __tablename__ = "series_expected_volumes"
    __table_args__ = (
        UniqueConstraint("series_id", "volume_number", name="uq_series_expected_volumes"),
        CheckConstraint("volume_number >= 0", name="volume_number_positive"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    series_id: Mapped[int] = mapped_column(Integer, ForeignKey("series.id", ondelete="CASCADE"), nullable=False)
    volume_number: Mapped[float] = mapped_column(REAL, nullable=False)
    volume_label: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    source_note: Mapped[str | None] = mapped_column(Text)
    confirmed_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    confirmed_at: Mapped[str] = mapped_column(Text, nullable=False)


class Work(Base):
    """Œuvre ou tome : ce que décrit la notice, quelle qu'en soit la parution."""

    __tablename__ = "works"
    __table_args__ = (
        UniqueConstraint("public_id", name="uq_works_public_id"),
        CheckConstraint("length(trim(title)) > 0", name="title_not_empty"),
        CheckConstraint("audience IN ('children','teen','adult','all')", name="audience_values"),
        CheckConstraint("status IN ('active','archived')", name="status_values"),
        CheckConstraint("completeness BETWEEN 0 AND 100", name="completeness_range"),
        CheckConstraint("audience_inherited IN (0, 1)", name="audience_inherited_bool"),
        Index("ix_works_status_title_sort", "status", "title_sort"),
        Index("ix_works_status_created_at", "status", "created_at"),
        Index("ix_works_document_type_id", "document_type_id"),
        Index("ix_works_section_id", "section_id"),
        Index("ix_works_title_norm", "title_norm"),
        Index("ix_works_completeness", "completeness"),
        Index("ix_works_status_completeness", "status", "completeness"),  # révision 0005, A12
        Index("ix_works_status_no_summary", "status", sqlite_where=text("summary IS NULL")),  # révision 0005, A12
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(Text, nullable=False)
    document_type_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("document_types.id", ondelete="RESTRICT"), nullable=False
    )
    section_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("sections.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(Text, nullable=False)
    subtitle: Mapped[str | None] = mapped_column(Text)
    title_sort: Mapped[str] = mapped_column(Text, nullable=False)
    title_norm: Mapped[str] = mapped_column(Text, nullable=False)
    original_title: Mapped[str | None] = mapped_column(Text)
    audience: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    completeness: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    updated_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    # --- Révision 0016 (L10-C) : détail de la complétude contextuelle, tenu avec le pourcentage
    completeness_missing: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    completeness_review: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    completeness_rules: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    # --- Révision 0017 (complément L11) : vrai quand `audience` est celui de la série principale, tenu à jour par
    # `catalogue.heritage` ; faux pour un public propre à la notice (exception, ou notice sans série).
    audience_inherited: Mapped[bool] = mapped_column(IntBool, nullable=False, default=False, server_default=text("0"))


class WorkContributor(Base):
    __tablename__ = "work_contributors"
    __table_args__ = (
        CheckConstraint(CONTRIBUTOR_ROLE_CHECK, name="role_values"),
        Index("ix_work_contributors_agent_id", "agent_id"),
        TABLE_OPTIONS,
    )

    work_id: Mapped[int] = mapped_column(Integer, ForeignKey("works.id", ondelete="CASCADE"), primary_key=True)
    agent_id: Mapped[int] = mapped_column(Integer, ForeignKey("agents.id", ondelete="RESTRICT"), primary_key=True)
    role: Mapped[str] = mapped_column(Text, primary_key=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class WorkSeries(Base):
    __tablename__ = "work_series"
    __table_args__ = (
        UniqueConstraint("series_id", "call_sequence", name="uq_work_series_call"),
        CheckConstraint("volume_number >= 0", name="volume_number_positive"),
        CheckConstraint("call_sequence >= 1", name="call_sequence_positive"),
        CheckConstraint("is_primary IN (0, 1)", name="is_primary_bool"),
        Index("ix_work_series_series_volume", "series_id", "volume_number"),
        Index("ux_work_series_primary", "work_id", unique=True, sqlite_where=text("is_primary = 1")),
        TABLE_OPTIONS,
    )

    work_id: Mapped[int] = mapped_column(Integer, ForeignKey("works.id", ondelete="CASCADE"), primary_key=True)
    series_id: Mapped[int] = mapped_column(Integer, ForeignKey("series.id", ondelete="RESTRICT"), primary_key=True)
    volume_number: Mapped[float | None] = mapped_column(REAL)
    volume_label: Mapped[str | None] = mapped_column(Text)
    call_sequence: Mapped[int | None] = mapped_column(Integer)
    is_primary: Mapped[bool] = mapped_column(IntBool, nullable=False, default=True)


class WorkTag(Base):
    """Étiquette effective d'une notice. `inherited` (révision 0017) : présente seulement parce que la série
    principale la porte ; une étiquette propre à la notice (`inherited` faux) le reste même si la série la porte."""

    __tablename__ = "work_tags"
    __table_args__ = (
        CheckConstraint("inherited IN (0, 1)", name="inherited_bool"),
        Index("ix_work_tags_tag_id", "tag_id"),
        TABLE_OPTIONS,
    )

    work_id: Mapped[int] = mapped_column(Integer, ForeignKey("works.id", ondelete="CASCADE"), primary_key=True)
    tag_id: Mapped[int] = mapped_column(Integer, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True)
    inherited: Mapped[bool] = mapped_column(IntBool, nullable=False, default=False, server_default=text("0"))


class Edition(Base):
    """Édition bibliographique d'une œuvre : une parution, avec ses identifiants, son éditeur et son année."""

    __tablename__ = "editions"
    __table_args__ = (
        UniqueConstraint("public_id", name="uq_editions_public_id"),
        CheckConstraint("is_primary IN (0, 1)", name="is_primary_bool"),
        CheckConstraint("publication_year BETWEEN 1400 AND 2200", name="publication_year_range"),
        CheckConstraint("page_count > 0", name="page_count_positive"),
        CheckConstraint("status IN ('active','archived')", name="status_values"),
        Index("ix_editions_work_id", "work_id"),
        Index("ux_editions_primary", "work_id", unique=True, sqlite_where=text("is_primary = 1")),
        Index("ix_editions_publisher_id", "publisher_id"),
        Index("ix_editions_collection_id", "collection_id"),
        Index("ix_editions_publication_year", "publication_year"),
        Index("ix_editions_language", "language"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(Text, nullable=False)
    work_id: Mapped[int] = mapped_column(Integer, ForeignKey("works.id", ondelete="CASCADE"), nullable=False)
    is_primary: Mapped[bool] = mapped_column(IntBool, nullable=False, default=False)
    title_variant: Mapped[str | None] = mapped_column(Text)
    publisher_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("publishers.id", ondelete="SET NULL"))
    collection_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("collections.id", ondelete="SET NULL"))
    collection_number: Mapped[str | None] = mapped_column(Text)
    publication_year: Mapped[int | None] = mapped_column(Integer)
    publication_date: Mapped[str | None] = mapped_column(Text)
    edition_statement: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str] = mapped_column(Text, nullable=False, default="fre")
    page_count: Mapped[int | None] = mapped_column(Integer)
    physical_note: Mapped[str | None] = mapped_column(Text)
    cover_media_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("media_files.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    origin: Mapped[str] = mapped_column(Text, nullable=False, default="manual")
    notes: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    updated_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    # --- Révision 0016 (L10-B) : périodiques (fascicule) et livres anciens (lieu, imprimeur)
    issue_number: Mapped[str | None] = mapped_column(Text)  # numéro du fascicule
    issue_volume: Mapped[str | None] = mapped_column(Text)  # volume (année de parution du périodique)
    special_issue: Mapped[str | None] = mapped_column(Text)  # hors-série : son libellé ou son numéro
    publication_place: Mapped[str | None] = mapped_column(Text)
    printer: Mapped[str | None] = mapped_column(Text)


class EditionContributor(Base):
    __tablename__ = "edition_contributors"
    __table_args__ = (
        CheckConstraint(CONTRIBUTOR_ROLE_CHECK, name="role_values"),
        Index("ix_edition_contributors_agent_id", "agent_id"),
        TABLE_OPTIONS,
    )

    edition_id: Mapped[int] = mapped_column(Integer, ForeignKey("editions.id", ondelete="CASCADE"), primary_key=True)
    agent_id: Mapped[int] = mapped_column(Integer, ForeignKey("agents.id", ondelete="RESTRICT"), primary_key=True)
    role: Mapped[str] = mapped_column(Text, primary_key=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


IDENTIFIER_SCHEMES = (
    "isbn13", "isbn10", "ean", "issn", "ismn", "ark_bnf", "ppn_sudoc", "legal_deposit", "bib_reference", "other",
)  # fmt: skip
IDENTIFIER_FAMILIES = ("isbn", "issn", "ean", "ismn", "ark_bnf", "ppn_sudoc", "legal_deposit", "bib_reference")


class EditionIdentifier(Base):
    """Volontairement sans unicité entre éditions : un même ISBN sur deux éditions est signalé, jamais refusé.

    Révision 0016 : ISMN, référence de dépôt légal, référence bibliographique ancienne ; un identifiant « autre »
    porte son type (`label`) ; provenance (`origin`) et auteur quand ils sont connus. Les lignes antérieures gardent
    une provenance inconnue (NULL) : rien n'est inventé."""

    __tablename__ = "edition_identifiers"
    __table_args__ = (
        UniqueConstraint("edition_id", "scheme", "value", name="uq_edition_identifiers"),
        CheckConstraint("scheme IN (" + ",".join(repr(s) for s in IDENTIFIER_SCHEMES) + ")", name="scheme_values"),
        CheckConstraint("origin IN ('manual','import','bnf','sudoc','enrichment')", name="origin_values"),
        CheckConstraint("scheme != 'other' OR (label IS NOT NULL AND length(trim(label)) > 0)", name="other_has_label"),
        Index("ix_edition_identifiers_lookup", "scheme", "value"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    edition_id: Mapped[int] = mapped_column(Integer, ForeignKey("editions.id", ondelete="CASCADE"), nullable=False)
    scheme: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))


class EditionIdentifierStatus(Base):
    """Pourquoi un identifiant manque (révision 0016) : recherche à effectuer, aucun attribué, sans objet. Une seule
    ligne par édition et par famille ; « non renseigné » est l'absence de ligne. Une valeur saisie l'emporte."""

    __tablename__ = "edition_identifier_statuses"
    __table_args__ = (
        UniqueConstraint("edition_id", "family", name="uq_edition_identifier_statuses"),
        CheckConstraint("family IN (" + ",".join(repr(f) for f in IDENTIFIER_FAMILIES) + ")", name="family_values"),
        CheckConstraint("status IN ('to_search','none_assigned','not_applicable')", name="status_values"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    edition_id: Mapped[int] = mapped_column(Integer, ForeignKey("editions.id", ondelete="CASCADE"), nullable=False)
    family: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    set_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    set_at: Mapped[str] = mapped_column(Text, nullable=False)


DATE_KINDS_BY_SCOPE: dict[str, tuple[str, ...]] = {
    "work": ("first_publication",),
    "edition": ("publication", "edition", "reissue", "printing", "print_run", "copyright", "legal_deposit"),
    "copy": ("acquisition", "accession", "donation"),
}
DATE_KINDS = (*(k for kinds in DATE_KINDS_BY_SCOPE.values() for k in kinds), "other")


def _in(values: tuple[str, ...]) -> str:
    return "(" + ",".join(repr(v) for v in values) + ")"


class BibliographicDate(Base):
    """Une date bibliographique (révision 0016, L10-A), sur **une seule** entité : œuvre, édition ou exemplaire.

    Aucune relation polymorphe sans contrainte : trois clés étrangères, dont exactement une est remplie, et chaque type
    de date n'est admis que sur son entité (`bibliodates.KINDS`). Bornes ISO (`start_date`, `end_date`), précision,
    qualificatif, valeur affichable, source, provenance, auteur et date de saisie.

    `legacy_field` désigne la ligne qui reflète un ancien champ (`publication` : `editions.publication_year` et
    `publication_date` ; `acquired_on` : `copies.acquired_on`) : le service tient les deux ensemble, dans les deux sens.
    """

    __tablename__ = "bibliographic_dates"
    __table_args__ = (
        CheckConstraint(
            "(work_id IS NOT NULL) + (edition_id IS NOT NULL) + (copy_id IS NOT NULL) = 1", name="one_owner"
        ),
        CheckConstraint("kind IN " + _in(DATE_KINDS), name="kind_values"),
        CheckConstraint(
            "kind = 'other'"
            f" OR (work_id IS NOT NULL AND kind IN {_in(DATE_KINDS_BY_SCOPE['work'])})"
            f" OR (edition_id IS NOT NULL AND kind IN {_in(DATE_KINDS_BY_SCOPE['edition'])})"
            f" OR (copy_id IS NOT NULL AND kind IN {_in(DATE_KINDS_BY_SCOPE['copy'])})",
            name="kind_scope",
        ),
        CheckConstraint(
            "kind != 'other' OR (custom_label IS NOT NULL AND length(trim(custom_label)) > 0)", name="other_has_label"
        ),
        CheckConstraint(
            "precision IN ('day','month','quarter','year','decade','century','period','text')", name="precision_values"
        ),
        CheckConstraint("qualifier IN ('exact','circa','before','after')", name="qualifier_values"),
        CheckConstraint("precision = 'text' OR start_date IS NOT NULL", name="structured_has_start"),
        CheckConstraint("end_date IS NULL OR start_date IS NULL OR end_date >= start_date", name="ordered_bounds"),
        CheckConstraint("length(trim(display)) > 0", name="display_not_empty"),
        CheckConstraint(
            "(kind = 'legal_deposit') = (legal_deposit_basis IS NOT NULL)", name="legal_deposit_basis_for_deposit"
        ),
        CheckConstraint("legal_deposit_basis IN ('printed','verified')", name="legal_deposit_basis_values"),
        CheckConstraint("origin IN ('manual','legacy','import','bnf','sudoc','enrichment')", name="origin_values"),
        CheckConstraint(
            "legacy_field IS NULL"
            " OR (legacy_field = 'publication' AND kind = 'publication' AND edition_id IS NOT NULL)"
            " OR (legacy_field = 'acquired_on' AND kind = 'acquisition' AND copy_id IS NOT NULL)",
            name="legacy_field_values",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_bibliographic_dates_work_id", "work_id"),
        Index("ix_bibliographic_dates_edition_id", "edition_id"),
        Index("ix_bibliographic_dates_copy_id", "copy_id"),
        Index(
            "ux_bibliographic_dates_edition_legacy",
            "edition_id",
            "legacy_field",
            unique=True,
            sqlite_where=text("legacy_field IS NOT NULL AND edition_id IS NOT NULL"),
        ),
        Index(
            "ux_bibliographic_dates_copy_legacy",
            "copy_id",
            "legacy_field",
            unique=True,
            sqlite_where=text("legacy_field IS NOT NULL AND copy_id IS NOT NULL"),
        ),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    work_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("works.id", ondelete="CASCADE"))
    edition_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("editions.id", ondelete="CASCADE"))
    copy_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("copies.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    custom_label: Mapped[str | None] = mapped_column(Text)
    precision: Mapped[str] = mapped_column(Text, nullable=False)
    start_date: Mapped[str | None] = mapped_column(Text)
    end_date: Mapped[str | None] = mapped_column(Text)
    qualifier: Mapped[str] = mapped_column(Text, nullable=False, default="exact")
    display: Mapped[str] = mapped_column(Text, nullable=False)
    legal_deposit_basis: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(Text, nullable=False, default="manual")
    legacy_field: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))


class CatalogueDraft(Base):
    """Saisie de l'assistant mise de côté sans être appliquée (révision 0016, L10-C) : une étape, un compte, une
    notice. Rien de ce brouillon n'atteint la notice tant qu'il n'est pas enregistré par le formulaire de l'étape."""

    __tablename__ = "catalogue_drafts"
    __table_args__ = (
        UniqueConstraint("work_id", "user_id", "step", name="uq_catalogue_drafts"),
        CheckConstraint(
            "step IN ('identification','people','publication','identifiers','description','complements')",
            name="step_values",
        ),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    work_id: Mapped[int] = mapped_column(Integer, ForeignKey("works.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    step: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[str] = mapped_column(Text, nullable=False)
    work_version: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class NumberSequence(Base):
    """Numéroteur sans trou ni réemploi : code-barres d'exemplaire aujourd'hui, carte de lecteur au lot L3."""

    __tablename__ = "sequences"
    __table_args__ = (
        CheckConstraint("padding BETWEEN 1 AND 12", name="padding_range"),
        CheckConstraint("last_value >= 0", name="last_value_positive"),
        TABLE_OPTIONS,
    )

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    prefix: Mapped[str] = mapped_column(Text, nullable=False, default="")
    padding: Mapped[int] = mapped_column(Integer, nullable=False, default=6)
    last_value: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Copy(Base):
    """Exemplaire physique : son identité propre, sa cote, sa place. Noyau de L1, compléments de L2 (révision 0006).

    Numéro d'inventaire et code-barres sont distincts en base, même quand ils sont égaux (D3). La cote ne dépend ni du
    tome ni de l'emplacement (D2). La position n'existe que sur un niveau, et le service la garde continue.
    Le code-barres peut manquer (révision 0012, D-L6-7) : un exemplaire importé garde son inventaire d'origine et
    attend une étiquette ; `code_of` donne alors l'inventaire, qui suffit à le retrouver au comptoir.
    """

    __tablename__ = "copies"
    __table_args__ = (
        UniqueConstraint("public_id", name="uq_copies_public_id"),
        UniqueConstraint("barcode", name="uq_copies_barcode"),
        CheckConstraint(
            "status IN ('in_processing','available','in_repair','missing','lost','withdrawn')", name="status_values"
        ),
        CheckConstraint(
            "shelf_position IS NULL OR (shelf_position >= 1 AND location_id IS NOT NULL)", name="shelf_position_valid"
        ),
        CheckConstraint("is_loanable IN (0, 1)", name="is_loanable_bool"),
        CheckConstraint("condition IN ('new','good','fair','worn','damaged')", name="condition_values"),
        CheckConstraint(
            "acquisition_mode IN ('purchase','donation','exchange','legacy','unknown')", name="acquisition_mode_values"
        ),
        CheckConstraint("price_cents >= 0", name="price_cents_positive"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_copies_edition_id", "edition_id"),
        Index("ix_copies_location_id", "location_id"),
        Index("ix_copies_call_number", "call_number"),
        Index("ux_copies_inventory_number", "inventory_number", unique=True),
        Index(
            "ux_copies_location_position",
            "location_id",
            "shelf_position",
            unique=True,
            sqlite_where=text("shelf_position IS NOT NULL"),
        ),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(Text, nullable=False)
    edition_id: Mapped[int] = mapped_column(Integer, ForeignKey("editions.id", ondelete="RESTRICT"), nullable=False)
    barcode: Mapped[str | None] = mapped_column(Text)  # facultatif depuis 0012 : à attribuer (D-L6-7)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="in_processing")
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    updated_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    # --- Lot L2 (révision 0006)
    inventory_number: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default=text("''"))
    call_number: Mapped[str | None] = mapped_column(Text)
    location_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("locations.id", ondelete="RESTRICT"))
    shelf_position: Mapped[int | None] = mapped_column(Integer)
    is_loanable: Mapped[bool] = mapped_column(IntBool, nullable=False, default=True, server_default=text("1"))
    condition: Mapped[str | None] = mapped_column(Text)
    condition_note: Mapped[str | None] = mapped_column(Text)  # état d'origine conservé tel quel
    acquisition_mode: Mapped[str | None] = mapped_column(Text)
    acquired_on: Mapped[str | None] = mapped_column(Text)  # date calendaire, si elle est connue
    acquisition_note: Mapped[str | None] = mapped_column(Text)  # « inf. 2026 », conservé tel quel
    price_cents: Mapped[int | None] = mapped_column(Integer)
    provenance: Mapped[str | None] = mapped_column(Text)
    missing_on: Mapped[str | None] = mapped_column(Text)
    withdrawn_on: Mapped[str | None] = mapped_column(Text)
    withdrawal_reason: Mapped[str | None] = mapped_column(Text)
    first_shelved_at: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))


#: Code d'un exemplaire dans une requête : le code-barres, sinon l'inventaire (révision 0012 ; `rules.code_of`).
COPY_CODE = type_coerce(func.coalesce(Copy.barcode, Copy.inventory_number), Text).label("copy_code")


class CatalogueRun(Base):
    """Liste de travail d'un compte (révision 0017, L11-K5 et L11-N6) : les notices ou les exemplaires d'une sélection
    ou d'un filtre, dans l'ordre où on les complète l'un après l'autre. Seulement un ordre : aucune donnée du
    catalogue n'y est recopiée, et les droits se vérifient à chaque ouverture."""

    __tablename__ = "catalogue_runs"
    __table_args__ = (
        UniqueConstraint("public_id", name="uq_catalogue_runs_public_id"),
        CheckConstraint("entity IN ('work','copy')", name="entity_values"),
        Index("ix_catalogue_runs_user_id", "user_id"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(Text, nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    entity: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    items: Mapped[str] = mapped_column(Text, nullable=False)  # identifiants en JSON, dans l'ordre du parcours
    source: Mapped[str | None] = mapped_column(Text)  # adresse de la liste d'où il part, pour y revenir
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class SavedSearch(Base):
    """Recherche enregistrée : des critères du catalogue, propres à un compte."""

    __tablename__ = "saved_searches"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_saved_searches_user_name"), TABLE_OPTIONS)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    criteria: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
