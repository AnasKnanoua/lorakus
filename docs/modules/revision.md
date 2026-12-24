# Module Révisions (`revision`)

Un rappel par jour, à l'heure choisie, vers une page de révision **extérieure à Lorakus**. Lorakus rappelle et ouvre la page ; il ne contient pas les révisions, ne lit pas la page et ne connaît pas la progression.

## Ce que fait le module

- **Réglages** (page `/revisions`) : activé ou non, heure, jours de la semaine, lien. Le lien est un réglage en base, saisi par l'utilisateur dans l'application ; il n'est jamais dans le dépôt, un test ou la documentation (dépôt public).
- **Rappel** : chaque jour choisi, à l'heure choisie dans le fuseau du compte, le job `revision.remind` (chaque minute) émet le signal `revision.daily_session`. La politique du Core montre la carte dans Ma journée, puis envoie la notification dans le même passage (exception nommée, ADR 0044), sauf créneau d'agenda en cours, budget du jour ou plafond.
- **« Session faite »** : retire la carte du jour et empêche toute notification ce jour-là, même avant l'heure.
- **Ouvrir** : la carte a un bouton « Ouvrir » vers `/revisions` ; la page ouvre le lien dans un nouvel onglet, sans référent.

## Règles

| Cas | Règle |
| --- | --- |
| Un seul rappel par jour | `dedup_key` = le jour local. Changer l'heure, arrêter puis réactiver le même jour n'en donne pas un second |
| Émis à l'heure due, jamais à l'avance | « Session faite » et un changement de réglage comptent jusqu'au dernier moment |
| Heure déjà passée au moment du réglage | Rien ce jour-là : le prochain rappel est au prochain jour choisi (affiché sur la page) |
| Worker arrêté à l'heure due | Le rappel part à la reprise, le même jour seulement |
| Rappel arrêté, ou jour retiré | La carte du jour disparaît |
| Minuit | La carte et la notification en attente expirent : un rappel retenu jusqu'à minuit par l'agenda ou le budget est perdu, sa carte est restée visible |
| « Plus tard » | La carte revient trois heures après, sans notification ; pas au-delà de minuit |

## Données

`rev_settings` (classe `personal`, RLS forcée) : une ligne par utilisateur (activation, heure, jours, lien, instant du dernier changement de planning, dernier jour « fait »). Contraintes : lien en `https://`, lien obligatoire si le rappel est activé, 1 à 7 jours valides. Exportée par « Mes données », lien compris.

## Sécurité

- **Lien** : vérifié par `parse_public_url` du Core (https, domaine public, ni identifiant ni caractère interdit). Lorakus ne le visite jamais. Il n'est lu que par la page Révisions et l'export : jamais dans un signal, « Pourquoi ? », une notification, Telegram, le journal d'audit ou un appel à un modèle (testé). L'interface revérifie `https://` avant d'en faire un lien.
- **Aucun modèle de langage** : contrat import-linter sur `reminder.py` et `service.py`.
- « Session faite » et le job verrouillent la même ligne : ils ne se croisent jamais.

## Limite connue

« C'est fait » dit dans le chat ou sur Telegram ferme la carte du jour et aucune notification ne suit, mais la page Révisions n'affiche pas « Session faite » : le Core ne connaît pas le module, et aucun autre module n'aurait l'usage d'un tel port. Sans effet sur les rappels : il n'y en a qu'un par jour.

## Approche (programmation classique, ML ou LLM)

Des règles : une heure, des jours et un état. Rien à apprendre ni à formuler.
