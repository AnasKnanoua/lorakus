# ADR-0018 — Tâches et agenda dans le Core

- **Statut** : Validé (2026-11-18, décision D-F)
- **Date** : 2026-11-08
- **Revue prévue** : Fin de la phase 5 (briefing et contexte branchés), ou avant toute ouverture commerciale

## Contexte

academic, projects et fitness créent des tâches et des créneaux ; le briefing et le planificateur ont besoin d'une vue unique.

## Décision

Proposé : service planning du Core (tâches génériques avec owner_module et ref, créneaux d'agenda, planificateur déterministe de journée et de semaine). Les modules métier restent minces et créent des tâches via le port.

## Alternatives rejetées

Module tasks dont les autres dépendent (dépendances entre modules) ; tâches par module (fusion coûteuse, conflits invisibles).

## Conséquences

Le Core gagne un domaine métier stable ; academic et projects deviennent plus simples.


## Amendement du 2026-11-18 : validation (D-F) et règles de mise en œuvre

Validé par le propriétaire avec le découpage de la phase 4 (`ROADMAP.md`). Raisons : les tâches et l'agenda sont lus par plusieurs modules (`academic`, `projects`, `calendars`, `focus`, puis `fitness`) et par des services du Core (`context` et heures calmes en P5, briefing) ; le Core n'importe jamais un module, et un module `tasks` dont les autres dépendraient est interdit par `MODULE_SYSTEM.md`. La mémoire suit déjà ce modèle : service du Core, outils du chat dans `assistant`.

Règles :

1. **Générique.** `planning` ne connaît ni devoir, ni coefficient, ni projet : une tâche porte `owner_module` et `owner_ref` (nuls pour une tâche personnelle), et le module propriétaire garde le sens métier dans ses tables. Une tâche d'un module ne se modifie que par ce module (port `Tasks`) ou par l'utilisateur ; quand l'utilisateur la termine, l'événement `planning.task_completed` prévient le module.
2. **Le temps.** Tout instant est stocké en UTC (`timestamptz`). Le fuseau de l'utilisateur est un réglage de son compte (nom IANA, par exemple `Europe/Istanbul`), seul utilisé pour dire « aujourd'hui », placer un créneau ou donner l'heure au modèle ; jamais le fuseau du serveur. L'interface envoie le fuseau du navigateur ; s'il diffère du réglage, elle propose de le changer, sans changement silencieux (un job de nuit n'a pas de navigateur : le réglage doit rester la seule vérité). Une échéance « pour vendredi » est une date locale, rendue en fin de journée dans le fuseau de l'utilisateur.
3. **L'agenda reste simple.** Il ne contient que des créneaux concrets, sans règle de répétition : `calendars` déplie les récurrences des fichiers ICS (RRULE, EXDATE, RECURRENCE-ID) sur une fenêtre glissante et remplace les créneaux de sa source de façon idempotente. Toute la complexité des récurrences reste dans ce module.
4. **Le planificateur est déterministe et propose.** Le plan du jour est calculé à la demande à partir de l'agenda, des tâches et des préférences confirmées ; il n'écrit jamais dans l'agenda et n'appelle aucun LLM. Aucune tâche planifiée par utilisateur (`MODULE_SYSTEM.md` §11).

Mise en œuvre (PR 44) : tables `core_account_settings`, `core_tasks` et `core_agenda_entries` (migration 0013, RLS forcée, contraintes écrites pour ne jamais valoir NULL) ; fonctions dans la transaction de l'appelant (une carte de confirmation crée la tâche dans la même transaction que sa décision) ; ports `ModuleTasks` et `ModuleAgenda`. L'événement `planning.task_completed` arrive avec son premier consommateur, `academic` (PR 46) : aucun mécanisme sans consommateur.

## Amendement du 2026-11-20 (PR 46) : l'événement `planning.task_completed`

Arrivé avec son premier consommateur, le module `academic`.

1. **Quand.** Publié par `complete_task` (l'utilisateur termine une tâche, aujourd'hui par la carte du chat) **seulement si la tâche appartient à un module**, dans la transaction qui la termine (outbox) : pas d'événement sans tâche terminée, pas de tâche terminée sans événement. Une tâche personnelle n'a personne à prévenir. Un module qui termine lui-même sa tâche (`ModuleTasks.complete`) n'en reçoit pas : il le sait déjà, et un événement en retour ferait une boucle.
2. **Charge utile.** `task_id`, `owner_module`, `owner_ref` : des identifiants seulement.
3. **Chaque consommateur filtre et revérifie.** Tous les modules abonnés reçoivent l'événement : chacun ignore ceux dont `owner_module` n'est pas le sien, puis relit la tâche par son port avant d'agir (elle doit exister, lui appartenir et être terminée). L'événement est un signal, pas une preuve : rejoué (livraison au moins une fois), forgé par un autre utilisateur ou arrivé en retard, il ne change rien à tort.
4. **Module désactivé.** Le handler agit quand même : désactiver un module ne supprime pas ses données, qui doivent rester justes au retour.

Déplacé à cette occasion : l'écriture des dates en français (`french_date`, `relative_day`, `duration`) passe du module `assistant` au Core (`lorakus/core/account/dates.py`), pour que la carte d'un autre module donne la date exactement comme celles des tâches sans importer un module (interdit).

Tests : `tests/integration/test_academic.py` (événement de bout en bout avec le relais du worker, tâche personnelle sans événement, événements faux, rejoués, d'un autre module ou d'un autre utilisateur).

## Amendement du 2026-11-20 (PR 47) : le planificateur de journée

Le planificateur (`lorakus/core/planning/planner.py`) est un ensemble de fonctions pures : elles reçoivent l'instant présent, le fuseau du compte, les créneaux du jour et les tâches ouvertes, et rendent un plan. Aucune base, aucun réseau, aucun LLM. Le plan est recalculé à chaque lecture (`today.py`, route `GET /api/v1/planning/today`) et n'est écrit nulle part : la route ouvre sa transaction en lecture seule, si bien que PostgreSQL lui-même refuserait une écriture.

Règles, dans l'ordre :

1. **Fenêtre de travail** : de 8 h à 22 h, heure du compte, à partir de maintenant (arrondi au quart d'heure suivant). Après 22 h, plus de plan pour ce jour.
2. **Créneaux libres** : la fenêtre moins les créneaux horaires de l'agenda, fusionnés s'ils se chevauchent ou se touchent. Une journée entière n'occupe pas d'heures. Un trou de moins de 15 minutes n'est pas un créneau.
3. **Tâches retenues** : les tâches ouvertes sans sous-tâche ouverte. Une sous-tâche sans échéance prend celle de sa tâche.
4. **Ordre** : échéance la plus proche d'abord (les retards sont donc en tête), tâches sans échéance à la fin ; puis priorité haute d'abord ; puis la plus courte ; puis la plus ancienne ; enfin l'identifiant, pour qu'un même état donne toujours le même plan.
5. **Durée** : la durée estimée, sinon 30 minutes, signalées « durée supposée ».
6. **Placement** : chaque tâche, dans l'ordre, prend le premier temps libre. Un bloc dure 2 h au plus et 30 minutes au moins, sauf s'il termine la tâche ; 15 minutes de pause suivent chaque bloc ; une tâche trop longue pour un créneau continue dans le suivant.
7. **Plafond** : 6 h de travail proposées par jour. Ce qui ne tient pas est rendu avec le temps restant (« Pas de place aujourd'hui »), jamais caché.

Ces nombres sont des constantes : la PR 50 en fera des préférences confirmées (plage de travail, heure limite, jours sans travail). Limites connues, voulues pour l'instant : le plan ne regarde que le jour même (pas de répartition sur la semaine) ; il ne tient pas compte des trajets ni de l'énergie ; une tâche lointaine est proposée dès qu'il reste de la place.

Tests : `tests/unit/test_planner.py` (chaque règle, puis 60 journées tirées au hasard à graine fixe : jamais deux blocs en même temps, jamais pendant un créneau de l'agenda, toujours la pause, jamais plus de 6 h, aucune minute perdue ni inventée), `tests/integration/test_today.py` (fuseau du compte, RLS, lecture seule, scénario 2).

## Amendement du 2026-11-20 (PR 48) : préférences de planification

Retour d'usage le jour de la PR 47 : le plan ignore les repas et les horaires réels de la personne. Les préférences, prévues en fin de phase (PR 50), passent avant le Sergent, qui résume un plan : autant qu'il soit juste.

1. **Catalogue fermé** (`lorakus/core/planning/preferences.py`, table `core_planning_preferences`, migration 0014, RLS forcée) : `work_start` et `work_end` (bornes de la journée de travail, 8 h et 22 h par défaut), `lunch` et `dinner` (plages de repas, aucune par défaut), `rest_days` (jours sans travail, aucun), `daily_cap` (travail proposé par jour, 6 h). Chaque valeur est typée et bornée : un repas dure de 15 minutes à 3 heures, la journée de travail au moins une heure, le plafond de 30 minutes à 12 heures, et jamais sept jours sans travail. Aucun texte libre.
2. **Confirmation par carte, pas par la mémoire.** La roadmap prévoyait des préférences « proposées par la mémoire » (analyse quelques minutes après la conversation, confirmation dans `/memoire`). Décision : une **carte de confirmation dans le chat** (ADR 0040), outils `assistant.set_preference` et `assistant.clear_preference`. Raisons : la confirmation est immédiate, au moment où la personne le dit ; la valeur est validée par le code avant la carte ; la carte montre la valeur proposée et la valeur actuelle ; aucun nouveau schéma d'extraction à évaluer. La règle de l'ADR 0039 est respectée : rien n'est retenu sans confirmation. L'extraction par la mémoire pourra s'y ajouter plus tard comme second producteur, sans changer le stockage ni le planificateur.
3. **Lecture tolérante.** Une ligne dont la valeur ne se lit plus est ignorée ; si l'ensemble est incohérent, tous les défauts s'appliquent : le planificateur ne tombe jamais à cause d'une préférence.
4. **Effet sur le plan** : fenêtre de travail tirée des bornes ; repas ajoutés au temps occupé et montrés dans le déroulé ; aucun plan un jour sans travail (les échéances restent visibles) ; plafond du jour.
5. **Page « Ma journée »** : section « Mes préférences » (les six, confirmées ou par défaut), où l'on peut en retirer une ; `GET /api/v1/planning/preferences`, `DELETE /api/v1/planning/preferences/{key}`. Les régler se fait en le disant à Lorakus.

Non couvert : les activités récurrentes (sport, trajets) sont des créneaux d'agenda, pas des préférences ; les préférences par jour de la semaine (déjeuner plus tard le vendredi) attendront un besoin réel.

Tests : `tests/unit/test_preference_catalogue.py`, `tests/unit/test_planner.py` (préférences), `tests/integration/test_planning_preferences.py` (service sous RLS, lignes illisibles, cartes, routes, scénario 6), corpus d'injections (position 7), banc (3 cas).

## Amendement du 2026-11-21 (PR 49) : le cadre du jour remplace les préférences fixes

Retour d'usage de la PR 48, le jour même : des horaires fixes ne décrivent pas la vie du propriétaire. Il mange à 18 h un jour, à 22 h le lendemain, une fois ou pas du tout ; il fait des nuits blanches ; il ne se lève pas à 8 h. Un planificateur qui suppose des heures place du travail quand il dort et rend le plan faux, donc inutile. L'amendement de la PR 48 est remplacé :

1. **Aucune heure supposée.** Le planificateur ne lit plus de bornes par défaut : sans cadre pour le jour, aucun créneau n'est proposé. La page dit ce qui est à faire et pour quand, et propose d'en parler à Lorakus.
2. **Cadre du jour** (`lorakus/core/planning/days.py`, table `core_planning_days`, migration 0015, RLS forcée) : pour UN jour local, soit « pas de travail », soit une plage de travail et ses pauses (repas, pause, sport, autre). La plage commence le jour dit dans le fuseau du compte ; une fin plus tôt que le début tombe le lendemain (« de 22 h à 4 h ») ; de 30 minutes à 20 heures. Une pause tient dans la plage, de 10 minutes à 4 heures, 6 au plus. Les heures sont converties en instants UTC une fois pour toutes. Il se donne en conversation, confirmé par une carte (`assistant.set_day`) ; il s'efface depuis la page (`DELETE /api/v1/planning/days/{day}`).
3. **Journée en cours.** Tant que la plage de la veille n'est pas finie, la journée en cours est celle de la veille : à 2 h du matin pendant une nuit de travail, « aujourd'hui » et la page parlent de la nuit commencée la veille.
4. **Durées.** Une tâche sans durée n'est plus placée avec 30 minutes supposées : elle est rendue « à estimer ». Lorakus demande la durée, ou propose son estimation si on la lui demande ; la carte (`assistant.set_estimate`) dit laquelle des deux. `core_tasks.estimate_source` garde l'origine (`user` ou `assistant`). Une tâche d'un module garde la même durée que son objet : l'événement `planning.task_estimated` prévient le module (academic met à jour l'évaluation).
5. **Temps réel.** À la fin d'une tâche, le temps réellement passé peut être donné (carte du chat, fenêtre de la page Cours) : `core_tasks.actual_minutes`. Avec l'origine des estimations, il permettra de mesurer l'écart entre prévu et réel. Aucune prédiction n'est faite avant d'avoir des données : c'est le préalable d'un éventuel modèle (P16), pas un modèle.
6. **Plus de plafond caché.** Les 6 h par jour disparaissent : la plage dite par l'utilisateur est la seule limite.
7. **Ce que fait le modèle, ce que fait le code.** Le modèle comprend la phrase (« je bosse de 15 h à 3 h, je mange vers 22 h ») et l'explique ensuite (le matin, l'après-midi) ; il lit le plan par `assistant.plan_today`. Le code valide le cadre, écrit la carte et calcule le plan. Le modèle ne place jamais un créneau lui-même.

La table `core_planning_preferences` est supprimée par la migration 0015, avec l'accord du propriétaire (elle ne contenait que des essais). Le retour arrière la recrée vide.

## Amendement du 2026-11-21 (PR 50) : étapes d'une tâche

- **Rang des étapes** : `core_tasks.step_number` (migration 0016), seulement pour une sous-tâche (1 à 20). Le découpage du Sergent (`focus.split_task`) crée les étapes dans une même transaction : leur date de création ne dit pas leur ordre, le rang si.
- **Planificateur** : une tâche qui a été découpée n'est plus placée elle-même, même quand toutes ses étapes sont faites (il reste à la marquer terminée, pas à refaire tout le travail) ; les étapes d'une tâche restent ensemble, dans leur ordre, avec l'échéance et la priorité de la tâche quand elles n'en ont pas.
- **Fin d'une tâche de module** : `ModuleTasks.complete` termine aussi ses étapes encore ouvertes, comme `complete_task` le fait déjà quand l'utilisateur termine une tâche. Sans cela, finir un devoir découpé depuis la page Cours aurait laissé ses étapes au planning.
- `TaskView.subtasks` : toutes les sous-tâches, terminées comprises, à côté de `open_subtasks`.

## Amendement du 2026-11-21 (PR 51) : lecture groupée

`ModuleTasks.many(session, refs)` : les tâches d'un module pour une liste de références, en une requête (dictionnaire référence → `TaskView`, références inconnues absentes). La page Projets lit l'échéance et la durée de toutes les tâches de tous les projets sans une requête par tâche ; ces deux informations restent sur la tâche du planning, jamais recopiées dans le module.

## Amendement du 2026-12-25 (D-AD) : Lorakus propose les heures de travail

Retour d'usage : « Organise ma journée » recevait « quand comptes-tu travailler ce soir ou demain ? ». Le propriétaire : « Je vais jamais choisir quand est-ce que je veux travailler. Si je dois choisir, je ne travaille jamais. » Le point 1 de l'amendement de la PR 49 (« aucune heure supposée ») et son point 4 (tâche sans durée jamais placée) sont remplacés : **sans horaires donnés, Lorakus en choisit, le montre comme une proposition, et on en discute**.

**Proposée ou donnée.** Une plage *donnée* est dite par l'utilisateur et confirmée par une carte (`core_planning_days`). Une plage *proposée* (`DayFrame.proposed`) est calculée à chaque lecture par `lorakus/core/planning/proposal.py`, des fonctions pures : ni base, ni réseau, ni modèle (D-M). Elle n'est jamais enregistrée (`set_frame` la refuse) ; aucune migration. Le planificateur la remplit comme une plage donnée : confirmer la carte garde donc le même plan.

Règles de la proposition :

1. **Heures** : de 10 h à 22 h ; rien ne commence après 21 h. Début au premier moment libre, 10 minutes après maintenant au plus tôt (arrondi au quart d'heure) et 30 minutes après un créneau de l'agenda. La plage finit avec le dernier travail placé.
2. **Repas** : 12 h 30 – 13 h 30 et 19 h 30 – 20 h 30 restent libres.
3. **Quantité : aucun plafond.** Elle vient de ce qu'il y a à faire et du temps libre réel : agenda, repas et pauses sont les seules bornes. Peu de tâches font une journée courte, beaucoup une journée longue, projets sans échéance compris ; ce qui est déjà fini n'est retiré de rien. Une première version proposait 2 h par jour, 6 h au plus. Le propriétaire l'a refusée le jour même : « Il faut pas qu'il se freine avec le 2 heures par jour », car certains jours il travaille vingt heures sur ses projets, d'autres presque pas. Un nombre choisi par nous serait faux presque tous les jours, et cacherait du travail faisable. C'est l'ordre qui fait le tri, pas un plafond : la première action reste évidente (dite d'abord dans la phrase et dans le chat), même si le plan est long ; « moins » raccourcit la journée quand il le veut.
4. **Trop tard, ou agenda plein** : rien aujourd'hui, et le plan du lendemain est donné (« Demain, commence à 10 h par « … » »).
5. **Sauf s'il le demande lui-même** (le chat, pas la page) : il est disponible, donc le plan commence maintenant et peut durer trois heures, même après minuit. Commencé après 21 h ou avant 6 h, il dit en une phrase que demain est possible aussi. Sa plage du jour déjà finie ne l'arrête pas non plus ; les horaires qu'il a donnés pour demain, si. Un plan qui commence après minuit a la carte du lendemain, sauf si elle remplaçait des horaires qu'il a donnés.
6. **Sauf si l'échéance l'impose** : ce qui est à rendre aujourd'hui, ou demain sans pouvoir y tenir, élargit les heures (8 h à minuit, sans la demi-heure de repos), pour ce travail seulement.
7. **Ce que l'utilisateur dit l'emporte** : une plage donnée remplace toute proposition ; « pas avant 18 h », « pas après 20 h », « moins » (`Wishes`) remplacent les nombres ci-dessus. S'il discute une plage qu'il a donnée, le reste de cette plage tient : « moins » reste dans ses heures et ses pauses, et ne rouvre pas un jour sans travail ; une nouvelle heure dite le fait. Une plage donnée et finie n'est pas prolongée, sauf pour ce qui est à rendre le jour même.

Règles du planificateur changées, pour toutes les plages :

- **Blocs d'une heure** au plus (2 h avant), avec 15 minutes de pause : un bloc plus court se commence plus facilement.
- **Durée absente : 1 h supposée**, et dite partout. C'est déjà l'hypothèse des rappels (ADR 0044) ; la constante est la même (`ASSUMED_MINUTES`).
- **D'abord ce qui risque de ne pas être prêt à temps, puis les retards, puis le reste** (ordre **remplacé le 2027-01-02**, dernier amendement) : quand les retards ne laissent pas leur place aux échéances à venir, passent devant ce qui est à rendre ce jour-là ou le lendemain, en entier, et la part du jour des autres (travail à rendre d'ici là, divisé par les jours qui restent). Vingt retards ne prennent donc jamais la place d'une échéance proche. Quand tout tient, les retards restent en tête.

**Rien d'urgent ne disparaît en silence.** Si un travail à rendre ce jour-là ou le lendemain ne tient plus, même de 8 h à minuit, une phrase le dit avec le temps en trop et quoi faire (`warn`) : page, chat, briefing et rapport du Sergent. Une échéance s'arrête à minuit : le travail placé après, dans une nuit, est compté comme « de trop ». Un jour déclaré sans travail est son choix : aucune alerte. Le reste attend son jour ; seul le chat peut le mentionner. Quand rien n'est proposé aujourd'hui, l'API rend aussi le plan de demain (`tomorrow`), avec son cadre donné ou proposé.

**« Plus tard » ne lit que la plage donnée** (`core/signals/later.py`), comme la journée en cours et le jour du briefing. Une proposition glisse avec l'heure et n'engage personne : retenir une notification à cause d'elle ferait dépendre un rappel d'heures que l'utilisateur n'a jamais acceptées. Confirmée, elle devient une plage donnée et compte.

**Écarté** : un modèle de langage pour choisir les heures (non reproductible, non testable) ; l'apprentissage de ses heures réelles (trop peu de données, « Idées » de `ROADMAP.md`) ; enregistrer la proposition sans carte (ADR 0040) ; un plafond (ci-dessus) ; retirer du temps proposé ce qui est déjà fini dans la journée.

**Limites connues** : tant que la carte n'est pas confirmée, la proposition glisse avec l'heure. Sur la page, elle s'arrête à minuit. À 8 h, la page propose 10 h et le chat maintenant : il l'a demandé. 30 minutes de travail au moins. Les trajets ne sont pas comptés. 10 h, 22 h et les repas sont des choix de départ, pas des mesures de ses habitudes.

## Amendement du 2026-12-25 (D-AC) : le cours ou le projet d'une tâche

`GET /planning/today` donne pour chaque tâche `group` : l'identifiant et le nom de son cours ou de son projet. Le Core ne les connaît pas : il les demande au module propriétaire, par une fonction facultative de son manifeste (`task_groups`, `core/planning/groups.py`), sous la RLS et seulement si le module est actif. Une étape a le groupe de sa tâche, si celle-ci est parmi les 200 tâches lues (`MAX_LIST`). `academic` et `projects` la fournissent. Une erreur dans cette lecture fait échouer la page, comme toute autre lecture de la journée : même base, même transaction.

**Écarté** : couper le titre au premier « : » (un nom peut en contenir, et un cours et un projet peuvent porter le même) ; recopier le nom dans `core_tasks` (une migration, et une copie à tenir à jour).

## Amendement du 2026-12-30 (D-AH) : rouvrir une tâche terminée

`POST /api/v1/planning/tasks/{id}/reopen` et `ModuleTasks.reopen` remettent à faire une tâche terminée. Aucune migration.

| Ce qui revient | Ce qui ne revient pas |
| --- | --- |
| La tâche, son échéance, sa durée estimée | Le temps passé saisi (redemandé à la vraie fin) |
| Ses étapes terminées **au même instant** qu'elle, donc avec elle | Ses étapes finies avant : elles restent faites |
| Le devoir ou l'étape de projet, et son projet s'il était terminé | L'ancienne date d'activité du projet |
| Son rappel, s'il est encore dû (ADR 0044) | Une carte fermée ; la notification d'un rappel repoussé, si la veille est passée entre-temps |

- **Refus**, avec une phrase montrée telle quelle : une étape dont la tâche est terminée ; la même tâche recréée entre-temps ; plus de tâches ouvertes que la limite, étapes comprises. Le contrôle est le même avant la carte et au clic.
- **Module prévenu** par `planning.task_reopened`, dans la même transaction, comme pour la fin. Le module relit le planning : une fin et un retour livrés ensemble, dans n'importe quel ordre, donnent l'état du planning. Pour cela, le module verrouille sa ligne **avant** de lire la tâche (corrigé aussi pour `planning.task_completed`).
- **Hors de la page du module** (chat, Ma journée), le module suit sans revérifier ses propres limites ni ses doublons : la tâche est déjà rouverte, la cacher serait pire.
- **Verrous** : la tâche d'une étape avant l'étape. Sinon, terminer la tâche pendant qu'une étape rouvre laisserait une étape ouverte sous une tâche terminée.
- **Journal** : `planning.task_reopen`, identifiant seulement. La fin et le retour y restent tous les deux.
- `ModuleTasks.retitle` change le titre seul, tâche terminée comprise : le nom d'un projet est dans le titre de ses tâches.

**Écarté** : une colonne « terminée avec » (l'heure commune suffit) ; un délai pour annuler.

## Amendement du 2027-01-02 (D-AO) : ce qui est à rendre ce jour-là passe avant les retards

Retour d'usage : un devoir à rendre le soir manquait à « j'ai quoi à faire aujourd'hui ». Dans le plan, trois vieux retards passaient devant lui dès que tout semblait tenir dans la journée.

**Ordre du planificateur, pour toutes les plages** (remplace « quand tout tient, les retards restent en tête ») :

1. **ce qui est à rendre le jour du plan**, toujours, retards ou non ;
2. ce qui est à rendre le lendemain, en entier, et la part du jour des autres échéances, **seulement** si les retards ne leur laissent pas leur place ;
3. les retards, puis les autres échéances, puis ce qui n'en a pas.

Raison : un devoir de ce soir peut encore être rendu à temps, et ne le pourra plus demain ; un vieux retard, lui, est déjà en retard. « Tout tient » est d'ailleurs fragile : une durée absente compte pour 1 h, et une journée prévue glisse.

Le jour est celui du **plan**, pas celui de la lecture : dans le plan de demain, c'est ce qui est à rendre demain qui passe devant. « Quoi faire ? » suit la même règle, même pour ce qui n'a pas de place dans le plan (ADR 0044) : ses écrans et la proposition du temps libre ne disent donc pas autre chose.

**Écarté** : mettre aussi devant ce qui est à rendre demain (les retards n'avanceraient plus jamais, alors que la règle 2 protège déjà cette échéance quand la place manque).

**Limite** : si Anas laisse un retard traîner et a chaque jour quelque chose à rendre, ce retard passe toujours en second. Il reste compté et nommé.

## Amendement du 2027-01-02 (D-AQ) : les révisions d'un examen se répartissent jusqu'à la veille

**Défaut** : un examen comptait pour une seule tâche d'1 h, rappelée trois jours avant. Anas veut réviser plusieurs jours ou semaines à l'avance, sans qu'on lui demande quand.

**Les séances sont des étapes de la tâche de l'examen**, sans date propre. Le Core garde un seul fait de plus, `core_tasks.spread_from` : le premier jour de la répartition. `core/planning/spread.py`, des fonctions pures, calcule le reste à chaque lecture.

- **Jours visés** : une séance tous les deux jours, **la dernière toujours la veille**. 2 séances : 3 jours avant et la veille ; 4 : 7, 5, 3 et 1 ; 8 : 15, 13, 11, 9, 7, 5, 3 et 1. Moins de temps : plus serré, puis plusieurs le même jour.
- **Part du jour** : les séances visées jusqu'à ce jour, moins celles déjà faites. Au plus le reste divisé par les jours qui restent : une semaine sans rien se rattrape à deux par jour, pas en une journée.
- **Manquée** : elle reste à faire le lendemain, **jamais « en retard »**. **Faite en avance** : la suivante saute son jour, jamais la dernière.
- **Le jour même** : une au plus, pour relire. Après l'examen : plus rien.
- **Nouvelle date ou nouvelle durée** : le premier jour est recalculé, ce qui est fait le reste.
- **Les heures** restent celles du planificateur, dans le temps libre. Ce qui est à rendre ce jour-là passe devant ; de vieux retards ne prennent pas la place des séances du jour.
- L'urgence compte les séances qui restent, pas la durée entière de l'examen. Le jour de l'examen, ce qui est à rendre ce jour-là passe avant une séance qui reste.
- La limite de 200 tâches lues ne coupe jamais les étapes d'une tâche lue : il en manquerait dans le plan sans que rien ne le dise.
- « C'est l'heure » et « Quoi faire ? » ne parlent que des séances du jour ; le soir, du plan de demain. Le rappel des trois jours reste tant qu'il en manque une.

**Combien** (`academic/sessions.py`) : la durée qu'Anas donne, en séances d'1 h ; sinon, d'après le titre, 2 pour un quiz ou une interro, 8 pour un partiel ou un final, 4 pour le reste. **C'est un choix, pas une mesure** : aucune donnée ne le justifie encore, et donner une durée à l'examen le corrige. Le coefficient ne sert pas : son échelle change d'un cours à l'autre.

**Approches comparées** : des règles suffisent et se vérifient jour par jour ; un modèle appris n'a aucune donnée ; un modèle de langage n'a pas à décider d'un calendrier (D-M).

**Écarté** :

- une date par séance : chaque séance manquée deviendrait un retard, et tout changement les réécrirait ;
- « reste divisé par les jours qui restent, arrondi au-dessus » seul : une séance chaque jour dès le début, tout fini trop tôt, et rien les derniers jours ;
- des séances pour un devoir : il a déjà ses étapes, s'il les demande.

Les étapes qu'Anas a déjà faites lui-même ne sont pas remplacées, seulement réparties.

**Ce que le module dit de plus** (seconde PR) :

- **La carte dit vrai.** Le chat ne voit qu'une tâche, pas si c'est un examen. Le module déclare `task_effects` dans son manifeste : pour une nouvelle date ou une nouvelle durée, les lignes à ajouter à la carte, calculées comme le clic les fera. Ni le Core ni l'assistant ne connaît `academic`. Une ligne « si c'est un examen… » faisait lire à Anas une condition que Lorakus peut vérifier.
- **Supprimer une étape prévient son module** (`planning.step_deleted`) : sinon la séance revenait à la modification suivante. L'événement dit combien il en reste : le worker le livre après coup, et une modification faite entre-temps a pu la recréer.
- **Un examen déjà noté reçoit ses séances sans nouveau clic** (accord du 2027-01-02), par un job qui se rejoue sans doublon. Écarté : le faire dans la migration, qui aurait dû recopier les règles du nombre et des jours.
- **Retirées, elles ne reviennent pas seules.** L'examen redevient alors une tâche ordinaire du plan, comme avant D-AQ ; avec une séance déjà faite, le plan ne le propose que le jour même.
