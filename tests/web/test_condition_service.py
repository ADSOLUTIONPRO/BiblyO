# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état (lot L9-B), règles du service. Données inventées.

Constats immuables une fois validés (déclencheurs de la base), révisions journalisées, lignée des anomalies d'un constat
au suivant, « inchangé » jamais affirmé sans référence, départ et retour enregistrés dans la transaction du prêt,
photos réencodées sans métadonnées et retirées avec un motif."""

from __future__ import annotations

import io
import sqlite3

import pytest
from PIL import Image

from biblyo.core.db import Database
from biblyo.core.errors import BusinessError, FormErrors
from biblyo.modules.catalogue import service as catalogue
from biblyo.modules.circulation import rules, service
from biblyo.modules.circulation.service import Actor as LoanActor
from biblyo.modules.circulation.service import LendItem, LendRequest, LoanRefused
from biblyo.modules.condition import catalog
from biblyo.modules.condition import service as condition
from biblyo.modules.condition.service import Actor, Decision, FindingInput

from ..factories import make_notice, make_user
from .test_circulation_counter import RIGHTS, _adult

ALL = Actor(None, frozenset({"*"}))
VOLUNTEER_RIGHTS = frozenset({catalog.VIEW, catalog.RECORD})


@pytest.fixture
def database(settings):
    instance = Database(settings.database_path)
    yield instance
    instance.dispose()


def _rows(settings, query, *params):
    connection = sqlite3.connect(settings.database_path)
    try:
        return connection.execute(query, params).fetchall()
    finally:
        connection.close()


def _sql(settings, query, *params):
    connection = sqlite3.connect(settings.database_path)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(query, params)
        connection.commit()
    finally:
        connection.close()


def _copy(settings, database, title="Les Hirondelles 1"):
    work = make_notice(settings, title, series="Les Hirondelles", volume="1")
    edition = _rows(settings, "SELECT id FROM editions WHERE work_id = ?", work)[0][0]
    (copy_id,) = catalogue.add_copies(database, edition, 1, "", None)
    _sql(settings, "UPDATE copies SET status = 'available' WHERE id = ?", copy_id)
    return copy_id


def _initial(database, copy_id, *findings: FindingInput, overall="good") -> int:
    report = condition.open_draft(database, copy_id, "initial", ALL)
    for item in findings:
        condition.add_finding(database, report, item, ALL)
    condition.set_summary(database, report, ALL, overall=overall)
    condition.validate(database, report, ALL)
    return report


def _lend(database, patron, copy_ids, decisions):
    decisions = {copy_id: Decision.parse(raw) for copy_id, raw in decisions.items()}
    actor = ALL

    def after(session, loans, moment):
        problems = condition.check_departures(session, [copy for _l, copy in loans], decisions, actor)
        if problems:
            raise BusinessError(problems[0])
        condition.record_departures(session, loans, decisions, actor, moment)

    request = LendRequest(patron, tuple(LendItem(copy_id) for copy_id in copy_ids), rules.MODE_SELF)
    return service.lend(database, request, LoanActor(None, RIGHTS), after=after)


SCRATCH = FindingInput("cover.scratch", "front_cover", "top_right", severity="minor", comment="Rayure fine")
CORNER = FindingInput("corner.dog_ear", "front_corner_top", "tip", severity="moderate")


def test_la_migration_amorce_un_referentiel_aux_codes_stables(settings):
    codes = {row[0] for row in _rows(settings, "SELECT code FROM condition_defect_types")}
    # 65 types amorcés par la révision 0015, 4 de plus par la révision 0018 (lot L11-O)
    seeded = {defect.code for defect in (*catalog.DEFECTS, *catalog.DEFECTS_0018)}
    assert codes == seeded and len(codes) == 69
    assert _rows(settings, "SELECT COUNT(*) FROM condition_defect_types WHERE sanitary = 1") == [(5,)]
    for zone in catalog.ZONES:  # chaque zone propose au moins une anomalie
        assert any(defect.family in zone.families for defect in catalog.DEFECTS), zone.code


def test_un_constat_valide_est_immuable_meme_en_sql(settings, database):
    copy_id = _copy(settings, database)
    report = _initial(database, copy_id, SCRATCH)
    for statement in (
        "UPDATE condition_reports SET overall = 'poor' WHERE id = ?",
        "UPDATE condition_reports SET status = 'draft' WHERE id = ?",
        "DELETE FROM condition_reports WHERE id = ?",
        "UPDATE condition_findings SET severity = 'critical' WHERE report_id = ?",
        "DELETE FROM condition_findings WHERE report_id = ?",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="Constat validé"):
            _sql(settings, statement, report)
    with pytest.raises(BusinessError, match="déjà validé"):
        condition.add_finding(database, report, CORNER, ALL)


def test_un_nouveau_constat_reprend_les_anomalies_avec_leur_lignee(settings, database):
    copy_id = _copy(settings, database)
    first = _initial(database, copy_id, SCRATCH, CORNER)
    lineages = {row[0] for row in _rows(settings, "SELECT lineage FROM condition_findings WHERE report_id = ?", first)}
    draft = condition.open_draft(database, copy_id, "inspection", ALL)
    assert condition.open_draft(database, copy_id, "inspection", ALL) == draft  # double clic : le même brouillon
    carried = _rows(settings, "SELECT lineage, change FROM condition_findings WHERE report_id = ?", draft)
    assert {row[0] for row in carried} == lineages and {row[1] for row in carried} == {"existing"}
    scratch, corner = sorted(lineages, key=lambda item: item)  # deux lignées distinctes
    condition.update_finding(database, draft, scratch, ALL, change="worsened", severity="major")
    condition.update_finding(database, draft, corner, ALL, change="repaired")
    with pytest.raises(BusinessError, match="ne se retire pas"):
        condition.remove_finding(database, draft, scratch, ALL)
    condition.validate(database, draft, ALL)
    with condition_session(database) as session:
        active = condition.active_findings(session, draft)
    assert [item.lineage for item in active] == [scratch]  # la réparée n'est plus portée


def condition_session(database):
    return database.session()


def test_une_zone_refuse_une_anomalie_qui_ne_la_concerne_pas(settings, database):
    copy_id = _copy(settings, database)
    draft = condition.open_draft(database, copy_id, "initial", ALL)
    with pytest.raises(FormErrors) as refused:
        condition.add_finding(database, draft, FindingInput("pages.missing", "spine", "middle"), ALL)
    assert "anomalie" in refused.value.fields
    with pytest.raises(FormErrors):
        condition.add_finding(database, draft, FindingInput("spine.tear", "spine", "top_right"), ALL)
    two = [FindingInput("cover.scratch", "front_cover", "center"), FindingInput("cover.stain", "front_cover", "center")]
    for item in two:  # plusieurs anomalies sur une même zone
        condition.add_finding(database, draft, item, ALL)
    assert _rows(settings, "SELECT COUNT(*) FROM condition_findings WHERE report_id = ?", draft) == [(2,)]


def test_pret_de_plusieurs_livres_un_constat_par_exemplaire_dans_la_transaction(settings, database):
    known, fresh, skipped = (_copy(settings, database, f"Tome {n}") for n in (1, 2, 3))
    _initial(database, known, SCRATCH)
    patron = _adult(database, card="CARTE-ET")
    draft = condition.open_draft(database, fresh, "departure", ALL)
    condition.add_finding(database, draft, CORNER, ALL)
    result = _lend(
        database, patron, [known, fresh, skipped], {known: "unchanged", fresh: f"draft:{draft}", skipped: "skip:rush"}
    )
    rows = _rows(
        settings,
        "SELECT r.copy_id, r.loan_id, r.kind, r.unchanged, r.skip_reason, r.overall FROM condition_reports r"
        " WHERE r.kind = 'departure' ORDER BY r.copy_id",
    )
    loans = dict(_rows(settings, "SELECT copy_id, id FROM loans"))
    assert [(row[0], row[1]) for row in rows] == [(copy, loans[copy]) for copy in (known, fresh, skipped)]
    assert rows[0][3] == 1 and rows[2][4] == "rush" and rows[2][5] == "not_assessed"
    assert len(result.loan_ids) == 3


def test_un_constat_refuse_annule_tout_le_pret(settings, database):
    never_seen = _copy(settings, database)
    patron = _adult(database, card="CARTE-T")
    with pytest.raises(BusinessError, match="aucun constat antérieur"):
        _lend(database, patron, [never_seen], {never_seen: "unchanged"})
    assert _rows(settings, "SELECT COUNT(*) FROM loans") == [(0,)]  # tout ou rien
    assert _rows(settings, "SELECT COUNT(*) FROM condition_reports") == [(0,)]


def test_controle_obligatoire_refuse_un_pret_ou_un_retour_sans_constat(settings, database):
    copy_id = _copy(settings, database)
    patron = _adult(database, card="CARTE-O")
    condition.set_check_modes(database, "required", "required", ALL)
    request = LendRequest(patron, (LendItem(copy_id),), rules.MODE_SELF)
    with pytest.raises(LoanRefused) as refused:
        service.lend(database, request, LoanActor(None, RIGHTS))
    assert refused.value.general[0].code == "C1"
    with pytest.raises(BusinessError, match="Constat de départ manquant"):
        _lend(database, patron, [copy_id], {})
    _lend(database, patron, [copy_id], {copy_id: "none:very_good"})
    with pytest.raises(LoanRefused) as refused:
        service.return_copy(database, copy_id, LoanActor(None, RIGHTS))
    assert refused.value.general[0].code == "C2"
    assert _rows(settings, "SELECT COUNT(*) FROM loans WHERE returned_at IS NULL") == [(1,)]


def _return(database, copy_id, outcome, **extra):
    def after(session, loans, moment):
        ((loan_id, copy),) = loans
        condition.record_return(session, copy, loan_id, outcome, ALL, moment, **extra)

    return service.return_copy(database, copy_id, LoanActor(None, RIGHTS), after=after)


def test_retour_sans_changement_et_retour_avec_aggravation(settings, database):
    copy_id = _copy(settings, database)
    _initial(database, copy_id, SCRATCH)
    patron = _adult(database, card="CARTE-R")
    _lend(database, patron, [copy_id], {copy_id: "unchanged"})
    _return(database, copy_id, "unchanged")
    _lend(database, patron, [copy_id], {copy_id: "unchanged"})
    loan = _rows(settings, "SELECT id FROM loans WHERE returned_at IS NULL")[0][0]
    draft = condition.open_draft(database, copy_id, "return", ALL, loan_id=loan)
    (lineage,) = _rows(settings, "SELECT lineage FROM condition_findings WHERE report_id = ?", draft)[0]
    condition.update_finding(database, draft, lineage, ALL, change="worsened", severity="major")
    condition.add_finding(database, draft, FindingInput("pages.tear", "page_right", "bottom", page="p. 12"), ALL)
    _return(database, copy_id, "changed", draft_id=draft)
    with database.session() as session:
        report = condition.return_of(session, loan)
        assert report is not None and report.outcome == "changed"
        changes = sorted(item.change for item in condition.findings_of(session, report.id))
    assert changes == ["new", "worsened"]
    with pytest.raises(BusinessError, match="déjà son constat"), database.session(write=True) as session:
        condition.record_return(session, copy_id, loan, "unchanged", ALL, "2026-11-27T10:00:00Z")


def test_sans_constat_de_depart_rien_n_est_dit_inchange(settings, database):
    """Prêt antérieur à la migration : aucun constat de départ n'est inventé, et « inchangé » est refusé."""
    copy_id = _copy(settings, database)
    patron = _adult(database, card="CARTE-A")
    service.lend(database, LendRequest(patron, (LendItem(copy_id),), rules.MODE_SELF), LoanActor(None, RIGHTS))
    with pytest.raises(BusinessError, match="inchangé"):
        _return(database, copy_id, "unchanged")
    assert _rows(settings, "SELECT COUNT(*) FROM loans WHERE returned_at IS NULL") == [(1,)]
    _return(database, copy_id, "reserve")
    report = _rows(settings, "SELECT outcome, needs_inspection, overall FROM condition_reports")
    assert report == [("reserve", 1, "not_assessed")]
    with database.session() as session:
        assert condition.last_assessed(session, copy_id) is None  # une réserve ne sert jamais de référence


def test_une_anomalie_sanitaire_signale_une_inspection(settings, database):
    copy_id = _copy(settings, database)
    report = _initial(database, copy_id, FindingInput("sanitary.mould", "whole_book", "whole", severity="major"))
    assert _rows(settings, "SELECT needs_inspection FROM condition_reports WHERE id = ?", report) == [(1,)]


def test_correction_par_revision_l_original_reste(settings, database):
    copy_id = _copy(settings, database)
    original = _initial(database, copy_id, SCRATCH)
    with pytest.raises(BusinessError):
        condition.start_revision(database, original, "Erreur de zone", Actor(None, VOLUNTEER_RIGHTS))
    with pytest.raises(FormErrors):
        condition.start_revision(database, original, "  ", ALL)
    revision = condition.start_revision(database, original, "Erreur de zone", ALL)
    (lineage,) = _rows(settings, "SELECT lineage FROM condition_findings WHERE report_id = ?", revision)[0]
    condition.remove_finding(database, revision, lineage, ALL)  # une révision peut retirer une saisie erronée
    condition.validate(database, revision, ALL)
    with database.session() as session:
        assert [report.id for report in condition.effective_reports(session, copy_id)] == [revision]
    assert _rows(settings, "SELECT COUNT(*) FROM condition_findings WHERE report_id = ?", original) == [(1,)]
    assert _rows(settings, "SELECT revision, revision_reason FROM condition_reports WHERE id = ?", revision) == [
        (2, "Erreur de zone")
    ]
    assert _rows(settings, "SELECT COUNT(*) FROM audit_log WHERE action = 'condition.revision'") == [(1,)]


def _jpeg_with_gps() -> bytes:
    image = Image.new("RGB", (800, 600), (200, 30, 30))
    exif = Image.Exif()
    exif[0x0112] = 6  # orientation : à faire pivoter
    gps = exif.get_ifd(0x8825)  # position GPS
    gps[1], gps[2] = "N", (48.0, 51.0, 0.0)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", exif=exif)
    return buffer.getvalue()


def test_photos_reencodees_sans_metadonnees_puis_retirees_avec_motif(settings, database):
    copy_id = _copy(settings, database)
    media = settings.data_dir / "media"
    draft = condition.open_draft(database, copy_id, "initial", ALL)
    lineage = condition.add_finding(database, draft, SCRATCH, ALL)
    photo = condition.add_photo(database, media, draft, _jpeg_with_gps(), ALL, lineage=lineage, zone="front_cover")
    digest, width, height = _rows(settings, "SELECT sha256, width, height FROM condition_photos WHERE id = ?", photo)[0]
    stored = media / "etat" / f"{digest}.webp"
    assert stored.is_file() and (width, height) == (600, 800)  # orientation appliquée
    assert not Image.open(stored).getexif()  # ni GPS ni appareil
    condition.validate(database, draft, ALL)
    with pytest.raises(sqlite3.IntegrityError):
        _sql(settings, "UPDATE condition_photos SET sha256 = 'x' WHERE id = ?", photo)
    with pytest.raises(FormErrors):
        condition.remove_photo(database, media, photo, "", ALL)
    condition.remove_photo(database, media, photo, "Visage d’une personne sur la photo", ALL)
    assert not stored.exists()
    assert _rows(settings, "SELECT removal_reason IS NOT NULL FROM condition_photos WHERE id = ?", photo) == [(1,)]


def test_referentiel_renomme_retire_ajoute_sans_changer_les_codes(settings, database):
    defect_id, version = _rows(settings, "SELECT id, version FROM condition_defect_types WHERE code = 'cover.rub'")[0]
    condition.rename_defect(database, defect_id, "Frottement, usure du vernis", ALL, expected_version=version)
    condition.set_defect_active(database, defect_id, False, ALL)
    code = condition.add_defect(database, "cover", "Autocollant de prix", ALL)
    assert code == "cover.custom_14"  # 13 types « couverture » depuis la révision 0018 (« Couverture abîmée »)
    assert _rows(settings, "SELECT code, status FROM condition_defect_types WHERE id = ?", defect_id) == [
        ("cover.rub", "retired")
    ]
    with database.session() as session:
        assert condition.catalog_version(session) == 4
    with pytest.raises(BusinessError):
        condition.add_defect(database, "cover", "Autre", Actor(None, VOLUNTEER_RIGHTS))


def test_un_compte_supprime_ne_bloque_pas_ses_constats(settings, database):
    copy_id = _copy(settings, database)
    user = make_user(settings, "eden", "volunteer")
    actor = Actor(user, VOLUNTEER_RIGHTS | {"*"})
    report = condition.open_draft(database, copy_id, "initial", actor)
    condition.set_summary(database, report, actor, overall="good")
    condition.validate(database, report, actor)
    _sql(settings, "DELETE FROM user_roles WHERE user_id = ?", user)
    _sql(settings, "DELETE FROM sessions WHERE user_id = ?", user)
    _sql(settings, "DELETE FROM users WHERE id = ?", user)
    assert _rows(settings, "SELECT author_id, validated_by, status FROM condition_reports") == [
        (None, None, "validated")
    ]


def test_annulation_d_un_pret_et_d_un_retour(settings, database):
    from biblyo.modules.condition import views

    copy_id = _copy(settings, database)
    _initial(database, copy_id, SCRATCH)
    patron = _adult(database, card="CARTE-AN")
    result = _lend(database, patron, [copy_id], {copy_id: "unchanged"})
    full = LoanActor(None, frozenset(RIGHTS | {rules.OVERRIDE}))
    service.cancel_lend(database, result.operation_id, full, reason_code="scan_error")
    with database.session() as session:
        report = condition.departure_of(session, result.loan_ids[0])
        assert report is not None  # le constat reste : c'est ce qui a été vu
        assert "prêt annulé" in views.report_view(session, report.id).headline
    _lend(database, patron, [copy_id], {copy_id: "unchanged"})
    loan = _rows(settings, "SELECT id FROM loans WHERE returned_at IS NULL AND cancelled_at IS NULL")[0][0]
    _return(database, copy_id, "unchanged")
    service.cancel_return(database, loan, full, reason_code="scan_error")  # retour annulé : le prêt reprend
    _return(database, copy_id, "reserve")  # un nouveau retour a droit à son constat
    assert _rows(settings, "SELECT outcome FROM condition_reports WHERE loan_id = ? AND kind = 'return' ORDER BY id",
                 loan) == [("unchanged",), ("reserve",)]  # fmt: skip


def test_deux_personnes_sur_le_meme_livre_rien_n_est_ecrase(settings, database):
    copy_id = _copy(settings, database)
    _initial(database, copy_id, SCRATCH)
    first = make_user(settings, "camille2", "volunteer")
    second = make_user(settings, "dominique2", "volunteer")
    alice, bob = (Actor(user, frozenset({catalog.VIEW, catalog.RECORD})) for user in (first, second))
    draft_a = condition.open_draft(database, copy_id, "inspection", alice)
    draft_b = condition.open_draft(database, copy_id, "inspection", bob)
    assert draft_a != draft_b  # chacun son brouillon
    with pytest.raises(BusinessError, match="autre personne"):
        condition.add_finding(database, draft_a, CORNER, bob)
    condition.validate(database, draft_a, alice)
    with pytest.raises(BusinessError, match="entre-temps"):
        condition.validate(database, draft_b, bob)
    assert _rows(settings, "SELECT status FROM condition_reports WHERE id = ?", draft_b) == [("draft",)]
