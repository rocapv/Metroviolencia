"""
Mapa de calor de RETARDS per tram i franja horària (13/12/2026) — PROVA DE 72 HORES.

Botó «CALOR» de la web: pinta cada tram entre dues estacions amb el color de la mediana del retard
(o avançament) dels passos reals en una franja de 2 h. Dades: els passos observats (`pasos_obs`) casats
amb l'horari programat (`pasos.retrasos`), ara mateix els últims ~9 dies; el resum diari `retards_estacio`
no du hora i no serveix per a una franja.

DISPONIBLE NOMÉS 72 HORES des de la implantació. L'hora d'implantació es guarda en
`data/calor_implantat.txt` (epoch) la primera vegada que arranca el servei amb esta funció, i NO es
canvia mai. Passades les 72 h: `/api/calor/estat` diu `disponible: false` (el botó desapareix sol) i
`/api/calor` torna 410 Gone i ni tan sols calcula res. Per a retirar-ho del tot: esborrar este mòdul,
els endpoints d'api.py, web/calor.js i el seu botó/script en web/index.html.

Un tram és el parell NO dirigit {A, B}: s'hi ajunten els passos A→B i B→A (cada pas es mesura en la
seua estació cap a la veïna). Un tram amb menys de MIN_N passos en la franja es torna sense color.
"""
from __future__ import annotations

import datetime as dt
import os
import sqlite3
import statistics
import threading
import time
from pathlib import Path

from . import pasos
from .network import load_network

ROOT = Path(__file__).resolve().parent.parent
IMPLANTAT = Path(os.environ.get("CALOR_IMPLANTAT", ROOT / "data" / "calor_implantat.txt"))
DB = Path(os.environ.get("CALOR_DB", ROOT / "data" / "metro.db"))
DURADA_S = 72 * 3600
MIN_N = 5                 # passos mínims d'un tram en la franja
FRANJA_H = 2              # hores de cada franja
DIES_ENRERE = 14          # com a màxim, dies d'historial que es miren
REFRESC_AVUI_S = 1800     # el dia en curs es recalcula cada 30 min; els passats, una sola vegada

_lock = threading.Lock()
_dies: dict[str, tuple[float, list]] = {}      # dia -> (hora del càlcul, [(hora, a, b, retard_s)])
_estat = {"fil": None, "calculant": False, "error": None, "ultim": None}


# ------------------------------------------------------------------ finestra de 72 h
def implantacio() -> int | None:
    try:
        return int(IMPLANTAT.read_text().strip())
    except (OSError, ValueError):
        return None


def assegura() -> int:
    """Guarda l'hora d'implantació si encara no n'hi ha (UNA sola vegada, mai se sobreescriu) i la torna."""
    t = implantacio()
    if t is None:
        t = int(time.time())
        IMPLANTAT.parent.mkdir(parents=True, exist_ok=True)
        tmp = IMPLANTAT.with_suffix(".tmp")
        tmp.write_text(str(t))
        tmp.replace(IMPLANTAT)
    return t


def fins() -> int | None:
    t = implantacio()
    return None if t is None else t + DURADA_S


def disponible(ara: float | None = None) -> bool:
    f = fins()
    return f is not None and (ara if ara is not None else time.time()) < f


def estat(ara: float | None = None) -> dict:
    ara = ara if ara is not None else time.time()
    t, f = implantacio(), fins()
    return {"disponible": disponible(ara), "implantat": t, "fins": f,
            "resten_s": max(0, int(f - ara)) if f else 0}


# ------------------------------------------------------------------ càlcul en segon pla
def _calcula_dia(con, net, dia: str) -> list:
    return [(dt.datetime.fromtimestamp(f["ts_paso"]).hour, f["estacion_id"], f["hacia_id"], f["retraso_s"])
            for f in pasos.retrasos(con, net, dia)]


def _refresca() -> None:
    try:
        net = load_network()
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=30)
        con.row_factory = sqlite3.Row
        avui = dt.date.today()
        desde = int(time.mktime((avui - dt.timedelta(days=DIES_ENRERE)).timetuple()))
        dies = [r[0] for r in con.execute(
            "SELECT DISTINCT date(ts_salida,'unixepoch','localtime') d FROM pasos_obs "
            "WHERE +estado='salida' AND ts_salida>=? ORDER BY d", (desde,))]
        for dia in dies:
            if not disponible():
                break
            with _lock:
                prev = _dies.get(dia)
            vell = prev is None or (dia == avui.isoformat() and time.time() - prev[0] > REFRESC_AVUI_S) \
                or (dia == (avui - dt.timedelta(days=1)).isoformat() and time.time() - prev[0] > 6 * 3600)
            if vell:
                files = _calcula_dia(con, net, dia)
                with _lock:
                    _dies[dia] = (time.time(), files)
        con.close()
        _estat["error"] = None
        _estat["ultim"] = time.time()
    except Exception as e:  # noqa: BLE001 — un error ací mai ha de tombar el servei
        _estat["error"] = repr(e)[:200]
    finally:
        _estat["calculant"] = False


def arrenca() -> None:
    """Llança (si cal i si encara està disponible) el càlcul en segon pla. Barat de cridar a cada petició."""
    if not disponible():
        return
    with _lock:
        recent = _estat["ultim"] and time.time() - _estat["ultim"] < REFRESC_AVUI_S
        if _estat["calculant"] or recent:
            return
        _estat["calculant"] = True
    t = threading.Thread(target=_refresca, daemon=True, name="calor")
    _estat["fil"] = t
    t.start()


# ------------------------------------------------------------------ agregació per franja
def _del_tipus(dia: str, tipus: str) -> bool:
    if tipus == "tots":
        return True
    cap_setmana = dt.date.fromisoformat(dia).weekday() >= 5
    return cap_setmana if tipus == "festius" else not cap_setmana


def segments(franja: int, tipus: str = "tots", net=None, dies_cache: dict | None = None) -> dict:
    """Retard mediano de cada tram en la franja [franja, franja+2 h) (hora local) i el tipus de dia
    («laborables» dilluns-divendres, «festius» dissabte i diumenge, «tots»). Torna TOTS els trams de la
    xarxa; els que no arriben a MIN_N passos duen `mediana_s: null`."""
    net = net or load_network()
    franja %= 24
    hores = {(franja + k) % 24 for k in range(FRANJA_H)}
    with _lock:
        base = dict(dies_cache if dies_cache is not None else _dies)
    usats = sorted(d for d in base if _del_tipus(d, tipus))
    valors: dict[tuple[int, int], list[int]] = {}
    for d in usats:
        for h, a, b, r in base[d][1]:
            if h in hores:
                valors.setdefault((min(a, b), max(a, b)), []).append(r)
    trams = {(min(a, b), max(a, b)) for a, b in pasos.pares(net)}
    out = []
    for a, b in sorted(trams):
        v = valors.get((a, b), [])
        ok = len(v) >= MIN_N
        v2 = sorted(v)
        out.append({"a": a, "b": b, "nomA": net.estaciones[a].nombre, "nomB": net.estaciones[b].nombre,
                    "lineas": pasos._lineas_del_par(net, a, b), "n": len(v),
                    "mediana_s": int(statistics.median(v)) if ok else None,
                    "p90_s": v2[min(len(v2) - 1, int(0.9 * len(v2)))] if ok else None})
    return {"franja": franja, "hores": sorted(hores), "tipus": tipus, "dies": usats, "min_n": MIN_N,
            "n_passos": sum(len(x) for x in valors.values()), "segments": out,
            "calculant": bool(_estat["calculant"]) and not usats, "error": _estat["error"],
            "fins": fins()}
