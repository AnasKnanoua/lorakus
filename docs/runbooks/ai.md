# Moteur IA et assistant

Le chat passe par le `ModelRouter` (`backend/lorakus/ai/router.py`). Quand l'IA ne peut pas répondre, l'assistant envoie un **message de secours** fixe : l'utilisateur n'est jamais laissé sans réponse et son message est toujours enregistré. Ces alertes ne sont donc jamais critiques ; elles disent que les réponses se dégradent ou que l'argent part plus vite que prévu.

Session et raccourci `dc` : voir [README](README.md#session).

## Commandes utiles

```bash
# Derniers appels IA et refus, sans aucun contenu de conversation.
dc logs --since 1h api </dev/null | grep -E '"event": "ai_(call|refused|provider_failed|usage_record_failed)"' | tail -n 30

# Dépense du mois par jour, tous utilisateurs confondus.
dc exec -T postgres psql -U lorakus_admin -d lorakus -c "select date_trunc('day', created_at) as jour, count(*) as appels, sum(cost_usd) as dollars from lorakus.core_ai_usage where created_at >= date_trunc('month', now()) group by 1 order by 1" </dev/null

# Consommation totale par tâche depuis le début, avec le coût moyen d'un appel.
dc exec -T postgres psql -U lorakus_admin -d lorakus -c "select task, count(*) as appels, sum(input_tokens) as entree, sum(cache_write_tokens) as ecrits_en_cache, sum(cache_read_tokens) as relus_du_cache, sum(output_tokens) as sortie, round(sum(cost_usd), 4) as dollars, round(avg(cost_usd) * 1000, 3) as millidollars_par_appel, min(created_at)::date as depuis from lorakus.core_ai_usage group by task order by task" </dev/null
```

`entree` ne compte que les jetons ni écrits ni relus en cache : avec le cache du chat, l'entrée totale est la somme des trois colonnes.

## Le cache du chat sert-il ? (ADR 0046)

Le fournisseur garde en mémoire, au moins cinq minutes après le dernier appel, une forme calculée de toute la requête du chat : définitions d'outils, consigne avec les souvenirs, historique, résultats d'outils. Rien ne permet de la vider à la main. Rien de plus qu'avant ne lui est envoyé.

Un message **isolé** (plus de cinq minutes après le précédent) auquel le modèle répond en un seul appel coûte un peu plus cher qu'avant ; tous les autres coûtent moins.

```bash
# Messages des 30 derniers jours : isolés ou rapprochés, combien n'ont fait qu'un appel, combien ont relu les outils d'un message précédent.
dc exec -T postgres psql -U lorakus_admin -d lorakus -c "with appels as (select user_id, cache_read_tokens as relus, created_at as fin, created_at - duration_ms * interval '1 millisecond' as debut from lorakus.core_ai_usage where task = 'chat' and created_at >= now() - interval '30 days'), ecarts as (select user_id, relus, fin, debut - lag(fin) over (partition by user_id order by fin) as ecart from appels), rangs as (select user_id, relus, ecart, count(*) filter (where ecart is null or ecart > interval '2 seconds') over (partition by user_id order by fin) as message from ecarts), messages as (select count(*) as appels, bool_or(ecart is null or ecart > interval '5 minutes') as isole, bool_or((ecart is null or ecart > interval '2 seconds') and relus > 0) as relu_au_debut from rangs group by user_id, message) select case when isole then 'isole' else 'rapproche' end as message, count(*) as combien, count(*) filter (where appels = 1) as un_seul_appel, round(avg(appels), 1) as appels_en_moyenne, count(*) filter (where relu_au_debut) as outils_relus from messages group by isole order by isole" </dev/null
```

- Le cache perd de l'argent si les messages isolés à un seul appel dépassent environ les trois quarts du total (estimation du 2027-01-01).
- Un appel qui commence moins de 2 secondes après la fin du précédent est compté dans le même message. Un outil plus lent coupe donc un message en deux : le résultat penche vers « le cache perd ».
- `outils_relus` doit approcher `combien` sur la ligne `rapproche`. À 0 alors que des messages se suivent depuis le déploiement : chercher ce qui change dans les définitions d'outils d'un message à l'autre. `relus_du_cache` ne suffit pas : le deuxième appel d'un message relit toujours le premier.

## Comparer les modèles du chat (ADR 0046)

La production ne change pas. Chaque passage coûte (estimation du 2027-01-01, cache compris) : environ 0,10 $ avec Haiku 5.5, 2 $ avec Sonnet 5.6, 4 $ avec Opus 5.6. Vérifier d'abord, dans la Console Anthropic (*Billing*), que les crédits de l'abonnement sont reliés : sinon, ce sont les crédits achetés qui paient.

Depuis le Dell, **un passage à la fois** (GitHub ne garde qu'une exécution en attente) :

```bash
gh workflow run model-eval.yml --ref main -f model=claude-sonnet-5-6
```

- Modèles admis : `claude-haiku-5-5` (par défaut), `claude-sonnet-5-6`, `claude-opus-5-6`.
- Lire le job `reply-behaviour` : le journal donne chaque objectif (atteint ou non), le coût, les réponses ratées et dix réponses à comparer. Le résumé de l'exécution donne en plus le rapport complet.
- Le coût par mois est donné deux fois : messages isolés (c'est lui qui se compare aux 32 $) et messages qui se suivent. Les deux doivent différer : s'ils sont égaux, aucun message n'a relu les outils du précédent, et le cache est à corriger.
- Le job échoue si la sécurité, la qualité ou un cas joué cinq fois manque son objectif. Vitesse et coût sont seulement écrits : les lire aussi avant de choisir.
- « fournisseur en erreur » trois fois : le passage s'arrête. Un passage où un message manque est nul : le refaire. `rejected` ou `unavailable` dès le premier cas : vérifier les crédits.

## Crédits de l'abonnement et plafond

| | Suit | Repart |
|---|---|---|
| Crédits de l'abonnement Max (100 $) | le cycle de facturation de l'abonnement | à chaque cycle ; le reste est perdu |
| Plafond de l'application (`LORAKUS_AI_MONTHLY_BUDGET_USD`) | le mois civil (UTC) | le 1er du mois |

- Les crédits de l'abonnement sont dépensés d'abord, puis les crédits achetés, sans prévenir. Quand il ne reste rien, l'API refuse les appels : message de secours dans le chat, idée sur Telegram ; les rappels continuent.
- Le plafond ne compte pas les bancs (`model-eval.yml`), payés par les mêmes crédits.
- Solde et date de fin : Console Anthropic, *Billing*, « Promotional credits ».

## Couper toute l'IA (incident)

Fuite suspectée de la clé, dépense qui s'emballe, comportement inquiétant du modèle :

```bash
sed -i 's/^LORAKUS_AI_KILL_SWITCH=.*//' /opt/lorakus/.env && echo 'LORAKUS_AI_KILL_SWITCH=true' >> /opt/lorakus/.env && dc up -d --force-recreate api worker
```

L'API et le worker redémarrent en quelques secondes (le worker a aussi la clé depuis la PR 61, pour comprendre les messages Telegram) ; tout message du chat reçoit le message de secours, tout message Telegram devient une idée, rien ne part chez le fournisseur. La même coupure arrête la transcription de la voix (PR 63) : le bouton micro disparaît et un message vocal Telegram reçoit une explication. Les rappels continuent : ils n'utilisent pas le modèle. Pour rétablir : remplacer `true` par `false`, puis la même commande `dc up`. Si la clé a fuité : la révoquer dans la console Anthropic, en créer une nouvelle, la remplacer dans `/opt/lorakus/.env` (ligne `LORAKUS_ANTHROPIC_API_KEY`), puis `dc up -d --force-recreate api worker`.

## Voix (dictée et messages vocaux, PR 63 et 63b)

Transcription chez Groq par défaut, ou chez Mistral (Voxtral) si le serveur est réglé ainsi (ADR 0045). Un seul moteur à la fois : en panne, rien ne part chez l'autre. Ni l'audio ni le texte ne sont gardés, les journaux ne portent que la taille, le canal et l'issue.

```bash
# Moteur choisi au dernier démarrage (provider), ou clé manquante, API et worker.
dc logs api worker </dev/null | grep -E '"event": "speech_provider_(selected|key_missing)"' | tail -n 4
# Dernières transcriptions et refus (aucun texte), API et worker.
dc logs --since 1h api worker </dev/null | grep -E '"event": "speech_(transcribed|refused|provider_failed)"' | tail -n 30
# Messages vocaux Telegram et leur issue (voice_captured, voice_off, voice_silence...).
dc logs --since 1h worker </dev/null | grep '"event": "telegram_poll_round"' | grep -o '"voice_[a-z_]*": [0-9]*' | sort | uniq -c
```

- `speech_provider_key_missing` : le moteur choisi (champ `provider`) n'a pas de clé. La voix est indisponible, le chat et les rappels marchent. Saisir la clé avec `/opt/lorakus/app/infra/deploy/init-env.sh`, puis `dc up -d --force-recreate api worker` ; ou changer de moteur (ci-dessous).
- `speech_provider_failed` donne le moteur (`provider`) et la cause (`kind`) :
  - `rate_limited` (429) : limite du fournisseur atteinte. Rien à faire : la dictée répond « réessaie ». Offre gratuite de Groq : 10 requêtes par minute, 100 par jour, 1 800 s d'audio par heure et 7 200 s (2 h) par jour (https://console.groq.com/docs/rate-limits, onglet « Free Plan Limits »). Mistral : *Admin Panel → API → Rate limits*.
  - `misconfigured` (401 ou 403) : clé refusée. La remplacer (rotation ci-dessous).
  - `exhausted` (402) : plus de crédits. C'est la réponse de Mistral à un compte sans crédits prépayés. Réessayer ne sert à rien : ajouter des crédits, ou revenir à Groq.
  - `rejected` (400, 413, 415 ou 422) : enregistrement ou requête refusés. Si cela se répète, chercher l'erreur dans l'adaptateur et corriger par une PR.
  - `unavailable` : panne, réseau ou délai (30 s) chez le fournisseur ; la personne peut toujours écrire.
- `speech_refused` avec `reason` à `unsupported` : format non lu par le moteur choisi, refusé avant l'envoi. Avec Mistral, c'est le cas du MP4 (anciens Safari) ; Groq le lit.
- **Changer de moteur** : chercher d'abord l'erreur de notre côté (clé, crédits, réglage). Puis, avec `groq` ou `mistral` (sa clé doit être dans `/opt/lorakus/.env`) :

  ```bash
  sed -i 's/^LORAKUS_SPEECH_PROVIDER=.*//' /opt/lorakus/.env && echo 'LORAKUS_SPEECH_PROVIDER=groq' >> /opt/lorakus/.env && dc up -d --force-recreate api worker
  ```

  Ligne vide ou absente : Groq. Majuscules et espaces sont tolérées ; toute autre valeur empêche l'API et le worker de démarrer.
- **Rotation d'une clé, ou fuite** : la révoquer dans la console du fournisseur (Groq : *API Keys*), en créer une nouvelle, vider la ligne `LORAKUS_GROQ_API_KEY=` ou `LORAKUS_MISTRAL_API_KEY=` de `/opt/lorakus/.env`, relancer `/opt/lorakus/app/infra/deploy/init-env.sh` (saisie masquée ; il ne demande que ce qui manque), puis `dc up -d --force-recreate api worker`.
- **Couper seulement la voix**, sans couper le chat : vider la clé du moteur choisi dans `/opt/lorakus/.env` (`LORAKUS_GROQ_API_KEY=` ou `LORAKUS_MISTRAL_API_KEY=` ; dans le doute, les deux), puis `dc up -d --force-recreate api worker`. `speech_provider_key_missing` apparaît alors au journal : c'est normal.

## LorakusAiProviderFailing

- **Symptôme** : au moins 3 appels en échec et aucun réussi en 15 minutes ; le chat répond par le message de secours.
- **Vérifier** : la page d'état d'Anthropic ; les journaux `ai_provider_failed`, dont le champ `kind` donne la cause.
- **Selon `kind`** :
  - `unavailable` ou `rate_limited` : panne ou surcharge chez le fournisseur. Rien à faire ; le disjoncteur réessaie seul toutes les 2 minutes, et l'alerte se résout au premier appel réussi.
  - `misconfigured` : clé refusée (révoquée ou expirée). Remplacer la clé (« Couper toute l'IA »).
  - **Crédits épuisés** : pas de cause à part. D'après le code de l'adaptateur, l'erreur 400 donne `rejected` et l'erreur 402 `unavailable` ; la documentation d'Anthropic ne dit pas laquelle arrive. Si l'un des deux dure, regarder d'abord le solde dans la Console (*Billing*).
  - `rejected` : requête refusée (modèle retiré, format, crédits épuisés). Vérifier que le modèle de `routing.toml` existe toujours ; corriger par une PR.

## LorakusAiUsageNotRecorded

- **Symptôme** : un appel réussi n'a pas pu être écrit dans `core_ai_usage` ; le plafond mensuel le sous-estime.
- **Vérifier** : journaux `ai_usage_record_failed` (type d'erreur) ; santé de PostgreSQL (`dc ps`, [runbook de l'API](api-down.md)).
- **Action** : corriger la cause côté base. Les appels non enregistrés restent visibles dans la métrique `lorakus_ai_cost_usd_total` et dans la console Anthropic. Les crédits (abonnement, puis achetés, sans rechargement automatique) restent la limite absolue.

## LorakusAiSpendHigh

- **Symptôme** : plus de 0,50 $ en 24 heures, environ dix fois l'usage attendu.
- **Vérifier** : la requête « Dépense du mois par jour » ci-dessus ; le nombre d'appels par heure dans les journaux `ai_call`.
- **Causes probables** : une boucle (même requête répétée), un script ou un client qui renvoie des messages, ou un usage réellement intense.
- **Action** : en cas de doute, couper l'IA (section ci-dessus), puis chercher la cause. Le plafond par utilisateur (3 $ par mois) arrête de toute façon les appels quand il est atteint.

## LorakusAiBudgetReached

- **Symptôme** : un utilisateur a atteint son plafond mensuel ; ses messages reçoivent le message de secours jusqu'au 1er du mois (UTC).
- **Action** : rien d'urgent. Si c'est inattendu, voir `LorakusAiSpendHigh`. Pour relever le plafond (D-D et D-AM ; valeur proposée avec un meilleur modèle : 40, ADR 0046), modifier `LORAKUS_AI_MONTHLY_BUDGET_USD` dans `/opt/lorakus/.env`, puis `dc up -d --force-recreate api worker`.

## LorakusAssistantInternalError

- **Symptôme** : une réponse s'est terminée par le message d'erreur interne : c'est un bogue, pas une panne du fournisseur.
- **Vérifier** : `dc logs --since 1h api </dev/null | grep -A 30 assistant_reply_failed` (trace de l'exception).
- **Action** : ouvrir une issue avec la trace (sans contenu de conversation), corriger par une PR. Si l'erreur se répète à chaque message, `make rollback` depuis le Dell.

## LorakusAssistantEmptyReplies

- **Symptôme** : plus de deux réponses dans l'heure se sont terminées sans texte ni carte. L'utilisateur a vu « Je n'ai rien su répondre à ce message » (`empty`), « Ma réponse a été coupée avant le premier mot » (`cut`, raison de fin `max_tokens`) ou « Mon modèle de langage a refusé de répondre » (`model_refused`, raison de fin `refusal`). Ce n'est pas une exception : rien dans `assistant_reply_failed`.
- **Vérifier** : dans Grafana, `{service_name="lorakus-api"} |= "assistant_reply_empty"` donne la raison de fin (`stop_reason`), le nombre d'appels au modèle et les jetons produits ; le panneau « Pourquoi ? » du message donne la trace (outils proposés, souvenirs fournis, version du prompt).
- **Action** : `end_turn` répété, le prompt ou une description d'outil pousse le modèle à se taire (souvent après un résultat d'outil) : reproduire avec le banc (`model-eval.yml`), corriger le prompt et changer sa version. `refusal`, regarder ce qui a été envoyé (souvenirs, contenu d'outil) : un contenu piégé peut provoquer un refus. `max_tokens`, la limite de sortie est trop basse pour la tâche.
