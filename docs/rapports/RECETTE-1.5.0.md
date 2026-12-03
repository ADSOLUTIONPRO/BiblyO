# Recette de biblyO 1.5.0

Version 1.5.0 : **catalogue avancé et exemplaires**, **informations communes des séries**, **modifications
groupées**, **navigation de tome en tome** et **fiche compacte**, **carnet d'état en 3D**. Deux révisions de schéma,
**0017** et **0018**, appliquées ensemble par `biblyo db upgrade` depuis la révision 0016 (1.4.0). Les vérifications
publiées ci-dessous utilisent des **données inventées** ; la mise à jour a aussi été répétée, hors de toute production,
sur une copie isolée d'une sauvegarde réelle, dont aucune donnée ne figure ici.

## 1. Ce qu'apporte la version

- **Catalogue et exemplaires** : page « Tous les exemplaires » (une ligne par livre physique), filtres avancés
  partagés avec le catalogue (ET entre familles, OU dans une famille), complétude du carnet d'état de chaque
  exemplaire, couvertures sur les séries et sur les dos des étagères, cartes de notices qui disent ce qui reste à
  faire. Captures : `captures-1.5.0/l11-*`.
- **Séries et saisie** : public, présentation et catégories d'une série, hérités par ses tomes (aperçu obligatoire,
  exceptions jamais écrasées) ; modifications groupées avec aperçu ; navigation de tome en tome ; fiche compacte et
  « Enregistrer et suivant ». Captures : `captures-1.5.0/l11n-*`.
- **Carnet d'état en 3D** : le livre qu'on fait pivoter (souris, doigt, clavier), plusieurs parties à la fois,
  déclaration en quatre étapes avec **une carte par anomalie** (parties, pages, gravité, suite à donner, note, photo),
  **un seul éditeur** à la page du constat et dans les fenêtres du comptoir et des retours (contrôle rapide « État
  vérifié, inchangé » ou contrôle détaillé), gestes tactiles ; les vues 2D et la liste restent. Captures :
  `captures-1.5.0/l11o-*`.
- **Image** : Dockerfile inchangé depuis 1.4.0 (même image de base épinglée, mêmes correctifs Debian, compte `biblyo`
  daté par `SOURCE_DATE_EPOCH`) ; aucune dépendance Python changée.

## 2. Ce que la migration fait à une base existante

| Révision | Ajoute | Ne modifie pas |
|---|---|---|
| 0017 | Public et présentation d'une série (colonnes vides) ; marques « hérité » sur le public et les étiquettes des notices (à 0) ; catégories de série et listes de travail (tables vides) | Aucune ligne existante : aucun tome n'hérite d'office, chaque notice garde son public et ses étiquettes |
| 0018 | Suite à donner d'une anomalie (colonne vide) ; quatre types d'anomalie (« Dos absent », « Page arrachée », « Reliure arrachée », « Couverture abîmée ») | Aucune anomalie existante ne reçoit de suite ; aucun libellé ni aucune version du référentiel ne change ; constats validés intacts |

Descentes : 0018 → 0017 → 0016 **exactes**, et **refusées**, avec le décompte, dès qu'une information propre à 1.5.0
existe. `biblyo db downgrade` est une commande d'essai, refusée en production : le retour d'une installation passe par la
restauration de la sauvegarde prise avant la migration ([`MISE-A-JOUR.md`](../MISE-A-JOUR.md)).

## 3. Vérifications

| Vérification | Résultat |
|---|---|
| Tests automatisés et contrôles du dépôt (`make check`) | **3 593 réussis** |
| Parcours dans un navigateur (ordinateur et téléphone, accessibilité axe), en conteneur Linux, sur le commit de cette version | Chromium, WebKit et Firefox : voir le journal joint `barrieres-1.5.0.txt` |
| Dépendances Python (`pip-audit`, verrou de la version) | **Aucune vulnérabilité connue** ; aucune dépendance changée depuis 1.4.0 |
| Construction `linux/amd64`, deux fois sans cache | **Identiques** : construction reproductible |
| Vulnérabilités de l'image (Trivy 0.67.2, base du jour, comparée à l'image publiée 1.4.0) | **0 critique** ; les **13 mêmes CVE élevées que 1.4.0**, toutes sans correctif publié par Debian ; aucune nouvelle (§ 4) |
| Recette du paquet distribué (`compose.yaml` tel quel) | **Conforme** : installation vierge (503 avant migration, aucune base créée d'elle-même), migrations 0001 → 0018 à la main, parcours HTTP **33/33**, utilisateur 10001, lecture seule, aucune capacité, sauvegarde puis restauration en place, persistance après redémarrage (5/5), restauration isolée, journal sans erreur. La publication la refait sur l'image publiée (`recette.txt`) |
| Mise à jour 1.4.0 → 1.5.0, puis retours vers 1.4.0, fonds fictif de 928 exemplaires, `linux/amd64`, machine isolée | **Conforme** sur l'image construite (détail ci-dessous). La même recette est refaite **après la publication** sur l'image publiée, téléchargée sans compte par son empreinte : son journal est joint à la version (`recette-publiee-1.5.0.txt`) |
| Même mise à jour, répétée hors de toute production sur une copie isolée d'une sauvegarde réelle (réseau coupé, disques en mémoire ; aucune donnée publiée) | **Conforme** : tables d'avant identiques, médias identiques, chaque fiche, chaque carnet et chaque code au scanner sans erreur ; descente exacte ; retour par restauration identique à l'état d'avant |

### Mise à jour 1.4.0 → 1.5.0, puis retours vers 1.4.0

1. **Départ** : image publiée `ghcr.io/adsolutionpro/biblyo:1.4.0` téléchargée sans compte par son empreinte
   (`sha256:d6dfc45b…`), révision 0016, parcours de recette (33 contrôles sur 33), import de livres inventés **sans
   code-barres** jusqu'à 929 exemplaires, **un exemplaire supprimé**, puis tous les codes en une opération au préfixe
   par défaut : **`EX-`**, 928 codes distincts, séquence à 928. Puis ce qu'une 1.4.0 en service accumule : un
   **constat initial validé** (trois anomalies sur trois parties, page 12, gravités légère, modérée et importante) avec
   **une photo**, deux **décisions d'entretien** (réparation possible, à nettoyer), un **constat en brouillon**, trois
   **dates bibliographiques** (première publication, publication au jour près, acquisition au mois), un
   **identifiant**, **un prêt en cours**. Sauvegarde manuelle vérifiée ; copie de la base.
2. **Image 1.5.0 à la place, mêmes volumes** : **non saine, en maintenance** (`503`,
   `{"status":"maintenance","schema":"behind","version":"1.5.0"}`) et **rien d'écrit**. `biblyo db upgrade` :
   sauvegarde `pre-migration` vérifiée (révision 0016), puis 0017 et 0018. Comparée à la copie de départ, **chaque
   table d'avant est identique** sur ses anciennes colonnes ; seuls changent : le référentiel du carnet (quatre types
   ajoutés, 65 → 69, les anciens identiques), quatre tables élargies d'une colonne vide (anomalies, séries, étiquettes,
   notices), deux tables nouvelles, vides. Aucune suite remplie, aucun public hérité. Constats, anomalies, photos,
   décisions, dates et identifiants relus identiques ; médias identiques (couvertures et photo). `biblyo db check`,
   redémarrage : saine.
3. **Écrans, sans écriture** : chaque fiche de notice (929), chaque page de série, chaque fiche d'exemplaire et chaque
   carnet d'état en 3D (928 chacune), les constats, « Tous les exemplaires », soixante assistants ; le carnet de
   l'exemplaire constaté sous 1.4.0 s'ouvre sur le livre en 3D avec « État vérifié, inchangé » ; **chacun des 928
   codes** ouvre sa fiche au scanner, de même en minuscules, entouré d'espaces, ou par le numéro d'inventaire. Base
   inchangée par ces lectures.
4. **Retour vers 0016 par les descentes** (commande d'essai `biblyo db downgrade 0016`, dans un conteneur jetable sur
   les mêmes volumes ; elle est refusée en production) : base **identique** à celle de l'étape 1, médias identiques ;
   1.4.0 saine dessus (`"schema":"ok"`). Puis remontée, et des saisies faites **sous 1.5.0 mais représentables en
   1.4.0** (« État vérifié, inchangé » validé, un prêt) ; nouvelle descente : ces saisies sont **gardées**, tout le
   reste est identique, et 1.4.0 les relit (carnet, prêts, retours). Remontée.
5. **Activité propre à 1.5.0** : contrôle détaillé validé, en un seul envoi : « Dos absent » (important, réparable),
   « Déchirure » page 12 (légère, note « En marge », photo), « Page manquante » page 47 (importante, à surveiller) :
   chacune garde sa gravité, ses pages et sa suite ; décision d'entretien « réparation possible » à la validation ;
   retour du prêt fait sous 1.4.0, nouveau prêt. Codes inchangés ; sauvegarde vérifiée en révision 0018 ; journal sans
   erreur (hors les `503` de `/sante` pendant la maintenance).
6. **Descente refusée** : « Descente refusée : 2 anomalie(s) avec une suite à donner, 1 anomalie(s) d'un type ajouté
   par la révision 0018. Restaurez la sauvegarde prise avant la migration. » La base 0018 reste **intacte**, saine.
7. **Retour à 1.4.0 par restauration** : l'image 1.4.0 face à la base 0018 reste **en maintenance**
   (`"schema":"ahead"`) **sans rien écrire** ; restauration de la sauvegarde `pre-migration` ; saine, révision 0016 ;
   **base identique à celle de l'étape 1**, table par table (les saisies faites sous 1.5.0 sont perdues, comme
   annoncé ; la base 0018 est mise de côté dans `data`, pas détruite) ; 1.4.0 rend le prêt de départ. De bout en bout :
   mêmes exemplaires, mêmes codes, mêmes inventaires, même séquence.

### Stabilité des parcours navigateur

Au premier passage des barrières, trois parcours anciens ont échoué une fois (WebKit : 247/248 ; Firefox : 246/248),
sans lien avec 1.5.0. Diagnostiqués un à un, puis corrigés **dans l'outillage de test seulement** (aucune ligne de
l'application modifiée) :

- **Firefox, polices** : « downloadable font: download failed … status=2152398850 » est l'abandon d'une police encore
  en téléchargement par la navigation suivante (reproduit en retenant une police puis en changeant de page ; la page
  suivante charge ses polices ; les fichiers servis sont identiques au dépôt). Le contrôle de la console admet ce seul
  message, comme il admettait déjà les requêtes annulées ; toute autre erreur reste relevée.
- **WebKit, contraste** : axe mesurait un titre pendant le fondu d'ouverture d'une fenêtre (2,96:1 à mi-fondu). Fondu
  terminé : 16,59:1 en thème clair, 14,27:1 en thème sombre (AA : 4,5:1). Les animations encore en cours sont menées à
  leur fin avant axe ; les règles d'axe sont inchangées.
- **Douchette lente** : 70 ms demandés entre deux touches arrivaient à 75-80 ms, au bord du seuil du réglage lent
  (80 ms en moyenne), d'où des lectures refusées sous charge (rien n'est envoyé dans ce cas). Sur 60 essais mesurés
  sur les trois moteurs, dont 20 sous charge, chaque code envoyé était complet. Cadence simulée à 55 ms (60-70 ms
  reçus) ; le test vérifie en plus le code envoyé. Scanner et seuils inchangés.

## 4. Vulnérabilités restantes

Les mêmes qu'en 1.4.0 ([`RECETTE-1.4.0.md`](RECETTE-1.4.0.md) § 4, et [`RECETTE-1.2.0.md`](RECETTE-1.2.0.md) § 2 bis) :
aucune critique, 13 CVE élevées **sans correctif publié par Debian** à cette date (`libsqlite3-0` : 3 ; `util-linux`
et dérivés : 4 ; `libacl1`, `ncurses`, `libsystemd0`, `perl-base` : 4 ; OpenSSL, QUIC : 2). Aucune n'est atteignable
par biblyO : fonctions SQLite non employées, outils jamais appelés dans un conteneur sans privilège, en lecture seule
et sans capacité, QUIC jamais utilisé. Le rapport complet de cette image est joint à la version (`trivy.txt`).

## 5. Garanties

- `biblyo serve` ne migre jamais : avant `biblyo db upgrade`, l'image 1.5.0 reste en maintenance (`503`, aucune page,
  aucune écriture) ; la migration prend d'abord une sauvegarde vérifiée (`pre-migration`).
- Aucune donnée existante modifiée : exemplaires, codes-barres, numéros d'inventaire, séquences, prêts, lecteurs,
  séries, éditions, dates, identifiants, constats, anomalies, photos et décisions d'entretien.
- Le comptoir fonctionne comme avant tant que le contrôle d'état n'est pas réglé « obligatoire ».

## 6. Points d'attention

- **Le retour à 1.4.0 passe par une restauration** : 1.4.0 ne lit pas une base en révision 0018 (elle reste en
  maintenance, sans rien écrire). Image 1.4.0 **et** restauration de la sauvegarde `pre-migration` ; ce qui a été
  saisi sous 1.5.0 n'y est pas : garder d'abord une sauvegarde de la base 1.5.0 ([`MISE-A-JOUR.md`](../MISE-A-JOUR.md)).
- Télécharger hors du NAS la sauvegarde prise avant la mise à jour **et** la sauvegarde `pre-migration`.
- **Limites connues**, acceptées pour cette version : un même type d'anomalie une fois par envoi ; la photo d'une
  anomalie de plusieurs parties rattachée à la première ; au doigt, recentrage par deux tapes sur le fond seulement.
- Les captures ont été prises pendant le développement : le pied de page de certaines indique 1.4.0.
