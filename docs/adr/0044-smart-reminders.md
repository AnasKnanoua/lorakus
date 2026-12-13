# ADR-0044 — Rappels intelligents : quand prévenir, sans plage de travail à donner

- **Statut** : Accepté (2026-12-13, choix du propriétaire sur le sommeil et le budget, PR 60) — remplace la décision D1 de l'ADR 0042 (D-M)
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
