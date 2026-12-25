# Refonte de l'affichage : ce que la recherche a montré

Faite le 2026-12-25. Aucune application n'a été ouverte : captures officielles, pages d'aide, articles datés. On reprend des habitudes et des mises en page, jamais un logo, une marque ou une illustration. Complète la [recherche précédente](../pr65/recherche-v2.md).

## Ce qui est commun

| Élément | Habitude | Repris |
| --- | --- | --- |
| Ajouter | Un seul « + » plein, en bas à droite ([Rappels](https://apps.apple.com/us/app/reminders/id1108187841), [Google Agenda](https://play.google.com/store/apps/details?id=com.google.android.calendar), TickTick, Things) | oui, avec un mot à côté |
| Tâche | Case ronde à gauche, titre à 17, détail gris à 15 | oui |
| Retard | Rouge sur la date seulement | oui |
| Titre de page | En haut à gauche : 34 en gras chez [Apple](https://developer.apple.com/design/human-interface-guidelines/typography), plus petit chez Google | oui, selon la direction |
| Séparation | Carte blanche sur fond gris, ou trait fin aligné sur le texte | une façon par direction |
| Agenda | Heures à gauche, une heure = 60 à 64 px (estimation), ligne rouge ou noire pour « maintenant » | oui (Frise) |
| Ajouter une chose | Une feuille monte du bas, le titre d'abord, le reste ensuite | oui |
| Conversation | Bulle à droite pour la personne, aucune pour l'IA, champ en pilule en bas | oui |
| Nouvelle conversation | En haut à droite **dans** la conversation (Claude, ChatGPT classique) ; l'avoir déplacée est la plainte principale contre la nouvelle version de ChatGPT (rapporté) | oui, plus un grand bouton dans la liste |
| Barre du bas | Présente chez 6 applications sur 12 ; [Apple](https://developer.apple.com/design/human-interface-guidelines/tab-bars) demande un mot sous chaque icône | oui, trois endroits avec leur mot |

Écart voulu : le bleu, le rouge et le gris publiés par Apple ont un contraste de 3,3 à 3,6 sur blanc. Ils sont foncés ici pour atteindre 4,5.

## Les polices

| Qui | Police | Utilisable ici ? |
| --- | --- | --- |
| Apple | San Francisco | Non : la licence la réserve aux maquettes d'applications pour ses appareils (copie archivée lue, pas la version du jour) |
| Google | Google Sans, Google Sans Flex | Oui, licence OFL, sur Google Fonts depuis fin 2025 |
| Samsung | One UI Sans, SamsungOne | Aucune licence libre trouvée |
| ChatGPT | Celle du téléphone | Sans objet |
| Claude | Polices maison | Non |
| Notion, Todoist, Things, Structured | Seul leur site a été vu | Sans objet |

- **Inter est déjà le bon choix pour ressembler à Apple.** Ce qui manque, ce sont les tailles : le code emploie `text-sm` (13 px) 154 fois et `text-base` (15 px) 51 fois, quand Apple écrit à 17. C'est un avis appuyé sur ce compte ; aucune étude trouvée ne sépare l'effet de la police de celui de la taille.
- Versions publiées depuis plus de 14 jours le 2026-12-25 : `@fontsource-variable/inter` 5.3.1, `@fontsource-variable/google-sans-flex` 5.3.5.
- `package.json` demande `^5.3.0` : la version exacte reste tenue par le fichier de verrouillage.

## Non vérifié

La vraie taille des textes dans les menus de ChatGPT et de Claude, les thèmes sombres réels d'Apple, et tout ce qui touche au vrai Galaxy S26 Ultra : clavier, couleurs, confort du pouce.
