# « La feuille », version 2 : critères fixés avant de dessiner

Écrits le 2026-12-25, avant la maquette v2. Le choix de « La feuille » (D-U) reste. Les seuils ne changent plus après la mesure ; un critère raté est noté raté.

## Point de départ : l'application d'aujourd'hui

Mesuré à 412 × 870 px, Chrome sans écran, vraie API, données inventées, branche `feat/what-next`. « Mots » : mots de l'interface visibles sans défiler, sans ce que l'utilisateur a écrit. « Icône seule » : bouton sans mot visible. « Petite cible » : moins de 48 × 48 px.

| Écran | Mots | Actions | Icônes seules | Petites cibles |
| --- | --- | --- | --- | --- |
| Accueil | 8 | 6 | 4 | 4 |
| Menu | 14 | 10 | 4 | 10 |
| Ma journée | 80 | 14 | 3 | 10 |
| Quoi faire ? | 20 | 7 | 3 | 3 |
| Cours | 47 | 15 | 6 | 11 |
| Projets | 33 | 22 | 18 | 21 |
| Mémoire | 21 | 8 | 4 | 6 |
| Calendriers | 47 | 6 | 3 | 5 |
| Révisions | 53 | 14 | 3 | 13 |
| Notifications | 110 | 3 | 3 | 2 |
| Mes données | 58 | 5 | 3 | 4 |
| Noter (bulle) | 15 | 3 | 1 | 2 |

L'accueil a peu de mots, mais il cache tout le reste derrière une icône : le nombre de mots seul ne suffit pas.

## Critères

| N° | Critère | Seuil | D'où il vient |
| --- | --- | --- | --- |
| 1 | Mots de l'interface visibles sur un écran principal | 25 au plus | Choix : bas de ce qui a été observé chez les concurrents |
| 2 | Mots de l'interface sur tout autre écran, réglages compris | 40 au plus | Choix |
| 3 | Mots en moyenne par écran, comparés à aujourd'hui | moitié moins au moins | Étude : Morkes et Nielsen, 1997 (sites web) |
| 4 | Destinations principales | 3, avec leur mot, toujours visibles (sauf clavier ouvert) | Étude : NN/g, 2016 (sites web) ; le nombre 3 est un choix |
| 5 | Action principale par écran | 1 au plus : un seul bouton plein | Convention |
| 6 | Icône seule | 0 | Convention (Material, Apple, NN/g) |
| 7 | Zone tactile | 48 × 48 px au moins | Convention (Material) |
| 8 | Hauteur de l'action principale | 60 px au moins, dans la moitié basse | Étude : Parhi, 2006 (hauteur) ; appui partiel (place) |
| 9 | Contraste | texte 4,5:1 au moins, 7:1 pour le texte courant ; bords et icônes utiles 3:1 | Norme WCAG |
| 10 | Taille du texte | 17 px pour lire, 14 px au minimum | Convention et choix |
| 11 | Couleur | elle a un sens (type, action), toujours doublé d'un mot | Convention, WCAG |
| 12 | Réglages | hors des trois destinations, à deux appuis | Choix |

## Essai par le propriétaire

Une chose à la fois, sans aide. Seule la première tentative compte. Les phrases évitent les mots des boutons.

1. « Ton prof de maths veut l'exercice 12 pour vendredi. Fais en sorte de ne pas l'oublier. »
2. « Tu as vingt minutes et aucune idée de ce qui presse. Lance-toi. »
3. « La semaine dernière, tu as pensé à une vidéo sur l'espace. Retrouve-la. »
4. « Ce soir et les autres soirs, tu préfères réviser à 21 h. »
5. « Ton compte rendu de réseaux est rendu. L'application doit le savoir. »

Réussite, fixée avant l'essai : 5 sur 5 sans aide, et un bon premier appui au moins 4 fois sur 5. On relève aussi le nombre d'appuis et le temps. Avec une seule personne, un échec prouve un vrai blocage ; une réussite ne prouve pas que ce serait facile pour quelqu'un d'autre.

## Résultat, mesuré après le dessin

Même outil et même taille d'écran que le point de départ, sur `v2.html` : 16 écrans, trois ambiances, à 412, 360 et 1 280 px. Les seuils ci-dessus n'ont pas bougé.

| N° | Résultat | Atteint |
| --- | --- | --- |
| 1 et 2 | de 8 à 20 mots par écran | oui |
| 3 | 27 mots avant, 13 après, en moyenne sur les sept écrans présents dans les deux (accueil, noter, quoi faire, devoirs, idées, révision, réglages) ; soit 52 % de moins | oui, de peu |
| 4 | trois, avec leur mot | oui |
| 5 | 1 bouton plein au plus | oui |
| 6 | 0, contre 5,6 en moyenne sur ces sept écrans | oui |
| 7 | 0 cible sous 48 px, contre 9,1 | oui |
| 8 | 64 px, en bas ; clavier ouvert, il remonte au-dessus du clavier | oui, sauf clavier ouvert |
| 9 | texte courant au-dessus de 7:1 sur le fond uni ; au pire 6,4:1 sur le halo et 5,4:1 sur les boutons secondaires (Lagon) ; axe sans violation | 4,5:1 oui, 7:1 non partout |
| 10 | 17 px ; 15 px dans la barre du bas | oui |
| 11 | une couleur par type, toujours avec son mot | oui |
| 12 | Mes choses, puis Réglages | oui |

- **L'accueil gagne des mots** (8 avant, 13 après) : ce sont les noms des destinations, cachées jusqu'ici.
- Pas encore dessinés, donc pas comptés : Mémoire, Calendriers, Notifications, Mes données, la conversation et la version ordinateur.
- Les cinq missions sont faisables de bout en bout (jouées par un programme). Cela ne dit pas si elles sont faciles : seul l'essai du propriétaire le dira.
- **Essai du propriétaire, 2026-12-25** : « Oui, sans me perdre ». Pas de résultat chiffré, donc le critère « 5 sur 5 et bon premier appui 4 fois sur 5 » n'est ni prouvé ni réfuté.
- Non mesuré sur un vrai téléphone : le clavier, la taille réelle des boutons, les couleurs de l'écran.
