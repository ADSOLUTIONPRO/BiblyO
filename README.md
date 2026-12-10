# biblyO

Gestion de bibliothèque auto-hébergée, en français, pensée pour les petites bibliothèques associatives : catalogue à
trois niveaux (œuvre, édition, exemplaire), séries et cotes, rangement sur des étagères réelles, lecteurs et familles,
prêts et retours au comptoir, enrichissement depuis la BnF et le Sudoc, import d'un catalogue Excel avec simulation,
exports complets, codes-barres et étiquettes A4, scanner universel à la douchette, carnet d'état physique des livres
(constats au prêt et au retour, photos, livre en 3D), catalogage avancé (dates, identifiants selon le document,
complétude contextuelle, assistant de saisie), fiche du livre en tableau de bord illustré, portraits et logos avec
leur provenance.

- **Installation sur un Synology** (Container Manager, sans ligne de commande) : [`INSTALLATION-SYNOLOGY.md`](INSTALLATION-SYNOLOGY.md)
- **Mise à jour** : [`docs/MISE-A-JOUR.md`](docs/MISE-A-JOUR.md)
- **Sauvegarde et restauration** : [`docs/SAUVEGARDE-RESTAURATION.md`](docs/SAUVEGARDE-RESTAURATION.md)
- **Douchette et étiquettes** (mise en service) : [`docs/DOUCHETTE-ET-ETIQUETTES.md`](docs/DOUCHETTE-ET-ETIQUETTES.md)
- **Notes de version** : [`CHANGELOG.md`](CHANGELOG.md)
- **Sécurité** : [`SECURITY.md`](SECURITY.md)

## Image Docker

```sh
docker pull ghcr.io/adsolutionpro/biblyo:1.6.0
```

Image `linux/amd64`, construite par GitHub Actions depuis l'étiquette de version, après les tests et une recette
complète d'installation. Chaque version a son numéro et son empreinte (digest), publiés dans les notes de version.
Aucune étiquette `latest` n'est à utiliser en production.

L'image ne contient aucune donnée, aucun compte et aucun secret. La base se crée à la main (`biblyo db upgrade`), le
premier administrateur par un jeton à usage unique (`biblyo install token`, puis la page `/installation`).

## Développement

Prérequis : Python 3.12 et [uv](https://docs.astral.sh/uv/).

```sh
make setup                                  # dépendances verrouillées (uv.lock)
python scripts/build_css.py --telecharger macos-arm64   # ou linux-x64… : CLI Tailwind, empreinte vérifiée
make css                                    # feuille de style
make check                                  # contrôles et tests
BIBLYO_ENV=development BIBLYO_DATA_DIR=./data BIBLYO_BACKUP_DIR=./sauvegardes uv run biblyo db upgrade
BIBLYO_ENV=development BIBLYO_DATA_DIR=./data BIBLYO_BACKUP_DIR=./sauvegardes uv run biblyo serve
```

`compose.yml` sert au développement local ; la production utilise `deploy/synology/compose.yaml`.

## Licence et droits

```
Copyright © 2026 Adrien Zerbib (AD SOLUTION PRO)
Licensed under the EUPL-1.2
```

- **Code original de biblyO** : Adrien Zerbib est titulaire, à titre personnel, des droits qu'il détient sur les
  contributions originales et protégeables ; il les met à disposition sous la licence
  **EUPL-1.2** ([`LICENSE`](LICENSE), texte officiel ; la version française a la même valeur que les autres). La
  licence permet d'utiliser, de modifier, de redistribuer et de vendre biblyO, en laissant le code sous EUPL-1.2 ; elle
  ne transfère pas la propriété. Détail : [`NOTICE`](NOTICE).
- **Développement assisté par IA** : biblyO a été écrit avec Claude Code, sur les instructions du titulaire, qui l'a
  conçu, arbitré, relu et validé. Il n'est pas affirmé que chaque ligne produite ainsi fait l'objet d'un droit d'auteur
  exclusif ([audit d'indépendance](docs/rapports/AUDIT-INDEPENDANCE-BIBLYO-V1.md), section 9).
- **Illustrations originales** de biblyO (pictogrammes et illustrations SVG, illustrations peintes générées avec
  ChatGPT) : **EUPL-1.2**, dans la mesure où les droits nécessaires existent ; marques, logos, couvertures, portraits
  et médias tiers exclus. Provenance et conditions : [`ASSETS-LICENSE.md`](ASSETS-LICENSE.md).
- **Composants tiers** (bibliothèques, polices, icônes Lucide, dépendances Python, paquets de l'image Docker, données
  de test) : propriété de leurs auteurs, sous leurs propres licences, jointes ;
  [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) et [`docs/PROVENANCE.md`](docs/PROVENANCE.md).
- **Édition et distribution** : AD SOLUTION PRO est le nom commercial sous lequel Adrien Zerbib développe, édite et
  distribue biblyO (pas une personne morale distincte, pas un second titulaire). Le compte GitHub ADSOLUTIONPRO publie
  le dépôt et l'image ; ce compte n'est pas titulaire des droits.
