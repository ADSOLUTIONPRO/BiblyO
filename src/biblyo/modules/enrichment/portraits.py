# SPDX-License-Identifier: EUPL-1.2
"""Recherche de portraits, de logos et d'illustrations dans des sources libres (lot L12-F).

Facultative, désactivée par défaut, lancée par une personne et jamais en arrière-plan. Deux sources seulement :

- **Wikidata** (données sous CC0) pour retrouver la personne, l'éditeur ou la série : par l'identifiant BnF d'une
  personne quand la fiche en a un, sinon par son nom ; l'élément proposé est toujours montré avec sa description ;
- **Wikimedia Commons** pour l'image désignée par cet élément (portrait P18, logo P154) et ses **conditions
  d'utilisation**, telles que Commons les publie : licence, auteur, crédit, restrictions (marque déposée…).

Une image n'est importable que si sa licence est reconnue (domaine public, CC0, CC BY, CC BY-SA) et, pour une
licence qui l'exige, si son auteur est connu. Une image aux droits inconnus est montrée comme telle et ne peut pas être
importée. Rien n'est enregistré ici : la personne valide, l'image est alors contrôlée et réencodée comme un fichier
envoyé (`catalogue.images.attach`), avec sa licence, son auteur et l'adresse de sa page Commons. Aucune image n'est
fabriquée ; un dessin reste un dessin, une photographie une photographie.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import quote, urlencode, urlsplit

from biblyo.core.i18n import _

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
#: Hôtes d'image de Wikimedia, **exactement** ceux-là (aucun sous-domaine générique) : les fichiers d'origine et, depuis
#: fin 2026, une partie des vignettes (défaut D1 de la recette L12, relevé contre le service réel).
IMAGE_HOSTS = frozenset({"upload.wikimedia.org", "thumb.wikimedia.org"})
HOSTS = frozenset({"www.wikidata.org", "commons.wikimedia.org"}) | IMAGE_HOSTS
#: La propriété Wikidata qui désigne l'image de chaque cible : image (P18), logo (P154).
PROPERTIES: dict[str, tuple[str, ...]] = {"agent": ("P18",), "publisher": ("P154",), "series": ("P18", "P154")}
HUMAN = "Q5"
MAX_ITEMS = 6
IMPORT_WIDTH = 800
MAX_IMAGE_BYTES = 4 * 1024 * 1024
#: Licences reconnues : (motif du code de licence de Commons, origine biblyO).
LICENCES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^(pd|public domain|cc0)", re.IGNORECASE), "domaine_public"),
    (re.compile(r"^cc[- ]by(-sa)?[- ]\d", re.IGNORECASE), "licence_libre"),
)
_TAGS = re.compile(r"<[^>]+>")
_ARK = re.compile(r"cb(\d{8}[0-9bcdfghjkmnpqrstvwxz])")


class Transport(Protocol):
    def get(
        self, url: str, *, read_timeout: float = ..., max_bytes: int = ..., follow: Any = ..., max_redirects: int = ...
    ) -> Any: ...


class SearchError(Exception):
    """La source n'a pas répondu, ou pas comme prévu : dit à la personne, jamais masqué."""


class DownloadError(SearchError):
    """Le fichier d'une image n'a pas pu être téléchargé : une erreur technique, jamais une question de droits."""


def image_url(url: str) -> str:
    """L'adresse d'une image si elle est sûre : HTTPS, port standard, sans identifiants, sur un hôte d'image exact de
    Wikimedia ; sans paramètres de suivi. Sinon une chaîne vide."""
    parts = urlsplit(url or "")
    if parts.scheme != "https" or parts.hostname not in IMAGE_HOSTS or parts.username or parts.password:
        return ""
    if parts.port not in (None, 443):
        return ""
    return f"https://{parts.hostname}{parts.path}"


#: Ce qu'on peut dire d'une image candidate, du meilleur au pire. L'erreur de téléchargement (`DownloadError`) se
#: constate au moment du téléchargement, jamais d'après la licence.
STATUSES: dict[str, str] = {
    "importable": _("Importable après votre validation"),
    "droits_insuffisants": _("Droits insuffisants : la licence exige de nommer l’auteur, que la source n’indique pas."),
    "licence_non_reconnue": _("Licence non reconnue : cette image ne peut pas être importée."),
    "image_indisponible": _("Image indisponible : la source ne fournit pas de fichier téléchargeable."),
}


@dataclass(frozen=True)
class ImageCandidate:
    """Une image trouvée, avec tout ce que Commons dit de ses conditions d'utilisation."""

    item: str  # élément Wikidata (Q…)
    label: str
    description: str
    file_title: str  # « File:… »
    page_url: str  # page Commons du fichier : la source citée
    thumb_url: str  # vignette (ou fichier d'origine) sur un hôte d'image de Wikimedia, au plus IMPORT_WIDTH de large
    mime: str
    license: str  # « CC BY-SA 4.0 », « Public domain »
    license_code: str  # « cc-by-sa-4.0 », « pd »
    artist: str
    credit: str
    restrictions: str  # « trademarked »…
    usage_terms: str
    target: str

    @property
    def key(self) -> str:
        return hashlib.sha256(f"{self.target}|{self.item}|{self.file_title}".encode()).hexdigest()[:32]

    @property
    def licence_rights(self) -> str:
        """L'origine biblyO que la licence permet (`domaine_public`, `licence_libre`), ou vide si elle n'est pas
        reconnue ; sans regarder l'auteur."""
        code = self.license_code or self.license
        for pattern, rights in LICENCES:
            if pattern.match(code.strip()):
                return rights
        return ""

    @property
    def rights(self) -> str:
        """L'origine biblyO de l'image, ou vide si les droits ne suffisent pas : une licence qui exige d'attribuer
        l'image demande un auteur connu."""
        rights = self.licence_rights
        if rights == "licence_libre" and not (self.artist or self.credit):
            return ""
        return rights

    @property
    def status(self) -> str:
        if not self.licence_rights:
            return "licence_non_reconnue"
        if not self.rights:
            return "droits_insuffisants"
        if not image_url(self.thumb_url):
            return "image_indisponible"
        return "importable"

    @property
    def status_text(self) -> str:
        return str(STATUSES[self.status])

    @property
    def item_url(self) -> str:
        return f"https://www.wikidata.org/wiki/{self.item}"

    @property
    def importable(self) -> bool:
        return self.status == "importable"

    @property
    def is_trademark(self) -> bool:
        return "trademark" in self.restrictions.lower()

    @property
    def suggested_nature(self) -> str:
        if self.target == "publisher":
            return "logo"
        return "photo" if self.mime == "image/jpeg" else "dessin"

    @property
    def author(self) -> str:
        return self.artist or self.credit

    @property
    def rights_text(self) -> str:
        if not self.rights:
            return self.status_text
        if self.rights == "domaine_public":
            return str(_("Domaine public ({licence})").format(licence=self.license or "CC0"))
        return str(_("Licence {licence}, auteur : {auteur}").format(licence=self.license, auteur=self.author))


@dataclass(frozen=True)
class SearchOutcome:
    candidates: tuple[ImageCandidate, ...] = ()
    items: int = 0  # éléments Wikidata examinés
    by_identifier: bool = False  # trouvé par l'identifiant BnF plutôt que par le nom
    error: str = ""
    notes: tuple[str, ...] = field(default=())


def _text(value: Any) -> str:
    """Un champ de métadonnées de Commons (HTML) en texte simple, borné."""
    raw = value.get("value", "") if isinstance(value, dict) else value
    return " ".join(html.unescape(_TAGS.sub(" ", str(raw or ""))).split())[:300]


def _json(transport: Transport, url: str) -> Any:
    try:
        response = transport.get(url, read_timeout=10.0, max_bytes=2 * 1024 * 1024)
    except Exception as exc:  # TransportError et ses voisins : la source est injoignable
        raise SearchError(str(_("La source ne répond pas ; réessayez plus tard."))) from exc
    if response.status != 200:
        raise SearchError(str(_("La source a refusé la demande (code {code}).").format(code=response.status)))
    try:
        return json.loads(response.body)
    except ValueError as exc:
        raise SearchError(str(_("La réponse de la source est illisible."))) from exc


def bnf_identifier(ark: str | None) -> str:
    """L'identifiant BnF (propriété P268 de Wikidata) tiré d'un ARK : « ark:/12148/cb11907966z » → « 11907966z »."""
    found = _ARK.search(ark or "")
    return found.group(1) if found else ""


def _items_by_identifier(transport: Transport, identifier: str) -> list[str]:
    query = {"action": "query", "list": "search", "srsearch": f"haswbstatement:P268={identifier}", "srlimit": "3",
             "format": "json"}  # fmt: skip
    data = _json(transport, f"{WIKIDATA_API}?{urlencode(query)}")
    hits = data.get("query", {}).get("search", []) if isinstance(data, dict) else []
    return [str(hit["title"]) for hit in hits if isinstance(hit, dict) and str(hit.get("title", "")).startswith("Q")]


def _items_by_name(transport: Transport, name: str) -> list[str]:
    query = {"action": "wbsearchentities", "search": name[:200], "language": "fr", "uselang": "fr", "type": "item",
             "limit": str(MAX_ITEMS), "format": "json"}  # fmt: skip
    data = _json(transport, f"{WIKIDATA_API}?{urlencode(query)}")
    found = data.get("search", []) if isinstance(data, dict) else []
    return [str(item["id"]) for item in found if isinstance(item, dict) and str(item.get("id", "")).startswith("Q")]


def _entities(transport: Transport, ids: list[str]) -> dict[str, Any]:
    query = {"action": "wbgetentities", "ids": "|".join(ids[:MAX_ITEMS]), "props": "claims|labels|descriptions",
             "languages": "fr|en", "format": "json"}  # fmt: skip
    data = _json(transport, f"{WIKIDATA_API}?{urlencode(query)}")
    entities = data.get("entities", {}) if isinstance(data, dict) else {}
    return entities if isinstance(entities, dict) else {}


def _claim_values(entity: dict[str, Any], prop: str) -> list[str]:
    values = []
    for claim in entity.get("claims", {}).get(prop, []):
        value = claim.get("mainsnak", {}).get("datavalue", {}).get("value")
        if isinstance(value, str):
            values.append(value)
        elif isinstance(value, dict) and isinstance(value.get("id"), str):
            values.append(value["id"])
    return values


def _localized(entity: dict[str, Any], key: str) -> str:
    texts = entity.get(key, {})
    for language in ("fr", "en"):
        value = texts.get(language, {}).get("value") if isinstance(texts, dict) else None
        if isinstance(value, str):
            return value[:200]
    return ""


def _files(transport: Transport, titles: list[str]) -> dict[str, dict[str, Any]]:
    query = {"action": "query", "titles": "|".join(titles), "prop": "imageinfo",
             "iiprop": "url|extmetadata|mime", "iiurlwidth": str(IMPORT_WIDTH), "format": "json"}  # fmt: skip
    data = _json(transport, f"{COMMONS_API}?{urlencode(query)}")
    pages = data.get("query", {}).get("pages", {}) if isinstance(data, dict) else {}
    found: dict[str, dict[str, Any]] = {}
    for page in pages.values() if isinstance(pages, dict) else ():
        info = (page.get("imageinfo") or [None])[0]
        if isinstance(info, dict):
            found[str(page.get("title", ""))] = info
    return found


def search(transport: Transport, target: str, name: str, *, ark: str | None = None) -> SearchOutcome:
    """Les images candidates pour cette personne, cet éditeur ou cette série. Ne télécharge aucune image."""
    if target not in PROPERTIES:
        return SearchOutcome(error=str(_("Cette recherche n’existe pas pour cette fiche.")))
    try:
        identifier = bnf_identifier(ark) if target == "agent" else ""
        ids = _items_by_identifier(transport, identifier) if identifier else []
        by_identifier = bool(ids)
        if not ids and name.strip():
            ids = _items_by_name(transport, name)
        if not ids:
            return SearchOutcome()
        entities = _entities(transport, ids)
        wanted: list[tuple[str, str, str, str]] = []  # (élément, libellé, description, fichier)
        for item in ids:
            entity = entities.get(item)
            if not isinstance(entity, dict):
                continue
            if target == "agent" and HUMAN not in _claim_values(entity, "P31"):
                continue  # une personne, pas une œuvre ou un lieu du même nom
            for prop in PROPERTIES[target]:
                for value in _claim_values(entity, prop)[:2]:
                    wanted.append((item, _localized(entity, "labels"), _localized(entity, "descriptions"), value))
        if not wanted:
            return SearchOutcome(items=len(ids), by_identifier=by_identifier)
        titles = list(dict.fromkeys(f"File:{file}" for *_rest, file in wanted))
        infos = _files(transport, titles)
    except SearchError as exc:
        return SearchOutcome(error=str(exc))
    candidates = []
    for item, label, description, file in wanted:
        title = f"File:{file}"
        info = infos.get(title) or infos.get(title.replace("_", " "))
        if info is None:
            continue
        meta = info.get("extmetadata", {}) if isinstance(info.get("extmetadata"), dict) else {}
        # La vignette si elle est sur un hôte d'image exact, sinon le fichier d'origine ; sinon rien (indisponible)
        thumb = image_url(str(info.get("thumburl") or "")) or image_url(str(info.get("url") or ""))
        page = str(info.get("descriptionurl") or f"https://commons.wikimedia.org/wiki/{quote(title.replace(' ', '_'))}")
        candidates.append(
            ImageCandidate(
                item=item, label=label, description=description, file_title=title, page_url=page,
                thumb_url=thumb, mime=str(info.get("mime", "")),
                license=_text(meta.get("LicenseShortName")), license_code=_text(meta.get("License")),
                artist=_text(meta.get("Artist")), credit=_text(meta.get("Credit")),
                restrictions=_text(meta.get("Restrictions")), usage_terms=_text(meta.get("UsageTerms")),
                target=target,
            )
        )  # fmt: skip
    return SearchOutcome(tuple(candidates), items=len(ids), by_identifier=by_identifier)


def fetch_image(transport: Transport, candidate: ImageCandidate) -> bytes:
    """Le fichier d'une image candidate, depuis un hôte d'image exact de Wikimedia, en HTTPS, borné en taille ; une
    redirection n'est suivie que vers ces mêmes hôtes. Le contenu est ensuite décodé, contrôlé (type réel, dimensions)
    et réencodé par `core.media` : rien n'est gardé tel quel."""
    url = image_url(candidate.thumb_url)
    if not url:
        raise DownloadError(str(STATUSES["image_indisponible"]))
    try:
        response = transport.get(
            url, read_timeout=15.0, max_bytes=MAX_IMAGE_BYTES, follow=lambda host: host in IMAGE_HOSTS,
            max_redirects=2,
        )  # fmt: skip
    except Exception as exc:  # délai, refus d'hôte, adresse non publique, taille : une erreur technique
        raise DownloadError(
            str(_("Erreur de téléchargement : l’image n’a pas pu être récupérée ; réessayez plus tard."))
        ) from exc
    if response.status != 200 or not response.body:
        raise DownloadError(
            str(
                _("Erreur de téléchargement : la source a répondu {code} ; réessayez plus tard.").format(
                    code=response.status
                )
            )
        )
    return bytes(response.body)
