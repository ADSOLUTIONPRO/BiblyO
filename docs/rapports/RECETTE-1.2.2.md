# Recette de biblyO 1.2.2

Version 1.2.2 : correctif de sécurité de l'image, **sans migration** (révision 0014 inchangée). Mêmes fonctions que
1.2.1, dont le correctif du scanner ([`RECETTE-1.2.1.md`](RECETTE-1.2.1.md)). Toutes les vérifications ci-dessous
utilisent des **données inventées**.

## 1. Le correctif

| Paquet | Dans 1.2.0 et 1.2.1 | Dans 1.2.2 | Vulnérabilité |
|---|---|---|---|
| `libzstd1` | `1.5.7+dfsg-1` | `1.5.7+dfsg-1+deb13u1` (Debian 13) | CVE-2026-124851, élevée (divulgation de mémoire par un tampon non initialisé, à la décompression) : **corrigée** |

`libzstd1` n'est pas qu'un outil d'apt : la bibliothèque OpenSSL de l'image (`libssl3t64`) en dépend, pour la
décompression des certificats TLS. Les appels HTTPS sortants de biblyO (enrichissement auprès des sources
bibliographiques) pouvaient donc y passer.

Méthode, la même que pour `zlib1g` en 1.2.0 : version exacte dans le `Dockerfile`, `--only-upgrade` (mise à jour d'un
paquet déjà présent, jamais d'ajout), version contrôlée pendant la construction, index, caches et journaux d'apt
retirés dans la même instruction. L'image de base reste épinglée par la même empreinte (`sha256:5e2bdb1b…`). Une
règle des contrôles refuse tout paquet sans version exacte.

## 2. Vérifications

| Vérification | Résultat |
|---|---|
| Paquets Debian de l'image, comparés à ceux de 1.2.1 | **Un seul diffère** : `libzstd1` `1.5.7+dfsg-1` → `1.5.7+dfsg-1+deb13u1` ; `zlib1g` toujours `1:1.3.dfsg+really1.3.1-1+deb13u1` ; aucun index ni journal d'apt dans l'image ; utilisateur 10001 |
| Construction `linux/amd64`, deux fois, la seconde sans cache | **Identiques** : construction reproductible |
| Vulnérabilités (Trivy 0.67.2, base à jour) | **0 critique, 0 élevée corrigeable** ; CVE-2026-124851 absente ; détail au § 3 |
| Tests automatisés et contrôles du dépôt | **3 266 réussis** |
| Parcours dans un navigateur (ordinateur et téléphone, douchette simulée, accessibilité) | **211 sur 211** sous Chromium, WebKit et Firefox, en conteneur Linux |
| Mise à jour 1.2.0 → 1.2.2 → retour à 1.2.0, sur un fonds fictif de **929 exemplaires**, en `linux/amd64`, sur une machine isolée | **Conforme** sur l'image construite (détail ci-dessous). La même recette est refaite **après la publication** sur l'image publiée, téléchargée sans compte par son empreinte : son journal est joint à la version (`recette-publiee-1.2.2.txt`) |

### Mise à jour 1.2.0 → 1.2.2, puis retour à 1.2.0

1. Image publiée `ghcr.io/adsolutionpro/biblyo:1.2.0` téléchargée sans compte par son empreinte (`sha256:5b7f34ea…`),
   migrée en 0014, remplie par le parcours de recette (33 contrôles sur 33), puis par l'import de livres inventés
   **sans code-barres**, jusqu'à **929 exemplaires** ; préfixe `CSN`, puis génération de tous les codes en une
   opération : **`CSN000001` à `CSN000929`**, tous distincts, séquence à 929 ; un prêt en cours. Empreinte de
   **chaque table**, et des codes, numéros d'inventaire et séquence.
2. Image 1.2.2 à la place, mêmes volumes : **saine aussitôt, sans `biblyo db upgrade`** ; révision 0014 ; **chaque
   table identique** ; redémarrage : 5 contrôles sur 5.
3. Écrans, sans aucune écriture : le script du scanner servi est le corrigé ; un code `CSN` saisi au clavier (tel quel,
   en minuscules, entouré d'espaces) ouvre la fiche, comme le dernier code `CSN000929` et le numéro d'inventaire ; un
   livre prêté propose « Enregistrer le retour », un livre disponible « Prêter » ; « Code inconnu » ; jeton de session
   refusé ; assistant de la douchette ; codes d'essai A4 ; comptoir, retours, prêts, inventaire, catalogue.
4. **Prêts et retours sous 1.2.2** : retour par le code `CSN`, second retour sans effet (aucun double retour), nouveau
   prêt au comptoir après confirmation. **Exemplaires, codes, inventaires et séquence inchangés** ; journal sans
   erreur.
5. Retour à 1.2.0 : **saine aussitôt, aucune restauration** ; mêmes données qu'à la fin de l'étape 4 ; 1.2.0 lit le
   prêt fait sous 1.2.2 et l'enregistre au retour. De bout en bout : 929 exemplaires, mêmes codes `CSN`, mêmes
   inventaires, même séquence.

## 3. Vulnérabilités restantes

13 CVE élevées, toutes **sans correctif publié par Debian** à cette date, aucune critique. Les onze premières étaient
déjà dans 1.2.0 et sont qualifiées au § 2 bis de [`RECETTE-1.2.0.md`](RECETTE-1.2.0.md) ; deux ont été publiées depuis :

| Vulnérabilités | Paquets | Pourquoi biblyO n'est pas exposé |
|---|---|---|
| CVE-2026-119373, CVE-2026-119374, CVE-2026-119379 | `libsqlite3-0` | Voir 1.2.0 : FTS5 `detail=full`, pas de `secure-delete`, extension de sessions absente |
| CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410, CVE-2026-54369, CVE-2025-69720, CVE-2026-16742, CVE-2026-9538 | `util-linux`, `mount`, `login`, `libacl1`, `ncurses`, `libsystemd0`, `perl-base` | Voir 1.2.0 : outils jamais appelés, conteneur sans privilège, en lecture seule, sans capacité |
| CVE-2026-107494, CVE-2026-124709 | OpenSSL 3.5.7 (QUIC) | Correctif reporté par Debian. Déni de service par QUIC : biblyO n'emploie jamais QUIC (HTTP sur TCP derrière le proxy ; appels sortants en TLS sur TCP) |
