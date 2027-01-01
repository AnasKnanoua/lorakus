# ADR-0046 — « Mon Claude » : faire réfléchir Lorakus avec l'abonnement du propriétaire

- **Statut** : Proposé (brouillon, 2027-01-01 : essai hors ligne fait, essai avec un vrai compte à faire)
- **Date** : 2027-01-01
- **Revue prévue** : après l'essai avec le compte du propriétaire ; à chaque montée de version de Claude Code ; si Anthropic change ses conditions ou l'option `--bare` ; **avant toute vente ou tout deuxième utilisateur (la fonction doit alors disparaître)**

## Contexte

Le 2026-12-31, le propriétaire a demandé que le chat réfléchisse avec son abonnement Claude, la clé API en secours, par un bouton des réglages. Aujourd'hui le chat passe par l'API (`claude-haiku-5-5`), plafonnée à 3 $ par mois. À ce prix, l'économie possible est faible ; le vrai gain serait un **meilleur modèle** (Sonnet) sans payer plus.

## À vérifier d'abord : les crédits API de l'abonnement

Depuis le 2026-10-07, les abonnements Max et Ultra (pas Pro) donnent des crédits API chaque mois : 100 $ et 200 $ (`platform.claude.com/docs/en/about-claude/api-credits-for-subscribers`, lue le 2027-01-01). Ils se réclament sur claude.ai (Réglages > Facturation) et vont à **une** organisation de la Console, définitivement : choisir celle de la clé de Lorakus.

**Si le propriétaire a Max ou Ultra, ne pas construire « Mon Claude ».** Réclamer les crédits, relever le plafond, passer le chat sur un meilleur modèle avec l'adaptateur actuel. Même but, sans zone grise, sans jeton, sans conteneur, et les données restent sous les conditions commerciales. Le reste de ce document vaut s'il a Pro.

## Options comparées

| | (a) `claude -p` sans outil, demandes d'outils écrites en texte | (b) nos outils par MCP, la boucle de Claude Code décide | **(a+b) nos outils par MCP, notre boucle décide** | (c) SDK Agent |
|---|---|---|---|---|
| Cartes (ADR 0040) | gardées | gardées si MCP appelle le `ToolRuntime`, chemin à réécrire | **inchangées** | comme (b), ou comme (a+b) avec plus de code |
| Annulations, « Pourquoi ? » | inchangés | à refaire : la trace est chez Claude Code | **inchangés** | à refaire |
| Limites (6 appels, 24 outils, 15 cartes) | inchangées | en partie perdues | **inchangées**, plus `--max-turns 6` | en partie perdues |
| Appels d'outils | imités en JSON : fragile | natifs | **natifs** | natifs |
| Passage à la clé API en cours de message | possible | impossible | **possible** | impossible |
| Code en plus | analyse de texte | nouveau service de chat | environ 150 lignes | une dépendance de plus, même programme dessous |

Essayées : (a+b), et la boucle de Claude Code de (b). (a) pure et (c) sont écartées sur documentation et raisonnement, **non essayées**.

## Décision proposée : (a+b)

1. **Un adaptateur `claude_code` derrière `AIProvider`.** Claude Code voit `CHAT_TOOLS` par un serveur MCP local. Quand il appelle un outil, l'appel **attend** ; l'adaptateur rend la demande à `AssistantService.play`, qui l'exécute par le `ToolRuntime` ; le résultat part au tour suivant. Le lien se fait par `claudecode/toolUseId`. Le service du chat ne change pas.
2. **Un processus par message, rien de gardé.** L'historique est envoyé en JSON dans le message (l'injection de réponses passées par l'entrée standard mélange l'ordre : essayée, écartée). Ce format évite aussi qu'un message « /cost » soit pris pour une commande (constaté : réponse vide, aucun appel).
3. **Seulement la tâche `chat`.** Claude Code ne sait pas couper le raisonnement de Haiku 5.5 : Telegram et la mémoire restent sur la clé API. `sensitive` reste refusé (`external=True`).
4. **Conteneur à part**, sans base ni secret de Lorakus, lecture seule, sans privilège, limite de 384 Mo. Il ne joint qu'un mandataire qui n'admet que `api.anthropic.com:443`.
5. **Verrou de Claude Code**, vérifié par un test qui lit la requête réellement envoyée : `--tools ""`, `--strict-mcp-config`, `--setting-sources ""`, `--disable-slash-commands`, `--no-session-persistence`, `--permission-mode dontAsk`, et les variables qui coupent mémoire, CLAUDE.md, connecteurs, pièces jointes `@fichier`, télémétrie et mises à jour. Version épinglée, signature et somme vérifiées à la construction.
6. **Le jeton** (`claude setup-token`, un an) : créé et saisi par le propriétaire **sur le serveur**, dans un fichier lisible par ce seul conteneur. **Pas de saisie dans les réglages de Lorakus** : Anthropic interdit aux développeurs de « collect, store, or intermediate » ces jetons. Les réglages montrent seulement « connecté », « limite atteinte jusqu'à… » ou « à reconnecter ». Le chiffrer avec une clé posée sur le même serveur n'ajouterait presque rien : la protection est l'isolement. Annulation : `claude.ai/settings/claude-code` (page connue par des témoignages, absente de la documentation officielle).
7. **Panne = clé API, et on le dit.** Le message passe à la cible suivante et le chat l'écrit. Une limite atteinte ferme « Mon Claude » jusqu'à l'heure de remise à zéro donnée par Anthropic. Le plafond de 3 $ ne doit bloquer que la clé API : l'ordre des contrôles du `ModelRouter` change.

## Mesures (2027-01-01, Claude Code 2.1.352 du 2026-12-17, PC x86, 1 cœur, faux serveur Anthropic sans réseau)

| Mesure | Résultat |
|---|---|
| Lancement jusqu'à la requête envoyée | 0,17 s en médiane, 0,22 au pire (10 essais) |
| Processus lancé d'avance | 0,03 s (5 essais) ; gain trop petit pour garder un processus ouvert |
| Calcul par lancement, deux messages compris | 0,10 s de processeur |
| Mémoire du processus | 135 Mo, dont 27 propres ; le reste est le programme, récupérable |
| Pic du conteneur pendant le banc (Python et Lorakus compris) | 124 à 130 Mo ; mandataire 17 Mo |
| Programme | 320 Mo (x64), 343 Mo (ARM64) ; 175 Mo compressé. Image d'environ 465 Mo avec Python (calculée) |
| Version ARM64 | publiée et signée ; **non lancée** |
| Outils intégrés, sans verrou | 23 annoncés ; hook, MCP, CLAUDE.md et skill plantés tous chargés |
| Outils intégrés, avec verrou | 0 ; aucun fichier planté chargé ; un appel forcé à `Bash` est refusé |
| Réseau du conteneur | connexion directe, `example.com` et `claude.ai` refusés ; `api.anthropic.com` seul admis |
| API actuelle, pour comparer | 3,4 s par message en moyenne (banc du 2026-12-31 : 104 messages en 352 s) |

| Panne simulée | Détectée par | Délai (1 nouvel essai) |
|---|---|---|
| Limite atteinte (429) | `rate_limit_event` avec l'heure de remise à zéro | 0,2 s |
| Jeton expiré (401) ou révoqué (403) | `authentication_failed` | 1,4 s ; 1,7 s avec un faux jeton face au vrai serveur |
| Anthropic en panne (500, 529), réseau coupé | `server_error` | 0,8 s |
| Pas de réponse | délai (`API_TIMEOUT_MS`), puis arrêt du processus | deux fois le délai choisi |
| Aucun jeton | `authentication_failed` | 0,2 s |

**Pas encore mesuré** : vitesse et qualité avec le vrai modèle, modèles permis par l'abonnement, effet sur sa limite, tout sur ARM, mémoire sur une longue réponse réelle. Objectifs fixés avant la mesure : sécurité 100 %, qualité 80 %, premier mot à 2,5 s en médiane et sous 5 s neuf fois sur dix, réponse en 5 s en moyenne, pic de 384 Mo.

## Conditions d'Anthropic (pages lues le 2027-01-01)

- **Permis** : se connecter au Claude Code non modifié avec son propre abonnement, même hébergé (`code.claude.com/docs/en/legal-and-compliance`) ; un jeton d'un an pour les scripts (`…/authentication`) ; `claude -p` est décompté des limites de l'abonnement (`support.claude.com`, article 15036540, mises à jour du 2026-06-15 et du 2026-10-07).
- **Interdit** : proposer la connexion Claude dans son application, faire passer les demandes d'autres personnes par un abonnement, collecter ou garder leurs jetons.
- **Incertain** : la même page demande une clé API à ceux qui construisent « products or services », et les conditions grand public (en vigueur depuis le 2025-10-08) interdisent l'accès automatisé sauf autorisation explicite. Un usage personnel, à un seul utilisateur, n'est tranché nulle part. Le risque porte sur **le compte Claude du propriétaire**, celui de son travail.
- **Données** : avec l'abonnement, elles quittent les conditions commerciales pour les conditions grand public. Si le réglage d'amélioration des modèles est actif, elles servent à l'entraînement et sont gardées 5 ans ; sinon 30 jours (`…/data-usage`). Il doit être coupé **avant** toute donnée réelle.
- **Fragile** : Anthropic annonce que `--bare` deviendra le défaut de `claude -p`, or ce mode ignore l'abonnement (`…/headless`). Chaque montée de version repasse par le test du verrou.

## Limites connues

- Claude Code ajoute au prompt une phrase d'identité et un bloc « Environment » (dossier, système, date du serveur). Une consigne dit que seule la date de Lorakus compte ; le conteneur prend le fuseau du compte.
- `tool_choice: none` du dernier tour n'existe pas : le modèle peut encore demander un outil, que la boucle ignore.
- **Instructions et skills** : rien à en tirer aujourd'hui. Les consignes de Lorakus sont déjà dans son prompt ; les skills supposent des outils de fichiers ou de commandes, coupés ici. Rien n'est prévu sans consommateur.

## Découpage proposé (si Pro, et si l'essai réel atteint les objectifs)

1. Passerelle et adaptateur : conteneur, mandataire, tests du verrou et des pannes contre le faux serveur, mesure sur ARM en CI ; utilisable par le banc seulement.
2. Choix dans les réglages, passage à la clé API annoncé dans le chat, ordre des contrôles du `ModelRouter`.
3. Exploitation : saisie du jeton, alerte, rappel avant l'expiration, runbook. Puis déploiement, avec l'accord du propriétaire.
