# JARVIS — assistant personnel pour Windows

## Installation

1. Installe Python 3.10 ou plus récent depuis python.org.
2. Décompresse le dossier et double-clique sur `lancer_jarvis.bat`.
3. JARVIS utilise Groq par défaut. Dans la fenêtre, écris `/cle groq` puis appuie sur Entrée pour enregistrer ta clé. Sous Windows, elle est chiffrée pour ton compte. Tu peux aussi définir `GROQ_API_KEY` dans les variables d’environnement.
4. Pour utiliser un autre fournisseur ou une IA locale, lance `python jarvis.py` et utilise `/modele`.

Le clavier fonctionne sans bibliothèque supplémentaire. Pour la dictée, installe `sounddevice` avec `python -m pip install sounddevice`. La voix de sortie naturelle nécessite `edge-tts`; sans ce module, JARVIS utilise la voix Windows locale.

## Interface

La bulle est dessinée par la **carte graphique** (WebGL) dans une fenêtre Chrome ou Edge sans barre d'adresse (JARVIS la lance tout seul, il suffit que l'un des deux soit installé). Python garde le micro, la voix, l'IA et les lumières. La page n'est servie que sur ton PC (127.0.0.1), protégée par un jeton secret. Si aucun navigateur n'est trouvé, ou avec `lancer_jarvis.bat --tk`, JARVIS utilise l'ancienne fenêtre tkinter. Si l'animation rame, elle réduit sa qualité toute seule.


Une seule chose à l'écran : la bulle, sur fond noir. Pas de champ de texte.

- **Clique sur la bulle** (ou `Espace`) : la conversation démarre. Tu parles, JARVIS répond à voix haute, puis il t'écoute de nouveau tout seul. Tu n'as rien d'autre à toucher.
- **Clique pendant qu'il parle** : il s'arrête et t'écoute.
- **Clique quand il t'écoute**, ou `Échap` : la conversation s'arrête. Dire « au revoir » ou « arrête d'écouter » l'arrête aussi. Après 75 secondes de silence, il se met en veille.
- **Écrire** : tape directement au clavier, le texte apparaît sous la bulle, `Entrée` l'envoie, `Échap` l'efface. Commandes : `/cle groq`, `/voix on|off`, `/effacer`, `/aide`.
- `F11` : plein écran. `Alt + V` : voix de JARVIS on/off.

Le micro ne s'ouvre qu'après ton clic ; l'état est visible sur la bulle et dans le titre de la fenêtre. La voix de JARVIS est activée automatiquement pour une conversation. Les demandes sensibles ouvrent toujours une fenêtre **Autoriser / Refuser**.

## Lumières connectées (Tuya / Smart Life / LSC Smart Connect)

1. Dans l'appli, lie tes ampoules à un compte **Tuya Smart** ou **Smart Life**.
2. Sur iot.tuya.com : crée un projet Cloud (Smart Home, data center Europe), active l'API « IoT Core », puis lie ton compte de l'appli (Devices > Link App Account > scan du QR code).
3. `python -m pip install tinytuya`, puis, dans `%APPDATA%\JARVIS`, lance `python -m tinytuya wizard` et colle l'Access ID, l'Access Secret et un identifiant d'appareil.
4. Dis « éteins le salon », « allume les lumières », « mets la chambre à 30 % », « mets le salon en bleu » ou « lumière chaude ». Les noms de pièces sont ceux de tes appareils dans l'appli.

## Réponses rapides

JARVIS répond directement en 1 à 3 phrases, sans liens ni listes. `recherche_web` lit maintenant le texte des résultats en silence au lieu d'ouvrir une page de navigateur ; le navigateur ne s'ouvre que si tu le demandes. Avec Groq, le modèle `gpt-oss` tourne en réflexion minimale pour répondre plus vite. Le compte gratuit Groq limite le texte par minute : JARVIS envoie un historique court et réessaie tout seul si la limite est touchée.

## L'orbe

L'anneau est un ruban 3D de particules (`orbe.py`). Il respire au repos, réagit à ta voix quand tu parles, s'emballe quand JARVIS réfléchit et pulse quand il parle ; chaque changement d'état déclenche une onde. Si ton PC est lent, la qualité baisse toute seule. `"mouvements_reduits": true` dans `config.json` calme l'animation.

## Voix de JARVIS

La réponse vocale suit le réglage enregistré. `Alt + V` la bascule. Avec `edge-tts`, le texte des réponses est envoyé à Microsoft pour synthèse vocale. Sans ce module, la synthèse Windows locale est utilisée.

## Version `.exe`

Double-clique sur `construire_exe.bat` (internet et Python sont nécessaires uniquement pendant la fabrication). Il crée `JARVIS.exe` dans le même dossier. La mémoire et les réglages restent dans `%APPDATA%\JARVIS`.

## Sécurité et données

- Les actions qui modifient quelque chose sur le PC restent protégées par les règles d’autorisation existantes.
- JARVIS ne lit que les dossiers autorisés et protège son propre dossier de configuration, `.ssh`, `.aws` et `.gnupg`.
- Les requêtes, la mémoire et le contenu des fichiers consultés sont envoyés au fournisseur IA configuré. Avec Ollama local, ces données restent sur le PC.
- Le micro ne s’ouvre qu’après un clic. Seul l’enregistrement terminé est transmis à Groq pour transcription.

Le programme terminal reste disponible avec `python jarvis.py`. Pour les mises à jour rapides, remplace les fichiers de l’application; la mémoire et les réglages ne sont pas dans ce dossier.


## IA de secours : Google Gemini (gratuit)
1. Crée une clé gratuite sur https://aistudio.google.com (Get API key).
2. Dans JARVIS, écris `/cle gemini` et colle la clé (jamais dans un chat).
3. Si Groq est limité (429) ou en panne, JARVIS bascule tout seul sur Gemini, sans attendre.
Notes : les limites gratuites de Gemini varient (voir aistudio.google.com/rate-limit) ; hors UE/UK/EEE, Google peut utiliser les prompts du niveau gratuit pour s'entraîner. Le modèle se change avec `/modeles gemini`. La transcription vocale utilise toujours la clé Groq.

## Commandes directes (instantanées, sans IA)
- **Volume** : « monte le volume », « baisse le son », « volume à 40 % », « coupe le son », « remets le son »
- **Musique** : « pause », « reprends la musique », « musique suivante », « précédent » (touches média : marche avec Spotify, YouTube…)
- **Météo** : « quel temps fait-il à Nantes ? », « météo demain » (la ville est mémorisée la première fois)
- **Minuteur / rappel** : « minuteur de 10 minutes », « rappelle-moi dans 1 heure d'appeler Paul »
- **Ambiances lumière** : « mode film », « mode nuit », « mode lecture », « mode détente », « mode travail », « mode fête »

## La bulle bouge avec la musique
Quand le PC joue de la musique (Spotify, YouTube…), la bulle pulse au rythme : ondes à chaque battement, barres autour de la bulle, éclat du noyau.
Rien n'est enregistré : JARVIS lit seulement le volume de sortie de la carte son (Windows). Pour désactiver, mets `"reaction_musique": false` dans config.json.

## Version web hébergée
Voir `HEBERGER.md` : une page privée (mot de passe) utilisable depuis un téléphone, avec voix, lumières, musique, météo et minuteurs.
