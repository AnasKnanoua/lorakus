# PR 65 : « La feuille », décision et découpage

> **Remplacé par « Listes » le 2026-12-25 (D-AC, [refonte](../refonte/README.md))**, sauf le tri des phrases par des règles et 65c. Gardé pour mémoire.

Le 2026-12-24, le propriétaire a choisi **La feuille** parmi trois maquettes (décision D-U). Les trois restent dans [index.html](index.html), à ouvrir dans un navigateur ; `index.html#feuille` ouvre directement la maquette retenue. Tout ce qu'on y voit est inventé. L'inventaire des 46 blocs actuels (où va chacun, et pourquoi) est en bas de la même page.

**Statut : découpage et ajouts validés par le propriétaire le 2026-12-24, revus le 2026-12-25 pour la version 2. 65a et 65b sont faites (2026-12-25).**

**Version 2 (2026-12-25).** Après essai de l'application, le propriétaire la trouve trop chargée en texte et en petites icônes, terne, et s'y perd. Une deuxième maquette répond à cela : [v2.html](v2.html), avec ses [critères et mesures](criteres-v2.md) et la [recherche](recherche-v2.md) qui les fonde.

| Point de la version 2 | État |
| --- | --- |
| Couleurs **Lagon** (fond bleu-vert de nuit, action jaune, une couleur franche par type) | **choisi par le propriétaire le 2026-12-25** (D-Z) |
| **Ciel** comme thème clair | proposition de Claude, pas encore choisie par le propriétaire |
| Trois destinations toujours visibles : Noter, Quoi faire, Mes choses | **validé par le propriétaire le 2026-12-25** (D-Z) |
| L'orbe veut dire « Parler », et devient le bouton principal de chaque écran | dessiné ainsi dans la maquette que le propriétaire a essayée ; il ne s'est pas prononcé sur ce point à part |

À la question « as-tu réussi les cinq missions sans te perdre ? », il a répondu : « Oui, sans me perdre ». C'est son ressenti ; aucun chiffre n'a été relevé.

## Ce qui était décidé avec la version 1

La version 2 remplace deux de ces points : « L'orbe est le seul bouton » (il y a maintenant trois destinations, et l'orbe parle) et la cible tactile de 44 px (48 px).

- **Accueil** : une page blanche où l'on écrit. La phrase est rangée en idée, projet ou devoir, et le rangement se voit et se corrige avant de valider.
- **L'orbe est le seul bouton** : « Noter » s'il y a du texte, « Quoi faire ? » sinon.
- **Le reste** : « Mes choses » (devoirs, projets, idées, révisions) à un appui, tout ce qui se règle dans « Réglages ».
- **Tri par des règles, sans IA** : quelques mots et une date suffisent, le résultat est immédiat et corrigeable. Une phrase notée ne part chez aucun fournisseur d'IA. Un modèle de langage serait plus lent, et le ML n'a pas de données ici.
- **Écarts** : 4, 8, 12, 20, 32, 52 (Fibonacci × 4), soit les crans Tailwind 1, 2, 3, 5, 8, 13. Pour les écarts seulement ; une cible tactile fait 44 px au minimum.

## Trois ajouts à la maquette, validés par le propriétaire

La maquette ne les montrait pas, ou les montrait autrement.

1. **Poser une question.** Sur la maquette, tout ce qu'on écrit est noté. Un quatrième choix s'ajoute, **« Demander »**, choisi tout seul si la phrase finit par « ? » ou commence par « Rappelle-moi » : elle ouvre alors une conversation, comme aujourd'hui. Sans lui, le chat serait perdu.
2. **Un devoir sans date.** La maquette l'acceptait. Lorakus demande la date avant de noter (demain, vendredi, dans une semaine, autre), car sans date aucun rappel ne peut partir. Le texte reste dans le champ en attendant.
3. **Un projet avec une date.** La maquette ignorait la date. Si la phrase en contient une, Lorakus crée une première étape datée, « Finir le projet ». Aujourd'hui un projet sans étape datée ne déclenche jamais de rappel.

## Les PR

Chacune est utile seule et laisse les écrans existants en état de marche. Un ancien écran n'est remplacé que dans la PR qui reprend tout ce qu'il faisait. La taille est une estimation.

| PR | Ce qui change pour toi | Serveur | Dépend de | Taille |
| --- | --- | --- | --- | --- |
| **65a** Arriver d'une notification | Toucher une notification ouvre un seul écran : « Commence maintenant », avec « Je commence », « Plus tard » et « J'ai fini » | 2 routes | PR du rappel de révision | Moyenne |
| **65b** « Quoi faire ? » | Un bouton donne une seule chose à faire, et « Autre chose » passe à la suivante | 1 route | 65a | Petite |
| **Couleurs** Lagon | Les écrans d'aujourd'hui prennent les nouvelles couleurs, sans changer de forme | Rien | D-Z | Petite |
| **Navigation** | Trois endroits toujours visibles en bas : Noter, Quoi faire, Mes choses. « Réglages » s'ouvre depuis « Mes choses » | Rien | Couleurs | Moyenne |
| **65c** Devoir sans cours (fait, D-AI), projet daté (pas fait) | Un devoir se note sans choisir de cours ; un projet peut avoir une date | 1 migration | | Moyenne |
| **65d** Tout noter | « Noter » range aussi les devoirs et les projets, avec « Annuler » | Rien | Navigation, 65c | Moyenne |
| **65e** La feuille | Le nouvel accueil, avec l'orbe pour parler | Rien | 65d | Moyenne |
| **65f** Mes choses | Les listes et une fiche par chose, au lieu des pages Cours et Projets | 2 routes | Navigation, 65c | Grande |
| **65g** Fin de l'ancien menu | Les conversations passent dans Réglages ; la barre latérale disparaît | Rien | 65e, 65f, pages dessinées | Moyenne |
| **65h** Nettoyage | Mémoire, Calendriers, Notifications, Mes données, Ma journée et la conversation prennent leur nouvelle forme | Rien | 65g, pages dessinées | Moyenne |

Chaque PR demande un déploiement, donc l'accord du propriétaire ; plusieurs peuvent partir ensemble. Aucune ne demande de clé ni d'action sur le serveur.

**Ordre** : celui du tableau. La navigation passe devant 65c, parce que « je m'y perds » est la plainte la plus forte. Règle : **aucun écran ne disparaît avant que sa fonction soit reprise ailleurs**. Jusqu'à 65g, l'ancien menu reste donc ouvert à côté de la nouvelle barre.

**Pages dessinées ensuite** (`v2-pages.html`, 2026-12-25) : conversation, Ma journée, Rappels, Mémoire, Cours et agenda, Conversations, Compte, et la version ordinateur. **En attente de l'avis du propriétaire** : leur nouvelle version n'est pas codée avant.

- **Réglages** a cinq entrées, avec Conversations, au lieu de quatre. **Ma journée** s'ouvre depuis « Quoi faire » : c'est là que les rappels apparaissent.
- **Carte à confirmer** : ses deux boutons restent dans la carte. L'orbe se cache tant qu'elle attend, pour qu'un appui au même endroit ne puisse pas confirmer par erreur.
- **Mémoire** : la recherche et la catégorie sous chaque souvenir remplacent les filtres et les groupes repliés.
- **Ordinateur** : les trois endroits à gauche, la liste au milieu, la chose ouverte à droite.
- Mesuré comme la version 2, avec les mêmes seuils (30 écrans, sombre et clair, 412, 360 et 1 280 px) : 18 mots par écran en moyenne, 17 pour la conversation, 32 au plus ailleurs (seuil : 40) ; aucune icône sans mot, aucune cible sous 48 px, axe sans défaut (contraste de 4,5:1 ; les 7:1 du texte courant n'ont pas été mesurés). Pas essayé sur un vrai téléphone.
- La recherche par le sens, « Synchroniser », les erreurs de chargement et l'organisation de la journée gardent leur fonction, mais ne sont pas toutes dessinées.

### 65a : arriver d'une notification

- **Frontend** : nouveau `features/now/NowScreen.tsx` et sa route `/maintenant` (`router.tsx`) ; `api/notifications.ts`, `api/planning.ts`, `lib/queries.ts` ; la fenêtre « Pourquoi ? » de `features/today/Reminders.tsx` sort dans son propre fichier pour servir aux deux écrans ; `/today?signal=…` redirige vers `/maintenant`. `sw.js` ne change pas : l'adresse envoyée contient déjà l'identifiant du rappel, que l'application ignore aujourd'hui.
- **Serveur** :
  - `GET /api/v1/notifications/cards/{id}` : la carte, son état et sa tâche (identifiant, titre, échéance, durée). Il la faut, car `GET /cards` rend trois cartes au plus et omet celles déjà fermées.
  - `POST /api/v1/planning/tasks/{id}/complete`, avec le temps passé facultatif : `complete_task` existe et prévient déjà le module, il manque la route.
  - « Je commence » n'a besoin de rien : c'est l'action `close` d'aujourd'hui (le bouton « OK »). Le rappel se tait ; le retard, lui, sera toujours signalé.
  - `focus/watch.py` : la notification finit par « Ouvre Ma journée pour… » ; cette phrase est retirée, puisque la toucher ouvre le nouvel écran. Ce texte est écrit par le code : aucun banc à refaire.
- **Fait autrement que prévu** : « J'ai fini » demande une seconde réponse (le temps passé) avant d'enregistrer quoi que ce soit, car terminer ne se défait pas ; la maquette disait « Bravo » d'abord. « Plus tard » donne une nouvelle notification, à une heure choisie par Lorakus et dite à l'écran (D-Y, PR suivante ; D-W, sans notification, n'a pas été gardée). Le plan ZAP ne change pas : il ne demande que les routes GET sans paramètre.
- **Cas à couvrir** : tâche déjà finie ou supprimée, rappel expiré, rappel sans tâche (révisions : sa propre page).
- **Fichiers du serveur** : `api/routes/notifications.py`, `api/routes/planning.py`, `core/signals/service.py`, `lorakus_modules/focus/watch.py`, contrat OpenAPI.

### 65b : « Quoi faire ? »

- **Frontend** : `NowScreen` sert aussi sans rappel ; bouton « Quoi faire ? » sur l'accueil actuel et dans Ma journée ; lien « Voir ma journée ».
- **Serveur** : `GET /api/v1/planning/next`, cinq tâches ouvertes au plus, chacune avec sa raison écrite par le code. Ordre : retards, puis urgence (`core/signals/urgency.py`, la règle des rappels), puis échéance, puis étapes de projet sans date. Ainsi le bouton et les notifications ne se contredisent jamais. Si une tâche a une carte de rappel en cours, la route rend aussi son identifiant : « Je commence » ferme alors la carte, sinon une notification partirait pour une tâche déjà commencée. Le plan de Ma journée ne suffit pas : il est vide tant qu'aucune plage de travail n'est donnée.
- **Fait autrement que prévu** : une seule proposition par tâche ; d'une tâche découpée, c'est la prochaine étape, sinon « Autre chose » montrerait cinq étapes du même devoir. Les tâches personnelles sans date passent à la fin, comme les étapes de projet. La raison est affichée sous le titre : le bouton « Pourquoi ? » de la maquette n'a plus d'objet. Aucune tâche ouverte : l'écran propose de noter une idée, un devoir ou un projet.
- **Fichiers du serveur** : `api/routes/planning.py`, `core/signals/suggestions.py` (fonction pure et ses tests), `infra/zap/baseline.yaml`, contrat OpenAPI.

### Couleurs

- **Frontend** : les jetons de `styles.css`, thème sombre et thème clair ; la couleur de la barre du téléphone (`index.html`, `manifest.webmanifest`). Aucun composant ne change de forme.
- **Une couleur par type** : elle arrive avec le premier écran qui s'en sert (les blocs de « Mes choses », PR Navigation). Aucun écran actuel ne distingue les types par la couleur.
- **Thème clair** : une version claire de Lagon. « Ciel » attend le choix du propriétaire.

### Navigation

- **Frontend** : une barre de trois destinations avec leur mot, dans `ChatLayout.tsx` (en bas sur téléphone). « Quoi faire » ouvre `/maintenant`. « Mes choses » ouvre une nouvelle page : quatre blocs de couleur (devoirs, projets, idées, révision) qui mènent aux pages actuelles, et « Réglages ». « Réglages » : quatre entrées qui mènent aux pages actuelles.
- **« Noter »** ouvre d'abord la fenêtre qui existe (`CaptureButton.tsx`) : elle ne range encore que des idées. La bulle ronde disparaît alors, puisque la barre fait la même chose. 65d y ajoute les devoirs et les projets, 65e en fait la page d'accueil.
- **Ce qui reste** : l'accueil actuel, les conversations et l'ancien menu.
- **Clavier ouvert** : la barre se cache, pour laisser la place au champ.
- **Serveur** : rien.

### 65c : devoir sans cours, projet daté

> **Devoir sans cours : fait le 2026-12-31 (D-AI)**, avec une différence : le cours est facultatif aussi dans l'outil du chat, parce que le propriétaire note surtout en parlant. **Projet daté : pas fait.** Une étape datée existe déjà, en deux gestes.

- **Frontend** : cours facultatif et modifiable dans `features/academic/AcademicScreen.tsx` ; date facultative dans le formulaire de `features/projects/ProjectsScreen.tsx`.
- **Serveur** :
  - migration `academic_0002` : `acad_assessments.course_id` devient facultatif (compatible avec la version précédente du code, à vérifier dans la PR) ; lecture, doublons, titre de la tâche, export et routes acceptent l'absence de cours ;
  - `PUT /assessments/{id}` accepte le cours : impossible de le corriger aujourd'hui ;
  - `POST /projects` accepte `due_on` et crée l'étape datée dans la même transaction.
- **Inchangé** : l'outil du chat garde son cours obligatoire, donc aucun banc à refaire.

### 65d : tout noter

- **Frontend** : nouveau `features/capture/sort.ts` (règles pures : type, date, cours) et ses tests ; `features/capture/Sorter.tsx` (les choix et la date) ; `CaptureButton.tsx`. Les cours reconnus sont ceux du compte, et « aujourd'hui » se calcule dans le fuseau du compte.
- **Serveur** : rien. Les routes qui créent une idée, un projet et un devoir existent et rendent l'identifiant ; « Annuler » supprime ce qui vient d'être créé et rend la phrase. Le bot Telegram continue de ne noter que des idées.
- **À essayer par le propriétaire sur son Galaxy** : la dictée du clavier dans ce champ, avec ses six phrases. Le résultat décide si notre micro reste affiché sur téléphone.

### 65e : la feuille

- **Frontend** : nouveau `features/home/SheetScreen.tsx`, à la place de `NewConversationScreen.tsx` sur `/` ; il reprend `sort.ts` et `Sorter.tsx`, l'orbe-bouton et « Demander » (`startConversation.ts`). « Noter » mène alors à cette page, et la fenêtre ne sert plus. Champ vide, l'orbe lance la dictée (« Parler ») ; dès qu'il y a du texte, elle devient le bouton « Noter ». L'ancien menu reste jusqu'à 65g.
- **Serveur** : rien.
- **À essayer sur le Galaxy** : l'ouverture du clavier au lancement (Android la refuse souvent ; un appui n'importe où sur la feuille doit alors suffire).
- **Conséquence sur les rappels** : l'accueil ne montre plus de carte, donc une carte est rarement vue avant la notification, qui part au bout du délai déjà prévu (24 h, 3 h ou tout de suite selon l'urgence, ADR 0044). C'est l'effet voulu : les notifications d'abord. La règle ne change pas.
- **Si l'assistant est désactivé** : noter marche quand même, seul « Demander » propose de l'activer.

### 65f : mes choses

- **Frontend** : nouveau `features/things/` (une liste par bloc, puis une fiche par chose) ; il reprend les morceaux utiles de `AcademicScreen.tsx` et `ProjectsScreen.tsx`. Les blocs de « Mes choses » ouvrent ces listes ; `/academic` et `/projets` redirigent. Sur ordinateur, la liste s'ouvre à côté de la feuille.
- **Serveur** : corriger le texte d'une idée et le nom d'un projet (`PATCH`, module `projects`) : aucune route ne le permet aujourd'hui.
- **Limite gardée** : une étape cochée ne se décoche pas, donc la confirmation reste.
- Si elle dépasse une relecture confortable : devoirs d'abord, projets et idées ensuite.

### 65g : fin de l'ancien menu

- **Frontend** : la page Réglages (créée avec la navigation) reçoit ce qui n'était que dans l'ancien menu : conversations, terminé et archivé, déconnexion. Les pages gardent leur adresse. `Sidebar.tsx`, `ChatLayout.tsx`, `layout.tsx` et `navigation.ts` se simplifient.
- **Rien ne se perd** : le déroulé et le briefing restent sur `/today`, ouverts par « Voir ma journée » ; le nombre de souvenirs à confirmer s'affiche dans Réglages ; les bandeaux (fuseau, module désactivé) restent.
- **Serveur** : rien.

### 65h : nettoyage

- **Frontend** : écarts et textes de Mémoire, Calendriers, Mes données, Notifications, Ma journée et de la conversation ; retrait des composants sans usage ; `docs/frontend.md` réécrit.
- **Serveur** : rien. Les réponses du chat et de Telegram qui citent « Ma journée » restent justes, puisque la page existe toujours. Les changer obligerait à refaire le banc : ces phrases font partie de la consigne du modèle (`core/telegram/understand.py`, `assistant/reminder_tools.py`).
- **Gardé** : la redirection de `/today?signal=…`, pour les notifications déjà reçues.

## Contrôles de chaque PR

- `make check` et `make front-check` ; règles de tri et ordre de « Quoi faire ? » vérifiés par mutation.
- Chrome sans écran, 412 et 360 px puis 1 280 px, thèmes clair et sombre, animations réduites ; axe ; cibles d'au moins 48 px pour ce qui est nouveau ; hauteur avec le clavier ouvert.
- Nouvelle route GET : plan ZAP. Route qui écrit : isolation entre comptes (RLS) testée, et relecture par `revue-securite`.
- Documentation dans la même PR (`docs/frontend.md`, `PROJECT_STATE.md`).

## À vérifier avant 65a

- La PR du rappel de révision est fusionnée.
- Le sommeil : vérifié sur `main` après la fusion de la PR 136 (D-T). Le bloc « Je vais dormir » a disparu de l'interface, il n'y a rien à y changer. Restent la table `core_presence` (exportée, à supprimer une version plus tard) et une réponse polie du bot Telegram, sans effet.
- L'adresse et la forme de la page Révisions, pour la ligne de « Mes choses » et de Réglages.
