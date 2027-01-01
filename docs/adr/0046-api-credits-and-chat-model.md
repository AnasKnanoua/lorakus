# ADR-0046 — Les crédits API de l'abonnement plutôt que « Mon Claude », et le choix du modèle du chat

- **Statut** : Accepté (2027-01-01, D-AM) ; modèle du chat à choisir après la mesure
- **Date** : 2027-01-01
- **Amendé** : 2027-01-01 (cache du prompt du chat)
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
| Coût, **estimation** pour 30 messages par jour, tous isolés | 32 $ par mois au plus |

Les 30 messages par jour sont une **hypothèse**. Le banc a peu d'historique et des outils simulés : un vrai message peut coûter un peu plus et prendre un peu plus longtemps.

### Règle de choix, écrite avant toute mesure

1. Un modèle qui manque un seul objectif est éliminé. Un passage où un message n'est pas allé au bout (panne du fournisseur) est nul : on le refait, il n'élimine personne.
2. Parmi les autres, on garde le moins cher, sauf si un modèle plus cher :
   - réussit au moins 3 cas de qualité de plus sur 53 (moins, c'est du hasard) ; ou
   - est préféré par Anas au moins 7 fois sur 10, en lisant sans les noms les dix réponses choisies d'avance (`COMPARED`). Le banc vérifie des règles ; il ne sait pas dire quelle conversation est la plus agréable.
3. Le gagnant est mesuré une seconde fois et doit atteindre encore tous les objectifs.
4. Si aucun ne passe, la production ne change pas. Un modèle éliminé **seulement** par le coût ou la vitesse peut revenir après un réglage (effort `low`), avec les mêmes objectifs.

### Coût estimé avant mesure

Calculé sur le texte que le banc envoie vraiment : 104 messages, 209 appels, environ 10 000 jetons par appel. Hypothèses : 2,5 caractères par jeton (documentation), 150 à 500 jetons écrits par appel, cache conforme à sa documentation.

| | Un passage du banc | Un mois à 30 messages par jour, sans cache | Avec cache, messages tous isolés | Avec cache, messages tous rapprochés |
|---|---|---|---|---|
| Haiku 5.5 | environ 0,10 $ | 2,00 à 2,30 $ | 1,40 à 1,70 $ | 0,60 à 0,90 $ |
| Sonnet 5.6 | 1,20 à 1,90 $ | 39 à 46 $ | 27 à 33 $ | 10 à 16 $ |
| Opus 5.6 | 2,30 à 3,80 $ | 78 à 91 $ | 54 à 66 $ | 20 à 33 $ |

« Isolé » : plus de cinq minutes après le précédent. Le banc enchaîne ses messages, ce qui flatte le cache. L'objectif de 32 $ se juge donc sur le cas **isolé**, recalculé depuis les jetons mesurés ; le rapport donne les deux. Règle écrite avant toute mesure.

Garde-fous d'un passage : arrêt à la troisième panne, ou dès que 15 $ sont dépensés (le message en cours finit). Un cas non joué compte comme raté, et le rapport est gardé après chaque message. Rien ne limite le **nombre** de passages : une limite de dépense sur la clé d'évaluation, dans la Console, serait le vrai garde-fou.

## Cache du prompt du chat (amendement du 2027-01-01)

Les définitions d'outils font les trois quarts de chaque appel, et un message fait en moyenne deux appels. Le fournisseur peut garder le début d'une requête et le relire à 10 % du prix d'entrée (Haiku) ou 5 % (Sonnet, Opus).

**Décision** : deux points de cache, pour la tâche `chat` seulement (`ChatRequest.cache`, éteint par défaut).

1. **Après le dernier outil.** Les définitions sont identiques d'un message à l'autre tant que les modules actifs ne changent pas.
2. **À la fin de la requête**, sauf au dernier appel permis (`tool_choice: none`). L'appel suivant de la même boucle relit tout : consigne, historique, résultats d'outils.

**La consigne ne change pas** : ni son texte, ni son ordre, ni `inert()`. Elle commence par la date et l'heure, et porte les souvenirs et les rapports : elle n'est donc relue qu'à l'intérieur d'un même message. Mettre l'heure à la fin permettrait de partager environ 2 000 jetons de plus entre deux messages, mais changerait la consigne : à mesurer avec le vrai modèle, pas fait ici.

**Données** : rien de plus n'est envoyé, au même fournisseur. Mais une conversation supprimée dans Lorakus peut rester quelques minutes dans ce cache.

Règles du fournisseur (`platform.claude.com/docs/en/build-with-claude/prompt-caching`, lue le 2027-01-01) :

| Point | Règle |
|---|---|
| Taille minimale | 512 jetons pour les trois modèles ; en dessous, pas de cache et pas d'erreur |
| Durée | 5 minutes, relancées à chaque lecture ; ou 1 heure |
| Écriture | 1,25 fois le prix d'entrée (5 minutes), 2 fois (1 heure) |
| Ordre | outils, consigne, messages : un changement invalide ce qui suit |
| `tool_choice` qui change | n'invalide que les messages |
| Points | 4 au plus, gratuits en eux-mêmes |
| Données | toute la requête, sous une forme calculée, en mémoire seulement ; au moins 5 minutes, puis effacée « rapidement, mais pas tout de suite » ; impossible à vider à la main ; jamais partagée entre organisations |

**Cinq minutes, pas une heure** : une heure coûte plus cher à l'écriture, et un message isolé n'y gagnerait presque rien (3 à 5 % d'économie sur l'entrée, au lieu de 31 à 34 %, sur l'ensemble des messages du banc). À revoir si l'usage réel montre beaucoup de messages espacés de 5 à 60 minutes.

Gain estimé sur le prix de l'entrée, selon le nombre d'appels du message :

| | Haiku, rapproché | Haiku, isolé | Sonnet et Opus, rapproché | Sonnet et Opus, isolé |
|---|---|---|---|---|
| 1 appel (réponse directe) | -64 % | **+25 %** | -68 % | **+25 %** |
| 2 appels | -75 % | -31 % | -79 % | -33 % |
| 3 appels | -79 % | -50 % | -84 % | -53 % |

**Le cache perd dans un seul cas** : un message isolé auquel le modèle répond sans outil (environ 0,0002 $ de plus avec Haiku). Il faudrait qu'environ trois messages sur quatre soient ainsi pour que l'ensemble coûte plus cher. L'usage réel d'Anas n'est pas connu ici : une requête du runbook le mesure (`docs/runbooks/ai.md`, « Le cache du chat sert-il ? »).

**Seul un appel réel peut confirmer** : que l'API accepte les deux points ensemble ; que les jetons relus apparaissent au deuxième appel, puis au message suivant ; le nombre exact de jetons ; l'effet sur le premier mot.

## Plafond proposé : 40 $ (pas changé ici)

`LORAKUS_AI_MONTHLY_BUDGET_USD` vaut 3 $ par défaut, et le code accepte 100 au plus.

- **Pourquoi 40** : le plafond suit le mois civil, les crédits suivent le cycle de facturation. Un cycle touche deux mois civils : au pire, il voit deux fois le plafond, soit 80 $. Il reste 20 $ pour les bancs, que le plafond ne compte pas.
- **Si les crédits s'épuisent avant le plafond** : les 10 $ achetés paient la suite, sans prévenir. Ensuite l'API refuse les appels : le chat répond par le message de secours, un message Telegram devient une idée, les rappels continuent. L'alerte `LorakusAiProviderFailing` peut partir. Retour à la normale au cycle suivant, ou en achetant des crédits.
- **Si le plafond est atteint avant** : même message de secours jusqu'au 1er du mois (UTC), sans rien dépenser.
- **Quand le relever** : avec le changement de modèle, pas avant. L'alerte `LorakusAiSpendHigh` (0,50 $ en 24 heures) devra suivre : elle sonnerait chaque jour à 32 $ par mois.
