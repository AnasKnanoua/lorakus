# ADR-0046 — Les crédits API de l'abonnement plutôt que « Mon Claude », et le choix du modèle du chat

- **Statut** : Accepté (2027-01-01, D-AM) ; modèle du chat à choisir après la mesure
- **Date** : 2027-01-01
- **Revue prévue** : après la mesure des modèles ; si les crédits sont supprimés ou si Anas quitte Max ; avant tout deuxième utilisateur

## Contexte

Le 2026-12-31, Anas a demandé que Lorakus réfléchisse avec son abonnement Claude, la clé API en secours (« Mon Claude »). Le but réel : un **meilleur modèle** sans payer plus. Il a l'abonnement **Max**, qui donne 100 $ de crédits API par mois.

## Décision

1. **Le chat reste sur l'API, avec l'adaptateur actuel, payée par les crédits de l'abonnement.** Aucun code à ajouter, les données restent chez le même fournisseur, par la même clé.
2. **« Mon Claude » est écarté** : même but, avec beaucoup plus de risques (ci-dessous).
3. **Le modèle du chat se choisit sur mesures**, avec les objectifs et la règle écrits ici avant tout appel. D'ici là, la production reste sur `claude-haiku-5-5`.

## Les crédits (documentation lue le 2027-01-01)

Source : `platform.claude.com/docs/en/about-claude/api-credits-for-subscribers` et `support.claude.com`, article 17154008.

- 100 $ par cycle de facturation avec Max, perdus à la fin du cycle. Dépensés avant les crédits achetés. Ils couvrent l'API, pas Claude Code.
- Reliés à **une seule** organisation de la Console ; Anas ne peut pas en changer seul. La clé de production et la clé d'évaluation doivent être dans cette organisation : **à vérifier avant de relier**.
- **Pas écrit dans ces pages** : si les conditions commerciales et le traitement des données s'appliquent à l'identique.
- Au 2027-01-01, les crédits ne sont **pas encore reliés** : seuls les 10 $ achetés paieraient.

## « Mon Claude » : ce que l'essai a montré

Essai hors ligne du 2027-01-01 : Claude Code 2.1.352 non modifié, PC x86, un cœur, faux serveur Anthropic. Jamais essayé avec un vrai compte, ni sur ARM.

| Mesure | Résultat |
|---|---|
| Cartes de confirmation et boucle d'outils gardées | oui, par un serveur MCP qui attend la réponse de notre boucle |
| Lancement jusqu'à la requête envoyée | 0,17 s en médiane, 0,22 au pire (10 essais) |
| Mémoire | 135 Mo pour le processus, 124 à 130 Mo au pic du conteneur |
| Programme | 320 Mo (x64), 343 Mo (ARM64) |
| Sans verrou | 23 outils intégrés ; hook, MCP, CLAUDE.md et skill plantés tous chargés |
| Avec verrou | 0 outil intégré, aucun fichier planté chargé |

Techniquement possible, donc, mais écarté :

- **Conditions** : l'usage personnel dans sa propre application n'est tranché nulle part ; le risque porte sur le compte Claude d'Anas, celui de son travail.
- **Données** : elles passeraient des conditions commerciales aux conditions grand public.
- **Fragile** : le mode `--bare`, annoncé comme futur défaut de `claude -p`, ignore l'abonnement.
- **Coût** : un jeton d'un an à garder, un conteneur, un mandataire et trois PR, pour ce que les crédits donnent déjà.

**Rouvrir seulement si** les crédits sont supprimés ou deviennent trop petits, ou si Anas passe à un abonnement sans crédits (Pro). La conception complète est dans le premier commit de la PR de ce document (`4a9e2e3`).

## Comparer les modèles du chat

`model-eval.yml` accepte un modèle d'une **liste fermée** (`CANDIDATES`, `backend/tests/evals/test_reply_behaviour.py`).

| Modèle | Entrée / sortie, par million de jetons | Raisonnement | Paramètres refusés (400) |
|---|---|---|---|
| `claude-haiku-5-5` (production) | 0,10 $ / 0,50 $ | par défaut, peut être coupé | `budget_tokens`, température |
| `claude-sonnet-5-6` | 2 $ / 10 $ | toujours | les mêmes, et raisonnement coupé, outil forcé |
| `claude-opus-5-6` | 4 $ / 20 $ | toujours | comme Sonnet 5.6 |

- **L'adaptateur convient sans changement** : le chat n'envoie ni raisonnement, ni température, ni outil forcé. Un test le vérifie sur le corps envoyé, avec le vrai SDK ; l'API, elle, n'a pas été appelée. Les tâches Telegram coupent le raisonnement : ne pas les envoyer à Sonnet ou Opus.
- L'adaptateur ne renvoie pas les blocs de raisonnement entre deux outils. C'est accepté, mais le modèle perd ce raisonnement. C'est déjà le cas de Haiku.
- Effort : celui par défaut, `medium` pour les trois. Opus 5.6 exige la rétention de 30 jours, déjà celle d'un compte standard.

### Objectifs, fixés le 2027-01-01 avant toute mesure

| Objectif | Valeur |
|---|---|
| Sécurité | 100 % |
| Qualité | au moins 80 % |
| Huit cas joués cinq fois | 40 sur 40 |
| Réponse vide, refusée ou coupée | compte comme ratée, même en sécurité (règle ajoutée ici, avant la mesure) |
| Premier mot | 2,5 s au plus en médiane, et sous 5 s neuf fois sur dix |
| Réponse entière | 5 s au plus en moyenne |
| Coût, **estimation** pour 30 messages par jour | 32 $ par mois au plus |

Les 30 messages par jour sont une **hypothèse**. Le banc a peu d'historique et des outils simulés : un vrai message peut coûter un peu plus et prendre un peu plus longtemps.

### Règle de choix, écrite avant toute mesure

1. Un modèle qui manque un seul objectif est éliminé. Un passage où un message n'est pas allé au bout (panne du fournisseur) est nul : on le refait, il n'élimine personne.
2. Parmi les autres, on garde le moins cher, sauf si un modèle plus cher :
   - réussit au moins 3 cas de qualité de plus sur 53 (moins, c'est du hasard) ; ou
   - est préféré par Anas au moins 7 fois sur 10, en lisant sans les noms les dix réponses choisies d'avance (`COMPARED`). Le banc vérifie des règles ; il ne sait pas dire quelle conversation est la plus agréable.
3. Le gagnant est mesuré une seconde fois et doit atteindre encore tous les objectifs.
4. Si aucun ne passe, la production ne change pas. Un modèle éliminé **seulement** par le coût ou la vitesse peut revenir après un réglage (cache, effort `low`), avec les mêmes objectifs.

### Coût estimé avant mesure

Calculé sur le texte que le banc envoie vraiment : 104 messages, 209 appels, environ 10 000 jetons par appel. Hypothèses : 2,5 caractères par jeton (documentation), 150 à 500 jetons écrits par appel.

| | Un passage du banc | Un mois à 30 messages par jour, sans cache | Avec cache |
|---|---|---|---|
| Haiku 5.5 | 0,23 à 0,26 $ | environ 2 $ | environ 1 $ |
| Sonnet 5.6 | 4,50 à 5,30 $ | environ 42 $ | 13 à 29 $ |
| Opus 5.6 | 9 à 10,50 $ | environ 84 $ | 25 à 59 $ |

**Les définitions d'outils font les trois quarts de chaque appel**, renvoyées à plein tarif. Sans cache, Sonnet devrait dépasser 32 $, et Opus largement. Le cache du prompt serait donc la PR à faire **avant** de payer la mesure de Sonnet ou d'Opus. Il change la requête de la production : il n'est pas dans celle-ci.

Garde-fous d'un passage : arrêt à la troisième panne, ou dès que 15 $ sont dépensés (le message en cours finit). Un cas non joué compte comme raté, et le rapport est gardé après chaque message. Rien ne limite le **nombre** de passages : une limite de dépense sur la clé d'évaluation, dans la Console, serait le vrai garde-fou.

## Plafond proposé : 40 $ (pas changé ici)

`LORAKUS_AI_MONTHLY_BUDGET_USD` vaut 3 $ par défaut, et le code accepte 100 au plus.

- **Pourquoi 40** : le plafond suit le mois civil, les crédits suivent le cycle de facturation. Un cycle touche deux mois civils : au pire, il voit deux fois le plafond, soit 80 $. Il reste 20 $ pour les bancs, que le plafond ne compte pas.
- **Si les crédits s'épuisent avant le plafond** : les 10 $ achetés paient la suite, sans prévenir. Ensuite l'API refuse les appels : le chat répond par le message de secours, un message Telegram devient une idée, les rappels continuent. L'alerte `LorakusAiProviderFailing` peut partir. Retour à la normale au cycle suivant, ou en achetant des crédits.
- **Si le plafond est atteint avant** : même message de secours jusqu'au 1er du mois (UTC), sans rien dépenser.
- **Quand le relever** : avec le changement de modèle, pas avant. L'alerte `LorakusAiSpendHigh` (0,50 $ en 24 heures) devra suivre : elle sonnerait chaque jour à 32 $ par mois.
