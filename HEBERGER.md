# Mettre JARVIS sur un site web (accessible partout, protégé par mot de passe)

La version web (`serveur_web.py`) est une page privée : tu l'ouvres depuis ton téléphone, ta tablette ou un autre PC,
tu entres ton mot de passe, tu touches la bulle et tu parles.

**Elle sait faire :** discuter, répondre à voix haute, commander tes ampoules Tuya, minuteurs, météo, lancer un morceau
(lecteur YouTube intégré) avec pause et volume.
**Elle ne fait pas :** ouvrir des applications ni lire des fichiers de ton PC. C'est voulu : un serveur sur Internet
ne doit jamais pouvoir toucher à une machine. Pour ça, garde JARVIS sur ton PC.

## Ce qu'il te faut
- Un compte GitHub (dépôt **privé**) et un hébergeur Python. Exemple décrit ici : Render (render.com).
- Ta clé Groq (obligatoire : IA + compréhension de ta voix). Une clé Gemini est facultative (IA de secours).
- Une adresse en **https** (les hébergeurs la donnent) : sans https, le navigateur refuse le micro.

## Étapes (Render)
1. Crée un dépôt GitHub **privé** et envoie-y le dossier JARVIS. Il ne contient aucune clé. Ne mets jamais tes clés dans un fichier.
2. Sur Render : « New + » → « Blueprint » → choisis ton dépôt (il lit `render.yaml`).
3. Renseigne les variables demandées (modèle dans `.env.exemple`) :
   - `JARVIS_PASSWORD` : une phrase longue et unique (8 caractères minimum). C'est la seule protection : choisis-la sérieusement.
   - `GROQ_API_KEY`, et si tu veux `GEMINI_API_KEY`, `JARVIS_VILLE` (météo).
   - Lumières (facultatif) : `JARVIS_TINYTUYA` (contenu de `tinytuya.json`) et `JARVIS_DEVICES` (contenu de `devices.json`), chacun sur une seule ligne.
     Avant de les coller, **réinitialise ton API Secret Tuya** si tu l'as déjà montré à quelqu'un.
4. Lance le déploiement, ouvre l'adresse `https://…onrender.com`, entre ton mot de passe, autorise le micro, touche la bulle.
5. Sur téléphone : menu du navigateur → « Ajouter à l'écran d'accueil » pour l'avoir comme une application.

Autre hébergeur (Railway, Fly.io, serveur à toi) : le `Dockerfile` et le `Procfile` sont fournis ; les mêmes variables s'appliquent.

## À savoir
- **Mise en veille :** sur beaucoup d'offres gratuites, le site s'endort quand personne ne l'utilise et met une minute à se réveiller. Vérifie les conditions de ton offre.
- **Mémoire éphémère :** les rappels et la mémoire peuvent être effacés à chaque redéploiement. La config passe par les variables.
- **Voix :** le serveur fabrique la voix (Microsoft Edge). Si elle est refusée depuis le serveur, la page utilise la voix de ton navigateur.
- **Coûts et limites :** tes clés gratuites sont partagées par tous ceux qui ont le mot de passe. Ne le donne à personne.
- **Sécurité intégrée :** mot de passe comparé de façon sûre, blocage après 6 essais ratés (10 min), cookie `HttpOnly`/`SameSite`, protection contre les requêtes venues d'autres sites, limite de 40 messages par minute, et seulement 3 outils pour l'IA (heure, recherche web, lumières).
- **Si tu penses que le mot de passe a fuité :** change `JARVIS_PASSWORD` (toutes les sessions s'arrêtent) et régénère tes clés.

## Tester chez toi avant de publier
```
set JARVIS_PASSWORD=une-phrase-longue-et-unique
set GROQ_API_KEY=ta-cle
pip install edge-tts tinytuya
python serveur_web.py
```
Puis ouvre http://localhost:8080 (le micro marche sur localhost même sans https).
