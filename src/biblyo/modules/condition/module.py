# SPDX-License-Identifier: EUPL-1.2
"""Module Carnet d'état des livres (lot L9-B) : constats datés, anomalies localisées, photos, comparaison au retour."""

from __future__ import annotations

from pathlib import Path

from biblyo.core.i18n import _
from biblyo.core.modules import Module, Permission
from biblyo.modules.condition import models as models
from biblyo.modules.condition.routes import router

MODULE = Module(
    code="condition",
    label=_("Carnet d’état des livres"),
    router=router,
    depends_on=("catalogue", "holdings", "circulation"),
    permissions=(
        Permission("condition.view", _("Voir l’état des livres, leurs constats et leurs photos")),
        Permission("condition.record", _("Faire un constat d’état : départ, retour, contrôle, photos")),
        Permission("condition.skip", _("Laisser partir un livre sans contrôle d’état, avec un motif")),
        Permission("condition.correct", _("Corriger un constat validé (révision journalisée), retirer une photo")),
        Permission("condition.propose", _("Proposer un type d’anomalie, utilisable comme remarque avant validation")),
        Permission("condition.manage", _("Administrer le référentiel des anomalies, la conservation et les réglages")),
    ),
    template_dir=Path(__file__).parent / "templates",
)
