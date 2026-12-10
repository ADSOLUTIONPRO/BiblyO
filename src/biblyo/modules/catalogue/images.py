# SPDX-License-Identifier: EUPL-1.2
"""Portraits, logos et illustrations de série (lot L12-F) : des images choisies par le Club, jamais inventées.

Une personne, un éditeur ou une série peut recevoir **une** image : un portrait (photographie ou dessin), un logo, une
illustration. Elle n'est jamais cherchée ni fabriquée par biblyO : c'est un fichier envoyé par une personne qui a le
droit de modifier le catalogue, avec sa nature (une photographie n'est jamais un dessin présenté comme une photo), son
origine (le Club, un ayant droit, une licence libre, le domaine public), son crédit et sa licence, et la confirmation
explicite que le Club peut l'utiliser. L'image est contrôlée et réencodée comme une couverture ; le fichier reste rangé
sous son empreinte (`media_files`) même retiré. Sans image, l'écran montre un repli : les initiales d'une personne, le
pictogramme d'un éditeur, la couverture du premier tome d'une série.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from biblyo.core import audit
from biblyo.core.clock import now_iso
from biblyo.core.db import Database
from biblyo.core.errors import BusinessError, FormErrors
from biblyo.core.i18n import _
from biblyo.core.media import STORED_MIME, store_image
from biblyo.core.settings_store import get_setting
from biblyo.modules.catalogue.models import Agent, EntityImage, MediaFile, Publisher, Series

#: Ce qui peut recevoir une image : le libellé de l'image, et les natures qu'elle peut avoir.
TARGETS: dict[str, tuple[str, tuple[str, ...]]] = {
    "agent": (_("Portrait"), ("photo", "dessin")),
    "publisher": (_("Logo"), ("logo",)),
    "series": (_("Illustration de la série"), ("dessin", "photo")),
}
NATURES: dict[str, str] = {
    "photo": _("Photographie"),
    "dessin": _("Dessin ou illustration"),
    "logo": _("Logo"),
}
RIGHTS: dict[str, str] = {
    "club": _("Réalisée par le Club"),
    "ayant_droit": _("Fournie ou autorisée par la personne, l’éditeur ou l’ayant droit"),
    "licence_libre": _("Sous licence libre"),
    "domaine_public": _("Dans le domaine public"),
}
#: Ce qu'une origine exige : un crédit (qui l'a faite ou autorisée), une licence.
NEEDS_CREDIT = frozenset({"ayant_droit", "licence_libre"})
NEEDS_LICENSE = frozenset({"licence_libre"})
MAX_TEXT = 200
MAX_URL = 2048
_COLUMN = {"agent": EntityImage.agent_id, "publisher": EntityImage.publisher_id, "series": EntityImage.series_id}
_MODEL: dict[str, type[Agent] | type[Publisher] | type[Series]] = {
    "agent": Agent,
    "publisher": Publisher,
    "series": Series,
}


#: Réglage : la recherche dans les sources libres (Wikidata, Wikimedia Commons) est proposée. Désactivée par défaut ;
#: elle demande aussi l'adresse de contact des sources (en-tête User-Agent exigé par Wikimedia).
SEARCH_SETTING = "images.wikimedia"
CONTACT_SETTING = "enrichment.contact"


def search_enabled(session: Session) -> bool:
    contact = get_setting(session, CONTACT_SETTING, "")
    return get_setting(session, SEARCH_SETTING, False) is True and isinstance(contact, str) and bool(contact.strip())


@dataclass(frozen=True)
class ImageInput:
    nature: str
    rights: str
    credit: str = ""
    license: str = ""
    source_url: str = ""
    confirmed: bool = False


@dataclass(frozen=True)
class ImageView:
    """L'image d'une personne, d'un éditeur ou d'une série, et ce qu'il faut en dire à côté."""

    sha256: str
    nature: str
    rights: str
    credit: str
    license: str
    source_url: str
    created_at: str

    @property
    def path(self) -> str:
        return f"/medias/{self.sha256}.webp"

    @property
    def thumbnail(self) -> str:
        return f"/medias/{self.sha256}-v.webp"

    @property
    def miniature(self) -> str:
        return f"/medias/{self.sha256}-m.webp"

    @property
    def nature_label(self) -> str:
        return str(NATURES.get(self.nature, self.nature))

    @property
    def rights_label(self) -> str:
        return str(RIGHTS.get(self.rights, self.rights))

    @property
    def caption(self) -> str:
        """« Photographie : Lou Marée · licence CC BY 4.0 » : la nature, le crédit, la licence, toujours dits."""
        parts = [f"{self.nature_label} : {self.credit}" if self.credit else self.nature_label]
        if self.license:
            parts.append(str(_("licence {licence}").format(licence=self.license)))
        parts.append(self.rights_label[:1].lower() + self.rights_label[1:])  # « … par le Club » garde sa capitale
        return " · ".join(parts)


def _clean(value: str, limit: int) -> str:
    return " ".join((value or "").split())[:limit]


def check(target: str, data: ImageInput) -> dict[str, str]:
    """Les refus d'une image, champ par champ ; vide si elle peut être enregistrée."""
    errors: dict[str, str] = {}
    _label, natures = TARGETS[target]
    if data.nature not in natures:
        errors["nature"] = _("Dites ce qu’est cette image.")
    if data.rights not in RIGHTS:
        errors["droits"] = _("Indiquez l’origine de l’image.")
    elif data.rights in NEEDS_CREDIT and not _clean(data.credit, MAX_TEXT):
        errors["credit"] = _("Indiquez qui a réalisé ou autorisé cette image.")
    if data.rights in NEEDS_LICENSE and not _clean(data.license, MAX_TEXT):
        errors["licence"] = _("Indiquez la licence, par exemple CC BY 4.0.")
    url = data.source_url.strip()
    if url and (len(url) > MAX_URL or not url.startswith(("https://", "http://"))):
        errors["source"] = _("L’adresse d’origine commence par https://.")
    if not data.confirmed:
        errors["confirmation"] = _("Confirmez que le Club peut utiliser cette image.")
    return errors


def attach(
    database: Database, media_dir: Path, target: str, entity_id: int, file: bytes, data: ImageInput, user_id: int | None
) -> ImageView:
    """Contrôle, réencode et rattache l'image ; remplace la précédente. Rien n'est écrit si un champ est refusé."""
    if target not in TARGETS:
        raise BusinessError(_("Cette image ne peut pas être rattachée ici."))
    errors = check(target, data)
    if not file:
        errors["fichier"] = _("Choisissez un fichier image.")
    if errors:
        raise FormErrors(errors)
    stored = store_image(file, media_dir)  # InvalidImage : message pour la personne, rien n'est rattaché
    moment = now_iso()
    with database.session(write=True) as session:
        if session.get(_MODEL[target], entity_id) is None:
            raise BusinessError(_("Cette fiche n’existe plus."))
        media = session.scalar(select(MediaFile).where(MediaFile.sha256 == stored.sha256))
        if media is None:
            media = MediaFile(
                sha256=stored.sha256, mime=STORED_MIME, bytes=stored.bytes, width=stored.width,
                height=stored.height, origin="upload", origin_url=_clean(data.source_url, MAX_URL) or None,
                created_at=moment,
            )  # fmt: skip
            session.add(media)
            session.flush()
        row = session.scalar(select(EntityImage).where(_COLUMN[target] == entity_id))
        before = row.media_id if row is not None else None
        if row is None:
            row = EntityImage(created_at=moment, **{_COLUMN[target].key: entity_id})
            session.add(row)
        row.media_id = media.id
        row.nature = data.nature
        row.rights = data.rights
        row.credit = _clean(data.credit, MAX_TEXT) or None
        row.license = _clean(data.license, MAX_TEXT) or None
        row.source_url = _clean(data.source_url, MAX_URL) or None
        row.created_by = user_id
        row.created_at = moment
        session.flush()
        audit.record(
            session, "image.attach", target, entity_id, user_id=user_id,
            details={"image": stored.sha256, "avant": before, "nature": data.nature, "origine": data.rights},
        )  # fmt: skip
        return _view(row, media.sha256)


def remove(database: Database, target: str, entity_id: int, user_id: int | None) -> bool:
    """Retire l'image ; le fichier reste rangé (historique, sauvegardes). Faux s'il n'y en avait pas."""
    if target not in TARGETS:
        raise BusinessError(_("Cette image ne peut pas être rattachée ici."))
    with database.session(write=True) as session:
        row = session.scalar(select(EntityImage).where(_COLUMN[target] == entity_id))
        if row is None:
            return False
        media_id = row.media_id
        session.execute(delete(EntityImage).where(EntityImage.id == row.id))
        audit.record(session, "image.remove", target, entity_id, user_id=user_id, details={"media": media_id})
        return True


def transfer(session: Session, target: str, source_id: int, destination_id: int) -> None:
    """À la fusion de deux fiches : l'image de la source passe à la cible si celle-ci n'en a pas ; sinon la cible
    garde la sienne (le fichier de la source reste rangé)."""
    column = _COLUMN[target]
    source = session.scalar(select(EntityImage).where(column == source_id))
    if source is None:
        return
    if session.scalar(select(EntityImage.id).where(column == destination_id)) is None:
        setattr(source, column.key, destination_id)
    else:
        session.delete(source)
    session.flush()


def _view(row: EntityImage, sha256: str) -> ImageView:
    return ImageView(
        sha256, row.nature, row.rights, row.credit or "", row.license or "", row.source_url or "", row.created_at
    )


def images_of(session: Session, target: str, ids: Sequence[int]) -> dict[int, ImageView]:
    """Les images de ces fiches, en une requête : identifiant → image."""
    wanted = list(dict.fromkeys(ids))
    if not wanted or target not in TARGETS:
        return {}
    column = _COLUMN[target]
    rows = session.execute(
        select(EntityImage, MediaFile.sha256)
        .join(MediaFile, MediaFile.id == EntityImage.media_id)
        .where(column.in_(wanted))
    ).all()
    return {int(getattr(row, column.key)): _view(row, sha256) for row, sha256 in rows}


def image_of(session: Session, target: str, entity_id: int) -> ImageView | None:
    return images_of(session, target, [entity_id]).get(entity_id)
