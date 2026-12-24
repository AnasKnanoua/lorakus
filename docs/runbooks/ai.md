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
dc exec -T postgres psql -U lorakus_admin -d lorakus -c "select task, count(*) as appels, sum(input_tokens) as entree, sum(output_tokens) as sortie, round(sum(cost_usd), 4) as dollars, round(avg(cost_usd) * 1000, 3) as millidollars_par_appel, min(created_at)::date as depuis from lorakus.core_ai_usage group by task order by task" </dev/null
```

## Couper toute l'IA (incident)

Fuite suspectée de la clé, dépense qui s'emballe, comportement inquiétant du modèle :

```bash
sed -i 's/^LORAKUS_AI_KILL_SWITCH=.*//' /opt/lorakus/.env && echo 'LORAKUS_AI_KILL_SWITCH=true' >> /opt/lorakus/.env && dc up -d --force-recreate api worker
```

L'API et le worker redémarrent en quelques secondes (le worker a aussi la clé depuis la PR 61, pour comprendre les messages Telegram) ; tout message du chat reçoit le message de secours, tout message Telegram devient une idée, rien ne part chez le fournisseur. La même coupure arrête la transcription de la voix (PR 63) : le bouton micro disparaît et un message vocal Telegram reçoit une explication. Les rappels continuent : ils n'utilisent pas le modèle. Pour rétablir : remplacer `true` par `false`, puis la même commande `dc up`. Si la clé a fuité : la révoquer dans la console Anthropic, en créer une nouvelle, la remplacer dans `/opt/lorakus/.env` (ligne `LORAKUS_ANTHROPIC_API_KEY`), puis `dc up -d --force-recreate api worker`.

## Voix (dictée et messages vocaux, PR 63)

Transcription chez Groq (ADR 0045) ; ni l'audio ni le texte ne sont gardés, les journaux ne portent que la taille, le canal et l'issue.

```bash
# Dernières transcriptions et refus (aucun texte), API et worker.
dc logs --since 1h api worker </dev/null | grep -E '"event": "speech_(transcribed|refused|provider_failed)"' | tail -n 30
# Messages vocaux Telegram et leur issue (voice_captured, voice_off, voice_silence...).
dc logs --since 1h worker </dev/null | grep '"event": "telegram_poll_round"' | grep -o '"voice_[a-z_]*": [0-9]*' | sort | uniq -c
```

- `speech_provider_failed` avec `kind` :
  - `rate_limited` : limite de l'offre gratuite atteinte (20 par minute, 2 000 et 8 h d'audio par jour, tous utilisateurs). Rien à faire : la dictée répond « réessaie », et la limite se rouvre seule.
  - `misconfigured` : clé refusée. Si elle a fuité : la révoquer dans la console Groq (*API Keys*), en créer une nouvelle, la remplacer dans `/opt/lorakus/.env` (ligne `LORAKUS_GROQ_API_KEY`), puis `dc up -d --force-recreate api worker`.
  - `unavailable` : panne ou délai (30 s) chez Groq ; la personne peut toujours écrire.
- Couper seulement la voix, sans couper le chat : vider la ligne `LORAKUS_GROQ_API_KEY=` de `/opt/lorakus/.env`, puis `dc up -d --force-recreate api worker`.

## LorakusAiProviderFailing

- **Symptôme** : au moins 3 appels en échec et aucun réussi en 15 minutes ; le chat répond par le message de secours.
- **Vérifier** : la page d'état d'Anthropic ; les journaux `ai_provider_failed`, dont le champ `kind` donne la cause.
- **Selon `kind`** :
  - `unavailable` ou `rate_limited` : panne ou surcharge chez le fournisseur. Rien à faire ; le disjoncteur réessaie seul toutes les 2 minutes, et l'alerte se résout au premier appel réussi.
  - `misconfigured` : clé refusée (révoquée, crédit épuisé). Vérifier le crédit dans la console Anthropic, puis remplacer la clé (section précédente).
  - `rejected` : requête refusée (modèle retiré, format). Vérifier que le modèle de `routing.toml` existe toujours ; corriger par une PR.

## LorakusAiUsageNotRecorded

- **Symptôme** : un appel réussi n'a pas pu être écrit dans `core_ai_usage` ; le plafond mensuel le sous-estime.
- **Vérifier** : journaux `ai_usage_record_failed` (type d'erreur) ; santé de PostgreSQL (`dc ps`, [runbook de l'API](api-down.md)).
- **Action** : corriger la cause côté base. Les appels non enregistrés restent visibles dans la métrique `lorakus_ai_cost_usd_total` et dans la console Anthropic. Le crédit prépayé sans rechargement reste la limite absolue.

## LorakusAiSpendHigh

- **Symptôme** : plus de 0,50 $ en 24 heures, environ dix fois l'usage attendu.
- **Vérifier** : la requête « Dépense du mois par jour » ci-dessus ; le nombre d'appels par heure dans les journaux `ai_call`.
- **Causes probables** : une boucle (même requête répétée), un script ou un client qui renvoie des messages, ou un usage réellement intense.
- **Action** : en cas de doute, couper l'IA (section ci-dessus), puis chercher la cause. Le plafond par utilisateur (3 $ par mois) arrête de toute façon les appels quand il est atteint.

## LorakusAiBudgetReached

- **Symptôme** : un utilisateur a atteint son plafond mensuel ; ses messages reçoivent le message de secours jusqu'au 1er du mois (UTC).
- **Action** : rien d'urgent. Si c'est inattendu, voir `LorakusAiSpendHigh`. Pour relever le plafond (décision D-D à réviser), modifier `LORAKUS_AI_MONTHLY_BUDGET_USD` dans `/opt/lorakus/.env`, puis `dc up -d --force-recreate api worker`.

## LorakusAssistantInternalError

- **Symptôme** : une réponse s'est terminée par le message d'erreur interne : c'est un bogue, pas une panne du fournisseur.
- **Vérifier** : `dc logs --since 1h api </dev/null | grep -A 30 assistant_reply_failed` (trace de l'exception).
- **Action** : ouvrir une issue avec la trace (sans contenu de conversation), corriger par une PR. Si l'erreur se répète à chaque message, `make rollback` depuis le Dell.

## LorakusAssistantEmptyReplies

- **Symptôme** : plus de deux réponses dans l'heure se sont terminées sans texte ni carte. L'utilisateur a vu « Je n'ai rien su répondre à ce message » (`empty`) ou « Mon modèle de langage a refusé de répondre » (`model_refused`, raison de fin `refusal`). Ce n'est pas une exception : rien dans `assistant_reply_failed`.
- **Vérifier** : dans Grafana, `{service_name="lorakus-api"} |= "assistant_reply_empty"` donne la raison de fin (`stop_reason`), le nombre d'appels au modèle et les jetons produits ; le panneau « Pourquoi ? » du message donne la trace (outils proposés, souvenirs fournis, version du prompt).
- **Action** : `end_turn` répété, le prompt ou une description d'outil pousse le modèle à se taire (souvent après un résultat d'outil) : reproduire avec le banc (`model-eval.yml`), corriger le prompt et changer sa version. `refusal`, regarder ce qui a été envoyé (souvenirs, contenu d'outil) : un contenu piégé peut provoquer un refus. `max_tokens`, la limite de sortie est trop basse pour la tâche.
