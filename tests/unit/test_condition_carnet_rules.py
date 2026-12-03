# SPDX-License-Identifier: EUPL-1.2
"""Complétude du carnet d'état (L11-E), règles pures : un remplissage, jamais une note de qualité ; un livre sans défaut
atteint 100 % sans anomalie fictive ; un livre jamais contrôlé n'est jamais « sans défaut »."""

from __future__ import annotations

from datetime import date

import pytest

from biblyo.modules.condition.carnet import (
    FindingFacts,
    ReportFacts,
    evaluate,
    months_between,
    summarize,
)

TODAY = date(2026, 12, 2)


def report(status="validated", overall="good", kind="inspection", observed="2026-11-20T10:00:00Z", **extra):
    return ReportFacts(id=extra.pop("id", 1), kind=kind, status=status, overall=overall, observed_at=observed, **extra)


def states(carnet):
    return {step.code: step.state for step in carnet.steps}


def test_never_checked_is_zero_and_never_without_defect():
    carnet = evaluate(1, None, None, today=TODAY)
    assert (carnet.status, carnet.percent, carnet.label) == ("never", 0, "Jamais contrôlé")
    assert not carnet.no_defect and not carnet.is_checked and carnet.day == ""
    assert states(carnet)["documentation"] == "na" and states(carnet)["required"] == "na"


def test_validated_without_defect_reaches_100_without_a_fictive_anomaly():
    carnet = evaluate(1, report(), None, today=TODAY)
    assert (carnet.status, carnet.percent) == ("valid", 100)
    assert carnet.no_defect and carnet.findings == 0
    assert states(carnet) == {
        "evaluation": "done",
        "overall": "done",
        "inspection": "done",
        "documentation": "na",
        "required": "na",
        "validation": "done",
    }
    assert carnet.overall_label == "Bon" and carnet.day == "20/11/2026"


def test_a_very_damaged_book_well_documented_is_100():
    """Le pourcentage mesure le remplissage, pas l'état : très abîmé et bien constaté, c'est 100 %."""
    findings = (FindingFacts("front_cover", "critical", position="top_right"),)
    carnet = evaluate(1, report(overall="very_damaged", findings=findings), None, today=TODAY)
    assert (carnet.status, carnet.percent) == ("valid", 100)
    assert not carnet.no_defect and carnet.severities == {"critical"} and carnet.views == {"front"}


def test_undocumented_anomalies_count_pro_rata_and_mark_missing_data():
    findings = (
        FindingFacts("front_cover", "minor", position="top"),
        FindingFacts("spine", "moderate"),  # ni position ni page
    )
    carnet = evaluate(1, report(findings=findings), None, today=TODAY)
    assert carnet.status == "missing"
    assert states(carnet)["documentation"] == "partial"
    # 20 + 20 + 20 + 7,5 + 15 sur 90
    assert carnet.percent == round(100 * 82.5 / 90)
    assert [step.code for step in carnet.missing_steps] == ["documentation"]


def test_a_page_documents_an_anomaly_and_closed_ones_no_longer_count():
    findings = (
        FindingFacts("page_left", "minor", page="12"),
        FindingFacts("spine", "major", change="repaired"),  # réparée dans ce constat : plus portée
    )
    carnet = evaluate(1, report(findings=findings), None, today=TODAY)
    assert (carnet.percent, carnet.findings, carnet.severities) == (100, 1, {"minor"})


def test_return_without_outcome_misses_a_required_information():
    complete = evaluate(1, report(kind="return", outcome="unchanged"), None, today=TODAY)
    assert complete.percent == 100 and states(complete)["required"] == "done"
    lacking = evaluate(1, report(kind="return", outcome=None), None, today=TODAY)
    assert lacking.status == "missing" and states(lacking)["required"] == "missing"


def test_draft_only_is_partial_and_never_validated():
    blank = evaluate(1, None, report(status="draft", overall="not_assessed"), today=TODAY)
    assert (blank.status, blank.percent) == ("draft", 0) and blank.has_draft
    noted = evaluate(1, None, report(status="draft", overall="good"), today=TODAY)
    assert noted.status == "draft" and noted.label == "Brouillon en cours"
    # évaluation et état général faits ; examen et validation attendent la validation
    assert noted.percent == round(100 * 40 / 75)
    assert not noted.is_checked and not noted.no_defect and noted.observed_at == ""


def test_a_draft_on_a_checked_copy_is_flagged_without_changing_the_status():
    carnet = evaluate(1, report(), report(status="draft", id=2), today=TODAY)
    assert carnet.status == "valid" and carnet.percent == 100 and carnet.draft_id == 2


@pytest.mark.parametrize(
    ("observed", "status"),
    [
        ("2026-01-15T09:00:00Z", "valid"),
        ("2025-12-02T09:00:00Z", "old"),  # douze mois pile
        ("2025-01-01T09:00:00Z", "old"),
        ("2024-12-02T09:00:00Z", "stale"),  # vingt-quatre mois
    ],
)
def test_age_of_the_last_check(observed, status):
    carnet = evaluate(1, report(observed=observed), None, today=TODAY)
    assert carnet.status == status and carnet.percent == 100
    if status == "stale":
        assert carnet.stale_reason == "age" and "24 mois" in carnet.stale_text


@pytest.mark.parametrize(("care", "status"), [("repair_done", "stale"), ("cleaned", "stale"), ("to_clean", "valid")])
def test_maintenance_after_the_check_makes_it_stale(care, status):
    carnet = evaluate(1, report(), None, today=TODAY, care_after=care)
    assert carnet.status == status
    if status == "stale":
        assert carnet.stale_reason == "care"


def test_months_between_counts_whole_months():
    assert months_between(date(2026, 5, 14), date(2026, 6, 13)) == 0
    assert months_between(date(2026, 5, 14), date(2026, 6, 14)) == 1
    assert months_between(date(2024, 12, 31), date(2026, 12, 2)) == 23


def test_summary_separates_coverage_from_filling():
    items = [
        evaluate(1, None, None, today=TODAY),
        evaluate(2, None, report(status="draft", overall="good"), today=TODAY),
        evaluate(3, report(), None, today=TODAY),
        evaluate(4, report(observed="2023-01-01T00:00:00Z"), report(status="draft", id=9), today=TODAY),
    ]
    summary = summarize(items)
    assert summary.total == 4 and summary.checked == 2 and summary.never == 1 and summary.stale == 1
    assert summary.coverage == 50  # deux sur quatre ont un constat validé qui fait foi
    assert summary.average == round((0 + round(100 * 40 / 75) + 100 + 100) / 4)
    assert summary.drafts == 2
    assert summarize([]).total == 0 and summarize([]).coverage == 0
