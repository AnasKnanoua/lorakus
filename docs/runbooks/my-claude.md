# « Mon Claude » : installer, remplacer, retirer, diagnostiquer

Le chat réfléchit avec l'abonnement Claude d'Anas, par une passerelle à part ([ADR 0047](../adr/0047-my-claude-subscription.md)). **Quand elle est en panne, la clé API répond à la place** : rien n'est urgent, et aucune alerte d'ici n'est critique. Une limite d'abonnement atteinte est normale et n'alerte pas.

Tout passe par une seule commande sur le serveur, `/opt/lorakus/app/infra/deploy/my-claude.sh`. Elle se lance aussi directement depuis le Dell, comme ci-dessous : c'est le plus court. Chaque bloc est à coller **dans un terminal du Dell**.

## Installer (une fois)

Dans l'ordre. Ne pas passer à l'étape suivante si une étape échoue : Lorakus continue avec la clé API.

1. **Navigateur, compte Claude** — https://claude.ai/settings/data-privacy-controls : éteindre « Help improve our AI models ». Sinon les conversations peuvent servir à l'entraînement et sont gardées 5 ans au lieu de 30 jours.
2. **Navigateur, compte Claude** — https://claude.ai/settings/usage : vérifier que l'usage supplémentaire payant (« Usage credits ») est **éteint**. C'est la vraie barrière contre une dépense.
3. **Lorakus** — Réglages, « Qui répond » : toucher **Clé API**, même si la coche y est déjà. Sans ce geste, la commande suivante refuse : les vrais messages partiraient vers Claude avant la mesure.
4. **Terminal du Dell** — créer et installer le jeton :

   ```bash
   ssh -t lorakus-prod sudo -iu deploy /opt/lorakus/app/infra/deploy/my-claude.sh connect
   ```

   Le premier passage télécharge environ 400 Mo (estimation). Ensuite : ouvrir l'adresse affichée, accepter, recopier le code dans le terminal, puis copier le jeton affiché et le coller quand c'est demandé (rien ne s'affiche), et appuyer deux fois sur Entrée. Fin attendue : `CONNECTE`.
5. **Terminal du Dell** — la mesure, avec des messages inventés, pendant que la clé répond encore :

   ```bash
   ssh -t lorakus-prod sudo -iu deploy /opt/lorakus/app/infra/deploy/my-claude.sh measure
   ```

   232 messages : le banc, puis chaque cas piégé cinq fois. **Estimations**, d'après la mesure du 2027-01-01 : un quart d'heure, et 2 points au plus de la fenêtre de 5 heures avec Max (une dizaine avec Pro). À lancer quand Claude ne sert à rien d'autre. Copier tout le résultat dans la conversation : il ne contient ni jeton ni donnée personnelle.
6. **Lorakus** — seulement si la mesure est acceptée : Réglages, « Qui répond », **Mon Claude**.

Pourquoi le jeton se crée sur le serveur : rien à installer sur le Dell, et le jeton ne traverse aucune autre machine ni aucun fichier. Il faut quand même le copier une fois depuis l'écran, car Claude Code ne sait que l'afficher. La commande efface ensuite l'écran.

## Remplacer le jeton

Même commande que l'étape 4 (`connect`), sans repasser par « Clé API » ni par la mesure. L'ancien jeton reste en service jusqu'à ce que Claude ait accepté le nouveau. À faire : à l'alerte d'expiration, à l'alerte « jeton refusé », et **après un changement d'abonnement** (Max vers Pro).

## Retirer

```bash
ssh -t lorakus-prod sudo -iu deploy /opt/lorakus/app/infra/deploy/my-claude.sh remove
```

Efface le jeton, la passerelle et Claude Code du serveur. L'API redémarre (quelques secondes), les réglages disent « pas encore installé », la clé API répond. La documentation d'Anthropic ne dit pas comment révoquer ce jeton : en cas de **fuite supposée**, chercher dans les réglages du compte Claude la liste des connexions ou des autorisations de Claude Code et tout y révoquer ; à défaut, écrire au support d'Anthropic.

Pour seulement cesser de l'utiliser un moment, sans rien retirer : Réglages, « Qui répond », « Clé API ».

## Diagnostiquer

```bash
ssh -t lorakus-prod sudo -iu deploy /opt/lorakus/app/infra/deploy/my-claude.sh status
```

| Ce qui est affiché | Ce que ça veut dire |
| --- | --- |
| `pas installe (aucun jeton)` | État normal avant l'étape 4, ou après `remove` |
| `"token_refused": true` | Claude refuse ce jeton : le remplacer |
| `"failures": N` | N messages de suite sans réponse depuis moins d'une heure |
| `La passerelle ne repond pas.` | Voir l'état des conteneurs juste au-dessus, puis les journaux |
| `Choix dans Lorakus : api_key` | « Clé API » est choisie : rien ne part vers Claude, même si tout va bien |

Journaux, sans contenu de conversation ni jeton (session sur le serveur, voir [README](README.md#session)) :

```bash
docker logs --tail 50 lorakus-claude-claude-1
```

```bash
docker logs --tail 50 lorakus-claude-claude-proxy-1
```

- `turn_failed` donne la raison (`kind`) : `rate_limited` (limite, normal), `misconfigured` (jeton), `unavailable` (Claude ou le réseau), `locked` (Claude Code annonce autre chose que prévu : ne pas forcer, c'est un verrou ; ouvrir une correction).
- `refuse` dans le second journal : Claude Code a voulu joindre une autre adresse qu'Anthropic. Le noter.

Relancer la passerelle, sans toucher à l'API :

```bash
/opt/lorakus/app/infra/deploy/my-claude.sh refresh
```

### Messages de la commande

| Message | Quoi faire |
| --- | --- |
| `n'a pas l'image de la passerelle` | La version en service a été déployée sans elle. Vérifier que le paquet GHCR `lorakus-claude` est **public**. Puis ouvrir la dernière exécution de `Publish` et lire ses jobs `claude` : ils peuvent échouer alors que l'exécution est verte, pour ne pas bloquer l'API. En échec : relancer **cette** exécution (`gh run rerun <id>`), pas une nouvelle. Enfin `make deploy` |
| `Docker … est trop vieux` | Docker 28 ou plus est obligatoire : avant, la passerelle pourrait joindre le serveur lui-même. Mettre Docker à jour, hors d'un déploiement |
| `choisis d'abord « Cle API »` | Étape 3 |
| `l'acces a Internet … ne demarre pas` | Un des deux mandataires n'écoute pas. Le jeton n'est pas en cause et rien n'a changé. Relancer ; si cela recommence, copier le message dans la conversation |
| `Claude refuse ce jeton` | Souvent un jeton copié en partie. Relancer |
| `pas d'abonnement utilisable` | Connexion faite avec un autre compte Claude, abonnement arrêté, ou usage payant allumé (étape 2) |
| `un deploiement ou une sauvegarde est en cours` | Attendre quelques minutes |
| `ATTENTION : Mon Claude n'a pas ete mis a jour` (déploiement) | Le déploiement est réussi. La cause est juste au-dessus ; lancer `refresh` ensuite |

## LorakusMyClaudeTokenRefused

- **Symptôme** : Claude refuse le jeton. La clé API répond.
- **Causes** : jeton expiré ou révoqué, abonnement arrêté ou changé.
- **Action** : vérifier l'abonnement sur claude.ai, puis « Remplacer le jeton ». L'alerte s'arrête dès que le nouveau est en place.

## LorakusMyClaudeSilent

- **Symptôme** : depuis 10 minutes, la passerelle ne répond plus, ou au moins trois messages de suite sont restés sans réponse. La clé API répond.
- **Vérifier** : `status`, puis https://status.claude.com. Beaucoup de pannes viennent d'Anthropic et passent seules.
- **Action** : `refresh`. Si rien ne change, choisir « Clé API » dans Réglages, ce qui évite l'attente à chaque message, et garder les journaux pour la correction.

## LorakusMyClaudeTokenExpiring

- **Symptôme** : le jeton a été saisi il y a plus de 335 jours. Il dure un an.
- **Action** : « Remplacer le jeton ». L'alerte s'arrête dès que le nouveau est en place.

## Retour arrière

- Un déploiement qui échoue revient en arrière sans toucher à la passerelle.
- `make rollback` remet aussi la passerelle de la version précédente. Vers une version antérieure à « Mon Claude », elle reste allumée, inutilisée ; l'API ne la connaît plus, et la commande n'existe plus sur le serveur. Pour la retirer, lancer `remove` **avant** ce retour arrière, ou redéployer d'abord.
- Une version d'avant le 2027-01-01 au soir remet l'effort `low`, qui n'a pas passé la sécurité : choisir « Clé API » avant ce retour arrière.
- Tout arrêter : `remove`. Rien n'est perdu : aucune conversation n'est gardée par la passerelle.
