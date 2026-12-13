# ADR-0002 — Backend FastAPI + SQLAlchemy 2 + Alembic

- **Statut** : Accepté
- **Date** : 2026-11-08
- **Revue prévue** : Phase 6 (faite le 2026-11-30, PR 59) ; prochaine avant toute ouverture commerciale, ou à une rupture d'une des briques

## Contexte

Besoin d'async (SSE, appels IA), d'un typage fort et de l'écosystème Python IA/ML.

## Décision

Python, FastAPI, Pydantic v2, SQLAlchemy 2 async, Alembic, structlog, httpx.

## Alternatives rejetées

Django (ORM à modèles actifs contraire à la séparation domaine/infrastructure) ; NestJS, Go (perte de l'écosystème ML).

## Conséquences

Assemblage de briques plutôt que framework tout-en-un ; architecture hexagonale naturelle.

## Revue du 2026-11-30 (P6, PR 59)

**Confirmé.** Trois semaines de production (depuis le 2026-11-10) et six phases construites sur cette pile sans la contourner : réponses du chat en flux (SSE) sur l'async de bout en bout, sessions SQLAlchemy qui posent l'utilisateur pour la RLS forcée (ADR 0008), un schéma Core de 19 migrations et 4 branches de modules gérées par Alembic (`version_locations`), restauration vérifiée sur une vraie sauvegarde le 2026-11-29 (scénario 9).

Écarts avec la liste d'origine, tous voulus et documentés :

- **httpx** n'est pas une dépendance directe : le client sortant des modules est construit sur `httpcore2` pour contrôler l'adresse réellement jointe contre la SSRF (ADR 0041) ; le SDK d'Anthropic apporte son propre `httpx2`.
- Ajouts : pilote `psycopg` 3, file de travaux `procrastinate` sur PostgreSQL (ADR 0004), serveur `uvicorn`, OpenTelemetry et `prometheus-client` (ADR 0010).

Points de vigilance constatés, à relire à chaque montée de version :

- FastAPI est encore en 0.x et casse parfois sans prévenir : la 0.162 n'aplatit plus `include_router`, ce qui a faussé le nom des routes dans les métriques (corrigé et testé, `PROJECT_STATE.md`, problèmes connus).
- SQLAlchemy recopie les valeurs des requêtes dans ses messages d'erreur : `hide_parameters=True` est obligatoire (`docs/runbooks/pitfalls.md`).
- Une base à jour contient une version Alembic par branche (5 au 2026-11-29), pas une seule : tout outil qui lit `alembic_version` doit le savoir (`restore-test.sh` corrigé dans la PR 58).

Aucune alternative ne mérite d'être réétudiée : le coût d'un changement serait une réécriture, sans problème constaté qu'elle résoudrait.
