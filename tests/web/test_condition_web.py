# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état (lot L9-B), écrans et parcours complets par HTTP. Données inventées.

Constat initial sur le livre illustré ; départ au comptoir (inchangé, aucune anomalie, constat préparé, non contrôlé,
contrôle obligatoire) ; retour avec comparaison (aucun changement, modification, réparation, réserve ; prêt antérieur
sans constat de départ) ; droits des bénévoles, bibliothécaires, administrateurs ; confidentialité du lecteur ;
double soumission ; photos ; sauvegarde et restauration exactes des constats."""

from __future__ import annotations

import hashlib
import io
import re
import sqlite3

import pytest
from PIL import Image

from biblyo.core import backup
from biblyo.core.db import Database
from biblyo.modules.catalogue import service as catalogue
from biblyo.modules.circulation import rules, service
from biblyo.modules.circulation.service import Actor as LoanActor
from biblyo.modules.circulation.service import LendItem, LendRequest
from biblyo.modules.condition import catalog
from biblyo.modules.condition import service as condition

from ..factories import make_notice
from .test_circulation_counter import RIGHTS, _adult, _form, _scan, _state

HX = {"HX-Request": "true"}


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


def _book(settings, database, title="Les Hirondelles 3", code="CSN000301"):
    work = make_notice(settings, title, series="Les Hirondelles", volume="3", authors=("Auteur Fictif",))
    edition = _rows(settings, "SELECT id FROM editions WHERE work_id = ?", work)[0][0]
    (copy_id,) = catalogue.add_copies(database, edition, 1, "", None)
    _sql(settings, "UPDATE copies SET status = 'available', barcode = ? WHERE id = ?", code, copy_id)
    return copy_id


def _report_id(response) -> int:
    match = re.search(r"/etat/constats/(\d+)", response.headers.get("location", "") or response.text)
    assert match, response.text[:500]
    return int(match.group(1))


def _initial(browser, copy_id, *, finding=True) -> int:
    response = browser.post(f"/exemplaires/{copy_id}/etat/constat", data={"type": "initial"}, follow_redirects=False)
    report = _report_id(response)
    if finding:
        data = {"zone": "front_cover", "position": "top_right", "anomalie": "cover.scratch", "gravite": "minor"}
        added = browser.post(f"/etat/constats/{report}/anomalies", data=data, headers=HX)
        assert added.status_code == 200 and "Rayure" in added.text
    assert browser.post(f"/etat/constats/{report}/resume", data={"etat": "good"}, headers=HX).status_code == 200
    done = browser.post(f"/etat/constats/{report}/valider", follow_redirects=False)
    assert done.status_code == 303, done.text[:400]
    return report


def test_carnet_editeur_et_livre_illustre(client_as, settings, database):
    copy_id = _book(settings, database)
    _sql(settings, "UPDATE copies SET condition = 'worn', condition_note = 'Dos un peu passé' WHERE id = ?", copy_id)
    viewer = client_as("viewer")
    page = viewer.get(f"/exemplaires/{copy_id}/etat").text
    assert "Aucun constat d’état" in page and "Usé" in page and "Dos un peu passé" in page  # l'ancien champ, gardé
    assert "Faire le premier constat" not in page  # consultation seule
    librarian = client_as("librarian")
    response = librarian.post(f"/exemplaires/{copy_id}/etat/constat", data={"type": "initial"}, follow_redirects=False)
    report = _report_id(response)
    editor = librarian.get(f"/etat/constats/{report}").text
    for view in catalog.VIEWS.values():
        assert view in editor
    assert editor.count('role="button" tabindex="0" data-zone=') >= 60  # chaque partie est un bouton
    # Depuis L11-O, une partie se choisit sur le livre en 3D, ses vues 2D ou la liste, et l'anomalie dans la
    # déclaration ; une anomalie qui ne concerne pas la partie choisie est refusée, l'envoi entier
    assert 'data-b3-stage' in editor and 'name="zones"' in editor and 'name="anomalies"' in editor
    wrong = librarian.post(
        f"/etat/constats/{report}/declarations", data={"zones": "spine", "anomalies": "pages.missing"}
    )
    assert wrong.status_code == 400 and "ne concerne aucune des parties choisies" in wrong.text
    refused = librarian.post(
        f"/etat/constats/{report}/anomalies", data={"zone": "spine", "anomalie": "pages.missing"}, headers=HX
    )
    assert refused.status_code == 400 and "ne concerne pas cette partie" in refused.text
    data = {"zone": "front_cover", "position": "top_right", "anomalie": "cover.scratch", "gravite": "moderate"}
    added = librarian.post(f"/etat/constats/{report}/anomalies", data=data, headers=HX).text
    assert 'class="bm bm-new bm-moderate"' in added  # repère sur le dessin : losange d'une anomalie nouvelle
    librarian.post(f"/etat/constats/{report}/resume", data={"etat": "very_good"}, headers=HX)
    assert librarian.post(f"/etat/constats/{report}/valider", follow_redirects=False).status_code == 303
    carnet = viewer.get(f"/exemplaires/{copy_id}/etat").text
    assert "Très bon" in carnet and "Rayure" in carnet and "Constat initial" in carnet


def _counter_with(browser, reader_card, code):
    return _scan(browser, _scan(browser, None, reader_card), code)


def _choose(browser, html, value):
    return browser.post("/comptoir/etat", data=_form([*_state(html), ("etat_choix", value)])).text


def test_depart_inchange_ou_sans_anomalie_lie_au_pret(client_as, settings, database):
    known = _book(settings, database, "Connu", "CSN000401")
    fresh = _book(settings, database, "Neuf", "CSN000402")
    _initial(client_as("librarian"), known)
    _adult(database, card="CARTE-D")
    desk = client_as("volunteer")
    html = _scan(desk, _counter_with(desk, "CARTE-D", "CSN000401"), "CSN000402")
    assert "État vérifié, inchangé" in html and "Vérifié : aucune anomalie" in html
    assert "1 anomalie connue" in html  # le dernier état connu, au comptoir
    html = _choose(desk, html, f"{known}|unchanged")
    html = _choose(desk, html, f"{fresh}|none:good")
    assert ("etat_" + str(known), "unchanged") in _state(html) and ("etat_" + str(fresh), "none:good") in _state(html)
    assert "Non contrôlé" not in html  # un bénévole ne laisse pas partir sans contrôle
    done = desk.post("/comptoir/valider", data=_form(_state(html)))
    assert "Prêt enregistré" in done.text
    rows = _rows(
        settings,
        "SELECT r.copy_id, r.unchanged, r.overall, l.copy_id FROM condition_reports r JOIN loans l ON l.id = r.loan_id"
        " WHERE r.kind = 'departure' ORDER BY r.copy_id",
    )
    assert rows == [(known, 1, "good", known), (fresh, 0, "good", fresh)]


def test_depart_constat_prepare_dans_la_fenetre_puis_valide_avec_le_pret(client_as, settings, database):
    copy_id = _book(settings, database)
    _adult(database, card="CARTE-P")
    desk = client_as("volunteer")
    html = _counter_with(desk, "CARTE-P", "CSN000301")
    editor = desk.post(f"/etat/comptoir/{copy_id}", headers=HX).text
    report = int(re.search(r'data-cond-editor="(\d+)"', editor).group(1))
    assert "Garder ce constat pour le prêt" in editor
    assert desk.post(f"/etat/comptoir/{copy_id}", headers=HX).text.count(
        f'data-cond-editor="{report}"'
    )  # même brouillon
    data = {"zone": "page_right", "position": "bottom", "anomalie": "pages.tear", "gravite": "major", "page": "p. 12"}
    desk.post(f"/etat/constats/{report}/anomalies", data=data, headers=HX)
    kept = desk.post(f"/etat/constats/{report}/pret", headers=HX)
    assert "etat-comptoir" in kept.headers["HX-Trigger"] and f"draft:{report}" in kept.headers["HX-Trigger"]
    form = [*_state(html), (f"etat_{copy_id}", f"draft:{report}")]
    shown = desk.post("/comptoir/etat", data=_form(form)).text
    assert "Constat préparé : 1 anomalie" in shown
    assert _rows(settings, "SELECT status, loan_id FROM condition_reports WHERE id = ?", report) == [("draft", None)]
    assert "Prêt enregistré" in desk.post("/comptoir/valider", data=_form(_state(shown))).text
    loan = _rows(settings, "SELECT id FROM loans WHERE copy_id = ?", copy_id)[0][0]
    assert _rows(settings, "SELECT status, loan_id FROM condition_reports WHERE id = ?", report) == [
        ("validated", loan)
    ]


def test_controle_obligatoire_au_comptoir_et_depart_non_controle(client_as, settings, database):
    copy_id = _book(settings, database)
    _adult(database, card="CARTE-O")
    condition.set_check_modes(database, "required", "proposed", condition.Actor(None, frozenset({"*"})))
    desk = client_as("volunteer")
    html = _counter_with(desk, "CARTE-O", "CSN000301")
    assert "Constat de départ à faire" in html and "Contrôle d’état obligatoire" in html
    refused = desk.post("/comptoir/valider", data=_form(_state(html))).text
    assert "Constat de départ manquant" in refused
    assert _rows(settings, "SELECT COUNT(*) FROM loans") == [(0,)]
    librarian = client_as("librarian")
    html = _counter_with(librarian, "CARTE-O", "CSN000301")
    assert "Non contrôlé" in html
    pairs = [*_state(html), ("etat_choix", f"{copy_id}|skip"), (f"etat_motif_{copy_id}", "rush")]
    html = librarian.post("/comptoir/etat", data=_form(pairs)).text
    assert "Non contrôlé : Affluence" in html
    assert "Prêt enregistré" in librarian.post("/comptoir/valider", data=_form(_state(html))).text
    assert _rows(settings, "SELECT skip_reason, overall FROM condition_reports") == [("rush", "not_assessed")]


def _lend(settings, database, copy_id, patron):
    service.lend(database, LendRequest(patron, (LendItem(copy_id),), rules.MODE_SELF), LoanActor(None, RIGHTS))


def test_retour_obligatoire_comparaison_puis_aucun_changement(client_as, settings, database):
    copy_id = _book(settings, database)
    librarian = client_as("librarian")
    _initial(librarian, copy_id)
    patron = _adult(database, card="CARTE-R")
    desk = client_as("volunteer")
    html = _counter_with(desk, "CARTE-R", "CSN000301")
    desk.post("/comptoir/valider", data=_form(_state(_choose(desk, html, f"{copy_id}|unchanged"))))
    condition.set_check_modes(database, "proposed", "required", condition.Actor(None, frozenset({"*"})))
    line = desk.post("/comptoir/retours/scan", data={"code": "CSN000301"}, headers=HX).text
    assert f'hx-get="/etat/retour/{copy_id}"' in line  # rien n'est rendu : la comparaison d'abord
    assert _rows(settings, "SELECT COUNT(*) FROM loans WHERE returned_at IS NULL") == [(1,)]
    panel = desk.get(f"/etat/retour/{copy_id}").text
    assert "Constat de départ du prêt" in panel and "Rayure" in panel and "État vérifié, inchangé" in panel
    done = desk.post(f"/etat/retour/{copy_id}", data={"issue": "aucun"}, headers=HX)
    assert done.status_code == 200
    assert "Aucun changement constaté du prêt" in done.text
    assert _rows(settings, "SELECT COUNT(*) FROM loans WHERE returned_at IS NULL") == [(0,)]
    again = desk.post(f"/etat/retour/{copy_id}", data={"issue": "aucun"}, headers=HX)  # double soumission
    assert again.status_code == 409 and "pas en prêt" in again.text
    assert _rows(settings, "SELECT COUNT(*) FROM condition_reports WHERE kind = 'return'") == [(1,)]
    assert patron


def test_retour_avec_modification_et_reparation(client_as, settings, database):
    copy_id = _book(settings, database)
    librarian = client_as("librarian")
    _initial(librarian, copy_id)
    _adult(database, card="CARTE-M")
    html = _counter_with(librarian, "CARTE-M", "CSN000301")  # départ constaté : « inchangé »
    librarian.post("/comptoir/valider", data=_form(_state(_choose(librarian, html, f"{copy_id}|unchanged"))))
    panel = librarian.get(f"/etat/retour/{copy_id}").text
    assert "Constat de départ du prêt" in panel and "État vérifié, inchangé" in panel
    editor = librarian.post(f"/etat/retour/{copy_id}/brouillon", headers=HX).text
    report = int(re.search(r'data-cond-editor="(\d+)"', editor).group(1))
    lineage = re.search(r'name="lignee" value="([0-9a-f]+)"', editor).group(1)
    librarian.post(
        f"/etat/constats/{report}/evolution",
        data={"lignee": lineage, "evolution": "worsened", "gravite": "major"},
        headers=HX,
    )
    data = {"zone": "spine", "position": "middle", "anomalie": "spine.crack", "gravite": "moderate"}
    librarian.post(f"/etat/constats/{report}/anomalies", data=data, headers=HX)
    finished = librarian.post(f"/etat/constats/{report}/rendre", data={"reparation": "1"}, headers=HX)
    assert finished.status_code == 200, finished.text[:400]
    assert _rows(settings, "SELECT COUNT(*) FROM loans WHERE returned_at IS NULL") == [(0,)]
    outcome = _rows(settings, "SELECT outcome, needs_inspection FROM condition_reports WHERE id = ?", report)
    assert outcome == [("needs_repair", 1)]
    loan = _rows(settings, "SELECT id FROM loans")[0][0]
    after = librarian.get(f"/etat/retour/{copy_id}", params={"pret": loan}).text
    assert "Anomalies nouvelles ou aggravées constatées au retour du prêt" in after
    assert "Mettre « En réparation »" in after
    librarian.post(f"/etat/retour/{copy_id}/reparation", data={}, headers=HX)
    assert _rows(settings, "SELECT status FROM copies WHERE id = ?", copy_id) == [("in_repair",)]
    timeline = librarian.get(f"/exemplaires/{copy_id}/etat").text
    assert "Retour de prêt" in timeline and "1 nouvelle" in timeline and "1 aggravée" in timeline
    assert "responsable" not in timeline.lower()  # jamais une responsabilité affirmée


def test_pret_anterieur_sans_aucun_constat_rien_n_est_dit_inchange(client_as, settings, database):
    copy_id = _book(settings, database)
    patron = _adult(database, card="CARTE-A")
    _lend(settings, database, copy_id, patron)
    desk = client_as("volunteer")
    panel = desk.get(f"/etat/retour/{copy_id}").text
    assert "État initial non documenté" in panel and "Aucun état connu de ce livre" in panel
    assert "État vérifié, inchangé" not in panel and "Aucune anomalie visible" in panel
    forced = desk.post(f"/etat/retour/{copy_id}", data={"issue": "aucun"}, headers=HX)
    assert forced.status_code == 409 and "inchangé" in forced.text
    assert _rows(settings, "SELECT COUNT(*) FROM loans WHERE returned_at IS NULL") == [(1,)]
    done = desk.post(f"/etat/retour/{copy_id}", data={"issue": "sans_anomalie", "etat": "good"}, headers=HX)
    assert done.status_code == 200
    reports = _rows(settings, "SELECT overall, unchanged, outcome, initial_undocumented FROM condition_reports")
    assert reports == [("good", 0, None, 1)]  # constat autonome : « État initial non documenté »
    assert "État initial non documenté" in desk.get(f"/exemplaires/{copy_id}/etat").text


def test_retour_propose_le_controle_apres_le_retour(client_as, settings, database):
    copy_id = _book(settings, database)
    patron = _adult(database, card="CARTE-Q")
    _lend(settings, database, copy_id, patron)
    desk = client_as("volunteer")
    line = desk.post("/comptoir/retours/scan", data={"code": "CSN000301"}, headers=HX).text
    loan = _rows(settings, "SELECT id FROM loans")[0][0]
    assert "Constater l’état au retour" in line and f"/etat/retour/{copy_id}?pret={loan}" in line
    assert _rows(settings, "SELECT COUNT(*) FROM loans WHERE returned_at IS NULL") == [(0,)]  # rendu tout de suite
    done = desk.post(f"/etat/retour/{copy_id}", data={"issue": "reserve", "pret": str(loan)}, headers=HX)
    assert done.status_code == 200 and "avec réserve" in done.text
    assert _rows(settings, "SELECT loan_id, outcome FROM condition_reports") == [(loan, "reserve")]


def test_droits_et_confidentialite_du_lecteur(client_as, settings, database):
    copy_id = _book(settings, database)
    librarian = client_as("librarian")
    report = _initial(librarian, copy_id)
    patron = _adult(database, first="Zoé", last="Témoin", card="CARTE-C")
    desk = client_as("volunteer")
    html = _counter_with(desk, "CARTE-C", "CSN000301")
    desk.post("/comptoir/valider", data=_form(_state(_choose(desk, html, f"{copy_id}|unchanged"))))
    assert "Témoin" not in desk.get(f"/exemplaires/{copy_id}/etat").text  # bénévole : pas d'historique de prêt
    assert "Témoin" in librarian.get(f"/exemplaires/{copy_id}/etat").text  # bibliothécaire : circulation.history
    viewer = client_as("viewer")
    assert viewer.post(f"/exemplaires/{copy_id}/etat/constat", data={"type": "inspection"}).status_code == 403
    assert desk.post(f"/etat/constats/{report}/corriger", data={"motif": "Erreur"}).status_code == 403
    assert desk.get("/etat/referentiel").status_code == 403 and librarian.get("/etat/referentiel").status_code == 403
    admin = client_as("admin")
    assert admin.get("/etat/referentiel").status_code == 200
    revision = admin.post(f"/etat/constats/{report}/corriger", data={"motif": "Zone erronée"}, follow_redirects=False)
    assert revision.status_code == 303
    assert patron


def _jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (640, 480), (40, 90, 160)).save(buffer, "JPEG")
    return buffer.getvalue()


def test_photos_protegees_puis_sauvegarde_et_restauration_exactes(client_as, settings, database, tmp_path):
    copy_id = _book(settings, database)
    librarian = client_as("librarian")
    response = librarian.post(f"/exemplaires/{copy_id}/etat/constat", data={"type": "initial"}, follow_redirects=False)
    report = _report_id(response)
    files = {"photo": ("photo.jpg", _jpeg(), "image/jpeg")}
    added = librarian.post(f"/etat/constats/{report}/photos", files=files, headers=HX)
    assert added.status_code == 200, added.text[:400]
    photo = _rows(settings, "SELECT id, sha256 FROM condition_photos")[0]
    librarian.post(f"/etat/constats/{report}/resume", data={"etat": "good"}, headers=HX)
    librarian.post(f"/etat/constats/{report}/valider")
    assert client_as("viewer").get(f"/etat/photos/{photo[0]}").status_code == 200
    from fastapi.testclient import TestClient

    anonymous = TestClient(librarian.app, follow_redirects=False)
    assert anonymous.get(f"/etat/photos/{photo[0]}").status_code in (302, 303, 401)
    assert "/medias/" + photo[1] not in added.text  # jamais par la route publique des couvertures
    before = {
        table: _rows(settings, f"SELECT * FROM {table} ORDER BY id")  # noqa: S608
        for table in ("condition_reports", "condition_findings", "condition_photos")
    }
    stored = settings.data_dir / "media" / "etat" / f"{photo[1]}.webp"
    digest = hashlib.sha256(stored.read_bytes()).hexdigest()
    archive = backup.create_backup(settings, "manual")
    _sql(settings, "UPDATE settings SET value = '\"required\"' WHERE key = 'condition.return_check'")
    stored.unlink()
    backup.restore_backup(settings, archive.path)
    for table, rows in before.items():
        assert _rows(settings, f"SELECT * FROM {table} ORDER BY id") == rows, table  # noqa: S608
    assert hashlib.sha256(stored.read_bytes()).hexdigest() == digest


def test_photos_avant_apres_au_retour_et_exemplaire_jamais_supprime(client_as, settings, database):
    copy_id = _book(settings, database)
    librarian = client_as("librarian")
    response = librarian.post(f"/exemplaires/{copy_id}/etat/constat", data={"type": "initial"}, follow_redirects=False)
    first = _report_id(response)
    data = {"zone": "back_cover", "position": "center", "anomalie": "cover.stain", "gravite": "minor"}
    html = librarian.post(f"/etat/constats/{first}/anomalies", data=data, headers=HX).text
    lineage = re.search(r'<option value="([0-9a-f]{16})">', html).group(1)
    photo = {"photo": ("avant.jpg", _jpeg(), "image/jpeg")}
    librarian.post(f"/etat/constats/{first}/photos", data={"lignee": lineage}, files=photo, headers=HX)
    librarian.post(f"/etat/constats/{first}/valider")
    _lend(settings, database, copy_id, _adult(database, card="CARTE-PH"))
    editor = librarian.post(f"/etat/retour/{copy_id}/brouillon", headers=HX).text
    draft = int(re.search(r'data-cond-editor="(\d+)"', editor).group(1))
    librarian.post(f"/etat/constats/{draft}/evolution", data={"lignee": lineage, "evolution": "worsened"}, headers=HX)
    image = io.BytesIO()
    Image.new("RGB", (640, 480), (150, 60, 30)).save(image, "JPEG")
    after = {"photo": ("apres.jpg", image.getvalue(), "image/jpeg")}
    librarian.post(f"/etat/constats/{draft}/photos", data={"lignee": lineage}, files=after, headers=HX)
    assert librarian.post(f"/etat/constats/{draft}/rendre", headers=HX).status_code == 200
    page = librarian.get(f"/etat/constats/{draft}").text
    section = page[page.index("Photos : avant et maintenant") :]
    assert "1. Tache" in section and section.count("/etat/photos/") >= 4  # vignette et lien, avant et maintenant
    from biblyo.core.errors import BusinessError
    from biblyo.modules.catalogue import service as catalogue_service

    with pytest.raises(BusinessError, match="historique"):
        catalogue_service.delete_copy(database, copy_id, None)
