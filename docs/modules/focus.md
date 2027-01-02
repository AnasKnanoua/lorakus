# Module Sergent (`focus`)

Le Sergent est le premier spécialiste réel de Lorakus (ADR 0025 et 0026). Il répond à « qu'est-ce que je dois faire aujourd'hui ? » et « qu'est-ce que je dois rendre ? » par un **rapport** calculé par des règles, que le Majordome (module `assistant`) reçoit avec la question. Le modèle répond en un seul appel, en citant les sources du rapport, sans relire la journée par un outil. Le module découpe aussi une tâche longue en étapes, avec une carte de confirmation.

Il n'a aucune table : il lit le planning du Core (tâches, agenda, journée donnée par l'utilisateur, plan proposé), sous la RLS de l'utilisateur, à travers la même vue que la page « Ma journée ».

## Ce que fait le module

- **`day_plan`** : la journée en cours. Faits, par ordre d'importance : **ce qui est à rendre aujourd'hui**, devoirs et examens d'abord, nommé aussi dans la première phrase du résumé (D-AO) ; ce qui ne tient plus et quoi faire ; « Date à préciser », les devoirs et examens sans date (D-AP) ; « En retard », en un seul fait, avant les heures (avec une dizaine de rendus le même jour, des devoirs sans date et plus assez de temps, il peut encore être coupé : le résumé garde le compte) ; « Toute la journée », les événements du calendrier sans heure ; « Bientôt », en un seul fait (devoirs et examens à 14 jours, le reste à 7 jours) ; la journée telle que l'utilisateur l'a dite, sinon celle que Lorakus propose ; si rien n'est possible aujourd'hui, par quoi commencer demain ; le plan et les créneaux horaires de l'agenda dans l'ordre du temps (les blocs d'une même tâche séparés par la seule pause sont regroupés ; un cours déjà fini passe à la fin) ; les durées supposées, en un seul fait. Le résumé commence par ce qui est à rendre aujourd'hui, ou « Aucun rendu prévu aujourd'hui. » s'il y a d'autres tâches, puis dit combien de travail est proposé, ce qui est en retard, supposé ou sans place.
- **`deadlines`** : à rendre aujourd'hui, puis les devoirs et examens sans date, puis tous les devoirs et examens à venir, **sans limite de date**, puis les retards, puis les autres échéances des sept prochains jours ; la durée est dite quand elle est connue.
- **Aucune question** (D-AD, 2026-12-25) : sans horaires donnés, le rapport donne la plage choisie par les règles du Core (ADR 0018) ; une tâche sans durée compte pour 1 h, et c'est dit. Un travail urgent qui ne tient plus passe avant le plan (« Attention », « Quoi faire »). Avant, le Sergent demandait « Quand comptes-tu travailler ? » : devoir choisir empêchait le propriétaire de s'y mettre.
- **Découper une tâche** (`focus.split_task`) : 2 à 8 étapes ordonnées, avec une durée par étape si elle est connue. Les étapes sont des sous-tâches du Core (`step_number` garde l'ordre) ; le planificateur les place à la place de la tâche, dans leur ordre, avec l'échéance et la priorité de la tâche.

Non couvert pour l'instant : le palier 3 du routage (petit appel au modèle quand c'est ambigu) ; le cache des rapports (inutile : un rapport se calcule en quelques millisecondes).

## Prendre les devants (P5, ADR 0042)

- **Règle** (`watch.py`, job `focus.deadline_watch` toutes les 10 minutes, un seul pour tous les utilisateurs qui ont le Sergent activé) : une tâche ouverte à rendre dans 3 jours ou moins (jour local du compte), sans étape terminée, donne **un** signal `focus.deadline_soon`. Clé : la tâche et son échéance (une échéance déplacée est une nouvelle cause). Une étape d'une tâche ne donne pas de signal : sa tâche suffit. **Un examen avec des séances de révision** (D-AQ) garde son rappel tant qu'il en manque une, même commencé.
- **Retrait** : tâche commencée (une étape terminée), repoussée au-delà de 3 jours, terminée ou supprimée ; module désactivé. La carte disparaît.
- **Textes**, écrits par le code : « À rendre dans 3 jours » ; « CSEC507 : rapport · jeudi 26 novembre 2026. Pas encore commencé. » ; pour la notification : « Toujours pas commencé : « … » est à rendre dans 3 jours (jeudi 26 novembre 2026). Il te faut environ 3 h. » Pour un examen avec des séances : « Examen dans 3 jours », « Il reste 2 séances de révision sur 4. » ; ce texte suit chaque séance faite (`reword`), sans nouvelle notification. Faits pour « Pourquoi ? » : tâche, échéance (source : Cours, Projets ou Tâches), avancement, durée estimée (« estimé » si c'est Lorakus qui l'a proposée), ou travail restant pour un examen avec des séances. Un examen corrigé en devoir reprend le texte ordinaire.
- **Ce que le Sergent ne fait pas** : il ne notifie jamais lui-même. La politique du Core montre une carte, puis une notification seulement si la carte n'a pas été vue (après 24 h, 3 h ou tout de suite selon l'urgence), à toute heure, même pendant un cours (scénario 4, ADR 0044, D-X).
- **Limite assumée** : sans découpage, Lorakus ne voit pas qu'une tâche est commencée. « OK » sur la carte, ou « Je commence » sur l'écran ouvert par la notification, suffit : ce rappel se tait (un retard, lui, sera signalé).

## Briefing du lendemain (P5, PR 53, scénario 3)

- **Quand** (`briefing.py`, job `focus.briefing` toutes les 15 minutes, un seul pour tous les utilisateurs du Sergent, fonction `core_users_with_module`) : dès que la plage de travail du jour est finie, celui du lendemain ; sinon (aucune plage donnée, jour sans travail), celui du jour en cours, dès minuit. Une plage seulement proposée ne compte pas ici : elle glisse avec l'heure. Une nuit de travail compte pour le jour où elle a commencé ; son briefing vaut jusqu'à la fin de la nuit.
- **Quoi**, par des règles, du point de vue du jour décrit : « Agenda » (journées entières puis créneaux, avec le lieu), « Ta journée » (plage et pauses, plan proposé, 4 créneaux au plus puis le compte, durées supposées ; sans plage donnée : celle que Lorakus propose, écrite « Proposé »), « Échéances » (du jour à J+3), « En retard » (dues avant ce jour-là, seulement s'il y en a). Six lignes au plus par liste, la suite comptée.
- **Vie** : une préparation du Core (ADR 0028), refaite à chaque passage tant qu'elle n'est pas lue (elle suit l'agenda et les tâches), figée une fois lue, expirée à la fin de son jour. Un seul briefing par jour. Elle ne sonne pas.

## Approche (programmation classique, ML ou LLM)

| Besoin | Choix | Pourquoi |
| --- | --- | --- |
| Contenu du rapport (plan, retards, échéances) | Règles (vue du jour du Core) | Exact, gratuit, en quelques millisecondes, reproductible ; le même plan que la page |
| Choisir les heures quand il n'en donne pas | Règles du Core (ADR 0018, D-AD) | Toujours la même proposition pour la même situation ; testable ; discutable |
| Reconnaître une question pour le Sergent | Mots-clés (palier 1), puis similarité avec des exemples par le modèle d'embeddings local (palier 2) | Aucun appel au modèle ; rien ne sort du serveur ; mesuré sur un jeu distinct |
| Proposer un découpage | LLM, dans l'appel déjà fait pour la réponse | Langage naturel ; le code vérifie tout et la carte attend le clic |
| Formuler la réponse | LLM | Le rapport est une donnée ; le modèle l'explique et cite ses sources |
| Briefing du lendemain | Règles sur la vue du jour du Core (même plan que Ma journée) | Gratuit, immédiat, chaque ligne vient de l'agenda ou d'une tâche ; un modèle ne ferait que reformuler |
| Rappeler une échéance proche | Règle (3 jours, aucune étape terminée), puis politique d'intervention du Core | Un seul rappel, explicable, sans appel au modèle : il part même si le fournisseur d'IA est coupé |
| Durée d'un devoir sans estimation | 1 h supposée, et dite | Pas assez de temps réels enregistrés (PR 49) pour estimer ; ML en P16 |

## Rapports

Chaque fait porte une source lisible et dit s'il est mesuré ou estimé :

| Fait | Source | Mesuré |
| --- | --- | --- |
| Ta journée | « Ta journée, telle que tu l'as dite » | oui |
| Journée proposée | « Plan calculé par Lorakus (règles) » | non : c'est une proposition |
| À rendre, retard, échéance, durée supposée | « Tâche « … » », ou « Devoir ou examen « … » » pour une tâche du module `academic` ; « Tes devoirs, tes examens et tes tâches » si le fait en regroupe plusieurs | oui |
| Créneau de l'agenda | « Agenda (calendrier importé) » | oui |
| Créneau proposé | « Plan calculé par Lorakus (règles) » | non : c'est une proposition |

Le rapport respecte le contrat (ADR 0026) : 3 phrases au plus, 10 faits au plus, 2 000 caractères. Un fait peut regrouper plusieurs tâches ; celles qui ne sont pas nommées sont comptées. Les faits sont ajoutés par ordre d'importance tant qu'il y a la place ; s'il en manque, le rapport est « partiel » et le résumé dit combien d'éléments ne sont pas détaillés. Un titre trop long est coupé. Heures dans le fuseau du compte, « (le lendemain) » après minuit.

Quand Lorakus propose la journée, le rapport porte aussi la carte à confirmer (`suggested_actions`), pour le code seulement : si le modèle l'annonce sans appeler l'outil, le chat l'affiche (ADR 0040).

## Routage

Mots-clés et exemples dans `lorakus_modules/focus/specialist.py`, écrits sur la partie `tuning` de `backend/tests/evals/sergent_routing.json`. La partie `measure` a été écrite avant eux et ne sert qu'à mesurer ; on ne retouche pas le profil en regardant ses erreurs. Objectif fixé avant mesure : 90 % de bonnes décisions sur `measure`, avec le vrai modèle (job de la CI).

**Façon de parler d'un étudiant (2027-01-02)** : 19 phrases ajoutées à `tuning`, dont 6 faux positifs à éviter. L'apostrophe courbe du téléphone (« aujourd’hui ») n'était pas lue : `fold` la ramène à la droite. Les mots ambigus ne comptent qu'avec ce qui les annonce : « mes contrôles », pas « contrôle de version » ; « j'ai un quiz », pas « fais-moi un quiz » ; « mon DS », pas « je suis ds le bus » ; « un devoir », pas « je vais devoir partir » ; « je sais pas quoi faire », pas « quoi faire à Istanbul ». Limites : « un contrôle technique » ou « le devoir de réserve » consultent le Sergent pour rien. Les mots viennent des demandes, pas de la partie `measure`, mais elle a été vue pendant ce travail : elle n'est plus tout à fait une mesure à l'aveugle.

Première mesure (2026-11-21, sans le vrai modèle) : mots-clés seuls, 22/22 sur `tuning` et 16/22 (0,727) sur `measure`. Le sens n'est consulté que si aucun mot-clé ne correspond ; son apport se lit dans le résumé du job de la CI. Une question mal routée n'est pas une erreur grave : sans rapport, le modèle lit la journée par l'outil du plan du jour (un appel de plus), et un rapport de trop ne coûte que quelques centaines de caractères dans le prompt.

## Outil du chat

| Outil | Risque | Effet |
| --- | --- | --- |
| `focus.split_task` | `write` | Carte « Découper « … » en 3 étapes : 1. … (30 min) / … / Total : 3 h 30 (estimation de Lorakus) / Durée prévue pour la tâche : 3 h / Échéance des étapes : … » ; le clic crée les étapes (provenance `conversation:<id>`) |

Ajouté à `CHAT_TOOLS` après revue (ADR 0040, amendement du 2026-11-21) ; proposé au modèle seulement si le module est activé. Refusés **avant toute carte** : tâche inconnue, terminée, déjà découpée, ou qui est elle-même une étape ; titres vides, invisibles ou en double (casse ignorée) ; moins de 2 ou plus de 8 étapes ; durée hors bornes ; champ inconnu.

## Sécurité

- Aucune table, aucune écriture hors de l'outil : le rapport est une lecture, sous la RLS de l'utilisateur (`open_transaction` du Core).
- Classe maximale des rapports : `personal`. Aucun fait `sensitive` ; le module ne voit ni la mémoire ni de données bancaires.
- Le rapport entre dans le prompt comme une donnée, dans un bloc qu'il ne peut pas refermer, chaque ligne passée par `inert()` (titres de tâches et de créneaux venus de calendriers externes). Corpus d'injections, position 8 : chaque attaque dans un créneau de l'agenda et un titre de tâche, face à un modèle qui obéit ; rien ne change sans clic.
- L'heure de la question est donnée par le Core (`SpecialistContext.now`) : le Sergent ne lit jamais l'horloge lui-même.

## Activer

Page des modules : « Sergent ». Désactivé, il n'est jamais consulté et son outil n'est pas proposé au modèle.

## Tests

`tests/unit/test_homework_first.py` et `tests/integration/test_homework_never_lost.py` (le devoir du soir, toujours dit en premier : neuf heures de la journée, retards, cours, projets, sans cours, et le parcours dicté, confirmé, demandé deux jours après), `tests/unit/test_sergent_reports.py` (rapports sans base : faits, sources, plage proposée, nuit, jour sans travail, rapport partiel, fuseau), `tests/integration/test_sergent.py` (scénario 1 de bout en bout : routage, rapport dans le prompt, un seul appel au modèle, trace ; plage proposée ; échéances ; module désactivé ; isolation entre utilisateurs ; spécialiste en panne ; découpage par carte, refus, ordre des étapes dans le plan, étapes closes avec le devoir), `tests/evals/test_sergent_routing.py` (routage mesuré), corpus d'injections (position 8), banc du vrai modèle (dont `homework_tonight_first`, ajouté le 2027-01-02 et pas encore joué par un vrai modèle).
