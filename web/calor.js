/* CALOR — mapa de calor dels RETARDS per tram i franja horària (13/12/2026).
 *
 * PROVA DE 72 HORES: el servidor (backend/calor.py) només la serveix durant 72 h des de la implantació.
 * El botó només existeix mentre /api/calor/estat diga «disponible» i desapareix sol quan s'acaba el temps
 * (ací mateix, amb un temporitzador, i el servidor ja no serveix les dades: 410). Per a retirar-ho del tot:
 * esborrar este fitxer, el botó #btn-calor i el panell #calor-panell d'index.html, i el CSS «calor».
 *
 * Cada tram entre dues estacions es pinta amb el color de la mediana del retard dels passos reals de la franja
 * (blau = avançat, verd = puntual, groc→roig = retard). Un tram amb massa pocs passos es pinta en gris.
 */
(() => {
  const btn = document.getElementById("btn-calor");
  const panell = document.getElementById("calor-panell");
  if (!btn || !panell) return;

  const selFranja = document.getElementById("calor-franja");
  const selDies = document.getElementById("calor-dies");
  const info = document.getElementById("calor-info");
  let actiu = false, capa = null, fiMs = null, temporitzador = null, peticio = 0;

  // ---- escala de colors: segons de retard (negatiu = avançat) -> color
  const PARADES = [[-120, [37, 99, 235]], [-40, [56, 189, 248]], [20, [34, 197, 94]],
                   [90, [250, 204, 21]], [180, [249, 115, 22]], [300, [220, 38, 38]]];
  function colorCalor(s) {
    if (s <= PARADES[0][0]) return "rgb(" + PARADES[0][1].join(",") + ")";
    for (let i = 1; i < PARADES.length; i++) {
      if (s <= PARADES[i][0]) {
        const [s0, c0] = PARADES[i - 1], [s1, c1] = PARADES[i];
        const t = (s - s0) / (s1 - s0);
        return "rgb(" + c0.map((v, k) => Math.round(v + (c1[k] - v) * t)).join(",") + ")";
      }
    }
    return "rgb(" + PARADES[PARADES.length - 1][1].join(",") + ")";
  }
  const fmtMin = (s) => (s > 0 ? "+" : s < 0 ? "−" : "") + (Math.abs(s) / 60).toFixed(1).replace(".", ",") + " min";
  const dosDigits = (n) => String(n).padStart(2, "0");

  // ---- franges de 2 h (el servei va de les 4 a la 1 de la matinada)
  const FRANGES = [4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 0];
  selFranja.innerHTML = FRANGES.map((h) => `<option value="${h}">${dosDigits(h)}–${dosDigits((h + 2) % 24)} h</option>`).join("");

  function franjaAra() {
    const h = Math.floor(new Date().getHours() / 2) * 2;
    return FRANGES.includes(h) ? h : 4;              // 2–4 h: no hi ha servei
  }

  // ---- dibuix
  function paneCalor() {
    if (!map.getPane("calorPane")) {                 // damunt de les vies (400) i davall dels trens (600)
      const p = map.createPane("calorPane");
      p.style.zIndex = 450;
    }
  }
  function tracat(s) {
    for (const lid of s.lineas || []) {
      const pts = typeof subTracat === "function" ? subTracat(lid, s.nomA, s.nomB, porNomGlobal) : null;
      if (pts && pts.length >= 2) return pts;
    }
    const a = porNomGlobal[s.nomA], b = porNomGlobal[s.nomB];       // sense traçat: línia recta entre estacions
    return a && b ? [[a.lat, a.lng], [b.lat, b.lng]] : null;
  }
  function pinta(d) {
    esborra();
    paneCalor();
    capa = L.layerGroup().addTo(map);
    let amb = 0;
    for (const s of d.segments) {
      const pts = tracat(s);
      if (!pts) continue;
      const te = s.mediana_s != null;
      if (te) amb++;
      const l = L.polyline(pts, te
        ? { color: colorCalor(s.mediana_s), weight: 9, opacity: 0.95, lineCap: "round", pane: "calorPane" }
        : { color: "#6b7280", weight: 5, opacity: 0.55, dashArray: "2 8", lineCap: "round", pane: "calorPane" });
      l.bindTooltip(te
        ? `${s.nomA} ↔ ${s.nomB}<br><b>${fmtMin(s.mediana_s)}</b> de mediana · p90 ${fmtMin(s.p90_s)}<br>${s.n} passos`
        : `${s.nomA} ↔ ${s.nomB}<br>massa pocs passos (${s.n}) en esta franja`, { sticky: true });
      l.addTo(capa);
    }
    const dies = d.dies || [];
    info.textContent = d.calculant
      ? "calculant dades…"
      : `${d.n_passos} passos · ${dies.length} dies (${amb} trams amb dades)`;
  }
  function esborra() { if (capa) { map.removeLayer(capa); capa = null; } }

  async function carrega() {
    const mia = ++peticio;
    info.textContent = "carregant…";
    try {
      const r = await fetch(`${API}api/calor?franja=${selFranja.value}&dies=${selDies.value}&_=${Date.now()}`, { cache: "no-store" });
      if (r.status === 410) { acaba(); return; }
      const d = await r.json();
      if (mia !== peticio || !actiu) return;           // una petició més nova (o s'ha apagat) mana
      pinta(d);
      if (d.calculant) setTimeout(() => { if (actiu && mia === peticio) carrega(); }, 6000);   // el servidor encara calcula
    } catch (e) {
      info.textContent = "no s'ha pogut carregar";
    }
  }

  // ---- encesa / apagada (toggle)
  function encen() {
    actiu = true;
    btn.setAttribute("aria-pressed", "true");
    btn.classList.add("on");
    panell.hidden = false;
    carrega();
  }
  function apaga() {
    actiu = false;
    peticio++;
    btn.setAttribute("aria-pressed", "false");
    btn.classList.remove("on");
    panell.hidden = true;
    esborra();
  }
  btn.addEventListener("click", () => (actiu ? apaga() : encen()));
  selFranja.addEventListener("change", () => actiu && carrega());
  selDies.addEventListener("change", () => actiu && carrega());
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && actiu) apaga(); });

  // ---- caducitat: passades les 72 h el botó desapareix sol
  function acaba() {
    apaga();
    btn.hidden = true;
    panell.hidden = true;
    clearTimeout(temporitzador);
    clearInterval(verifica);
  }
  async function mira() {
    try {
      const e = await (await fetch(`${API}api/calor/estat?_=${Date.now()}`, { cache: "no-store" })).json();
      if (!e.disponible) { acaba(); return; }
      fiMs = Date.now() + e.resten_s * 1000;           // relatiu al rellotge del servidor (el del client pot anar desfasat)
      btn.hidden = false;
      clearTimeout(temporitzador);
      temporitzador = setTimeout(acaba, Math.min(fiMs - Date.now() + 500, 2 ** 31 - 1));
    } catch (e) { /* sense xarxa: es manté el que hi havia */ }
  }
  const verifica = setInterval(mira, 5 * 60 * 1000);   // per si el servidor retira la funció abans d'hora
  selFranja.value = String(franjaAra());
  selDies.value = [0, 6].includes(new Date().getDay()) ? "festius" : "laborables";
  mira();
})();
