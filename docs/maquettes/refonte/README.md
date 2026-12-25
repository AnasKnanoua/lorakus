# Refonte de l'affichage : « Listes »

Ouvre [index.html](index.html) dans un navigateur. Toutes les données sont inventées. **Le propriétaire a choisi Listes le 2026-12-25 (D-AC)** ; Frise et Page restent ici pour mémoire.

- [criteres.md](criteres.md) : ce que cache l'application actuelle avec des données chargées, et les critères écrits avant de dessiner.
- [recherche.md](recherche.md) : ce que les applications connues ont en commun, et les polices.

| | **Listes (choisie)** | Frise | Page |
| --- | --- | --- | --- |
| Rappelle | Rappels et Réglages d'Apple | Google Agenda | ChatGPT, Things, Todoist |
| S'ouvre sur | Mes choses, avec la première chose à faire | La journée, heure par heure | Une page où écrire |
| Sépare par | Cartes blanches sur fond gris | Blocs de couleur sur une ligne de temps | Espace et traits fins |
| Police | Inter | Google Sans Flex | Figtree |
| Action | Bleu | Bleu | Noir (blanc en sombre) |

Commun aux trois : une barre du bas avec quatre mots, un seul bouton pour ajouter (il se déplace par appui long), une tâche écrite une seule fois par liste, une seule forme de date, le rouge réservé au retard et à la suppression, une feuille qui monte du bas pour ajouter.

**Écart avec les trois endroits validés (D-Z)** : la barre a quatre entrées. Noter est le bouton présent sur presque tous les écrans (dans Page, c'est aussi un onglet) ; Ma journée ou Discuter s'ajoute, parce qu'un lecteur neuf a trouvé Ma journée et les discussions trop cachées dans la première version. Dans une conversation, la barre s'efface pour laisser la place au champ.

## Découpage en PR

Une PR à la fois, dans cet ordre. Déploiement proposé seulement quand les pages principales sont toutes passées à Listes.

| PR | Ce qui change |
| --- | --- |
| 1. Bases | Couleurs, tailles (17, 15 et 13 px), listes, lignes, boutons, feuille qui monte du bas |
| 2. Navigation | Barre à quatre mots, Mes choses, Discuter, Réglages ; plus de menu latéral sur téléphone |
| 3. Noter | Le bouton déplaçable et la feuille d'ajout |
| 4. Ma journée | Cours en cours, retards en une ligne, suite, passé replié |
| 5. Cours | En retard, 7 prochains jours, plus tard |
| 6. Projets et Idées | Cartes avec l'avancement et la prochaine étape |
| 7. Calendriers, Révisions, Réglages | Mêmes composants ; Révisions change le moins possible |
| 8. Conversation | Champ, réponses, listes par date |
| 9. Ordinateur et nettoyage | Largeur, colonnes, restes de l'ancien affichage |

Les pages non dessinées (Mémoire, Notifications, Mes données, erreurs, pages vides) suivent les mêmes composants et les mêmes règles.

## Ce que la maquette montre et que le code ne doit pas simuler

- **L'heure prévue d'une tâche** (« À 15:45, après ton cours ») : le serveur ne la rend pas encore ; elle viendra de l'organisation de la journée.
- **Annuler une tâche terminée** : demande une petite PR du serveur, à part.
- **Masquer ou colorer un calendrier** : plus tard, donc aucune case ni couleur d'ici là.
- **Le bouton d'ajout** cache la dernière date dans Cours : chaque liste garde assez de place en bas. Il doit aussi se déplacer sans appui long, au clavier et au lecteur d'écran, et ne jamais couvrir la barre.
