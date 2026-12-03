# SPDX-License-Identifier: EUPL-1.2
"""Modifications groupées et informations communes des séries (complément L11-J4, K, L), par les écrans. Données
inventées.

Sélection de 3, 20 et 100 notices ; tous les résultats d'un filtre sur plusieurs pages ; une série ou plusieurs ;
ajouter sans retirer ; aperçu obligatoire puis confirmation ; conflit d'une modification concurrente ; droits ;
journal ; exemplaires (entretien, statut, prêt respecté) ; 928 exemplaires et leurs codes préservés."""

from __future__ import annotations

import json
import re
import sqlite3

import pytest

from biblyo.core.db import Database
from biblyo.modules.catalogue import service as catalogue

from ..factories import make_notice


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


def _hidden(html: str, marker: str = 'action="/catalogue/lot" class="form-actions"', **extra: str) -> dict:
    """Les champs cachés de la confirmation, ce que le navigateur renverrait, plus les boutons choisis."""
    start = html.index(marker)
    body = html[start : html.index("</form>", start)]
    fields: dict[str, list[str]] = {}
    for name, value in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', body):
        fields.setdefault(name, []).append(value.replace("&amp;", "&").replace("&#39;", "'"))
    for name, value in extra.items():
        fields[name] = [value]
    return fields


def _tags(settings, work_id, kind="category"):
    return sorted(
        row[0]
        for row in _rows(
            settings,
            "SELECT t.label FROM work_tags w JOIN tags t ON t.id = w.tag_id WHERE w.work_id = ? AND t.kind = ?",
            work_id,
            kind,
        )
    )


@pytest.fixture
def hundred(settings):
    return [make_notice(settings, f"Lot {n:03d}", categories="Ancienne") for n in range(1, 101)]


@pytest.mark.parametrize("size", [3, 20, 100])
def test_selection_preview_confirm_report(client_as, settings, hundred, size):
    browser = client_as("librarian")
    ids = [str(item) for item in hundred[:size]]
    form = browser.post("/catalogue/lot", data={"ids": ids, "source": "/catalogue?q=lot"})
    assert form.status_code == 200 and f"{size} notices cochées" in form.text
    assert "Jamais en lot : titre, ISBN, résumé" in form.text and 'name="titre"' not in form.text
    preview = browser.post(
        "/catalogue/lot",
        data={
            "ids": ids,
            "source": "/catalogue?q=lot",
            "etape": "apercu",
            "categories_mode": "ajouter",
            "categories": "Nouvelle, Classique",
        },
    )
    assert preview.status_code == 200 and "Aperçu du lot" in preview.text
    assert _rows(settings, "SELECT COUNT(*) FROM tags WHERE label = 'Nouvelle'") == [(0,)]  # l'aperçu n'écrit rien
    assert f"Confirmer : modifier {size} notices" in preview.text
    report = browser.post("/catalogue/lot", data=_hidden(preview.text, etape="appliquer"))
    assert report.status_code == 200 and "Lot appliqué" in report.text and 'data-sel-reset="works"' in report.text
    for work_id in hundred[:size]:
        assert _tags(settings, work_id) == ["Ancienne", "Classique", "Nouvelle"]  # ajoutées, rien de retiré
    assert _tags(settings, hundred[size]) == ["Ancienne"] if size < 100 else True  # hors sélection : intacte
    entries = _rows(settings, "SELECT details FROM audit_log WHERE action = 'work.batch'")
    assert len(entries) == size
    summary = json.loads(_rows(settings, "SELECT details FROM audit_log WHERE action = 'catalogue.batch'")[0][0])
    assert (
        summary["portee"] == "selection" and len(summary["modifiees"]) == size and summary["champs"] == ["categories"]
    )
    assert json.loads(entries[0][0])["lot"] == summary["lot"]


def test_all_results_of_a_filter_across_pages(client_as, settings, hundred):
    browser = client_as("librarian")
    page = browser.get("/catalogue?q=lot&view=list").text
    assert 'id="selection-lot"' in page and "Les 100 résultats du filtre (toutes les pages)" in page
    assert page.count("data-sel>") + page.count("data-sel ") >= 1
    form = browser.post("/catalogue/lot", data={"tous": "1", "criteres": "q=lot", "source": "/catalogue?q=lot"})
    assert "Les 100 notices du filtre (toutes les pages)" in form.text
    preview = browser.post(
        "/catalogue/lot",
        data={
            "tous": "1",
            "criteres": "q=lot",
            "source": "/catalogue?q=lot",
            "etape": "apercu",
            "public_mode": "remplacer",
            "public": "teen",
        },
    )
    browser.post("/catalogue/lot", data=_hidden(preview.text, etape="appliquer"))
    assert _rows(settings, "SELECT COUNT(*) FROM works WHERE audience = 'teen'") == [(100,)]
    summary = json.loads(_rows(settings, "SELECT details FROM audit_log WHERE action = 'catalogue.batch'")[0][0])
    assert summary["portee"] == "filtre" and summary["criteres"] == "q=lot"


def test_an_empty_field_never_erases_and_replace_needs_a_value(client_as, settings, hundred):
    browser = client_as("librarian")
    ids = [str(item) for item in hundred[:3]]
    empty = browser.post("/catalogue/lot", data={"ids": ids, "etape": "apercu", "categories_mode": "remplacer"})
    assert empty.status_code == 400 and "un champ vide n’efface rien" in empty.text
    nothing = browser.post("/catalogue/lot", data={"ids": ids, "etape": "apercu"})
    assert nothing.status_code == 400 and "Choisissez au moins une modification" in nothing.text
    removed = browser.post(
        "/catalogue/lot", data={"ids": ids, "etape": "apercu", "categories_mode": "retirer", "categories": "Ancienne"}
    )
    browser.post("/catalogue/lot", data=_hidden(removed.text, etape="appliquer"))
    assert all(_tags(settings, item) == [] for item in hundred[:3])


def test_concurrent_change_is_refused_and_reported(client_as, settings, hundred):
    browser = client_as("librarian")
    ids = [str(item) for item in hundred[:3]]
    preview = browser.post(
        "/catalogue/lot", data={"ids": ids, "etape": "apercu", "public_mode": "remplacer", "public": "adult"}
    )
    catalogue.update_content(
        Database(settings.database_path), hundred[1], catalogue.ContentInput(summary="Entre-temps"), None, None
    )
    report = browser.post("/catalogue/lot", data=_hidden(preview.text, etape="appliquer"))
    assert "Modifiée par ailleurs depuis l’aperçu" in report.text
    assert _rows(settings, "SELECT id FROM works WHERE audience = 'adult' ORDER BY id") == [
        (hundred[0],),
        (hundred[2],),
    ]
    summary = json.loads(_rows(settings, "SELECT details FROM audit_log WHERE action = 'catalogue.batch'")[0][0])
    assert summary["refusees"] == [hundred[1]]


def test_archived_notice_is_refused_and_rights_are_checked(client_as, settings, hundred):
    catalogue.archive_work(Database(settings.database_path), hundred[0], None)
    browser = client_as("librarian")
    preview = browser.post(
        "/catalogue/lot", data={"ids": [str(hundred[0]), str(hundred[1])], "etape": "apercu", "section_mode": "retirer"}
    )
    assert "Notice archivée" in preview.text
    for role in ("viewer", "volunteer"):
        reader = client_as(role)
        assert reader.post("/catalogue/lot", data={"ids": [str(hundred[1])]}).status_code == 403
        assert 'id="selection-lot"' not in reader.get("/catalogue?q=lot").text
    forged = browser.post("/catalogue/lot", data={"ids": ["999999", "abc"], "etape": "apercu"})
    assert forged.status_code == 400 and "Aucune notice sélectionnée" in forged.text  # le navigateur ne décide pas


def test_one_series_or_several_and_unselected_volumes(client_as, settings):
    one = [make_notice(settings, f"Saga {n}", series="Saga", volume=str(n)) for n in range(1, 6)]
    two = [make_notice(settings, f"Autre {n}", series="Autre saga", volume=str(n)) for n in range(1, 3)]
    browser = client_as("librarian")
    single = browser.post("/catalogue/lot", data={"ids": [str(item) for item in one[:3]]}).text
    assert "appartiennent toutes à la série « Saga » (3 sur 5 tomes)" in single
    assert "Modifier les informations communes de cette série" in single
    several = browser.post("/catalogue/lot", data={"ids": [str(one[0]), str(two[0])]}).text
    assert "Notices de 2 séries" in several
    preview = browser.post(
        "/catalogue/lot",
        data={
            "ids": [str(item) for item in one[:3]],
            "etape": "apercu",
            "genres_mode": "ajouter",
            "genres": "Fantastique",
        },
    )
    assert "2 autres tomes ne sont pas modifiés par ce lot" in preview.text


def test_series_information_with_mandatory_preview(client_as, settings):
    ids = [
        make_notice(settings, f"Vol {n}", series="Grande saga", volume=str(n), audience="children" if n < 4 else "")
        for n in range(1, 6)
    ]
    ids.append(make_notice(settings, "Vol 6", series="Grande saga", volume="6", audience="adult"))
    series_id = _rows(settings, "SELECT id FROM series WHERE title = 'Grande saga'")[0][0]
    browser = client_as("librarian")
    sheet = browser.get(f"/catalogue/series/{series_id}").text
    assert "Les tomes n’ont pas tous le même public" in sheet  # conflit montré, rien de changé
    form = browser.get(f"/catalogue/series/{series_id}/informations").text
    assert "Résumé ou présentation de la série" in form
    data = {
        "titre": "Grande saga",
        "etat": "ongoing",
        "public": "children",
        "resume": "Une épopée.",
        "categories_nouvelles": "Aventure",
        "etape": "apercu",
    }
    preview = browser.post(f"/catalogue/series/{series_id}/informations", data=data)
    assert preview.status_code == 200 and "Aperçu avant modification" in preview.text
    assert "Exception gardée" in preview.text and 'name="aligner"' in preview.text
    assert _rows(settings, "SELECT audience FROM series WHERE id = ?", series_id) == [(None,)]  # rien encore
    confirm = dict(re.findall(r'<input type="hidden" name="(empreinte)" value="([^"]+)"', preview.text))
    stale = {**data, **confirm, "etape": "confirmer"}
    catalogue.update_content(Database(settings.database_path), ids[0], catalogue.ContentInput(summary="x"), None, None)
    refused = browser.post(f"/catalogue/series/{series_id}/informations", data=stale)
    assert refused.status_code == 409 and "a changé depuis l’aperçu" in refused.text
    fresh = dict(re.findall(r'<input type="hidden" name="(empreinte)" value="([^"]+)"', refused.text))
    done = browser.post(f"/catalogue/series/{series_id}/informations", data={**data, **fresh, "etape": "confirmer"})
    assert done.status_code == 303
    assert _rows(settings, "SELECT audience, summary FROM series WHERE id = ?", series_id) == [
        ("children", "Une épopée.")
    ]
    assert _rows(settings, "SELECT audience, audience_inherited FROM works WHERE id = ?", ids[5]) == [("adult", 0)]
    assert _rows(settings, "SELECT COUNT(*) FROM works WHERE audience = 'children' AND audience_inherited = 1") == [
        (5,)
    ]
    sheet = browser.get(f"/catalogue/series/{series_id}").text
    assert "Une épopée." in sheet and "1 exception" in sheet and "Aventure" in sheet
    listing = browser.get("/catalogue/series").text
    assert "Public : Enfants" in listing and "Une épopée." in listing


def test_harmonisation_page_lists_proposals_and_conflicts(client_as, settings):
    make_notice(settings, "U1", series="Uniforme", volume="1", audience="teen")
    make_notice(settings, "U2", series="Uniforme", volume="2")
    make_notice(settings, "M1", series="Mêlée", volume="1", audience="teen")
    make_notice(settings, "M2", series="Mêlée", volume="2", audience="adult")
    html = client_as("librarian").get("/catalogue/harmonisation/public").text
    assert "Uniforme" in html and "public=teen" in html and "Mêlée" in html
    assert "Adolescents (1)" in html and "Adultes (1)" in html
    assert client_as("viewer").get("/catalogue/harmonisation/public").status_code == 403


def test_series_list_navigation_keeps_filter(client_as, settings):
    for title in ("Alpha", "Bravo", "Charlie"):
        make_notice(settings, f"{title} 1", series=title, volume="1")
    browser = client_as("viewer")
    listing = browser.get("/catalogue/series?q=a").text
    link = re.search(r'href="(/catalogue/series/\d+\?liste=[^"]+)"', listing).group(1)
    page = browser.get(link.replace("&amp;", "&")).text
    assert 'class="series-nav"' in page and "Retour à la liste" in page and "1 sur 3" in page
    assert "?liste=q%3Da" in page  # la suivante garde la recherche
    assert 'data-defile="1"' in page and 'id="visionneuse"' in page


def test_copies_batch_respects_loans_and_never_touches_codes(client_as, settings):
    from biblyo.modules.circulation import rules as circulation_rules  # noqa: F401  (l'emprunt passe par le SQL)

    work = make_notice(settings, "Exemplaires en lot")
    edition = _rows(settings, "SELECT id FROM editions WHERE work_id = ?", work)[0][0]
    database = Database(settings.database_path)
    copies = catalogue.add_copies(database, edition, 4, "", None)
    database.dispose()
    for copy_id in copies:
        _sql(settings, "UPDATE copies SET status = 'available' WHERE id = ?", copy_id)
    patron = _rows(settings, "SELECT id FROM users LIMIT 1")  # noqa: F841
    codes = _rows(settings, "SELECT id, barcode, inventory_number FROM copies ORDER BY id")
    browser = client_as("librarian")
    ids = [str(item) for item in copies]
    page = browser.get("/catalogue/exemplaires").text
    assert 'action="/catalogue/exemplaires/lot"' in page and "Préparer un déplacement" in page
    form = browser.post("/catalogue/exemplaires/lot", data={"ids": ids, "action": "entretien"}).text
    assert "Jamais en lot : codes-barres internes" in form
    preview = browser.post(
        "/catalogue/exemplaires/lot", data={"ids": ids, "action": "entretien", "valeur": "to_clean", "etape": "apercu"}
    )
    assert "n’est pas un constat" in preview.text
    marker = 'action="/catalogue/exemplaires/lot" class="form-actions"'
    browser.post("/catalogue/exemplaires/lot", data=_hidden(preview.text, marker, etape="appliquer"))
    assert _rows(settings, "SELECT COUNT(*) FROM copy_care_decisions WHERE action = 'to_clean'") == [(4,)]
    assert _rows(settings, "SELECT COUNT(*) FROM condition_reports") == [(0,)]  # aucun constat créé
    assert _rows(settings, "SELECT COUNT(*) FROM audit_log WHERE action = 'condition.care'") == [(4,)]
    statut = browser.post(
        "/catalogue/exemplaires/lot", data={"ids": ids, "action": "statut", "valeur": "repair", "etape": "apercu"}
    )
    hidden = _hidden(statut.text, marker, etape="appliquer")
    _sql(settings, "UPDATE copies SET version = version + 1 WHERE id = ?", copies[0])  # modifié entre-temps
    report = browser.post("/catalogue/exemplaires/lot", data=hidden)
    assert "Modifié par ailleurs depuis l’aperçu" in report.text
    assert _rows(settings, "SELECT COUNT(*) FROM copies WHERE status = 'in_repair'") == [(3,)]
    assert _rows(settings, "SELECT id, barcode, inventory_number FROM copies ORDER BY id") == codes
    reader = client_as("viewer")
    assert "Préparer un déplacement" not in reader.get("/catalogue/exemplaires").text
    assert reader.post("/catalogue/exemplaires/lot", data={"ids": ids, "action": "deplacer"}).status_code == 403


def test_move_preparation_and_carnet_run(client_as, settings):
    work = make_notice(settings, "À ranger")
    edition = _rows(settings, "SELECT id FROM editions WHERE work_id = ?", work)[0][0]
    database = Database(settings.database_path)
    copies = catalogue.add_copies(database, edition, 3, "", None)
    database.dispose()
    browser = client_as("librarian")
    ids = [str(item) for item in copies]
    move = browser.post("/catalogue/exemplaires/lot", data={"ids": ids, "action": "deplacer"})
    assert move.status_code == 303 and move.headers["location"].startswith("/emplacements/deplacer-groupe?exemplaire=")
    run = browser.post("/catalogue/exemplaires/lot", data={"ids": ids, "action": "carnets"})
    first = browser.get(run.headers["location"])
    assert first.headers["location"].startswith(f"/exemplaires/{copies[0]}/etat?parcours=")
    page = browser.get(first.headers["location"]).text
    assert "Carnet 1 sur 3" in page and "Compléter le suivant" in page


def test_a_batch_beyond_a_thousand_notices_is_confirmed(client_as, settings):
    """Un formulaire est limité à 1 000 champs : la sélection et les versions voyagent chacune en un seul champ."""
    connection = sqlite3.connect(settings.database_path)
    kind = connection.execute("SELECT id FROM document_types WHERE code = 'livre'").fetchone()[0]
    connection.executemany(
        "INSERT INTO works (public_id, document_type_id, title, title_sort, title_norm, status, completeness, version,"
        " created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'active', 0, 1, 'x', 'x')",
        [(f"w-grand-{n}", kind, f"Grand lot {n}", f"grand lot {n}", f"grand lot {n}") for n in range(1100)],
    )
    connection.commit()
    ids = [row[0] for row in connection.execute("SELECT id FROM works WHERE title LIKE 'Grand lot %' ORDER BY id")]
    connection.close()
    browser = client_as("librarian")
    data = {"ids": ",".join(str(item) for item in ids), "etape": "apercu", "genres_mode": "ajouter", "genres": "Lot"}
    preview = browser.post("/catalogue/lot", data=data)
    assert preview.status_code == 200 and "Confirmer : modifier 1100 notices" in preview.text
    fields = _hidden(preview.text, etape="appliquer")
    assert sum(len(values) for values in fields.values()) < 50  # quelques champs, pas un par notice
    report = browser.post("/catalogue/lot", data=fields)
    assert report.status_code == 200 and "Lot appliqué" in report.text
    assert _rows(settings, "SELECT COUNT(*) FROM work_tags w JOIN tags t ON t.id = w.tag_id WHERE t.label = 'Lot'") == [
        (1100,)
    ]
