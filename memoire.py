"""Mémoire de JARVIS (SQLite) : faits, conversations, rappels, journal."""
import sqlite3
import threading
import time


class Memoire:
    def __init__(self, chemin):
        self.db = sqlite3.connect(str(chemin), check_same_thread=False)
        self.verrou = threading.Lock()
        self._exec(
            """CREATE TABLE IF NOT EXISTS faits(
                 id INTEGER PRIMARY KEY AUTOINCREMENT, texte TEXT NOT NULL, cree REAL)"""
        )
        self._exec(
            """CREATE TABLE IF NOT EXISTS messages(
                 id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL,
                 contenu TEXT NOT NULL, ts REAL)"""
        )
        self._exec(
            """CREATE TABLE IF NOT EXISTS rappels(
                 id INTEGER PRIMARY KEY AUTOINCREMENT, quand REAL NOT NULL,
                 texte TEXT NOT NULL, fait INTEGER DEFAULT 0)"""
        )
        self._exec(
            """CREATE TABLE IF NOT EXISTS journal(
                 id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, outil TEXT,
                 args TEXT, decision TEXT, resultat TEXT)"""
        )

    def _exec(self, sql, params=()):
        with self.verrou:
            cur = self.db.execute(sql, params)
            self.db.commit()
            return cur

    def _all(self, sql, params=()):
        with self.verrou:
            return self.db.execute(sql, params).fetchall()

    # Faits ---------------------------------------------------------------
    def ajouter_fait(self, texte):
        return self._exec("INSERT INTO faits(texte, cree) VALUES(?, ?)", (texte, time.time())).lastrowid

    def faits(self):
        return self._all("SELECT id, texte FROM faits ORDER BY id")

    def oublier_fait(self, fait_id):
        return self._exec("DELETE FROM faits WHERE id=?", (int(fait_id),)).rowcount > 0

    # Conversations -------------------------------------------------------
    def ajouter_message(self, role, contenu):
        self._exec("INSERT INTO messages(role, contenu, ts) VALUES(?, ?, ?)", (role, contenu, time.time()))

    def derniers_messages(self, n=10):
        lignes = self._all("SELECT role, contenu FROM messages ORDER BY id DESC LIMIT ?", (n,))
        msgs = [{"role": r, "content": c} for r, c in reversed(lignes)]
        while msgs and msgs[0]["role"] != "user":
            msgs.pop(0)
        return msgs

    def effacer_conversations(self):
        self._exec("DELETE FROM messages")

    # Rappels -------------------------------------------------------------
    def ajouter_rappel(self, quand, texte):
        return self._exec("INSERT INTO rappels(quand, texte) VALUES(?, ?)", (quand, texte)).lastrowid

    def rappels_en_attente(self):
        return self._all("SELECT id, quand, texte FROM rappels WHERE fait=0 ORDER BY quand")

    def rappels_dus(self):
        dus = self._all("SELECT id, texte FROM rappels WHERE fait=0 AND quand<=?", (time.time(),))
        for rid, _ in dus:
            self._exec("UPDATE rappels SET fait=1 WHERE id=?", (rid,))
        return dus

    # Journal -------------------------------------------------------------
    def journaliser(self, outil, args, decision, resultat):
        self._exec(
            "INSERT INTO journal(ts, outil, args, decision, resultat) VALUES(?,?,?,?,?)",
            (time.time(), outil, str(args)[:500], decision, str(resultat)[:500]),
        )

    def journal(self, n=20):
        return self._all("SELECT ts, outil, args, decision, resultat FROM journal ORDER BY id DESC LIMIT ?", (n,))
