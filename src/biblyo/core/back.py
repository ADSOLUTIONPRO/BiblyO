# SPDX-License-Identifier: EUPL-1.2
"""Retour vers une liste filtrée (lot L11-D) : depuis une fiche, revenir exactement aux filtres d'où l'on vient.

L'adresse de retour arrive dans l'adresse de la fiche (`?retour=…`). Elle n'est suivie que si elle désigne une liste de
biblyO : un chemin local connu, jamais une autre origine (aucune redirection ouverte)."""

from __future__ import annotations

MAX_RETURN = 2000
_EXACT = ("/catalogue", "/catalogue/exemplaires", "/catalogue/series")
_PREFIXES = ("/catalogue?", "/catalogue/exemplaires?", "/catalogue/series?")


def safe_return(value: str | None) -> str:
    """L'adresse de retour si elle est sûre, sinon une chaîne vide."""
    target = (value or "").strip()
    if len(target) > MAX_RETURN or "\\" in target or "\n" in target or "\r" in target:
        return ""
    if target in _EXACT or target.startswith(_PREFIXES):
        return target
    return ""
