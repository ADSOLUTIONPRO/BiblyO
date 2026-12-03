# SPDX-License-Identifier: EUPL-1.2
"""Sélection multiple (L11-K1) : les cases cochées d'une page, ou **tous** les résultats d'un filtre.

Le navigateur ne fait que proposer. La sélection se **résout ici** : les identifiants cochés sont vérifiés un à un
(existants), les critères d'un filtre sont relus et recalculés avec les droits du compte, dans l'ordre de la liste.
« Les 20 éléments de cette page » et « les 428 résultats du filtre » ne se confondent jamais : la portée est dite à
chaque écran, et l'application revérifie chaque élément.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from urllib.parse import parse_qsl

from fastapi import Request
from sqlalchemy import select
from starlette.datastructures import FormData, QueryParams

from biblyo.core.back import safe_return
from biblyo.core.errors import BusinessError
from biblyo.core.i18n import _, ngettext
from biblyo.core.security.sessions import AuthContext
from biblyo.modules.catalogue import copies, facets, forms, listing
from biblyo.modules.catalogue.models import Copy, Edition, Work

MAX_SELECTION = 5_000
MAX_CRITERIA = 2_000


@dataclass(frozen=True)
class Chosen:
    entity: str  # work, copy
    ids: tuple[int, ...]  # dans l'ordre de la liste
    all_results: bool
    criteria: str  # adresse des critères, pour « tous les résultats du filtre »
    source: str  # la liste d'où l'on vient, pour y revenir
    work_ids: tuple[int, ...] = ()  # exemplaires : leurs notices, sans doublon

    @property
    def count(self) -> int:
        return len(self.ids)

    @property
    def label(self) -> str:
        """Ce que désigne la sélection, en clair : jamais d'ambiguïté entre la page et le filtre."""
        if self.entity == "copy":
            if self.all_results:
                text = ngettext(
                    "Le seul exemplaire du filtre", "Les %(num)d exemplaires du filtre (toutes les pages)", self.count
                )
            else:
                text = ngettext("%(num)d exemplaire coché", "%(num)d exemplaires cochés", self.count)
        elif self.all_results:
            text = ngettext("La seule notice du filtre", "Les %(num)d notices du filtre (toutes les pages)", self.count)
        else:
            text = ngettext("%(num)d notice cochée", "%(num)d notices cochées", self.count)
        return text % {"num": self.count}

    def hidden(self) -> list[tuple[str, str]]:
        """Ce que les écrans suivants (aperçu, confirmation) renvoient : la même portée, revérifiée à chaque fois."""
        found = [("source", self.source)]
        if self.all_results:
            found += [("tous", "1"), ("criteres", self.criteria)]
        else:
            # Un seul champ, quelle que soit la taille : un formulaire est limité à 1 000 champs (Starlette)
            found.append(("ids", ",".join(str(item) for item in self.ids)))
        return found


def versions(text: str) -> dict[int, int]:
    """Les versions vues à l'aperçu, « 12:3,15:1 » : un seul champ pour tout le lot."""
    found: dict[int, int] = {}
    for part in text.split(","):
        item, _sep, version = part.partition(":")
        if item.isdigit() and version.isdigit() and len(item) < 10 and len(version) < 10:
            found[int(item)] = int(version)
    return found


def _ints(values: list[str]) -> list[int]:
    found: list[int] = []
    for value in values:
        for part in value.replace(" ", ",").split(","):
            if part.isdigit() and len(part) < 10:
                found.append(int(part))
    return list(dict.fromkeys(found))


def _criteria(form: FormData) -> str:
    text = forms.first(form, "criteres").lstrip("?")
    if len(text) > MAX_CRITERIA:
        raise BusinessError(_("Ces critères sont trop longs."))
    return text


def resolve_works(request: Request, auth: AuthContext, form: FormData) -> Chosen:
    """Les notices désignées : cochées (vérifiées) ou tous les résultats du filtre (recalculés)."""
    source = safe_return(forms.first(form, "source")) or "/catalogue"
    private = auth.can("condition.view")
    with request.app.state.database.session() as session:
        if forms.first(form, "tous") == "1":
            text = _criteria(form)
            params = QueryParams(parse_qsl(text))
            chosen = facets.parse(params, page="works", private=private)
            criteria = replace(listing.Criteria.from_params(params), extra=tuple(chosen.pairs()))
            ids = listing.all_ids(session, criteria, selection=chosen, private=private)
            all_results = True
        else:
            text = ""
            wanted = _ints(forms.strings(form, "ids"))[: MAX_SELECTION + 1]
            existing = set(session.scalars(select(Work.id).where(Work.id.in_(wanted)))) if wanted else set()
            ids = [item for item in wanted if item in existing]
            all_results = False
    if not ids:
        raise BusinessError(_("Aucune notice sélectionnée : cochez des notices, ou choisissez tous les résultats."))
    if len(ids) > MAX_SELECTION:
        raise BusinessError(_("Plus de 5 000 notices : affinez le filtre avant une modification en lot."))
    return Chosen("work", tuple(ids), all_results, text, source)


def resolve_copies(request: Request, auth: AuthContext, form: FormData) -> Chosen:
    """Les exemplaires désignés, de la même façon, avec leurs notices."""
    source = safe_return(forms.first(form, "source")) or "/catalogue/exemplaires"
    private = auth.can("condition.view")
    with request.app.state.database.session() as session:
        if forms.first(form, "tous") == "1":
            text = _criteria(form)
            query = copies.CopyQuery.from_params(QueryParams(parse_qsl(text)), private=private)
            pairs = copies.all_ids(session, query, private=private)
            all_results = True
        else:
            text = ""
            wanted = _ints(forms.strings(form, "ids"))[: MAX_SELECTION + 1]
            rows = (
                dict(
                    session.execute(
                        select(Copy.id, Edition.work_id)
                        .join(Edition, Edition.id == Copy.edition_id)
                        .where(Copy.id.in_(wanted))
                    ).all()
                )
                if wanted
                else {}
            )
            pairs = [(item, rows[item]) for item in wanted if item in rows]
            all_results = False
    if not pairs:
        raise BusinessError(
            _("Aucun exemplaire sélectionné : cochez des exemplaires, ou choisissez tous les résultats.")
        )
    if len(pairs) > MAX_SELECTION:
        raise BusinessError(_("Plus de 5 000 exemplaires : affinez le filtre avant une action en lot."))
    works = tuple(dict.fromkeys(work for _copy, work in pairs))
    return Chosen("copy", tuple(copy for copy, _work in pairs), all_results, text, source, works)
