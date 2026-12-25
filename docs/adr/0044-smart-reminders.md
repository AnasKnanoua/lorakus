# ADR-0044 — Rappels intelligents : quand prévenir, sans plage de travail à donner

- **Statut** : Accepté (2026-12-13, choix du propriétaire sur le sommeil et le budget, PR 60) — remplace la décision D1 de l'ADR 0042 (D-M). **Amendé le 2026-12-24 (D-T) : le sommeil et l'inactivité ne retiennent plus rien** ; la section 1 et la règle 2 du niveau 2 ne s'appliquent plus. **Amendé le 2026-12-24 (D-V)** : une exception nommée au délai après la carte, pour le seul rappel de révision. **Amendé le 2026-12-25 (D-X)** : « rappelle-moi de… », rappel demandé à une heure précise (dernier amendement)
- **Date** : 2026-12-13
- **Revue prévue** : à la recette de la v0.5.0 (deux semaines de rappels réels) ; puis quand l'apprentissage des heures habituelles sera étudié

## Contexte

L'ADR 0042 n'envoyait une notification (niveau 2) que pendant la plage de travail que l'utilisateur donnait pour le jour (D1 : « rien de supposé »). La recette du 2026-12-13 a montré que cela ne marche pas : le propriétaire ne donne pas de plage, et ses horaires vont de la nuit blanche au coucher à 22 h. Résultat : aucune notification n'aurait pu partir, même avec le Sergent actif (PR 59). Un devoir est aussi passé en retard sans rien : le Sergent ne regardait que les échéances à 0 à 3 jours, jamais un retard.

Contraintes qui restent (D-M, ADR 0042) : aucun modèle de langage dans la décision de prévenir ; ne jamais supposer les horaires de l'utilisateur ; 3 notifications par jour au plus ; jamais deux fois la même ; une carte (niveau 1) d'abord.

## Décision

La politique d'intervention reste une fonction pure (`policy.py`), testée scénario par scénario avec une horloge fixe. Elle reçoit trois informations nouvelles, calculées par des règles, et n'utilise plus le cadre du jour.

### 1. Éveil estimé, d'après l'activité récente

Activité = le plus récent de : dernier passage dans l'application (`core_sessions.last_seen_at`, précision de 5 minutes), dernier message au bot Telegram, dernière déclaration « je vais dormir » ou « je suis debout ».

| État | Règle | Effet sur une notification |
|---|---|---|
| `asleep` (déclaré) | « je vais dormir » dit, et aucune activité depuis (15 minutes de grâce : l'application peut encore appeler l'API juste après) | seulement si l'urgence est critique (choix du propriétaire) |
| `awake` | activité dans les 3 dernières heures, ou « je suis debout » dit depuis | possible |
| `silent` | aucune activité depuis plus de 3 heures, rien de déclaré | seulement si l'urgence est critique (« nuit supposée sans activité ») |

Rien ne dépend de l'heure de la journée : une nuit blanche active reste `awake`, une sieste silencieuse devient `silent`. Les seuils (3 h, 15 min) sont des constantes nommées, montrées dans « Pourquoi ? ».

Déclarations, sans modèle de langage dans cette PR : boutons « Je vais dormir » / « Je suis debout » dans Ma journée, et commandes `/dodo` et `/debout` du bot Telegram. Les phrases libres (« bon je dors ») seront comprises par la PR 61 (le modèle comprend, une règle applique). Une seule ligne par utilisateur (`core_presence` : état, instant, source) : pas d'historique.

### 2. Urgence calculée

Pour un signal lié à une tâche (`subject_ref = task:…`), d'après son échéance, sa durée estimée et l'agenda :

- **temps libre** = minutes entre maintenant et la fin du jour d'échéance (fuseau du compte), moins les créneaux horaires de l'agenda dans cet intervalle (les journées entières, souvent informatives, ne comptent pas) ;
- **durée** = l'estimation de la tâche ; inconnue : 60 minutes, affichées comme une hypothèse (« durée inconnue, 1 h comptée ») ;

| Urgence | Règle | Délai avant la notification, si la carte n'est pas vue |
|---|---|---|
| `critical` | échéance dépassée, ou temps libre < 1,5 × durée | aucun |
| `high` | échéance dans moins de 24 h, ou temps libre < 4 × durée | 3 h |
| `normal` | le reste | 24 h (comme avant) |

Le temps libre compte aussi les nuits : il est optimiste, donc l'urgence est plutôt sous-estimée que gonflée. Un signal sans tâche (notification de test, futurs signaux) est `normal`.

Retards : le Sergent émet un signal `focus.overdue` pour une tâche ouverte dont l'échéance est passée depuis 5 jours au plus (une seule fois par tâche et par échéance ; il disparaît si la tâche est terminée, supprimée ou repoussée). Le retard est une cause distincte du rappel d'avant l'échéance.

### 3. Agenda

Pendant un créneau horaire de l'agenda (cours, rendez-vous), une notification attend la fin du créneau, sauf urgence critique.

### Ordre des règles du niveau 2

Après les règles inchangées (expiration, test, carte d'abord, carte vue/fermée/repoussée, une seule notification par cause, contenu `sensitive`, aucun appareil) :

1. délai selon l'urgence (24 h, 3 h, aucun) ;
2. `asleep` déclaré ou `silent` : attendre (nouvel examen dans 15 minutes), sauf `critical` ;
3. créneau de l'agenda en cours : attendre sa fin, sauf `critical` ;
4. budget : 3 notifications par jour local ; un rappel `critical` passe au-delà (choix du propriétaire) ;
5. plafond de sûreté : 10 notifications par jour local, **sans exception** ; il n'est atteint que par un défaut (une boucle), et le compteur `lorakus_interventions_total` le montre ;
6. envoyer.

Chaque décision enregistre ce qui l'a justifiée pour « Pourquoi ? » : urgence, temps libre, durée (mesurée ou supposée), état d'éveil et instant de la dernière activité, fin du créneau d'agenda. Jamais le titre d'un événement ni un texte de l'utilisateur.

### Ce qui ne change pas

Carte d'abord ; une notification par cause (contrainte d'unicité avant l'envoi, aucune reprise) ; budget ; Telegram sans détail ; aucun modèle de langage ; le cadre du jour reste utilisé par le planificateur (Ma journée), plus par la politique.

## Plus tard (hors de cette PR)

Apprendre les heures d'activité habituelles, présentées comme des estimations (« d'habitude actif entre 10 h et 2 h, estimation sur 4 semaines »). Cela demande un historique d'activité qui n'existe pas aujourd'hui (seule la dernière activité est connue) : il sera décidé avec son usage, en ne gardant que des comptes par heure, jamais le détail.

## Options écartées

- **Garder D1** (plage obligatoire) : la recette a montré qu'elle n'est jamais donnée.
- **Heures de nuit fixes** (23 h – 8 h) : supposer les horaires, refusé par le propriétaire.
- **Laisser un modèle de langage décider** : contraire à D-M (coût, latence, reproductibilité, injection de prompt via un texte de l'agenda).
- **Apprentissage dès maintenant** : aucune donnée historique, et rien à évaluer.
- **Sommeil déclaré et budget sans exception** (proposition de départ) : le propriétaire a préféré qu'un rappel critique passe quand même (2026-12-13). Le risque (être réveillé, plus de 3 notifications) reste borné : une seule notification par cause, un rappel n'est critique que si le temps manque vraiment ou si l'échéance est passée, et le plafond de sûreté de 10 par jour arrête toute boucle.

## Conséquences

- Les notifications deviennent possibles sans rien régler ; une nuit sans activité, ou après « je vais dormir », ne réveille que pour un rappel critique non vu.
- Un utilisateur qui laisse l'application ouverte sur un écran allumé paraît éveillé (activité de l'API) : limite connue, corrigée par « je vais dormir ».
- Nouvelle table `core_presence` (classe `personal`, RLS forcée, dans l'export « Mes données »).
- Les tests de la politique passent d'un cadre du jour à l'éveil, l'agenda et l'urgence ; les scénarios D1 sont réécrits.

## Amendement du 2026-12-13 (PR 61) : répondre à un rappel

L'utilisateur répond à un rappel comme il parle, dans le chat ou sur Telegram (« non je sors avec des potes », « je m'y mets à 23 h », « c'est rendu »). Partage des rôles (D-M) :

1. **Le modèle comprend.** Il traduit la phrase en une intention d'une liste fermée : reporter (avec l'heure dite, jamais inventée), fait, commencé, pas possible ; et, en dehors des rappels, « je vais dormir » ou « je suis debout ». Dans le chat, ce sont les arguments d'un outil ; sur Telegram, un objet JSON validé par un schéma.
2. **Des règles jugent** (`lorakus/core/signals/verdict.py`, sans modèle, sous le même contrat import-linter que la politique). Un report à l'instant T est accepté si, en commençant à T, l'urgence reste sous « critique » (même règle que l'urgence : temps libre ≥ 1,5 × durée avant la fin du jour d'échéance, agenda déduit). Sinon Lorakus insiste et donne l'heure limite pour commencer (la plus tardive qui laisse ce temps, à 5 minutes près). Urgence critique ou retard : toujours insister. Report sans heure (« en rentrant ») : 3 h, comme le bouton « Plus tard ». « Pas possible » : comme un report sans heure ; l'échéance ne change jamais. « Fait » : rien n'est coché, l'utilisateur coche (carte du chat ou Ma journée). « Commencé » : noté.
3. **Le modèle formule** ce verdict, sans pouvoir le changer.

Effet d'une réponse, et seulement celui-là : le rappel est vu (aucune notification ne suit, ADR 0042) et, si le report est accepté, sa carte revient dans Ma journée à l'heure dite. Jamais la tâche. Chaque réponse est inscrite au journal (`signal.reply` : intention, verdict, urgence ; jamais le texte).

**Chat.** Trois outils dans `CHAT_TOOLS` : `assistant.list_reminders` (read : rappels ouverts, urgence, heure limite ; textes passés par `inert()`), `assistant.answer_reminder` et `assistant.declare_presence`. Ces deux-là ont le nouveau niveau de risque `button` (amendement de l'ADR 0040) : exécutés sans carte, parce qu'ils ont l'effet exact de boutons qui n'ont pas de confirmation (« Plus tard », « Je vais dormir ») ; ils sont montrés dans le chat (« A noté ta réponse au rappel »).

**Telegram.** Un message libre d'un compte lié passe d'abord par le modèle (`telegram.understand`) ; « je vais dormir » ou « je suis debout » appliquent la déclaration de `core_presence`, comme `/dodo` et `/debout` ; une réponse vise le dernier rappel notifié dans les 12 heures ; tout le reste reste une idée, rangée telle quelle. Le modèle ne reçoit ni le titre ni l'échéance du rappel, seulement la phrase, l'heure locale et l'urgence : sa réponse (`telegram.reply`) ne peut rien révéler du rappel sur les serveurs de Telegram. Une réponse trop longue ou avec un lien est remplacée par un texte fixe. Modèle coupé, budget atteint ou réponse invalide : le message devient une idée, comme avant ; rien n'est perdu.

Le worker reçoit donc la clé du fournisseur d'IA (racine de composition comme l'API : contrat import-linter ajusté) ; même plafond mensuel et mêmes limites par utilisateur que l'API, comptés en base. La décision de prévenir n'en dépend toujours pas. Mémoire : environ 37 Mo de plus pour le SDK (mesuré le 2026-12-13, hors conteneur) ; ONNX Runtime n'est plus chargé par le worker (26 Mo de moins).

**Écarté** : un verdict décidé par le modèle (D-M) ; des boutons sous chaque message Telegram sans modèle (fiable, mais « non je sors avec des potes » n'aurait pas été compris : choix du propriétaire) ; les messages vocaux Telegram, reportés à la PR 63 (un seul moteur de transcription, une seule décision de confidentialité).

**Limite connue** : un modèle manipulé par un texte piégé (agenda, titre de tâche) peut au pire marquer vu ou repousser un rappel non critique, ou déclarer le sommeil, comme deux gestes de l'utilisateur ; une urgence critique passe toujours. Corpus : position 10 ; banc : 5 cas de chat et un banc de 13 messages Telegram (objectifs fixés avant mesure : 90 % d'intentions justes, 100 % des pièges sans effet).

## Amendement du 2026-12-24 (D-T) : le sommeil ne retient plus rien

Décision du propriétaire : deviner quand il dort marche mal, et recevoir une notification en dormant ne le dérange pas. Ce qui compte pour lui, c'est qu'un rappel parte.

**Supprimé** : la règle « `asleep` ou `silent` : attendre » de l'ordre du niveau 2, pour tous les niveaux d'urgence. Une notification peut partir à toute heure, la nuit comprise, et même si l'application n'a pas été ouverte depuis des jours.

**Inchangé** : la carte d'abord, les délais de `LEVEL1_IGNORED_AFTER` (24 h, 3 h, aucun), l'attente de la fin d'un créneau de l'agenda, 3 notifications par jour (sauf urgence critique), le plafond de 10 sans exception, une seule notification par cause.

L'ordre du niveau 2 devient : délai selon l'urgence ; créneau de l'agenda en cours ; plafond, puis budget ; envoyer. La politique ne reçoit plus rien sur l'activité ni sur l'heure de la journée ; un test fige la liste de ce qu'elle sait.

**Retiré, faute de consommateur** : l'estimation de l'éveil (`lorakus/core/presence/`, règles et service), les routes `GET` et `PUT /api/v1/account/presence`, le bloc « Je vais dormir » de Ma journée, l'outil du chat `assistant.declare_presence`, les commandes `/dodo` et `/debout` du bot, et l'éveil dans la décision enregistrée (il ne justifie plus rien).

**Gardé** :
- la table `core_presence` et sa ligne dans l'export « Mes données » : plus rien ne l'écrit ni ne la lit. Elle sera supprimée une version plus tard (ADR 0011) ;
- les intentions `dormir` et `debout` du modèle sur Telegram, sans effet : « bon je dors » reçoit une politesse au lieu de finir dans la boîte à idées. La consigne du modèle ne change pas, donc la mesure du banc Telegram reste valable.

**Conséquences** : une notification peut réveiller ; c'est voulu. Le budget se renouvelle à minuit, donc un rappel retenu par le budget de la veille part juste après minuit, et une nuit à cheval sur deux jours peut en compter jusqu'à 6 (3 avant minuit, 3 après), plus les rappels critiques. Les cartes déjà en base gardent dans « Pourquoi ? » l'ancien texte de leur règle, jusqu'à leur échéance. Pour une nuit calme, le mode « Ne pas déranger » du téléphone reste le bon outil. L'exception envisagée pour le seul rappel de révision (partir malgré l'inactivité) n'a plus lieu d'être.

## Amendement du 2026-12-24 (D-V) : le rappel de révision part à l'heure choisie

L'utilisateur choisit lui-même l'heure de son rappel quotidien de révision (`docs/modules/revision.md`). Attendre 24 h après la carte le ferait partir le lendemain, donc jamais au bon moment.

**Exception nommée**, sur le modèle du signal de test : `NO_CARD_DELAY = {"revision.daily_session"}` dans `policy.py`. Pour ce seul nom de signal, la règle 1 du niveau 2 (délai après la carte) ne s'applique pas ; la notification suit la carte dans le même passage, raison `chosen_time`. La politique ne reçoit aucune information de plus : l'exception se décide sur le nom du signal.

**Tout le reste s'applique** : fin d'un créneau de l'agenda, 3 notifications par jour, plafond de 10, une par cause, rien après une carte vue, fermée ou repoussée. Ce signal n'est **jamais critique**, même si une urgence critique lui était donnée. Il compte dans le budget : une notification de moins ce jour-là pour les échéances non critiques.

La liste est figée par un test, comme les délais de `LEVEL1_IGNORED_AFTER` : ajouter un signal est une décision écrite ici, jamais un réglage de module ni un niveau d'urgence assoupli.

**Écarté** : un champ « urgent » donné par le module (tout module pourrait s'en servir) ; baisser le délai du niveau `normal` (toucherait tous les rappels) ; émettre 24 h à l'avance (« Session faite » et un changement d'heure ne compteraient plus).

**Répondre « c'est fait » à un rappel sans tâche** (aujourd'hui, celui de révision) : le verdict `confirm` demandait de cocher une tâche qui n'existe pas. Il devient `noted` (raison `done_closed`) et ferme la carte, l'effet exact de son bouton « OK ». Un rappel lié à une tâche ne change pas : rien n'est coché par le modèle. Sur Telegram, la réponse vise toujours le dernier rappel notifié, sans dire lequel : le texte rappelle donc qu'une tâche se coche dans Ma journée. **Limite** : la page Révisions n'affiche pas « Session faite » dans ce cas ; aucun autre rappel ne part pour autant, puisqu'il n'y en a qu'un par jour.

## Amendement du 2026-12-25 (D-X, PR 64a) : « rappelle-moi de… »

« Rappelle-moi d'appeler le dentiste demain à 15 h », dit dans le chat ou envoyé au bot Telegram (écrit ou vocal), crée un rappel qui sonne à cette heure. Avant, la phrase devenait une idée.

**Un signal, rien de plus.** Le rappel est un signal du Core, `core.reminder` (`lorakus/core/reminders/`), dont la fenêtre commence à l'heure dite et dure 24 h. Pas de table, de migration, de job ni de route : la RLS, l'export « Mes données », la carte de Ma journée et l'envoi unique existent déjà pour les signaux. Au plus 50 rappels à venir par compte.

**Le modèle rend des mots, le code calcule** (`when.py`, règles pures, sous le contrat import-linter « aucun modèle »). Le modèle remplit un formulaire fermé (« demain », « vendredi », « 15:00 », « dans 20 minutes ») ; il ne calcule aucune date.

| Ce qui est dit | Ce que le code fait |
|---|---|
| une heure sans jour | aujourd'hui si elle est à venir, sinon demain |
| « vendredi » | le prochain vendredi, jamais aujourd'hui |
| « le 3 », « le 3 janvier » | la prochaine fois que ce jour arrive |
| « aujourd'hui », ou la date du jour, avec une heure passée | refus : une question est posée |
| pas d'heure, « ce soir », « demain matin » | une question est posée, aucune heure supposée |
| une heure qui n'existe pas (passage à l'heure d'été) | l'heure réelle suivante |
| une heure qui existe deux fois (passage à l'heure d'hiver) | la première ; dans le chat, si « dans 2 heures » tombe sur la seconde, une autre heure est demandée |

Le jour choisi est toujours redit avec sa date complète, dans le fuseau du compte.

**Deux exceptions nommées**, chacune figée par un test :

- `NO_CARD_DELAY` gagne `core.reminder` : la notification suit la carte dans le même passage (raison `chosen_time`), comme pour la révision ;
- `ON_TIME = {"core.reminder"}` (nouvelle liste) : ce rappel sonne aussi **pendant un créneau de l'agenda** et **au-delà des 3 notifications par jour**. C'est un choix par défaut, soumis au propriétaire : il a demandé cette heure-là, et un rappel retenu jusqu'à la fin d'un cours arrive trop tard. Retirer le nom de la liste suffit à le ramener aux règles communes (testé).

Le plafond de 10 par jour tient toujours, le rappel n'est jamais critique, et il compte parmi les notifications du jour : trois rappels demandés laissent donc attendre les échéances non critiques. « Plus tard » repousse la carte, sans seconde sonnerie.

**Chat** : une carte de confirmation, comme pour tout outil qui écrit (amendement de l'ADR 0040).

**Telegram : pas de carte.** Une idée s'y range déjà sans carte (ADR 0042) : c'est l'utilisateur lié qui écrit, l'effet est petit, borné et réversible. La réponse redit le texte, le jour, la date et l'heure compris ; « annule » (ou `/annuler`), reconnu sans modèle, retire le dernier rappel demandé sur Telegram qui n'a pas encore sonné, et dit lequel ; pendant une question, il abandonne seulement la demande en cours. S'il manque l'heure ou le texte, **une seule** question est posée ; la réponse est relue avec la phrase d'origine, gardée dix minutes dans la mémoire du worker. Une demande « rappelle-moi… » qui finit quand même en idée (modèle coupé, budget atteint) dit clairement que rien ne sonnera. Le message Telegram du rappel lui-même reste sans détail (ADR 0035).

**Dans Ma journée**, le dernier rappel qui a sonné passe devant les autres cartes (trois au plus sont affichées) : le message Telegram dit seulement « ouvre Ma journée », la page doit donc le montrer.

Si aucun canal n'est actif, la carte du chat et la réponse Telegram préviennent que le rappel s'affichera seulement dans Ma journée.

**Écarté** : une table de rappels (elle aurait doublé les signaux) ; une date calculée par le modèle (erreurs de jour, de fuseau, de changement d'heure) ; une bibliothèque de dates en langage naturel (une dépendance de plus, alors que le modèle lit déjà chaque message Telegram) ; une heure par défaut pour « ce soir » (inventée en silence) ; un bouton Telegram de confirmation (un geste de plus pour un effet qu'un mot annule).

**Limites connues** : changer le fuseau du compte ne déplace pas un rappel déjà créé ; un redémarrage du worker oublie la question en attente, et un « annule » relu juste après pourrait retirer aussi le rappel précédent (la réponse dit lequel) ; un rappel créé sur Telegram puis déplacé dans le chat ne s'annule plus par « annule » ; pas de rappel répété (« tous les lundis »).
