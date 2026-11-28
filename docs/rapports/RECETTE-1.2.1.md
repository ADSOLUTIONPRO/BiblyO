# Recette de biblyO 1.2.1

Version 1.2.1 : correctif du scanner, **sans migration** (révision 0014 inchangée). Toutes les vérifications ci-dessous
utilisent des **données inventées**.

## 1. Le défaut corrigé

Avec une douchette réglée pour envoyer **deux touches finales** après le code (Tab puis Entrée, ou CR+LF, réglages
fréquents d'usine), le code s'inscrivait dans le champ, puis le champ se vidait et **aucune fiche ne s'affichait**.

Cause, reproduite avant toute correction : la première touche finale envoyait la recherche ; la seconde, arrivée
quelques millisecondes après, renvoyait le formulaire, ce qui **annulait la première requête** ; le champ, vidé entre
les deux, partait vide, et la réponse vide remplaçait l'écran.

| Besoin | Réponse de 1.2.1 |
|---|---|
| La fiche s'affiche quel que soit le réglage de la douchette | Le code est pris dès la **première** touche finale ; une touche en trop est absorbée, sans requête ni déplacement du focus. Entrée, Tab, CR+LF, Tab+Entrée et Entrée+Tab : une seule requête, avec le bon code. Fenêtre « Scanner », page Scanner, lecture partout, inventaire, comptoir, retours, rangement |
| Ne jamais effacer un code en silence | Erreur réseau, délai dépassé, maintenance, erreur du serveur : le code reste affiché avec l'explication et « Réessayer ». Session expirée : le code reste, avec « Recharger la page » |
| Un scan n'écrit jamais seul | Inchangé : identifier un code ne fait que lire. Deux lectures rapides de la même étiquette : la seconde est ignorée, et c'est dit ; aucun prêt sans « Confirmer », aucun double retour |
| Après un scan, tout ce qu'on peut faire | Prêter, enregistrer le retour, ouvrir la fiche, voir ou modifier la notice, modifier l'exemplaire, enrichir, état physique, statut, présence, ranger ou déplacer, étiquette : chacune **seulement** si le statut réel de l'exemplaire et les droits du compte le permettent |
| Mettre en service une douchette | « Configurer ma douchette » : touches finales simples ou doubles détectées, cadence de lecture mesurée, code d'essai du clavier (`AZQWM-0123456789`, détecte un clavier QWERTY), codes d'essai Code 128 et EAN-13 lisibles à l'écran et **page A4 à imprimer** (barres de 0,5 mm), réglage « Douchette lente » par poste. Le mode clavier USB ou Bluetooth (HID) reste le mode standard |

## 2. Vérifications

| Vérification | Résultat |
|---|---|
| Tests automatisés (unités, services, écrans, migrations) et contrôles du dépôt (types, indépendance, reprise de code, titulaire, gabarits, contraste, composants tiers, traductions, Docker) | **3 265 réussis** dans ce dépôt |
| Parcours dans un navigateur, ordinateur et téléphone, douchette simulée (touches finales simples et doubles, deux lectures rapides, panne réseau, erreur 500 et 503, session expirée), contrôles d'accessibilité axe | **211 sur 211** sous Chromium, WebKit (moteur de Safari) **et** Firefox, en conteneur Linux |
| Actions de la fiche scannée | Selon le statut (disponible, en réparation, introuvable, perdu, retiré, en prêt) et selon le rôle (consultation, bénévole, bibliothécaire, administrateur) : un livre en prêt propose le retour, jamais le prêt |
| Mise à jour 1.2.0 → 1.2.1 → retour à 1.2.0, en `linux/amd64`, sur une machine de recette isolée | **Conforme** (détail ci-dessous) |

### Mise à jour 1.2.0 → 1.2.1, puis retour à 1.2.0

1. Image publiée `ghcr.io/adsolutionpro/biblyo:1.2.0` téléchargée sans compte, par son empreinte
   (`sha256:5b7f34ea…`), migrée en 0014, remplie par le parcours de recette (33 contrôles sur 33) ; préfixe `CSN`,
   codes attribués (`CSN000001` à `CSN000030`) ; empreinte de **chaque table** relevée.
2. Image 1.2.1 à la place, mêmes volumes : **saine aussitôt, sans `biblyo db upgrade`** ; révision 0014 ; **chaque
   table identique**, codes et séquence des codes inchangés ; redémarrage : 5 contrôles sur 5.
3. Écrans de 1.2.1 : un code `CSN` saisi au clavier (tel quel, en minuscules, entouré d'espaces) ouvre la fiche ; le
   numéro d'inventaire aussi ; « Code inconnu » annoncé ; un livre prêté propose « Enregistrer le retour », un livre
   disponible « Prêter » ; jeton de session refusé (403) ; assistant de la douchette (deux touches finales, cadence) ;
   page A4 des codes d'essai ; comptoir, retours, inventaire, catalogue. **Aucune écriture** pendant ces scans ;
   journal du conteneur sans erreur.
4. Retour à 1.2.0 : **saine aussitôt, aucune restauration** ; mêmes données, mêmes codes, même séquence.

### Échecs rencontrés pendant la recette, et leur sort

| Moment | Échec | Sort |
|---|---|---|
| Vérification de la session expirée | Elle répond par un refus (403) : le code restait, mais « Réessayer » ne pouvait pas aboutir | « Recharger la page » à la place ; une redirection vers la connexion est elle aussi interceptée |
| Retours au comptoir | La garde « même code lu deux fois » ne trouvait pas sa zone (défaut de 1.2.0) ; le serveur refusait déjà tout double retour | Corrigée : la seconde lecture ne part plus |
| Firefox | Un parcours d'enrichissement dépendait de la page précédente, que Firefox remplace après un envoi revenant à la même adresse | Test corrigé (l'application se comporte pareil dans les trois navigateurs) ; 211 sur 211 |

## 3. Captures (données inventées)

| Écran | Capture |
|---|---|
| Fiche affichée après Tab puis Entrée, avec ses actions | ![](captures-1.2.1/l9-01-fiche-apres-tab-entree.webp) |
| Erreur du serveur : le code reste, avec « Réessayer » | ![](captures-1.2.1/l9-02-echec-serveur-code-garde.webp) |
| Comptoir, douchette à deux touches finales | ![](captures-1.2.1/l9-03-comptoir-double-touche.webp) |
| Assistant : deux touches finales et cadence | ![](captures-1.2.1/l9-04-assistant-double-touche.webp) |
| Codes d'essai à imprimer sur A4 | ![](captures-1.2.1/l9-05-codes-d-essai-impression.webp) |

Captures prises pendant la préparation du correctif : le pied de page y affiche encore « 1.2.0 ».
