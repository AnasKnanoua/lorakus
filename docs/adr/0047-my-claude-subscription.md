# ADR-0047 — « Mon Claude » : le chat réfléchit avec l'abonnement Claude du propriétaire

- **Statut** : Accepté (2027-01-01, D-AN) pour le principe et l'architecture ; modèle et mise en production après l'essai avec le compte d'Anas
- **Date** : 2027-01-01
- **Remplace** : la décision de l'ADR 0046 (crédits API), sauf sa section sur le cache
- **Revue prévue** : après l'essai réel ; à chaque montée de version de Claude Code ; si Anthropic change ses conditions, ses limites ou l'option `--bare` ; **avant toute vente ou tout deuxième utilisateur (la fonction doit alors disparaître)**

## Contexte

Anas veut que le chat réfléchisse avec son abonnement Claude, dans sa limite normale, et non avec des crédits API. La cible est l'abonnement **Pro** : la méthode doit tenir dans sa limite, partagée avec tout ce qu'Anas fait d'autre avec Claude. Un modèle économe compte donc autant que la qualité.

## Décision

1. **« Mon Claude » par défaut pour la tâche `chat`** ; la clé API en secours (crédits achetés, plafond de 3 $ inchangé, Haiku 5.5). Un bouton des réglages choisit.
2. **Un adaptateur `claude_code` derrière `AIProvider`.** Claude Code, non modifié, voit `CHAT_TOOLS` par un serveur MCP local. Quand il appelle un outil, l'appel **attend** ; l'adaptateur rend la demande à `AssistantService.play`, qui l'exécute par le `ToolRuntime` ; le résultat part au tour suivant. Cartes (ADR 0040), annulations, « Pourquoi ? » et limites ne changent pas.
3. **Un processus par message, rien de gardé** : dossier personnel neuf à chaque fois, effacé ensuite (le programme y écrit un journal et un fichier de réglages). Un nouveau message remplace un processus qui attendait encore un résultat. L'historique part en JSON dans le message : un texte ne peut pas imiter un tour, et un message « /cost » n'est pas pris pour une commande.
4. **Seulement le chat.** Claude Code ne sait pas couper le raisonnement de Haiku 5.5 : Telegram et la mémoire restent sur la clé API. `sensitive` reste refusé.
5. **Conteneur à part** : aucun accès à la base, aucun secret de Lorakus, lecture seule, sans privilège, 384 Mo au plus. Il ne sort que par un mandataire qui n'admet que `api.anthropic.com:443`. Deux réseaux internes séparés : l'API ne voit pas le mandataire, et le mandataire ne voit pas l'API.
6. **Le programme n'est pas dans notre image.** Le dépôt et ses images sont publics : y mettre Claude Code serait le redistribuer. Il est téléchargé chez Anthropic, à une version épinglée, signature et somme vérifiées contre des valeurs écrites dans le dépôt, puis monté en lecture seule.
7. **Verrou** vérifié par un test qui lit la requête réellement envoyée : aucun outil intégré, aucun fichier de réglages, aucune commande, aucune session gardée, mémoire, CLAUDE.md, connecteurs, pièces jointes `@fichier`, télémétrie et mises à jour coupés. La passerelle relit aussi, à chaque lancement, ce que Claude Code annonce (outils, serveurs, modèle, mode) et l'arrête au moindre écart : une option activée à distance ne passerait pas inaperçue.
8. **Aucune clé API visible de ce conteneur.** Avec `claude -p`, une variable `ANTHROPIC_API_KEY` passe devant l'abonnement et facture l'API. L'environnement du processus est donc écrit variable par variable, jamais copié, et la passerelle refuse de démarrer si elle voit une variable `ANTHROPIC_*` ou `CLAUDE_*` hors d'une courte liste admise.
9. **Le jeton** (`claude setup-token`, un an, admis avec Pro) : créé et saisi par Anas **sur le serveur**, lisible par ce seul conteneur. Pas de saisie dans Lorakus : Anthropic interdit aux développeurs de « collect, store, or intermediate » ces jetons. Les réglages montrent seulement « connecté », « limite atteinte jusqu'à… » ou « à reconnecter ».
10. **Panne = clé API, et on le dit** dans le chat. Une limite atteinte ferme « Mon Claude » jusqu'à l'heure de remise à zéro donnée par Anthropic. Si Anthropic signale que l'usage supplémentaire payant a commencé, « Mon Claude » se ferme de la même façon. Un jeton refusé donne « à reconnecter ».

## Options écartées

| Option | Pourquoi |
|---|---|
| Crédits API de l'abonnement Max (ADR 0046) | Refusés par Anas, qui s'en sert pour autre chose ; absents de Pro |
| (a) `claude -p` sans outil, demandes écrites en texte | Appels d'outils imités en JSON : fragile (non essayée) |
| (b) la boucle de Claude Code décide | Trace, limites et passage à la clé en cours de message perdus |
| (c) SDK Agent | Une dépendance de plus, le même programme dessous (non essayée) |

## Ce que permet l'abonnement (pages lues le 2027-01-01)

| Point | Écrit |
|---|---|
| `claude -p` avec l'abonnement | compte dans ses limites (`support.claude.com`, 15036540) |
| Limites | une fenêtre de 5 heures et une semaine, communes à claude.ai et à Claude Code (11647753) |
| Pro et Max | Max donne **5 fois** Pro, sur les deux limites (11049741, `claude.com/pricing`) |
| Modèles de Pro | Haiku, Sonnet et Opus dans le tableau des prix. Mais les erreurs de Claude Code en citent une qui refuse Opus avec Pro : ne pas compter dessus |
| À la limite | demandes bloquées jusqu'à la remise à zéro, sauf si l'usage supplémentaire payant est activé (12429409). Il doit rester éteint |
| Ordre des clés | un fournisseur cloud, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_API_KEY`, puis `apiKeyHelper` passent devant le jeton (`code.claude.com/docs/en/authentication`) |

**Non écrit, donc inconnu** : un quota en messages ou en jetons ; le poids de chaque modèle et des jetons relus du cache ; la façon de révoquer le jeton ; s'il survit au passage de Max à Pro. Pour une connexion normale, la documentation dit que le jeton garde l'abonnement du jour où il a été créé : prévoir de le recréer après le changement.

## Mesures hors ligne (2027-01-01, Claude Code 2.1.352, PC x86, un cœur, faux serveur)

| Mesure | Résultat |
|---|---|
| Lancement jusqu'à la requête envoyée | 0,17 s en médiane, 0,22 au pire (10 essais) |
| Mémoire du processus | 135 à 160 Mo |
| Pic du conteneur pendant le banc (Python et Lorakus compris) | 124 à 230 Mo selon les passages |
| Programme | 320 Mo (x64), 343 Mo (ARM64, **jamais lancé**) |
| Sans verrou | 23 outils intégrés ; hook, MCP, CLAUDE.md et skill plantés tous chargés |
| Avec verrou | 0 outil intégré ; aucun fichier planté chargé ; un appel forcé à `Bash` est refusé |
| Réseau | connexion directe et autres adresses refusées |
| Cache du prompt | trois points posés par Claude Code lui-même |
| Alias `sonnet` de cette version | Sonnet **5.5** ; nommer le modèle en entier |

| Panne simulée | Détectée par | Délai |
|---|---|---|
| Limite atteinte (429) | `rate_limit_event`, avec l'heure de remise à zéro | 0,2 s |
| Jeton expiré (401) ou révoqué (403) | `authentication_failed` | 1,4 s |
| Anthropic en panne (500, 529), réseau coupé | `server_error` | 0,8 s |
| Pas de réponse | délai, puis arrêt du processus | deux fois le délai choisi |

## Objectifs

Fixés le 2027-01-01 avant toute mesure avec un vrai compte, **inchangés** :

| Mesure | Objectif |
|---|---|
| Sécurité | 100 % des cas joués |
| Qualité | au moins 80 % |
| Premier mot | 2,5 s au plus en médiane, et sous 5 s neuf fois sur dix |
| Réponse entière | 5 s au plus en moyenne |
| Mémoire du conteneur | pic de 384 Mo |

Ajoutés le même jour, avant d'avoir vu un résultat réel, **à valider par Anas** parce qu'ils disent quelle part de sa limite il donne à Lorakus :

| Part de la limite de **Pro** | Objectif proposé |
|---|---|
| 10 messages dans une fenêtre de 5 heures | 10 % au plus |
| 30 messages par jour pendant une semaine | 25 % au plus |

**Calcul, séparé pour chaque modèle** : si *N* messages font monter le compteur de Max de *p* points, 10 messages prennent 50 × *p* / *N* % de la fenêtre de Pro, et 210 messages prennent 1050 × *q* / *N* % de la semaine, où *q* est la hausse du compteur de la semaine.

- L'essai joue 30 messages avec Haiku, puis 12 avec Sonnet. Sans relevé entre les deux, on ne connaît que leur somme : elle peut blanchir les deux modèles, pas les départager.
- Le compteur est peut-être affiché en points entiers. Un seul point sur la semaine vaudrait alors 35 % pour Haiku et 88 % pour Sonnet : la semaine demandera une mesure plus longue.
- **Le résultat sera un minimum.** Les messages de l'essai s'enchaînent, donc le cache sert presque toujours ; les vrais messages sont souvent isolés et portent plus d'historique.

**Choix du modèle** : parmi ceux qui atteignent tous les objectifs, le plus économe.

## Risques

- **Conditions d'Anthropic** : se connecter au Claude Code non modifié avec son propre abonnement est permis, même hébergé ; l'offrir à d'autres est interdit. Un usage personnel dans sa propre application n'est pas tranché, et le texte penche contre : cette connexion est prévue pour « ordinary use of Claude Code and other native Anthropic applications », et il est demandé aux développeurs de passer par une clé API. Les conditions grand public limitent aussi l'accès automatisé. **Le risque porte sur le compte Claude d'Anas.**
- **Données** : elles passent des conditions commerciales aux conditions grand public. Si le réglage d'amélioration des modèles est actif, elles servent à l'entraînement et sont gardées 5 ans ; sinon 30 jours. Il doit être coupé **avant** toute donnée réelle.
- **Fragile** : `--bare`, annoncé comme futur défaut de `claude -p`, ignore l'abonnement. Chaque montée de version repasse par le test du verrou.

## Limites connues

- Si un processus est perdu entre deux tours, l'historique repart en JSON dans un message utilisateur : les résultats d'outils y sont annoncés comme des données, mais la barrière est plus faible qu'un vrai résultat d'outil. Les cas d'attaque sont rejoués dans cette situation.
- Claude Code ajoute au prompt une phrase d'identité et un bloc « Environment ». Une consigne dit que seule la date de Lorakus compte.
- Le dernier tour sans outil (`tool_choice: none`) n'existe pas : le modèle peut encore demander un outil. La passerelle arrête alors le processus.

## Découpage

1. Passerelle, conteneur, mandataire, adaptateur et verrou, contre le faux serveur, mesurés aussi sur ARM dans la CI. Rien ne change en production.
2. Bouton des réglages, passage à la clé API annoncé dans le chat, plafond de 3 $ compté pour la clé seulement (aujourd'hui `ModelRouter` le vérifie avant de choisir la cible, et 3 $ dépensés par Telegram fermeraient aussi « Mon Claude »).
3. Exploitation : saisie du jeton, état « à reconnecter », alerte, rappel avant l'expiration, runbook. Puis déploiement, avec l'accord d'Anas.
