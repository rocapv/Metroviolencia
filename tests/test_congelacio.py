"""backend.congelacio: avís quan FGV serveix les mateixes ETAs durant minuts (11/12/2026)."""
import sqlite3

import pytest

from backend import congelacio, lectures


@pytest.fixture(autouse=True)
def _cache_neta():
    congelacio._cache.clear()
    yield
    congelacio._cache.clear()


def _con():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    lectures.init_db(con)
    return con


def _lectura(n, canvi=0):
    """n arribades; `canvi` altera l'ETA de la primera (una altra lectura distinta)."""
    return [(i % 144 + 1, 1 + i % 9, f"Dest{i % 7}", 60 * (1 + i % 30), f"{1 + (i + (canvi if i == 0 else 0)) % 30} min", None)
            for i in range(n)]


def _posa(con, sid, ts, files):
    con.execute("INSERT INTO lectures(snapshot_id, ts, dades) VALUES (?,?,?)", (sid, ts, lectures.empaqueta(files)))


def test_dades_que_es_mouen_no_avisen():
    con = _con()
    for i in range(1, 8):
        _posa(con, i, 1000 + 120 * i, _lectura(1000, canvi=i))
    assert congelacio.estat(con) is None


def test_tres_lectures_identiques_avisen_i_diuen_des_de_quan():
    con = _con()
    _posa(con, 1, 1120, _lectura(1000, canvi=1))      # l'última dada que es va moure
    for i in (2, 3, 4):
        _posa(con, i, 1000 + 120 * i, _lectura(1000, canvi=2))
    r = congelacio.estat(con)
    assert r is not None
    assert r["des_de"] == 1000 + 120 * 2 and r["lectures"] == 3 and r["arribades"] == 1000
    assert r["minuts"] == 4 and r["ultima"] == 1000 + 120 * 4


def test_dos_lectures_iguals_encara_no_son_congelacio():
    con = _con()
    _posa(con, 1, 1120, _lectura(1000, canvi=1))
    _posa(con, 2, 1240, _lectura(1000, canvi=2))
    _posa(con, 3, 1360, _lectura(1000, canvi=2))
    assert congelacio.estat(con) is None


def test_de_nit_amb_poques_arribades_no_es_congelacio():
    con = _con()
    for i in range(1, 8):
        _posa(con, i, 1000 + 600 * i, _lectura(20))     # nit: lectures buides idèntiques de manera natural
    assert congelacio.estat(con) is None


def test_quan_les_dades_es_tornen_a_moure_l_avis_desapareix():
    con = _con()
    for i in (1, 2, 3, 4):
        _posa(con, i, 1000 + 120 * i, _lectura(1000, canvi=2))
    assert congelacio.estat(con) is not None
    _posa(con, 5, 1000 + 120 * 5, _lectura(1000, canvi=3))
    assert congelacio.estat(con) is None


def test_la_ratxa_creix_sense_canviar_el_des_de():
    con = _con()
    for i in (1, 2, 3):
        _posa(con, i, 1000 + 120 * i, _lectura(1000, canvi=2))
    a = congelacio.estat(con)
    _posa(con, 4, 1000 + 120 * 4, _lectura(1000, canvi=2))
    _posa(con, 5, 1000 + 120 * 5, _lectura(1000, canvi=2))
    b = congelacio.estat(con)
    assert b["des_de"] == a["des_de"] and b["lectures"] == 5 and b["minuts"] > a["minuts"]
    assert congelacio.estat(con) is b          # segona crida sobre el mateix snapshot: de la cache


def test_la_signatura_nomes_mira_el_text_de_l_eta():
    """eta_seg pot variar un poc sense que canvie el text («3 min»): per a la web és la mateixa lectura."""
    con = _con()
    f = _lectura(1000, canvi=2)
    for i in (1, 2, 3):
        _posa(con, i, 1000 + 120 * i, [(e, l, d, s + i, t, o) for (e, l, d, s, t, o) in f])
    assert congelacio.estat(con) is not None


def test_taula_buida_o_lectura_corrompuda_no_tomba_res():
    con = _con()
    assert congelacio.estat(con) is None
    con.execute("INSERT INTO lectures(snapshot_id, ts, dades) VALUES (1, 1000, ?)", (b"no es zlib",))
    assert congelacio.estat(con) is None
    sense_taula = sqlite3.connect(":memory:")
    assert congelacio.estat(sense_taula) is None


def test_l_api_exposa_fgv_congelat(monkeypatch):
    from backend import api
    con = _con()
    con.execute("CREATE TABLE snapshots (id INTEGER PRIMARY KEY, ts INTEGER, ts_fin INTEGER, estaciones_ok INTEGER)")
    for i in (1, 2, 3, 4):
        con.execute("INSERT INTO snapshots VALUES (?,?,?,?)", (i, 1000 + 120 * i, 1030 + 120 * i, 144))
        _posa(con, i, 1000 + 120 * i, _lectura(1000, canvi=2))
    monkeypatch.setattr(api, "_con", lambda: con)
    h = api.health()
    assert "fgv_congelat" in h and h["fgv_congelat"]["lectures"] == 4


def test_la_mateixa_signatura_despres_de_dades_bones_no_cus_la_ratxa():
    """FGV repetix de tant en tant la mateixa resposta. Si entre dues peticions a l'API les
    dades s'han mogut i després es tornen a congelar amb la mateixa signatura, la ratxa
    comença on es va congelar de nou, no abans (11/12/2026: l'avís deia «des de les 14:14»
    quan la congelació havia començat una hora i mitja després)."""
    con = _con()
    for i in (1, 2, 3):
        _posa(con, i, 1000 + 120 * i, _lectura(1000, canvi=2))
    a = congelacio.estat(con)
    assert a is not None and a["des_de"] == 1120          # la primera lectura de la ratxa
    _posa(con, 4, 1000 + 120 * 4, _lectura(1000, canvi=7))      # les dades es mouen
    _posa(con, 5, 1000 + 120 * 5, _lectura(1000, canvi=9))
    for i in (6, 7, 8):                                          # i es tornen a congelar igual que abans
        _posa(con, i, 1000 + 120 * i, _lectura(1000, canvi=2))
    b = congelacio.estat(con)
    assert b is not None and b["lectures"] == 3 and b["des_de"] == 1000 + 120 * 6
