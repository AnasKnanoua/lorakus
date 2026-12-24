# ADR-0045 — La voix : dictée dans l'application et messages vocaux Telegram

- **Statut** : Accepté (2026-12-14, choix du propriétaire : un fournisseur plutôt qu'un modèle sur le serveur ; PR 63, D-O ; amendé le 2026-12-24, PR 63b, D-S : Groq Whisper large-v3 par défaut, Voxtral livré mais inactif)
- **Date** : 2026-12-20
- **Revue prévue** : après la mesure sur la vraie voix du propriétaire (au-delà de 20 % de mots faux, reparler de crédits Mistral) ; au premier client (résidence des données dans l'UE) ; ou si l'offre gratuite de Groq change

## Contexte

Le propriétaire veut parler à Lorakus plutôt qu'écrire (demandé le 2026-11-20, rappelé le 2026-12-13) : dicter un message dans le chat, dicter une idée dans le bouton « Noter une idée » (PR 62), et envoyer des messages vocaux au bot Telegram (reportés de la PR 61). Les trois ont besoin du même moteur : transformer un enregistrement en texte.

Contraintes : serveur gratuit à 1 OCPU ARM et 6 Go, déjà chargé (API limitée à 832 Mo, 566 Mo mesurés en service le 2026-11-14 ; worker limité à 256 Mo) ; budget IA de 3 $ par mois et par utilisateur (D-D) ; la voix est une donnée personnelle ; ne jamais coupler l'application à une offre gratuite qui peut disparaître.

## Options comparées

| Option | Où part la voix | Mémoire sur le serveur | Coût | Qualité en français | Verdict |
|---|---|---|---|---|---|
| Dictée du navigateur (Web Speech API de Chrome) | Chez Google, sans contrat ni réglage de notre part | Aucune | Gratuit | Bonne | Écartée (déjà en novembre) : on ne maîtrise ni la conservation ni l'usage |
| Modèle dans le navigateur (Whisper en WebAssembly) | Nulle part | Aucune | Gratuit | Faible avec les petits modèles | Écartée : modèle de 40 à 150 Mo à télécharger sur le téléphone, lent |
| **Modèle sur le serveur** (whisper.cpp) | Nulle part | *base* : environ 388 Mo, *small* : environ 852 Mo (tableau du README de whisper.cpp, **non mesuré ici** : le téléchargement des modèles depuis Hugging Face est bloqué dans l'environnement de développement) | Gratuit | Faible avec *base* ; *small* ne tient pas | Écartée : ni le worker (256 Mo) ni l'API (marge d'environ 270 Mo) n'ont la place, il faudrait un conteneur de plus sur un serveur plein, et la latence sur 1 OCPU n'a pas été mesurée |
| **Groq, Whisper large-v3 turbo** | Chez Groq (États-Unis) | Aucune mesurable (voir Mesures) | **Gratuit** sans carte bancaire (20 requêtes par minute, 2 000 et 8 h d'audio par jour) ; 0,04 $ l'heure d'audio en payant | Le plus gros modèle Whisper | **Retenue** |
| Mistral Voxtral (API) | Chez Mistral (UE) | Aucune | Environ 0,003 $ la minute ; l'offre gratuite peut entraîner leurs modèles sur nos requêtes | Annoncée meilleure que Whisper | Réserve : le choix pour la vente (résidence dans l'UE), payant |
| Gemini (offre gratuite) | Chez Google | Aucune | Gratuit | Bonne | Écartée : sur l'offre gratuite, Google se sert des données pour ses produits, relecture humaine comprise |

## Décision

1. **Un port, un adaptateur.** `lorakus.ai.speech` définit `SpeechToText` (octets et type MIME vers texte) et le service `Transcriber` (bornes, rythme, coupure, mesures). L'adaptateur `lorakus.ai.providers.groq_speech` (modèle `whisper-large-v3-turbo`, langue `fr`, température 0) est choisi par les racines de composition (`build_speech`), comme les fournisseurs du chat. Sans clé : transcription simulée en développement et en test, aucune en staging et en production. Un autre fournisseur (Voxtral, un modèle local) ne demande qu'un adaptateur.
2. **Le texte suit le chemin d'un texte tapé.** Rien ne se décide à partir de la voix :
   - application : le texte revient dans le champ (chat ou « Noter une idée ») ; la personne le relit, le corrige et l'envoie elle-même ;
   - Telegram : le texte entendu passe par la même compréhension (PR 61) ou devient une idée, et la réponse commence par « J'ai entendu : « … » » pour qu'une erreur de transcription se voie. Une commande ou un code de liaison prononcé n'est que du texte.
3. **Rien n'est gardé.** L'audio n'est jamais écrit (ni disque, ni base) ; le texte n'est rendu qu'à l'appelant. Journaux et métriques : taille, canal, durée, issue. Côté Groq : rétention zéro activée par le propriétaire dans *Data Controls* ; leur contrat leur interdit d'entraîner un modèle sur nos requêtes.
4. **Classe de données.** La voix est `personal`, comme le texte du chat (ADR 0007) : elle peut aller à un fournisseur externe. Aucune donnée `sensitive` ne passe par ici.
5. **Bornes.**
   - Deux minutes par dictée ou message vocal (arrêt automatique dans le navigateur ; durée annoncée par Telegram refusée avant tout téléchargement) ; 3 Mio par enregistrement, vérifiés par l'API, et 4 Mo admis par Caddy sur cette seule route (1 Mo ailleurs).
   - Rythme par utilisateur compté en base (`speech.minute` : 10, `speech.day` : 150), à part de celui du modèle : dicter ne prive pas du chat. 150 dictées de deux minutes font 5 h, sous les 8 h par jour de l'offre gratuite.
   - `LORAKUS_AI_KILL_SWITCH` coupe aussi la transcription.
   - Silence : Whisper invente des phrases sur un silence (« Sous-titres réalisés par la communauté d'Amara.org »…) ; une liste fermée de ces phrases est traitée comme un silence (« Je n'ai rien entendu »).
6. **Coût.** Sans moyen de paiement enregistré (le propriétaire n'en donne pas), le compte Groq ne peut pas être facturé. Si l'offre gratuite disparaît, l'adaptateur échoue proprement (message lisible, rien de perdu) et on choisit entre l'offre payante (0,04 $ l'heure) et Voxtral ; les transcriptions ne sont donc pas comptées dans le plafond de 3 $.
7. **Navigateur.** `Permissions-Policy: microphone=(self)` (le navigateur demande toujours l'accord de la personne) ; MediaRecorder en Opus (Chrome, Firefox) ou en AAC (Safari) ; le micro est coupé dès la fin de l'enregistrement, ou en quittant la fenêtre (rien n'est envoyé alors). Le bouton n'apparaît que si le navigateur sait enregistrer et que `GET /api/v1/speech` dit la dictée disponible.

## Mesures (2026-12-20, environnement de développement x86 à 2 cœurs, hors conteneurs)

- **Worker** (mémoire résidente après démarrage, clés présentes) : 158,5 Mo sur `main`, 158,2 Mo avec la PR (deux passages chacun) ; aucun nouveau paquet chargé.
- **API** (sans le vrai modèle d'embeddings) : 190,9 Mo sur `main`, 191,2 Mo avec la PR ; 10 dictées de 3 Mo de suite : +2,3 Mo. L'adaptateur Groq alloue au plus 3,2 Mo pour un enregistrement de 3 Mio et ne garde rien.
- **Latence de Groq et qualité** : non mesurées ici (pas de clé dans l'environnement de développement) ; banc `tests/evals/test_speech_transcription.py` lancé par `model-eval.yml` (job `speech`) après la fusion, sur des clips en voix synthétique : objectifs fixés avant mesure, WER moyen de 20 % au plus et silence toujours refusé.

## Conséquences

- La voix du propriétaire part chez un sous-traitant américain : à ajouter à la liste des sous-traitants et des transferts avant toute vente (`docs/avant-premier-client.md`) ; Voxtral (UE) devient alors le choix naturel.
- Une clé de plus à garder (`LORAKUS_GROQ_API_KEY`, à l'API et au worker), et une clé d'évaluation distincte (`GROQ_EVAL_API_KEY`, environnement `model-eval`).
- Le mode vocal plein écran (Idées, P16) pourra réutiliser le port ; la synthèse vocale (réponses parlées) n'est pas couverte.

## Amendement du 2026-12-24 (PR 63b) : Whisper complet par défaut, Voxtral en option

**Pourquoi.** Groq turbo se trompe sur 25 % des mots de la vraie voix du propriétaire (6 phrases, 2026-12-21) et sur 22,6 % des mots des clips de synthèse (run 50691407068, 2026-12-20) ; l'objectif est 20 % au plus. Le propriétaire avait d'abord choisi Voxtral par défaut (D-P). Le même jour, un essai réel a montré que l'offre gratuite de Mistral n'inclut pas l'API : il a gardé Groq (D-S).

**Faits** (documentation officielle lue le 2026-12-24) :

| Sujet | Groq, `whisper-large-v3` | Mistral, `voxtral-mini-transcribe-3-0` |
|---|---|---|
| État du modèle | — | Public Preview depuis le 2026-10-20 ([modèle](https://docs.mistral.ai/models/voxtral-mini-transcribe-3-0)) |
| Prix | 0,111 $ l'heure en payant | 0,0035 $ la minute |
| Offre gratuite | Oui, celle que Lorakus utilise | **L'API n'en fait pas partie** (« no API usage », [limites](https://docs.mistral.ai/admin/billing-usage/usage-limits)) ; essai réel : 402, code 2314, `billing_no_api_budget_configured`. Il faut des crédits prépayés |
| Limites de débit | 10 requêtes par minute, 100 par jour, 1 800 s d'audio par heure, 7 200 s par jour : limites de l'offre gratuite ([page](https://console.groq.com/docs/rate-limits), onglet « Free Plan Limits ») | Non publiées ; visibles dans *Admin Panel → API → Rate limits* |
| Vocabulaire | `prompt`, 224 jetons au plus ([page](https://console.groq.com/docs/speech-to-text)) | `context_bias`, un champ par terme ([page](https://docs.mistral.ai/studio/audio/speech-to-text/bias-context-and-vocabulary)) ; nombre maximal et effet en français : non trouvés |
| Formats envoyés | WebM, Ogg, MP4, M4A, MP3, WAV | WebM, Ogg, MP3, WAV |
| Rétention zéro | Activée par le propriétaire (2026-12-21) | Impossible : elle [exclut les modèles en Public Preview](https://docs.mistral.ai/admin/monitor-comply/zero-data-retention.md) |

Ces limites de Groq remplacent « 20 requêtes par minute, 2 000 et 8 h d'audio par jour », écrit plus haut. Le français fait partie des [54 langues de Voxtral](https://docs.mistral.ai/studio/audio/specs-and-limits/languages). Voxtral 3.1 (2026-12-21, Public Preview, même prix) est écarté : trop récent (règle des 14 jours), et rien d'utile pour des dictées courtes en français.

**Décision.**

1. **Groq reste le moteur par défaut**, avec la version complète `whisper-large-v3` au lieu de turbo. Raisons : l'API de Mistral est payante, et la rétention zéro est déjà activée chez Groq. Gemini gratuit reste écarté (données utilisées par Google).
2. **Voxtral est livré, mais inactif.** Il ne sert que si `LORAKUS_SPEECH_PROVIDER=mistral` et si sa clé est là. Valeurs admises : vide (moteur par défaut), `mistral`, `groq`. Majuscules et espaces sont tolérées ; une autre valeur empêche l'API et le worker de démarrer. Le moteur par défaut est écrit à un seul endroit : `DEFAULT_SPEECH_ENGINE` (`lorakus/ai/providers/__init__.py`).
3. **Un seul moteur reçoit la voix. Aucune bascule automatique**, ni au démarrage ni pendant une panne (choix du propriétaire) : on cherche d'abord l'erreur de notre côté, puis on change de moteur par le réglage du serveur.
4. **Moteur retenu sans sa clé** : erreur `speech_provider_key_missing` au journal et voix indisponible. L'API et le worker démarrent quand même : une clé de voix manquante n'arrête ni le chat ni les rappels.
5. **Vocabulaire** : une liste courte et fixe (`VOCABULARY`, `lorakus/ai/speech.py`), faite des noms de Lorakus et de mots courants de la vie étudiante. Jamais un nom de personne, un cours réel ni une donnée d'un compte : le dépôt est public. Un moteur qui recopie cette liste sur un silence est traité comme un silence.
6. **Un seul code d'envoi** pour les deux moteurs (`speech_http.py`) : une requête, aucun nouvel essai, aucune redirection, 30 s au plus, réponse bornée, erreurs sans la clé ni l'audio.
7. **Crédit épuisé** (402) : raison à part, `exhausted`, avec son message (« La transcription n'a plus de crédit pour le moment »). Réessayer ne sert à rien.
8. **Rythme** : `speech.day` passe de 150 à 100 par utilisateur, la limite de l'offre gratuite de Groq. `speech.minute` reste à 10.

**Risque accepté par le propriétaire (2026-12-24), seulement si Voxtral est activé** : sa voix part chez Mistral sans garantie de rétention zéro. L'entraînement sur ses données est refusé dans son compte. Tant que Voxtral est inactif, rien ne part chez Mistral.

**Limites.**

- **Qualité non mesurée** : ni `whisper-large-v3` ni Voxtral ne sont passés au banc. Deux clips contiennent un mot du vocabulaire fourni (« TP », « partiels ») : le banc mesure le réglage de la production, vocabulaire compris.
- **Formats de Mistral non vérifiés par un essai** : l'essai réel (Ogg, WebM, MP4) a reçu un 402 chaque fois. La liste vient des [limites connues](https://docs.mistral.ai/resources/known-limitations) (WAV, MP3, FLAC, OGG, WEBM) ; la [page des formats](https://docs.mistral.ai/studio/audio/specs-and-limits/audio-formats) laisse la case vide. MP4 et AAC n'y sont pas : avec Voxtral, la dictée d'un navigateur qui n'enregistre qu'en MP4 (anciens Safari) est refusée avant l'envoi, sans conversion.
- **Durée d'audio chez Groq** : 100 dictées de deux minutes font 12 000 s, au-delà des 7 200 s (2 h) par jour de l'offre gratuite. Le fournisseur répond alors 429 et la dictée dit de réessayer.

**Conséquences.**

- Aucune clé à saisir pour cette PR. La clé Mistral (`LORAKUS_MISTRAL_API_KEY`) est facultative et va à l'API et au worker seulement. Activer Voxtral : `DEPLOYMENT.md`, « Clé d'API Mistral ».
- Le banc passe sur chaque moteur. Groq, moteur par défaut, doit être mesuré : sans sa clé, le job échoue. Mistral sans crédits est noté « non mesuré ». Objectifs inchangés.
- Après le déploiement, le propriétaire redit ses 6 phrases. Au-delà de 20 % de mots faux, on reparle de crédits Mistral.
