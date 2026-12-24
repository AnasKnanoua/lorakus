# ADR-0045 — La voix : dictée dans l'application et messages vocaux Telegram

- **Statut** : Accepté (2026-12-14, choix du propriétaire : un fournisseur plutôt qu'un modèle sur le serveur ; PR 63, D-O)
- **Date** : 2026-12-20
- **Revue prévue** : au premier client (résidence des données dans l'UE), ou si l'offre gratuite de Groq change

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
