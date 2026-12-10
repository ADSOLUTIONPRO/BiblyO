# SPDX-License-Identifier: EUPL-1.2
"""Lot L12-J : le registre des illustrations peintes (BiblyO Illustration Pack 1.0)."""

from __future__ import annotations

import pytest
from PIL import Image

from biblyo.core import i18n, illustration_pack
from biblyo.core.templating import STATIC_DIR

PACK = STATIC_DIR / illustration_pack.PACK_DIR


@pytest.mark.parametrize(
    ("label", "ident"),
    [("Aventure", "aventure"), ("aventure", "aventure"), ("POÉSIE", "poesie"), ("Poesie", "poesie"),
     ("Album jeunesse", "album-jeunesse"), ("Livre ancien", "livre-ancien"), ("Science-fiction", "science-fiction"),
     ("BD", "bd"), ("Roman", "roman")],
)  # fmt: skip
def test_a_painted_badge_needs_its_exact_text(label, ident):
    found = illustration_pack.badge(label)
    assert found is not None and found.ident == ident


@pytest.mark.parametrize("label", ["Roman d’aventures", "Jeunesse", "Bandes dessinées", "Art moderne", "", None])
def test_a_different_label_keeps_the_svg_drawing(label):
    assert illustration_pack.badge(label) is None


@pytest.mark.parametrize(("label", "ident"), [("Bande dessinée", "bd"), ("bande dessinee", "bd"), ("Arts", "art"),
                                              ("Contes", "conte")])  # fmt: skip
def test_validated_equivalents_use_the_painted_badge_and_keep_the_real_label(label, ident):
    """Décision du Club (9 décembre 2026) : « BD », « Art », « Conte » illustrent ces libellés, toujours écrits."""
    found = illustration_pack.badge(label)
    assert found is not None and found.ident == ident
    assert not illustration_pack.says(found, label)
    assert illustration_pack.says(illustration_pack.badge("Aventure"), "Aventure")


def test_another_language_keeps_the_svg_drawings(monkeypatch):
    monkeypatch.setattr(i18n, "LOCALE", "en_GB")
    assert illustration_pack.badge("Aventure") is None
    assert illustration_pack.series_badge() is None


def test_series_badges_carry_the_kind_not_the_title():
    assert illustration_pack.series_badge().painted_text == "Série"
    assert illustration_pack.series_badge(periodical=True).painted_text == "Périodique"


def test_universes_follow_existing_keys_and_keep_svg_where_none_is_painted():
    from biblyo.core import illustrations

    keys = {item.key for item in illustrations.UNIVERSES}
    assert set(illustration_pack.UNIVERSES) <= keys
    assert {"enquete", "scene"} <= keys - set(illustration_pack.UNIVERSES)


def test_static_files_are_exactly_the_used_ones():
    shipped = sorted(str(path.relative_to(STATIC_DIR)) for path in PACK.rglob("*") if path.is_file())
    assert shipped == illustration_pack.used_files()


def test_every_file_has_the_declared_size_and_transparency():
    items = [*illustration_pack.BADGES, *illustration_pack.UNIVERSES.values(), *illustration_pack.AMBIANCES.values(),
             *illustration_pack.CHARACTERS.values()]  # fmt: skip
    for item in items:
        with Image.open(STATIC_DIR / item.path) as image:
            assert image.format == "WEBP", item.path
            assert image.size == (item.width, item.height), item.path
            assert (image.mode == "RGBA") == item.transparent, item.path


def test_license_files_ship_with_the_image():
    """La licence des illustrations (EUPL-1.2) et leur provenance accompagnent l'image Docker."""
    dockerfile = (STATIC_DIR.parents[2] / "Dockerfile").read_text(encoding="utf-8")
    line = next(row for row in dockerfile.splitlines() if row.startswith("COPY pyproject.toml"))
    for name in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "ASSETS-LICENSE.md"):
        assert name in line.split(), name
    assets = (STATIC_DIR.parents[2] / "ASSETS-LICENSE.md").read_text(encoding="utf-8")
    assert "EUPL-1.2" in assets and "dans la mesure où les droits nécessaires existent" in assets
