# Mettre biblyO à jour

Une mise à jour ne se fait jamais toute seule : c'est une décision, en cinq étapes, réversible.

## 1. Lire les notes de version

Page *Releases* du dépôt et `CHANGELOG.md` : nouvelle version, **révisions de schéma** apportées (migrations), points
d'attention. Notez la version actuelle (biblyO → **Paramètres** → Informations techniques, ou le `compose.yaml` du
projet).

## 2. Sauvegarder

biblyO → **Paramètres** → **Créer une sauvegarde maintenant** (ou `biblyo backup create` dans le terminal). Vérifiez-la
(bouton **Vérifier**). Copiez-la hors du NAS si l'Hyper Backup du jour n'est pas encore passé.

## 3. Changer de version

1. Container Manager → **Projet** → `biblyo` → **Action** → **Arrêter**.
2. **Projet** → `biblyo` → onglet **YAML** (ou **Action** → **Modifier**) : remplacez seulement le numéro de version de
   la ligne `image:`, par exemple `ghcr.io/adsolutionpro/biblyo:1.5.0` → `ghcr.io/adsolutionpro/biblyo:1.6.0`.
   Le `compose.yaml` publié avec la nouvelle version peut aussi être collé tel quel s'il change davantage : ses notes le
   disent. **Enregistrer**.
3. **Action** → **Construire** : Container Manager télécharge la nouvelle image et recrée le conteneur, avec les mêmes
   dossiers `data` et `sauvegardes`.

## 4. Migrer, explicitement

Le conteneur démarre « non sain » tant que la base n'est pas migrée. Terminal du conteneur (`sh`) :

```sh
biblyo db upgrade
biblyo db status
```

`biblyo db upgrade` prend d'abord une sauvegarde vérifiée (`pre-migration`), applique les révisions, puis contrôle
intégrité et schéma. Sur un échec, la base n'est pas modifiée.

## 5. Vérifier

État **sain** dans Container Manager, journal sans erreur, connexion, quelques écrans (catalogue, prêts, paramètres).

## En cas d'échec : revenir à la version précédente

1. Remettez l'ancien numéro de version dans le YAML, **Construire**.
2. Si la migration avait été appliquée, restaurez l'archive `pre-migration` de l'étape 4
   ([`SAUVEGARDE-RESTAURATION.md`](SAUVEGARDE-RESTAURATION.md)), puis **Redémarrer**.

## À ne jamais faire

- `docker compose down -v`, `docker system prune`, `docker volume prune`, ou toute suppression globale : ce sont les
  données de biblyO, et celles des autres applications du NAS.
- Supprimer les dossiers `data` ou `sauvegardes`.
- Utiliser l'étiquette `latest` : chaque installation désigne une version précise.

## De la version 1.4.0 ou 1.5.0 à la version 1.6.0

Une révision de schéma : **0019** (portraits, logos et illustrations de série), appliquée par `biblyo db upgrade` depuis
1.5.0 (révision **0018**), ou **directement depuis 1.4.0** (révision **0016**) : 0017, 0018 et 0019 s'enchaînent alors
en une seule commande. Elle **crée une table** (`entity_images`) et n'écrit dans aucune ligne existante : exemplaires,
codes-barres, numéros d'inventaire, séquences, notices, séries, emplacements, prêts, lecteurs, constats, anomalies,
photos et décisions d'entretien restent identiques ; aucune image n'est créée par la révision. Depuis 1.4.0 s'ajoutent
les changements de 1.5.0 (section suivante).

**Le retour en arrière passe par une restauration** : 1.5.0 et 1.4.0 ne savent pas lire une base en révision 0019.

1. **Sauvegarder** (étape 2), **Vérifier** : « révision 0018 » (depuis 1.5.0) ou « révision 0016 » (depuis 1.4.0).
   **Télécharger l'archive hors du NAS** et noter son empreinte (`shasum -a 256 <archive>`). Noter le nombre de livres,
   d'exemplaires, de codes-barres et de prêts en cours (`biblyo codes etat` dans le terminal).
2. **Arrêter** le projet, puis **changer de version** (étape 3) : `ghcr.io/adsolutionpro/biblyo:1.6.0` (avec son
   empreinte, donnée dans les notes de version). Le conteneur redémarre **non sain** : c'est attendu, biblyO reste en
   maintenance (aucune page, aucune écriture) tant que la base n'est pas migrée.
3. **Migrer** (étape 4), dans le terminal du conteneur :

   ```sh
   biblyo db upgrade            # sauvegarde vérifiée « pre-migration », puis 0019 (ou 0017, 0018, 0019), puis contrôles
   biblyo db status             # Révision courante : 0019
   ```

   Télécharger aussi l'archive `pre-migration` hors du NAS : c'est **la** sauvegarde du retour arrière.
4. **Vérifier**, **avant de rouvrir biblyO à tous** : état **sain** ; mêmes nombres qu'au point 1 ; une fiche de livre
   (exemplaires, code-barres de chaque exemplaire, informations, classification, résumé), une série, « Tous les
   exemplaires », le carnet d'état d'un exemplaire déjà constaté, le scanner (un code-barres ouvre sa fiche) ; une
   nouvelle sauvegarde **Vérifiée** en révision 0019.

### Retour arrière vers 1.5.0 ou 1.4.0

**Juste après la migration, avant toute saisie** : rien n'est perdu.

1. **Arrêter** le projet. YAML : remettre l'image précédente (`ghcr.io/adsolutionpro/biblyo:1.5.0` ou `:1.4.0`, avec
   son empreinte), **Construire**. Le conteneur refuse la base 0019 : il reste non sain, en maintenance, **sans rien
   écrire**.
2. Terminal du conteneur : restaurer l'archive `pre-migration` du point 3 ([`SAUVEGARDE-RESTAURATION.md`](SAUVEGARDE-RESTAURATION.md)) ;
   la base 0019 n'est pas détruite, elle est mise de côté dans un dossier daté de `data`.
3. **Redémarrer** ; `biblyo db status` : révision 0018 (ou 0016) ; mêmes nombres qu'au point 1.

**Après des saisies sous 1.6.0** : la restauration les effacerait. Créer d'abord une sauvegarde de la base 0019,
la **Vérifier** et la télécharger hors du NAS ; relever ce qui a été saisi depuis la mise à jour ; seulement alors,
suivre les trois étapes ci-dessus.

La révision 0019 sait redescendre exactement, et **refuse** de le faire dès qu'une image (portrait, logo, illustration
de série) est rattachée : elle ne supprime jamais une image en silence. `biblyo db downgrade` est réservée aux essais ;
en production, elle refuse et renvoie à la restauration. Les deux voies (1.5.0 → 1.6.0 et 1.4.0 → 1.6.0, avec descente,
refus et retour par restauration) ont été éprouvées avant la publication : voir
[`rapports/RECETTE-1.6.0.md`](rapports/RECETTE-1.6.0.md).

## De la version 1.4.0 à la version 1.5.0

Deux révisions de schéma : **0017** (informations communes des séries) puis **0018** (carnet d'état en 3D),
appliquées ensemble par `biblyo db upgrade` depuis 1.4.0 (révision **0016**). Ce qui existe n'est pas modifié :
exemplaires, codes-barres, numéros d'inventaire, séquences, prêts, lecteurs, séries, éditions, dates
bibliographiques, constats, anomalies, photos et décisions d'entretien. Des colonnes et des tables nouvelles sont
ajoutées, vides, et quatre types d'anomalie rejoignent le référentiel du carnet. Aucun tome n'hérite d'office du
public de sa série : l'harmonisation se propose ensuite, avec un aperçu.

**Le retour à 1.4.0 passe par une restauration** : 1.4.0 ne sait pas lire une base en révision 0018. D'où les
précautions ci-dessous.

1. **Sauvegarder** (étape 2), **Vérifier** : « révision 0016 ». **Télécharger l'archive hors du NAS** (File Station),
   et noter son empreinte (`shasum -a 256 <archive>`). Noter le nombre de livres, d'exemplaires, de codes-barres et
   de prêts en cours (Statistiques, ou `biblyo codes etat` dans le terminal).
2. **Arrêter** le projet, puis **changer de version** (étape 3) : `ghcr.io/adsolutionpro/biblyo:1.5.0` (avec son
   empreinte, donnée dans les notes de version). Le conteneur redémarre **non sain** : c'est attendu, biblyO reste en
   maintenance (aucune page, aucune écriture) tant que la base n'est pas migrée.
3. **Migrer** (étape 4), dans le terminal du conteneur :

   ```sh
   biblyo db upgrade            # sauvegarde vérifiée « pre-migration », puis 0017 et 0018, puis contrôles
   biblyo db status             # Révision courante : 0018
   ```

   Télécharger aussi l'archive `pre-migration` hors du NAS : c'est **la** sauvegarde du retour arrière.
4. **Vérifier** (étape 5), **avant de rouvrir biblyO à tous** : état **sain** ; mêmes nombres qu'au point 1 ; une
   fiche, une série, « Tous les exemplaires », la page d'état d'un exemplaire déjà constaté (ses constats, anomalies et
   photos d'avant, sur le livre en 3D), le scanner (un code-barres ouvre sa fiche) ; une nouvelle sauvegarde
   **Vérifiée** en révision 0018.
5. Rien ne change pour les prêts : le carnet d'état garde son réglage (**Paramètres** → **Carnet d'état**).

### Retour arrière vers 1.4.0

**Juste après la migration, avant toute saisie** (une vérification du point 4 échoue) : rien n'est perdu.

1. **Arrêter** le projet. YAML : remettre `ghcr.io/adsolutionpro/biblyo:1.4.0` (avec son empreinte), **Construire**.
   Le conteneur 1.4.0 refuse la base 0018 : il reste non sain, en maintenance, **sans rien écrire**.
2. Terminal du conteneur : restaurer l'archive `pre-migration` du point 3 (révision 0016)
   ([`SAUVEGARDE-RESTAURATION.md`](SAUVEGARDE-RESTAURATION.md)) ; la base 0018 n'est pas détruite, elle est mise de
   côté dans un dossier daté de `data`.
3. **Redémarrer** ; `biblyo db status` : révision 0016 ; mêmes nombres qu'au point 1.

**Après des saisies sous 1.5.0** (prêts, retours, constats, photos, notices ou séries modifiées) : la restauration les
effacerait. Ne jamais la lancer sans l'avoir décidé en connaissance de cause :

1. Créer d'abord une sauvegarde de la base 1.5.0 (révision 0018), la **Vérifier** et la télécharger hors du NAS : elle
   garde tout ce qui a été saisi depuis la mise à jour.
2. Relever ce qui a été saisi depuis la mise à jour, pour pouvoir le ressaisir.
3. Seulement alors, suivre les trois étapes ci-dessus.

Les révisions 0018 et 0017 savent redescendre exactement, et **refusent** de le faire, avec le décompte, dès qu'une
information propre à 1.5.0 a été saisie (suite à donner, nouveau type d'anomalie, public, présentation ou catégorie
d'une série, public ou étiquette hérités) ; seules les listes de travail en cours (« Enregistrer et suivant ») sont
abandonnées. La commande `biblyo db downgrade` est réservée aux essais : en production, elle refuse et renvoie à la
restauration. Cette suite (1.4.0 publiée → 1.5.0 → migration → descente vers 0016 → retour à 1.4.0, puis retour par
restauration) a été éprouvée avant la publication, puis sur l'image publiée : voir
[`rapports/RECETTE-1.5.0.md`](rapports/RECETTE-1.5.0.md).

## De la version 1.2.x à la version 1.4.0

Deux révisions de schéma : **0015** (carnet d'état physique) puis **0016** (catalogage avancé), appliquées ensemble
par `biblyo db upgrade`, depuis 1.2.0, 1.2.1 ou 1.2.2 (révision **0014**). 1.3.0 n'est pas publiée : son contenu fait
partie de 1.4.0. Ce qui existe n'est pas modifié : exemplaires, codes-barres, numéros d'inventaire, séquences, prêts,
lecteurs, séries, éditions, couvertures. Des tables et des colonnes nouvelles sont ajoutées, vides, et les dates
bibliographiques sont amorcées depuis les anciens champs « Année », « Date précise » et « Date d'acquisition ».

**Le retour à 1.2.x passe par une restauration** : 1.2.x ne sait pas lire une base en révision 0016. Tout ce qui a
été saisi sous 1.4.0 serait alors perdu. D'où les précautions ci-dessous.

1. **Sauvegarder** (étape 2), **Vérifier** : « révision 0014 ». **Télécharger l'archive hors du NAS** (File Station),
   et noter son empreinte (`shasum -a 256 <archive>`). Noter le nombre de livres, d'exemplaires, de codes-barres et
   de prêts en cours (Statistiques, ou `biblyo codes etat` dans le terminal).
2. **Arrêter** le projet, puis **changer de version** (étape 3) : `ghcr.io/adsolutionpro/biblyo:1.4.0` (avec son
   empreinte, donnée dans les notes de version). Le conteneur redémarre **non sain** : c'est attendu, biblyO reste en
   maintenance (aucune page, aucune écriture) tant que la base n'est pas migrée.
3. **Migrer** (étape 4), dans le terminal du conteneur :

   ```sh
   biblyo db upgrade            # sauvegarde vérifiée « pre-migration », puis 0015 et 0016, puis contrôles
   biblyo db status             # Révision courante : 0016
   biblyo catalogue completude  # recalcule les pourcentages de complétude selon les nouvelles règles
   ```

   Télécharger aussi l'archive `pre-migration` hors du NAS : c'est **la** sauvegarde du retour arrière.
4. **Vérifier** (étape 5) : état **sain** ; mêmes nombres qu'au point 1 ; une fiche, une série, la page d'état d'un
   exemplaire, le scanner (un code-barres ouvre sa fiche) ; une nouvelle sauvegarde **Vérifiée** en révision 0016.
5. Le carnet d'état est « proposé » au comptoir : rien ne change pour les prêts tant qu'il n'est pas réglé
   « obligatoire » (**Paramètres** → **Carnet d'état**).

### Retour arrière vers 1.2.2

À décider seulement en cas de régression majeure, en sachant que les saisies faites sous 1.4.0 seront perdues (prêts,
retours, constats, dates, notices modifiées) : les noter avant, pour les ressaisir.

1. **Arrêter** le projet. YAML : remettre `ghcr.io/adsolutionpro/biblyo:1.2.2` (avec son empreinte), **Construire**.
   Le conteneur 1.2.2 refuse la base 0016 : il reste non sain, en maintenance, **sans rien écrire**.
2. Terminal du conteneur : restaurer l'archive `pre-migration` du point 3 (révision 0014)
   ([`SAUVEGARDE-RESTAURATION.md`](SAUVEGARDE-RESTAURATION.md)) ; la base 0016 n'est pas détruite, elle est mise de
   côté dans un dossier daté de `data`.
3. **Redémarrer** ; `biblyo db status` : révision 0014 ; mêmes nombres qu'au point 1.

## De la version 1.2.0 ou 1.2.1 à la version 1.2.2

Correctif de sécurité de l'image, **sans migration** : la base reste en révision **0014**, rien n'y est écrit par la
mise à jour. Depuis 1.2.0, on passe directement à 1.2.2 (elle contient le correctif du scanner de 1.2.1).

1. **Sauvegarder** (étape 2) et vérifier la sauvegarde : « révision 0014 ». Noter le nombre de livres, de codes-barres
   et de prêts en cours.
2. **Changer de version** (étape 3) : `ghcr.io/adsolutionpro/biblyo:1.2.0` (ou `1.2.1`) →
   `ghcr.io/adsolutionpro/biblyo:1.2.2`.
3. **Pas d'étape 4** : le conteneur 1.2.2 démarre **sain** directement ; `biblyo db status` affiche « Révision
   courante : 0014 ». Ne pas lancer `biblyo db upgrade` (il n'aurait rien à faire).
4. **Vérifier** : état sain ; mêmes chiffres qu'avant ; **Scanner** → taper le code d'un livre puis Entrée : la fiche
   s'ouvre avec ses actions ; un prêt et un retour au comptoir.

### Retour à la version précédente

YAML : remettre l'ancienne ligne `image:` (1.2.0 ou 1.2.1), **Construire**. Même révision 0014 : **aucune
restauration**, les codes-barres et les prêts faits sous 1.2.2 restent. Cette suite (1.2.0 publiée → 1.2.2 → prêts et
retours → retour à 1.2.0) a été éprouvée avant la publication, puis sur l'image publiée : voir
[`rapports/RECETTE-1.2.2.md`](rapports/RECETTE-1.2.2.md).

## De la version 1.2.0 à la version 1.2.1

Correctif du scanner, **sans migration** : la base reste en révision **0014**, rien n'y est écrit par la mise à jour.

1. **Sauvegarder** (étape 2) et vérifier la sauvegarde : « révision 0014 ». Noter le nombre de livres, de codes-barres
   et de prêts en cours.
2. **Changer de version** (étape 3) : `ghcr.io/adsolutionpro/biblyo:1.2.0` → `ghcr.io/adsolutionpro/biblyo:1.2.1`.
3. **Pas d'étape 4** : le conteneur 1.2.1 démarre **sain** directement ; `biblyo db status` affiche « Révision
   courante : 0014 ». Ne pas lancer `biblyo db upgrade` (il n'aurait rien à faire).
4. **Vérifier** : état sain ; mêmes chiffres qu'avant ; **Scanner** → taper le code d'un livre puis Entrée : la fiche
   s'ouvre avec ses actions ; **Configurer ma douchette** : refaire l'essai de la douchette
   ([`DOUCHETTE-ET-ETIQUETTES.md`](DOUCHETTE-ET-ETIQUETTES.md), étape 2).

### Retour à la version 1.2.0

YAML : remettre `ghcr.io/adsolutionpro/biblyo:1.2.0`, **Construire**. Même révision 0014 : **aucune restauration**,
les codes-barres et les prêts faits sous 1.2.1 restent. Cette suite (1.2.0 publiée → 1.2.1 → redémarrage → retour à
1.2.0) a été éprouvée avant la publication : voir [`rapports/RECETTE-1.2.1.md`](rapports/RECETTE-1.2.1.md).

## De la version 1.1.0 à la version 1.2.0

Ce qui change pour la base : la révision **0014** ajoute deux tables (lots d'impression d'étiquettes) et un rôle
d'appoint « Impression des étiquettes », attribué à personne ; aucune table existante n'est modifiée, aucune donnée
n'est réécrite, aucun code-barres n'est attribué par la migration.

1. **Sauvegarder** (étape 2) et vérifier la sauvegarde : « révision 0013 ». Noter le nombre de livres et de prêts en
   cours.
2. **Changer de version** (étape 3) : `ghcr.io/adsolutionpro/biblyo:1.1.0` → `ghcr.io/adsolutionpro/biblyo:1.2.0`.
   Le conteneur 1.2.0 démarre « non sain » : il ne migre jamais la base de lui-même.
3. **Migrer** (étape 4) : `biblyo db upgrade` crée d'abord une sauvegarde **pré-migration** vérifiée (à noter), puis
   applique 0014 ; `biblyo db status` affiche « Révision courante : 0014 ».
4. **Vérifier** : état sain ; même nombre de livres et de prêts ; une fiche garde son numéro d'inventaire, sa cote et
   son ISBN ; bouton **Scanner** en haut ; **Catalogue** → **Codes-barres et étiquettes** s'ouvre.
5. **Avant toute génération de codes-barres** : `biblyo codes etat` dit combien de codes existent et avec quel préfixe.
   Pour un autre préfixe que `EX-` (par exemple `CSN`, sans tiret) : `biblyo codes prefixe CSN` (simulation), puis
   `biblyo codes prefixe CSN --appliquer`. Les codes déjà attribués ne changent jamais ; la numérotation continue.
6. **Douchette et étiquettes** : [`DOUCHETTE-ET-ETIQUETTES.md`](DOUCHETTE-ET-ETIQUETTES.md).

### Retour à la version 1.1.0

1. YAML : remettre `ghcr.io/adsolutionpro/biblyo:1.1.0`, **Construire**. Le conteneur 1.1.0 refuse la base 0014
   (« non sain ») sans rien y écrire : c'est attendu.
2. Terminal du conteneur :

   ```sh
   biblyo backup restore <archive pré-migration> --confirmer <archive pré-migration>
   ```

3. **Redémarrer** le conteneur ; vérifier : sain, `biblyo db status` en révision 0013, mêmes chiffres qu'avant.

Une restauration efface les codes-barres attribués depuis la mise à jour : ne pas revenir en arrière après avoir collé
des étiquettes sans le savoir. Cette suite complète (1.1.0 publiée → 1.2.0 → migration → redémarrage → retour arrière)
a été éprouvée avant la publication : voir [`rapports/RECETTE-1.2.0.md`](rapports/RECETTE-1.2.0.md).

## De la version 1.0.0 à la version 1.1.0

Ce qui change pour la base : la révision **0013** ajoute deux tables (recherche de toute la bibliothèque) ; aucune
table existante n'est modifiée, aucune donnée n'est réécrite.

1. **Sauvegarder** (étape 2) et vérifier la sauvegarde : « révision 0012 ». Noter le nombre de livres et de prêts en
   cours.
2. **Changer de version** (étape 3) : `ghcr.io/adsolutionpro/biblyo:1.0.0` → `ghcr.io/adsolutionpro/biblyo:1.1.0`.
   Le conteneur 1.1.0 démarre « non sain » : il ne migre jamais la base de lui-même.
3. **Migrer** (étape 4) : `biblyo db upgrade` crée d'abord une sauvegarde **pré-migration** vérifiée (nom en
   `…-pre-migration.tar.gz`, à noter), puis applique 0013 ; `biblyo db status` affiche « Révision courante : 0013 ».
4. **Vérifier** : état sain ; même nombre de livres et de prêts ; une fiche garde son numéro d'inventaire, sa cote et
   son emplacement ; « Enrichir » ouvre la page « Enrichir un livre » ; **Paramètres** affiche ses sept rubriques.
5. Lancer « Enrichir la bibliothèque » d'abord sur un petit choix de livres (par exemple « Les éditions sans
   couverture ») : pour toute la bibliothèque, la recherche prend quelques heures, au rythme permis par les sources.

### Retour à la version 1.0.0

1. YAML : remettre `ghcr.io/adsolutionpro/biblyo:1.0.0`, **Construire**. Le conteneur 1.0.0 refuse la base 0013
   (« non sain ») sans rien y écrire : c'est attendu.
2. Terminal du conteneur :

   ```sh
   biblyo backup restore <archive pré-migration> --confirmer <archive pré-migration>
   ```

3. **Redémarrer** le conteneur ; vérifier : sain, `biblyo db status` en révision 0012, même nombre de livres et de
   prêts qu'avant la mise à jour. L'état remplacé est gardé dans `data/avant-restauration-<date>/`.

Cette suite complète (1.0.0 publiée → 1.1.0 → migration → redémarrage → retour arrière) a été éprouvée avant la
publication : voir [`rapports/RECETTE-1.1.0.md`](rapports/RECETTE-1.1.0.md).
