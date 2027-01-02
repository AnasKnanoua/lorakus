# ADR-0026 — Contrat des spécialistes, registre et orchestrateur

- **Statut** : Validé (2026-11-08), décision D-H
- **Date** : 2026-11-08
- **Revue prévue** : Fin de la phase 3

## Contexte

Le Majordome doit interroger plusieurs spécialistes sans charger leurs données brutes dans son contexte, avec des délais, des reprises et une traçabilité complète.

## Décision

Service `agents` du Core :

- **Registre** : lit les `SpecialistProfile` (nom, nom affiché, intentions, `data_scopes` limités aux tables du module, ports lus, classe maximale des rapports, usage LLM `none`/`formulation`/`analysis`, budget LLM mensuel, délai de réponse, préparations, actions possibles, limites rédigées). Un profil incomplet ou incohérent empêche le démarrage ; les intentions sont uniques entre spécialistes ; les dépendances (événements, ports) forment un graphe sans cycle de ports.
- **Contrat** : `SpecialistRequest` (identifiant, utilisateur, intention déclarée, paramètres typés, tranche de contexte, échéance, budget) et `SpecialistReport` (statut `ok`/`partial`/`no_data`/`timeout`/`error`, résumé de 1 à 3 phrases, faits typés avec classe, source et mention mesuré/estimé, confiance motivée, actions suggérées jamais exécutées, fraîcheur, coût). Rapport limité à 300 tokens.
- **Orchestrateur** : appels parallèles (au plus 4 par question), délai par spécialiste (3 s par défaut), aucune reprise en direct, disjoncteur de 15 min après pannes répétées, cache des rapports invalidé par les événements du spécialiste.
- **Traçabilité** : table append-only `core_agent_runs` (spécialistes appelés, statuts, durées, modèle, tokens, coût, classes de données transmises au LLM, décision, identifiant de trace).

## Alternatives rejetées

Contrat libre en texte (non testable) ; appels directs entre spécialistes (contraire à MODULE_SYSTEM).

## Conséquences

P2 : profil, registre, modèles et table ; P3 : orchestrateur et cache. Les champs `report_class` et `actions` existent dès P2, leur logique arrive avec le premier besoin réel (ADR 0027, 0028). Tests de contrat obligatoires pour chaque profil.

## Amendement du 2026-11-14 (PR 39) : orchestrateur livré, cache par durée de vie

- **Orchestrateur** (`core/agents/orchestrator.py`) : au plus 4 spécialistes en parallèle, délai de chacun borné par un plafond global de 3 s par question, aucune reprise ; disjoncteur par spécialiste (3 échecs, 15 minutes, puis un essai), le même que celui des fournisseurs d'IA ; dépend d'un contrat (`SpecialistDirectory`), pas du service concret.
- **Cache** : par durée de vie déclarée dans le profil (`cache_ttl_s`, 0 par défaut), par utilisateur, jamais pour un rapport en échec, en mémoire de l'API. **L'invalidation par événements est reportée** au premier spécialiste réel qui en a besoin (décision du propriétaire, 2026-11-14) : les événements sont traités par le worker, un autre processus que l'API.
- **Vers le modèle** : seuls les rapports d'un spécialiste dont la classe maximale n'est pas `sensitive` (en attendant le filtre par marqueurs, ADR 0027, P10), au statut `ok` ou `partial`, entrent dans le prompt, comme des données, dans un bloc qu'un rapport ne peut pas refermer ; jamais un fait `sensitive`. `core_agent_runs` enregistre `trace_id` (la réponse du chat) et les classes réellement transmises.
- **Trace « Pourquoi m'as-tu dit ça ? »** (scénario 7) : enregistrée avec chaque réponse (`asst_messages.trace`) : version du prompt, modèle, appels, coût, souvenirs fournis (par identifiant, jamais leur texte), outils et cartes, routage, spécialistes, classes de données transmises. Route `GET /api/v1/assistant/conversations/{id}/messages/{id}/trace`, bouton « Pourquoi ? » dans le chat.

## Amendement du 2026-11-21 (PR 50) : premier spécialiste réel, question unique, horloge

- **Le Sergent** (module `focus`, `docs/modules/focus.md`) est le premier profil réel : aucun LLM, aucune table, rapports calculés par des règles à partir du planning du Core.
- **Question de clarification** : `SpecialistReport.clarification` (facultatif, 200 caractères). Une seule question, et seulement si sa réponse change le résultat ; le Majordome la pose telle quelle, le spécialiste ne la pose jamais lui-même. Elle entre dans le bloc des rapports comme le reste (`inert()`). Champ facultatif : les rapports existants restent valides.
- **Horloge** : `SpecialistContext.now`, donné par `AgentService.clock` (remplaçable en test). Un spécialiste ne lit jamais l'horloge lui-même : ses rapports sont reproductibles.
- **Cache** : toujours disponible (`cache_ttl_s`), non utilisé par le Sergent : un rapport se calcule en quelques millisecondes, et un rapport en cache pourrait contredire une tâche tout juste terminée. L'invalidation par événements reste reportée.

## Amendement du 2026-12-25 (D-AD) : le Sergent ne pose plus de question

Ses deux questions (quand travailler, quelle durée) disparaissent : Lorakus propose des heures et suppose 1 h (ADR 0018). `SpecialistReport.clarification` reste dans le contrat, sans producteur aujourd'hui ; à retirer si aucun spécialiste ne s'en sert.

## Amendement du 2026-12-26 : première action suggérée

`SpecialistReport.suggested_actions` a son premier producteur : le Sergent y met la carte du cadre qu'il propose (`assistant.set_day`), et le chat son premier usage (ADR 0040). Elle n'est toujours jamais exécutée : le chat peut seulement en afficher la carte, que l'utilisateur confirme. Le modèle ne la lit pas ; elle a donc sa propre limite (1 000 caractères), hors des 1 500 du rapport, pour ne prendre la place d'aucun fait.

## Amendement du 2027-01-02 (D-AO) : 2 000 caractères, et ce qui manque est toujours compté

- **Limite d'un rapport : 2 000 caractères** au lieu de 1 500. Un fait pèse environ 200 caractères une fois écrit en JSON ; au bout de six ou sept, le devoir du soir pouvait être coupé. Coût : quelques centaines de caractères de plus dans le prompt, les jours chargés seulement.
- **Un fait peut regrouper plusieurs tâches** (« Maths : DM 3 ; Réseaux : quiz ; et 2 autres »). Sa source est alors commune (« Tes devoirs, tes examens et tes tâches »).
- **Ce qui n'est pas nommé est compté, tâche par tâche**, dans le fait ou dans le résumé. Le résumé va en entier au modèle (400 caractères) : il était coupé à 300, donc justement sur ce compte.
- **Pendant une nuit de travail**, la journée en cours reste celle de la veille, mais la date a changé : ce qui est à rendre à la nouvelle date est aussi dit « pour aujourd'hui », avec sa date.
