# Refonte de l'affichage : critères écrits avant de dessiner

Écrits le 2026-12-25, avant la première maquette. Ils ne changent plus après.

## Ce que montre l'application réelle, avec des données chargées

Vrai frontend, faux backend, données inventées mais nombreuses (3 retards, 5 tâches sans durée, 5 créneaux, 4 projets, 7 idées, 8 devoirs), 412 × 870 px. « Hauteur » : longueur de la page, en écrans.

| Page | La seule chose à regarder | Ce qui la cache | Hauteur |
| --- | --- | --- | --- |
| Accueil | Le champ où écrire | Rien, mais tout le reste est derrière une icône | 1 |
| Menu | Nouvelle conversation | Cinq destinations et les conversations dans le même style, quatre icônes sans mot en bas | 1,4 |
| Ma journée | Ce que je fais maintenant | Deux rappels, le briefing, un cadre et neuf titres de même poids passent avant ; « Compte rendu TP 3 » est écrit quatre fois ; « Organiser ma journée » n'est pas sur le premier écran | 3,7 |
| Cours | Le prochain devoir à rendre | Trois lignes de texte par devoir, date écrite deux fois (« lundi 16 novembre (il y a 2 jours) »), formulaire toujours ouvert | 1,8 |
| Projets | Le projet qui a besoin de moi | Sept idées et vingt et une icônes avant le premier projet, toutes les tâches dépliées, cinq boutons « Supprimer » ou poubelles par projet | 3,3 |
| Calendriers | Mes calendriers | Un formulaire plus grand que la liste, un texte coupé, une seule couleur pour tous | 1 |
| Conversation | La dernière réponse | L'ampoule flotte au-dessus du texte, le titre est coupé après sept lettres | 1,2 |

**Cause commune** : un seul fond, un seul bleu, quinze pixels presque partout et une graisse presque identique. Rien ne domine, donc il faut tout lire.

## Critères

| N° | Critère | Seuil |
| --- | --- | --- |
| 1 | Une chose dominante par écran | Un lecteur neuf la nomme en premier, sans aide |
| 2 | Action principale | Une seule, pleine, dans le tiers bas de l'écran ou toujours visible |
| 3 | Titres | Deux tailles au plus par écran (titre de page, titre de groupe) |
| 4 | Séparation | Par l'espace et le fond : l'écart entre deux groupes vaut au moins deux fois l'écart dans un groupe |
| 5 | Répétition | Une tâche apparaît une seule fois par écran |
| 6 | Texte d'explication permanent | Aucun |
| 7 | Détail d'une ligne | Un titre et une seule ligne de détail au plus |
| 8 | Date | Une seule forme (« lundi », « 25 nov. », « hier »), jamais deux |
| 9 | Rouge | Réservé au retard et à la suppression |
| 10 | Contraste | 4,5:1 au moins pour tout texte, clair et sombre |
| 11 | Cibles | 48 × 48 px au moins |
| 12 | Hauteur de Ma journée | 2 écrans au plus avec les mêmes données |
| 13 | Icône sans mot | Seulement les signes universels : retour, plus, fermer, micro, envoyer |
| 14 | Habitude | Chaque élément de navigation, de liste et d'ajout existe déjà, à la même place, dans au moins une application connue nommée |

## Essai par un lecteur qui n'a rien lu

Pour chaque écran : « Que regardes-tu en premier ? Que peux-tu faire ici ? Qu'est-ce qui te gêne ? » Une réponse qui ne nomme pas la chose voulue en premier est un échec, à corriger avant de publier.

## Résultat, mesuré après le dessin

Trois directions, 23 états chacune, clair à 412 × 870 px et sombre à 360 × 640 px, Chrome sans écran. Les seuils n'ont pas bougé.

| N° | Résultat |
| --- | --- |
| 1 | Deux lecteurs neufs successifs, sur images. Listes : la chose voulue nommée en premier partout, sauf Calendriers (la panne attire l'œil, ce qui est voulu). Frise : encore « trop de blocs » pour le second lecteur |
| 2 | Atteint en Frise. **En partie** ailleurs : « Je commence » est en haut sur l'accueil de Listes et sur Ma journée de Page ; l'onglet « Quoi faire » offre la même action au pouce |
| 3 à 9 | Relus à l'œil, écran par écran ; pas de mesure automatique |
| 10 | Aucun contraste sous 4,5:1 (axe, 138 états) ; le bouton inactif n'est pas compté |
| 11 | Aucune cible sous 48 px |
| 12 | Ma journée : 3,7 écrans avant ; 1,2 (Listes), 1,1 (Frise), 1,1 (Page) |
| 13 | Atteint pour ce qui se touche |
| 14 | Voir [recherche.md](recherche.md) |

Notes de clarté des lecteurs neufs : Listes 7,5 puis 7,5 ; Frise 7 puis 6 ; Page 6,5 puis 6,5. Les défauts « à corriger avant de montrer » du second ont été corrigés, sauf la carte « À faire en premier » demandée sur la Frise. Ce sont des lecteurs artificiels : seul l'avis du propriétaire compte. Rien n'a été essayé sur un vrai téléphone.
