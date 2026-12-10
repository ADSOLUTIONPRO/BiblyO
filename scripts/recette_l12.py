#!/usr/bin/env python3
# SPDX-License-Identifier: EUPL-1.2
"""Complète une instance de recette L12 pour la version 1.6.0 (lots L12-D à L12-G) : données entièrement inventées.

Sur une copie de l'instance d'audit (`scripts/audit_l12_instance.py`) **déjà migrée** en 0019 par `biblyo db upgrade` :

- un manga inventé, en deux tomes d'une série, avec deux autrices inventées et un exemplaire chacun ;
- un livre jeunesse inventé à plusieurs auteurs, sans couverture ;
- le logo de l'éditeur fictif « Éditions du Belvédère » : un monogramme dessiné ici, déclaré « réalisé par le Club » ;
- l'illustration de la série « Les Lanternes du port » : une illustration originale de biblyO (univers maritime) ;
- la recherche d'images dans les sources libres, activée sur les **réponses inventées** des essais (instance de
  développement, adresse de contact d'exemple).

Aucun portrait de personne n'est créé : les auteurs gardent leurs initiales, sauf si la personne qui fait la recette
importe le dessin d'essai proposé par la recherche (« Lou Marée »).

Usage : BIBLYO_DATA_DIR=<instance>/data uv run --frozen python scripts/recette_l12.py --illustration <png>
"""

from __future__ import annotations

import argparse
import io
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw
from sqlalchemy import select

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from biblyo.core.db import Database  # noqa: E402
from biblyo.core.settings_store import set_setting  # noqa: E402
from biblyo.modules.catalogue import images, service  # noqa: E402
from biblyo.modules.catalogue.models import DocumentType, Edition, Publisher, Series, Work  # noqa: E402

CLUB = images.ImageInput(
    nature="logo", rights="club", credit="Monogramme d’essai dessiné pour la recette", confirmed=True
)


def _logo() -> bytes:
    """Un monogramme original pour un éditeur fictif : un « B » sur une tour stylisée."""
    image = Image.new("RGB", (480, 480), (251, 244, 232))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((40, 40, 440, 440), radius=72, fill=(30, 92, 102))
    draw.rectangle((200, 150, 280, 370), fill=(251, 244, 232))
    draw.polygon([(185, 150), (240, 95), (295, 150)], fill=(232, 160, 74))
    draw.rectangle((150, 370, 330, 395), fill=(232, 160, 74))
    draw.rectangle((226, 300, 254, 370), fill=(30, 92, 102))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def _notice(database: Database, title: str, code: str, **values: object) -> int:
    with database.session() as session:
        type_id = session.scalar(select(DocumentType.id).where(DocumentType.code == code))
    return service.create_notice(
        database,
        service.IdentityInput(
            title=title, document_type_id=type_id, section_id=None, audience=str(values.get("audience", "")),
            contributors=tuple(service.ContributorInput(name=name) for name in values.get("authors", ())),  # type: ignore[attr-defined]
        ),
        service.SeriesInput(title=str(values.get("series", "")), volume=str(values.get("volume", ""))),
        service.ContentInput(summary=str(values.get("summary", "")), categories=str(values.get("categories", "")),
                             genres=str(values.get("genres", "")), keywords=""),
        service.EditionInput(isbn="", publisher=str(values.get("publisher", "")), year=str(values.get("year", "")),
                             language="fre", collection="", pages=""),
        None,
    )  # fmt: skip


def _documentary(database: Database) -> bool:
    """Un documentaire fictif à deux exemplaires ; rien si la recette l'a déjà."""
    title = "Les Oiseaux du littoral"
    with database.session() as session:
        if session.scalar(select(Work.id).where(Work.title == title)) is not None:
            return False
    work = _notice(
        database, title, "documentaire", authors=("Basile Grève",), publisher="Éditions de la Jetée", year="2021",
        audience="all", categories="Documentaire", genres="Nature",
        summary="Un guide d’observation des oiseaux des côtes, saison par saison, avec cartes et silhouettes.",
    )  # fmt: skip
    with database.session() as session:
        edition = session.scalar(select(Edition.id).where(Edition.work_id == work))
    assert edition is not None
    service.add_copies(database, edition, 2, "", None)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--illustration", type=Path, required=True, help="PNG de l'illustration de série")
    args = parser.parse_args()
    data_dir = Path(os.environ["BIBLYO_DATA_DIR"])
    database = Database(data_dir / "biblyo.sqlite")
    media = data_dir / "media"
    try:
        added = _documentary(database)  # lot L12-I : la fiche « documentaire » de la recette
        with database.session() as session:
            if session.scalar(select(Work.id).where(Work.title == "Le Messager du vent")) is not None:
                print("Documentaire ajouté." if added else "Instance déjà complétée : rien à faire.")
                return 0
        for volume, summary in (("1", "Une messagère traverse les montagnes pour porter une lettre sans adresse."),
                                ("2", "La lettre mène à un village qui n’existe sur aucune carte.")):  # fmt: skip
            work = _notice(
                database, "Le Messager du vent" if volume == "1" else "Le Village sans carte", "manga",
                authors=("Mei Kazehana", "Sora Tanabe"), series="Le Messager du vent", volume=volume,
                publisher="Presse Imaginaire", year="2022", audience="teen", categories="Manga", genres="Aventure",
                summary=summary,
            )  # fmt: skip
            with database.session() as session:
                edition = session.scalar(select(Edition.id).where(Edition.work_id == work))
            assert edition is not None
            service.add_copies(database, edition, 1, "", None)
        work = _notice(
            database, "Le Jardin des quatre saisons", "album", authors=("Clio Ventoux", "Inès Valrose", "Lou Marée"),
            publisher="Éditions de la Jetée", year="2020", audience="children", categories="Jeunesse",
            genres="Nature", summary="Un album à trois voix sur un jardin qui change de couleur à chaque saison.",
        )  # fmt: skip
        with database.session() as session:
            edition = session.scalar(select(Edition.id).where(Edition.work_id == work))
            publisher = session.scalar(select(Publisher.id).where(Publisher.name == "Éditions du Belvédère"))
            series = session.scalar(select(Series.id).where(Series.title == "Les Lanternes du port"))
        assert edition is not None and publisher is not None and series is not None
        service.add_copies(database, edition, 2, "", None)
        images.attach(database, media, "publisher", publisher, _logo(), CLUB, None)
        illustration = images.ImageInput(
            nature="dessin", rights="club", credit="Illustration originale de biblyO (univers maritime)", confirmed=True
        )
        images.attach(database, media, "series", series, args.illustration.read_bytes(), illustration, None)
        with database.session(write=True) as session:
            set_setting(session, images.SEARCH_SETTING, True)
            set_setting(session, images.CONTACT_SETTING, "recette@example.org")
    finally:
        database.dispose()
    print(
        "Instance complétée : manga, album à trois auteurs, documentaire, logo d’éditeur, illustration de série, "
        "recherche activée."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
