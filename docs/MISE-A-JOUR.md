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
   la ligne `image:`, par exemple `ghcr.io/adsolutionpro/biblyo:1.1.0` → `ghcr.io/adsolutionpro/biblyo:1.2.0`.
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
