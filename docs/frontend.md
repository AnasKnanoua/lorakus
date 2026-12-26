# Frontend : l'application Lorakus

Application web installable (PWA) : l'unique interface de Lorakus, sur téléphone comme sur ordinateur (ADR 0005, ADR 0013). Code dans `frontend/`.

## Pile

React 19 et TypeScript strict, construits par Vite ; TanStack Router (routes déclarées dans `src/router.tsx`) et TanStack Query (cache des données) ; Tailwind 4 ; composants à la manière de shadcn/ui, copiés seulement quand ils servent (`src/components/ui/`), dialogues sur Radix. Le client de l'API est **généré** depuis le contrat OpenAPI du backend (`openapi.json` → `src/api/schema.d.ts`) : aucun `fetch` écrit à la main en dehors de `src/api/client.ts` (règle ESLint). La CI refuse un contrat ou un client périmés (`make openapi`).

pnpm installe les dépendances et refuse toute version publiée depuis moins de 14 jours (`minimumReleaseAge` dans `pnpm-workspace.yaml`).

## Développer

1. Une API joignable sur `localhost:8001` : la production par le tunnel (`ssh -N -L 8001:127.0.0.1:8001 lorakus-prod`) ou la pile locale (`make up`).
2. `make front-dev`, puis http://localhost:5173 (adresse `localhost` obligatoire : c'est la condition pour que le navigateur accepte le cookie de session `Secure` en HTTP).

## Écrans

| Adresse | Écran |
| --- | --- |
| `/connexion` | Connexion, avec le code de double authentification si le compte l'exige |
| `/` | Mes choses (D-AC, l'accueil, `features/things/ThingsScreen.tsx`) : la première chose à faire (`GET /planning/next`, la même que « Quoi faire » ; « Je commence » fait taire son rappel sans changer de page), quatre tuiles (Cours, Projets, Idées, Révisions) avec leur état en mots (« 2 en retard », « 7 notées », « à faire », « à activer » si le module est désactivé), puis « Résumé du matin » (seulement s'il y en a un à lire, avec son jour), Calendriers et Réglages (« N à confirmer » si des souvenirs attendent) |
| `/resume` | Résumé du matin (`features/things/MorningScreen.tsx`) : le briefing du Sergent, un titre par partie ; « J'ai lu » le retire et ramène à Mes choses. L'ouvrir ne le marque pas comme lu |
| `/reglages` | Réglages (`features/things/SettingsScreen.tsx`) : Mémoire (« N à confirmer »), Notifications, Mes données, et « Se déconnecter » |
| `/discussions` | Discuter (`features/chat/ConversationsScreen.tsx`) : « Nouvelle conversation », puis les conversations par ancienneté, 25 affichées puis « Afficher plus » |
| `/nouvelle` | Nouvelle conversation : la question et le champ de saisie au centre |
| `/c/<id>` | Conversation : messages enregistrés, réponse en direct, champ de saisie en bas, suppression |
| `/memoire` | Mémoire (ADR 0039) : titre de page, propositions en tête (seulement s'il y en a), recherche (sans accents ni casse, instantanée ; puis, après une pause de frappe et à partir de trois lettres, au plus trois souvenirs « Proches par le sens » trouvés par le serveur sous les résultats exacts, PR 37b) et bouton « + » collés en haut, filtres par catégorie (à partir de deux, sur plusieurs lignes, sans compteur), souvenirs en lignes de texte groupées par catégorie repliable (toucher une ligne pour la modifier ou la supprimer), réglages et « Tout oublier » repliés en bas |
| `/donnees` | Mes données (PR 41) : titre de page, « Exporter mes données » (fichier JSON téléchargé sur l'appareil par un lien temporaire, nom donné par le serveur) et « Supprimer toutes les conversations » (fenêtre de confirmation, souvenirs gardés). Pour l'export seulement, si la preuve d'identité date de plus de 10 minutes, un formulaire « Confirme ton identité » apparaît dans la page et relance l'export (la suppression n'en demande pas depuis la PR 62) ; issue annoncée en `role=status`, erreurs en `role=alert` |
| `/calendriers` | Calendriers (PR 45) : titre de page ; si le module n'est pas activé, une carte « Active les calendriers » ; liste des abonnements en lignes de 48 px (nom, domaine de l'adresse, nombre de créneaux et ancienneté de la dernière synchronisation, ou erreur en `text-danger`), icônes « Synchroniser maintenant » et « Supprimer » (fenêtre de confirmation) ; formulaire « Ajouter un calendrier » (nom, adresse secrète au format iCal, aide pour Google Agenda) qui vide le champ de l'adresse après l'ajout : l'adresse ne s'affiche plus jamais. Liste relue toutes les 5 s tant qu'une synchronisation attend |
| `/maintenant` | Quoi faire ? (PR 65b, D-U, `features/now/WhatNext.tsx`), ouvert depuis la barre du bas et l'en-tête de Ma journée : une seule tâche, choisie par le serveur (`GET /planning/next` : d'abord celles du plan de Ma journée, dans l'ordre des heures ; l'heure prévue, `planned`, est dite en une ligne quand ce n'est pas pour maintenant), avec sa raison (en `text-danger` si elle est en retard), sa durée et, pour une étape, la tâche entière. « Je commence » (56 px) relit la liste, puis ferme le rappel de la tâche s'il y en a un (il a pu naître pendant que l'écran restait ouvert), sinon n'enregistre rien ; « Autre chose » passe à la suivante sans rien enregistrer, puis « Rien de plus pressé pour l'instant. » et « Revoir depuis le début » après la dernière (cinq au plus) ; « J'ai fini » : même seconde réponse que pour un rappel (`features/now/parts.tsx`), puis « Et maintenant ? ». La liste n'est jamais gardée en cache ; relue au retour sur l'application, elle met à jour la tâche affichée sans jamais la remplacer. Aucune tâche ouverte : « Noter une idée » (la fenêtre du bouton flottant, `openCapture`), « Un devoir », « Un projet » |
| `/today` | Ma journée (PR 47 et 49, D-AC, `features/today/`), dans cet ordre. Les rappels, sans titre (trois au plus, ADR 0042) : un seul affiché, en trois lignes au plus, avec « Plus tard » et une croix ; les autres derrière « 2 autres rappels ». Un rappel n'est marqué vu que lorsqu'il est affiché : replié, sa notification partira. Le toucher ouvre une feuille : texte entier, « Ouvrir » s'il mène à une page, « Plus tard », « OK », « Pourquoi ce rappel ? ». La réponse à « Plus tard » (heure, raison, « Autre heure ») prend la place du rappel, et chacun garde la sienne. « Maintenant » : le seul bloc de couleur, ce qui a commencé et n'est pas fini (un créneau de l'agenda d'abord), avec la part déjà passée, ou « J'ai fini » si c'est un travail proposé. L'alerte du serveur (`warning`). « N en retard » : seulement les retards que le plan ne place pas aujourd'hui, la liste s'ouvre dans une feuille. « Ensuite » (« Aujourd'hui » si rien n'est en cours) : agenda, pauses et travail proposé mêlés dans l'ordre des heures ; un trait pour un créneau, un rond pour une tâche. Le nom du cours ou du projet se lit sous le titre (`group`). Dessous, la phrase du serveur (`note`, D-AD) ou les horaires donnés, avec « Effacer mes horaires » (seulement les siens, une proposition n'est pas enregistrée). « Demain » quand rien n'est proposé aujourd'hui. Repliés avec leur nombre : « Déjà passé », « À finir un autre jour », « 7 prochains jours ». Le rond ouvre « Terminer ? » (temps passé facultatif, et combien d'étapes se terminent avec) : terminer ne se défait pas, donc jamais en un seul appui. Toucher la ligne ouvre une feuille (durée, supposée ou non, échéance, « J'ai fini », page du module). « Organiser » reste collé en bas, à côté de « Noter », et ouvre une conversation qui commence par « Organise ma journée. ». La coupe passé, maintenant, ensuite suit l'heure du serveur (`moments.ts`) ; heures dans le fuseau du compte (`clockTime`) ; page relue chaque minute. Le briefing a sa page, `/resume` |
| `/maintenant?signal=<id>` | Commence maintenant (PR 65a, D-U) : l'écran ouvert par une notification. L'adresse envoyée reste `/today?signal=<id>` : la route `/today` redirige ici dès qu'elle porte un rappel, donc les notifications déjà reçues marchent aussi ; `/maintenant` sans rappel répond à « Quoi faire ? » (plus haut), et un rappel qui a sa propre page (Révisions) l'ouvre. Une seule chose, au centre : le titre de la tâche sous « Commence maintenant », son échéance (en `text-danger` si elle est passée) et sa durée ; « Je commence » (56 px, ferme la carte : le rappel se tait, la tâche reste ouverte), « Plus tard » (dit l'heure de la nouvelle notification et sa raison, « Autre heure » en choisit une autre ; dit aussi quand elle attendra, ou ne partira pas, D-Y), « J'ai fini » ; puis « Pourquoi ? » (`features/today/WhyDialog.tsx`, partagé avec Ma journée) et « Voir ma journée ». **« J'ai fini » ne se défait pas** : il ouvre « Terminer « … » ? », et rien n'est envoyé avant la seconde réponse (temps passé : 30 min à 3 h, ou « Sans préciser »), qui sert de confirmation ; les étapes encore ouvertes, terminées avec la tâche, sont comptées dans la phrase. Rappel arrêté ou plus d'actualité : « Toujours à faire », seulement « J'ai fini ». Tâche terminée ou supprimée, rappel inconnu : une phrase et la sortie. À chaque étape, le focus va au titre. Un rappel sans tâche (« rappelle-moi de… ») y a « C'est fait » et « Plus tard ». La réponse à « Plus tard » (`features/now/Later.tsx`) est la même ici et à la place de la carte dans Ma journée. |
| `/notifications` | Notifications (P5, ADR 0042 ; depuis Réglages, et l'icône cloche de la barre latérale sur ordinateur ; page chargée à la demande) : les règles en clair (carte d'abord, notification après 24 h sans réponse, 3 h ou tout de suite selon l'échéance, à toute heure, une de plus à chaque « Plus tard », 3 par jour au plus), un bloc `bg-raised` qui dit ce que peut cet appareil (serveur sans clés, navigateur sans notifications, notifications bloquées, abonné, ou « Activer sur cet appareil » qui demande l'autorisation, abonne le service worker et envoie l'abonnement), la liste des appareils (nom tiré du navigateur et date de la dernière notification reçue, jamais l'adresse d'abonnement ; icône « Retirer »), « Envoyer une notification de test » (part par le worker, dans la minute), puis la section Telegram (PR 54 : « non configuré sur ce serveur », ou « Lier Telegram » qui affiche un code à envoyer au bot avec son heure d'expiration dans le fuseau du compte et relit l'état toutes les 5 s jusqu'à la liaison ; une fois lié, la case « rappels sans détail » et « Délier Telegram ») |
| `/revisions` | Révisions (D-V ; depuis Mes choses, l'icône livre de la barre latérale sur ordinateur, et bouton « Ouvrir » de la carte du rappel ; page chargée à la demande, autonome) : « Activer » tant que le module est désactivé ; puis « Ouvrir mes révisions » (action principale, nouvel onglet, `noopener noreferrer`, seulement si le lien commence par `https://`) et « Session faite » (remplacé par « Session faite aujourd'hui » une fois noté) dès qu'un lien est enregistré ; formulaire Rappel : lien, case « Me rappeler ma session », heure, jours (boutons à bascule), « Enregistrer », et la date du prochain rappel dans le fuseau du compte |
| `/academic` | Cours (PR 46, D-AC, `features/academic/`) : les évaluations ouvertes en trois listes, « En retard » (titre rouge), « 7 prochains jours », « Plus tard ». Une ligne : un rond de la couleur du cours, le titre (deux lignes au plus), « Examen », le cours (coupé s'il est long) et la durée, et à droite un jour court (« hier », « vendredi », « 25 nov. », `shortDay`). Le rond ouvre « Terminer ? » ; la ligne ouvre une feuille qui dit tout (titre entier, coefficient, date entière), puis « J'ai fini », « Modifier », « Supprimer » (confirmation). « Devoir », le bouton de la page, note un devoir ou un examen ; durée et coefficient se donnent dans « Modifier ». Repliés : « Terminés » et « Mes cours » (couleur, ajout, suppression avec confirmation). Module désactivé ou sans cours : une carte. Retard et jours restants viennent du serveur (fuseau du compte). Liste relue chaque minute |
| `/projets` | Projets (PR 51, D-AC, `features/projects/`) : un projet par ligne, « En cours » puis « En pause » (rien depuis 14 jours, d'après le serveur). Une ligne : le nom, une barre d'avancement de sa couleur, la prochaine étape, et « 3 sur 8 » ou « en retard » ; elle ouvre la page du projet. « Projet », le bouton de la page, en crée un (nom, une phrase facultative). « Terminés » est replié |
| `/projets/$projectId` | Un projet : son nom, sa description (trois lignes, puis « Tout lire »), « Prochaine étape » (la date la plus proche, sinon la première écrite), « Ensuite », « Ajouter une étape » (feuille qui reste ouverte pour en écrire plusieurs ; date et durée facultatives, à donner maintenant : le serveur ne modifie pas une étape), « Terminé » replié, puis « Terminer le projet » et « Supprimer le projet » (confirmations qui disent ce qui part avec) |
| `/idees` | Idées : les idées en attente, une par ligne et sans icône. En toucher une ouvre une feuille avec son texte entier : « En faire un projet » (demande le nom, déjà rempli si l'idée est courte, puis ouvre le projet), « Archiver », « Supprimer » (confirmation). « Idée », le bouton de la page, en note une. « Archivées » est replié |

Au premier envoi d'une nouvelle conversation, le champ de saisie **glisse** du centre vers le bas pendant que la conversation apparaît en fondu : les deux écrans donnent au champ le même nom de transition (`view-transition-name: composer`) et le routeur navigue avec les View Transitions du navigateur. Les autres changements d'écran font un fondu bref. Un navigateur sans View Transitions affiche directement le nouvel écran.

Une réponse n'appartient pas à l'écran qui l'a demandée (`src/features/chat/replies.ts`) : on peut changer de conversation pendant qu'elle s'écrit, elle se termine et s'enregistre côté serveur, puis l'écran affiche les messages enregistrés, seule source de vérité. Le serveur enregistrant le message de l'utilisateur dès le début du tour, `withoutLiveTurn` évite de l'afficher deux fois (testé).

Un module désactivé (404 sur ses routes) donne `ModuleDisabledError` (`src/api/client.ts`) : réponse définitive, jamais de nouvelle tentative, l'écran d'activation s'affiche aussitôt (assistant, calendriers et cours).

La zone principale n'affiche rien tant qu'on ne sait pas si l'assistant est activé (sinon l'accueil apparaissait un instant avant l'écran d'activation). L'application et les tests partagent le même client de requêtes (`src/lib/queryClient.ts`) : jamais de nouvelle tentative sur une réponse définitive de l'API (4xx, module désactivé), retour à la connexion si la session expire.

## Design system : « Listes »

Décision D-AC ; maquette et critères : `docs/maquettes/refonte/`. L'application y passe page par page, dans l'ordre de ce dossier : une page pas encore passée a déjà les couleurs, les tailles et les boutons, mais garde son ancienne mise en place.

Jetons centralisés dans `src/styles.css` (variables CSS exposées à Tailwind) ; les composants n'utilisent que leurs noms (`bg-raised`, `text-ink-muted`…), jamais une couleur en dur. Clair ou sombre selon le réglage du système.

- **Couleurs** : cartes blanches sur gris clair (`#f2f2f7`), ou gris très sombre sur noir. Le **bleu** (`accent`) est l'action. Le **rouge** (`danger`) est un retard ou une suppression, et rien d'autre. `soft` : champs et boutons secondaires ; `hover` : ligne survolée ou choisie. **Contraste de 4,5:1 au moins pour chaque texte sur chaque fond où il est posé**, dans les deux thèmes : `theme.test.ts` lit `styles.css` et échoue sinon. Le bleu et le rouge ne s'écrivent pas sur `soft` : ils n'y passent pas ce seuil en clair.
- **Typographie** : Inter (variable) avec son axe de taille optique (`@fontsource-variable/inter/opsz.css`). Une seule police ; le code utilise la police à chasse fixe du système.
- **L'orbe** (`components/Orb.tsx`, `.orb`) : emblème de Lorakus, une sphère jaune, corail et bleue (`--orb-*`). Elle marque les réponses, l'accueil, la connexion et l'icône ; quand Lorakus réfléchit, son halo tourne et elle respire.
- **Mouvement** : apparition des messages (360 ms), glissement du champ (460 ms), feuille qui monte (260 ms). Tout est coupé si le système demande moins d'animations.
- **Voix** : tutoiement dans toute l'interface et dans les messages de secours du backend.

### Composants (à utiliser pour toute nouvelle page)

| Composant | Rôle |
| --- | --- |
| `Page` (`ui/page.tsx`) | La page qui défile, son grand titre, et assez de place en bas pour que le bouton « Noter » ne cache pas la dernière ligne |
| `Group`, `List`, `Row`, `RowButton`, `Card` (`ui/list.tsx`) | Un titre, une carte, des lignes séparées par un trait fin, une aide sous la carte. `RowButton` : la ligne est l'action, bleue, ou rouge si elle supprime |
| `Sheet` (`ui/sheet.tsx`) | La feuille qui monte du bas (fenêtre au centre sur ordinateur). `alert` : une question sans croix. Pas de poignée : on ne la tire pas |
| `Button`, `Input` (`ui/button.tsx`, `ui/input.tsx`) | Pilules de 56 px (`md`) ou 48 px (`sm`, icônes) ; champ de 54 px |

### Règles

- **Tailles** (`styles.css`) : `xs` 13 (badges), `sm` 15 (détail : date, raison, aide), `base` 17 (texte courant, boutons, champs), `lg` 21 (titre de groupe), `xl` 24 (titre de feuille), `2xl` 34 (titre de page). Pas de taille arbitraire dans un nouveau composant.
- **Graisses** : 400 pour le texte, 500 pour ce qu'est une ligne, 600 pour les boutons, 700 pour les titres.
- **Deux niveaux de texte** : `ink` et `ink-muted`. `ink-faint`, `text-md` et le bouton `outline` ne restent que pour les pages pas encore passées.
- **Cibles** : 48 px au moins, partout où l'on touche.
- **Espacements** : 16 px au bord de la page, 28 px entre deux groupes, lignes de 60 px.
- **Arrondis** : `card` 24 px, `sheet` 32 px, `field` 14 px, pilule pour les boutons.
- **Une seule action principale par page** ; une information ne se dit qu'une fois.
- **Titre de page** dans le contenu, pas dans la barre du haut.

## Champ de saisie

`features/chat/Composer.tsx`, deux variantes (`hero` au centre, `docked` en bas). Entrée envoie et Maj+Entrée va à la ligne sur ordinateur ; sur écran tactile, Entrée va à la ligne et l'envoi passe par le bouton. Pendant qu'une réponse s'écrit, on peut préparer la suite sans l'envoyer. Le micro (PR 63, `features/speech/DictationButton.tsx`) est à gauche du bouton d'envoi, et aussi dans la fenêtre « Noter une idée » : un appui enregistre (compteur, bouton rouge), un second arrête ; le texte entendu s'ajoute au champ sans être envoyé. Deux minutes au plus, puis arrêt seul ; micro coupé dès la fin, ou en quittant la fenêtre (rien n'est envoyé) ; absent si le navigateur ne sait pas enregistrer ou si `GET /api/v1/speech` dit la dictée indisponible. Les emplacements `leading` et `trailing` accueilleront les futurs outils (pièce jointe, choix du modèle) : rien n'y est affiché tant que la fonction n'existe pas. Sur Android, `interactive-widget=resizes-content` garde le champ au-dessus du clavier.

## Noter une idée (PR 62)

`features/capture/CaptureButton.tsx`, monté par `ChatLayout` sur toutes les pages sauf dans une conversation, écran d'activation de l'assistant compris : un bouton « Noter » de 58 px posé dans la page (jamais sur la barre du bas). Il ouvre une feuille au champ déjà focalisé, avec trois choix : Idée (par défaut, `POST /api/v1/capture`, l'interface ne connaît pas le module qui range), Devoir (date en un appui, calculée depuis le jour du serveur, et cours) et Projet (son nom). Sur la page Cours, le bouton s'appelle « Devoir » et le choix devient Devoir ou Examen ; sur Projets, « Projet », et sur Idées, « Idée », sans choix (`FIXED`). Entrée note, même au clavier du téléphone. Réussite : la feuille se ferme, « Idée notée » s'affiche (`role=status`, 2,5 s). Refus : message en `role=alert`, texte gardé ; fermer la feuille garde aussi le texte.

**Le déplacer** (`useLongPressMove.ts`, `place.ts`) : un appui long de 420 ms le soulève, il suit le doigt sans sortir de la page, puis se range du côté le plus proche. Sa place est gardée dans le navigateur, en proportion de la hauteur. Sans geste, au clavier ou au lecteur d'écran : « Bouton Noter » dans Réglages le change de côté. Les pages qui défilent ont `pb-28` : leur dernière ligne passe au-dessus du bouton.

## Navigation

L'application doit rester aussi simple avec vingt fonctionnalités qu'avec trois. Tout est déclaré dans `src/navigation.ts`.

**Sur téléphone**, une barre en bas (`features/chat/PlacesBar.tsx`), quatre endroits, chacun avec son mot : Ma journée, Quoi faire, Mes choses, Discuter. Le menu latéral n'y existe plus. Une page ouverte depuis un endroit le garde allumé (`aria-current="true"`, `"page"` sur l'endroit lui-même). La barre s'efface dans une conversation et quand le clavier est ouvert (`lib/useKeyboardOpen.ts`). Chaque page a un retour qui mène toujours à la même page au-dessus (`parentOf`), d'où qu'on vienne. Une nouvelle page va dans Mes choses ou dans Réglages, jamais dans la barre.

**Sur ordinateur**, la barre latérale a trois étages fixes :

1. **Marque et actions** : le nom « Lorakus » seul (l'orbe reste sur l'accueil et la connexion), « Nouvelle conversation » sur fond `raised` (seule ligne avec un fond permanent), puis les destinations, **à plat** : Ma journée, Quoi faire, Mes choses, Mémoire, Cours, Projets, Calendriers. Un badge discret signale ce qui attend l'utilisateur (propositions de souvenirs).
2. **Conversations** : seule partie qui défile, lignes de 36 px en 14 px (plus denses que les destinations), titre affiché avec une majuscule initiale, groupées par ancienneté (Aujourd'hui, Hier, 7 derniers jours, 30 derniers jours, Plus ancien), 25 affichées puis « Afficher plus ».
3. **Profil** : avatar, adresse, « Révisions » (icône livre), « Notifications » (icône cloche), « Mes données » (icône bouclier, lien stylé comme un bouton discret) et déconnexion.

Lignes de 40 px en forme de pilule, texte de 15 px, icônes de 18 px ; titres de section en 13 px alignés sur les icônes ; ligne active sur fond `hover` en graisse 500 ; compte en bas sans bordure, réduit au nom avant « @ » (adresse complète en infobulle). Barres de défilement invisibles au repos, visibles au survol de la zone qui défile. Largeur 280 px. Repliable (préférence d'affichage gardée dans le navigateur, aucune donnée personnelle).

Tant que des propositions attendent, « N à confirmer » s'affiche sous Réglages dans Mes choses, puis sous Mémoire dans Réglages. Ces lignes n'ont rien à droite : le bouton « Noter » flotte de ce côté et ne cache aucune information.

## Mouvement

Principe : la structure reste en place, seul le contenu change. Animations courtes (120 à 300 ms), sur `transform` et `opacity` seulement (fluides à 60 images par seconde), courbe `--ease-out-soft`. Avec « réduire les animations » du système, tout s'affiche immédiatement.

- **Changement d'écran** : View Transitions du navigateur. La barre latérale (`vt-sidebar`) et la barre du bas (`vt-places`) ne bougent pas ; la zone principale (`vt-page`) s'efface en 120 ms puis revient en glissant de 6 px. D'une nouvelle conversation à ses messages, le champ de saisie glisse en plus du centre vers le bas.
- **Souvenirs** : après un ajout, une confirmation, une correction ou une suppression, `withViewTransition` (`src/lib/motion.ts`) fait glisser chaque ligne (nommée `fact-<id>`) vers sa nouvelle place.
- **Une chose à faire** (`TaskRow`, `components/ui/list.tsx`), la même dans Ma journée, Cours et un projet : le rond la termine après une question (`components/FinishSheet.tsx`), le texte l'ouvre. `Fold` replie ce qui ne presse pas, avec son nombre.
- **Couleur d'un cours ou d'un projet** (`lib/hues.ts`) : calculée depuis les identifiants, sans rien enregistrer ; cinq couleurs, toutes différentes jusqu'à cinq. Le nom est toujours écrit à côté. Dans Ma journée, une tâche a la couleur de son cours ou de son projet, la même que dans leur page (`group` du serveur).
- **Sections repliables** (`components/Collapsible.tsx`) : la hauteur s'ouvre par `grid-template-rows` (0fr vers 1fr), sans mesure ni bibliothèque ; le contenu fermé est inerte.
- **Panneau et fenêtres** : le panneau entre en 280 ms et sort en 200 ms ; les fenêtres de confirmation montent légèrement.
- **Actions d'une ligne** : visibles au survol ou au focus avec une souris, toujours visibles sur écran tactile.
- **Écriture d'une réponse** (`src/lib/useSmoothText.ts`) : les morceaux reçus du serveur sont irréguliers ; le texte visible les rattrape à chaque image (au moins 2 caractères, 15 % du retard), si bien que l'écriture paraît continue sans jamais prendre plus d'une fraction de seconde de retard. Réponse terminée ou historique : texte complet immédiatement.
- **Haut de la conversation** : un masque en dégradé (20 px) efface le texte sous la barre du haut au lieu de le couper net, comme le fondu au-dessus du champ.

## Finitions (PR « UI polish »)

Grille d'évaluation : les principes d'Apple (Human Interface Guidelines, juin 2026) — **s'effacer devant le contenu**, **retour clair**, **n'inclure que le nécessaire**, **concision** (mots précis), **hiérarchie**, **soin** (animations fluides). Appliqués : consultations regroupées en une ligne au-dessus de la réponse, bouton « Pourquoi ? » écrit en toutes lettres plutôt qu'un « ? » isolé, accueil sans mention sous le champ, focus du champ sans halo, écriture lissée, outils visibles sans clic, pas de rectangle gris au toucher sur Android.

## Vérification visuelle

Les écrans sont capturés dans un vrai navigateur (Chromium sans interface) contre le vrai backend et un faux fournisseur d'IA : connexion, activation, accueil, saisie, transition, réflexion, conversation, barre repliée, thème clair, sur ordinateur (1440 × 900) et téléphone (390 × 844). Ces captures ont révélé trois défauts que les tests n'avaient pas vus (écran d'activation retardé, clignotement de l'accueil, message affiché deux fois), tous corrigés et désormais testés.

## Sécurité de l'interface

- Réponses du modèle rendues comme données non fiables : pas de HTML brut, liens limités à `http`, `https` et `mailto`, ouverts sans référent, **aucune image distante** (une image chargerait une adresse choisie par le texte, moyen connu de faire fuiter des données). Testé (`src/components/Markdown.test.tsx`).
- Session par cookie `__Host-` (`HttpOnly`, même origine) : aucun jeton en `localStorage`. À la déconnexion, tout le cache en mémoire est vidé.
- Le service worker (`public/sw.js`) ne met **jamais** `/api/` en cache : aucune donnée personnelle sur l'appareil, seulement la coquille de l'application.
- En-têtes de sécurité : posés par Caddy (`infra/web/Caddyfile`, ADR 0038). CSP `script-src 'self'` : aucun script en ligne ni externe, jamais d'`eval`. Les styles en ligne sont admis (Radix). Toute nouvelle ressource externe (police, image, script) doit être ajoutée à la CSP, ou mieux, embarquée dans le build.

## Outils et cartes de confirmation (PR 38)

`features/chat/ToolActions.tsx`. **Au-dessus** de la réponse, une seule ligne discrète (`sm`, `ink-faint`, petite loupe) résume ce que Lorakus a consulté, sans doublon et en une phrase (« A consulté ton agenda et a consulté ta mémoire ») ; un échec a sa propre ligne. Sous la réponse, une **carte** (`raised`, arrondi 16 px, titre `h2` en `sm`) pour chaque action proposée. Le texte de la carte vient du serveur, écrit par l'outil, et s'affiche **brut** (jamais en Markdown : testé). Deux boutons `sm` : « Confirmer » (`primary`, seule action principale de la carte) et « Refuser » (`quiet`). Une action `sensitive` s'intitule « Action définitive à confirmer » (triangle rouge) et son « Confirmer » est `danger` ; elle demande le mot de passe et le code dans la carte même seulement si le serveur l'exige (jamais pour oublier un souvenir ou supprimer une tâche depuis la PR 62). Après décision, une ligne d'état (`role="status"`) remplace les boutons : « Confirmé », « Refusé », « Expiré : redemande-le si besoin » (minuteur, sans lire l'heure pendant le rendu). L'état vient du serveur au rechargement.

## « Pourquoi cette réponse ? » (PR 39)

`features/chat/WhyButton.tsx`. À côté de « Copier », sous chaque réponse enregistrée, un petit bouton « Pourquoi ? » (`quiet`, `sm`, icône `CircleHelp` ; plus lisible depuis la PR 62, retour d'usage : il passait inaperçu en `xs` gris pâle ; même icône sur les cartes « À noter ») ouvre une fenêtre (mêmes formes que les dialogues de confirmation) chargée seulement à l'ouverture : souvenirs fournis (et nombre de souvenirs supprimés depuis), outils et issue des cartes, spécialistes et façon dont ils ont été choisis, puis les détails (modèle, appels, coût, données transmises, version du prompt et, depuis la PR 40, identifiant de trace à copier pour Grafana) en liste de définitions `sm`. Textes bruts. Une réponse antérieure dit simplement qu'elle n'a pas d'explication. Testé, accessibilité comprise (`features/chat/why.test.tsx`).

## Tests

Vitest et Testing Library sur l'application complète, avec le même client de requêtes que l'application, contre un faux backend (`src/test/fakeApi.ts`) qui imite les routes, codes et flux SSE réels (message enregistré dès le début du tour, réponse à la fin) : connexion (avec et sans double authentification), session expirée, premier message, message affiché une seule fois pendant l'écriture, Entrée et Maj+Entrée, message de secours et avertissement de budget, réponse interrompue, coupure réseau, suppression, activation du module, déconnexion, cartes de confirmation (confirmer, refuser, action sensible avec preuve d'identité, refus du serveur, expiration, texte brut, accessibilité : `features/chat/actions.test.tsx`). axe-core vérifie l'accessibilité des écrans de connexion et de conversation (le contraste, que jsdom ne sait pas mesurer, est calculé à part).

## Icônes

`scripts/make-icons.py` dessine l'orbe sur fond noir (dont la version « maskable », qui reste entière dans la découpe ronde d'Android) ; à relancer si les couleurs de l'orbe ou le fond changent.
