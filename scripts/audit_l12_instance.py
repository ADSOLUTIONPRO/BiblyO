#!/usr/bin/env python3
# SPDX-License-Identifier: EUPL-1.2
"""Instance de recette isolée de la mission L12 (audit ergonomique) : données entièrement inventées.

Sur l'ordinateur qui la lance, jamais DEV, jamais le Synology. Le fonds couvre les cas que l'audit compare :

- une série de BD (« Les Lanternes du port ») : tomes 1, 2, 3 et 5 présents, le 4 à vérifier, le 6 confirmé manquant ;
  trois exemplaires du tome 1 aux carnets différents (contrôlé sans défaut, anomalies avec photo et décision
  d'entretien, jamais contrôlé), le tome 2 en prêt, le tome 3 avec un constat en brouillon ;
- un livre indépendant avec un seul exemplaire (« Le Phare des brumes »), un prêt rendu, des dates ;
- un magazine (ISSN, EAN, numéro et hors-série) ;
- un livre ancien sans ISBN, consultable sur place, très abîmé ;
- une notice sans exemplaire et incomplète (« Atlas des vents imaginaires ») ;
- une notice à deux éditions et quatorze exemplaires (« Contes du vent du nord ») ;
- une notice dont l'enrichissement s'appuie sur les réponses enregistrées des tests (sources publiques, aucun appel
  réseau, aucune donnée du Club) ;
- des emplacements (salle, bacs BD, romans, périodiques, réserve) et une lectrice inventée.

Les codes-barres suivent la numérotation de biblyO (`EX-000001`…), comme au Club, sans en être.

Usage (depuis le dépôt) :
  uv run --frozen python scripts/audit_l12_instance.py --dossier <dossier neuf>
  uv run --frozen python scripts/audit_l12_instance.py --dossier <dossier neuf> --preparer-seulement

Le dossier doit être neuf ; `instance.json` y décrit les comptes et les identifiants utiles à la campagne de captures.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

DEPOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPOT / "src"))

LIBRARY_NAME = "Recette L12 — données fictives"
#: Réponses enregistrées des sources bibliographiques (jeu d'essai des tests) : l'enrichissement fonctionne sans réseau.
FIXTURES = DEPOT / "tests" / "fixtures" / "sources" / "enregistrees"


def isbn13(stem: str) -> str:
    """Un ISBN-13 inventé, avec sa clé exacte (les formulaires refusent une clé fausse)."""
    digits = [int(char) for char in stem]
    total = sum(value * (3 if index % 2 else 1) for index, value in enumerate(digits))
    return stem + str((10 - total % 10) % 10)


def cover(title: str, color: tuple[int, int, int], motif: int) -> bytes:
    """Une couverture inventée : aplat, motif géométrique, cartouche avec le titre. Aucune image réelle."""
    from PIL import Image, ImageDraw, ImageFont

    width, height = 600, 860
    image = Image.new("RGB", (width, height), color)
    draw = ImageDraw.Draw(image)
    dark = tuple(max(0, value - 60) for value in color)
    light = tuple(min(255, value + 80) for value in color)
    if motif == 0:  # phare et mer
        draw.rectangle((0, 560, width, height), fill=dark)
        draw.polygon([(270, 560), (330, 560), (315, 300), (285, 300)], fill=(245, 240, 228))
        draw.rectangle((278, 270, 322, 300), fill=(246, 206, 92))
        draw.polygon([(322, 285), (width, 200), (width, 370)], fill=light)
    elif motif == 1:  # lanternes
        for index, x in enumerate((110, 250, 390, 520)):
            y = 260 + (index % 2) * 90
            draw.line((x, 0, x, y), fill=light, width=4)
            draw.ellipse((x - 46, y, x + 46, y + 110), fill=(246, 206, 92))
        draw.rectangle((0, 640, width, height), fill=dark)
    elif motif == 2:  # bandes
        for row in range(0, height, 70):
            draw.rectangle((0, row, width, row + 24), fill=light)
    else:  # collines
        draw.ellipse((380, 110, 500, 230), fill=(246, 206, 92))
        draw.polygon([(0, 620), (200, 430), (360, 580), (width, 400), (width, height), (0, height)], fill=dark)
    draw.rectangle((40, 40, width - 40, 210), fill=(250, 246, 236))
    try:
        font = ImageFont.load_default(size=40)
    except TypeError:  # Pillow sans FreeType : la police intégrée, petite
        font = ImageFont.load_default()
    words, lines, line = title.split(), [], ""
    for word in words:
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) > width - 120 and line:
            lines.append(line)
            line = word
        else:
            line = trial
    lines.append(line)
    for index, text in enumerate(lines[:3]):
        draw.text((60, 62 + index * 46), text, fill=dark, font=font)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def photo() -> bytes:
    """Une photo d'anomalie inventée : un coin de page déchiré, dessiné."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (800, 600), (236, 228, 210))
    draw = ImageDraw.Draw(image)
    draw.rectangle((80, 60, 720, 540), fill=(250, 247, 238))
    for row in range(110, 520, 28):
        draw.line((130, row, 660, row), fill=(170, 165, 150), width=3)
    draw.polygon([(560, 60), (720, 60), (720, 230), (640, 150)], fill=(236, 228, 210))
    draw.line((560, 60, 640, 150, 720, 230), fill=(120, 90, 60), width=4)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=88)
    return buffer.getvalue()


def prepare(folder: Path) -> dict:
    import sqlite3

    from sqlalchemy import select

    from biblyo.config import Settings
    from biblyo.core.db import Database
    from biblyo.core.migrate import upgrade
    from biblyo.core.settings_store import set_setting
    from biblyo.modules.admin import service as admin
    from biblyo.modules.catalogue import heritage, metadata
    from biblyo.modules.catalogue import service as catalogue
    from biblyo.modules.catalogue.metadata import DateInput, IdentifierInput
    from biblyo.modules.catalogue.models import DocumentType, Edition
    from biblyo.modules.circulation import rules
    from biblyo.modules.circulation import service as circulation
    from biblyo.modules.circulation.service import Actor as LoanActor
    from biblyo.modules.circulation.service import LendItem, LendRequest
    from biblyo.modules.condition import care
    from biblyo.modules.condition import service as condition
    from biblyo.modules.condition.service import Actor, Decision, DeclarationInput, DeclarationItem, FindingInput
    from biblyo.modules.holdings import service as holdings
    from biblyo.modules.holdings.service import LocationInput
    from biblyo.modules.patrons import service as patrons
    from biblyo.modules.patrons.service import PersonInput, Registration

    (folder / "data").mkdir(parents=True)
    (folder / "sauvegardes").mkdir()
    settings = Settings(env="development", data_dir=folder / "data", backup_dir=folder / "sauvegardes")
    upgrade(settings)
    database = Database(settings.database_path)
    accounts = {"recette-admin": secrets.token_urlsafe(9), "recette-benevole": secrets.token_urlsafe(9)}
    admin.create_account_with_password(database, "recette-admin", "Camille Recette", "admin", accounts["recette-admin"])
    admin.create_account_with_password(
        database, "recette-benevole", "Dominique Recette", "volunteer", accounts["recette-benevole"]
    )
    with database.session(write=True) as session:
        set_setting(session, "library.name", LIBRARY_NAME)
        types = dict(session.execute(select(DocumentType.code, DocumentType.id)).all())
        # Les constats, décisions, rangements et prêts du fonds sont au nom de l'administratrice inventée
        admin_id = session.execute(sqlite_text("SELECT id FROM users WHERE username = 'recette-admin'")).scalar_one()
    everything = Actor(admin_id, frozenset({"*"}))

    def notice(title: str, code: str, **values: str) -> tuple[int, int]:
        people = tuple(catalogue.ContributorInput(name=name) for name in values.pop("authors", "").split("|") if name)
        work = catalogue.create_notice(
            database,
            catalogue.IdentityInput(
                title=title,
                document_type_id=types[code],
                subtitle=values.pop("subtitle", ""),
                contributors=people,
                audience=values.pop("audience", ""),
            ),
            catalogue.SeriesInput(title=values.pop("series", ""), volume=values.pop("volume", "")),
            catalogue.ContentInput(
                summary=values.pop("summary", ""),
                categories=values.pop("categories", ""),
                genres=values.pop("genres", ""),
                keywords=values.pop("keywords", ""),
            ),
            catalogue.EditionInput(
                isbn=values.pop("isbn", ""),
                publisher=values.pop("publisher", ""),
                year=values.pop("year", ""),
                pages=values.pop("pages", ""),
                collection=values.pop("collection", ""),
            ),
            None,
        )
        with database.session() as session:
            edition = session.scalar(select(Edition.id).where(Edition.work_id == work))
        assert edition is not None
        return work, edition

    def with_cover(edition: int, title: str, color: tuple[int, int, int], motif: int) -> None:
        catalogue.set_cover(database, edition, cover(title, color, motif), settings.media_dir, None)

    def validated(copy_id: int, overall: str, *findings: FindingInput) -> int:
        report = condition.open_draft(database, copy_id, "initial", everything)
        for item in findings:
            condition.add_finding(database, report, item, everything)
        condition.set_summary(database, report, everything, overall=overall)
        condition.validate(database, report, everything)
        return report

    ids: dict[str, object] = {}

    # --- Emplacements -------------------------------------------------------------------------------------------------
    room = holdings.create_location(database, "room", None, LocationInput("Salle principale"), None)
    reserve = holdings.create_location(database, "room", None, LocationInput("Réserve"), None)
    bd = holdings.create_location(database, "furniture", room, LocationInput("Bacs BD", code="BD"), None)
    novels = holdings.create_location(database, "furniture", room, LocationInput("Romans", code="RO"), None)
    press = holdings.create_location(database, "furniture", room, LocationInput("Périodiques", code="PE"), None)
    case = holdings.create_location(database, "furniture", reserve, LocationInput("Armoire vitrée", code="AV"), None)
    bd_levels = holdings.create_levels(database, bd, 2, "30", None)
    novel_levels = holdings.create_levels(database, novels, 3, "30", None)
    press_levels = holdings.create_levels(database, press, 1, "40", None)
    case_levels = holdings.create_levels(database, case, 1, "12", None)
    ids["emplacements"] = {"bd": bd, "romans": novels, "periodiques": press, "armoire": case, "bac1": bd_levels[0]}

    # --- Série de BD --------------------------------------------------------------------------------------------------
    series_titles = {
        1: "La Nuit des falots",
        2: "Le Gardien des bouées",
        3: "Marée basse à Port-Sel",
        5: "Les Feux de l’estuaire",
    }
    palette = {1: (46, 74, 128), 2: (150, 70, 52), 3: (40, 112, 104), 5: (120, 64, 128)}
    volumes: dict[int, dict[str, object]] = {}
    for number, title in series_titles.items():
        work, edition = notice(
            title,
            "bd",
            authors="Lou Marée|Ana Brisant",
            series="Les Lanternes du port",
            volume=str(number),
            publisher="Éditions du Belvédère",
            year=str(2017 + number),
            pages="56",
            isbn=isbn13(f"9782000001{number:02d}"),
            summary={
                1: "Le soir de la fête des falots, Maëlle découvre qu’une lanterne s’allume toute seule au bout du "
                "môle. Son frère Ilan jure qu’il n’y est pour rien.",
                2: "Une bouée disparaît chaque nuit. Le vieux gardien accuse les mouettes ; Maëlle soupçonne un "
                "passager clandestin.",
            }.get(number, ""),
        )
        with_cover(edition, title, palette[number], 1 if number % 2 else 3)
        copies = catalogue.add_copies(database, edition, 3 if number == 1 else 1, "", None)
        volumes[number] = {"work": work, "edition": edition, "copies": copies}
    with database.session() as session:
        series_id = session.execute(
            sqlite_text("SELECT id FROM series WHERE title = :title"), {"title": "Les Lanternes du port"}
        ).scalar_one()
    with database.session() as session:
        seen = heritage.fingerprint(session, series_id)
    heritage.apply_series(
        database,
        series_id,
        heritage.SeriesInfo(
            title="Les Lanternes du port",
            status="ongoing",
            summary="Une saga d’aventures maritimes dans un port imaginaire de l’Atlantique : chaque tome est une "
            "enquête de Maëlle et Ilan, enfants de la gardienne du phare.",
            audience="all",
            categories=("Bande dessinée", "Aventure"),
        ),
        expected=seen,
        user_id=None,
    )
    catalogue.confirm_volumes(database, series_id, "1", "6", "Liste de l’éditeur (fictive)", None)
    ids["serie"] = {"id": series_id, "tomes": volumes}

    # --- Livre indépendant, un seul exemplaire ---------------------------------------------------------------------
    phare, phare_edition = notice(
        "Le Phare des brumes",
        "livre",
        authors="Romane Ventadour",
        subtitle="roman",
        isbn=isbn13("978200000201"),
        publisher="Éditions du Belvédère",
        year="1961",
        pages="212",
        audience="adult",
        summary="Un gardien de phare tient le journal des bateaux qui ne passent plus. Peu à peu, les pages se "
        "remplissent de navires que personne d’autre ne voit.",
        categories="Roman",
        genres="Roman d’aventures",
        keywords="phare|mer|journal",
    )
    with_cover(phare_edition, "Le Phare des brumes", (34, 58, 74), 0)
    metadata.add_date(
        database,
        "work",
        phare,
        DateInput("first_publication", "year", year="1959", source="mention de l’éditeur"),
        None,
    )
    metadata.add_date(
        database,
        "edition",
        phare_edition,
        DateInput("printing", "month", year="1961", month="9", source="achevé d’imprimer"),
        None,
    )
    (phare_copy,) = catalogue.add_copies(database, phare_edition, 1, "", None)
    ids["phare"] = {"work": phare, "edition": phare_edition, "copy": phare_copy}

    # --- Magazine ----------------------------------------------------------------------------------------------------
    journal, journal_edition = notice(
        "Le Journal des Curieux n° 312", "magazine", series="Le Journal des Curieux", volume="312",
        publisher="Presse Imaginaire",
    )  # fmt: skip
    catalogue.update_edition(
        database,
        journal_edition,
        catalogue.EditionInput(
            isbn=None, publisher="Presse Imaginaire", year="2024", date="03/2024", issue_number="312"
        ),
        None,
        None,
    )
    metadata.add_identifier(database, journal_edition, IdentifierInput("issn", "0000-0019"), None)
    metadata.add_identifier(database, journal_edition, IdentifierInput("ean", isbn13("377000000001")), None)
    with_cover(journal_edition, "Le Journal des Curieux 312", (176, 120, 40), 2)
    (journal_copy,) = catalogue.add_copies(database, journal_edition, 1, "", None)
    ids["magazine"] = {"work": journal, "edition": journal_edition, "copy": journal_copy}

    # --- Livre ancien ------------------------------------------------------------------------------------------------
    ancient, ancient_edition = notice(
        "Traité des petites bibliothèques", "livre_ancien", authors="Jean-Baptiste Fictif"
    )
    catalogue.update_edition(
        database,
        ancient_edition,
        catalogue.EditionInput(isbn=None, printer="Imprimerie de la Licorne", publication_place="Lyon"),
        None,
        None,
    )
    metadata.add_date(
        database,
        "edition",
        ancient_edition,
        DateInput("publication", "year", year="1750", qualifier="circa", source="page de titre, date restituée"),
        None,
    )
    metadata.add_identifier(
        database, ancient_edition, IdentifierInput("bib_reference", "Répertoire fictif, II, 123"), None
    )
    (ancient_copy,) = catalogue.add_copies(database, ancient_edition, 1, "", None)
    ids["ancien"] = {"work": ancient, "edition": ancient_edition, "copy": ancient_copy}

    # --- Notice sans exemplaire, incomplète --------------------------------------------------------------------------
    atlas, atlas_edition = notice("Atlas des vents imaginaires", "livre", authors="Clio Ventoux", publisher="")
    metadata.set_identifier_status(database, atlas_edition, "isbn", "to_search", "", None)
    ids["sans_exemplaire"] = {"work": atlas, "edition": atlas_edition}

    # --- Deux éditions, quatorze exemplaires --------------------------------------------------------------------------
    tales, tales_first = notice(
        "Contes du vent du nord",
        "livre",
        authors="Inès Valrose",
        isbn=isbn13("978200000301"),
        publisher="Éditions du Belvédère",
        year="1998",
        pages="148",
        audience="children",
        summary="Douze contes où le vent du nord rend visite aux villages de la côte, chacun à sa manière.",
        categories="Contes",
        collection="Les Grands Récits",
    )
    tales_second = catalogue.add_edition(
        database,
        tales,
        catalogue.EditionInput(
            isbn=isbn13("978200000302"), publisher="Éditions de la Jetée", year="2015", pages="160",
            collection="Poche Jetée", statement="Édition de poche",
        ),
        None,
    )  # fmt: skip
    with_cover(tales_first, "Contes du vent du nord", (70, 110, 150), 3)
    with_cover(tales_second, "Contes du vent du nord (poche)", (96, 132, 74), 2)
    tales_copies_first = catalogue.add_copies(database, tales_first, 2, "", None)
    tales_copies_second = catalogue.add_copies(database, tales_second, 12, "Lot pour les ateliers", None)
    ids["plusieurs_editions"] = {
        "work": tales,
        "editions": [tales_first, tales_second],
        "copies": tales_copies_first + tales_copies_second,
    }

    # --- Enrichissement (réponses enregistrées des tests) ------------------------------------------------------------
    enrich, enrich_edition = notice("Le Petit Prince", "livre", isbn="9782070612758", publisher="Galimard")
    ids["enrichissement"] = {"work": enrich, "edition": enrich_edition}

    # --- Statuts et rangement --------------------------------------------------------------------------------------
    connection = sqlite3.connect(settings.database_path)
    connection.execute("UPDATE copies SET status = 'available'")
    first_volume = volumes[1]["copies"]
    assert isinstance(first_volume, list)
    unshelved = [first_volume[2], *tales_copies_second[8:]]
    marks = ",".join("?" * len(unshelved))
    connection.execute(f"UPDATE copies SET status = 'in_processing' WHERE id IN ({marks})", unshelved)  # noqa: S608
    connection.execute("UPDATE copies SET is_loanable = 0 WHERE id = ?", (ancient_copy,))
    connection.commit()
    connection.close()
    bd_copies = [first_volume[0], first_volume[1]] + [
        copy
        for number in (2, 3, 5)
        for copy in volumes[number]["copies"]  # type: ignore[union-attr]
    ]
    holdings.shelve(database, bd_copies, bd_levels[0], user_id=admin_id)
    holdings.shelve(database, [phare_copy], novel_levels[0], user_id=admin_id)
    holdings.shelve(database, tales_copies_first, novel_levels[1], user_id=admin_id)
    holdings.shelve(database, tales_copies_second[:8], novel_levels[2], user_id=admin_id)
    holdings.shelve(database, [journal_copy], press_levels[0], user_id=admin_id)
    holdings.shelve(database, [ancient_copy], case_levels[0], user_id=admin_id)

    # --- Carnets d'état ---------------------------------------------------------------------------------------------
    validated(first_volume[0], "good")
    damaged = condition.open_draft(database, first_volume[1], "initial", everything)
    plan = condition.declare(
        database,
        damaged,
        DeclarationInput(
            ("front_cover", "pages_all"),
            (
                DeclarationItem("cover.scratch", ("front_cover",), "", "moderate", "", "Rayure en haut à droite"),
                DeclarationItem("pages.tear", ("pages_all",), "12, 13", "minor", "repair_possible", ""),
            ),
            {"front_cover": "top_right"},
        ),
        everything,
    )
    lineage, zone = plan.lineage_of(1)
    condition.add_photo(database, settings.media_dir, damaged, photo(), everything, lineage=lineage, zone=zone)
    condition.set_summary(database, damaged, everything, overall="acceptable")
    condition.validate(database, damaged, everything)
    care.record_decision(database, first_volume[1], "to_clean", "traces de doigts sur la couverture", everything)
    second_volume = volumes[2]["copies"]
    third_volume = volumes[3]["copies"]
    fifth_volume = volumes[5]["copies"]
    assert isinstance(second_volume, list) and isinstance(third_volume, list) and isinstance(fifth_volume, list)
    validated(second_volume[0], "very_good")
    draft = condition.open_draft(database, third_volume[0], "inspection", everything)
    condition.add_finding(database, draft, FindingInput("corner.dog_ear", "front_corner_top", "tip"), everything)
    validated(fifth_volume[0], "as_new")
    validated(
        phare_copy,
        "acceptable",
        FindingInput("spine.crease", "spine", "", severity="minor"),
        FindingInput("pages.annotation", "page_right", "", page="47", severity="minor", comment="Crayon"),
    )
    care.record_decision(database, phare_copy, "repair_possible", "dos à renforcer", everything)
    validated(
        ancient_copy,
        "very_damaged",
        FindingInput("binding.torn_off", "binding_all", "", severity="major"),
        FindingInput("pages.wavy", "pages_all", "", severity="moderate"),
    )
    for copy in tales_copies_first + tales_copies_second[:3]:
        validated(copy, "good")

    # --- Lectrice, prêt en cours et prêt rendu -----------------------------------------------------------------------
    reader = patrons.register(
        database,
        Registration(
            person=PersonInput(
                first_name="Lina", last_name="Essai", category="adult", email="lina@example.org",
                phone="0601020304", card_number="CARTE-0001",
            ),
            homonyms_confirmed=True,
        ),
        None,
    )  # fmt: skip
    loan_actor = LoanActor(admin_id, frozenset({rules.LEND, rules.RENEW}))

    def lend(copy_id: int) -> None:
        decisions = {copy_id: Decision.parse("unchanged")}

        def after(session, loans, moment):
            condition.record_departures(session, loans, decisions, everything, moment)

        request = LendRequest(reader, (LendItem(copy_id),), rules.MODE_SELF)
        circulation.lend(database, request, loan_actor, after=after)

    def give_back(copy_id: int) -> None:
        def after(session, loans, moment):
            ((loan_id, copy),) = loans
            condition.record_return(session, copy, loan_id, "unchanged", everything, moment)

        circulation.return_copy(database, copy_id, loan_actor, after=after)

    lend(phare_copy)
    give_back(phare_copy)
    lend(first_volume[0])
    give_back(first_volume[0])
    lend(second_volume[0])
    ids["lectrice"] = {"id": reader, "carte": "CARTE-0001"}

    metadata.refresh_all(database, only_outdated=False)
    with database.session() as session:
        codes = dict(session.execute(sqlite_text("SELECT id, barcode FROM copies")).all())
    database.dispose()
    return {"comptes": accounts, "ids": ids, "codes": {str(key): value for key, value in codes.items()}}


def sqlite_text(query: str):
    from sqlalchemy import text

    return text(query)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dossier", required=True, type=Path, help="dossier neuf où tout est créé")
    parser.add_argument("--port", type=int, default=18912)
    parser.add_argument("--hote", default="127.0.0.1", help="127.0.0.1 : cet ordinateur seulement")
    parser.add_argument("--preparer-seulement", action="store_true", help="créer les données sans lancer le serveur")
    options = parser.parse_args()
    folder = options.dossier.expanduser().resolve()
    if folder.exists() and any(folder.iterdir()):
        print(f"ARRÊT : {folder} n'est pas vide. Choisissez un dossier neuf.")
        return 2
    print(f"Préparation de l'instance de recette L12 dans {folder} (données fictives)…", flush=True)
    description = prepare(folder)
    base = f"http://{options.hote}:{options.port}"
    description["adresse"] = base
    (folder / "instance.json").write_text(json.dumps(description, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n=== Instance L12 prête : {base} (comptes et identifiants : {folder / 'instance.json'}) ===", flush=True)
    if options.preparer_seulement:
        return 0
    environment = {
        **os.environ,
        "BIBLYO_ENV": "development",
        "BIBLYO_DATA_DIR": str(folder / "data"),
        "BIBLYO_BACKUP_DIR": str(folder / "sauvegardes"),
        "BIBLYO_BASE_URL": base,
        "BIBLYO_ENRICHMENT_FIXTURES": str(FIXTURES),
    }
    command = [sys.executable, "-c", "from biblyo.cli import main; main()", "serve", "--host", options.hote]
    command += ["--port", str(options.port)]
    try:
        return subprocess.run(command, env=environment, check=False).returncode
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
