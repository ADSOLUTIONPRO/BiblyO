# Recette de biblyO 1.4.0

Version 1.4.0 : **carnet d'état physique** des livres (prévu en 1.3.0, qui n'est pas publiée séparément) et
**catalogage avancé**, avec les correctifs 1.2.1 (scanner) et 1.2.2 (`libzstd1`). Deux révisions de schéma, **0015** et
**0016**, appliquées ensemble par `biblyo db upgrade` depuis la révision 0014 (1.2.x). Les vérifications publiées
ci-dessous utilisent des **données inventées** ; la mise à jour a aussi été répétée, hors de toute production, sur une
copie isolée d'une sauvegarde réelle, dont aucune donnée ne figure ici.

## 1. Ce qu'apporte la version

- **Carnet d'état** : constats datés et immuables (initial, départ, retour, contrôle, réparation), livre illustré
  interactif, 65 anomalies en huit familles, photos, comparaison au retour, contrôle « proposé » ou « obligatoire »
  au comptoir. Captures : `captures-1.4.0/l9b-*`.
- **Catalogage avancé** : dates bibliographiques nuancées (précision, « vers / avant / après », source), identifiants
  selon le type de document (ISBN, ISSN, EAN, ISMN, ARK, PPN, références anciennes ; clés de contrôle vérifiées,
  jamais corrigées ; quatre états d'absence), complétude contextuelle, assistant de saisie en sept étapes, deux
  indicateurs par série, pictogrammes des exemplaires et de leur état. Captures : `captures-1.4.0/l10-*`.
- **Image** : mêmes correctifs Debian que 1.2.2, même image de base épinglée ; la date du compte `biblyo` dans
  `/etc/shadow` suit désormais la date du commit (`SOURCE_DATE_EPOCH`) : l'image se reconstruit à l'identique d'un
  jour à l'autre, et plus seulement le même jour.

## 2. Ce que la migration fait à une base existante

| Révision | Ajoute | Ne modifie pas |
|---|---|---|
| 0015 | Cinq tables du carnet (référentiel de 65 anomalies, constats, anomalies constatées, photos, conservations) ; huit droits attribués aux rôles existants ; quatre réglages (contrôle « proposé ») | Aucune table existante, aucune ligne existante ; aucun constat inventé pour le passé |
| 0016 | Quatre tables (dates bibliographiques, états d'identifiants, brouillons de l'assistant, décisions d'entretien) ; colonnes nouvelles, vides, sur les œuvres, éditions, identifiants et types de document ; quatre types (Magazine, Journal, Livre ancien, Partition) | Aucune valeur existante : la table des identifiants est reconstruite **à l'identique** (mêmes lignes, mêmes identifiants internes) ; dates **amorcées** depuis les anciens champs, qui restent |

`biblyo catalogue completude` recalcule ensuite les pourcentages de complétude selon les nouvelles règles ; jusque-là,
la fiche montre déjà le calcul en direct.

## 3. Vérifications

| Vérification | Résultat |
|---|---|
| Tests automatisés et contrôles du dépôt (`make check`) | **3 395 réussis** |
| Parcours dans un navigateur (ordinateur et téléphone, accessibilité axe), en conteneur Linux, sur le commit de cette version | Chromium, WebKit et Firefox : voir le journal joint `barrieres-1.4.0.txt` |
| Dépendances Python (`pip-audit`, verrou de la version) | **Aucune vulnérabilité connue** ; aucune dépendance changée depuis 1.2.2 |
| Construction `linux/amd64`, deux fois sans cache | **Identiques** : construction reproductible |
| Vulnérabilités de l'image (Trivy 0.67.2, base à jour) | **0 critique** ; les **13 mêmes CVE élevées que 1.2.2**, toutes sans correctif publié par Debian (§ 4) |
| Recette du paquet distribué (`compose.yaml` tel quel) | **Conforme** : installation vierge (503 avant migration, aucune base créée d'elle-même), migrations 0001 → 0016 à la main, parcours HTTP **33/33**, utilisateur 10001, lecture seule, aucune capacité, sauvegarde puis restauration en place, persistance après redémarrage (5/5), restauration isolée, journal sans erreur. La publication la refait sur l'image publiée (`recette.txt`) |
| Mise à jour 1.2.2 → 1.4.0 → retour à 1.2.2, fonds fictif de 928 exemplaires, `linux/amd64`, machine isolée | **Conforme** sur l'image construite (détail ci-dessous). La même recette est refaite **après la publication** sur l'image publiée, téléchargée sans compte par son empreinte : son journal est joint à la version (`recette-publiee-1.4.0.txt`) |

### Mise à jour 1.2.2 → 1.4.0, puis retour à 1.2.2

1. **Départ** : image publiée `ghcr.io/adsolutionpro/biblyo:1.2.2` téléchargée sans compte par son empreinte
   (`sha256:bce182dc…`), révision 0014, parcours de recette (33 contrôles sur 33), import de livres inventés **sans
   code-barres** jusqu'à 929 exemplaires, **un exemplaire supprimé** (son numéro d'inventaire est retiré), puis tous
   les codes en une opération au préfixe par défaut : **`EX-`**, 928 codes distincts, séquence à 928 ; un prêt en
   cours. Une sauvegarde manuelle vérifiée ; copie de la base.
2. **Image 1.4.0 à la place, mêmes volumes** : **non saine, en maintenance** (`503`,
   `{"status":"maintenance","schema":"behind","version":"1.4.0"}`) et **rien d'écrit**. `biblyo db upgrade` :
   sauvegarde `pre-migration` vérifiée, puis 0015 et 0016. Comparée à la copie de départ, **chaque table d'avant est
   identique** sur ses anciennes colonnes ; seuls changent : les types de document (7 → 11, les anciens identiques),
   les droits et réglages du carnet (lignes ajoutées, anciennes intactes), et des colonnes nouvelles sur quatre tables.
   `biblyo catalogue completude`, `biblyo db check`, redémarrage : saine.
3. **Écrans, sans écriture** : chaque fiche de notice (929), chaque page de série, chaque fiche d'exemplaire et chaque
   carnet d'état (928 chacune), soixante assistants ; **chacun des 928 codes** ouvre sa fiche au scanner, de même en
   minuscules, entouré d'espaces, ou par le numéro d'inventaire. Base inchangée par ces lectures.
4. **Activité sous 1.4.0** : assistant (saisie mise de côté, reprise, puis enregistrée), constat initial validé, retour
   du prêt fait sous 1.2.2 par son code, nouveau prêt au comptoir (contrôle d'état « proposé », non bloquant).
   Exemplaires, codes, inventaires et séquence inchangés ; sauvegarde vérifiée en révision 0016 ; journal sans
   erreur (hors les `503` de `/sante` pendant la maintenance).
5. **Retour à 1.2.2** : l'image 1.2.2 face à la base 0016 reste **en maintenance** (`"schema":"ahead"`) **sans rien
   écrire** ; restauration de la sauvegarde `pre-migration` ; saine, révision 0014 ; **base identique à celle de
   l'étape 1**, table par table (l'activité de l'étape 4 est perdue, comme annoncé) ; la base 0016 est mise de côté
   dans `data`, pas détruite ; 1.2.2 rend le prêt de départ. De bout en bout : mêmes exemplaires, mêmes codes, mêmes
   inventaires, même séquence.

## 4. Vulnérabilités restantes

Les mêmes qu'en 1.2.2 ([`RECETTE-1.2.2.md`](RECETTE-1.2.2.md) § 3, et [`RECETTE-1.2.0.md`](RECETTE-1.2.0.md) § 2 bis) :
aucune critique, 13 CVE élevées **sans correctif publié par Debian** à cette date (`libsqlite3-0` : 3 ; `util-linux`
et dérivés : 4 ; `libacl1`, `ncurses`, `libsystemd0`, `perl-base` : 4 ; OpenSSL, QUIC : 2). Aucune n'est atteignable
par biblyO : fonctions SQLite non employées, outils jamais appelés dans un conteneur sans privilège, en lecture seule
et sans capacité, QUIC jamais utilisé. Le rapport complet de cette image est joint à la version (`trivy.txt`).

## 5. Garanties

- `biblyo serve` ne migre jamais : avant `biblyo db upgrade`, l'image 1.4.0 reste en maintenance (`503`, aucune page,
  aucune écriture) ; la migration prend d'abord une sauvegarde vérifiée (`pre-migration`).
- Aucune donnée existante modifiée : codes-barres, numéros d'inventaire, séquences, prêts, lecteurs, séries,
  éditions, couvertures.
- Le comptoir fonctionne comme avant tant que le contrôle d'état n'est pas réglé « obligatoire ».

## 6. Points d'attention

- **Le retour à 1.2.x passe par une restauration** : 1.2.x ne lit pas une base en révision 0016 (elle reste en
  maintenance, sans rien écrire). Image 1.2.2 **et** restauration de la sauvegarde `pre-migration` ; ce qui a été
  saisi sous 1.4.0 est alors perdu ([`MISE-A-JOUR.md`](../MISE-A-JOUR.md)).
- Télécharger hors du NAS la sauvegarde prise avant la mise à jour **et** la sauvegarde `pre-migration`.
- Les captures ont été prises pendant le développement : le pied de page de certaines indique 1.3.0.
