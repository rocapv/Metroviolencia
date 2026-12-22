"""backend.calor: mapa de calor de retards per tram. PROVA DE 72 H (13/12/2026)."""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from backend import calor
from backend.api import app
from backend.network import load_network


@pytest.fixture
def impl(tmp_path, monkeypatch):
    f = tmp_path / "calor_implantat.txt"
    monkeypatch.setattr(calor, "IMPLANTAT", f)
    return f


# ------------------------------------------------------------------ finestra de 72 h
def test_sense_fitxer_no_esta_disponible(impl):
    assert not calor.disponible() and calor.fins() is None
    assert calor.estat()["disponible"] is False


def test_assegura_guarda_l_hora_una_sola_vegada(impl):
    t = calor.assegura()
    assert impl.exists() and calor.implantacio() == t
    impl.write_text("1000")                    # algú l'ha fixada: no es pot sobreescriure
    assert calor.assegura() == 1000 and calor.implantacio() == 1000


def test_frontera_exacta_de_les_72_hores(impl):
    impl.write_text("1000000")
    fi = 1000000 + 72 * 3600
    assert calor.fins() == fi
    assert calor.disponible(fi - 1) is True
    assert calor.disponible(fi) is False and calor.disponible(fi + 10) is False
    e = calor.estat(fi - 3600)
    assert e["disponible"] and e["resten_s"] == 3600 and e["fins"] == fi
    assert calor.estat(fi + 5)["disponible"] is False and calor.estat(fi + 5)["resten_s"] == 0


# ------------------------------------------------------------------ agregació
def _dies(files_per_dia):
    return {d: (0.0, f) for d, f in files_per_dia.items()}


@pytest.fixture(scope="module")
def net():
    return load_network()


def _par(net):
    a, b = next((a, b) for a, b in calor.pasos.pares(net) if a < b)
    return a, b


def test_junta_els_dos_sentits_i_exigeix_un_minim_de_passos(net):
    a, b = _par(net)
    # 3 passos A->B + 2 B->A = 5 (el mínim): mediana dels 5
    base = _dies({"2026-12-09": [(8, a, b, 60), (8, a, b, 120), (8, a, b, 180), (8, b, a, 0), (8, b, a, 240)]})
    r = calor.segments(8, "tots", net=net, dies_cache=base)
    s = next(x for x in r["segments"] if (x["a"], x["b"]) == (a, b))
    assert s["n"] == 5 and s["mediana_s"] == 120 and s["p90_s"] is not None
    # amb 4 passos, sense color
    poc = _dies({"2026-12-09": [(8, a, b, 60), (8, a, b, 120), (8, b, a, 0), (8, b, a, 240)]})
    s = next(x for x in calor.segments(8, "tots", net=net, dies_cache=poc)["segments"] if (x["a"], x["b"]) == (a, b))
    assert s["n"] == 4 and s["mediana_s"] is None


def test_torna_tots_els_trams_de_la_xarxa_encara_que_no_tinguen_dades(net):
    r = calor.segments(8, "tots", net=net, dies_cache={})
    trams = {(min(a, b), max(a, b)) for a, b in calor.pasos.pares(net)}
    assert {(s["a"], s["b"]) for s in r["segments"]} == trams
    assert all(s["mediana_s"] is None for s in r["segments"]) and r["dies"] == []


def test_la_franja_son_dues_hores_i_dona_la_volta_a_mitjanit(net):
    a, b = _par(net)
    f = [(h, a, b, 100 + h) for h in (21, 22, 23, 0, 1) for _ in range(5)]
    base = _dies({"2026-12-09": f})
    got = lambda fr: next(x for x in calor.segments(fr, "tots", net=net, dies_cache=base)["segments"] if (x["a"], x["b"]) == (a, b))
    assert calor.segments(22, "tots", net=net, dies_cache=base)["hores"] == [22, 23]
    assert got(22)["n"] == 10 and got(22)["mediana_s"] in (122, 123)        # només hores 22 i 23
    assert calor.segments(0, "tots", net=net, dies_cache=base)["hores"] == [0, 1]
    assert got(0)["n"] == 10                                                # hores 0 i 1
    assert calor.segments(23, "tots", net=net, dies_cache=base)["hores"] == [0, 23]   # 23–01: dona la volta
    assert got(23)["n"] == 10


def test_filtra_laborables_i_caps_de_setmana(net):
    a, b = _par(net)
    lab, cap = "2026-12-11", "2026-12-12"     # divendres, dissabte
    assert dt.date.fromisoformat(lab).weekday() == 4 and dt.date.fromisoformat(cap).weekday() == 5
    base = _dies({lab: [(8, a, b, 300)] * 5, cap: [(8, a, b, -60)] * 5})
    pick = lambda t: next(x for x in calor.segments(8, t, net=net, dies_cache=base)["segments"] if (x["a"], x["b"]) == (a, b))
    assert pick("laborables")["mediana_s"] == 300 and pick("laborables")["n"] == 5
    assert pick("festius")["mediana_s"] == -60
    assert pick("tots")["n"] == 10


# ------------------------------------------------------------------ endpoints
@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(calor, "arrenca", lambda: None)     # sense fils ni BD
    return TestClient(app, headers={"X-Forwarded-For": "192.168.1.50"})


def test_endpoint_serveix_mentre_esta_disponible(impl, client):
    impl.write_text(str(int(__import__("time").time()) - 3600))      # implantat fa 1 h
    assert client.get("/api/calor/estat").json()["disponible"] is True
    r = client.get("/api/calor?franja=8&dies=laborables")
    assert r.status_code == 200 and "segments" in r.json() and r.json()["franja"] == 8


def test_endpoint_torna_410_passades_les_72_hores(impl, client):
    impl.write_text(str(int(__import__("time").time()) - 72 * 3600 - 5))
    e = client.get("/api/calor/estat").json()
    assert e["disponible"] is False and e["resten_s"] == 0
    r = client.get("/api/calor?franja=8")
    assert r.status_code == 410 and "segments" not in r.json()


def test_parametres_invalids_son_400(impl, client):
    impl.write_text(str(int(__import__("time").time())))
    assert client.get("/api/calor?franja=99").status_code == 400
    assert client.get("/api/calor?franja=8&dies=mai").status_code == 400
