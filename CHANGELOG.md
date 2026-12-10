# Notes de version

## 1.6.0

**La fiche du livre devient un tableau de bord illustré.** Un en-tête compact (vraie couverture, type et public,
série et tome, personnes, disponibilité, Prêter / Modifier / Ajouter un exemplaire, menu « ⋯ », onglets en pied
d'en-tête), puis, dans un seul ordre pour la lecture, le clavier et tous les écrans : les **exemplaires** et leurs
actions, les **informations clés modifiables là où on les lit** (année ou date, ISBN, ISSN, public, éditeur), la
complétude avec « Chercher les informations manquantes », la **classification en badges illustrés**, le résumé du
tome avec une ambiance de son univers, la série avec la couverture du premier tome, les derniers mouvements et
l'historique complet, la navigation entre tomes en haut et en bas. **Portraits, logos et illustrations de série**
avec leur provenance ; **typographie à 16 px** ; une nouvelle identité illustrée, peinte et dessinée. Une information
inconnue cache sa carte au lieu d'afficher « Non renseigné ». Comprend tout 1.5.0.

Révision du schéma : **0019** (portraits, logos et illustrations), appliquée par `biblyo db upgrade` après une
sauvegarde vérifiée prise automatiquement, depuis 0018 (1.5.0) ou, en une fois avec 0017 et 0018, depuis 0016
(1.4.0). Elle **crée** une table (`entity_images`) et n'écrit dans aucune ligne existante : exemplaires,
codes-barres, numéros d'inventaire, séquences, prêts, lecteurs, notices, séries, constats et photos restent
identiques ; aucune image n'est créée par la révision ; la complétude n'en dépend pas. Les sauvegardes contiennent
les images rattachées.

Retour arrière : 1.5.0 ne sait pas lire une base en révision 0019 ; face à elle, elle reste en maintenance sans rien
écrire. Revenir à 1.5.0 demande l'image 1.5.0 **et** la restauration de la sauvegarde prise juste avant la mise à
jour (`biblyo backup restore`) ; ce qui a été saisi depuis n'y est pas. La descente 0019 → 0018 (commande d'essai,
jamais en production) est exacte tant qu'aucune image n'est rattachée, et **refusée** dès qu'il y en a une : elle ne
supprime jamais une image en silence. Depuis 1.4.0, même principe : image 1.4.0 et sauvegarde d'avant la mise à jour.

### Illustrations peintes (lot L12-J)

- **BiblyO Illustration Pack 1.0**, validé par le Club : 45 illustrations peintes en WebP (badges de classification,
  univers littéraires, ambiances, deux personnages fictifs), créées dans ChatGPT pour biblyO. Le coin lecture dans la
  barre latérale, un paysage de livres dans l'en-tête, l'univers du livre dans le résumé, des ambiances dans les
  écrans vides. Badge peint quand son texte est le libellé ou son équivalent validé (« BD » pour « Bande dessinée »,
  « Art » pour « Arts », « Conte » pour « Contes », le vrai libellé restant écrit) ; les dessins SVG restent pour les
  petites icônes et les autres libellés. Les illustrations originales de biblyO (peintes et SVG) sont sous
  **EUPL-1.2**, dans la mesure où les droits nécessaires existent ; marques, logos, couvertures, portraits et médias
  tiers en sont exclus. Provenance et conditions : `ASSETS-LICENSE.md`, désormais livré avec `NOTICE` dans l'image.
- **La fiche se lit dans un seul ordre** : exemplaires et leurs actions d'abord, puis informations clés et complétude
  (« Chercher les informations manquantes » à côté), classification et résumé élargis, série et mouvements. Sur
  téléphone, un en-tête compact met les exemplaires dans le premier écran. Deux exemplaires ou plus : cartes côte à
  côte sur toute la largeur, teintées de leur disponibilité. Aucune migration.

### Exemplaires et carnet d'état

- Chaque exemplaire est une carte : son code et **son code-barres, qui encode exactement l'identifiant `EX-`**,
  l'inventaire, la cote, l'emplacement et ses voisins de rangement, la disponibilité, l'état physique, le carnet et le
  dernier contrôle. **Prêter / Retour, Modifier et Contrôler l'état** restent visibles ; le menu « ⋯ » garde
  l'étiquette, le déplacement, la fiche et l'historique.
- Un exemplaire : une carte complète ; deux ou trois : des cartes compactes côte à côte (voisins, édition, statut et
  note sous « Plus d'informations ») ; au-delà : un tableau paginé qui passe en lignes-cartes quand la place manque.
- **Enregistrer et ajouter un exemplaire** sur le formulaire d'une nouvelle édition : retour au tableau de bord,
  ajout rapide ouvert sur cette édition ; rien n'est créé sans confirmation.
- **Ajout rapide sans changer de page** (édition, nombre, emplacement), **modification rapide** en une fenêtre
  (seuls les champs montrés changent ; une modification faite entre-temps est refusée).
- « Contrôler l'état » ouvre le vrai carnet ; « Retour à la fiche du livre » ramène au tableau de bord à jour.

### Identité graphique

- 94 pictogrammes et 102 illustrations dessinées pour biblyO (SVG, palette claire et sombre) : types de document,
  24 classes, ambiances, 10 univers, gestion physique, 38 badges de classification, 10 ambiances de résumé, un coin
  lecture et cinq personnages. Ils servent aux petites tailles et partout où le pack peint n'a pas d'équivalent ;
  la galerie `docs/design/illustrations/galerie.html` les montre tous. Les illustrations peintes du pack (ci-dessus)
  prennent leur place dans la barre latérale, l'en-tête, le résumé, les badges et les écrans vides.
- Aucun personnage d'œuvre commercialisée ; logo, favicon, sarcelle, barre sombre et polices inchangés. Les
  illustrations décorent : jamais une donnée, jamais l'histoire du livre, jamais le portrait d'une personne réelle.
- Cartes du catalogue avec le pictogramme du type et la classe en couleur ; avatars à initiales.
- Un catalogue filtré par catégorie ou par genre montre le badge de ce classement, avec « Retirer ce filtre ». Les
  badges et les mots-clés de la fiche mènent bien au catalogue filtré (ils menaient jusque-là au catalogue entier).

### Portraits, logos et illustrations de série

- Une image par personne, éditeur ou série, envoyée par le Club avec sa nature (photographie, dessin, logo), son
  origine, son crédit, sa licence et une confirmation explicite ; réemployée sur tous les livres associés ; légende de
  provenance affichée. Jamais un portrait inventé : sans image, les initiales.
- Recherche **facultative**, désactivée par défaut, dans Wikidata et Wikimedia Commons : seules les images du domaine
  public ou sous CC0, CC BY, CC BY-SA s'importent, après validation. Chaque résultat dit son statut : importable,
  licence non reconnue, droits insuffisants, image indisponible ; une erreur de téléchargement n'est jamais présentée
  comme un refus de droits. Pour un logo, la licence de l'image est distinguée du droit des marques.
- Téléchargement limité à `upload.wikimedia.org` et `thumb.wikimedia.org` (nom exact, HTTPS, port 443, deux
  redirections au plus, vers les seuls noms Wikimedia déclarés), type réel, dimensions et taille vérifiés, image réencodée.
- Nouvelle fiche d'un éditeur (ses livres, son logo).

### Raccourcis

- **Chercher les informations manquantes** depuis le bloc Complétude : la même recherche que « Enrichir » (sources,
  comparaison, validation, provenance), sans passer par « ⋯ ».
- **Voir l'historique complet** d'un livre et de ses exemplaires ; le nom du lecteur n'y paraît qu'avec les droits qui
  le montrent déjà ailleurs.

### Lisibilité

- Typographie en rem sur une base de 16 px : texte, boutons (compacts compris), libellés, légendes, champs et menus à
  1rem ; plus rien d'ordinaire sous 14 px, vérifié sur les tailles **calculées** par le navigateur. Aucun défilement
  horizontal à 320, 390, 820, 1024 et 1440 px.

### Corrections

- Les illustrations (WebP) et les polices (WOFF2) sont servies avec leur vrai type dans l'image Docker, qui ne
  connaissait pas ces extensions : elles partaient en `application/octet-stream`.
- Un menu déroulant aux options longues ne fait plus déborder la page sur téléphone sous WebKit.

### Limites connues

Acceptées pour cette version :

- **Illustrations peintes** : images générées avec ChatGPT ; la licence EUPL-1.2 ne vaut que dans la mesure où des
  droits existent sur elles, et aucune exclusivité n'est revendiquée (`ASSETS-LICENSE.md`).
- Les badges peints portent un texte français : une autre langue d'interface garderait les dessins SVG. Sans badge
  peint équivalent (Jeunesse, Animaux, Sport, Philosophie, Informatique, Technologie, Livre, Revue, Comics) et pour
  les univers « Enquête en ville » et « Scène et arts », les dessins SVG restent.
- Les décors se masquent quand la place manque : coin lecture sous 1 100 px de hauteur, paysage de l'en-tête sous
  1 360 px de largeur.
- Au-delà de trois exemplaires, le tableau des exemplaires reste dense sur ordinateur (emplacement sur plusieurs
  lignes) ; il passe en lignes-cartes sur tablette et téléphone.
- La recherche de portraits et de logos dans Wikidata et Wikimedia Commons est désactivée par défaut ; toute image
  importée l'est après validation, avec sa licence.

## 1.5.0

**Catalogue avancé, exemplaires et étagères illustrées.** Une page « Tous les exemplaires » (un livre physique par
ligne), des filtres avancés partagés avec le catalogue, la complétude du carnet d'état de chaque exemplaire, les
couvertures sur les séries et sur les dos des étagères, et des cartes de notices qui disent ce qui reste à faire. Les
**informations communes des séries** (public, présentation, catégories) héritées par leurs tomes, les
**modifications groupées** avec aperçu obligatoire, la **navigation de tome en tome** et une **fiche de saisie
compacte** pour compléter des dizaines de tomes d'affilée. Le **carnet d'état en 3D** : le livre qu'on fait pivoter,
plusieurs parties choisies à la fois, et une déclaration en quatre étapes. Comprend tout 1.4.0.

Révisions du schéma : **0017** (informations communes des séries) puis **0018** (carnet d'état en 3D), appliquées
ensemble par `biblyo db upgrade` depuis la révision 0016 (1.4.0), après une sauvegarde vérifiée prise
automatiquement. Elles n'écrivent dans aucune ligne existante : exemplaires, codes-barres, numéros d'inventaire,
séquences, prêts, lecteurs, séries, éditions, dates, constats, anomalies, photos et décisions d'entretien restent
identiques ; aucun tome n'hérite d'office (l'harmonisation des publics se propose ensuite, avec aperçu) ; aucune
anomalie existante ne reçoit de suite, aucun libellé ne change ; seuls quatre types d'anomalie rejoignent le
référentiel.

Retour arrière : 1.4.0 ne sait pas lire une base en révision 0018 ; face à elle, elle reste en maintenance sans rien
écrire. Revenir à 1.4.0 demande l'image 1.4.0 **et** la restauration de la sauvegarde prise juste avant la mise à
jour ; ce qui a été saisi depuis n'y est pas, d'où les précautions de `docs/MISE-A-JOUR.md`. Les descentes 0018 →
0017 → 0016 sont exactes, et **refusées** dès qu'une information propre à 1.5.0 existe (suite à donner, nouveau type
d'anomalie, public, présentation ou catégorie d'une série, public ou étiquette hérités) : elles ne perdent jamais rien
en silence.

### Carnet d'état en 3D

- Le carnet d'un exemplaire suit la maquette validée : la carte du livre (couverture de son édition, titre, auteurs,
  éditeur, année, ISBN, code, état actuel), « État vérifié, inchangé » et « Ajouter une anomalie », la **comparaison des
  états** au départ et au retour du dernier prêt contrôlé, puis le livre et la déclaration.
- Le **livre en 3D**, reconnaissable (couverture réelle quand elle existe, dos titré, tranches, contre-plat et première
  page) : on le fait pivoter à la souris, au doigt ou au clavier, on le zoome (boutons, clavier, pincement), on l'ouvre ; vues « 3/4 », « 1re », « 4e »,
  « Dos », « Tranches », « Ouvert » ; plein écran. Les anomalies y sont repérées par des numéros, une forme par évolution
  (losange : nouvelle, triangle : aggravée, cercle : déjà connue) ; un **dos absent** se montre manquant.
- **Plusieurs parties à la fois** : sur le livre, sur les vues 2D du carnet (« Zones »), ou dans une liste à cocher
  (« Liste », utilisable sans JavaScript) ; et des **ensembles complets** d'un geste : livre complet, couverture complète,
  dos complet, reliure complète, toutes les tranches, ensemble des pages. Les parties choisies sont reliées au livre par
  une étiquette.
- **Déclaration en quatre étapes** : 1. les zones choisies, 2. les anomalies (les plus fréquentes d'abord : déchirure de
  pages, dos absent, page détachée, manquante ou arrachée, reliure arrachée, coin corné, couverture abîmée ; les autres
  par famille), 3. **une carte par anomalie**, avec ses parties (parmi celles choisies), ses **numéros ou plages de
  pages** (« 12, 13, 47 », « 12-15 »), sa **gravité**, sa **suite à donner** (« À surveiller », « Réparable », « À
  nettoyer »), sa note et sa photo, 4. la vérification. Plusieurs anomalies différentes partent en un seul envoi : « dos
  complet absent, important, réparable », « page 12 déchirée, légère » et « page 47 manquante, importante » gardent
  chacune ce qui lui est propre. Un récapitulatif dit avant l'envoi quelle anomalie ira sur quelle partie ; une
  déclaration refusée revient intacte, rien n'est écrit à moitié.
- Les anomalies rejoignent un **constat en brouillon**, à vérifier puis valider en une fois : rien n'est validé
  d'office, un constat validé ne se modifie toujours pas (une correction crée une révision). « Réparable » et « À
  nettoyer » deviennent, à la validation, une décision d'entretien datée et signée. « État vérifié, inchangé »
  enregistre un contrôle validé qui reprend les anomalies connues, jamais sans constat antérieur.
- **Un seul éditeur de constat** : la page d'un constat et les fenêtres du **comptoir** et des **retours** prennent le
  même livre en 3D et la même déclaration. Deux niveaux de contrôle : **rapide** (« État vérifié, inchangé », validé
  avec le prêt, ou au retour après une confirmation) et **détaillé** (« Contrôle détaillé » : le livre et la
  déclaration). Au retour, l'état au départ s'affiche sur le livre en 3D. La liste d'où l'on vient (« Tous les
  exemplaires »…) est gardée jusqu'à la validation.
- **Au doigt** : un doigt fait pivoter le livre, deux doigts le zooment, deux tapes sur le fond le recentrent ; un
  toucher bref choisit une partie, et la page ne défile pas pendant qu'on manipule le livre.
- Révision **0018** : une colonne « suite à donner » sur les anomalies, et quatre types d'anomalie de plus (« Dos
  absent », « Page arrachée », « Reliure arrachée », « Couverture abîmée »), rangés dans leur famille.

### Informations communes des séries

- Une série reçoit un **public cible**, un **résumé ou présentation** (grand champ) et des **catégories**, prises dans
  la liste commune (sélection multiple, nouvelle catégorie possible avec le droit de modifier le catalogue).
- Ses tomes en **héritent** (la série principale, pour une notice de plusieurs séries) : la fiche d'un tome dit
  « Public : Enfants — hérité de la série », avec « Définir un public différent pour ce tome » et « Reprendre le public
  de la série ». Un nouveau tome hérite aussitôt. Les catégories héritées s'affichent à part des catégories propres, qui
  restent modifiables ; le résumé de la série n'est jamais recopié dans les tomes.
- **Aucune exception n'est écrasée en silence** : toute modification de la série qui touche des tomes montre d'abord
  un aperçu tome par tome (avant, après, exceptions gardées, catégories ajoutées ou retirées) ; une exception ne
  s'aligne que si on coche « Aligner sur la série » ; une modification concurrente est refusée.
- Séries existantes : la fiche propose d'adopter le public commun quand les tomes s'accordent, et montre les conflits
  quand ils diffèrent ; la page « Harmoniser le public des séries » les rassemble.
- La fiche de série regroupe en tête présentation, public, catégories, état, tomes possédés et attendus, exemplaires,
  complétude bibliographique et état physique, avec « Modifier les informations de la série » et « Compléter les fiches
  de cette série » ; la liste des séries montre le début de la présentation, les catégories et le public.
- Les filtres et la recherche lisent le public et les catégories **effectifs** (hérités compris).

### Modifications groupées

- Une case par carte et par ligne, sur le catalogue et sur « Tous les exemplaires », et une barre d'actions fixée en
  bas de la liste : « 12 notices sélectionnées », sélection gardée d'une page à l'autre, cocher la page, ou choisir
  **les 428 résultats du filtre** (toutes les pages) — deux modes distincts, toujours nommés.
- Notices : public, catégories, genres, mots-clés, section, type de document, avec **Ne pas modifier / Ajouter /
  Remplacer / Retirer** ; un champ vide n'efface jamais rien ; jamais de titre, d'ISBN ni de résumé en lot.
- **Aperçu obligatoire** : valeurs avant et après, notices inchangées, refusées, exceptions et conflits, séries
  concernées et tomes non sélectionnés ; puis confirmation et rapport (réussies, ignorées, refusées). Une notice
  modifiée entre l'aperçu et la confirmation est refusée et signalée. Une seule série : accès direct à ses informations
  communes.
- Exemplaires : décisions d'entretien (à nettoyer, à examiner, réparation possible — jamais un constat), statuts selon
  les règles existantes (un exemplaire en prêt est refusé), préparation d'un déplacement, carnets à compléter l'un après
  l'autre. Jamais de codes-barres, de numéros d'inventaire ni d'historiques de prêt.
- Journal : chaque notice ou exemplaire modifié a son entrée (avant, après, lot) ; le lot a la sienne (portée exacte,
  nombre, champs).

### Navigation de tome en tome et fiche compacte

- Sur chaque notice d'une série : **« ← Tome 4 | Série | Tome 5 sur 18 | Tome 6 → »**, avec miniatures, aperçu du
  titre, progression, retour à la série au tome consulté, flèches désactivées aux extrémités, adaptée au téléphone ;
  touches « < » et « > ». Ordre bibliographique stable (1, 2, 2,5, 3…, hors-séries, intégrales, tomes sans numéro) ;
  tomes manquants et numéros à vérifier signalés, jamais ouverts comme des notices ; choix explicite quand plusieurs
  notices portent le même numéro ; changement de série pour une notice de plusieurs séries.
- **Fiche compacte** en quatre rubriques (Essentiel, Publication, Contenu, Compléments), deux colonnes sur ordinateur,
  champs manquants d'abord, champs selon le type de document (BD, magazine, livre ancien…) et « Plus de champs » pour
  le reste, sans jamais rien retirer en changeant de type ; valeurs héritées affichées avec « Définir une exception ».
- **Enregistrer**, **Enregistrer et suivant**, **Enregistrer et précédent**, **Terminer la série** au dernier tome : on
  ne change de tome qu'après un enregistrement réussi, dans la même rubrique, avec « Modifications enregistrées » ;
  une erreur laisse sur le même tome. Ctrl + Entrée : enregistrer et passer au suivant.
- **Saisie protégée** : quitter une fiche modifiée propose de la mettre de côté (brouillon de l'assistant, rien
  d'appliqué), d'abandonner ou de rester. Dans l'assistant, les flèches d'étapes et de tomes sont distinctes.
- **Saisie directe** depuis la fiche : éditeur, année, pages, résumé, catégories (sélection multiple), titre…
- **« Compléter les fiches de cette série »** : les tomes dans l'ordre avec leur complétude, « Tome 5 / 18 — Fiche
  complète à 67 % », champs prioritaires, « Enregistrer | Enregistrer et suivant | Ignorer ce tome » ; le même
  parcours pour les notices d'une sélection ou d'un filtre.
- Séries : flèches de la frise, visionneuse des couvertures dans l'ordre, navigation de série en série depuis la liste
  avec son filtre.

### Tous les exemplaires

- Nouvelle page, dans le menu Collection et depuis le catalogue, les étagères et chaque carte de notice : une carte ou
  une ligne **par exemplaire physique** ; deux exemplaires d'un même livre sont deux entrées.
- Grille : couverture, titre, auteur, série et tome, code-barres, inventaire, emplacement, disponibilité, état
  physique, statut et complétude du carnet, complétude de la notice, signaux d'entretien ; actions vers la fiche de
  l'exemplaire, son carnet, « Compléter le carnet » et l'assistant de la notice, selon les droits.
- Tableau dense : colonnes triables, colonnes facultatives à masquer, titre fixe au défilement horizontal, une carte
  par ligne sur téléphone ; pagination stable.
- Statistiques de la sélection (ou de tout le fonds) : carnets jamais commencés, brouillons, carnets validés, contrôles
  à actualiser, entretien nécessaire, **couverture des contrôles** et **remplissage moyen des carnets**, distincts.
- Filtres enregistrés, propres à chaque compte ; l'adresse garde toute la sélection ; « Retour à la liste » depuis la
  fiche ou le carnet d'un exemplaire.

### Filtres avancés

- Un panneau partagé par le catalogue et les exemplaires, en quatre groupes repliables : notice, exemplaire physique,
  carnet d'état, complétude. **ET entre les familles, OU entre les valeurs d'une même famille** ; pastilles retirables
  une à une ; filtres rapides (à compléter, sans contrôle physique, à nettoyer, à réparer, sans couverture,
  informations à vérifier).
- Sur le catalogue des notices, les filtres d'exemplaire portent sur **un même exemplaire** : « disponible » et « à
  nettoyer » ne désignent jamais deux livres différents de la même œuvre.
- L'ancien champ « État », la disponibilité, les décisions d'entretien et les constats du carnet restent des familles
  distinctes. Les exemplaires perdus ou retirés n'apparaissent que s'ils sont choisis.
- Sans le droit de voir le carnet d'état, ses familles, colonnes, tris et statistiques n'existent pas pour le serveur.

### Complétude du carnet d'état

- Une mesure par exemplaire, distincte de la complétude de la notice : évaluation, état général, examen du livre,
  anomalies documentées (sans objet s'il n'y en a pas), informations obligatoires d'un retour, validation. Photos
  facultatives. C'est un remplissage, jamais une note de l'état du livre.
- Statuts : jamais contrôlé, brouillon en cours, données manquantes, à actualiser (plus de 24 mois, ou entretien
  postérieur au constat), constat ancien mais valide (plus de 12 mois), constat validé. Un livre jamais contrôlé n'est
  jamais dit « sans défaut ».
- Sur la page d'état d'un exemplaire : le pourcentage, ses étapes et « Compléter le carnet ».

### Couvertures

- Séries : une bande de miniatures des tomes dans leur ordre (numéro, exemplaires multiples, manquants confirmés,
  numéros à vérifier, plusieurs éditions), limitée aux premiers tomes avec un lien vers la suite ; dans la page de la
  série, une grille de couvertures avec la gestion des tomes, la liste détaillée et la frise.
- Étagères : la couverture de l'**édition de l'exemplaire** sur son dos, sous une plaque de titre à la couleur de
  repérage ; option « Couvertures illustrées / Dos classiques », gardée par le navigateur ; mode Rangement et
  glisser-déposer inchangés.
- Aperçu agrandi au survol, au focus du clavier (Échap le referme) ou par un appui long au toucher.
- Miniatures adaptées (200 pixels), dérivées des couvertures déjà enregistrées à la première demande puis gardées ;
  aucune image extérieure n'est téléchargée à l'affichage.

### Cartes du catalogue

- Complétude de la fiche, carnets « contrôlés / exemplaires » (jamais un 100 % de l'œuvre pour un seul exemplaire
  contrôlé), exemplaires non contrôlés, à nettoyer ou à réparer, accès direct à leurs exemplaires.

### Limites connues

Acceptées pour cette version et inscrites pour une version ultérieure :

- un même type d'anomalie ne figure qu'une fois par envoi : deux déchirures de gravités différentes se déclarent en
  deux envois (ou en une seule anomalie, avec ses pages « 12, 47 »), qui rejoignent le même brouillon ;
- la photo d'une anomalie qui couvre plusieurs parties est rattachée à la première d'entre elles ; d'autres photos
  s'ajoutent ensuite depuis « Photographies » ;
- au doigt, le recentrage par deux tapes se fait sur le fond, pas sur une partie du livre (deux tapes sur une partie la
  choisissent puis la retirent) ; les vues prédéfinies, « Réinitialiser » et le clavier restent disponibles.

## 1.4.0

**Carnet d'état physique et catalogage avancé.** Cette version réunit le carnet d'état physique des livres (prévu en
1.3.0, qui n'est pas publiée séparément) et le catalogage avancé : à chaque prêt et chaque retour, l'état du livre se
constate et se compare ; chaque notice reçoit des dates précises et nuancées, les identifiants qui conviennent à son
type de document, une complétude qui ne réclame plus ce qui est sans objet et un assistant de saisie ; chaque série a
deux indicateurs, et les cartes du catalogue montrent les exemplaires et leur état. Comprend les correctifs 1.2.1
(scanner) et 1.2.2 (`libzstd1`, CVE-2026-124851).

Révisions du schéma : **0015** (carnet d'état) puis **0016** (catalogage avancé), appliquées ensemble par
`biblyo db upgrade` depuis la révision 0014 (1.2.0, 1.2.1 ou 1.2.2), après une sauvegarde vérifiée prise
automatiquement. Aucune donnée existante n'est modifiée : exemplaires, codes-barres, numéros d'inventaire, séquences,
prêts, lecteurs, séries, éditions et photos restent identiques ; aucun constat n'est inventé pour le passé ; les
anciens champs « Année », « Date précise », « Date d'acquisition », « État » et « Précision sur l'état » restent en
place. Les dates sont amorcées depuis les anciens champs. Après la mise à jour, `biblyo catalogue completude` recalcule
les pourcentages de complétude selon les nouvelles règles.

Retour arrière : 1.2.x ne sait pas lire une base en révision 0016. Revenir à 1.2.2 demande l'image 1.2.2 **et** la
restauration de la sauvegarde prise juste avant la mise à jour ; ce qui a été saisi depuis est alors perdu
(`docs/MISE-A-JOUR.md`).

### Carnet d'état physique (révision 0015)

Le contrôle est « proposé » après la mise à jour : le comptoir fonctionne comme avant tant qu'il n'est pas réglé
« obligatoire ».

#### Constats et anomalies

- Cinq notions distinctes : statut administratif (inchangé), état général (comme neuf à très abîmé, ou non évalué),
  anomalies localisées, constats datés (initial, départ, retour, contrôle, réparation), historique.
- Référentiel de 65 anomalies en huit familles (couvertures, dos, reliure, coins, pages, tranches, éléments annexes,
  état sanitaire), aux codes stables, administrable : renommer, retirer, ajouter, sans changer le sens du passé.
- Chaque anomalie : zone, position précise, page éventuelle, gravité, commentaire, photos, et son évolution (déjà
  connue, nouvelle, aggravée, atténuée, réparée, résolue), suivie d'un constat à l'autre.
- Un constat validé ne se modifie plus ; une correction crée une révision motivée et journalisée, l'original reste.
- Une anomalie sanitaire signale le livre pour inspection ; il peut être retiré temporairement du prêt.

#### Livre illustré

- Huit vues dessinées pour biblyO : première et quatrième de couverture, dos, livre ouvert, tranches, reliure et
  charnières, coins et bordures, jaquette et éléments annexes. Chaque partie se choisit à la souris, au doigt ou au
  clavier ; les anomalies y apparaissent en repères numérotés. Une liste équivalente existe toujours.

#### Au comptoir et au retour

- Au départ : le dernier état connu sous chaque livre ; « État vérifié, inchangé » ; une anomalie ou une photo dans
  une fenêtre ; « Non contrôlé » avec motif pour les comptes qui en ont le droit. Les constats sont enregistrés avec le
  prêt, ensemble, un par livre.
- Au retour : comparaison avec le départ, puis « Aucun changement constaté », « Signaler une modification »,
  « Nécessite une réparation » ou « Retour avec réserve ». Sans constat de départ, rien n'est dit « inchangé ».
- Contrôle « obligatoire » réglable au départ et au retour : aucun prêt ni retour sans constat.

#### Photos et confidentialité

- Prise de vue au téléphone ou fichier ; image réduite, redressée, sans métadonnées (position, appareil) ; servie
  seulement aux comptes qui voient le carnet ; retirée avec un motif ; comprise dans les sauvegardes.
- Le lecteur d'un prêt n'apparaît dans l'historique qu'avec le droit des historiques de prêt ; aucune formulation
  n'attribue une responsabilité.

### Catalogage avancé (révision 0016)

#### Dates et chronologie

- Section « Dates et chronologie » sur la fiche, avec « + Ajouter une date » : publication, première publication,
  édition, réédition, impression, tirage, copyright, dépôt légal, acquisition, entrée dans les collections, don, ou
  une date nommée. Plusieurs dates du même type sont possibles.
- Précision : date exacte, mois et année, trimestre, année seule, décennie, siècle, période, ou texte conservé tel
  quel ; « vers », « avant », « après » ; source ou justification.
- Chaque date porte sur la bonne entité : l'œuvre, l'édition ou l'exemplaire (l'acquisition est celle d'un
  exemplaire). Le copyright et le dépôt légal ne remplacent jamais la date de publication ; un dépôt légal distingue la
  mention imprimée d'un dépôt vérifié.
- Les champs « Année », « Date précise » et « Date d'acquisition » restent : ils montrent toujours la même chose que
  la chronologie, quel que soit l'écran où l'on modifie.

#### Identifiants

- Types de document avec un profil : livre, périodique (Revue, et nouveaux Magazine et Journal), livre ancien,
  partition, autre. L'ISBN n'est plus réclamé à un magazine ni à un livre ancien.
- Périodiques : titre du périodique, ISSN de la publication, numéro du fascicule, volume, hors-série, EAN du numéro.
- Livres anciens : imprimeur, lieu, date estimée, référence bibliographique, ARK BnF ou PPN Sudoc, notes.
- Pour chaque identifiant absent : non renseigné, recherche à effectuer, aucun identifiant attribué, sans objet.
- Clés de contrôle des ISBN, ISSN, EAN et ISMN vérifiées, jamais corrigées ; rien n'est inventé.

#### Complétude et assistant

- Pourcentage calculé selon le document : un champ sans objet n'entre pas dans le calcul, une information incertaine
  compte pour moitié, une information inconnue reste manquante.
- Sur chaque fiche : pourcentage, nombre de champs à renseigner, manques principaux, chacun ouvrant directement
  l'étape de l'assistant.
- Assistant de saisie en sept étapes adaptées au type de document : progression, étapes terminées, incomplètes ou à
  vérifier, enregistrement explicite étape par étape, « Mettre de côté » et reprise, protection contre la perte d'une
  saisie, retour aux formulaires classiques. Il enregistre exactement comme les formulaires de la fiche.
- Enrichissement BnF et Sudoc : la date et les ISBN gardent leur provenance ; l'identifiant de la notice source (ARK
  ou PPN) peut s'ajouter, jamais précoché.

#### Séries et catalogue

- Chaque série : « Présence physique » (tomes possédés, attendus, manquants confirmés, numéros à vérifier) et
  « Informations bibliographiques complétées » (moyenne des notices, chacune comptée une fois ; complètes, partielles,
  à vérifier ; « Compléter la prochaine fiche »).
- Filtres « Métadonnées incomplètes » et « Informations à vérifier ».
- Cartes et listes : nombre exact d'exemplaires physiques, état (bon état, à nettoyer, à examiner, réparation
  possible, en réparation, très abîmé, contrôle d'état manquant…), liste détaillée au clic. « À nettoyer » ou
  « réparation possible » viennent d'une décision explicite, enregistrée sur la page d'état de l'exemplaire.

### Image

- Construction reproductible d'un jour à l'autre : la date du compte `biblyo` dans `/etc/shadow` est celle du commit
  (`SOURCE_DATE_EPOCH`), et non plus celle du jour de la construction.
- Mêmes correctifs Debian que 1.2.2 (`zlib1g`, `libzstd1`), même image de base épinglée.

## 1.2.2

**Correctif de sécurité de l'image.** La bibliothèque de compression Zstandard de Debian (`libzstd1`) passe à la
version corrigée par Debian 13 (`1.5.7+dfsg-1+deb13u1`, CVE-2026-124851, divulgation de mémoire par un tampon non
initialisé). OpenSSL est lié à cette bibliothèque (décompression des certificats TLS) : les appels
HTTPS sortants de l'enrichissement peuvent y passer. Rien d'autre ne change : mêmes
fonctions que 1.2.1 (dont le correctif du scanner), même socle épinglé, aucun autre paquet modifié. Aucun changement de
schéma (révision **0014**) : de 1.2.0 ou de 1.2.1, la mise à jour ne change que l'image.

## 1.2.1

**Correctif du scanner.** Avec une douchette qui envoie deux touches finales après le code (Tab puis Entrée, ou CR+LF),
la fiche du livre ne s'affichait pas : le champ se vidait aussitôt. C'est corrigé, quel que soit le réglage de la
douchette. Aucun changement de schéma (révision **0014** inchangée) : la mise à jour ne change que l'image.

- Le code est pris dès la première touche finale ; une touche en trop ne fait plus rien et n'emmène plus le focus
  ailleurs (fenêtre « Scanner », page Scanner, lecture partout, inventaire, comptoir, retours, rangement).
- Un scan qui n'aboutit pas (réseau, session expirée, maintenance, erreur du serveur) n'efface plus le code : il reste
  affiché avec l'explication et « Réessayer ».
- La même étiquette relue aussitôt (douchette en mode continu) est ignorée, et c'est dit.
- La fiche ouverte par un scan propose toutes les actions permises : prêter, enregistrer le retour, ouvrir la fiche,
  voir ou modifier la notice, modifier l'exemplaire, enrichir, état physique, statut, présence, ranger ou déplacer,
  étiquette. Un code entouré d'autres caractères est suggéré, jamais appliqué.
- « Configurer ma douchette » : touches finales simples ou doubles, cadence de lecture mesurée, code d'essai du
  clavier (`AZQWM-0123456789`), codes d'essai lisibles à l'écran et page A4 à imprimer, réglage « Douchette lente »
  par poste. Le mode clavier USB ou Bluetooth (HID) reste le mode standard.
- Aucun code-barres existant n'est modifié ; scanner n'écrit toujours rien.

## 1.2.0

**Codes-barres, étiquettes A4 et scanner universel.** Pour un bénévole : générer en une fois les codes-barres des
livres qui n'en ont pas, imprimer leurs étiquettes sur des planches A4 prédécoupées (même entamées), les coller, puis
scanner n'importe quel livre avec la douchette pour l'ouvrir, le prêter, le rendre, le ranger ou l'enrichir.

Révision du schéma : **0014** (deux tables nouvelles pour les lots d'impression et un rôle d'appoint « Impression des
étiquettes », attribué à personne ; aucune table existante modifiée).
La mise à jour se fait à la main (`biblyo db upgrade`), après une sauvegarde vérifiée prise automatiquement.

### Codes-barres

- Page « Codes-barres et étiquettes », depuis le Catalogue et la rubrique « Catalogue et affichage » des paramètres :
  exemplaires avec et sans code, étiquettes restant à imprimer.
- « Générer tous les codes manquants » : une simulation d'abord (rien n'est enregistré, la numérotation n'avance pas),
  puis une seule opération confirmée, même pour des milliers de livres, dans l'ordre des numéros d'inventaire.
  « Retiré » et « Perdu » sont laissés de côté.
- « Générer pour ma sélection » (recherche, série, tomes, cote, emplacement) et « Générer pour ce livre », depuis la
  fiche de l'exemplaire.
- Toujours la même numérotation : un code existant n'est jamais remplacé, un code retiré ou porté par une carte n'est
  jamais réemployé, l'inventaire, la cote et l'ISBN ne changent jamais ; chaque attribution est journalisée.
- Préfixe des prochains codes réglable explicitement, sans retour à zéro : à l'écran ou par `biblyo codes etat` puis
  `biblyo codes prefixe CSN [--appliquer]` (`CSN000001`…) ; `CSN-` est refusé, et une ancienne étiquette `CSN-…` de la
  reconstruction n'est jamais prise pour un code `CSN…`.
- La génération en masse (tous les codes manquants, une sélection, un lot depuis « Non rangés ») est réservée à la
  gestion du catalogue ; un livre seul reçoit son code depuis sa fiche.

### Étiquettes A4

- PDF produit par biblyO, sans service extérieur, au format A4 réel, qui demande une impression à 100 %.
- Planches Avery **L7160** (21, format principal des BD) et **L7651** (65, format compact), puis L7159 et L7654 et un
  gabarit personnalisé marqués « calibration nécessaire » ; une planche est certifiée après la feuille test imprimée à
  100 % et la lecture de ses codes à la douchette ; modèles compact, standard, détaillé ou personnalisé (logo, nom,
  titre, série et tome, cote, inventaire, emplacement ; seul le code est obligatoire). Code 128 lisible : module de
  0,25 mm au moins, zones blanches de 10 modules, 6 mm de barres au moins.
- Assistant en trois étapes : choisir les livres, choisir la planche (et les cases déjà utilisées d'une feuille
  entamée), vérifier l'aperçu A4 et une étiquette agrandie, puis préparer le PDF.
- Feuille test (règles de 100 mm, codes d'essai) et calibration pour un décalage de l'imprimante.
- Lots d'impression gardés : refaire un PDF à l'identique, reprendre une impression interrompue, réimprimer sans
  régénérer aucun code ; une étiquette n'est tenue pour collée que si la personne le confirme.
- Imprimer demande la permission « Imprimer des étiquettes » : rôle bibliothécaire, et nouveau rôle d'appoint
  « Impression des étiquettes », à cocher en plus du rôle d'un bénévole choisi (le rôle « Bénévole » n'est pas élargi).

### Scanner universel

- Bouton « Scanner » permanent : une fenêtre de scan sans quitter la page. Sur un poste déclaré « poste de prêt de la
  bibliothèque » (désactivé par défaut), une lecture de douchette hors de tout champ l'ouvre aussi, jamais pendant la
  saisie d'un formulaire ou d'un mot de passe. Une douchette n'identifie personne : tout reste fait au nom du compte
  connecté.
- Fiche immédiate : couverture, titre, auteurs, série et tome, édition, codes, disponibilité réelle, emplacement, et
  seulement les actions permises et utiles : prêter, enregistrer le retour, ouvrir ou modifier la fiche, enrichir,
  vérifier la présence ou changer le statut, ranger, imprimer l'étiquette.
- Un ISBN scanné mène aux éditions du catalogue et à leurs exemplaires, à choisir ; absent du catalogue, une recherche
  à la BnF et au Sudoc est proposée (jamais lancée seule) et la notice peut être créée avec l'ISBN prérempli.
- Modes de travail : recherche, comptoir, retours, inventaire (vérifie la présence sans rien écrire), rangement,
  enrichissement.
- « Configurer ma douchette » : codes d'essai (Code 128, ISBN-13, code inconnu), touche finale et vitesse mesurées,
  diagnostic « Douchette prête », « Code non reconnu », « Suffixe non détecté » ou « Code inconnu » (y compris une
  douchette en clavier américain sur un poste français), et une liste de mise en service en huit points.

### Comptoir et retours

- Un ISBN ne désigne plus jamais seul un exemplaire : même s'il n'y en a qu'un, il se confirme d'un clic.
- Une douchette réglée en Tab fonctionne comme en Entrée ; le même code lu deux fois de suite n'est compté qu'une fois.
- Un code déformé par une douchette en clavier américain est signalé, avec le code probable, sans être appliqué.
- Les raccourcis d'une lettre (P, R, N, G…) attendent un instant et se taisent pendant une lecture de douchette.

### Image

- Correctif de sécurité Debian appliqué à l'image de base épinglée : `zlib1g` en version
  `1:1.3.dfsg+really1.3.1-1+deb13u1` (trixie-security, CVE-2026-85091), exactement, et aucun autre paquet changé. Une
  règle des contrôles refuse désormais tout paquet Debian installé sans version exacte ou sans retrait des index d'apt.

### Points d'attention

- Après la mise à jour, lancer `biblyo db upgrade` : le service reste « non sain » tant que la base n'est pas migrée.
- Retour à la 1.1.0 possible en restaurant la sauvegarde « pré-migration » prise par `biblyo db upgrade`.
- Avant la première impression sur une planche, imprimer la feuille test sur papier ordinaire à 100 % et la poser sur
  la planche : les marges et espacements viennent de bases publiques, pas encore d'une mesure sur de vraies planches.
- Avant la première génération : `biblyo codes etat`, puis le préfixe retenu (`biblyo codes prefixe CSN`).
- Mise en service de la douchette et des étiquettes : guide `DOUCHETTE-ET-ETIQUETTES.md`, joint à la version.

## 1.1.0

**Enrichissement assisté, couvertures visibles, paramètres repensés.** Pour un bénévole : ouvrir un livre, cliquer sur
« Enrichir », voir les couvertures proposées, reconnaître son livre et compléter sa fiche en quelques clics, sans
risque de confondre une édition ou un tome.

Révision du schéma : **0013** (deux tables nouvelles pour l'enrichissement de la bibliothèque ; aucune table existante
modifiée). La mise à jour se fait à la main (`biblyo db upgrade`), après une sauvegarde vérifiée prise automatiquement.

### Enrichir un livre

- Un seul bouton, « Rechercher la couverture et les informations » : une seule recherche, à la BnF puis au Sudoc, tous
  niveaux compris (ISBN confirmé, titre et auteur, série et tome, titre et éditeur).
- Des cartes visuelles : la vraie couverture quand la source en a une, sinon « Pas d'image », jamais une illustration
  générique ni une vignette cassée ; une indication claire : « Même édition » (ISBN identique seulement), « Édition
  probable », « À vérifier », « Autre édition ». Le score reste dans « Détails techniques ».
- « Choisir cette proposition » : votre fiche et la proposition, information par information ; « Ajouter les
  informations manquantes » remplit seulement ce qui est vide, et demande « J'ai vérifié : c'est bien mon livre » hors
  même édition établie. L'ISBN, les auteurs, le résumé et la couverture ne sont jamais ajoutés d'office.
- « Ajouter seulement la couverture », « Ce n'est pas mon livre », « Voir les autres résultats ».
- Une couverture d'une autre édition est signalée « Autre édition — couverture à vérifier », jamais choisie seule ;
  jamais une intégrale ni un autre tome.
- Titres abrégés de bande dessinée reconnus (« Cerveau-choc » pour « Les Idées d'Achille Talon, cerveau-choc »),
  éditions concurrentes présentées côte à côte (« Du scénario à la réalisation », 1981 et 1990).
- Open Library, si une adresse de contact est renseignée : couvertures proposées une à une, jamais en lot.

### Enrichir la bibliothèque

- Bouton « Enrichir la bibliothèque » dans le catalogue : une recherche par édition (jamais par exemplaire), en
  arrière-plan, au rythme permis par chaque source ; pause, reprise, et reprise après un redémarrage.
- Tableau de travail : livres sans couverture, fiches incomplètes, correspondances fiables, couvertures annoncées, cas à
  vérifier, livres sans proposition.
- Validation par petits lots (25 au plus) des seules correspondances fiables ; rien n'est modifié sans validation, et
  chaque ajout s'annule depuis la fiche.

### Paramètres

- Sept rubriques : Ma bibliothèque, Catalogue et affichage, Enrichissement et couvertures, Prêts et lecteurs,
  Sauvegardes, Utilisateurs et permissions, Paramètres avancés ; chacune visible selon les droits du compte.
- Sources bibliographiques en cartes, avec « Tester » et un résultat en français courant ; cadences, délais et mémoire
  des réponses rangés dans « Réglages avancés ».

### Points d'attention

- Après la mise à jour, lancer `biblyo db upgrade` : le service reste « non sain » tant que la base n'est pas migrée.
- Retour à la 1.0.0 possible en restaurant la sauvegarde « pré-migration » prise par `biblyo db upgrade`.

## 1.0.0

**Première version stable de biblyO**, logiciel libre de gestion de bibliothèque auto-hébergé, en français, conçu pour
les petites bibliothèques associatives et installable sur un NAS Synology sans ligne de commande.

Code d'origine : `main@e3419c9` du dépôt de développement (privé), publié ici comme instantané audité, avec un
historique neuf. Révisions du schéma de la base : **0001 à 0012** ; une installation neuve les applique toutes par
`biblyo db upgrade`.

### Catalogue

- Notices à trois niveaux : œuvre, édition, exemplaire ; séries et tomes (y compris les tomes atypiques, gardés tels
  quels), cotes, collections, contributeurs et leurs rôles.
- Recherche plein texte, filtres, recherches enregistrées, contrôle des doublons.
- Couvertures téléversées, ou proposées par la BnF et Open Library, avec leur provenance, leurs conditions de
  réutilisation et un historique réversible.

### Rangement

- Sites, salles, meubles et étagères, plan de salle, capacité des étagères.
- Rangement à l'écran, par scan ou par lot, avec aperçu ; un exemplaire n'est « En place » (et prêtable) qu'après un
  rangement vérifié ; liste « À ranger » avec recherche et sélection en lot.
- Codes-barres attribués un par un ou en lot depuis la séquence, seulement où il en manque ; jamais réattribués.

### Lecteurs et prêts

- Lecteurs, familles et structures, responsables légaux des mineurs, cartes.
- Comptoir de prêt et de retour, par code-barres ou numéro d'inventaire ; renouvellements, retards, rappels ; règles
  par catégorie de lecteur.
- Confidentialité : coordonnées visibles selon les droits, export des données d'un lecteur.

### Enrichissement bibliographique

- BnF et Sudoc, avec propositions à accepter ou rejeter champ par champ, et ISBN proposés jamais tenus pour sûrs.
- Open Library désactivée tant qu'une adresse de contact n'est pas renseignée.

### Import et export

- Import d'un catalogue Excel (.xlsx) ou CSV : dépôt, correspondance des colonnes, **simulation intégrale sans
  écriture**, puis application en une seule transaction, après une sauvegarde vérifiée, réconciliée ligne par ligne.
  **Désactivée par défaut** sur toute instance.
- Export complet du catalogue (xlsx, CSV) et classeur au format d'origine d'un import, aller-retour vérifié cellule par
  cellule.

### Administration

- Paramètres : identité de la bibliothèque, logo, coordonnées, sauvegardes créées et vérifiées à l'écran, droits par
  rôle, contrôle de chaque réglage.
- Comptes et rôles (administration, bibliothécaire, bénévole, consultation), journal des opérations.
- Interface accessible (contrôles automatiques axe), thème clair et sombre, utilisable au téléphone.

### Installation et exploitation

- Image `ghcr.io/adsolutionpro/biblyo:1.0.0` (`linux/amd64`), construite de façon reproductible, analysée et éprouvée
  par une recette d'installation complète avant publication.
- `compose.yaml` prêt pour Synology Container Manager ; guides d'installation, de mise à jour, de sauvegarde et de
  restauration.
- Aucune migration ni donnée au démarrage, aucun compte prédéfini, aucun secret ; conteneur sans privilège, en lecture
  seule.

### Licence, droits et provenance

- Copyright © 2026 Adrien Zerbib (AD SOLUTION PRO). Logiciel libre sous licence **EUPL-1.2** (texte officiel dans
  `LICENSE`) ; répartition des droits dans `NOTICE`. Développé avec une assistance par IA (Claude Code), conçu, arbitré et validé par son titulaire.
- Audit d'indépendance (`docs/rapports/AUDIT-INDEPENDANCE-BIBLYO-V1.md`) : aucun code, gabarit, style ou texte repris
  d'une application antérieure ; contrôle automatique de reprise de code à chaque modification.
- Icônes Lucide 1.70.0 (ISC), polices Bricolage Grotesque, Manrope et JetBrains Mono (SIL OFL 1.1), htmx (0BSD),
  Alpine.js (MIT) : sous leurs propres licences (`THIRD_PARTY_NOTICES.md`). La liste des paquets Debian et Python de
  l'image est jointe à cette version, ainsi que la source exacte des paquets Debian (`sources-debian-1.0.0.tar`, et
  l'image `ghcr.io/adsolutionpro/biblyo:1.0.0-sources`).

### Points d'attention

- La base se crée et se migre à la main (`biblyo db upgrade`), depuis le terminal du conteneur.
- La restauration d'une sauvegarde se fait depuis ce terminal, suivie d'un redémarrage du conteneur.
- Image publiée pour les processeurs x86-64 (Intel, AMD).
