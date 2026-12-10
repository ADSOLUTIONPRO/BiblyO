# SPDX-License-Identifier: EUPL-1.2
"""Retour vers une liste filtrée (lot L11-D) : depuis une fiche, revenir exactement aux filtres d'où l'on vient.

L'adresse de retour arrive dans l'adresse de la fiche (`?retour=…`). Elle n'est suivie que si elle désigne une liste de
biblyO, ou la fiche d'un livre (lot L12-E : « Contrôler l'état » ramène au tableau de bord du livre) : un chemin local
connu, jamais une autre origine (aucune redirection ouverte)."""

from __future__ import annotations

import re

MAX_RETURN = 2000
_EXACT = ("/catalogue", "/catalogue/exemplaires", "/catalogue/series")
_PREFIXES = ("/catalogue?", "/catalogue/exemplaires?", "/catalogue/series?")
#: La fiche d'un livre, avec au plus un onglet et une ancre simples : `/catalogue/notices/12?onglet=exemplaires#ex-41`.
_NOTICE = re.compile(r"/catalogue/notices/[0-9]{1,12}(\?onglet=[a-z]{1,20})?(#[a-z0-9-]{1,40})?")


def safe_return(value: str | None) -> str:
    """L'adresse de retour si elle est sûre, sinon une chaîne vide."""
    target = (value or "").strip()
    if len(target) > MAX_RETURN or "\\" in target or "\n" in target or "\r" in target:
        return ""
    if target in _EXACT or target.startswith(_PREFIXES) or _NOTICE.fullmatch(target):
        return target
    return ""

