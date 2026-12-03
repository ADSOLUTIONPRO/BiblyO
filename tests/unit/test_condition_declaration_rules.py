# SPDX-License-Identifier: EUPL-1.2
"""Carnet d'état en 3D (lot L11-O), règles pures : numéros et plages de pages, ensembles de parties, repères sur le
livre en 3D, et accord entre le référentiel de l'application et la révision 0018."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from biblyo.core.errors import FormErrors
from biblyo.modules.condition import catalog, scene
from biblyo.modules.condition.service import page_count, parse_pages

MIGRATION = Path(__file__).resolve().parents[2] / "src/biblyo/migrations/versions/0018_carnet_3d.py"


@pytest.mark.parametrize(
    ("typed", "clean"),
    [
        ("", ""),
        ("   ", ""),
        ("12, 13, 47", "12, 13, 47"),
        ("12,13,47", "12, 13, 47"),
        ("12-15", "12–15"),
        ("12 – 15", "12–15"),
        ("p. 12", "12"),
        ("pp. 12 à 14", "12–14"),
        ("page 3 ; 7/8", "3, 7, 8"),
        ("12 et 13", "12, 13"),
        ("12, 12, 13", "12, 13"),
        ("5-5", "5"),
    ],
)
def test_pages_are_normalised(typed, clean):
    assert parse_pages(typed) == clean


@pytest.mark.parametrize("typed", ["douze", "12b", "15-12", "0", "1-2-3", "12, , x", "99999", "9" * 700])
def test_pages_are_refused_rather_than_guessed(typed):
    with pytest.raises(FormErrors):
        parse_pages(typed)


def test_too_many_pages_at_once_are_refused():
    with pytest.raises(FormErrors):
        parse_pages(", ".join(str(n) for n in range(1, 42)))
    assert parse_pages(", ".join(str(n) for n in range(1, 41))).count(",") == 39
    assert parse_pages(", ".join(f"{n}-{n + 1}" for n in range(1000, 1080, 2))).count("–") == 40


def test_page_count():
    assert page_count("12–15, 47") == 5
    assert page_count("3") == 1
    assert page_count("") == 0
    assert page_count(None) == 0


def test_groups_cover_real_parts_only():
    codes = {zone.code for zone in catalog.ZONES}
    assert set(catalog.GROUP_ORDER) == set(catalog.GROUPS) <= codes
    for group, members in catalog.GROUPS.items():
        assert members and set(members) <= codes, group
        assert not set(members) & set(catalog.GROUPS), group  # un ensemble ne contient pas d'ensemble
    assert set(catalog.GROUP_ANCHORS) == set(catalog.GROUPS)
    assert len(catalog.GROUPS["whole_book"]) == len(catalog.ZONES) - len(catalog.GROUPS)


def test_every_zone_and_group_offers_a_defect():
    families = {defect.family for defect in (*catalog.DEFECTS, *catalog.DEFECTS_0018)}
    for zone in catalog.ZONES:
        assert set(zone.families) & families, zone.code
    known = {defect.code for defect in (*catalog.DEFECTS, *catalog.DEFECTS_0018)}
    assert set(catalog.FREQUENT) <= known


def test_migration_seeds_exactly_the_application_types():
    spec = importlib.util.spec_from_file_location("migration_0018", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    seeded = {(code, family, label) for code, family, label, _after in module.NEW_TYPES}
    assert seeded == {(item.code, item.family, str(item.label)) for item in catalog.DEFECTS_0018}
    assert set(module.FOLLOW_UPS) == set(catalog.FOLLOW_UPS)
    existing = {defect.code for defect in catalog.DEFECTS}
    assert all(after in existing for _c, _f, _l, after in module.NEW_TYPES)


@pytest.mark.parametrize(
    ("zone", "position", "place"),
    [
        ("front_cover", None, ("front", 50, 50)),
        ("front_cover", "top_right", ("front", 80, 20)),
        ("spine", "upper", ("spine", 50, 25)),
        ("spine_all", None, ("spine", 50, 35)),
        ("top_edge", "front", ("top", 50, 75)),
        ("bottom_edge", "front", ("bottom", 50, 25)),
        ("jacket_front", None, None),
    ],
)
def test_places_on_the_3d_book(zone, position, place):
    assert scene.place_of(zone, position) == place


def test_every_3d_part_is_a_real_zone_with_a_place():
    for part in scene.PARTS:
        assert part.zone in catalog.ZONES_BY_CODE
        assert scene.place_of(part.zone, None) is not None
        assert part.face in scene.FACES
