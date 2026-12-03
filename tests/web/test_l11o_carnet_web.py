# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état en 3D (lot L11-O), écrans par HTTP. Données inventées.

La page du carnet (carte du livre, comparaison prêt / retour, livre en 3D, déclaration en quatre étapes) ; la liste des
parties, utilisable sans JavaScript ; une déclaration refusée revient intacte ; droits ; la page entière d'un constat
montre le livre en 3D, les fenêtres du comptoir gardent l'éditeur L9 ; « État vérifié, inchangé » ; l'adresse de la
liste d'origine suivie jusqu'à la validation ; aucun lecteur affiché sans le droit des historiques de prêt."""

from __future__ import annotations

import re
import sqlite3

import pytest

from biblyo.core.db import Database
from biblyo.modules.catalogue import service as catalogue
from biblyo.modules.condition import service as condition
from biblyo.modules.condition.service import Actor

from ..factories import make_notice
from .test_circulation_counter import _adult
from .test_condition_service import _lend, _return

ALL = Actor(None, frozenset({"*"}))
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


def _book(settings, database, title="Les Vents 2", code="CSN009002"):
    work = make_notice(settings, title, series="Les Vents", volume="2", authors=("Autrice Fictive",),
                       publisher="Éditions Essai", year="2021")  # fmt: skip
    edition = _rows(settings, "SELECT id FROM editions WHERE work_id = ?", work)[0][0]
    (copy_id,) = catalogue.add_copies(database, edition, 1, "", None)
    connection = sqlite3.connect(settings.database_path)
    connection.execute("UPDATE copies SET status = 'available', barcode = ? WHERE id = ?", (code, copy_id))
    connection.commit()
    connection.close()
    return copy_id


def _looked_at(database, copy_id):
    report = condition.open_draft(database, copy_id, "initial", ALL)
    condition.set_summary(database, report, ALL, overall="good")
    condition.validate(database, report, ALL)
    return report


def test_carnet_page_follows_the_validated_mockup(client_as, settings, database):
    copy_id = _book(settings, database)
    page = client_as("librarian").get(f"/exemplaires/{copy_id}/etat").text
    for text in ("Déclarer l’état du livre", "Retour au livre", "Les Vents 2", "Autrice Fictive", "Éditions Essai",
                 "Comparaison des états", "Vue interactive", "Zones sélectionnées", "Déclarer une anomalie",
                 "État / Gravité", "Vérifier et enregistrer", "Enregistrer l’anomalie", "Ajouter une anomalie",
                 "Dos complet", "Ensemble des pages", "Faire glisser pour faire pivoter le livre"):  # fmt: skip
        assert text in page, text
    assert "État vérifié, inchangé" not in page  # jamais constaté : rien ne peut être dit « inchangé »
    # Sans JavaScript : la liste des parties (cases à cocher) est visible et part avec le formulaire
    assert re.search(r'data-b3-pan="liste">', page)
    assert page.count('name="zones"') == 37
    assert f'action="/exemplaires/{copy_id}/etat/declarer"' in page
    assert 'style="' not in page  # la politique de sécurité refuse les styles en ligne


def test_declaration_from_the_carnet_opens_a_draft(client_as, settings, database):
    copy_id = _book(settings, database)
    librarian = client_as("librarian")
    data = {
        "zones": ["spine_all", "pages_all", "front_cover"],
        "anomalies": ["spine.missing", "pages.tear", "pages.missing"],
        "pages_pages.tear": "12, 13, 47",
        "pages_pages.missing": "88-91",
        "gravite": "major",
        "suite": "repair_possible",
        "commentaire": "Vu au rangement",
        "retour": "/catalogue/exemplaires",
    }
    response = librarian.post(f"/exemplaires/{copy_id}/etat/declarer", data=data)
    assert response.status_code == 303
    location = response.headers["location"]
    report = int(re.search(r"/etat/constats/(\d+)", location).group(1))
    assert "retour=%2Fcatalogue%2Fexemplaires" in location and location.endswith(f"#anomalies-{report}")
    rows = _rows(settings, "SELECT zone, defect_code, page FROM condition_findings WHERE report_id = ? ORDER BY zone,"
                 " defect_code", report)  # fmt: skip
    assert rows == [("pages_all", "pages.missing", "88–91"), ("pages_all", "pages.tear", "12, 13, 47"),
                    ("spine_all", "spine.missing", None)]  # fmt: skip
    draft = librarian.get(location).text
    assert "is-spine-missing" in draft and "b3-pin" in draft and "p. 12, 13, 47" in draft
    assert f'action="/etat/constats/{report}/declarations"' in draft
    assert 'name="retour" value="/catalogue/exemplaires"' in draft  # jusqu'à la validation
    done = librarian.post(f"/etat/constats/{report}/valider", data={"retour": "/catalogue/exemplaires"})
    assert done.status_code == 303
    assert done.headers["location"] == f"/exemplaires/{copy_id}/etat?retour=%2Fcatalogue%2Fexemplaires"
    assert _rows(settings, "SELECT action FROM copy_care_decisions WHERE copy_id = ?", copy_id) == [
        ("repair_possible",)
    ]


def test_a_refused_declaration_comes_back_intact(client_as, settings, database):
    copy_id = _book(settings, database)
    data = {"zones": ["spine", "top_edge"], "anomalies": ["corner.dog_ear", "pages.tear"],
            "pages_pages.tear": "douze", "gravite": "moderate", "commentaire": "Garder ce texte"}  # fmt: skip
    response = client_as("librarian").post(f"/exemplaires/{copy_id}/etat/declarer", data=data)
    assert response.status_code == 400
    page = response.text
    assert 'id="erreurs"' in page and "ne concerne aucune des parties choisies" in page
    assert "Indiquez des numéros de page" in page
    assert re.search(r'value="spine" data-families="[^"]*" checked', page)
    assert re.search(r'value="top_edge" data-families="[^"]*" checked', page)
    assert re.search(r'value="corner.dog_ear"[^>]*checked', page)
    assert 'value="douze"' in page and "Garder ce texte" in page
    assert re.search(r'value="moderate" checked', page)
    assert _rows(settings, "SELECT COUNT(*) FROM condition_reports WHERE copy_id = ?", copy_id) == [(0,)]


def test_rights_to_declare_and_to_see_the_reader(client_as, settings, database):
    copy_id = _book(settings, database)
    _looked_at(database, copy_id)
    patron = _adult(database, card="CARTE-L11O")
    _lend(database, patron, [copy_id], {copy_id: "unchanged"})
    _return(database, copy_id, "unchanged")
    viewer = client_as("viewer")
    page = viewer.get(f"/exemplaires/{copy_id}/etat").text
    assert "Comparaison des états" in page and "Aucun changement" in page and "prêt n°" in page
    assert "Essai" not in re.search(r"Dernière mise à jour[^<]*", page).group(0)  # pas de lecteur sans le droit
    assert (
        f'action="/exemplaires/{copy_id}/etat/declarer"' not in page
    )  # consultation seule : le livre, sans formulaire
    assert "data-b3-stage" in page and 'name="zones"' not in page
    refused = viewer.post(f"/exemplaires/{copy_id}/etat/declarer", data={"zones": "spine", "anomalies": "spine.crack"})
    assert refused.status_code == 403
    assert viewer.post(f"/exemplaires/{copy_id}/etat/inchange").status_code == 403
    admin = client_as("admin").get(f"/exemplaires/{copy_id}/etat").text
    assert re.search(r"Dernière mise à jour : prêt n° \d+ · [^·<]+ · ", admin)  # le lecteur, avec le droit


def test_unchanged_records_a_validated_inspection(client_as, settings, database):
    copy_id = _book(settings, database)
    librarian = client_as("librarian")
    assert librarian.post(f"/exemplaires/{copy_id}/etat/inchange").status_code == 409  # rien d'antérieur
    _looked_at(database, copy_id)
    assert "État vérifié, inchangé" in librarian.get(f"/exemplaires/{copy_id}/etat").text
    response = librarian.post(f"/exemplaires/{copy_id}/etat/inchange", data={"retour": "/catalogue/exemplaires"})
    assert response.status_code == 303
    assert response.headers["location"] == f"/exemplaires/{copy_id}/etat?retour=%2Fcatalogue%2Fexemplaires"
    assert _rows(settings, "SELECT kind, status, unchanged FROM condition_reports WHERE copy_id = ? ORDER BY id",
                 copy_id)[-1] == ("inspection", "validated", 1)  # fmt: skip


def test_one_editor_for_the_page_and_the_counter_and_return_windows(client_as, settings, database):
    """Un seul éditeur : la page d'un constat, la fenêtre du comptoir (départ) et celle des retours montrent le livre en
    3D et la déclaration ; avec htmx, la déclaration revient à sa place, avec son message ou ses erreurs."""
    copy_id = _book(settings, database)
    librarian = client_as("librarian")
    report = condition.open_draft(database, copy_id, "initial", Actor(librarian.user_id, frozenset({"*"})))
    full = librarian.get(f"/etat/constats/{report}").text
    assert "data-dz" in full and "data-b3-stage" in full and f'id="anomalies-{report}"' in full
    assert f'hx-post="/etat/constats/{report}/declarations"' in full and 'hx-encoding="multipart/form-data"' in full
    # La fenêtre du comptoir : le brouillon de départ, avec le même éditeur et « Garder ce constat pour le prêt »
    other = _book(settings, database, "Les Vents 3", "CSN009003")
    window = librarian.post(f"/etat/comptoir/{other}", headers={**HX, "HX-Current-URL": "http://test/comptoir"})
    assert window.status_code == 200 and "data-dz" in window.text and "data-b3-stage" in window.text
    assert "Garder ce constat pour le prêt" in window.text and "cond-panel" not in window.text
    departure = int(re.search(r'data-cond-editor="(\d+)"', window.text).group(1))
    data = {"zones": ["spine_all", "pages_all"], "anomalies": ["spine.missing", "pages.tear"],
            "zones_spine.missing_liste": "1", "zones_spine.missing": "spine_all", "gravite_spine.missing": "major",
            "suite_spine.missing": "repair_possible", "zones_pages.tear_liste": "1", "zones_pages.tear": "pages_all",
            "pages_pages.tear": "12", "gravite_pages.tear": "minor", "suite_pages.tear": ""}  # fmt: skip
    done = librarian.post(f"/etat/constats/{departure}/declarations", data=data, headers=HX)
    assert done.status_code == 200 and "2 anomalies ajoutées au constat en cours" in done.text
    assert "Garder ce constat pour le prêt" in done.text  # toujours la fenêtre du départ
    rows = _rows(settings, "SELECT defect_code, severity, follow_up, page FROM condition_findings WHERE report_id = ?"
                 " ORDER BY defect_code", departure)  # fmt: skip
    assert rows == [("pages.tear", "minor", None, "12"), ("spine.missing", "major", "repair_possible", None)]
    # Refusée avec htmx : l'éditeur revient avec ses erreurs (400, affiché par la page) et rien n'est écrit
    refusal = {"zones": "spine", "anomalies": "pages.tear"}
    wrong = librarian.post(f"/etat/constats/{departure}/declarations", data=refusal, headers=HX)
    assert wrong.status_code == 400 and 'id="erreurs"' in wrong.text and "data-cond-editor" in wrong.text
    assert len(_rows(settings, "SELECT id FROM condition_findings WHERE report_id = ?", departure)) == 2
    # L'ajout d'une anomalie à l'unité, sans écran, reste possible (contrat de l'éditeur L9)
    single = {"zone": "front_cover", "position": "top_right", "anomalie": "cover.scratch", "gravite": "minor"}
    assert librarian.post(f"/etat/constats/{report}/anomalies", data=single, headers=HX).status_code == 200
    assert librarian.post(f"/etat/constats/{report}/zone", data={"zone": "spine"}).status_code in (404, 405)


def test_remark_proposed_through_the_declaration(client_as, settings, database):
    copy_id = _book(settings, database)
    librarian = client_as("librarian")
    report = condition.open_draft(database, copy_id, "initial", Actor(librarian.user_id, frozenset({"*"})))
    data = {"zones": ["front_cover", "spine"], "action": "remarque", "remarque_famille": "cover",
            "remarque_libelle": "Étiquette de prix collée", "gravite": "minor"}  # fmt: skip
    response = librarian.post(f"/etat/constats/{report}/declarations", data=data)
    assert response.status_code == 303
    rows = _rows(settings, "SELECT f.zone, t.status FROM condition_findings f JOIN condition_defect_types t"
                 " ON t.id = f.defect_type_id WHERE f.report_id = ?", report)  # fmt: skip
    assert rows == [("front_cover", "proposed")]  # le dos n'a pas la famille « couverture »
    # Une remarque qui ne se poserait sur aucune partie choisie n'entre pas dans le référentiel
    proposed = "SELECT COUNT(*) FROM condition_defect_types WHERE status = 'proposed'"
    count = _rows(settings, proposed)
    data = {"zones": ["spine"], "action": "remarque", "remarque_famille": "cover", "remarque_libelle": "Autocollant"}
    refused = librarian.post(f"/etat/constats/{report}/declarations", data=data)
    assert refused.status_code == 400 and "Choisissez d’abord une partie" in refused.text
    assert _rows(settings, proposed) == count
    # Une erreur d'une autre partie de la page (état général) ne s'affiche pas dans la déclaration
    other = librarian.post(f"/etat/constats/{report}/resume", data={"etat": "inconnu"},
                           headers={**HX, "HX-Current-URL": f"http://test/etat/constats/{report}"})  # fmt: skip
    assert other.status_code == 400 and "La déclaration n’est pas enregistrée" not in other.text


def test_validated_report_page_shows_the_book_read_only(client_as, settings, database):
    copy_id = _book(settings, database)
    report = condition.open_draft(database, copy_id, "initial", ALL)
    condition.declare(database, report, condition.DeclarationInput.shared(("spine_all",), ("spine.missing",)), ALL)
    condition.validate(database, report, ALL)
    page = client_as("librarian").get(f"/etat/constats/{report}").text
    assert "data-b3-stage" in page and "is-spine-missing" in page
    assert "data-dz" not in page and 'class="b3-part' in page and '<button type="button" class="b3-part' not in page


def _png(color=(120, 40, 40)) -> bytes:
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (80, 80), color).save(buffer, "PNG")
    return buffer.getvalue()


def test_several_anomalies_each_with_its_severity_and_photo_in_one_send(client_as, settings, database):
    copy_id = _book(settings, database)
    librarian = client_as("librarian")
    data = {
        "zones": ["spine_all", "pages_all"],
        "anomalies": ["spine.missing", "pages.tear", "pages.missing"],
        "zones_spine.missing_liste": "1", "zones_spine.missing": "spine_all",
        "gravite_spine.missing": "major", "suite_spine.missing": "repair_possible", "commentaire_spine.missing": "",
        "zones_pages.tear_liste": "1", "zones_pages.tear": "pages_all", "pages_pages.tear": "12",
        "gravite_pages.tear": "minor", "suite_pages.tear": "", "commentaire_pages.tear": "En marge",
        "zones_pages.missing_liste": "1", "zones_pages.missing": "pages_all", "pages_pages.missing": "47",
        "gravite_pages.missing": "major", "suite_pages.missing": "",
    }  # fmt: skip
    files = {"photo_pages.tear": ("dechirure.png", _png(), "image/png")}
    response = librarian.post(f"/exemplaires/{copy_id}/etat/declarer", data=data, files=files)
    assert response.status_code == 303
    report = int(re.search(r"/etat/constats/(\d+)", response.headers["location"]).group(1))
    rows = _rows(settings, "SELECT defect_code, page, severity, follow_up, comment FROM condition_findings"
                 " WHERE report_id = ? ORDER BY defect_code", report)  # fmt: skip
    assert rows == [
        ("pages.missing", "47", "major", None, None),
        ("pages.tear", "12", "minor", None, "En marge"),
        ("spine.missing", None, "major", "repair_possible", None),
    ]
    photo = _rows(settings, "SELECT f.defect_code FROM condition_photos p JOIN condition_findings f ON f.lineage ="
                  " p.lineage AND f.report_id = p.report_id WHERE p.report_id = ?", report)  # fmt: skip
    assert photo == [("pages.tear",)]


def test_a_bad_photo_refuses_the_whole_send(client_as, settings, database):
    copy_id = _book(settings, database)
    data = {"zones": "spine_all", "anomalies": "spine.missing", "gravite_spine.missing": "major"}
    files = {"photo_spine.missing": ("note.png", b"pas une image", "image/png")}
    response = client_as("librarian").post(f"/exemplaires/{copy_id}/etat/declarer", data=data, files=files)
    assert response.status_code == 400 and "n’est pas une image" in response.text
    assert _rows(settings, "SELECT COUNT(*) FROM condition_reports WHERE copy_id = ?", copy_id) == [(0,)]


def test_without_javascript_the_cards_come_from_the_server(client_as, settings, database):
    copy_id = _book(settings, database)
    data = {"zones": ["spine_all", "pages_all"], "anomalies": ["spine.missing", "pages.tear"], "action": "preciser"}
    page = client_as("librarian").post(f"/exemplaires/{copy_id}/etat/declarer", data=data)
    assert page.status_code == 200
    assert re.findall(r'data-dz-card="(?!__CODE__)([^"]+)"', page.text) == ["spine.missing", "pages.tear"]
    assert 'name="gravite_pages.tear"' in page.text and 'name="pages_pages.tear"' in page.text
    assert 'name="pages_spine.missing"' not in page.text  # pas de pages pour le dos
    assert re.search(r'name="zones_pages.tear" value="pages_all" checked', page.text)
    assert "Préciser les anomalies cochées" in page.text  # dans <noscript>
    assert _rows(settings, "SELECT COUNT(*) FROM condition_reports WHERE copy_id = ?", copy_id) == [(0,)]


def test_counter_and_return_offer_the_two_levels_of_control(client_as, settings, database):
    copy_id = _book(settings, database)
    _looked_at(database, copy_id)
    patron = _adult(database, card="CARTE-NIVEAUX")
    _lend(database, patron, [copy_id], {copy_id: "unchanged"})
    panel = client_as("librarian").get(f"/etat/retour/{copy_id}").text
    assert "État vérifié, inchangé" in panel and "Contrôle détaillé" in panel
    assert 'data-cond-confirm="Vous avez examiné ce livre' in panel  # validation explicite
    assert "data-b3-stage" in panel and "Aucun changement constaté" not in panel  # état au départ, sur le livre 3D
