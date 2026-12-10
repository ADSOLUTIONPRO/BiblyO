# Recette de biblyO 1.6.0

Version 1.6.0 : **la fiche du livre devient un tableau de bord illustré**, **portraits, logos et illustrations de
série** avec leur provenance, **typographie à 16 px**, **identité illustrée** (illustrations dessinées et peintes).
Une révision de schéma, **0019**, appliquée par `biblyo db upgrade` depuis 0018 (1.5.0) ou directement depuis 0016
(1.4.0). Les vérifications publiées ci-dessous utilisent des **données inventées**.

## 1. Ce qu'apporte la version

- **Fiche du livre** : un seul ordre, le même pour la lecture, le clavier et tous les écrans : exemplaires et leurs
  actions (Prêter ou Retour, Modifier, **Contrôler l'état** toujours visible), informations clés **modifiables sur
  place**, complétude avec « Chercher les informations manquantes », classification en **badges illustrés** (un clic
  mène au catalogue filtré), résumé avec une ambiance de son univers, série, derniers mouvements et historique complet,
  navigation entre tomes en haut et en bas. **Ajout rapide d'exemplaires** sans changer de page ; « Enregistrer et
  ajouter un exemplaire » depuis une nouvelle édition. Chaque carte d'exemplaire dessine le **code-barres de son code
  `EX-` exact**. Captures : `captures-1.6.0/l12-0*`.
- **Portraits, logos et illustrations de série** : une image par personne, éditeur ou série, avec sa nature, son
  origine, son crédit et sa licence, légendée ; jamais un portrait inventé (sans image, les initiales). Recherche
  facultative, désactivée par défaut, dans Wikidata et Wikimedia Commons (images libres, importées après validation).
  Captures : `captures-1.6.0/l12-06*`.
- **Lisibilité** : texte, boutons, libellés et menus à 16 px ; téléphone : en-tête compact, exemplaires dans le premier
  écran. Captures : `captures-1.6.0/l12-07*`, `l12-08*`.
- **Identité illustrée** : 94 pictogrammes et 102 illustrations dessinées (SVG) et 45 illustrations peintes (WebP),
  logo, couleur sarcelle et polices inchangés ; thème sombre. Licence : EUPL-1.2, dans la mesure où les droits
  nécessaires existent ; provenance (illustrations peintes générées avec ChatGPT) et exclusions dans
  [`ASSETS-LICENSE.md`](../../ASSETS-LICENSE.md). Capture : `captures-1.6.0/l12-09-theme-sombre.webp`.
- **Image** : le `Dockerfile` copie désormais `NOTICE` et `ASSETS-LICENSE.md` avec `LICENSE` et
  `THIRD_PARTY_NOTICES.md` ; illustrations WebP et polices WOFF2 servies avec leur vrai type (`image/webp`,
  `font/woff2`). Aucune dépendance Python changée depuis 1.5.0.

## 2. Ce que la migration fait à une base existante

| Révision | Ajoute | Ne modifie pas |
|---|---|---|
| 0019 | Une table, `entity_images` : au plus une image par personne, éditeur ou série, avec sa provenance (vide à la migration) | Aucune ligne existante : exemplaires, codes-barres, inventaires, séquences, notices, éditions, séries, emplacements, prêts, lecteurs, constats, anomalies, photos, décisions d'entretien |

Depuis 1.4.0, `biblyo db upgrade` enchaîne 0017, 0018 et 0019 (voir aussi [`RECETTE-1.5.0.md`](RECETTE-1.5.0.md)).
Descente 0019 → 0018 **exacte**, et **refusée** dès qu'une image est rattachée (« jamais supprimée par un retour
arrière »). `biblyo db downgrade` est une commande d'essai, refusée en production : le retour d'une installation passe
par la restauration de la sauvegarde prise avant la migration ([`MISE-A-JOUR.md`](../MISE-A-JOUR.md)).

## 3. Vérifications

| Vérification | Résultat |
|---|---|
| Tests automatisés et contrôles du dépôt (`make check`) | Voir le journal joint `barrieres-1.6.0.txt` (commit de cette version) |
| Parcours dans un navigateur (ordinateur, tablette, téléphone, clair et sombre, accessibilité axe), en conteneur Linux, sur le commit de cette version | Chromium, WebKit et Firefox : voir `barrieres-1.6.0.txt` |
| Accessibilité des nouveaux écrans (axe : fiches, historique, catalogue filtré, contributeur, éditeur, série, écrans vides ; clair et sombre ; 390, 820, 1 440 px) | **120 écrans, aucune violation grave** ; une remarque mineure antérieure (`aria-allowed-role`, page d'une série) |
| Dépendances Python | Aucune ajoutée, retirée ni changée depuis 1.5.0 (seule la version du projet) |
| Contenu de l'image | Version 1.6.0 ; les **45 illustrations peintes** exactement, aucune autre image raster ; aucune base de données, documentation interne, planche de référence ni donnée de recette ; fichiers de licence à la racine de `/app` |
| Recette du paquet distribué (`compose.yaml` tel quel), image candidate | **Conforme** : installation vierge (503 avant migration, aucune base créée d'elle-même), migrations 0001 → 0019 à la main, parcours HTTP **33/33**, utilisateur 10001, lecture seule, aucune capacité, sauvegarde puis **restauration en place**, persistance (5/5), **restauration isolée**, journal sans erreur. La publication la refait sur l'image publiée (`recette.txt`) |
| Mise à jour **1.5.0 → 1.6.0**, puis retours vers 1.5.0, fonds fictif de 928 exemplaires, `linux/amd64` | **Conforme** (détail ci-dessous) |
| Mise à jour **1.4.0 → 1.6.0 directe** (0016 → 0019), puis retours vers 1.4.0, même fonds | **Conforme** (détail ci-dessous) |

### Mises à jour 1.5.0 → 1.6.0 et 1.4.0 → 1.6.0, puis retours

Pour chaque départ, l'image publiée (`1.5.0` `sha256:4f083ce2…`, ou `1.4.0` `sha256:d6dfc45b…`) est téléchargée sans
compte par son empreinte, puis :

1. **Départ** : parcours de recette (33/33), import de **929 notices** inventées, **928 exemplaires** codés `EX-` en une
   opération (928 codes distincts, séquence à 928), **26 séries**, **4 emplacements** ; un **constat initial validé**
   (trois anomalies, une **photo**), un constat en brouillon, deux **décisions d'entretien**, trois dates, un
   identifiant, **un prêt en cours**. Sauvegarde manuelle vérifiée ; copie de la base.
2. **Image 1.6.0, mêmes volumes** : **en maintenance** (`503`) **sans rien écrire** ; 1.6.0 **vérifie la sauvegarde de
   l'image de départ** ; `biblyo db upgrade` : sauvegarde `pre-migration` vérifiée, puis 0019 (ou 0017, 0018, 0019).
   **Chaque table d'avant est identique**, ligne par ligne, sur ses anciennes colonnes : **66 tables** depuis 1.5.0 ;
   **64 tables** depuis 1.4.0, où seuls s'ajoutent les quatre types d'anomalie de 1.5.0 (65 → 69). Constats,
   anomalies, photos, décisions, dates et identifiants relus identiques ; **médias identiques** ; exemplaires, codes,
   inventaires et séquence inchangés ; `biblyo db check` ; saine après redémarrage.
3. **Écrans, sans écriture** : 929 fiches de notices, 26 séries, 928 fiches d'exemplaires et **928 carnets d'état en
   3D**, 80 historiques complets, contributeurs et éditeurs ; **chacune des 928 cartes d'exemplaire dessine le
   code-barres de son code `EX-` exact** ; les 45 illustrations servies en `image/webp` ; **chacun des 928 codes**
   ouvre sa fiche au scanner (aussi en minuscules, entouré d'espaces, ou par l'inventaire). Base inchangée.
4. **Retour par les descentes** (commande d'essai, conteneur jetable) : base **identique** à celle de l'étape 1, médias
   identiques, ancienne version saine dessus ; des saisies faites sous 1.6.0 mais représentables avant (« État vérifié,
   inchangé », un prêt) sont **gardées** par une nouvelle descente et relues par l'ancienne version.
5. **Activité sous 1.6.0** : contrôle détaillé (trois anomalies, pages, gravités, suites, photo), retour du prêt de
   départ, nouveau prêt ; **un portrait rattaché** à une personne (dessin, avec sa provenance). La sauvegarde vérifiée
   **contient le portrait**. Codes inchangés ; journal sans erreur (hors les `503` de `/sante` en maintenance).
6. **Descente refusée** : « Descente refusée : 1 image(s) rattachée(s), jamais supprimée(s) par un retour arrière.
   Restaurez la sauvegarde prise avant la migration. » Base 0019 **intacte**, saine, aucun verrou laissé.
7. **Retour par restauration** : l'ancienne image, face à la base 0019, reste **en maintenance sans rien écrire** ;
   restauration de la sauvegarde `pre-migration` : saine, révision 0018 (ou 0016), **base identique à celle de
   l'étape 1** (les saisies faites sous 1.6.0 sont perdues, comme annoncé ; la base 0019 est mise de côté dans `data`) ;
   l'ancienne version rend le prêt de départ. De bout en bout : mêmes exemplaires, mêmes codes, mêmes inventaires, même
   séquence.

### Stabilité des parcours navigateur

- Deux défauts révélés par les barrières et la recette de la version candidate, **corrigés dans l'application** : un
  menu déroulant aux options longues faisait déborder de 3 px une page au téléphone sous WebKit (menu confiné à son
  dessin) ; illustrations WebP et polices WOFF2 servies en `application/octet-stream` dans l'image (types déclarés).
- **Instabilité ponctuelle, non résolue** : `tests/e2e/test_a11y.py::test_connected_screens[390-light]` a échoué **une
  fois** sous WebKit 18.4 (Linux) au cours d'une campagne complète, sur un commit dont il réussissait par ailleurs ;
  rejoué seul trois fois au même commit, puis dans une nouvelle campagne complète : réussi. Le détail de la règle axe
  en cause n'a pas été conservé, la cause n'est pas établie ; hypothèse la plus probable : une mesure prise pendant une
  transition sous charge, comme les instabilités relevées pour 1.5.0. **Des exécutions réussies ne prouvent pas son
  absence** : elle reste à surveiller, et le détail d'un prochain échec sera conservé.

## 4. Vulnérabilités restantes

Analyse de l'image publiée jointe à la version (`trivy.txt`) ; base de l'image et paquets Debian inchangés depuis
1.5.0 ([`RECETTE-1.5.0.md`](RECETTE-1.5.0.md) § 4).

## 5. Garanties

- `biblyo serve` ne migre jamais : avant `biblyo db upgrade`, l'image 1.6.0 reste en maintenance (`503`, aucune page,
  aucune écriture) ; la migration prend d'abord une sauvegarde vérifiée (`pre-migration`).
- Aucune donnée existante modifiée : exemplaires, codes-barres, numéros d'inventaire, séquences, notices, éditions,
  séries, emplacements, prêts, lecteurs, constats, anomalies, photos et décisions d'entretien.
- Les illustrations décorent : jamais une donnée, jamais l'histoire d'un livre, jamais le portrait d'une personne
  réelle.

## 6. Points d'attention

- **Le retour à 1.5.0 ou 1.4.0 passe par une restauration** : ces versions ne lisent pas une base en révision 0019
  (elles restent en maintenance, sans rien écrire). Image précédente **et** restauration de la sauvegarde
  `pre-migration` ; ce qui a été saisi sous 1.6.0 n'y est pas : garder d'abord une sauvegarde de la base 1.6.0
  ([`MISE-A-JOUR.md`](../MISE-A-JOUR.md)).
- Télécharger hors du NAS la sauvegarde prise avant la mise à jour **et** la sauvegarde `pre-migration`.
- **Limites connues** (notes de version) : badges peints en français seulement ; classifications sans badge peint
  dessinées en SVG ; décors masqués quand la place manque ; tableau des exemplaires dense au-delà de trois ; recherche
  Wikidata / Commons désactivée par défaut.
- Les captures ont été prises sur la version candidate : le pied de page de certaines indique 1.5.0.
