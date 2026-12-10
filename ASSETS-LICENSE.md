# Ressources graphiques de biblyO : provenance et licence

Ce document dit d'où viennent les ressources graphiques livrées avec biblyO et sous quelle licence elles le sont. Il
ne garantit aucun droit qui n'existe pas. Le code de biblyO est sous EUPL-1.2 (`LICENSE`) ; les composants tiers sont
recensés dans [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Licence des illustrations originales de biblyO

Décision du titulaire (10 décembre 2026) : les **illustrations originales de biblyO** — les 45 illustrations peintes
du pack (§ 1) et les pictogrammes et illustrations dessinés en SVG (§ 3) — sont mises à disposition sous la
**Licence publique de l'Union européenne, version 1.2 (EUPL-1.2)**, comme le reste de biblyO, **dans la mesure où
les droits nécessaires existent** : la licence porte sur les droits que le titulaire détient sur ces illustrations ;
elle n'en crée pas et n'en garantit pas là où la loi applicable n'en reconnaît pas.

**Ne sont pas couverts** par cette licence, et relèvent de leurs propres droits :

- les marques et logos (dont ceux d'éditeurs), les couvertures de livres, les portraits et photographies de
  personnes, et tout autre média tiers ;
- les images qu'une bibliothèque importe elle-même dans son installation (couvertures, portraits, logos, illustrations
  de série, par exemple depuis Wikimedia Commons) : elles gardent leur licence, leur auteur et leur page d'origine ;
- les composants tiers (polices, icônes, bibliothèques), sous leurs licences (`THIRD_PARTY_NOTICES.md`).

## 1. Illustrations peintes — BiblyO Illustration Pack 1.0

| | |
|---|---|
| Fichiers | `src/biblyo/static/illustrations/pack/` : 45 images WebP (29 badges de classification, 8 univers littéraires, 6 ambiances, 2 personnages fictifs). Liste exacte : `src/biblyo/core/illustration_pack.py` (`used_files()`), vérifiée par les tests |
| Origine | Images **générées avec ChatGPT** (OpenAI) pour biblyO, à la demande du projet, puis découpées dans des planches de travail, nettoyées et optimisées. Archive `BiblyO-Illustration-Pack-1.0.zip` remise par le titulaire du projet et validée le 9 décembre 2026 (registre de provenance du projet) |
| Nature | Images raster ; il n'en existe pas de source vectorielle. Décorations seulement, jamais des données |
| Modifications | Aucune retouche du dessin ni des couleurs dans biblyO ; seulement l'affichage (taille, coins arrondis des vignettes) |

### Conditions d'utilisation du service de génération

Les [conditions d'utilisation pour l'Europe d'OpenAI](https://openai.com/fr-FR/policies/eu-terms-of-use/) (« Updated:
16 janvier 2026 », consultées le 9 décembre 2026) prévoient, dans leur section *Content* (texte original en anglais) :

> « As between you and OpenAI, and to the extent permitted by applicable law, you (a) retain your ownership rights in
> Input and (b) own the Output. We hereby assign to you all our right, title, and interest, if any, in and to
> Output. »

et, sous *Similarity of content* :

> « Due to the nature of our Services and artificial intelligence generally, Output may not be unique and other users
> may receive similar output from our Services. Our assignment above does not extend to other users' output or any
> Third Party Output. »

Ce que cela permet de dire, et seulement cela :

- Entre l'utilisateur qui a généré les images et OpenAI, les résultats appartiennent à l'utilisateur, **dans la mesure
  permise par la loi applicable**. OpenAI cède ses éventuels droits (« if any »).
- La protection par le droit d'auteur d'une image générée dépend de la loi applicable et de la part de création
  humaine. Elle **n'est ni établie ni garantie ici**.
- Une image semblable peut avoir été produite pour d'autres personnes. Aucune exclusivité n'est revendiquée.
- Les mêmes conditions laissent à l'utilisateur la responsabilité du contenu (« You are responsible for Content ») et
  du respect des droits des tiers.

En conséquence :

- la licence EUPL-1.2 ci-dessus vaut pour ces images **dans la mesure où les droits nécessaires existent** ; elle ne
  prétend pas à une exclusivité qu'un résultat généré ne peut pas garantir ;
- l'origine générée est indiquée ici et dans le registre de provenance du projet ; elle doit rester mentionnée ;
- à l'examen visuel des 45 fichiers, aucun personnage d'une œuvre protégée, aucun logo, aucune marque et aucune
  couverture commerciale n'ont été identifiés. Cet examen n'est pas une recherche d'antériorité.

### Règles d'usage dans biblyO

- Les deux **personnages fictifs** sont purement décoratifs (écrans vides). Ils ne sont jamais présentés comme le
  portrait d'un auteur ni d'une personne réelle.
- Les **badges** illustrent un libellé de la base, ou son équivalent validé (« BD » pour « Bande dessinée », « Art »
  pour « Arts », « Conte » pour « Contes »). Le vrai libellé reste écrit et lu, et les filtres ne changent pas.
- Les **univers** du Résumé sont des ambiances, légendées comme telles. Ils ne représentent jamais l'histoire du livre.

## 2. Exclu de la distribution

Ne sont **ni versionnés, ni livrés** (dépôt, paquet Python ou image Docker) :

- les dix **planches de référence** du pack. Elles contiennent des cartes et codes-barres fictifs, ainsi que des
  logos et couleurs de marque non autorisés ;
- les PNG maîtres et l'archive du pack ;
- toute **maquette** contenant des personnages protégés, des couvertures commerciales, ou des logos fictifs ou tiers,
  y compris les premières maquettes de travail et l'image de fiche validée pour 1.6.0.

Ces fichiers servent de références de travail, hors du dépôt. Le paquet Python ne contient que `src/biblyo`, et
l'image Docker exclut `docs/` et `tests/` (`.dockerignore`).

## 3. Autres ressources graphiques livrées

| Ressource | Fichiers | Provenance et conditions |
|---|---|---|
| Logo et nom de biblyO | `static/icons/logo.svg`, macros `logo` et `wordmark` | Identité du projet : signes distinctifs, hors de la licence des illustrations |
| Pictogrammes et illustrations SVG | `static/illustrations/pictos.svg`, `scenes.svg` | Créés pour biblyO par `scripts/illustrations.py` ; EUPL-1.2, comme le dépôt |
| Icônes de l'interface | `static/icons/sprite.svg` | Lucide, licence dans `static/icons/licenses/` |
| Polices | `static/fonts/` | SIL OFL 1.1, textes dans `static/fonts/licenses/` ; détail dans `THIRD_PARTY_NOTICES.md` |

Les images qu'une bibliothèque importe elle-même (couvertures, portraits, logos de Wikimedia Commons) sont des
**données de son installation**. Elles gardent leur licence, leur auteur et leur page d'origine, et ne sont jamais
versionnées.

## 4. Fichiers de licence livrés

`LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES.md` et ce fichier accompagnent biblyO : à la racine du dépôt, dans l'image
Docker (`/app`) et parmi les fichiers joints à chaque version publiée. Ce document est mis à jour si l'origine ou les
conditions d'une ressource changent (nouveau pack, autre outil).
