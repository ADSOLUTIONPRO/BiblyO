# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état, finalisation 1.3.0 : référentiel gouverné, retours sans départ, conservation des photos. Inventé.

- Le libellé et la version d'un type sont gardés dans chaque constat : un renommage ne réécrit rien.
- Un bibliothécaire propose une anomalie, utilisable aussitôt comme remarque ; l'administrateur la valide ou l'écarte.
- Un prêt sans constat de départ se rend avec un constat autonome, « État initial non documenté », jamais « inchangé ».
- Les photos se purgent 36 mois après la clôture du prêt, sauf conservation justifiée ; les constats écrits restent.
"""

from __future__ import annotations

import io
import sqlite3
from datetime import date

import pytest
from PIL import Image

from biblyo.core.db import Database
from biblyo.core.errors import BusinessError, FormErrors
from biblyo.modules.circulation import rules, service
from biblyo.modules.circulation.service import Actor as LoanActor
from biblyo.modules.circulation.service import LendItem, LendRequest
from biblyo.modules.condition import catalog
from biblyo.modules.condition import service as condition
from biblyo.modules.condition.service import Actor, FindingInput

from .test_circulation_counter import RIGHTS, _adult
from .test_condition_service import ALL, SCRATCH, _copy, _initial, _lend, _return

LIBRARIAN = Actor(None, frozenset({catalog.VIEW, catalog.RECORD, catalog.CORRECT, catalog.PROPOSE, catalog.SKIP}))
VOLUNTEER = Actor(None, frozenset({catalog.VIEW, catalog.RECORD}))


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
        connection.execute(query, params)
        connection.commit()
    finally:
        connection.close()


def test_renommer_un_type_ne_reecrit_aucun_constat(settings, database):
    from biblyo.modules.condition import views

    copy_id = _copy(settings, database)
    before = _initial(database, copy_id, SCRATCH)
    defect_id, version = _rows(settings, "SELECT id, version FROM condition_defect_types WHERE code = 'cover.scratch'")[
        0
    ]
    condition.rename_defect(database, defect_id, "Rayure du pelliculage", ALL, expected_version=version)
    draft = condition.open_draft(database, copy_id, "inspection", ALL)
    condition.add_finding(database, draft, FindingInput("cover.scratch", "back_cover", "center"), ALL)
    rows = _rows(settings, "SELECT report_id, defect_label, defect_version FROM condition_findings ORDER BY id")
    assert rows[0] == (before, "Rayure", 1)  # l'ancien constat garde le libellé du jour
    assert rows[-1] == (draft, "Rayure du pelliculage", 2)
    with database.session() as session:
        old = views.report_view(session, before)
    assert old.findings[0].defect_label == "Rayure"


def test_proposition_d_un_bibliothecaire_puis_validation_administrative(settings, database):
    from biblyo.modules.condition import views

    copy_id = _copy(settings, database)
    draft = condition.open_draft(database, copy_id, "initial", LIBRARIAN)
    with pytest.raises(BusinessError):
        condition.propose_defect(database, "cover", "Étiquette de prix", VOLUNTEER)  # un bénévole ne propose pas
    code = condition.propose_defect(database, "cover", "Étiquette de prix", LIBRARIAN)
    assert condition.propose_defect(database, "cover", "étiquette de prix", LIBRARIAN) == code  # pas de doublon
    condition.add_finding(database, draft, FindingInput(code, "front_cover", "bottom"), LIBRARIAN)  # aussitôt
    with database.session() as session:
        shown = views.report_view(session, draft).findings[0].defect_label
    assert shown == "Étiquette de prix (remarque, en attente de validation)"
    defect_id = _rows(settings, "SELECT id FROM condition_defect_types WHERE code = ?", code)[0][0]
    with pytest.raises(BusinessError):
        condition.review_defect(database, defect_id, True, LIBRARIAN)  # le global : l'administrateur seul
    with pytest.raises(BusinessError):
        condition.rename_defect(database, defect_id, "Autre", LIBRARIAN, expected_version=1)
    condition.review_defect(database, defect_id, True, ALL)
    assert _rows(
        settings, "SELECT status, reviewed_at IS NOT NULL FROM condition_defect_types WHERE id = ?", defect_id
    ) == [("active", 1)]
    rejected = condition.propose_defect(database, "pages", "Tampon d'une autre bibliothèque", LIBRARIAN)
    rejected_id = _rows(settings, "SELECT id FROM condition_defect_types WHERE code = ?", rejected)[0][0]
    condition.review_defect(database, rejected_id, False, ALL)
    with pytest.raises(FormErrors):  # écartée : plus proposée
        condition.add_finding(database, draft, FindingInput(rejected, "page_left", "center"), LIBRARIAN)


def test_retour_d_un_pret_sans_depart_toujours_autonome(settings, database):
    copy_id = _copy(settings, database)
    _initial(database, copy_id, SCRATCH)  # un état connu avant le prêt, mais pas de constat de départ
    patron = _adult(database, card="CARTE-ND")
    service.lend(database, LendRequest(patron, (LendItem(copy_id),), rules.MODE_SELF), LoanActor(None, RIGHTS))
    with pytest.raises(BusinessError, match="pas de constat de départ"):
        _return(database, copy_id, "unchanged")
    _return(database, copy_id, "reserve")
    assert _rows(settings, "SELECT initial_undocumented FROM condition_reports WHERE kind = 'return'") == [(1,)]
    _lend(database, patron, [copy_id], {copy_id: "unchanged"})
    _return(database, copy_id, "unchanged")  # avec un départ documenté : « inchangé » possible
    assert _rows(settings, "SELECT initial_undocumented FROM condition_reports WHERE kind = 'return' ORDER BY id") == [
        (1,),
        (0,),
    ]


def _photo(database, settings, copy_id, *, kind="initial", loan_id=None):
    image = io.BytesIO()
    Image.new("RGB", (400, 300), (30, 120, 90)).save(image, "JPEG")
    draft = condition.open_draft(database, copy_id, kind, ALL, loan_id=loan_id)
    photo = condition.add_photo(database, settings.data_dir / "media", draft, image.getvalue(), ALL)
    return draft, photo


def test_conservation_et_purge_controlee_des_photos(settings, database, run_cli):
    media = settings.data_dir / "media"
    old_copy, held_copy, lent_copy = (_copy(settings, database, f"Conservation {n}") for n in (1, 2, 3))
    patron = _adult(database, card="CARTE-CONS")
    # 1. Un prêt rendu il y a quatre ans, avec une photo au retour : échue
    _lend(database, patron, [old_copy], {old_copy: "none:good"})
    old_loan = _rows(settings, "SELECT id FROM loans WHERE copy_id = ?", old_copy)[0][0]
    draft, old_photo = _photo(database, settings, old_copy, kind="return", loan_id=old_loan)

    def after(session, loans, moment):
        ((loan_id, copy),) = loans
        condition.record_return(session, copy, loan_id, "changed", ALL, moment, draft_id=draft)

    service.return_copy(database, old_copy, LoanActor(None, RIGHTS), after=after)
    _sql(
        settings,
        "UPDATE loans SET returned_at = '2022-06-01T10:00:00Z', loaned_at = '2022-05-01T10:00:00Z' WHERE id = ?",
        old_loan,
    )
    # 2. Un constat ancien sous conservation justifiée
    held_report, held_photo = _photo(database, settings, held_copy)
    condition.validate(database, held_report, ALL)
    with pytest.raises(FormErrors):
        condition.place_hold(database, held_report, "Litige en cours", "2020-01-01", LIBRARIAN)  # date passée
    hold = condition.place_hold(database, held_report, "Litige avec un fournisseur", "2099-01-01", LIBRARIAN)
    # 3. Un prêt en cours, avec une photo au départ : jamais purgée
    lent_draft, lent_photo = _photo(database, settings, lent_copy, kind="departure")
    _lend(database, patron, [lent_copy], {lent_copy: f"draft:{lent_draft}"})
    later = date(date.today().year + 4, 1, 1)  # dans quatre ans : le constat sous conservation serait échu
    with database.session() as session:
        assert [item.photo_id for item in condition.purge_plan(session, later)] == [old_photo]
        assert [item.photo_id for item in condition.purge_plan(session, date.today())] == [old_photo]
    simulated = run_cli(settings, "biblyo etat purger-photos")
    assert "Photos échues : 1 (durée de conservation : 36 mois)" in simulated.output
    assert _rows(settings, "SELECT COUNT(*) FROM condition_photos WHERE removed_at IS NOT NULL") == [(0,)]
    audit_before = _rows(settings, "SELECT COUNT(*) FROM audit_log")[0][0]
    with pytest.raises(BusinessError):
        condition.purge_photos(database, media, VOLUNTEER)
    applied = run_cli(settings, "biblyo etat purger-photos --appliquer")
    assert "Photos purgées : 1" in applied.output
    removed = _rows(settings, "SELECT id, removal_reason FROM condition_photos WHERE removed_at IS NOT NULL")
    assert removed == [(old_photo, "Durée de conservation écoulée (36 mois)")]
    assert _rows(settings, "SELECT status FROM condition_reports WHERE id = ?", draft) == [("validated",)]  # reste
    assert _rows(settings, "SELECT COUNT(*) FROM audit_log")[0][0] == audit_before + 1  # le journal ne perd rien
    condition.lift_hold(database, hold, LIBRARIAN)
    with database.session() as session:
        assert [item.photo_id for item in condition.purge_plan(session, later)] == [held_photo]
    condition.set_retention(database, 120, ALL)
    with database.session() as session:
        assert condition.purge_plan(session, later) == []  # dix ans : plus rien d'échu
    assert lent_photo


def test_la_fiche_scannee_dit_l_etat_et_mene_au_carnet(client_as, settings, database):
    copy_id = _copy(settings, database)
    _sql(settings, "UPDATE copies SET barcode = 'CSN000777' WHERE id = ?", copy_id)
    _initial(database, copy_id, SCRATCH)
    html = (
        client_as("volunteer")
        .post("/scanner/identifier", data={"code": "CSN000777"}, headers={"HX-Request": "true"})
        .text
    )
    assert "1 anomalie connue" in html and f"/exemplaires/{copy_id}/etat" in html
    main = html[: html.index("Autres actions")]
    assert "Modifier l’état physique" in main  # au premier rang, pas dans « autres actions »
