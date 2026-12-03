# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état en 3D (lot L11-O), règles du service sur une base réelle. Données inventées.

Déclaration en quatre étapes : chaque anomalie cochée sur chaque partie choisie qu'elle concerne, jamais ailleurs ;
ensembles complets (dos, pages…) ; pages propres à chaque anomalie ; dos absent ; suite à donner devenue décision
d'entretien à la validation, une seule fois ; « État vérifié, inchangé » jamais sans constat antérieur ; constats
validés intouchables ; rien d'inventé (aucun constat, aucune anomalie ne naît sans déclaration)."""

from __future__ import annotations

import sqlite3

import pytest

from biblyo.core.db import Database
from biblyo.core.errors import BusinessError, FormErrors
from biblyo.modules.catalogue import service as catalogue
from biblyo.modules.condition import scene, views
from biblyo.modules.condition import service as condition
from biblyo.modules.condition.service import Actor, DeclarationInput, DeclarationItem, FindingInput

from ..factories import make_notice, make_user

ALL = Actor(None, frozenset({"*"}))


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


def _copy(settings, database, title="Les Brumes 1"):
    work = make_notice(settings, title, series="Les Brumes", volume="1", authors=("Auteur Fictif",))
    edition = _rows(settings, "SELECT id FROM editions WHERE work_id = ?", work)[0][0]
    (copy_id,) = catalogue.add_copies(database, edition, 1, "", None)
    return copy_id


def _draft(database, copy_id, kind="initial"):
    return condition.open_draft(database, copy_id, kind, ALL)


def _findings(settings, report_id):
    return _rows(
        settings,
        "SELECT zone, defect_code, page, position, severity, follow_up, change FROM condition_findings"
        " WHERE report_id = ? ORDER BY zone, defect_code",
        report_id,
    )


def test_each_defect_goes_on_each_chosen_part_it_concerns(settings, database):
    copy_id = _copy(settings, database)
    report = _draft(database, copy_id)
    data = DeclarationInput.shared(
        zones=("front_cover", "spine_all", "pages_all"),
        defects=("pages.tear", "pages.missing", "spine.missing"),
        pages={"pages.tear": "12, 13, 47", "pages.missing": "p. 88 à 91"},
        severity="major",
        follow_up="monitor",
        comment="Vu au rangement",
    )
    plan = condition.declare(database, report, data, ALL)
    assert plan.idle_zones == ("Première de couverture",)  # aucune anomalie cochée ne la concerne : rien n'y va
    assert _findings(settings, report) == [
        ("pages_all", "pages.missing", "88–91", None, "major", "monitor", "new"),
        ("pages_all", "pages.tear", "12, 13, 47", None, "major", "monitor", "new"),
        ("spine_all", "spine.missing", None, None, "major", "monitor", "new"),
    ]
    assert _rows(settings, "SELECT status, overall FROM condition_reports WHERE id = ?", report) == [("draft", "good")]


def test_one_defect_on_several_parts_gets_one_finding_per_part(settings, database):
    copy_id = _copy(settings, database)
    report = _draft(database, copy_id)
    data = DeclarationInput.shared(("front_cover", "back_cover", "cover_all"), ("cover.damaged",), positions={
        "front_cover": "top_right", "back_cover": "nowhere", "cover_all": "whole"})  # fmt: skip
    condition.declare(database, report, data, ALL)
    rows = _findings(settings, report)
    assert [(zone, position) for zone, _c, _p, position, *_rest in rows] == [
        ("back_cover", None),  # une position inconnue n'est pas gardée
        ("cover_all", None),
        ("front_cover", "top_right"),  # la position précise choisie sur la vue 2D
    ]
    lineages = _rows(settings, "SELECT COUNT(DISTINCT lineage) FROM condition_findings WHERE report_id = ?", report)
    assert lineages == [(3,)]  # trois anomalies distinctes, chacune suivie d'un constat au suivant


@pytest.mark.parametrize(
    ("data", "key"),
    [
        (DeclarationInput.shared((), ("pages.tear",)), "zones"),
        (DeclarationInput.shared(("nulle_part",), ("pages.tear",)), "zones"),
        (DeclarationInput.shared(("spine",), ()), "anomalies"),
        (DeclarationInput.shared(("spine",), ("inconnue",)), "anomalies"),
        (DeclarationInput.shared(("spine",), ("pages.tear",)), "anomalie_pages.tear"),
        (DeclarationInput.shared(("pages_all",), ("pages.tear",), {"pages.tear": "douze"}), "pages_pages.tear"),
        (DeclarationInput.shared(("spine",), ("spine.crack",), severity="terrible"), "gravite_spine.crack"),
        (DeclarationInput.shared(("spine",), ("spine.crack",), follow_up="plus tard"), "suite_spine.crack"),
        (DeclarationInput.shared(("spine",), ("spine.crack",), comment="x" * 501), "commentaire_spine.crack"),
        (DeclarationInput(("spine",), (DeclarationItem("spine.crack", ("top_edge",)),)), "zones_spine.crack"),
        (DeclarationInput(("spine",), (DeclarationItem("spine.crack", ()),)), "zones_spine.crack"),
    ],
)
def test_declarations_are_refused_whole(settings, database, data, key):
    copy_id = _copy(settings, database)
    report = _draft(database, copy_id)
    with pytest.raises(FormErrors) as refused:
        condition.declare(database, report, data, ALL)
    assert key in refused.value.fields
    assert _findings(settings, report) == []  # rien d'enregistré à moitié


def test_too_many_findings_at_once_are_refused(settings, database):
    copy_id = _copy(settings, database)
    report = _draft(database, copy_id)
    zones = ("front_cover", "back_cover", "cover_all", "jacket_front", "jacket_flap_front", "jacket_flap_back",
             "front_border_top", "front_border_fore", "front_border_bottom")  # fmt: skip
    defects = ("cover.scratch", "cover.crease", "cover.tear", "cover.stain")
    with pytest.raises(FormErrors) as refused:
        condition.declare(database, report, DeclarationInput.shared(zones, defects), ALL)
    assert "30" in refused.value.fields["zones"]


def test_follow_up_becomes_a_care_decision_once_at_validation(settings, database):
    copy_id = _copy(settings, database)
    report = _draft(database, copy_id)
    repair = DeclarationInput.shared(("spine_all",), ("spine.missing",), follow_up="repair_possible")
    condition.declare(database, report, repair, ALL)
    condition.declare(
        database, report, DeclarationInput.shared(("edges_all",), ("edges.dirt",), follow_up="to_clean"), ALL
    )
    condition.declare(
        database, report, DeclarationInput.shared(("front_cover",), ("cover.scratch",), follow_up="monitor"), ALL
    )
    assert _rows(settings, "SELECT COUNT(*) FROM copy_care_decisions") == [(0,)]  # rien avant la validation
    condition.validate(database, report, ALL)
    decisions = _rows(settings, "SELECT action, report_id FROM copy_care_decisions WHERE copy_id = ? ORDER BY id",
                      copy_id)  # fmt: skip
    assert decisions == [("to_clean", report), ("repair_possible", report)]  # la réparation, plus récente, fait foi
    # Le contrôle suivant reprend les anomalies et leur suite, sans redécider l'entretien
    second = _draft(database, copy_id, "inspection")
    assert {row[5] for row in _findings(settings, second)} == {"repair_possible", "to_clean", "monitor"}
    # Même aggravée, une anomalie reprise ne redécide pas son entretien : personne ne l'a choisi de nouveau
    lineage = _rows(settings, "SELECT lineage FROM condition_findings WHERE report_id = ? AND zone = 'spine_all'",
                    second)[0][0]  # fmt: skip
    condition.update_finding(database, second, lineage, ALL, change="worsened", severity="critical")
    condition.set_summary(database, second, ALL, overall="poor")
    condition.validate(database, second, ALL)
    assert len(_rows(settings, "SELECT id FROM copy_care_decisions WHERE copy_id = ?", copy_id)) == 2
    # Une révision du premier constat non plus : ses anomalies restent « nouvelles », la décision existe déjà
    revision = condition.start_revision(database, report, "Coquille dans la note", ALL)
    condition.validate(database, revision, ALL)
    assert len(_rows(settings, "SELECT id FROM copy_care_decisions WHERE copy_id = ?", copy_id)) == 2


def test_validated_reports_take_no_declaration(settings, database):
    copy_id = _copy(settings, database)
    report = _draft(database, copy_id)
    condition.add_finding(database, report, FindingInput("cover.scratch", "front_cover"), ALL)
    condition.validate(database, report, ALL)
    with pytest.raises(BusinessError):
        condition.declare(database, report, DeclarationInput.shared(("spine",), ("spine.crack",)), ALL)
    with sqlite3.connect(settings.database_path) as connection, pytest.raises(sqlite3.IntegrityError):
        connection.execute("UPDATE condition_findings SET follow_up = 'monitor' WHERE report_id = ?", (report,))


def test_declaring_from_the_carnet_reuses_the_persons_draft(settings, database):
    copy_id = _copy(settings, database)
    crack = DeclarationInput.shared(("spine",), ("spine.crack",))
    first, _plan = condition.declare_on_copy(database, copy_id, crack, ALL, kind="initial")
    dirt = DeclarationInput.shared(("top_edge",), ("edges.dirt",))
    again, _plan = condition.declare_on_copy(database, copy_id, dirt, ALL, kind="initial")
    assert first == again
    assert _rows(settings, "SELECT kind, status FROM condition_reports WHERE copy_id = ?", copy_id) == [
        ("initial", "draft")
    ]
    # Refusée, la déclaration n'ouvre pas de brouillon pour rien
    other = _copy(settings, database, "Les Brumes 2")
    with pytest.raises(FormErrors):
        condition.declare_on_copy(database, other, DeclarationInput.shared(("spine",), ("pages.tear",)), ALL)
    assert _rows(settings, "SELECT COUNT(*) FROM condition_reports WHERE copy_id = ?", other) == [(0,)]


def test_a_volunteer_without_the_right_cannot_declare(settings, database):
    copy_id = _copy(settings, database)
    viewer = Actor(make_user(settings, "lecture-seule", "viewer"), frozenset({"condition.view"}))
    with pytest.raises(BusinessError):
        condition.declare_on_copy(database, copy_id, DeclarationInput.shared(("spine",), ("spine.crack",)), viewer)
    with pytest.raises(BusinessError):
        condition.record_unchanged(database, copy_id, viewer)


def test_unchanged_needs_a_previous_report_and_invents_nothing(settings, database):
    copy_id = _copy(settings, database)
    with pytest.raises(BusinessError, match="Aucun constat antérieur"):
        condition.record_unchanged(database, copy_id, ALL)
    assert _rows(settings, "SELECT COUNT(*) FROM condition_reports WHERE copy_id = ?", copy_id) == [(0,)]
    report = _draft(database, copy_id)
    torn = DeclarationInput.shared(("pages_all",), ("pages.torn_out",), {"pages.torn_out": "5"})
    condition.declare(database, report, torn, ALL)
    condition.validate(database, report, ALL)
    checked = condition.record_unchanged(database, copy_id, ALL)
    assert _rows(settings, "SELECT kind, status, unchanged, loan_id FROM condition_reports WHERE id = ?", checked) == [
        ("inspection", "validated", 1, None)
    ]
    assert _findings(settings, checked) == [("pages_all", "pages.torn_out", "5", None, "minor", None, "existing")]


def test_the_3d_scene_shows_a_missing_spine_and_its_pins(settings, database):
    copy_id = _copy(settings, database)
    report = _draft(database, copy_id)
    both = DeclarationInput.shared(("spine_all", "pages_all"), ("spine.missing", "pages.tear"), {"pages.tear": "12-14"})
    condition.declare(database, report, both, ALL)
    with database.session() as session:
        current = views.report_view(session, report)
        card = scene.book_card(session, copy_id)
    assert current is not None and card is not None
    assert card.title == "Les Brumes 1" and card.authors == "Auteur Fictif" and card.shape == "bd"
    shown = scene.scene_of(card, current.findings, interactive=True, prefix="t")
    assert shown.spine_missing
    assert {pin.face for pins in shown.pins.values() for pin in pins} == {"spine", "fore"}
    assert [item.page_text for item in current.findings if item.page] == ["p. 12–14"]
    assert next(item for item in current.findings if item.page).page_count == 3


def test_each_anomaly_keeps_its_own_severity_follow_up_pages_and_note(settings, database):
    """L'exemple du titulaire : dos complet absent (important, réparation à examiner), page 12 légèrement déchirée
    (faible), page 47 manquante (important) — un seul envoi, une seule validation, rien de perdu de leurs
    différences."""
    copy_id = _copy(settings, database)
    report = _draft(database, copy_id)
    data = DeclarationInput(
        ("spine_all", "pages_all"),
        (
            DeclarationItem("spine.missing", severity="major", follow_up="repair_possible", comment="Dos parti"),
            DeclarationItem("pages.tear", pages="12", severity="minor", comment="Petite déchirure en marge"),
            DeclarationItem("pages.missing", pages="p. 47", severity="major"),
        ),
    )
    plan = condition.declare(database, report, data, ALL)
    assert len(plan.lineages) == 3 and plan.idle_zones == ()
    assert _findings(settings, report) == [
        ("pages_all", "pages.missing", "47", None, "major", None, "new"),
        ("pages_all", "pages.tear", "12", None, "minor", None, "new"),
        ("spine_all", "spine.missing", None, None, "major", "repair_possible", "new"),
    ]
    comments = dict(_rows(settings, "SELECT defect_code, comment FROM condition_findings WHERE report_id = ?", report))
    assert comments == {"spine.missing": "Dos parti", "pages.tear": "Petite déchirure en marge", "pages.missing": None}
    condition.validate(database, report, ALL)  # une seule opération de validation
    assert _rows(settings, "SELECT action FROM copy_care_decisions WHERE copy_id = ?", copy_id) == [
        ("repair_possible",)
    ]
    # Le contrôle suivant reprend chacune avec sa gravité, ses pages et sa suite (historique gardé)
    second = _draft(database, copy_id, "inspection")
    assert [row[:6] for row in _findings(settings, second)] == [
        ("pages_all", "pages.missing", "47", None, "major", None),
        ("pages_all", "pages.tear", "12", None, "minor", None),
        ("spine_all", "spine.missing", None, None, "major", "repair_possible"),
    ]


def test_each_anomaly_can_keep_only_some_of_the_chosen_parts(settings, database):
    copy_id = _copy(settings, database)
    report = _draft(database, copy_id)
    data = DeclarationInput(
        ("front_cover", "back_cover"),
        (
            DeclarationItem("cover.scratch", ("front_cover",), severity="minor"),
            DeclarationItem("cover.stain", ("back_cover",), severity="moderate"),
        ),
    )
    condition.declare(database, report, data, ALL)
    assert [(*row[:2], row[4]) for row in _findings(settings, report)] == [
        ("back_cover", "cover.stain", "moderate"),
        ("front_cover", "cover.scratch", "minor"),
    ]


def test_each_photo_goes_with_its_own_anomaly(settings, database):
    import io

    from PIL import Image

    copy_id = _copy(settings, database)
    report = _draft(database, copy_id)
    data = DeclarationInput(
        ("spine_all", "pages_all"),
        (DeclarationItem("spine.missing", severity="major"), DeclarationItem("pages.tear", pages="12")),
    )
    plan = condition.declare(database, report, data, ALL)
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 40, 40)).save(buffer, "PNG")
    refused = condition.declaration_photos(database, settings.media_dir, report, plan, {1: buffer.getvalue()}, ALL)
    assert refused == []
    photos = _rows(settings, "SELECT p.lineage, f.defect_code, p.zone FROM condition_photos p JOIN condition_findings f"
                   " ON f.lineage = p.lineage AND f.report_id = p.report_id WHERE p.report_id = ?", report)  # fmt: skip
    assert photos == [(plan.lineage_of(1)[0], "pages.tear", "pages_all")]
