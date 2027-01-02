# Rappels et notifications : signaux, Web Push, Telegram

Alertes (avertissements, composant `worker` : `LorakusWorkerDown` les masque) : `LorakusSignalsDispatchLate`, `LorakusSignalsDispatchErrors`, `LorakusInterventionDuplicate`, `LorakusNotificationsFailing`, `LorakusTelegramPollStopped`.

Préparer la session : [README](README.md#session). Fonctionnement : ADR 0042 et ses amendements, puis ADR 0044 (quand prévenir : urgence, qui tient compte de l'agenda, et budget ; plus de plage de travail ; ni le sommeil (D-T) ni un cours (D-X) ne retiennent plus rien : une notification en pleine nuit ou pendant un cours est normale, et la raison `in_event` n'existe plus que sur des signaux anciens).

## Symptôme

| Alerte | Signification |
| --- | --- |
| `LorakusSignalsDispatchLate` | `signals.dispatch` ne s'est pas terminé depuis 5 minutes alors que le worker répond : aucune carte « À noter » nouvelle, aucune notification |
| `LorakusSignalsDispatchErrors` | Le traitement d'un signal a planté ; les autres continuent, celui-ci replante à chaque reprise tant que la cause reste |
| `LorakusInterventionDuplicate` | La base a refusé une seconde intervention pour la même cause : rien n'est parti deux fois, mais deux traitements se sont chevauchés (critère de fin de la P5 : à 0) |
| `LorakusNotificationsFailing` | Au moins deux envois (Web Push ou Telegram) en échec en 6 heures ; un envoi en échec n'est jamais repris, la carte reste dans Ma journée |
| `LorakusTelegramPollStopped` | Un jeton est configuré mais le bot n'a pas relevé ses messages depuis 10 minutes ; les idées envoyées attendent chez Telegram (24 heures au plus) |

Un appareil désabonné (réponse 404 ou 410 du service de notification) n'est pas une panne : il est oublié, sans alerte.

## Une notification qui attend (ADR 0044)

Ce n'est pas une panne : la raison est dans la colonne `outcome` des signaux (requête plus bas).

| `outcome` | Ce qui se passe |
| --- | --- |
| `level1_pending`, `level1_pending_high` | La carte attend d'être vue (24 h, ou 3 h si l'échéance approche) ; urgence recalculée chaque heure. Jamais pour `revision.daily_session` ni `core.reminder` (« rappelle-moi de… »), qui partent à l'heure choisie (raison `chosen_time`), ni pour `core.planned_start` (raison `planned`) et `core.free_time` (raison `free_time`) |
| `postponed` | « Plus tard » touché : la notification part à `next_check_at`, l'heure annoncée à l'écran (raison `postponed_due`). Statut `done` : aucune n'était promise (pas d'appareil, ou plus de place avant la fin du rappel) |
| `budget` | Déjà 3 notifications aujourd'hui (jour local), en comptant celles annoncées après un « Plus tard » ; seuls une urgence critique et un rappel demandé (`core.reminder`, qui n'y compte pas) passent. Les annonces du plan (`core.planned_start`) et les propositions du temps libre (`core.free_time`) n'y comptent pas |
| `ceiling` | Déjà 10 notifications aujourd'hui, sans compter les annonces du plan ni les propositions du temps libre : plafond de sûreté, aucune exception ; beaucoup de rappels demandés le même jour, sinon une boucle : voir `lorakus_interventions_total` |
| `planned_today` | Premier jour des révisions (`academic.revision_start`), et la journée acceptée prévoit déjà ces séances : « C'est l'heure » suffit. Statut `active` : une annonce est encore à venir, revu chaque heure ; si elle tombe, la notification part. `done` : toutes sont parties |
| `same_task` | Un rappel (ou une proposition du temps libre) et l'annonce de la même tâche à moins de 30 minutes : un seul part. Statut `active` : le rappel d'échéance partira ensuite ; `done` : l'annonce est abandonnée |

« C'est l'heure : … » (`core.planned_start`, D-AJ) n'attend jamais : à l'heure, ou pas du tout. Pourquoi elle n'est pas partie :

| `outcome` | Ce qui s'est passé |
| --- | --- |
| Aucun signal `core.planned_start` | Journée seulement proposée ou acceptée avant la version qui a apporté D-AJ, tâche ajoutée après l'accord, ou tâche déjà annoncée quand les heures ont changé |
| `too_late` | 10 minutes de retard ou plus : worker arrêté à cette heure-là |
| `starts_ceiling` | Déjà 10 annonces aujourd'hui (leur propre plafond) |
| `starts_off` | Coupée page Notifications |
| `no_device` | Aucun appareil Web Push. Telegram ne compte pas : ces annonces n'y partent jamais, c'est voulu |
| `subject_gone`, `started` | Tâche finie, supprimée ou déjà commencée |
| `day_changed`, `slot_taken` | Journée changée ou effacée, ou créneau pris dans l'agenda |

« Tu as du temps : … » (`core.free_time`, D-AK) n'est écrite que si elle peut partir : trois par jour au plus, entre 10 h et 21 h. Pourquoi il n'y en a pas :

| `outcome` | Ce qui s'est passé |
| --- | --- |
| Aucun signal `core.free_time` | Le plus souvent normal : journée acceptée ou sans travail, pas libre, tâche en cours, moins de 3 h depuis la précédente, « Pas aujourd'hui », rien à faire, réglage coupé ou aucun appareil Web Push. Sinon, voir le job `signals.free_time` (requête plus bas) et `free_time_crashed` dans les journaux |
| `other_reminder` | Un autre rappel est parti ou part à moins de 30 minutes : elle attend |
| `not_now` | Plus vraie à l'envoi (cours ajouté, autre tâche plus pressée) ; elle peut revenir plus tard |
| `too_late` | Repoussée, puis 10 minutes de retard ou plus : worker arrêté à cette heure-là |
| `day_given`, `invites_off` | Journée donnée entre-temps ; coupée page Notifications |
| `subject_gone`, `started` | Tâche finie, supprimée ou commencée |
| `refused`, `invites_ceiling` | Repoussée puis arrêtée par « Pas aujourd'hui » ; déjà trois aujourd'hui |

## Vérifications

Réponses aux rappels (chat et Telegram, PR 61) : intention, verdict, urgence ; jamais le texte :

```bash
dc exec -T postgres psql -U lorakus_admin -d lorakus -c "select occurred_at, details->>'source' as source, details->>'intent' as intention, details->>'decision' as verdict, details->>'reason' as raison, details->>'urgency' as urgence from lorakus.core_audit_events where action = 'signal.reply' order by occurred_at desc limit 20" </dev/null
```

Journaux du worker sur ces sujets :

```bash
dc logs --since 2h worker 2>&1 | grep -E 'signal_dispatch_crashed|free_time_crashed|intervention_duplicate|push_|telegram_' | tail -40
```

Signaux en cours et dernières interventions (aucun texte de rappel, seulement les états) :

```bash
dc exec -T postgres psql -U lorakus_admin -d lorakus -c "select name, status, outcome, postponements, next_check_at, locked_until from lorakus.core_signals where status = 'active' order by next_check_at limit 20" -c "select level, round, channel, reason, delivered, failed, created_at from lorakus.core_interventions order by created_at desc limit 20" </dev/null
```

Appareils en échec (jamais l'adresse d'abonnement) :

```bash
dc exec -T postgres psql -U lorakus_admin -d lorakus -c "select label, failures, last_success_at, last_failure_at from lorakus.core_push_subscriptions order by last_failure_at desc nulls last" </dev/null
```

Job de relève et d'envoi dans Procrastinate :

```bash
dc exec -T postgres psql -U lorakus_admin -d lorakus -c "select task_name, status, count(*), max(scheduled_at) from lorakus.procrastinate_jobs where task_name in ('signals.dispatch', 'signals.free_time', 'telegram.poll') group by 1, 2 order by 1, 2" </dev/null
```

État du bot vu par Telegram (le jeton reste dans le conteneur ; seuls l'existence d'un webhook, le nombre de messages en attente et la dernière erreur s'affichent) :

```bash
dc exec -T worker python -c 'import json, os, urllib.request; t = os.environ["LORAKUS_TELEGRAM_BOT_TOKEN"]; r = json.load(urllib.request.urlopen(f"https://api.telegram.org/bot{t}/getWebhookInfo", timeout=10))["result"]; print("webhook:", bool(r.get("url")), "| en attente:", r.get("pending_update_count"), "| erreur:", r.get("last_error_message"))'
```

## Causes probables

| Constat | Cause |
| --- | --- |
| `signals.dispatch` absent ou en `failed` dans Procrastinate | Le job plante avant la fin (base injoignable : [api-down](api-down.md)) ou n'est plus enregistré (régression : [deploy-failed](deploy-failed.md)) |
| `signal_dispatch_crashed` répété pour le même signal | Bogue sur un cas précis (module retiré, sujet supprimé entre deux passages, donnée inattendue) |
| Une notification annoncée après « Plus tard » n'est pas partie, après un retour à la version d'avant | L'ancienne version ferme les rappels repoussés ; la carte revient dans Ma journée, sans notification |
| « C'est l'heure » en carte seulement, après un retour à la version d'avant | L'ancienne version applique ses règles communes : carte à l'heure, sans notification |
| Doublon refusé juste après un déploiement | Deux workers en même temps pendant la bascule ; un seul cas isolé est sans conséquence |
| Doublon refusé hors déploiement | Bail trop court pour un envoi lent (`LEASE`, 2 minutes) ou bogue de réservation : à corriger |
| `push_refused` ou `push_transport_failed` sur un appareil, les autres passent | Service de notification de cet appareil indisponible, ou abonnement abîmé : le retirer et le réactiver depuis la page Notifications |
| Tous les envois en échec | Sortie réseau du serveur coupée, clés VAPID changées (tous les abonnements sont alors refusés) |
| `telegram_notify_failed` ou `telegram_reply_failed` | Bot bloqué par l'utilisateur, discussion supprimée, ou Telegram indisponible |
| `telegram_poll_failed reason=conflict` (409), ou `webhook: True` | Un autre programme relève les messages du même bot, ou un webhook est actif |
| `telegram_poll_failed reason=unauthorized` (401) | Jeton révoqué dans BotFather |
| `telegram_poll_failed reason=unreadable` ou `rejected` | Réponse inattendue de Telegram (changement d'API) |
| Une réponse au bot (« je sors, je ferai en rentrant ») est rangée comme idée | Voulu si aucun rappel n'a été notifié dans les 12 dernières heures. Sinon, le modèle n'a pas pu répondre : `telegram_understand_skipped reason=kill_switch`, `budget`, `rate_limited` ou `no_provider`, ou `telegram_understand_invalid` (réponse illisible) ; au démarrage du worker, `telegram_understanding enabled=false` = aucune clé d'IA dans le worker. Rien n'est perdu : le message est dans la boîte à idées |
| « Rappelle-moi de… » reçoit « ce n'est pas un rappel, tu n'auras pas de notification » | Le modèle n'a pas pu répondre, ou n'a pas reconnu une demande de rappel : mêmes causes et mêmes lignes de journal que ci-dessus. Le message est dans la boîte à idées ; le chat de Lorakus reste possible |
| `telegram_cancel_crashed` | Erreur inattendue en annulant un rappel ; l'utilisateur a reçu « Je n'ai pas pu annuler », le rappel est toujours là |
| `telegram_understand_crashed` | Erreur inattendue en comprenant un message ; le message a été rangé comme idée. Ouvrir une PR avec un test qui reproduit le cas |

## Actions

1. **Dispatch en retard** : lire l'erreur du dernier job `signals.dispatch` dans les journaux. Base injoignable : [api-down](api-down.md). Worker bloqué : [worker](worker.md). Rien d'évident : `dc restart worker`, puis vérifier qu'un passage a lieu dans la minute (l'alerte retombe). Aucun rappel n'est perdu : les signaux en attente sont repris au passage suivant.
2. **Traitement en erreur** : relever l'identifiant du signal (`signal=` dans `signal_dispatch_crashed`) et la trace, ouvrir une PR de correction avec un test qui reproduit le cas. En attendant, le signal fautif peut être retiré sans rien envoyer (remplacer `<id>`, noter l'heure et la raison) :

   ```bash
   dc exec -T postgres psql -U lorakus_admin -d lorakus -c "update lorakus.core_signals set status = 'withdrawn', outcome = 'ops', next_check_at = null, locked_until = null where id = '<id>' and status = 'active'" </dev/null
   ```

   `UPDATE 1` attendu. Un signal retiré n'a plus d'échéance (`next_check_at`) : la contrainte `status` de la table refuse un retrait qui la garde (l'ancienne version de cette commande échouait ainsi, trouvé par `test_runbook_sql.py`).
3. **Doublon refusé** : vérifier l'heure (déploiement en cours ou non). Hors déploiement, ouvrir une PR ; ne rien changer à la contrainte d'unicité, c'est elle qui a empêché le second envoi.
4. **Envois en échec** : un seul appareil touché → le retirer depuis la page Notifications et le réactiver. Tous touchés → vérifier la sortie réseau (`dc exec -T worker python -c 'import urllib.request; print(urllib.request.urlopen("https://fcm.googleapis.com", timeout=10).status)'`, une réponse HTTP même en erreur suffit) et que `LORAKUS_VAPID_PRIVATE_KEY` n'a pas changé (`push_without_vapid_keys` dans les journaux : clé absente) dans `/opt/lorakus/.env`. Telegram seul touché → envoyer un message au bot pour vérifier qu'il n'est pas bloqué.
5. **Relève Telegram arrêtée** :
   - 409 ou webhook actif : arrêter l'autre programme qui relève ce bot. Pour supprimer un webhook (les messages en attente sont gardés) : la commande de vérification ci-dessus, avec `deleteWebhook` à la place de `getWebhookInfo`.
   - 401 : nouveau jeton dans BotFather, puis `DEPLOYMENT.md` (§10, « Jeton du bot Telegram »).
   - Autre : `dc restart worker`. Les messages non relevés restent 24 heures chez Telegram et sont traités à la reprise ; un message relu après un redémarrage donne au pire « Cette idée est déjà dans ta boîte ».

## Retour arrière

Après une version défectueuse : [deploy-failed](deploy-failed.md). Les migrations des signaux et de Telegram ont une descente, mais un retour arrière garde les rappels déjà envoyés (jamais renvoyés).
