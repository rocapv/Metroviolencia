"""
Detecció de «dades congelades» de FGV (11/12/2026).

El servidor de FGV (admin-ajax.php, info-estacion) deixa a vegades de moure les
ETAs: torna la mateixa resposta durant minuts. Passa a ratxes (4/12 durant 14
min, 11/12 durant 6 min i des de les 11:54 més de 23 min). El poller és fidel al
que li arriba i la web oficial fa exactament la mateixa crida, així que el que
veiem és el que veu qualsevol navegador, però durant una congelació el mapa
semblava fresc: només es mostrava l'edat de la lectura, no la de la dada.

Una lectura és «idèntica» a l'anterior si tenen les mateixes (estació, línia,
destí, text d'ETA). Amb ETAs en minuts, quatre minuts seguits sense cap canvi
en ~1.000 arribades no són possibles amb el servei en marxa.

Conservador per a no fer falsos avisos:
  · MIN_REPETIDES lectures idèntiques seguides (≥ 4 min sense cap canvi);
  · MIN_ARRIBADES arribades: de nit (poques arribades) les lectures buides són
    idèntiques de manera natural, i això NO és una congelació.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import zlib

MIN_REPETIDES = 3      # lectures seguides idèntiques (a 2 min: ≥ 4 min sense canvis)
MIN_ARRIBADES = 300    # només en hores de servei
MAX_ENRERE = 360       # com a màxim, lectures a repassar enrere (12 h a 2 min)
_LOT = 16

_cache: dict = {}      # última resposta calculada, per a no repetir-ho a cada petició


def _firma(blob: bytes) -> tuple[str, int]:
    """(signatura, nombre d'arribades) d'una lectura empaquetada (vore lectures.py)."""
    d = json.loads(zlib.decompress(blob).decode("utf-8"))
    return hashlib.md5(json.dumps(sorted((x[0], x[1], x[2], x[4]) for x in d)).encode()).hexdigest(), len(d)


def estat(con: sqlite3.Connection) -> dict | None:
    """None si les dades es mouen amb normalitat; si estan congelades:
    {"des_de": ts de la primera lectura idèntica, "ultima": ts de l'última, "lectures": n, "minuts": int, "arribades": n}.
    Mai llança: davant de qualsevol error torna None (l'avís és accessori)."""
    try:
        fila = con.execute("SELECT snapshot_id, ts, dades FROM lectures ORDER BY snapshot_id DESC LIMIT 1").fetchone()
    except sqlite3.Error:
        return None
    if fila is None:
        return None
    sid, ts, blob = fila[0], fila[1], fila[2]
    if _cache.get("id") == sid:
        return _cache["res"]
    try:
        sig, n_arr = _firma(blob)
        n, inici = 1, ts
        c = _cache
        # Mateixa ratxa que en la petició anterior: només cal sumar-hi les lectures noves,
        # PERÒ comprovant-les una per una. Comptar-les a cegues (fins l'11/12/2026) donava
        # un «des de les» fals: si entre la petició anterior i ara les dades s'havien mogut
        # i després tornaven a congelar-se amb la MATEIXA signatura (FGV repetix de tant en
        # tant la mateixa resposta), la ratxa es cosia per damunt de les lectures bones i
        # l'avís datava la congelació hores enrere.
        noves = (con.execute("SELECT snapshot_id, ts, dades FROM lectures WHERE snapshot_id > ? AND snapshot_id < ? "
                             "ORDER BY snapshot_id", (c["id"], sid)).fetchall()
                 if c.get("sig") == sig and c.get("id") is not None and c["id"] < sid else None)
        if noves is not None and all(_firma(f[2])[0] == sig for f in noves):
            n, inici = c["n"] + len(noves) + 1, c["inici"]
        else:
            tall, seguir = sid, True
            while seguir and n < MAX_ENRERE:
                lot = con.execute("SELECT snapshot_id, ts, dades FROM lectures WHERE snapshot_id < ? ORDER BY snapshot_id DESC LIMIT ?",
                                  (tall, _LOT)).fetchall()
                if not lot:
                    break
                for fid, fts, fb in lot:
                    if _firma(fb)[0] != sig:
                        seguir = False
                        break
                    n, inici, tall = n + 1, fts, fid
        res = None
        if n >= MIN_REPETIDES and n_arr > MIN_ARRIBADES:
            res = {"des_de": inici, "ultima": ts, "lectures": n, "minuts": max(0, int((ts - inici) // 60)), "arribades": n_arr}
        _cache.clear()
        _cache.update({"id": sid, "sig": sig, "n": n, "inici": inici, "res": res})
        return res
    except Exception:       # una lectura corrompuda o un canvi de format no ha de tombar l'API
        return None
