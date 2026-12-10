# SPDX-License-Identifier: EUPL-1.2
"""Lot L12-C : vocabulaire illustré, feuilles SVG à jour, complètes et sûres."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

from biblyo.core import illustrations as vocab
from biblyo.modules.catalogue.rules import AUDIENCES, COPY_STATUSES
from biblyo.modules.condition.models import CARE_ACTIONS

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src" / "biblyo" / "static"


def _load():
    spec = importlib.util.spec_from_file_location("illustrations_script", ROOT / "scripts" / "illustrations.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # les dataclasses du script retrouvent leur module
    spec.loader.exec_module(module)
    return module


def _ids(sprite: str) -> set[str]:
    return set(
        re.findall(r'<symbol id="([^"]+)"', (STATIC / vocab.PICTOS_SPRITE.replace("pictos.svg", sprite)).read_text())
    )


def test_sprites_are_up_to_date():
    script = _load()
    stale = [path for path, content in script.outputs().items() if path.read_text(encoding="utf-8") != content]
    assert stale == [], "régénérer : uv run python scripts/illustrations.py"


def test_every_vocabulary_picto_is_drawn():
    pictos = _ids("pictos.svg")
    wanted = {
        *vocab.BIBLIOGRAPHIC,
        *vocab.PHYSICAL,
        *vocab.DOCUMENT_TYPES.values(),
        vocab.DOCUMENT_TYPE_FALLBACK,
        *vocab.AUDIENCES.values(),
        *(item.picto for item in vocab.CLASSIFICATIONS),
        vocab.CLASSIFICATION_FALLBACK,
        *vocab.COPY_STATUSES.values(),
        *vocab.CARE_ACTIONS.values(),
    }
    assert wanted - pictos == set()


def test_every_scene_has_both_palettes():
    scenes = _ids("scenes.svg")
    names = [item.scene for item in vocab.CLASSIFICATIONS]
    names += [f"ambiance-{key}" for key in vocab.AMBIANCES] + [item.scene for item in vocab.UNIVERSES]
    assert {name for name in names if name not in scenes or f"{name}--sombre" not in scenes} == set()
    assert not _ids("pictos.svg") & scenes  # un identifiant ne désigne qu'un dessin


@pytest.mark.parametrize("sprite", ["pictos.svg", "scenes.svg"])
def test_sprites_are_safe_for_the_csp(sprite):
    content = (STATIC / "illustrations" / sprite).read_text(encoding="utf-8")
    assert "<script" not in content and "style=" not in content and "<style" not in content
    assert "href=" not in content  # aucune ressource externe, aucun lien
    assert re.findall(r"https?://[^\"' ]+", content) == ["http://www.w3.org/2000/svg"]
    assert "EUPL-1.2" in content


def test_vocabulary_follows_the_real_values():
    assert set(vocab.AUDIENCES) == set(AUDIENCES)  # aucune tranche d'âge inventée
    assert set(vocab.COPY_STATUSES) == set(COPY_STATUSES)
    assert set(vocab.CARE_ACTIONS) == set(CARE_ACTIONS)


def test_classification_terms_point_to_a_single_class():
    seen: dict[str, str] = {}
    for item in vocab.CLASSIFICATIONS:
        for term in item.terms:
            assert seen.setdefault(term, item.key) == item.key, term
    assert len(vocab.CLASSIFICATIONS) == 24


@pytest.mark.parametrize(
    ("label", "key"),
    [("Bande dessinée", "bd"), ("bande dessinee", "bd"), ("Science-fiction", "sf"), ("Polar", "policier"),
     ("Contes", "conte"), ("Roman d’aventures", "aventure")],
)  # fmt: skip
def test_classify_matches_labels_without_accents_or_case(label, key):
    assert vocab.classify(label).key == key


def test_unknown_labels_get_generic_drawings():
    assert vocab.classify("Roman") is None
    assert vocab.classification_picto("Roman") == vocab.CLASSIFICATION_FALLBACK
    assert vocab.classification_hue(None) == "neutral"
    assert vocab.document_type_picto("type_cree_par_ladmin") == vocab.DOCUMENT_TYPE_FALLBACK
    assert vocab.document_type_picto("bd") == "doc-bd"


def test_universe_comes_from_the_first_recognised_class():
    assert vocab.universe_for(["Roman", "Aventure", "Policier"]).key == "maritime"
    assert vocab.universe_for(["Policier"]).key == "enquete"
    assert vocab.universe_for(["Roman"]) is None
    assert {key for universe in vocab.UNIVERSES for key in universe.classes} == {c.key for c in vocab.CLASSIFICATIONS}


def test_hue_tokens_exist_for_every_class():
    tokens = (STATIC / "src" / "tokens.css").read_text(encoding="utf-8")
    components = (STATIC / "src" / "components.css").read_text(encoding="utf-8")
    for hue in {item.hue for item in vocab.CLASSIFICATIONS} | {"neutral"}:
        assert tokens.count(f"--hue-{hue}:") == 2, hue  # thème clair et thème sombre
        assert f".hue-{hue}{{" in components
