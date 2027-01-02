# Déploiement en échec

Aucune alerte : le workflow `Deploy` est rouge, ou `deploy.sh` affiche `ECHEC`.

Préparer la session : [README](README.md#session).

## Symptôme

`gh workflow run deploy.yml` se termine en erreur. Repères mesurés le 2026-11-10 : déploiement complet en 26 secondes, retour arrière en 10 secondes.

## Vérifications

Depuis le Dell :

```bash
gh run list --workflow deploy.yml --limit 3 && gh run view --log-failed "$(gh run list --workflow deploy.yml --limit 1 --json databaseId --jq '.[0].databaseId')" | tail -40
```

Puis l'état réel du serveur, qui seul fait foi :

```bash
gh workflow run deploy.yml -f action=status
```

ou, sur le serveur : `/opt/lorakus/app/infra/deploy/deploy.sh status && dc ps -a && curl -fsS http://127.0.0.1:8001/api/health/ready`.

## Causes probables

Le message d'erreur dit à quelle étape le déploiement s'est arrêté, et donc ce qui a été modifié.

| Message | Cause | État de la production |
| --- | --- | --- |
| `Image introuvable pour le commit …` ou `not found` dans le job `staging` | Le workflow `Publish` a échoué ou n'était pas terminé. `make deploy` l'attend désormais (`infra/deploy/wait-publish.sh`) ; le cas ne se produit plus qu'avec `gh workflow run` lancé à la main | Inchangé |
| `denied` dans `Publish`, à la première publication d'une nouvelle image | Les jobs amd64 et arm64 créent le paquet GHCR en même temps ([pièges](pitfalls.md)) | Inchangé |
| `Host key verification failed` | L'empreinte SSH du serveur a changé, ou la variable `DEPLOY_KNOWN_HOSTS` est fausse | Inchangé |
| `Permission denied (publickey)` | Secret `DEPLOY_SSH_KEY` ou ligne `authorized_keys` de `deploy` modifiés | Inchangé |
| `un autre deploiement est deja en cours` | Verrou tenu par un déploiement ou une sauvegarde | Inchangé |
| `le commit … n'appartient pas a la branche main` | Déploiement lancé hors de `main` | Inchangé |
| `telechargement des images impossible` | GHCR injoignable, ou paquet redevenu privé | Inchangé |
| `ATTENTION : Mon Claude n'a pas ete mis a jour`, ou l'avertissement `Image de Mon Claude introuvable` | La passerelle seule est en cause ([my-claude](my-claude.md)) | **Nouvelle version en service** : ce n'est pas un échec |
| `sauvegarde impossible : deploiement annule` | Sauvegarde avant migration en échec : [backup-failed](backup-failed.md). Elle se fait sur la base encore en service, avant tout changement | Inchangé |
| `la base de la version en service n'est pas en bon etat` | PostgreSQL était déjà arrêté ou en panne avant le déploiement ; son état et ses erreurs fatales sont affichés au-dessus | **Déjà en panne**, nouvelle version non démarrée |
| `est reste sur la nouvelle configuration` | La copie du dépôt n'a pas pu revenir sur la version en service (disque plein, par exemple) | Dit par le début du message. Ne lancer **aucune** commande `dc` ni sauvegarde avant l'action 5 |
| `la version precedente est de nouveau en service` | Migration, démarrage ou test de santé en échec ; retour automatique réussi | Version d'avant, mais une migration a pu être appliquée |
| `retour automatique incomplet` | L'API de la version d'avant répond, mais un autre service n'est pas sain (la liste est affichée au-dessus) | Version d'avant, un service à réparer |
| `le retour automatique a aussi echoue` | La version d'avant ne redémarre pas non plus | **En panne** |
| `STAGING EN ECHEC : …` (job `staging`) | La nouvelle version échoue sur le staging éphémère : le message dit quelle étape | Inchangé |
| Le workflow reste en attente | Approbation de l'environnement `production` non donnée | Inchangé |

## Actions

1. **Production inchangée** : corriger la cause, relancer `gh workflow run deploy.yml -f action=deploy`.
   - `Publish` en échec : `gh run list --workflow publish.yml --limit 3`, puis `gh run rerun <id> --failed`.
   - Empreinte SSH : ne **jamais** la mettre à jour sans l'avoir comparée sur le serveur (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`). Une empreinte qui change sans réinstallation du serveur est un incident de sécurité (`SECURITY.md`).
   - Staging en échec : lire le job `staging` (`gh run view --log-failed`). Il affiche l'état des services et la fin des journaux. Corriger par une PR. En cas d'urgence absolue seulement (correctif de sécurité, staging cassé par GitHub), `make deploy-skip-staging` : décision à consigner.
2. **Retour automatique réussi** : la production tourne sur l'ancienne version. Lire `dc logs --tail 100 api` et `dc logs --tail 100 migrate` pour comprendre, corriger par une PR. Si une migration a été appliquée, le schéma reste compatible avec l'ancienne version (expand/contract, ADR 0011) : ne pas l'annuler à la main.
3. **Retour automatique en échec** : traiter comme une panne, [api-down](api-down.md). Faire d'abord l'action 5 (sans effet si la copie est déjà au bon endroit). La version attendue est dans `/opt/lorakus/release.env` ; `dc up -d --wait` la relance. Si la base est en cause : [restore](restore.md).
4. **Sauvegarde avant migration impossible, déploiement urgent** (correctif de sécurité, B2 en panne) : décision consciente, à consigner. Sur le serveur, `LORAKUS_DEPLOY_SKIP_BACKUP=1` permet de s'en passer ; le workflow GitHub ne transmet pas cette variable, volontairement. Même moyen si la base en service ne démarre plus et que la nouvelle version la répare. Attention : le volume contient alors tout ce qui a été écrit depuis la dernière sauvegarde. Base arrêtée, en faire d'abord une copie à froid ; elle n'est pas chiffrée, donc la supprimer une fois la base réparée :

   ```bash
   dc stop postgres && (umask 077 && docker run --rm --network none --entrypoint tar -v lorakus_postgres-data:/data:ro "$(docker inspect -f '{{.Config.Image}}' lorakus-postgres-1)" -C /data -cf - . > /opt/lorakus/postgres-a-froid.tar) && ls -lh /opt/lorakus/postgres-a-froid.tar
   ```

5. **Copie du dépôt restée sur la nouvelle configuration** : sur le serveur, la remettre sur la version en service, sinon la prochaine commande peut changer l'image de PostgreSQL.

   ```bash
   git -C /opt/lorakus/app checkout --force --detach "$(sed -n 's/^LORAKUS_RELEASE_COMMIT=//p' /opt/lorakus/release.env)"
   ```

## Retour arrière

`gh workflow run deploy.yml -f action=rollback` remet la version précédente (configuration et images), sans rejouer de migration. À n'utiliser qu'après un déploiement **réussi** qui se révèle défectueux : après un échec, la production est déjà sur l'ancienne version.

Vers une version d'avant les devoirs sans date (D-AP) : la page Cours peut répondre une erreur ; rien n'est perdu. Marche à suivre : `docs/modules/academic.md`, « Migration `academic_0003` ».

## Après l'incident

Checklist de `DEPLOYMENT.md` §10.
