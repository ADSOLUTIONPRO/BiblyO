# SPDX-License-Identifier: EUPL-1.2
"""Catalogage avancé (lot L10) : dates bibliographiques, identifiants selon le document, complétude, entretien.

Révision 0016. Aucune donnée existante n'est supprimée ni réécrite ; les anciens champs restent tels quels.

- `document_types.profile` (nouvelle colonne) : ce qui s'applique aux notices d'un type (livre, périodique, livre
  ancien, partition, autre). Les types existants deviennent « livre », sauf « Revue », périodique. Quatre types sont
  ajoutés s'ils n'existent pas : Magazine, Journal (périodiques), Livre ancien, Partition.
- `editions` : cinq colonnes nouvelles, vides (numéro de fascicule, volume, hors-série, lieu de publication,
  imprimeur).
- `edition_identifiers` : **reconstruite à l'identique, ligne pour ligne et identifiant pour identifiant**, pour
  admettre l'ISMN, la référence de dépôt légal, la référence bibliographique et le type d'un identifiant « autre » ;
  colonnes nouvelles (type, note, provenance, auteur, date) laissées vides pour les lignes existantes : leur provenance
  n'est pas connue, elle n'est pas inventée.
- `edition_identifier_statuses` (nouvelle) : recherche à effectuer, aucun identifiant attribué, sans objet.
- `bibliographic_dates` (nouvelle) : les dates, chacune sur une seule entité (trois clés étrangères, une seule
  remplie), son type n'étant admis que sur son entité. **Amorcée depuis les anciens champs**, sans les modifier : une
  ligne `publication` par édition ayant une année ou une date de publication, une ligne `acquisition` par exemplaire
  ayant une date d'acquisition (`legacy_field` les relie à leur champ d'origine, que l'application tient ensuite à
  jour dans les deux sens). Une date illisible est gardée telle quelle, en texte.
- `catalogue_drafts` (nouvelle) : saisies de l'assistant mises de côté, jamais appliquées d'elles-mêmes.
- `copy_care_decisions` (nouvelle) : décisions d'entretien explicites (à nettoyer, nettoyé, à examiner, réparation
  possible…), jamais déduites d'une note.
- `works` : trois colonnes (manques, incertitudes, version des règles de complétude) à zéro : le pourcentage existant
  reste tel quel jusqu'au recalcul explicite (`biblyo catalogue completude`).

Descente : **refusée** dès qu'une donnée nouvelle existe (date saisie ou modifiée, identifiant nouveau ou annoté, état
d'identifiant, brouillon, décision d'entretien, champ nouveau rempli, type nouveau utilisé) ; la voie de retour est
alors la sauvegarde prise avant la migration. Sinon : tables nouvelles supprimées, `edition_identifiers` reconstruite
dans sa forme d'avant, colonnes nouvelles retirées, types ajoutés retirés.
"""

from __future__ import annotations

import calendar
import re
from datetime import UTC, datetime

from alembic import op
from sqlalchemy import text

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

PROFILES = ("book", "periodical", "rare_book", "score", "other")
NEW_TYPES = (  # code, libellé, profil, ordre
    ("magazine", "Magazine", "periodical", 51),
    ("journal", "Journal", "periodical", 52),
    ("livre_ancien", "Livre ancien", "rare_book", 80),
    ("partition", "Partition", "score", 90),
)
OLD_SCHEMES = ("isbn13", "isbn10", "ean", "issn", "ark_bnf", "ppn_sudoc", "other")
SCHEMES = ("isbn13", "isbn10", "ean", "issn", "ismn", "ark_bnf", "ppn_sudoc", "legal_deposit", "bib_reference", "other")
FAMILIES = ("isbn", "issn", "ean", "ismn", "ark_bnf", "ppn_sudoc", "legal_deposit", "bib_reference")
WORK_KINDS = ("first_publication",)
EDITION_KINDS = ("publication", "edition", "reissue", "printing", "print_run", "copyright", "legal_deposit")
COPY_KINDS = ("acquisition", "accession", "donation")
KINDS = (*WORK_KINDS, *EDITION_KINDS, *COPY_KINDS, "other")
EDITION_COLUMNS = ("issue_number", "issue_volume", "special_issue", "publication_place", "printer")
WORK_COLUMNS = ("completeness_missing", "completeness_review", "completeness_rules")
CARE = ("to_clean", "cleaned", "to_examine", "repair_possible", "repair_done", "cleared")
STEPS = ("identification", "people", "publication", "identifiers", "description", "complements")
MONTHS = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)


#: La table telle que la révision 0002 l'a créée, au caractère près (nom de contrainte compris) : la descente la refait.
ORIGINAL_IDENTIFIERS = (
    "CREATE TABLE edition_identifiers (\n\tid INTEGER NOT NULL, \n\tedition_id INTEGER NOT NULL, \n\tscheme TEXT NOT"
    " NULL, \n\tvalue TEXT NOT NULL, \n\tCONSTRAINT pk_edition_identifiers PRIMARY KEY (id), \n\tCONSTRAINT"
    " fk_edition_identifiers_edition_id_editions FOREIGN KEY(edition_id) REFERENCES editions (id) ON DELETE CASCADE,"
    " \n\tCONSTRAINT uq_edition_identifiers UNIQUE (edition_id, scheme, value), \n\tCONSTRAINT"
    " ck_edition_identifiers_ck_edition_identifiers_scheme_values CHECK (scheme IN"
    " ('isbn13','isbn10','ean','issn','ark_bnf','ppn_sudoc','other'))\n)\n STRICT\n\n"
)


def _in(values: tuple[str, ...]) -> str:
    return ",".join(f"'{value}'" for value in values)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# --- Lecture des anciens champs (copie figée de `bibliodates.from_legacy`) ------------------------------------------
def _iso(year: int, month: int = 1, day: int = 1) -> str:
    return f"{year:04d}-{month:02d}-{day:02d}"


def _valid(year: int, month: int = 1, day: int = 1) -> bool:
    return 1000 <= year <= 2200 and 1 <= month <= 12 and 1 <= day <= calendar.monthrange(year, month)[1]


def _legacy_date(year: int | None, raw: str | None) -> tuple[str, str | None, str | None, str] | None:
    """(précision, début, fin, affichage) ; rien n'est inventé."""
    value = " ".join((raw or "").split())
    if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value) or re.fullmatch(
        r"(\d{1,2})[/.](\d{1,2})[/.](\d{4})", value
    ):
        y, mo, d = (
            (int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if "-" in value
            else (int(m.group(3)), int(m.group(2)), int(m.group(1)))
        )
        if _valid(y, mo, d):
            return "day", _iso(y, mo, d), _iso(y, mo, d), f"{'1er' if d == 1 else d} {MONTHS[mo - 1]} {y}"
    elif m := re.fullmatch(r"(\d{4})-(\d{2})", value) or re.fullmatch(r"(\d{1,2})[/.](\d{4})", value):
        y, mo = (int(m.group(1)), int(m.group(2))) if "-" in value else (int(m.group(2)), int(m.group(1)))
        if _valid(y, mo):
            last = calendar.monthrange(y, mo)[1]
            return "month", _iso(y, mo), _iso(y, mo, last), f"{MONTHS[mo - 1]} {y}"
    elif (m := re.fullmatch(r"(\d{4})", value)) and _valid(int(m.group(1))):
        y = int(m.group(1))
        return "year", _iso(y), _iso(y, 12, 31), str(y)
    if value:
        found = re.search(r"\b(1[0-9]{3}|2[01][0-9]{2})\b", value)
        sort_year = int(found.group(1)) if found else year
        if sort_year:
            return "text", _iso(sort_year), _iso(sort_year, 12, 31), value[:120]
        return "text", None, None, value[:120]
    if year and _valid(year):
        return "year", _iso(year), _iso(year, 12, 31), str(year)
    return None


def upgrade() -> None:
    connection = op.get_bind()
    moment = _now()

    # --- Types de document : profil, et quatre types nouveaux s'ils n'existent pas ---------------------------------
    op.execute(
        "ALTER TABLE document_types ADD COLUMN profile TEXT DEFAULT 'book' NOT NULL"
        f" CONSTRAINT ck_document_types_profile_values CHECK (profile IN ({_in(PROFILES)}))"
    )
    connection.execute(text("UPDATE document_types SET profile = 'periodical' WHERE code = 'revue'"))
    for code, label, profile, order in NEW_TYPES:
        connection.execute(
            text(
                "INSERT INTO document_types (code, label, icon, sort_order, is_active, profile)"
                " SELECT :code, :label, 'book', :order, 1, :profile"
                " WHERE NOT EXISTS (SELECT 1 FROM document_types WHERE code = :code)"
            ),
            {"code": code, "label": label, "order": order, "profile": profile},
        )

    # --- Éditions et œuvres : colonnes nouvelles, vides -------------------------------------------------------------
    for column in EDITION_COLUMNS:
        op.execute(f"ALTER TABLE editions ADD COLUMN {column} TEXT")
    for column in WORK_COLUMNS:
        op.execute(f"ALTER TABLE works ADD COLUMN {column} INTEGER DEFAULT 0 NOT NULL")

    # --- Identifiants : reconstruction à l'identique, schémas élargis ---------------------------------------------
    before = connection.execute(text("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM edition_identifiers")).one()
    op.execute("DROP INDEX ix_edition_identifiers_lookup")
    op.execute("ALTER TABLE edition_identifiers RENAME TO edition_identifiers_0015")
    op.execute(
        f"""CREATE TABLE edition_identifiers (
        id INTEGER NOT NULL,
        edition_id INTEGER NOT NULL,
        scheme TEXT NOT NULL,
        value TEXT NOT NULL,
        label TEXT,
        note TEXT,
        origin TEXT,
        created_at TEXT,
        created_by INTEGER,
        CONSTRAINT pk_edition_identifiers PRIMARY KEY (id),
        CONSTRAINT uq_edition_identifiers UNIQUE (edition_id, scheme, value),
        CONSTRAINT ck_edition_identifiers_scheme_values CHECK (scheme IN ({_in(SCHEMES)})),
        CONSTRAINT ck_edition_identifiers_origin_values CHECK (origin IN ('manual','import','bnf','sudoc','enrichment')),
        CONSTRAINT ck_edition_identifiers_other_has_label CHECK (scheme != 'other'
            OR (label IS NOT NULL AND length(trim(label)) > 0)),
        CONSTRAINT fk_edition_identifiers_edition_id_editions FOREIGN KEY(edition_id) REFERENCES editions (id)
            ON DELETE CASCADE,
        CONSTRAINT fk_edition_identifiers_created_by_users FOREIGN KEY(created_by) REFERENCES users (id)
            ON DELETE SET NULL
    ) STRICT"""
    )
    # Un ancien identifiant « autre » n'avait pas de type : il reçoit « Autre (non précisé) », sa valeur reste.
    op.execute(
        "INSERT INTO edition_identifiers (id, edition_id, scheme, value, label)"
        " SELECT id, edition_id, scheme, value, CASE WHEN scheme = 'other' THEN 'Autre (non précisé)' END"
        " FROM edition_identifiers_0015 ORDER BY id"
    )
    after = connection.execute(text("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM edition_identifiers")).one()
    if tuple(before) != tuple(after):
        raise RuntimeError(f"Identifiants : {tuple(before)} avant, {tuple(after)} après la copie. Rien n'est modifié.")
    op.execute("DROP TABLE edition_identifiers_0015")
    op.execute("CREATE INDEX ix_edition_identifiers_lookup ON edition_identifiers (scheme, value)")

    op.execute(
        f"""CREATE TABLE edition_identifier_statuses (
        id INTEGER NOT NULL,
        edition_id INTEGER NOT NULL,
        family TEXT NOT NULL,
        status TEXT NOT NULL,
        note TEXT,
        set_by INTEGER,
        set_at TEXT NOT NULL,
        CONSTRAINT pk_edition_identifier_statuses PRIMARY KEY (id),
        CONSTRAINT uq_edition_identifier_statuses UNIQUE (edition_id, family),
        CONSTRAINT ck_edition_identifier_statuses_family_values CHECK (family IN ({_in(FAMILIES)})),
        CONSTRAINT ck_edition_identifier_statuses_status_values CHECK (status IN
            ('to_search','none_assigned','not_applicable')),
        CONSTRAINT fk_edition_identifier_statuses_edition_id_editions FOREIGN KEY(edition_id) REFERENCES editions (id)
            ON DELETE CASCADE,
        CONSTRAINT fk_edition_identifier_statuses_set_by_users FOREIGN KEY(set_by) REFERENCES users (id)
            ON DELETE SET NULL
    ) STRICT"""
    )

    # --- Dates bibliographiques ------------------------------------------------------------------------------------
    op.execute(
        f"""CREATE TABLE bibliographic_dates (
        id INTEGER NOT NULL,
        work_id INTEGER,
        edition_id INTEGER,
        copy_id INTEGER,
        kind TEXT NOT NULL,
        custom_label TEXT,
        precision TEXT NOT NULL,
        start_date TEXT,
        end_date TEXT,
        qualifier TEXT NOT NULL,
        display TEXT NOT NULL,
        legal_deposit_basis TEXT,
        source TEXT,
        note TEXT,
        origin TEXT NOT NULL,
        legacy_field TEXT,
        version INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        created_by INTEGER,
        updated_at TEXT NOT NULL,
        updated_by INTEGER,
        CONSTRAINT pk_bibliographic_dates PRIMARY KEY (id),
        CONSTRAINT ck_bibliographic_dates_one_owner CHECK ((work_id IS NOT NULL) + (edition_id IS NOT NULL)
            + (copy_id IS NOT NULL) = 1),
        CONSTRAINT ck_bibliographic_dates_kind_values CHECK (kind IN ({_in(KINDS)})),
        CONSTRAINT ck_bibliographic_dates_kind_scope CHECK (kind = 'other'
            OR (work_id IS NOT NULL AND kind IN ({_in(WORK_KINDS)}))
            OR (edition_id IS NOT NULL AND kind IN ({_in(EDITION_KINDS)}))
            OR (copy_id IS NOT NULL AND kind IN ({_in(COPY_KINDS)}))),
        CONSTRAINT ck_bibliographic_dates_other_has_label CHECK (kind != 'other'
            OR (custom_label IS NOT NULL AND length(trim(custom_label)) > 0)),
        CONSTRAINT ck_bibliographic_dates_precision_values CHECK (precision IN
            ('day','month','quarter','year','decade','century','period','text')),
        CONSTRAINT ck_bibliographic_dates_qualifier_values CHECK (qualifier IN ('exact','circa','before','after')),
        CONSTRAINT ck_bibliographic_dates_structured_has_start CHECK (precision = 'text' OR start_date IS NOT NULL),
        CONSTRAINT ck_bibliographic_dates_ordered_bounds CHECK (end_date IS NULL OR start_date IS NULL
            OR end_date >= start_date),
        CONSTRAINT ck_bibliographic_dates_display_not_empty CHECK (length(trim(display)) > 0),
        CONSTRAINT ck_bibliographic_dates_legal_deposit_basis_for_deposit CHECK ((kind = 'legal_deposit')
            = (legal_deposit_basis IS NOT NULL)),
        CONSTRAINT ck_bibliographic_dates_legal_deposit_basis_values CHECK (legal_deposit_basis IN
            ('printed','verified')),
        CONSTRAINT ck_bibliographic_dates_origin_values CHECK (origin IN
            ('manual','legacy','import','bnf','sudoc','enrichment')),
        CONSTRAINT ck_bibliographic_dates_legacy_field_values CHECK (legacy_field IS NULL
            OR (legacy_field = 'publication' AND kind = 'publication' AND edition_id IS NOT NULL)
            OR (legacy_field = 'acquired_on' AND kind = 'acquisition' AND copy_id IS NOT NULL)),
        CONSTRAINT ck_bibliographic_dates_version_positive CHECK (version >= 1),
        CONSTRAINT fk_bibliographic_dates_work_id_works FOREIGN KEY(work_id) REFERENCES works (id) ON DELETE CASCADE,
        CONSTRAINT fk_bibliographic_dates_edition_id_editions FOREIGN KEY(edition_id) REFERENCES editions (id)
            ON DELETE CASCADE,
        CONSTRAINT fk_bibliographic_dates_copy_id_copies FOREIGN KEY(copy_id) REFERENCES copies (id)
            ON DELETE CASCADE,
        CONSTRAINT fk_bibliographic_dates_created_by_users FOREIGN KEY(created_by) REFERENCES users (id)
            ON DELETE SET NULL,
        CONSTRAINT fk_bibliographic_dates_updated_by_users FOREIGN KEY(updated_by) REFERENCES users (id)
            ON DELETE SET NULL
    ) STRICT"""
    )
    op.execute("CREATE INDEX ix_bibliographic_dates_copy_id ON bibliographic_dates (copy_id)")
    op.execute("CREATE INDEX ix_bibliographic_dates_edition_id ON bibliographic_dates (edition_id)")
    op.execute("CREATE INDEX ix_bibliographic_dates_work_id ON bibliographic_dates (work_id)")
    op.execute(
        "CREATE UNIQUE INDEX ux_bibliographic_dates_copy_legacy ON bibliographic_dates (copy_id, legacy_field)"
        " WHERE legacy_field IS NOT NULL AND copy_id IS NOT NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX ux_bibliographic_dates_edition_legacy ON bibliographic_dates (edition_id, legacy_field)"
        " WHERE legacy_field IS NOT NULL AND edition_id IS NOT NULL"
    )
    insert = text(
        "INSERT INTO bibliographic_dates (edition_id, copy_id, kind, precision, start_date, end_date, qualifier,"
        " display, origin, legacy_field, source, version, created_at, updated_at)"
        " VALUES (:edition, :copy, :kind, :precision, :start, :end, 'exact', :display, 'legacy', :field, :source, 1,"
        " :now, :now)"
    )
    for edition_id, year, raw in connection.execute(
        text(
            "SELECT id, publication_year, publication_date FROM editions"
            " WHERE publication_year IS NOT NULL OR (publication_date IS NOT NULL AND trim(publication_date) != '')"
            " ORDER BY id"
        )
    ).all():
        found = _legacy_date(year, raw)
        if found is None:
            continue
        precision, start, end, display = found
        connection.execute(
            insert,
            {
                "edition": edition_id,
                "copy": None,
                "kind": "publication",
                "precision": precision,
                "start": start,
                "end": end,
                "display": display,
                "field": "publication",
                "source": "Notice d'origine (champs Année et Date de publication)",
                "now": moment,
            },
        )
    for copy_id, raw in connection.execute(
        text("SELECT id, acquired_on FROM copies WHERE acquired_on IS NOT NULL AND trim(acquired_on) != '' ORDER BY id")
    ).all():
        found = _legacy_date(None, raw)
        if found is None:
            continue
        precision, start, end, display = found
        connection.execute(
            insert,
            {
                "edition": None,
                "copy": copy_id,
                "kind": "acquisition",
                "precision": precision,
                "start": start,
                "end": end,
                "display": display,
                "field": "acquired_on",
                "source": "Fiche d'exemplaire (date d'acquisition)",
                "now": moment,
            },
        )

    # --- Brouillons de l'assistant, décisions d'entretien ---------------------------------------------------------
    op.execute(
        f"""CREATE TABLE catalogue_drafts (
        id INTEGER NOT NULL,
        work_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        step TEXT NOT NULL,
        data TEXT NOT NULL,
        work_version INTEGER NOT NULL,
        updated_at TEXT NOT NULL,
        CONSTRAINT pk_catalogue_drafts PRIMARY KEY (id),
        CONSTRAINT uq_catalogue_drafts UNIQUE (work_id, user_id, step),
        CONSTRAINT ck_catalogue_drafts_step_values CHECK (step IN ({_in(STEPS)})),
        CONSTRAINT fk_catalogue_drafts_work_id_works FOREIGN KEY(work_id) REFERENCES works (id) ON DELETE CASCADE,
        CONSTRAINT fk_catalogue_drafts_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
    ) STRICT"""
    )
    op.execute(
        f"""CREATE TABLE copy_care_decisions (
        id INTEGER NOT NULL,
        copy_id INTEGER NOT NULL,
        action TEXT NOT NULL,
        report_id INTEGER,
        note TEXT,
        created_at TEXT NOT NULL,
        created_by INTEGER,
        CONSTRAINT pk_copy_care_decisions PRIMARY KEY (id),
        CONSTRAINT ck_copy_care_decisions_action_values CHECK (action IN ({_in(CARE)})),
        CONSTRAINT fk_copy_care_decisions_copy_id_copies FOREIGN KEY(copy_id) REFERENCES copies (id) ON DELETE RESTRICT,
        CONSTRAINT fk_copy_care_decisions_report_id_condition_reports FOREIGN KEY(report_id)
            REFERENCES condition_reports (id) ON DELETE RESTRICT,
        CONSTRAINT fk_copy_care_decisions_created_by_users FOREIGN KEY(created_by) REFERENCES users (id)
            ON DELETE SET NULL
    ) STRICT"""
    )
    op.execute("CREATE INDEX ix_copy_care_decisions_copy_id_id ON copy_care_decisions (copy_id, id)")


def _refusals(connection) -> list[str]:
    # Les requêtes ne sont faites que de constantes de cette révision : aucune saisie n'y entre (S608).
    checks = (
        (
            "SELECT COUNT(*) FROM bibliographic_dates WHERE origin != 'legacy' OR version > 1",
            "date(s) saisie(s) ou modifiée(s)",
        ),
        (
            "SELECT COUNT(*) FROM edition_identifiers WHERE scheme NOT IN ("  # noqa: S608
            + _in(OLD_SCHEMES)
            + ") OR note IS NOT NULL"
            " OR origin IS NOT NULL OR (scheme = 'other' AND label != 'Autre (non précisé)')",
            "identifiant(s) nouveau(x)",
        ),
        ("SELECT COUNT(*) FROM edition_identifier_statuses", "état(s) d'identifiant"),
        ("SELECT COUNT(*) FROM catalogue_drafts", "brouillon(s) de l'assistant"),
        ("SELECT COUNT(*) FROM copy_care_decisions", "décision(s) d'entretien"),
        (
            "SELECT COUNT(*) FROM editions WHERE " + " OR ".join(f"{c} IS NOT NULL" for c in EDITION_COLUMNS),  # noqa: S608
            "édition(s) avec un champ nouveau rempli",
        ),
        (
            "SELECT COUNT(*) FROM works w JOIN document_types t ON t.id = w.document_type_id WHERE t.code IN ("  # noqa: S608
            + _in(tuple(code for code, *_rest in NEW_TYPES))
            + ")",
            "notice(s) d'un type nouveau",
        ),
    )
    found = []
    for query, label in checks:
        count = connection.execute(text(query)).scalar()
        if count:
            found.append(f"{count} {label}")
    return found


def downgrade() -> None:
    connection = op.get_bind()
    refusals = _refusals(connection)
    if refusals:
        raise RuntimeError(
            "Descente refusée : " + ", ".join(refusals) + ". Restaurez la sauvegarde prise avant la migration."
        )
    op.execute("DROP TABLE copy_care_decisions")
    op.execute("DROP TABLE catalogue_drafts")
    op.execute("DROP TABLE bibliographic_dates")
    op.execute("DROP TABLE edition_identifier_statuses")
    op.execute("DROP INDEX ix_edition_identifiers_lookup")
    op.execute("ALTER TABLE edition_identifiers RENAME TO edition_identifiers_0016")
    op.execute(ORIGINAL_IDENTIFIERS)  # le texte exact créé par la révision 0002
    op.execute(
        "INSERT INTO edition_identifiers (id, edition_id, scheme, value)"
        " SELECT id, edition_id, scheme, value FROM edition_identifiers_0016 ORDER BY id"
    )
    op.execute("DROP TABLE edition_identifiers_0016")
    op.execute("CREATE INDEX ix_edition_identifiers_lookup ON edition_identifiers (scheme, value)")
    for column in WORK_COLUMNS:
        op.execute(f"ALTER TABLE works DROP COLUMN {column}")
    for column in EDITION_COLUMNS:
        op.execute(f"ALTER TABLE editions DROP COLUMN {column}")
    codes = tuple(code for code, *_rest in NEW_TYPES)
    connection.execute(text(f"DELETE FROM document_types WHERE code IN ({_in(codes)})"))  # noqa: S608
    op.execute("ALTER TABLE document_types DROP COLUMN profile")
