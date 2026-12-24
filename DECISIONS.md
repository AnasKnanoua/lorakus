# Décisions

Les décisions d'architecture sont consignées dans [`docs/adr/`](docs/adr). Statuts : **Validé** (par le propriétaire du projet), **Accepté** (tranché par délégation, réversible), **Proposé** (en attente d'avis), **Remplacé**.

## Index des ADR

| ADR | Titre | Statut | Revue prévue |
| --- | --- | --- | --- |
| [0001](docs/adr/0001-modular-monolith.md) | Monolithe modulaire | Validé | Si > 3 contributeurs ou besoin d'extraire un module |
| [0002](docs/adr/0002-backend-fastapi.md) | Backend FastAPI + SQLAlchemy 2 + Alembic | Accepté | Phase 6 |
| [0003](docs/adr/0003-postgresql-only.md) | PostgreSQL seul (relationnel, vecteurs, jobs, cache) | Accepté | > 10 utilisateurs ou > 1 M vecteurs |
| [0004](docs/adr/0004-job-queue.md) | File de jobs Procrastinate derrière le port `JobQueue` | Accepté (amendé 2026-11-08) | Si la maintenance du projet faiblit |
| [0005](docs/adr/0005-frontend.md) | Frontend SPA + PWA en React | Validé (2026-11-08) | — |
| [0006](docs/adr/0006-ai-abstraction.md) | Abstraction IA maison | Accepté | Phase 15 |
| [0007](docs/adr/0007-model-routing.md) | Routing par tâche, classe de données et licence ; embeddings locaux | Accepté (amendé 2026-11-08, 2026-11-12 (D-D) et 2026-11-13 (modèle d'embeddings)) | À chaque changement de tarif |
| [0008](docs/adr/0008-multi-tenancy-rls.md) | Multi-tenant dans les fondations (`user_id` + RLS) | Validé | Ouverture à d'autres utilisateurs |
| [0009](docs/adr/0009-compose-before-k3s.md) | Docker Compose avant k3s ; hébergement Always Free | Validé (D-A, 2026-11-08), hébergement amendé par 0036 | Changement d'hébergeur |
| [0010](docs/adr/0010-observability.md) | OpenTelemetry → Grafana LGTM self-hosted | Validé (exigence) / Accepté (outils) | Phase 6 (mesure RAM) |
| [0011](docs/adr/0011-migrations.md) | Migrations expand/contract, backup obligatoire | Validé (exigence) / Accepté (méthode) | — |
| [0012](docs/adr/0012-untrusted-content.md) | Contenu externe non fiable, outils à permissions | Accepté | Après chaque campagne red team |
| [0013](docs/adr/0013-lorakus-sensors.md) | App Android compagnon séparée (PWA + capteurs, lots HTTPS) | Validé (2026-11-08) | Phase 7 (deux apps ou une seule) |
| [0014](docs/adr/0014-context-intervention.md) | Context Engine et InterventionPolicy dans le Core | Accepté (amendé 2026-11-22 : politique sans Context Engine) | Phase 11 |
| [0015](docs/adr/0015-data-provenance.md) | Provenance et contraintes de licence des données | Accepté | À chaque nouveau connecteur |
| [0016](docs/adr/0016-minimal-usage-collection.md) | Collecte d'usage numérique minimale | Accepté | Phase 11 |
| [0017](docs/adr/0017-motivation-curation.md) | Motivation = curation, pas un flux | Accepté | 2 mois après la phase 10 |
| [0018](docs/adr/0018-planning-in-core.md) | Tâches et agenda dans le Core (`planning`) | Validé (2026-11-18, D-F, amendé : temps en UTC, fuseau de l'utilisateur, agenda sans récurrence) | Fin de la phase 5 |
| [0019](docs/adr/0019-unified-signals.md) | Signaux unifiés, aucune notification directe | Accepté (mis en œuvre 2026-11-22, ADR 0042) | — |
| [0020](docs/adr/0020-mvp-integrations.md) | Intégrations du MVP : ICS en lecture, Telegram, Web Push | Accepté | Phase 8 |
| [0021](docs/adr/0021-baseline-versions.md) | Socle de versions (Python 3.13, PostgreSQL 18) | Accepté | Tous les 12 mois |
| [0022](docs/adr/0022-public-repo-no-secrets.md) | Dépôt public, aucun secret dans le dépôt | Validé (D-B, 2026-11-08) | Avant toute ouverture commerciale |
| [0023](docs/adr/0023-codename-lorakus.md) | Nom de code LORAKUS | Validé (2026-11-08) | Avant toute ouverture commerciale |
| [0024](docs/adr/0024-blobstore-port.md) | Stockage de fichiers derrière le port `BlobStore` | Accepté | Passage à un hébergeur payant |
| [0025](docs/adr/0025-multi-agent-architecture.md) | Architecture multi-agents hiérarchique | Validé (D-H), amendé 2026-11-14 (routage en deux paliers) | Fin de la phase 3 |
| [0026](docs/adr/0026-specialist-contract.md) | Contrat des spécialistes, registre et orchestrateur | Validé (D-H), amendé 2026-11-14 (orchestrateur, cache par durée de vie, trace) | Fin de la phase 3 |
| [0027](docs/adr/0027-report-confidentiality.md) | Confidentialité des rapports transmis au LLM | Validé (D-I) | Après la phase 14 |
| [0028](docs/adr/0028-preparations-approvals.md) | Préparations en arrière-plan et file d'approbation | Accepté (mis en œuvre 2026-11-22 : `core_preparations`, briefing du lendemain) | Phase 6 |
| [0029](docs/adr/0029-progressive-friction.md) | Friction progressive et pactes volontaires (amende 0016) | Validé (D-J) | Phase 12 |
| [0030](docs/adr/0030-situation-engine.md) | Moteur de situations | Accepté | Phase 12 |
| [0031](docs/adr/0031-sentinel-push-probes.md) | Veilleur par sondes qui poussent leurs données | Accepté | Phase 17 |
| [0032](docs/adr/0032-chess-stockfish.md) | Analyste : Stockfish | Accepté | Avant toute distribution |
| [0033](docs/adr/0033-knowledge-graph-fsrs.md) | Archiviste : graphe PostgreSQL et FSRS | Accepté | Phase 16 |
| [0034](docs/adr/0034-python-only-backend.md) | Python seul côté serveur, Rust seulement sur mesure | Accepté | Si un profilage montre un goulot CPU |
| [0035](docs/adr/0035-notification-channels.md) | Canaux de notification : exploitation sur Discord, produit sur Telegram | Accepté (amendé 2026-11-22 : Web Push en principal, secrets au worker) | Ouverture à d'autres utilisateurs |
| [0036](docs/adr/0036-environments.md) | Environnements : production sur Oracle (amende 0009) ; staging et sentinelle remplacés par 0037 | Validé (2026-11-09), amendé par 0037 | Changement d'hébergeur |
| [0037](docs/adr/0037-ci-staging-external-sentinel.md) | Staging éphémère dans la CI, sentinelle externe par signal de vie (healthchecks.io) | Validé (2026-11-11, amendé 2026-11-22 : sonde externe de l'adresse publique ; corrigé 2026-11-25 : la sonde ne surveille pas la disponibilité ; amendé 2026-11-25 : staging sous `lorakus.localhost` ; décidé 2026-11-25 (D-L) : UptimeRobot pour la disponibilité vue d'Internet) | Phase 17 ou disparition d'un service gratuit |
| [0038](docs/adr/0038-public-exposure-caddy.md) | Exposition publique par Caddy, limites par utilisateur dans l'application | Validé (2026-11-12, amendé 2026-11-22 : certificat surveillé par la sonde externe) | Avant toute ouverture commerciale, ou API à plusieurs processus |
| [0039](docs/adr/0039-memory-v1.md) | Mémoire v1 : rien n'est retenu sans confirmation ; recherche hybride des souvenirs | Validé (2026-11-12, amendé 2026-11-13 ; 2026-12-14 : suppression sans mot de passe, PR 62) | Avant toute ouverture commerciale |
| [0040](docs/adr/0040-chat-tools-confirmation-cards.md) | Outils dans le chat : le modèle demande, l'utilisateur confirme par une carte | Accepté (2026-11-14, amendé 2026-11-18 : jamais deux fois la même carte ; 2026-12-13 : niveau `button`, PR 61 ; 2026-12-14 : deux suppressions confirmées d'un clic, PR 62) | À chaque nouvel outil du chat ; avant toute ouverture commerciale |
| [0041](docs/adr/0041-outbound-http-and-calendars.md) | Client HTTP sortant du Core (SSRF), abonnements ICS chiffrés, `icalendar` + `recurring-ical-events` | Accepté (2026-11-18, amendé 2026-11-22 : POST borné pour Web Push) | À chaque nouveau connecteur ; avant toute ouverture commerciale |
| [0042](docs/adr/0042-signals-intervention-policy-web-push.md) | Signaux, politique d'intervention (niveaux 1 et 2, heures calmes tirées du cadre du jour, budget, jamais deux fois) et notifications Web Push | Validé (2026-11-21, D1 à D11 ; amendé 2026-11-22 : briefing sans sonnerie, Telegram ; D1 remplacée le 2026-12-13 par l'ADR 0044 ; 2026-12-14 : bouton de capture, PR 62) | Fin de la phase 5 ; avant toute ouverture commerciale |
| [0044](docs/adr/0044-smart-reminders.md) | Rappels intelligents : quand prévenir d'après l'éveil estimé (activité récente, « je vais dormir »), l'urgence calculée (temps libre, durée) et l'agenda, sans plage de travail ; retards rappelés ; une urgence critique passe le sommeil déclaré et le budget, plafond de sûreté de 10 par jour | Accepté (2026-12-13, PR 60 ; remplace D1 ; amendé le même jour : réponse à un rappel, PR 61) | Recette de la v0.5.0 ; apprentissage des heures habituelles |
| [0043](docs/adr/0043-zap-baseline-scan.md) | Scan passif OWASP ZAP sur le staging de la CI (plan versionné, routes GET de l'API avec et sans session, barrière maison sur le rapport) | Accepté (2026-11-25, PR 57) | Phase 16 ; version majeure de ZAP |

## Décisions en attente d'avis

| Id | Question | Recommandation | Bloque |
| --- | --- | --- | --- |
| D-E | Place du bien-être numérique | Collecte en phase 8, interventions en phase 12 | Phase 8 |

## Décisions prises

| Id | Décision | Date |
| --- | --- | --- |
| D-A | Oracle Always Free : `oracleworker` = production ; pas de k3s sur Oracle (staging : voir ADR 0036) | 2026-11-08 |
| D-B | Dépôt GitHub public ; aucun secret dans le dépôt, même chiffré | 2026-11-08 |
| D-C | Frontend React / TypeScript (ADR 0005 validé) | 2026-11-08 |
| D-H | Architecture multi-agents : profils de spécialiste sur les modules, orchestrateur au Core (ADR 0025, 0026) | 2026-11-08 |
| D-I | Confidentialité des rapports sensibles par marqueurs stricts (ADR 0027) | 2026-11-08 |
| D-J | Friction de niveau 3 uniquement par pactes préconfigurés (ADR 0029) | 2026-11-08 |
| D-K | Accès privé par réseau chiffré **non retenu** : l'API reste exposée publiquement, en vue d'une éventuelle commercialisation | 2026-11-08 |
| — | Architecture clients : PWA + app Android compagnon séparée (ADR 0013) | 2026-11-08 |
| — | Nom de code LORAKUS (ADR 0023) | 2026-11-08 |
| D-G | Domaine `lorakus.app` (Name.com) : `app.lorakus.app` (PWA et API à la même origine) et `staging.lorakus.app`, à partir de la phase 3. Name.com ne gère pas les enregistrements CAA : à ajouter si le DNS passe chez Cloudflare | 2026-11-09 |
| — | Environnements : production sur `oracleworker`, staging et sentinelle sur Azure for Students, pas de second compte Oracle (ADR 0036) | 2026-11-09 |
| — | Alertes d'exploitation sur Discord, notifications produit sur Telegram (ADR 0035) | 2026-11-09 |
| — | Pas de VM Azure : staging éphémère dans la CI, sentinelle healthchecks.io ; crédit Azure gardé (ADR 0037) | 2026-11-11 |
| — | Loki reporté en P3, avec les traces (amendement de l'ADR 0010) | 2026-11-11 |
| D-F | `planning` dans le Core (ADR 0018 validé) : tâches génériques avec module propriétaire, agenda sans récurrence (dépliée par `calendars`), fuseau de l'utilisateur en réglage du compte, planificateur déterministe qui propose ; découpage de la P4 en PR 44 à 50 | 2026-11-18 |
| — | P5 découpée en PR 52 à 55 (2026-11-21) ; D1 à D11 acceptées : heures calmes = plage de travail du jour donnée par l'utilisateur (scénario 3 : briefing présenté au début de la journée déclarée ou à la première ouverture) ; Web Push en principal, Telegram en second canal sans contenu ; chiffrement Web Push maison sur `cryptography` ; Telegram par relevé depuis le worker ; secrets d'envoi au worker ; idée venue de Telegram créée sans carte ; briefing sans LLM ; niveau 1 dans l'application, niveau 2 en notification, 3 par jour ; escalade unique après 24 h ; pas de Context Engine ; pas de version à la fin de la P5 (ADR 0042) | 2026-11-21 |
| — | P6 découpée en PR 56 à 59 (2026-11-22) : sonde externe de l'adresse publique (runner GitHub et second check healthchecks.io, amendement de l'ADR 0037), ZAP baseline chaque semaine sur le staging de la CI (jamais sur la production), relecture des runbooks et exercice d'incident (arrêt de `web` en production), usage réel et recette des neuf scénarios ; scénario 9 par `make restore-test` depuis le Dell (la clé privée ne va jamais sur le serveur) ; gel des fonctionnalités jusqu'à la v0.5.0, sans mécanisme en CI | 2026-11-22 |
| — | PR 57 (2026-11-25) : ZAP baseline chaque lundi sur la pile du staging montée par `staging-test.sh`, jamais la production ; plan Automation Framework versionné ; robot AJAX écarté au profit d'une liste explicite des routes GET (tenue par un test) ; barrière `zap_gate.py` au lieu du job `exitStatus` (qui laissait passer 10055-5) ; exceptions : 10055-6, et la règle 2 (adresse IP privée) sur `/api/v1/data/export` seulement ; nom du staging `lorakus.localhost` (SNI de Java) (ADR 0043, amendement de l'ADR 0037) | 2026-11-25 |
| D-L | Disponibilité de `app.lorakus.app` vue d'Internet : sonde UptimeRobot de type HTTP sur `/api/health/ready`, toutes les 5 minutes, alertes Discord et e-mail, compte du propriétaire (ADR 0037, décision du 2026-11-25). Notée « D-F » dans `PROJECT_STATE.md` jusqu'au 2026-11-25, libellé déjà pris par `planning` (2026-11-18) | 2026-11-25 |
| D-M | **Rappels intelligents, sans plage de travail à donner** (remplace D1) : quand prévenir est décidé par des règles, d'après l'agenda, l'activité récente (éveil estimé, nuit supposée sans activité ; « je vais dormir » ou « je suis debout » le corrigent) et l'urgence calculée. Réponse à un rappel en langage naturel : le modèle comprend et formule, le verdict est calculé par des règles ; jamais d'abandon d'une échéance décidé par le modèle seul. ADR 0044 à écrire (PR 60) | 2026-12-13 |
| — | PR 59 (2026-12-13) : champ `essential` du manifeste (phrase de ce que l'utilisateur perd) ; module indispensable activé à la création du compte sans jamais écraser un choix enregistré ; comptes existants par une migration de données de la branche du module (`focus_0001`, qui active aussi une ligne « désactivé » : aucun moyen de désactiver le Sergent n'existait dans l'interface) ; bandeau sans bouton de fermeture tant que le module est désactivé ; l'utilisateur garde le droit de le désactiver | 2026-12-13 |
| — | PR 60 (2026-12-13) : ADR 0044 accepté. Choix du propriétaire : une urgence critique notifie même après « je vais dormir » et au-delà des 3 notifications par jour ; plafond de sûreté de 10 par jour sans exception (décision technique). Seuils : éveil 3 h, grâce 15 min, urgence critique si temps libre < 1,5 × durée, haute si < 4 × durée ou échéance à moins de 24 h, durée inconnue comptée 1 h ; retards rappelés jusqu'à 5 jours (fenêtre de `core_users_with_tasks_due`, sans migration) ; déclarations par boutons et `/dodo` `/debout`, phrases libres à la PR 61 | 2026-12-13 |
| — | PR 61 (2026-12-13) : réponse à un rappel dans le chat et sur Telegram ; le modèle comprend (intention d'une liste fermée) et formule, des règles jugent (report accepté si l'urgence reste sous « critique » en commençant à l'heure dite, sinon heure limite) ; effet limité au rappel (vu, repoussé), jamais la tâche ; niveau de risque `button` (ADR 0040) ; sur Telegram, tout message libre passe par le modèle et la clé d'IA va aussi au worker (choix du propriétaire, plutôt que des boutons sans modèle), le modèle ne voit jamais le titre du rappel ; messages vocaux Telegram reportés à la PR 63 (choix du propriétaire) | 2026-12-13 |
| D-N | **Gel des fonctionnalités levé** avant la v0.5 (recette du 2026-12-13 : aucun rappel envoyé en trois semaines) ; nouveau découpage PR 59 à 64 (`ROADMAP.md`, P6) | 2026-12-13 |
| — | PR 62 (2026-12-14) : bouton « Noter une idée » toujours visible, branché sur le port `Capture` du Core (`POST /api/v1/capture`, canal `app`, provenance `user`) plutôt que sur la route du module : l'interface ne connaît aucun module et la dictée (PR 63) réutilisera la route. Toute suppression (souvenirs, conversations, cartes « oublier » et « supprimer la tâche » du chat) par un simple « Es-tu sûr ? » ; preuve d'identité gardée pour l'export et le compte (demande du propriétaire), et pour tout autre outil `sensitive` : exemption par outil (`ToolSpec.proof_exempt`), jamais pour tout le niveau ; listes figées par un test. « Pourquoi ? » plus lisible (icône, taille `sm`) | 2026-12-14 |
| D-O | **La voix passe par un fournisseur de transcription**, pas par un modèle sur le serveur (choix du propriétaire, 2026-12-14 : le serveur gratuit n'a pas la place) ; Groq (Whisper large-v3 turbo, offre gratuite sans carte bancaire, rétention zéro activée) ; Mistral Voxtral (UE) en réserve pour la vente ; Gemini gratuit écarté (données utilisées par Google). ADR 0045 | 2026-12-14 |
| D-P | **Transcription par défaut : Mistral Voxtral** (choix du propriétaire, 2026-12-24) ; Groq Whisper large-v3 reste l'autre choix, réglable sur le serveur sans changer le code. Raison : Groq turbo se trompe sur 25 % des mots de la vraie voix du propriétaire (6 phrases, 2026-12-21 ; objectif 20 %) ; Voxtral est européen, gratuit avec l'offre Experiment (entraînement sur les données refusé dans *Admin → Privacy*), et sait favoriser un vocabulaire. Amende D-O et l'ADR 0045 | 2026-12-24 |
| D-Q | **Le développement passe à Claude Code** (choix du propriétaire, 2026-12-24) : il modifie les fichiers et ouvre les PR lui-même, au lieu de patchs copiés à la main. Règles reprises dans `CLAUDE.md` ; garde-fous dans `.claude/settings.json` (refus, confirmations) et `.claude/hooks/garde-fous.sh` (aucune commande vers `oraclevps` ni la production) ; fusion et déploiement seulement après le « ok » du propriétaire ; une session « chef de projet » qui délègue à des sous-agents (`.claude/agents/`) | 2026-12-24 |
| — | PR 63 (2026-12-20) : port `SpeechToText` et service `Transcriber` dans le moteur IA, adaptateur Groq sans SDK ; le texte entendu suit le chemin d'un texte tapé (dans le champ, relu avant envoi ; sur Telegram, compris ou rangé comme idée, réponse « J'ai entendu : … ») ; rien n'est gardé ; deux minutes et 3 Mio au plus (4 Mo admis par Caddy sur cette seule route) ; rythme compté en base à part du modèle (10 par minute, 150 par jour) ; coupure commune avec l'IA ; phrases inventées par Whisper sur un silence refusées ; `Permissions-Policy: microphone=(self)` ; banc de transcription (`model-eval.yml`, job `speech`) | 2026-12-20 |
| D-D | Budget IA : 10 $ prépayés sans rechargement automatique ; plafond applicatif de 3 $ par utilisateur et par mois ; Claude Haiku 5.5 seul fournisseur des conversations en phase 3 (amendement de l'ADR 0007) | 2026-11-12 |
| — | Exposition publique de `app.lorakus.app` à la PR 35 ; en production, la connexion du propriétaire exige la double authentification | 2026-11-12 |
| — | Exposition par Caddy (image `lorakus-web`), contrôle d'origine, limites par utilisateur dans PostgreSQL (API et appels IA), double authentification activée sur le serveur (ADR 0038) | 2026-11-12 |
| — | Mémoire v1 : rien n'est retenu sans confirmation, seuls les messages de l'utilisateur sont analysés, extrait vérifié mot pour mot, propositions activées par défaut (ADR 0039) | 2026-11-12 |
| — | Recherche hybride des souvenirs (plein texte français sans accents + vecteurs, fusion RRF, sans seuil absolu) ; prompt : identité, puis pertinence, puis récence ; évaluation avec le vrai modèle dans la CI (amendement de l'ADR 0039) | 2026-11-13 |
| — | Clôture de la P3 (PR 41) : corpus d'injections à chaque CI et évaluation du vrai modèle à la demande et chaque mois, en pytest (règles automatiques, sans LLM juge), Promptfoo non retenu ; texte des blocs de données rendu inerte (`inert()`) ; export par `data_exporter` (champ optionnel du manifeste, type libre) ; limite de l'API à 832 Mo, alerte à 700 Mo | 2026-11-18 |
| — | Limite mémoire d'un conteneur qui écrit sur disque (Tempo, Loki, Prometheus) décidée d'après `anon` dans `memory.stat`, pas d'après `docker stats` seul ; Tempo garde 256 Mo (121 Mo `anon` mesurés) | 2026-11-18 |
| — | Traces et journaux (PR 40, ADR 0010 amendé) : pas d'Alloy ni d'accès au socket Docker, OTLP/HTTP envoyé par l'API et le worker ; Tempo 3.1.1 et Loki 3.7.9 ; écouteur SQL et spans IA maison (instrumentations officielles inopérantes avec SQLAlchemy 2.1 et httpx2) | 2026-11-14 |
| — | Routage par le sens (PR 39) : objectif de 90 % non atteint avec le vrai modèle (0,833) ; marge 0 choisie sur le jeu de réglage, garde-fou de régression à 0,80 ; mots-clés d'abord en P4 | 2026-11-14 |
| — | Orchestrateur (PR 39) : palier 3 du routage et invalidation du cache par événements reportés à la P4 (amendements des ADR 0025 et 0026) ; trace « Pourquoi ? » enregistrée avec chaque réponse, souvenirs par identifiant | 2026-11-14 |
| — | Outils dans le chat (PR 38, ADR 0040) : cartes de confirmation écrites par le code, jamais confirmables par le modèle ; liste explicite des outils du chat ; un message = un appel dans la limite par minute ; une seule PR | 2026-11-13 |
| — | Hébergement et IA (recherche du 2026-11-13) : Oracle gratuit et Haiku 5.5 seul jusqu'à la v0.5 ; ARM payant, adaptateur IA européen et checklist RGPD seulement au premier client | 2026-11-13 |
| — | Embeddings locaux : `multilingual-e5-small` int8 par ONNX Runtime dans l'API, sans `fastembed`, fichiers intégrés à l'image et vérifiés par SHA-256 ; PR 37 en deux livraisons, socle mesuré (37a) puis recherche hybride (37b) (amendement de l'ADR 0007) | 2026-11-13 |

Sans réponse, la recommandation s'applique au début de la phase concernée et l'ADR passe en « Accepté ».
