"""Tests de la version hébergée : python tests_serveur_web.py (aucune clé ni réseau nécessaires)."""
import os, sys, json, threading, time, urllib.request, urllib.error, tempfile
os.environ.update(JARVIS_PASSWORD="motdepasse-test-1234", JARVIS_HOME=tempfile.mkdtemp(), PORT="8099", JARVIS_VILLE="Nantes")
os.environ["JARVIS_DEVICES"]=json.dumps([{"id":"a","name":"Chambre 1","category":"dj"}])
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import serveur_web as sw
sw.ETAT = sw.Etat()
from http.server import ThreadingHTTPServer
srv = ThreadingHTTPServer(("127.0.0.1",8099), sw.Gestionnaire); srv.daemon_threads=True
threading.Thread(target=srv.serve_forever,daemon=True).start()
B="http://127.0.0.1:8099"
def req(chemin, corps=None, methode=None, cookie=None, entetes=None, brut=None):
    h={"X-Jarvis":"1","Content-Type":"application/json"}; h.update(entetes or {})
    if cookie: h["Cookie"]=cookie
    d = brut if brut is not None else (json.dumps(corps).encode() if corps is not None else None)
    r=urllib.request.Request(B+chemin,data=d,headers=h,method=methode or ("POST" if d is not None else "GET"))
    try:
        with urllib.request.urlopen(r) as x: return x.status, x.read(), x.headers
    except urllib.error.HTTPError as e: return e.code, e.read(), e.headers
bad=0
def ok(c,m):
    global bad; print("OK  " if c else "ECHEC", m); bad+= (not c)
s,b,h=req("/sante"); ok(s==200,"santé")
s,b,h=req("/"); ok(s==200 and b"JARVIS" in b and "Content-Security-Policy" in h and h["X-Frame-Options"]=="DENY","page + en-têtes de sécurité")
ok(json.loads(req("/api/etat")[1])["auth"] is False,"non connecté au départ")
ok(req("/api/message",{"texte":"salut"})[0]==401,"message sans connexion refusé")
ok(req("/api/voix",{"texte":"salut"})[0]==401 and req("/api/transcrire",brut=b"x",entetes={"Content-Type":"audio/webm"})[0]==401,"voix et transcription refusées sans connexion")
ok(req("/api/login",{"mot_de_passe":"x"},entetes={"X-Jarvis":""})[0]==403,"CSRF : en-tête manquant refusé")
ok(req("/api/login",{"mot_de_passe":"x"},entetes={"Origin":"https://evil.example"})[0]==403,"CSRF : autre origine refusée")
t=time.time(); s,b,h=req("/api/login",{"mot_de_passe":"faux"}); ok(s==401 and time.time()-t>=0.5,"mauvais mot de passe : refus + délai")
s,b,h=req("/api/login",{"mot_de_passe":"motdepasse-test-1234"},entetes={"X-Forwarded-Proto":"https"})
ck=h["Set-Cookie"]; ok(s==200 and "HttpOnly" in ck and "SameSite=Strict" in ck and "Secure" in ck,"connexion : cookie HttpOnly/Strict/Secure")
c=ck.split(";")[0]
ok(json.loads(req("/api/etat",cookie=c)[1])["auth"] is True,"connecté avec le cookie")
ok(req("/api/etat",cookie="jv=1.abc")[0]==200 and json.loads(req("/api/etat",cookie="jv=1.abc")[1])["auth"] is False,"faux cookie refusé")
def msg(t): return json.loads(req("/api/message",{"texte":t},cookie=c)[1])
r=msg("quelle version es-tu ?"); ok(r["reponse"]==f"Je suis {sw.version.NOM}.","message : version")
r=msg("monte le volume"); ok(r["actions"]==[{"type":"media","cmd":"vol+","valeur":10}],"volume → action pour le lecteur")
r=msg("mets le volume à 40 %"); ok(r["actions"]==[{"type":"media","cmd":"vol","valeur":40}],"volume à 40 → action")
r=msg("mets pause"); ok(r["actions"]==[{"type":"media","cmd":"pause"}],"pause → action")
r=msg("minuteur de 5 minutes"); ok("5 minutes" in r["reponse"] and len(sw.ETAT.mem.rappels_en_attente())==1,"minuteur créé")
r=msg("ouvre youtube"); ok(r["actions"]==[{"type":"lien","url":"https://www.youtube.com"}],"ouvre un site")
r=msg("ouvre le bloc-notes"); ok("ne peux pas ouvrir d'applications" in r["reponse"] and not r["actions"],"application du PC refusée")
r=msg("lis le fichier C:/secret.txt")
ok("reponse" in r or "erreur" in r,"fichiers : passe par l'IA sans outil de fichiers (pas de clé ici → erreur propre)")
ok(set(o for o in sw.outils.REGISTRE if sw.ETAT.cfg["permissions"].get(o)!="deny")==set(sw.AUTORISES),"tous les outils sauf 3 sont interdits")
ok(sw.outils.executer(sw.ETAT.ctx,"lire_fichier",{"chemin":"/etc/passwd"})[0] is False,"lire un fichier du serveur : refusé")
ok(sw.outils.executer(sw.ETAT.ctx,"ouvrir_app",{"nom":"calc"})[0] is False,"ouvrir une app : refusé")
ok(req("/api/transcrire",brut=b"x"*100,entetes={"Content-Type":"text/plain"},cookie=c)[0]==400,"transcription : type non audio refusé")
ok(req("/api/message",brut=b"x"*30000,cookie=c)[0]==400,"message : corps trop gros refusé")
ok(req("/api/voix",{"texte":"salut"},cookie=c)[0] in (200,503),"voix : audio ou repli propre")
s,b,h=req("/api/logout",{},cookie=c); ok("Max-Age=0" in h["Set-Cookie"],"déconnexion")
# blocage après 6 échecs
for _ in range(6): req("/api/login",{"mot_de_passe":"nope"},entetes={"X-Forwarded-For":"9.9.9.9"})
ok(req("/api/login",{"mot_de_passe":"motdepasse-test-1234"},entetes={"X-Forwarded-For":"9.9.9.9"})[0]==429,"blocage après 6 échecs")
print("ECHECS:",bad)
