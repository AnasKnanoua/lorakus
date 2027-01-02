# ADR-0044 — Rappels intelligents : quand prévenir, sans plage de travail à donner

- **Statut** : Accepté (2026-12-13, choix du propriétaire sur le sommeil et le budget, PR 60) — remplace la décision D1 de l'ADR 0042 (D-M). **Amendé le 2026-12-24 (D-T) : le sommeil et l'inactivité ne retiennent plus rien** ; la section 1 et la règle 2 du niveau 2 ne s'appliquent plus. **Amendé le 2026-12-24 (D-V)** : une exception nommée au délai après la carte, pour le seul rappel de révision. **Complété le 2026-12-25 (PR 65b)** : « Quoi faire ? » utilise la même urgence. **Amendé le 2026-12-25 (D-X) : un cours ou un rendez-vous ne retient plus aucune notification** ; la section 3 et la règle 3 du niveau 2 ne s'appliquent plus. **Amendé le 2026-12-25 (D-Y) : « Plus tard » donne une nouvelle notification**, à une heure choisie par des règles. **Amendé le 2026-12-25 (D-AA)** : « rappelle-moi de… », rappel demandé à une heure précise. **Amendé le 2026-12-31 (D-AJ)** : une notification au début de chaque tâche d'une journée acceptée, avec son propre plafond. **Amendé le 2026-12-31 (D-AK)** : un jour sans journée acceptée, une chose à commencer pendant le temps libre (dernier amendement)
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
2. **Des règles jugent** (`lorakus/core/signals/verdict.py`, sans modèle, sous le même contrat import-linter que la politique). Un report à l'instant T est accepté si, en commençant à T, l'urgence reste sous « critique » (même règle que l'urgence : temps libre ≥ 1,5 × durée avant la fin du jour d'échéance, agenda déduit). Sinon Lorakus insiste et donne l'heure limite pour commencer (la plus tardive qui laisse ce temps, à 5 minutes près). Urgence critique ou retard : toujours insister. Report sans heure (« en rentrant ») : l'heure du bouton « Plus tard » (3 h à l'origine, choisie depuis D-Y). « Pas possible » : comme un report sans heure ; l'échéance ne change jamais. « Fait » : rien n'est coché, l'utilisateur coche (carte du chat ou Ma journée). « Commencé » : noté.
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

## Amendement du 2026-12-25 (PR 65b) : « Quoi faire ? » suit la même urgence

Le bouton « Quoi faire ? » propose une tâche à commencer. S'il avait sa propre règle, il pourrait dire autre chose qu'une notification reçue une minute plus tôt. `core/signals/suggestions.py` appelle donc `urgency.assess` avec les mêmes entrées que les rappels (échéance et durée de la tâche entière, agenda jusqu'à l'échéance) ; un test compare les deux résultats sur la base.

**Ordre** : urgence (un retard est toujours critique, et son jour est passé : il vient en premier), puis échéance, puis les tâches sans date ; à égalité, l'ordre du planificateur. Cinq propositions au plus, une par tâche : d'une tâche découpée, sa prochaine étape. Aucun modèle de langage.

**« Je commence »** ferme le rappel encore ouvert de la tâche, carte affichée, repoussée ou à venir : sinon une notification partirait pour une tâche déjà commencée. Les règles de rappel ne changent pas. Le retard, lui, sera toujours signalé. **Limite** : sans rappel en cours, rien n'est enregistré. Une tâche commencée plus de 3 jours avant son échéance aura donc son rappel à J-3, et une tâche notée depuis moins de 10 minutes le sien au passage suivant du Sergent, sauf si une de ses étapes est terminée.

**Écarté** : le plan de Ma journée (vide tant qu'aucune plage de travail n'est donnée) ; un modèle de langage (plus lent, non reproductible, et le nom des tâches partirait chez un fournisseur pour un simple tri).

## Amendement du 2026-12-25 (D-X) : un cours ne retient plus rien

Décision du propriétaire : « on peut m'envoyer des notifications même quand je suis en cours, même quand je suis en train de dormir ». Son téléphone est en vibreur : une notification en cours ne le gêne pas, un rappel qui arrive trop tard, si.

**Supprimé** : la règle « créneau de l'agenda en cours : attendre sa fin », pour tous les niveaux et tous les signaux, révision comprise. Avec elle partent la raison `in_event`, `event_until` (`Surroundings` et décision enregistrée) et `current_event_end`, qui n'avaient plus d'usage. Un test fige la liste de ce que la politique sait : le créneau en cours n'y est plus.

**Inchangé** : la carte d'abord, les délais (24 h, 3 h, aucun), 3 notifications par jour (sauf urgence critique), le plafond de 10, une seule notification par cause. L'agenda sert toujours à calculer le temps libre, donc l'urgence d'un rappel et son verdict.

L'ordre du niveau 2 devient : délai selon l'urgence ; plafond, puis budget ; envoyer.

**Conséquences** : une notification peut arriver pendant un cours. Un rappel qui attendait la fin d'un cours au moment du déploiement (`in_event`) est réexaminé à la fin de ce cours, comme prévu avant. Les cartes déjà en base gardent dans « Pourquoi ? » l'ancien texte de leur règle, jusqu'à leur échéance.

**Mots** : les textes de l'application disent « notification », pas « sonner ». Lorakus n'impose ni son ni vibration (`frontend/public/sw.js` n'en règle aucun) : c'est le réglage du téléphone qui décide.

**Écarté** : une option « ne pas me déranger en cours » (personne ne la demande ; le mode « Ne pas déranger » du téléphone fait mieux).

## Amendement du 2026-12-25 (D-Y) : « Plus tard » revient au bon moment

Décision du propriétaire : une nouvelle notification après « Plus tard », « à une heure choisie par lorakus en fonction de moi, de mon emploi du temps ». Avant, la carte revenait après 3 heures fixes, sans notification.

**L'heure** (`core/signals/later.py`, fonction pure, aucun modèle de langage) : le premier moment libre assez long pour avancer.

1. **Au moins 1 h après.** C'est la durée supposée d'une tâche sans estimation. Plus tôt, ce serait « tout de suite » ; plus tard, du temps perdu avant l'échéance.
2. **Assez long** : la durée de la tâche, plafonnée à 1 h (un long travail se commence dans une heure libre) ; 15 minutes pour un rappel sans tâche.
3. **Dans la plage de travail du jour**, hors pauses, s'il en a donné une. Sinon, hors des créneaux de l'agenda.
4. **Jamais trop tard pour finir** : à cette heure, l'urgence doit rester sous « critique », comme pour juger un report.
5. **À 15 minutes d'une autre notification déjà annoncée.**
6. **Si l'échéance ou la fin du rappel l'impose**, le délai descend à 15 minutes et un court moment libre suffit ; en dernier recours, l'heure tombe pendant un cours. S'il ne reste pas ce temps, le rappel ne revient pas, et l'écran le dit.

Repli quand on ne sait rien (agenda vide, aucune plage) : dans 1 h. Aucune heure de la journée n'est supposée, la nuit comprise (D-T) : dit à 23 h sans rien dans l'agenda, « plus tard » donne minuit. « Autre heure » corrige en un geste, et une heure dite par l'utilisateur l'emporte toujours sur ce calcul ; dans le chat et sur Telegram, elle reste jugée comme avant (trop tard pour finir : Lorakus insiste).

**La promesse.** L'écran ne doit pas annoncer une notification qui ne partira pas. Le report calcule donc quand elle partira vraiment, et l'enregistre (`next_check_at`) :

- il y a de la place ce jour-là (parties + déjà annoncées < 3, ou urgence critique à cette heure) : à l'heure choisie ;
- sinon : au début du premier jour qui a de la place, et l'écran dit que la notification attendra ;
- aucun appareil, ou aucun jour avant la fin du rappel : « sans notification ».

La place annoncée est prise à ce moment-là : les autres rappels non critiques la comptent (`Surroundings.reserved_today`), et le budget n'est pas vérifié une seconde fois à l'heure dite, sinon une urgence partie entre-temps ferait mentir l'écran. Le plafond de 10, lui, est vérifié à l'envoi. Un seul calcul du budget à la fois par compte (verrou `lock_budget`, pris avant la ligne du rappel) : deux « Plus tard » touchés ensemble ne se partagent pas la dernière place.

**Répondre après un « Plus tard »** (chat, Telegram) : « je m'y suis mis » ou « c'est fait » annule la notification annoncée ; un nouveau report refusé ne change rien, et la réponse redit l'heure déjà annoncée. Sur Telegram, l'heure et la raison sont ajoutées par le code après la phrase du modèle, qui ne les connaît pas.

**Dans la politique** : avant l'heure, attendre (`postponed`) ; à l'heure, envoyer (`postponed_due`) sans délai après la carte, même si elle a été revue ; une carte fermée, un contenu `sensitive` et l'expiration arrêtent toujours tout.

**Ce qui part chez Telegram** : l'heure de la notification et sa raison (« quand ton agenda se libère »), donc parfois l'heure de fin d'un cours ; jamais son nom, ni rien du rappel. Le modèle ne les reçoit pas.

**Limites** : sans place aujourd'hui, la notification part au début du premier jour qui en a, minuit, sans regarder l'agenda de ce jour. Si des urgences ou des rappels ajoutés ensuite atteignent le plafond de 10, une heure déjà annoncée est repoussée à minuit. L'heure du rappel de révision n'est pas connue du Core avant qu'il soit dû : deux notifications peuvent se suivre de près. Un « jour sans travail » n'écarte pas ce jour. Un rappel repoussé avant le déploiement reste sans notification, comme l'écran l'avait dit.

**Écarté** : une heure fixe (3 h, 1 h) ; un modèle de langage (D-M) ; l'apprentissage de ses heures (trop peu de notifications réelles : `ROADMAP.md`, « Idées ») ; un second signal pour la relance (ADR 0042).

## Amendement du 2026-12-25 (D-AA, PR 64a) : « rappelle-moi de… »

« Rappelle-moi d'appeler le dentiste demain à 15 h », dit dans le chat ou envoyé au bot Telegram (écrit ou vocal), crée un rappel, avec une notification à cette heure. Avant, la phrase devenait une idée.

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
- `ON_TIME = {"core.reminder"}` (nouvelle liste) : ce rappel est **hors du budget de 3 par jour**, confirmé par le propriétaire : il part à l'heure dite, même après les 3 du jour. Retirer le nom de la liste suffit à le ramener aux règles communes (testé).

**Hors budget dans les deux sens** : ces rappels ne comptent pas non plus dans les 3 du jour. Le budget limite les interruptions décidées par Lorakus ; celles-ci, l'utilisateur les a demandées. Sinon trois rappels personnels feraient taire une échéance, ou une notification annoncée après un « Plus tard » (D-Y).

Le plafond de 10 par jour tient toujours, tous rappels comptés, et le rappel n'est jamais critique. « Plus tard » suit D-Y : une nouvelle notification au premier moment libre, elle aussi hors budget ; et l'heure choisie pour un autre rappel s'écarte de 15 minutes d'un rappel demandé.

**Chat** : une carte de confirmation, comme pour tout outil qui écrit (amendement de l'ADR 0040).

**Telegram : pas de carte.** Une idée s'y range déjà sans carte (ADR 0042) : c'est l'utilisateur lié qui écrit, l'effet est petit, borné et réversible. La réponse redit le texte, le jour, la date et l'heure compris ; « annule » (ou `/annuler`), reconnu sans modèle, retire le dernier rappel demandé sur Telegram encore à venir, et dit lequel ; pendant une question, il abandonne seulement la demande en cours. S'il manque l'heure ou le texte, **une seule** question est posée ; la réponse est relue avec la phrase d'origine, gardée dix minutes dans la mémoire du worker. Une demande « rappelle-moi… » qui finit quand même en idée (modèle coupé, budget atteint) dit clairement qu'il n'y aura pas de notification. Le message Telegram du rappel lui-même reste sans détail (ADR 0035).

**Dans Ma journée**, le dernier rappel notifié passe devant les autres cartes (trois au plus sont affichées) : le message Telegram dit seulement « ouvre Ma journée », la page doit donc le montrer.

Si aucun canal n'est actif, la carte du chat et la réponse Telegram préviennent que le rappel s'affichera seulement dans Ma journée.

**Écarté** : une table de rappels (elle aurait doublé les signaux) ; une date calculée par le modèle (erreurs de jour, de fuseau, de changement d'heure) ; une bibliothèque de dates en langage naturel (une dépendance de plus, alors que le modèle lit déjà chaque message Telegram) ; une heure par défaut pour « ce soir » (inventée en silence) ; un bouton Telegram de confirmation (un geste de plus pour un effet qu'un mot annule).

**Un rappel repoussé** se liste, se déplace et s'annule comme les autres, à l'heure de sa prochaine notification. Depuis le 2027-01-02, le chat lit aussi qu'il a été repoussé et l'heure demandée au départ (« prévu d'abord ») : sans cela, à « mes rappels repoussés reviennent quand ? », le modèle pouvait l'oublier. Si le plafond du jour est atteint, il lit aussi quand la carte revient dans Ma journée, avant la notification. Un rappel que ce plafond retient sans « Plus tard » n'est pas dit repoussé ; déplacé, il repart de sa nouvelle heure. La page « Rappels » ne change pas.

**Limites connues** : au-delà de 10 notifications prévues le même jour, un rappel est créé sans avertissement et part à minuit ; changer le fuseau du compte ne déplace pas un rappel déjà créé ; un redémarrage du worker oublie la question en attente, et un « annule » relu juste après pourrait retirer aussi le rappel précédent (la réponse dit lequel) ; un rappel créé sur Telegram puis déplacé dans le chat ne s'annule plus par « annule » ; pas de rappel répété (« tous les lundis »).

## Amendement du 2026-12-25 (D-AB, PR 64b) : une échéance change, son rappel s'en va

Un rappel d'échéance ou de retard vaut pour une date. La veille du Sergent retirait déjà celui de l'ancienne date, mais elle passe toutes les 10 minutes : une notification fausse pouvait partir entre-temps. Désormais :

- **Dans la même transaction que le changement** (`core/signals/deadline.py`, appelé par le planning), depuis le chat comme depuis la page Cours : tout rappel encore vivant de la tâche est retiré, carte et « Plus tard » promis compris. La nouvelle date donnera son propre rappel, selon les règles habituelles.
- **Revenir ensuite à l'ancienne date** redonne un rappel : la clé de la cause est libérée par ce retrait-là. Une cause reste unique tant que l'échéance ne change pas.
- **La veille ne ressuscite pas l'ancienne date** : avant d'émettre, elle fige l'échéance lue (`hold_due_dates`) ; une tâche en train de changer est laissée au passage suivant, sans attente.

**Limites** : une notification décidée juste avant le clic part quand même ; un « rappelle-moi de… » n'est pas lié à une tâche et ne bouge pas avec elle.

## Amendement du 2026-12-25 : la réponse à « Plus tard » se voit et se redit

Deux défauts vus en production, après deux « Plus tard » à la suite (un rappel demandé, puis la révision). Les deux notifications étaient bien prévues ; Lorakus le disait mal.

- **Dans Ma journée**, la réponse prend la place de la carte touchée : l'heure en grand, la raison dessous, « Autre heure ». Chaque rappel garde la sienne jusqu'à ce que la carte revienne. Avant, une seule ligne grise sous la liste, effacée par le « Plus tard » suivant. En quittant la page, ces réponses disparaissent : le chat les redit.
- **La notification d'un rappel sans tâche** ouvre le même écran que les autres, avec « C'est fait » (ferme le rappel) et « Plus tard ». Avant, l'écran n'avait aucun bouton. La révision ouvre toujours sa page.
- **Dans le chat**, tout rappel repoussé donne sa prochaine notification, quel que soit son module, à la place de « notifié ». S'il n'y en aura pas, la raison est dite : le rappel s'arrête avant, aucun appareil, notifications du jour prises, donnée sensible, ou réponse donnée depuis. Elle est enregistrée au moment du report (`outcome`), donc « Pourquoi ? » la donne aussi. La liste est coupée, et le dit, plutôt que de dépasser la limite des outils.

**Limites** : la raison est celle du moment du report ; un appareil ajouté ou retiré ensuite ne la change pas. La réponse affichée dans Ma journée vaut jusqu'à l'heure dite ou jusqu'à ce qu'on quitte la page.

## Amendement du 2026-12-25 (suite de D-AD) : « Quoi faire ? » suit le plan

Depuis que Lorakus propose les heures de travail (ADR 0018), « Ma journée » et « Quoi faire ? » pouvaient nommer deux tâches différentes : le plan fait passer une échéance proche devant une pile de retards, la règle de l'urgence non. Deux écrans qui se contredisent, c'est ce qui perd le propriétaire.

La PR 65b écartait le plan parce qu'il était vide sans horaires donnés ; ce n'est plus le cas. « Quoi faire ? » lit donc le même plan que la page (`read_today`) : d'abord ses tâches, dans l'ordre de leurs heures (celles de demain si rien n'est prévu aujourd'hui), puis les autres par urgence, comme avant. L'API rend l'heure du premier bloc (`starts_at`) et une phrase quand ce n'est pas pour tout de suite (`planned` : « Prévu à 15 h 45, après « Machine Learning ». »). À moins d'une demi-heure, c'est maintenant : aucune heure. L'urgence affichée reste celle des rappels.

**Limite** : une notification peut nommer une tâche qui n'est pas la première du plan. Elle parle d'une seule tâche, au moment où sa propre échéance l'exige ; le plan, lui, en ordonne plusieurs.

## Amendement du 2026-12-26 (D-AF) : la page « Rappels »

Un rappel demandé ne se voyait que dans le chat. `/api/v1/reminders` le montre et le règle, avec le service de D-AA : aucune table, aucun job, aucune règle de notification de plus.

| Route | Effet |
| --- | --- |
| `GET` | `upcoming` : rappels demandés encore à venir, « Plus tard » compris, le plus proche d'abord ; `recurring` : rappels réguliers des modules actifs, en lecture ; `notice` : une phrase si aucune notification n'est activée |
| `PATCH /{id}` | Une date et une heure dans le fuseau du compte. L'ancien signal est retiré, un autre est émis : **l'identifiant change** |
| `DELETE /{id}` | Annule : ni carte, ni notification |

- **404** : déjà parti, annulé, d'un autre compte, ou d'un autre type de signal ; même phrase dans tous les cas. **422** : heure passée, à plus d'un an, ou doublon. Un refus ne change rien : la transaction est annulée.
- **« Plus tard » sans notification** (aucun appareil, ou plafond du jour) : le rappel reste dans la liste jusqu'au retour de sa carte, et sa phrase finit par « sans notification ». Sans cela, il disparaissait de partout entre les deux.
- **Heure** : calculée par `when.on_day`. Les règles de changement d'heure de D-AA s'appliquent ; une heure qui existe deux fois est la première : cette nuit-là seulement, enregistrer sans rien changer un rappel placé à la seconde l'avance d'une heure.
- **Journal** : `reminder.add` et `reminder.cancel`, source `page` ; jamais le texte ni l'heure. Un rappel de Telegram changé ici n'est plus visé par « annule » sur Telegram, comme après un changement dans le chat.
- **Rappels réguliers** : `recurring_reminders` du manifeste, une fonction `async (session, now)` appelée sous la RLS, seulement si le module est actif. `revision` est le seul à la déclarer. Le Core reçoit les manifestes, pas le registre, qui mènerait au moteur d'IA (contrat import-linter). Sa prochaine fois tient compte d'un « Plus tard » du jour. Une erreur d'un lecteur fait échouer toute la liste : à isoler avant un deuxième module.
- **Chat** : `assistant.list_reminders` les rend sous « réguliers », sans identifiant, avec leur page. Avant, le rappel de révision n'y apparaissait qu'une fois sa carte sortie.

## Amendement du 2026-12-30 (D-AH) : un rappel revient avec sa tâche

Terminer une tâche retire son rappel. La remettre à faire doit le rendre, sinon une échéance passerait sans un mot. Avant, une cause déjà connue ne revenait jamais.

**Règle** : `emit` fait revivre un signal retiré **parce que sa cause avait disparu** (`no_longer_due`, `subject_gone`), et lui seul. Un signal annulé par l'utilisateur, expiré ou encore actif ne change pas.

- **La ligne est la même, donc l'histoire aussi** : carte vue, fermée ou repoussée, notification déjà partie. La politique la relit : jamais deux notifications pour la même cause.
- **Repoussé (« Plus tard »), il revient en carte seulement**, à l'heure dite. La notification annoncée tombe avec la cause : la rendre pourrait contredire « aucune notification ne suivra », ou dépasser les 3 du jour, car sa place a pu être prise. « Pourquoi ? » le dit.
- **Quand** : tout de suite si la veille n'est pas passée entre-temps (la carte n'est jamais partie) ; sinon à son prochain passage.
- Une tâche commencée puis laissée suit la même règle.

**Limites** : un rappel déjà créé garde l'ancien nom après une correction du titre, sur sa carte et dans sa notification : son texte est écrit une fois.

## Amendement du 2026-12-31 (D-AJ) : une notification au début d'une tâche prévue

« C'est l'heure : TP 3 », « 1 h ». Quand l'utilisateur a accepté ses heures (la carte), Lorakus prévient au début de chaque tâche du plan. La toucher ouvre « Commence maintenant ». Aucune IA, ni dans la décision, ni dans le texte (D-M).

### Les heures acceptées sont gardées

À la confirmation, le plan du jour est calculé une fois et chaque tâche donne un signal `core.planned_start`, prêt pour son heure (`signals/starts.py`). Ni table, ni job de plus : `signals.dispatch` passe déjà chaque minute.

- **Une annonce par tâche**, à son premier bloc. Les étapes d'une tâche comptent ensemble.
- **La clé du signal dit le jour, la tâche et l'heure** : deux passages, un redémarrage ou la même heure acceptée de nouveau n'envoient rien deux fois.
- **Changer ou effacer la journée** retire les annonces de l'ancienne dans la même transaction. Une journée seulement proposée n'en crée aucune.
- **Changer ses heures pendant une tâche ne la fait pas annoncer de nouveau.** Le nouveau plan la remet « maintenant », donc à une autre heure (10 h 15 au lieu de 10 h). Déjà annoncée, elle ne l'est encore que si le nouveau plan la repousse vraiment : plus d'un quart d'heure après l'accord, et au moins 30 minutes après l'annonce. Déjà commencée, elle ne l'est plus de la journée. Défaut trouvé par la relecture de sécurité, avant la fusion.

**Écarté : relire le plan à chaque passage.** Le plan repart toujours de « maintenant ». Une tâche pas encore marquée finie y reste en tête : la suivante ne serait jamais annoncée. La même raison fait que « Ma journée » peut afficher une heure plus tardive que celle de la notification ; c'est l'heure acceptée qui est annoncée.

### À l'heure dite, la vérité du moment l'emporte

| Constat à l'envoi | Raison (`outcome`) |
| --- | --- |
| Tâche finie ou supprimée | `subject_gone` |
| « Je commence », « je m'y mets » dans le chat, ou une étape finie ce jour-là depuis l'accord | `started` |
| Journée effacée ou changée | `day_changed` |
| Un événement de l'agenda occupe maintenant ce créneau | `slot_taken` |
| Réglage coupé | `starts_off` |
| 10 minutes de retard ou plus | `too_late` |
| Un autre rappel de la même tâche au même moment | `same_task` |
| Déjà 10 annonces ce jour-là | `starts_ceiling` |

- **Titre et durée relus à l'envoi** : une tâche renommée porte son nouveau nom. Titre en texte simple, 120 caractères au plus, comme les autres rappels.
- **10 minutes** : assez pour un redémarrage du worker et un bail repris (2 minutes), moins que le quart d'heure de la grille du plan. La durée de vie de la notification suit la même limite : un téléphone rallumé plus tard ne la reçoit pas.
- **Même moment : moins de 30 minutes**, le plus petit bloc de travail. Le rappel d'échéance l'emporte s'il est parti, s'il part à cette minute ou s'il est promis après « Plus tard ». Si l'annonce est partie d'abord, le rappel d'échéance attend la fin des 30 minutes.
- **« OK » sur un rappel d'échéance n'annule pas l'annonce** : il dit « j'ai lu », pas « j'ai commencé ». Changer l'échéance non plus : l'heure acceptée tient.
- **Tâche finie par erreur puis remise à faire** (D-AH) avant son heure : annoncée. Déjà annoncée : jamais une seconde fois pour cette heure.
- **« Plus tard »** reste dans la journée de travail : jamais le lendemain.
- **« Je commence »** est maintenant distinct de « OK » dans l'API (action `started`) : il fait aussi taire « toujours pas commencé » pour cette tâche.
- **Ma journée** ne montre que la dernière annonce : le plan affiche déjà les autres.

### Jamais sur Telegram

Une annonce part en Web Push seulement (`WEB_PUSH_ONLY`, liste nommée et figée par un test). Le message Telegram dit « un rappel t'attend », sans dire lequel : jusqu'à dix fois par jour, en double de la vraie notification, il n'apprendrait rien.

- **Sans appareil Web Push** (Telegram seul) : aucune notification, raison `no_device` ; la carte reste dans Ma journée. « Plus tard » ne promet alors que le retour de la carte.
- **Répondre sur Telegram** (« c'est fait ») vise le dernier rappel notifié, jamais une annonce : Telegram ne l'a pas montrée, et la réponse porterait sur une autre tâche. Le chat, lui, voit les annonces. **Limite** : répondre sur Telegram à une annonce lue sur le téléphone vise donc le rappel d'avant, s'il y en a un depuis 12 h.
- **Un rappel d'échéance parti par Telegram seul compte quand même** pour « un seul des deux » : l'annonce de la même tâche, moins de 30 minutes après, ne part pas. L'utilisateur vient d'être prévenu, peu importe par où ; le contraire donnerait deux notifications pour une tâche.

### Un plafond à part

Les annonces ne comptent ni dans les 3 du jour, ni dans le plafond de 10. Elles ont le leur : **10 par jour local**, tous les plans du jour ensemble. Leur nombre ne peut donc jamais retenir un rappel urgent ou demandé, ni l'inverse : c'est vrai par construction, et testé dans les deux sens. Seule exception, voulue : la règle des 30 minutes, pour le rappel d'échéance **de la même tâche**. Au pire, 20 notifications dans la journée, au lieu de 10.

**Écarté** : compter les annonces dans le plafond de 10 en réservant des places aux rappels urgents et demandés. Le nombre de places aurait été deviné, et une journée chargée aurait quand même fini par faire attendre l'un ou l'autre.

### Réglage

« Au début de chaque tâche prévue », page Notifications, allumé d'office (`core_account_settings.planned_starts`, migration 0022, `PUT /api/v1/account/planned-starts`). Le réglage est lu à l'heure de l'annonce : coupé, rien ne part, même déjà préparé ; rallumé, rien ne part en retard.

### Retour à la version d'avant

Essayé avec le code de `8cbb69f` sur le schéma 0022, trois annonces en attente. Aucune erreur : l'ancien code affiche la carte à l'heure prévue, **sans notification**, car il applique ses règles communes (carte d'abord). Il n'envoie que si la tâche est en urgence critique ; cette notification compte alors dans son plafond de 10. Il ne connaît ni le réglage, ni les retraits : une journée changée pendant ce temps laisse les anciennes cartes. Au retour du nouveau code, les annonces passées expirent sans bruit et les suivantes partent à l'heure.

### Limites

- Une tâche ajoutée après l'accord n'est pas annoncée, tant que les heures ne changent pas : les mêmes heures ne s'acceptent pas deux fois (« C'est déjà le cadre de ce jour »).
- « Je commence » n'est retenu que si la tâche a un rappel ou une annonce ; c'est le cas de toute tâche d'une journée acceptée. (Levé par D-AK.)
- Une tâche commencée sans le dire à Lorakus est annoncée quand même.

## Amendement du 2026-12-31 (D-AK) : une chose à commencer pendant le temps libre

Un jour sans journée acceptée, rien ne disait à l'utilisateur de s'y mettre. Quand il est libre, une notification lui propose maintenant **une seule chose** : « Tu as du temps : TP 3 », « 1 h, à rendre vendredi ». La toucher ouvre « Commence maintenant ». Des règles, sans modèle de langage (D-M).

Un job, `signals.free_time`, regarde toutes les cinq minutes (`signals/free_time.py`) et écrit un signal `core.free_time` quand tout est vrai. `signals.dispatch` **pose la même question une seconde fois juste avant d'envoyer** : si la réponse a changé, rien ne part. Une proposition n'est donc jamais envoyée en retard, même après un redémarrage.

### Quand

| Condition | Précision |
| --- | --- |
| Aucune journée donnée ce jour-là | Acceptée, ses tâches sont déjà annoncées (D-AJ). « Je ne travaille pas » : rien |
| Libre maintenant | Les heures de la proposition (D-AD) : de 10 h à 21 h, hors repas, hors agenda et la demi-heure qui suit |
| Assez de temps devant lui | Une demi-heure, ou la durée de la chose si elle est plus courte |
| Pas déjà au travail | Après « Je commence » ou une étape finie, silence pendant la **prochaine étape ouverte** de cette tâche (une heure si sa durée n'est pas connue). Sans étape : toute sa durée. Toutes ses étapes faites : une demi-heure |
| Aucun autre rappel tout près | Parti il y a moins de 30 minutes, ou à partir dans les 30 qui viennent, quelle que soit sa tâche |
| Trois par jour local, à 3 heures d'écart | Comptées à part, comme les annonces de D-AJ |

### Quoi

Le premier choix de « Quoi faire ? », lu par la même fonction (`suggestions.ranked`) : la notification et l'écran ne disent jamais deux choses. **Jamais deux fois la même tâche dans la journée** ; ses étapes comptent avec elle. Une étape de projet sans date sort donc à son tour, quand ce qui presse a déjà été proposé. Pour une tâche découpée, la notification dit par où commencer : « Commence par « Choisir le sujet » : 20 min ».

Si « Quoi faire ? » donne une heure plus tard (« Prévu à 13 h 30 »), la proposition l'attend aussi, sauf si la chose tient en entier avant. En pratique, une tâche d'une heure n'est pas proposée quarante minutes avant le repas.

**Pourquoi l'étape, et pas tout le devoir** : la notification dit « Commence par « Choisir le sujet » : 20 min ». Si le silence durait les 5 heures du devoir, une petite étape cochée à 10 h viderait la journée. Chaque étape cochée relance le silence, pour la durée de la suivante. Les annonces d'une journée acceptée (D-AJ) comptent toujours tout le travail qui reste.

### « Je commence » est retenu, même sans rappel

Une tâche sans rappel commencée depuis « Quoi faire ? » n'était enregistrée nulle part : la proposition suivante l'aurait interrompue. L'heure est maintenant gardée sur la tâche (`core_tasks.started_at`, `POST /api/v1/planning/tasks/{id}/started`). Une journée acceptée ensuite n'annonce pas cette tâche, ce qui lève une limite de D-AJ. Après minuit, pendant une nuit de travail, « Je commence » compte pour la veille.

### « Pas aujourd'hui »

Fermer la proposition veut dire non pour la journée : plus aucune avant demain. Ce geste existait déjà sur la carte de Ma journée (« OK », ×). « Commence maintenant », ouvert par la notification, n'avait rien pour refuser : un bouton discret, « Pas aujourd'hui », y fait la même chose, pour les propositions seulement.

- **Le refus tient quoi que devienne la tâche** : finie, supprimée ou même commencée ensuite, l'écran a dit « plus aucune proposition avant demain ». « J'ai fini » n'est pas un refus.
- **« Plus tard »** ne refuse pas : la même chose revient à l'heure dite, et aucune autre d'ici là. Quand Lorakus choisit l'heure, c'est une heure libre : hors repas, hors agenda et la demi-heure qui suit, 21 h au plus tard. Une heure donnée par l'utilisateur est tenue telle quelle, jamais après 22 h. Dix minutes de retard, et elle est abandonnée, comme une annonce.
- **Écarté : la fermer pour trois heures seulement.** Il faudrait dire non trois fois dans la journée.
- **Écarté : des boutons dans la notification elle-même.** Le service worker n'en a aucun aujourd'hui ; ce serait un changement pour tous les rappels.

### Ce qui l'arrête

| Constat | Raison (`outcome`) |
| --- | --- |
| Journée acceptée ou déclarée sans travail | `day_given` (carte retirée aussi) |
| « Pas aujourd'hui » dit sur une autre, celle-ci étant repoussée | `refused` |
| Plus libre, au travail, ou autre chose passe avant | `not_now` (elle peut revenir plus tard dans la journée) |
| Un autre rappel tout près | `other_reminder` (elle attend) |
| Tâche finie ou supprimée ; commencée | `subject_gone` ; `started` |
| Déjà trois | `invites_ceiling` |
| Réglage coupé | `invites_off` |
| Repoussée, puis 10 minutes de retard ou plus (worker arrêté) | `too_late` |

La carte disparaît à 22 h : rien ne reste affiché le lendemain. Ma journée ne montre que la dernière. La notification elle-même expire avec le temps libre, une heure au plus : un téléphone rallumé le soir ne la reçoit pas.

### À part, et jamais sur Telegram

Comme D-AJ : `WEB_PUSH_ONLY`, hors des 3 du jour et du plafond de 10, dans les deux sens. Un point diffère : elle cède à **tout** autre rappel, pas seulement à celui de la même tâche. Une seule règle joue dans l'autre sens, celle de D-AJ : une tâche proposée il y a moins de 30 minutes n'est pas annoncée une seconde fois (`same_task`). Sans appareil Web Push, elle n'est même pas écrite.

### Réglage

« Quand tu as du temps libre », page Notifications, à côté de « Au début de chaque tâche prévue », allumé d'office (`core_account_settings.free_time_invites`, migration 0023, `PUT /api/v1/account/free-time-invites`).

### Retour à la version d'avant

Essayé avec le code de `7a0fd39` sur le schéma 0023, une proposition en attente. Aucune erreur : l'ancien code affiche la carte dans Ma journée, **sans notification** (`level1_pending`), et n'en écrit pas d'autre. Si la tâche est en urgence critique, il la notifie tout de suite et la compte dans son plafond de 10. D'après la lecture de ce code, elle peut alors partir aussi par Telegram, comme une proposition déjà repoussée ; ces deux cas n'ont pas été essayés. Au retour du nouveau code, la proposition reprend ses règles et part au prochain moment libre.

### Limites

- **Un projet sans étape ouverte n'est pas proposé** (« reprends tel projet »). Le Core ne connaît que les tâches. Il faudrait que le module Projets déclare ses projets à reprendre, et que « Quoi faire ? » les montre aussi, sinon la notification et l'écran diraient deux choses.
- Un événement de toute la journée dans l'agenda n'occupe aucune heure, comme pour les heures proposées.
- Une heure promise après « Plus tard » est tenue même si une autre tâche a été commencée ou si un autre rappel part au même moment. Donnée par l'utilisateur, elle l'est aussi pendant un repas ou un cours.
- Dans le chat, « pas aujourd'hui » en réponse à une proposition peut être compris comme « Plus tard ». Le bouton, lui, est sans ambiguïté.
- Un rappel demandé à la dernière minute, après la proposition, peut la suivre de près.
- S'il continue un devoir découpé sans cocher ses étapes, une autre chose peut lui être proposée une fois passée la durée de l'étape. Les 3 heures d'écart tiennent toujours.
- Une tâche commencée sans le dire, ou dite seulement dans le chat alors qu'elle n'a pas de rappel, n'impose pas le silence.

## Amendement du 2027-01-02 (D-AO) : « Quoi faire ? » commence par ce qui est à rendre aujourd'hui

« Quoi faire ? » et la proposition du temps libre suivent la nouvelle règle du plan (ADR 0018) : ce qui est à rendre aujourd'hui passe avant les retards, y compris pour une tâche sans place dans le plan. L'urgence affichée et les règles de notification ne changent pas.

## Amendement du 2027-01-02 (D-AQ) : une notification le premier jour des révisions

« Réviser Maths : Contrôle », « 4 séances, dès aujourd'hui. », à partir de 9 h, le jour de la première séance d'un examen. Une seule par jour, même si plusieurs examens commencent  (« 2 examens à réviser dès aujourd'hui », puis leurs noms).

- **Sans attendre 24 h** : `NO_CARD_DELAY` gagne `academic.revision_start`. Le premier jour n'est vrai que ce jour-là ; avec le délai ordinaire, la notification partirait le lendemain. Carte déjà vue : aucune notification.
- **Dans le budget de 3 par jour**, jamais critique.
- **Jamais sur Telegram** (`WEB_PUSH_ONLY`) : demande d'Anas, rien de nouveau là-bas.
- **Retirée** si les séances partent, si la date change, si l'examen est supprimé ou dès qu'une séance est faite. Après 20 h, elle ne part plus.
- **Aucune** pour un examen noté le jour même : sa carte vient de le dire.
- **Aucune** si la journée acceptée annonce déjà, ce jour-là, tous les examens qui commencent : « C'est l'heure » part à l'heure de la séance, et la carte reste. Le signal nomme ses tâches (`tasks_ref`), la politique répond `planned_today`. **Tant qu'une annonce est à venir, rien n'est définitif** : le signal est revu au plus une heure après, et dix minutes après l'heure de chaque séance. Si une annonce tombe (agenda pris, journée effacée, worker arrêté), la notification du premier jour part alors, même le soir : mieux vaut tard que jamais. Journée acceptée après 9 h, un examen sur deux placé, ou plus de cinq examens le même jour (le sujet d'un signal tient en 200 caractères) : les deux notifications partent.
- **Aucune** à trois jours ou moins de l'examen : le rappel d'échéance part ces jours-là et dit combien de séances il reste. Deux notifications pour le même examen n'apprendraient rien.

9 h et 20 h sont des choix, pas des mesures. Aucun modèle de langage dans cette décision (D-M).
