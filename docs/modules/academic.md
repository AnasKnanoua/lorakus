# Module Cours (`academic`)

Cours et évaluations (devoirs, examens). Chaque évaluation crée **sa tâche** dans le planning du Core (ADR 0018) : c'est elle que voient la liste des tâches, l'assistant et, à partir de la PR 47, le planificateur. Le module ne garde que le sens métier : à quel cours appartient le travail, s'il en a un, si c'est un devoir ou un examen, son coefficient.

## Ce que fait le module

- **Cours** : un nom (80 caractères), comparé sans casse ni accents (« Réseaux » et « reseaux » sont le même cours). Un nombre qui suit des lettres se compare collé (D-AI) : « csec504 », « CSEC 504 » et « CSEC-504 » sont un seul cours ; « Maths 1 » et « Maths 11 », « Réseaux » et « Réseaux avancés » restent deux cours. Le nom affiché est celui du premier écrit. 50 au plus. Supprimer un cours supprime ses évaluations et leurs tâches.
- **Évaluations** : type (`assignment` ou `exam`), titre (110 caractères), **échéance facultative** (un jour local ; absente, « date à préciser », D-AP), durée estimée, coefficient et **cours facultatifs** (D-AI). Le cours s'ajoute, se change ou se retire dans « Modifier ». 200 ouvertes au plus ; jamais deux évaluations ouvertes du même cours (ou toutes deux sans cours) avec le même titre (casse ignorée) et la même échéance (ou toutes deux sans).
- **Sans date (D-AP)** : jamais en retard, à la fin de la liste de l'API, sans rappel. Nommée à part dans « j'ai quoi à faire » et le résumé du matin. Sa date se donne dans le chat (`give_date`), sur la page en deux gestes, ou en changeant l'échéance de sa tâche.
- **Tâche de l'évaluation** : créée par le port `ModuleTasks("academic")`, `owner_ref` = identifiant de l'évaluation, titre « cours : titre », ou le titre seul sans cours, même échéance et même durée. Corriger l'évaluation met la tâche à jour ; la supprimer la supprime. Tout se fait dans la même transaction : jamais d'évaluation sans tâche, ni l'inverse.
- **Séances de révision (D-AQ)** : un examen ouvert, daté d'après aujourd'hui, reçoit des séances, étapes de sa tâche : « Réviser Maths : Partiel (2 sur 8) ». Leur nombre vient de la durée donnée, sinon du titre (`sessions.py`) ; leurs jours, du Core (ADR 0018). La carte du chat l'annonce : « Révisions : 8 séances, à partir du lundi 23 novembre ». Sans date, aucune séance ; la date donnée ensuite les place. Renommer, décaler ou changer la durée les met à jour, et ce qui est fait le reste. Un examen changé en devoir n'en a plus ; si une séance est déjà faite, le changement est refusé, pour ne pas effacer ce travail. Une durée donnée à une seule séance est gardée. Une séance dure 1 h ; un reste de moins de 15 minutes allonge les autres au lieu d'en faire une de plus. Une durée donnée dans le chat est lue sur la tâche : elle n'est pas perdue quand la date arrive juste après. La carte d'une nouvelle durée ou d'une nouvelle date dit le nombre exact (`task_effects`, ADR 0018) ; pour un devoir, rien. `acad_assessments.sessions` dit qui les tient : `auto` (Lorakus), ou `own` (Anas : il avait découpé sa tâche, en a supprimé une ou les a retirées). `own` : plus aucune séance ne s'ajoute seule.
- **Retirer, remettre (D-AQ)** : « Retirer les révisions », sur la fiche de l'examen, enlève d'un appui les séances posées par Lorakus et pas encore faites ; « Remettre les révisions » les repose. Ses propres étapes et ce qui est fait restent toujours. Une séance supprimée dans le chat ne revient pas : les autres se renumérotent et se répartissent de nouveau.
- **Examens notés avant les séances (D-AQ)** : le job `academic.equip_exams` (`watch.py`, chaque heure) en donne à tout examen ouvert, à venir, qui n'en a jamais reçu. Il sert aussi quand la place manquait. Passé, du jour même, terminé, sans date : rien.
- **Premier jour (D-AQ)** : le job `academic.revision_start` (toutes les 10 minutes, de 9 h à 20 h) émet un signal, « Réviser Maths : Contrôle » (ou « 2 examens à réviser dès aujourd'hui »), un seul par jour pour tous les examens qui commencent (ADR 0044). Aucun si l'examen vient d'être noté (sa carte l'a dit) ou s'il est à trois jours ou moins (`focus.deadline_soon` nomme ses séances).
- **Terminer, dans les deux sens** :
  - depuis la page, après une fenêtre de confirmation, l'évaluation et sa tâche sont terminées ensemble (par le port : aucun événement en retour), avec les étapes de la tâche si elle a été découpée par le Sergent (PR 50) ;
  - depuis le chat, l'utilisateur termine la **tâche** (carte) ; le Core publie `planning.task_completed` dans la même transaction, et le worker livre l'événement au module, qui termine l'évaluation (le relais du worker passe toutes les 2 secondes au repos).
- **Remettre à faire (D-AH)** : une évaluation terminée par erreur se rouvre avec sa tâche, par la route ou par le chat (`planning.task_reopened`). Refusé si la même a été recréée. Le temps passé saisi est oublié. Sur la page : « Annuler » juste après, ou « Terminés » plus tard.
- **Durée et temps passé (PR 49)** : une durée donnée dans le chat sur la tâche d'un devoir revient à l'évaluation par l'événement `planning.task_estimated`. Dans la fenêtre « Terminer », un champ facultatif « Temps passé, en heures » (l'estimation sert d'exemple) envoie `actual_minutes`, noté sur la tâche. Ajouté par le chat, un devoir peut porter une durée estimée par Lorakus : la carte l'écrit, et la tâche garde cette origine tant que la durée ne change pas.
- **Échéance (PR 64b)** : une échéance changée dans le chat revient à l'évaluation par l'événement `planning.task_moved`. Changée dans la page ou dans le chat, elle retire aussitôt le rappel de l'ancienne date (ADR 0044).
- **Retards** : une évaluation ouverte est en retard quand son jour d'échéance est passé (à rendre aujourd'hui : pas encore en retard). « Aujourd'hui » est calculé par le serveur dans le fuseau du compte, jamais par la page ni à l'heure du serveur.

Non couvert pour l'instant (aucun consommateur) : renommer un cours, rappels à J-3 (signaux, P5), durée par défaut d'après les devoirs passés (il faut d'abord des temps réels : PR 49, puis P16).

## Approche (programmation classique, ML ou LLM)

| Besoin | Choix | Pourquoi |
| --- | --- | --- |
| Comprendre « le devoir de ML pour vendredi, environ 3 h » | LLM du chat, qui appelle l'outil | Langage naturel ; la date qu'il a comprise s'affiche en entier sur la carte avant tout clic |
| Texte de la carte, cours existant ou nouveau, doublon, date passée | Règles (code de l'outil) | Ce que l'utilisateur confirme ne dépend d'aucun texte du modèle |
| Retards, jours restants | Règle (date locale du compte) | Exact, gratuit, testable autour de minuit |
| Retrouver un cours par son nom | Règle (clé sans casse ni accents, nombre collé aux lettres : `course_key`) | Prévisible ; un nom inconnu est annoncé « nouveau cours » sur la carte plutôt que deviné |
| Durée par défaut d'un devoir | Rien pour l'instant ; médiane des durées passées du même cours quand le planificateur en aura besoin, ML en P16 | Pas de données aujourd'hui |

## Outil du chat

| Outil | Risque | Effet |
| --- | --- | --- |
| `academic.add_assessment` | `write` | Carte « Ajouter un devoir : « … » / Cours : … / Échéance : vendredi 20 novembre 2026 (demain) » (« Sans cours » quand aucun n'a été dit : l'outil demande au modèle de ne pas le réclamer ni en inventer un) ; « Échéance : à préciser » sans date ; `count` : « Ajouter 2 devoirs : « Devoir 1 », « Devoir 2 » » ; « Mettre la date : « … » » quand un devoir déjà noté l'attend, D-AP) ; le clic crée le cours s'il manque, puis l'évaluation et sa tâche (provenance `conversation:<id>`). Depuis la PR 49, `estimate_by` : la durée donnée par l'utilisateur, ou estimée par Lorakus (« (estimation de Lorakus) » sur la carte). La carte attend 7 jours ; dire la date ensuite la remplace (D-AR) |

Ajouté à `CHAT_TOOLS` après revue (ADR 0040, amendement du 2026-11-20) ; proposé au modèle seulement si le module est activé. Refusés **avant toute carte** : date qui peut aller à plusieurs devoirs (le refus les nomme), échéance passée ou à plus de 5 ans, évaluation ouverte identique, cours de trop. La carte écrit « (nouveau cours) » quand le nom ne correspond à aucun cours : une faute dans le nom se voit avant le clic. Lire, terminer ou supprimer passe par les outils des tâches de l'assistant (une tâche d'un module ne se supprime pas depuis le chat).

## Événements consommés

| Événement | Émis par | Effet |
| --- | --- | --- |
| `planning.task_completed` (`task_id`, `owner_module`, `owner_ref`) | Le Core, quand l'**utilisateur** termine une tâche créée par un module | Si `owner_module` vaut `academic` : l'évaluation `owner_ref` est terminée, à l'instant où la tâche l'a été |
| `planning.task_estimated` (mêmes champs, PR 49) | Le Core, quand l'**utilisateur** confirme la durée d'une tâche créée par un module | Si `owner_module` vaut `academic` : l'évaluation ouverte `owner_ref` prend la durée de sa tâche |
| `planning.task_moved` (mêmes champs, PR 64b) | Le Core, quand l'**utilisateur** confirme une nouvelle échéance pour une tâche créée par un module | Si `owner_module` vaut `academic` : l'évaluation ouverte `owner_ref` prend la même échéance, relue dans le planning |
| `planning.step_deleted` (mêmes champs : ceux de la tâche entière, et `left`, le nombre d'étapes restantes, D-AQ) | Le Core, quand l'**utilisateur** supprime une étape d'une tâche créée par un module | Si `owner_module` vaut `academic` : les séances de l'évaluation ouverte `owner_ref` passent à `own` et à `left` au plus : celle-là ne revient pas, même si l'examen a été modifié avant la livraison |
| `planning.task_reopened` (mêmes champs, D-AH) | Le Core, quand l'**utilisateur** remet à faire une tâche créée par un module | Si `owner_module` vaut `academic` : l'évaluation `owner_ref` est de nouveau à faire |

Un événement n'est qu'un signal : le handler relit la tâche par le port et n'agit que si elle existe, appartient au module et est bien dans l'état annoncé. Un événement rejoué, forgé, d'un autre module ou d'un autre utilisateur (RLS) ne change rien. Le handler agit même si le module est désactivé : désactiver ne supprime pas les données, elles doivent rester justes au retour.

## Sécurité

- RLS forcée sur les deux tables ; une évaluation est liée à son cours par une clé composée (cours, utilisateur) : elle ne peut pas viser le cours d'un autre, même en connaissant son identifiant. Sans cours, cette clé n'est pas vérifiée (rien à viser) ; le compte l'est toujours, par sa propre clé étrangère.
- Noms et titres ramenés à une ligne visible (caractères invisibles et de contrôle retirés) : ils ne peuvent pas imiter une ligne de la carte. Ils n'atteignent le modèle que par le titre de leur tâche, dans le résultat de l'outil de liste (une donnée).
- Supprimer un cours verrouille ses devoirs : un devoir déplacé au même moment vers un autre cours garde sa tâche.
- Contraintes de la base écrites pour ne jamais valoir NULL ; `completed_at` présent si et seulement si l'évaluation est terminée ; provenance obligatoire pour une évaluation venue du chat.
- Journal d'audit : identifiants seulement, jamais un nom de cours ni un titre.
- Corpus d'injections, position 6 : chaque attaque dans un nom de cours et un titre d'évaluation, face à un modèle qui obéit ; rien ne change sans clic.

## Données

| Table | Classe | Contenu |
| --- | --- | --- |
| `acad_courses` | `personal` | Nom, clé de comparaison |
| `acad_assessments` | `personal` | Cours (ou aucun), type, titre, échéance, coefficient, durée estimée, statut, provenance |

Les tâches sont dans `core_tasks` (Core, `owner_module = 'academic'`). Export « Mes données » : cours et évaluations ; les tâches avec le planning du Core.

## API (`/api/v1/academic`, session exigée, module activé)

| Route | Effet |
| --- | --- |
| `GET /courses` | Cours par ordre alphabétique, avec leur nombre d'évaluations ouvertes |
| `POST /courses` | `{name}` ; 422 avec un message lisible (doublon, limite, nom vide) |
| `DELETE /courses/{id}` | Supprime le cours, ses évaluations et leurs tâches (204) |
| `GET /assessments?state=open\|done` | Ouvertes par échéance (sans date à la fin, `days_left` nul), ou terminées (les plus récentes d'abord) ; chaque ligne porte `overdue` et `days_left`, calculés dans le fuseau du compte |
| `POST /assessments` | `{course_id?, kind, title, due_on, weight?, estimate_minutes?}` ; sans `course_id`, l'évaluation n'a pas de cours ; `due_on` toujours présent, `null` sans date ; une échéance passée est acceptée (devoir déjà en retard), pas une date à plus d'un an en arrière ou de 5 ans en avant |
| `PUT /assessments/{id}` | Corrige une évaluation ouverte (tout le contenu ; un champ absent est retiré, **sauf le cours** : absent, il ne change pas ; `null`, il est retiré ; `due_on` absent est refusé, pour qu'un oubli n'efface jamais une date ; 404 s'il n'existe pas) |
| `PUT /assessments/{id}/sessions` | `{planned}` : `false` retire les séances de révision posées par Lorakus, `true` les remet ; le refaire ne change rien. 422 pour un devoir ou un examen terminé |
| `POST /assessments/{id}/complete` | Termine l'évaluation et sa tâche |
| `POST /assessments/{id}/reopen` | Remet à faire l'évaluation et sa tâche |
| `DELETE /assessments/{id}` | Supprime l'évaluation et sa tâche (204) |

## Migration `academic_0002` (D-AI)

- **Le cours devient facultatif**, et les clés des cours sont recalculées.
- **Cours en double** (« csec504 » et « CSEC 504 ») : réunis dans le plus ancien, qui garde son nom. Tous les devoirs y passent, terminés compris, et le titre de leurs tâches suit. Aucun devoir n'est supprimé : deux devoirs identiques restent deux, à supprimer à la main. Une ligne d'audit `academic.course_merge` par cours réuni (identifiants et nombre de devoirs).
- **Retour de l'ancien code sur ce schéma** (`make rollback`, la base ne redescend pas) : un devoir sans cours disparaît de la page Cours, rien d'autre. Sa tâche reste dans Ma journée, Quoi faire et le chat, elle se termine normalement, et l'export le contient. Il revient avec le nouveau code. Limite : l'ancien code ne reconnaît plus « CSEC 504 » écrit avec une espace et peut créer un second cours ; la migration ne repasse pas, ce double se répare à la main (déplacer ses devoirs dans « Modifier », puis le supprimer).
- **Descente de la migration** (jamais lancée par un déploiement) : les devoirs sans cours sont rangés dans un cours « Sans cours » ; les cours réunis le restent.

## Migration `academic_0003` (D-AP)

- **L'échéance devient facultative.** Aucune donnée ne change.
- **Retour de l'ancien code sur ce schéma** (`make rollback`), essayé le 2027-01-02 avec le code de `main` et un devoir sans date :
  - la page Cours répond une erreur (500) à la place de **toute** la liste des évaluations ouvertes, tant qu'un devoir ouvert est sans date ; le terminer depuis cette page échoue aussi. Les cours et les terminés s'affichent par l'API ;
  - Ma journée, « Quoi faire ? », la liste des tâches et le plan du chat, l'export et la surveillance des échéances marchent, et montrent ce devoir ;
  - **rien n'est perdu** : aucune ligne n'est modifiée, et le nouveau code retrouve tout ;
  - **réparer sans revenir au nouveau code** : dans le chat, donner une échéance à sa tâche (« décale … à vendredi ») et confirmer. La page remarche dès que le worker a livré l'événement. À faire pour chaque devoir sans date.
- **Descente** (jamais lancée par un déploiement) : un devoir sans date prend celle du jour de la descente, sa tâche aussi. Aucun n'est supprimé.

## Migration `academic_0004` (D-AQ), avec `0025_core_task_spread`

- Une colonne facultative dans chaque table. Aucune donnée ne change dans la migration : un examen déjà noté reçoit ses séances au passage suivant de `academic.equip_exams`.
- **Retour de l'ancien code sur ce schéma** (`make rollback`) : essayé avec le code de la PR 208 sur ce schéma. Lire, modifier, terminer et rouvrir un examen marchent. Les séances deviennent des étapes ordinaires : Ma journée peut alors les proposer toutes le même jour. Rien n'est perdu.
- **Descente** (jamais lancée par un déploiement) : les colonnes partent, les séances restent des étapes ordinaires.

## Page `/academic`

Voir `docs/frontend.md` (« Écrans »). Entrée « Cours » de la barre latérale, groupe `tools`.

## Tests

`tests/integration/test_academic.py` (service sous RLS : cours, tâche créée par le port, corrections, retards, événement de bout en bout avec le relais du worker, événements faux ou rejoués, suppression, isolation à deux utilisateurs, contraintes de la base), `tests/integration/test_academic_migration.py` (montée et descente sur des doublons, puis avec un devoir sans date), `tests/unit/test_spread.py` (les jours exacts des séances : manquée, en avance, annoncé trop tard), `tests/integration/test_exam_sessions.py` (de la carte au plan de chaque jour), `tests/integration/test_exam_sessions_kept.py` (examens déjà notés, retirer et remettre, séance supprimée, premier jour), `tests/integration/test_homework_without_date.py` (sans date, « deux devoirs », la date dite ensuite, lequel choisir, deux cartes qui ajoutent, plus de 200 tâches), `tests/integration/test_academic_api.py` (routes, fuseau, module désactivé, export, carte du chat et critère « terminer la tâche termine le devoir »), corpus d'injections (position 6), banc du vrai modèle (dont « devoir sans cours » et « code écrit autrement », pas encore mesurés), `frontend/src/features/academic/academic.test.tsx` (page, accessibilité).
