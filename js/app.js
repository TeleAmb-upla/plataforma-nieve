/* Nieve Chile · visor. Datos: window.PLAT, SERIES, BASINS_GEO, VAL (carpeta data/). */
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const MES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
const MESL = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
const mlab = ym => ym ? `${MES[+ym.slice(5) - 1]} ${ym.slice(0, 4)}` : '—';
const mlong = ym => ym ? `${MESL[+ym.slice(5) - 1]} ${ym.slice(0, 4)}` : '—';
const fmt = (v, d = 1) => v == null || !isFinite(v) ? '—' : (+v).toLocaleString('es-CL', {minimumFractionDigits: d, maximumFractionDigits: d});
const S = SERIES, P = PLAT, PR = P.products;
const MIDX = Object.fromEntries(S.months.map((m, i) => [m, i]));
const BYCODE = Object.fromEntries(P.basins.map(b => [b.code, b]));
const BYID = Object.fromEntries(P.basins.map(b => [b.id, b]));
const SIX = P.basins.filter(b => b.six).map(b => b.code);
const SIXCOL = ['#003050', '#c8622e', '#3f8f5a', '#8a3b6e', '#20a0b4', '#b08a1e'];
const state = {prod: 'viirs', ym: null, basin: null, tab: 'resumen', base: 'light', opac: .85, outline: true, speed: 450};
const INFO = {
  viirs: {title: 'Cobertura de nieve · VIIRS', res: '375 m', sat: 'Suomi-NPP y NOAA-20', area: 'Todo Chile (46 cuencas)',
    desc: 'Porcentaje de días del mes en que cada lugar estuvo cubierto de nieve, observado desde satélite.'},
  modis: {title: 'Cobertura de nieve · MODIS', res: '500 m', sat: 'Terra y Aqua', area: 'Todo Chile (46 cuencas)',
    desc: 'Porcentaje de días del mes en que cada lugar estuvo cubierto de nieve. Es la serie más larga, desde el año 2000.'},
  s2: {title: 'Cobertura de nieve · Sentinel-2', res: '20 m', sat: 'Sentinel-2', area: '6 cuencas de alta resolución',
    desc: 'Cobertura de nieve con mucho más detalle espacial, en las seis cuencas de estudio.'},
  hls: {title: 'Cobertura de nieve · HLSS30', res: '30 m', sat: 'Landsat y Sentinel-2 armonizados', area: '6 cuencas de alta resolución',
    desc: 'Cobertura de nieve combinando Landsat y Sentinel-2, en las seis cuencas de estudio.'},
  swe: {title: 'Agua en la nieve (SWE)', res: '10 m (mostrado a 100 m)', sat: 'Sentinel-1, VIIRS y ERA5', area: '6 cuencas de alta resolución',
    desc: 'Cuánta agua hay guardada en la nieve: los milímetros de agua que se liberarían si toda la nieve se derritiera. El mapa muestra SWE desde 5 mm.'}
};

/* ------------------------------------------------------------ utilidades de tiempo */
function productBasins(p) {
  if (PR[p].scope === 'all') return P.basins;
  const ly = P.layers[p] || {};
  return P.basins.filter(b => ly[b.code] && ly[b.code].months && ly[b.code].months.length);
}
function basinAllowed(code) {
  return productBasins(state.prod).some(b => b.code === code);
}
function fillBasinSel() {
  const list = productBasins(state.prod);
  if (state.basin && !list.some(b => b.code === state.basin)) state.basin = null;
  const sel = $('#basinSel');
  sel.innerHTML = '<option value="">Todas</option>' + list.map(b => `<option value="${b.code}">${b.name}${b.six ? ' · 10 m' : ''}</option>`).join('');
  sel.value = state.basin || '';
}
function months(p) {
  if (p === 'swe') return PR.swe.months;   // rango publicado, segun pipeline/actualizar.py
  if (PR[p].scope !== 'all' && state.basin && P.layers[p] && P.layers[p][state.basin]) return P.layers[p][state.basin].months;
  return PR[p].months;
}
function dataMonths(p) {
  const ly = P.layers[p] || {};
  const codes = state.basin ? [state.basin] : Object.keys(ly);
  const s = new Set();
  codes.forEach(c => ((ly[c] && ly[c].months) || []).forEach(m => s.add(m)));
  return s;
}
function nearest(list, ym) {
  if (!list.length) return null;
  const t = MIDX[ym]; let best = list[0], d = 1e9;
  for (const m of list) { const k = Math.abs(MIDX[m] - t); if (k < d) { d = k; best = m; } }
  return best;
}
function parseHash() {
  const h = new URLSearchParams(location.hash.slice(1));
  if (PR[h.get('p')]) state.prod = h.get('p');
  if (h.get('m')) state.ym = h.get('m');
  if (BYCODE[h.get('b')]) state.basin = h.get('b');
  if (['resumen', 'cuenca', 'valid'].includes(h.get('t'))) state.tab = h.get('t');
  if (['light', 'sat'].includes(h.get('base'))) state.base = h.get('base');
}
function writeHash() {
  const h = new URLSearchParams({p: state.prod, m: state.ym, t: state.tab, base: state.base});
  if (state.basin) h.set('b', state.basin);
  history.replaceState(null, '', '#' + h);
}

/* ------------------------------------------------------------ mapa */
const map = L.map('map', {zoomControl: true, minZoom: 4, maxZoom: 16, attributionControl: true, zoomSnap: .25});
map.createPane('labels'); map.getPane('labels').style.zIndex = 450; map.getPane('labels').style.pointerEvents = 'none';
map.createPane('rasters'); map.getPane('rasters').style.zIndex = 300;
const CHILE_B = [[-55.5, -75.8], [-18, -66.5]];
let baseLayer, labelLayer, basinLayer, overlays = [], token = 0;
function setBase(b) {
  state.base = b;
  [baseLayer, labelLayer].forEach(l => l && map.removeLayer(l));
  const E = 'https://server.arcgisonline.com/ArcGIS/rest/services/', att = 'Esri, HERE, Garmin, © OpenStreetMap';
  const T = (path, o) => L.tileLayer(E + path + '/MapServer/tile/{z}/{y}/{x}', Object.assign({attribution: att, maxNativeZoom: 16, maxZoom: 18}, o));
  if (b === 'sat') {
    baseLayer = T('World_Imagery', {maxNativeZoom: 17});
    labelLayer = T('Canvas/World_Dark_Gray_Reference', {pane: 'labels', attribution: ''});
  } else {
    baseLayer = T('Canvas/World_Light_Gray_Base');
    labelLayer = T('Canvas/World_Light_Gray_Reference', {pane: 'labels', attribution: ''});
  }
  baseLayer.addTo(map).bringToBack(); labelLayer.addTo(map);
  $$('#baseSeg button').forEach(x => x.classList.toggle('on', x.dataset.base === b));
  restyleBasins();
}
function basinStyle(code) {
  const sel = state.basin === code, six = BYCODE[code].six;
  const sat = state.base === 'sat';
  if (!basinAllowed(code)) return {color: sat ? '#d5d5d5' : '#c4beb6', weight: 0.6, opacity: 0.45, fillOpacity: 0, dashArray: null};
  return {
    color: sel ? '#c8622e' : sat ? '#ffffff' : six ? '#003050' : '#4a5560',
    weight: sel ? 2.6 : six ? 1.5 : .7, opacity: state.outline || sel ? (sel ? 1 : six ? .95 : .6) : 0,
    dashArray: six && !sel ? '4 3' : null, fillOpacity: 0
  };
}
function restyleBasins() { if (basinLayer) basinLayer.setStyle(f => basinStyle(f.properties.code)); }
function initBasins() {
  basinLayer = L.geoJSON(BASINS_GEO, {
    style: f => basinStyle(f.properties.code),
    onEachFeature: (f, l) => {
      l.on('click', () => { if (basinAllowed(f.properties.code)) selectBasin(f.properties.code, true); });
      l.on('mouseover', () => { if (!basinAllowed(f.properties.code)) return; hoverCode = f.properties.code; showReadout(); });
      l.on('mouseout', () => { hoverCode = null; showReadout(); });
    }
  }).addTo(map);
}

/* capas raster: se precargan y luego se intercambian (sin parpadeo) */
const LITE = new Set(['s2', 'hls', 'swe']);
// GitHub Pages bloquea la IP si se piden muchas imágenes grandes seguidas: en «Todas» y al reproducir se usa la versión liviana
function layerUrl(p, c, ym) {
  const lite = LITE.has(p) && (!state.basin || timer);
  return `layers/${p}/${lite ? 'lite/' : ''}${c}_${ym}.webp?v=${encodeURIComponent(P.generado || '')}`;
}
function layerList(ym = state.ym) {
  const p = state.prod;
  let entries = Object.entries(P.layers[p] || {}).filter(([, ly]) => ly.months.includes(ym));
  if (state.basin) entries = entries.filter(([c]) => c === state.basin);   // una cuenca: solo su imagen
  if (entries.length) return entries.map(([c, ly]) => ({url: layerUrl(p, c, ym), b: ly.bounds, code: c}));
  if (PR[p].scope === 'all' && months(p).includes(ym)) return [{url: `layers/${p}/${ym}.webp?v=${encodeURIComponent(P.generado || '')}`, b: P.bounds, code: null}];
  return [];
}
let layersReady = Promise.resolve();
function updateLayers() {
  let ready;
  layersReady = new Promise(r => { ready = r; });
  const my = ++token, specs = layerList();
  const em = $('#mapEmpty');
  em.hidden = specs.length > 0;
  if (!specs.length) {
    const b = state.basin && BYCODE[state.basin];
    em.innerHTML = `<b>Sin mapa para ${mlong(state.ym)}</b>Todavía no hay ${state.prod === 'swe' ? 'SWE' : 'datos'}${b ? ' de ' + b.name : ''} para este mes. Los meses en celeste de la línea de tiempo sí tienen mapa.`;
  }
  let left = specs.length;
  const done = [];
  const swap = () => {
    ready();
    if (my !== token) return;
    overlays.forEach(o => map.removeLayer(o.ov));
    overlays = done.map(d => ({...d, ov: L.imageOverlay(d.img.src, d.b, {opacity: state.opac, pane: 'rasters', className: 'ras'}).addTo(map)}));
    if (basinLayer) basinLayer.bringToFront();
  };
  if (!left) { swap(); return; }
  specs.forEach(s => {
    const img = new Image();
    img.onload = img.onerror = ev => { if (ev.type === 'load') done.push({...s, img}); if (--left === 0) swap(); };
    img.src = s.url;
  });
  // durante la reproducción se precarga solo el mes siguiente
  if (timer) {
    const L2 = navList(), i = L2.indexOf(state.ym);
    if (i >= 0 && i < L2.length - 1) layerList(L2[i + 1]).forEach(s => { new Image().src = s.url; });
  }
}
map.on('zoomend', () => $('#map').classList.toggle('px', map.getZoom() >= 9));

/* ------------------------------------------------------------ lectura del valor bajo el cursor */
let hoverCode = null, lastLL = null;
const cv = document.createElement('canvas'); cv.width = cv.height = 1;
const cx = cv.getContext('2d', {willReadFrequently: true});
let palRGB = {};
function palOf(p) {
  if (!palRGB[p]) palRGB[p] = PR[p].pal.map(s => s.match(/[\d.]+/g).map(Number));
  return palRGB[p];
}
function valueAt(ll) {
  for (const o of overlays) {
    const [[s, w], [n, e]] = o.b;
    if (ll.lat < s || ll.lat > n || ll.lng < w || ll.lng > e) continue;
    const im = o.img;
    const x = Math.min(im.naturalWidth - 1, Math.floor((ll.lng - w) / (e - w) * im.naturalWidth));
    const y = Math.min(im.naturalHeight - 1, Math.floor((n - ll.lat) / (n - s) * im.naturalHeight));
    try {
      cx.clearRect(0, 0, 1, 1); cx.drawImage(im, x, y, 1, 1, 0, 0, 1, 1);
      const d = cx.getImageData(0, 0, 1, 1).data;
      if (d[3] < 5) return {none: true};
      const pal = palOf(state.prod); let bi = 0, bd = 1e9;
      pal.forEach((c, i) => { const k = (c[0] - d[0]) ** 2 + (c[1] - d[1]) ** 2 + (c[2] - d[2]) ** 2; if (k < bd) { bd = k; bi = i; } });
      const t = bi / (pal.length - 1), pr = PR[state.prod];
      return {v: pr.vmax * (pr.scale === 'sqrt' ? t * t : t)};
    } catch (err) { return {blocked: true}; }
  }
  return null;
}
function showReadout() {
  const pr = PR[state.prod];
  let txt = '—';
  if (lastLL) {
    const r = valueAt(lastLL);
    if (r && r.v != null) txt = (state.prod === 'swe' ? '≈ ' : '≈ ') + fmt(r.v, 0) + ' ' + pr.unit;
    else if (r && r.none) txt = 'fuera de la cuenca';
    else if (r && r.blocked) txt = 'abrir con servidor local';
  }
  $('#roVal').textContent = txt;
  const b = hoverCode && BYCODE[hoverCode];
  $('#roBasin').textContent = b ? b.name : '';
}
map.on('mousemove', e => { lastLL = e.latlng; showReadout(); });
map.on('mouseout', () => { lastLL = null; showReadout(); });

/* ------------------------------------------------------------ linea de tiempo */
const tl = $('#tl'), tctx = tl.getContext('2d');
let tlGeom = null;
const TL = {on: '#20b0c0', off: '#dfe6ea', cur: '#003050', txt: '#5d7180', yr: '#0f2a3d'};
let tlHover = null;
function rrect(x, y, w, h, r) {
  if (!(w > 0 && h > 0)) return;
  r = Math.max(0, Math.min(r, w / 2, h / 2));
  tctx.beginPath(); tctx.moveTo(x + r, y); tctx.arcTo(x + w, y, x + w, y + h, r); tctx.arcTo(x + w, y + h, x, y + h, r);
  tctx.arcTo(x, y + h, x, y, r); tctx.arcTo(x, y, x + w, y, r); tctx.closePath(); tctx.fill();
}
function drawTimeline() {
  const dpr = window.devicePixelRatio || 1, W = tl.clientWidth, H = tl.clientHeight;
  tl.width = W * dpr; tl.height = H * dpr; tctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  tctx.clearRect(0, 0, W, H);
  const L = months(state.prod);
  if (!L.length || W < 20 || H < 24) return;
  const i0 = MIDX[L[0]], i1 = MIDX[L[L.length - 1]], n = i1 - i0 + 1, pad = 2;
  const step = (W - pad * 2) / n, labH = 16, barTop = 6, barH = H - labH - barTop - 2;
  tlGeom = {i0, i1, n, pad, step};
  const have = dataMonths(state.prod), gap = step > 6 ? 2 : step > 2.5 ? 1 : 0, bw = Math.max(step - gap, .8);
  for (let k = 0; k < n; k++) {
    const ym = S.months[i0 + k], x = pad + k * step, cur = ym === state.ym, ok = have.has(ym);
    tctx.fillStyle = cur ? TL.cur : ok ? TL.on : TL.off;
    tctx.globalAlpha = cur || k === tlHover ? 1 : ok ? .75 : 1;
    const h = cur ? barH + 4 : ok ? barH : barH * .45;
    rrect(x, barTop + barH - h + (cur ? -2 : 0), bw, h, step > 6 ? 3 : 1);
  }
  tctx.globalAlpha = 1;
  tctx.font = '11px "Segoe UI", sans-serif'; tctx.textBaseline = 'top';
  const yrs = [...new Set(S.months.slice(i0, i1 + 1).map(m => m.slice(0, 4)))];
  const yW = 34, every = Math.max(1, Math.ceil(yrs.length * yW / Math.max(W - 20, 1)));
  const ly = H - labH + 2;
  if (step >= 14) {                                         // pocos meses: inicial de cada mes y año en enero
    for (let k = 0; k < n; k++) {
      const ym = S.months[i0 + k], x = k === 0 ? pad : pad + k * step + bw / 2;
      tctx.textAlign = k === 0 ? 'left' : 'center'; tctx.fillStyle = ym === state.ym ? TL.cur : TL.txt;
      tctx.fillText(ym.endsWith('-01') || k === 0 ? ym.slice(0, 4) : MES[+ym.slice(5) - 1][0].toUpperCase(), x, ly);
    }
  } else {
    yrs.forEach((y, j) => {
      if (j % every) return;
      const k = Math.max(S.months.indexOf(y + '-01') - i0, 0), x = pad + k * step;
      if (x + 3 + tctx.measureText(y).width > W) return;
      tctx.fillStyle = TL.off; tctx.fillRect(x, ly - 2, 1, labH);
      tctx.textAlign = 'left'; tctx.fillStyle = TL.yr; tctx.fillText(y, x + 3, ly);
    });
  }
  tctx.textAlign = 'left';
}
function tlIndex(ev) {
  const r = tl.getBoundingClientRect(), k = Math.floor((ev.clientX - r.left - tlGeom.pad) / tlGeom.step);
  return Math.min(tlGeom.n - 1, Math.max(0, k));
}
function tlPick(ev) {
  if (!tlGeom) return;
  setMonth(S.months[tlGeom.i0 + tlIndex(ev)]);
}
function tlTip(ev) {
  const tip = $('#tlTip');
  if (!tlGeom || !ev) { tip.hidden = true; tlHover = null; drawTimeline(); return; }
  const k = tlIndex(ev), ym = S.months[tlGeom.i0 + k];
  tlHover = k;
  tip.textContent = mlong(ym) + (dataMonths(state.prod).has(ym) ? '' : ' · sin mapa');
  tip.style.left = (tlGeom.pad + (k + .5) * tlGeom.step) + 'px'; tip.hidden = false;
  drawTimeline();
}
tl.addEventListener('pointerdown', ev => { stopPlay(); tl.setPointerCapture(ev.pointerId); tlPick(ev); tl.onpointermove = e => { tlPick(e); tlTip(e); }; });
tl.addEventListener('pointerup', () => { tl.onpointermove = null; });
tl.addEventListener('pointermove', ev => { if (!tl.onpointermove) tlTip(ev); });
tl.addEventListener('pointerleave', () => tlTip(null));
function navList() {                                         // se recorre solo lo que tiene mapa
  const have = dataMonths(state.prod), L = months(state.prod);
  const l = have.size ? L.filter(m => have.has(m)) : L;
  return l.length ? l : L;
}
function step(d) {
  const L = navList(), i = L.indexOf(state.ym), t = MIDX[state.ym];
  const next = i >= 0 ? L[i + d] : d > 0 ? L.find(m => MIDX[m] > t) : [...L].reverse().find(m => MIDX[m] < t);
  if (!next) return false;
  setMonth(next); return true;
}
let timer = null;
function stopPlay() {
  if (!timer) return;
  clearTimeout(timer); timer = null;
  const b = $('#btnPlay'); b.classList.remove('on'); b.title = 'Reproducir los meses en secuencia (barra espaciadora)'; b.setAttribute('aria-label', 'Reproducir');
  if (state.basin && LITE.has(state.prod)) updateLayers();   // al pausar, la cuenca vuelve a resolución completa
}
function startPlay() {
  const L = navList();
  timer = -1;
  if (L.indexOf(state.ym) >= L.length - 1) setMonth(L[0]);
  const b = $('#btnPlay'); b.classList.add('on'); b.title = 'Pausar (barra espaciadora)'; b.setAttribute('aria-label', 'Pausar');
  const tick = () => {                                      // avanza solo cuando el mes actual ya se dibujó
    if (!timer) return;
    if (!step(1)) { stopPlay(); return; }
    Promise.race([layersReady, new Promise(r => setTimeout(r, 5000))])
      .then(() => { if (timer) timer = setTimeout(tick, state.speed); });
  };
  timer = setTimeout(tick, state.speed);
}
function togglePlay() { if (timer) stopPlay(); else startPlay(); }
const SPEEDS = [[900, 'lenta'], [450, 'normal'], [180, 'rápida']];
function cycleSpeed() {
  const k = (SPEEDS.findIndex(s => s[0] === state.speed) + 1) % SPEEDS.length;
  state.speed = SPEEDS[k][0];
  $('#btnSpeed').innerHTML = `Velocidad: <b>${SPEEDS[k][1]}</b>`;
  if (timer) { stopPlay(); startPlay(); }
}

/* ------------------------------------------------------------ estado -> vista */
function setMonth(ym) { state.ym = ym; refreshMonth(); }
function setProd(p) {
  state.prod = p;
  fillBasinSel();
  const L = months(p); state.ym = L.includes(state.ym) ? state.ym : nearest(L, state.ym || L[L.length - 1]);
  const have = dataMonths(p);
  if (have.size && !have.has(state.ym)) state.ym = nearest([...have], state.ym);
  $$('#prodTabs button').forEach(b => b.classList.toggle('on', b.dataset.p === p));
  const inf = INFO[p] || {title: PR[p].label, desc: ''}, L2 = months(p);
  $('#prodTitle').textContent = inf.title;
  $('#prodDesc').textContent = inf.desc;
  $('#prodFacts').innerHTML = `<dl class="facts"><dt>Período</dt><dd>${mlab(L2[0])} – ${mlab(L2[L2.length - 1])}</dd>
    <dt>Detalle</dt><dd>${inf.res || ''}</dd><dt>Área</dt><dd>${inf.area || ''}</dd><dt>Fuente</dt><dd>${inf.sat || ''}</dd></dl>`;
  $('#legTitle').textContent = (p === 'swe' ? 'Agua en la nieve' : 'Cobertura de nieve') + ' (' + PR[p].unit + ')';
  $('#legNote').textContent = (p === 'viirs' || p === 'modis') ? 'Gris: sin nieve. Sin color: fuera de las cuencas.' : (p === 'swe' ? 'Sin color: fuera de la cuenca, sin dato o SWE menor a 5 mm.' : 'Sin color: fuera de la cuenca o sin dato.');
  buildLegend(); restyleBasins(); refreshMonth(true);
}
function selectBasin(code, zoom) {
  state.basin = code; $('#basinSel').value = code || '';
  const L = months(state.prod);
  if (L.length && !L.includes(state.ym)) state.ym = nearest(L, state.ym);   // SWE/HLSS30: solo los meses de esa cuenca
  restyleBasins();
  if (code && zoom) {
    const g = basinLayer.getLayers().find(l => l.feature.properties.code === code);
    if (g) map.fitBounds(g.getBounds(), {padding: [30, 30], maxZoom: 11});
  }
  if (code && state.tab === 'resumen') state.tab = 'cuenca';
  refreshMonth(true);
}
function syncTabs() { $$('#tabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === state.tab)); }
function refreshMonth(full) {
  $('#monthLabel').textContent = mlong(state.ym);
  const b = state.basin && BYCODE[state.basin];
  $('#mapBadge').innerHTML = `<b>${mlong(state.ym)}</b><span>${(INFO[state.prod] || {}).title || PR[state.prod].label}${b ? ' · ' + b.name : ''}</span>`;
  drawTimeline(); updateLayers(); writeHash();
  if (full) renderPanel(); else updatePanelMonth();
}

function buildLegend() {
  const pr = PR[state.prod];
  $('#legBar').innerHTML = pr.pal.map(c => `<i style="background:${c}"></i>`).join('');
  const ticks = pr.scale === 'sqrt' ? [0, 25, 100, 200, 400, 800] : [0, 25, 50, 75, 100];
  $('#legTicks').innerHTML = ticks.map(v => `<span style="left:${100 * (pr.scale === 'sqrt' ? Math.sqrt(v / pr.vmax) : v / pr.vmax)}%">${v}</span>`).join('');
}

/* ------------------------------------------------------------ paneles */
Chart.defaults.font.family = '"Segoe UI", system-ui, sans-serif';
Chart.defaults.font.size = 11; Chart.defaults.color = '#5d7180'; Chart.defaults.borderColor = '#e6edf1';
let charts = [];
const markPlugin = {
  id: 'mark', afterDatasetsDraw(c) {
    const i = c.$labels && c.$labels.indexOf(state.ym); if (i == null || i < 0) return;
    const x = c.scales.x.getPixelForValue(i), a = c.chartArea, g = c.ctx;
    g.save(); g.strokeStyle = '#1e2730'; g.lineWidth = 1; g.setLineDash([3, 3]); g.beginPath(); g.moveTo(x, a.top); g.lineTo(x, a.bottom); g.stroke(); g.restore();
  }
};
function mkChart(el, labels, sets, o = {}) {
  const base = sets.some(s => !s.dash) ? sets.filter(s => !s.dash) : sets;   // la climatologia no alarga el eje
  const idx = o.full ? [] : base.flatMap(s => s.data.map((v, i) => v == null ? null : i)).filter(i => i != null);
  const a = idx.length ? Math.max(0, Math.min(...idx) - 1) : 0, b = idx.length ? Math.min(labels.length - 1, Math.max(...idx) + 1) : labels.length - 1;
  const lab = labels.slice(a, b + 1), yrs = new Set(lab.map(m => m.slice(0, 4))), ev = Math.max(1, Math.ceil(yrs.size / 6));
  const sparse = sets.every(s => s.data.filter(v => v != null).length < 40);
  const ch = new Chart(el, {
    type: 'line',
    data: {labels: lab, datasets: sets.map(s => ({data: s.data.slice(a, b + 1), label: s.label, borderColor: s.color, backgroundColor: s.color, borderWidth: s.dash ? 1.2 : 1.6,
      borderDash: s.dash ? [4, 3] : [], pointRadius: sparse && !s.dash ? 2.2 : 0, pointHoverRadius: 3, tension: 0, spanGaps: sparse ? false : 2, fill: false}))},
    options: {
      animation: false, maintainAspectRatio: false, interaction: {mode: 'index', intersect: false},
      plugins: {legend: {display: sets.length > 1, labels: {boxWidth: 10, boxHeight: 2, usePointStyle: false}}, tooltip: {
        callbacks: {title: i => mlab(i[0].label), label: i => ` ${i.dataset.label}: ${fmt(i.parsed.y, o.d ?? 1)} ${o.unit || ''}`}}},
      scales: {
        x: {grid: {display: false}, ticks: {autoSkip: false, maxRotation: 0, callback(v) { const m = this.getLabelForValue(v); return m.endsWith('-01') && (+m.slice(0, 4)) % ev === 0 ? m.slice(0, 4) : ''; }}},
        y: {min: o.min, max: o.max, ticks: {maxTicksLimit: 5}, title: {display: !!o.unit, text: o.unit || ''}}
      },
      onClick: (e, els) => { if (els.length) { const ym = ch.data.labels[els[0].index]; if (months(state.prod).includes(ym)) setMonth(ym); else setMonth(nearest(months(state.prod), ym)); } }
    },
    plugins: [markPlugin]
  });
  ch.$labels = lab; charts.push(ch); return ch;
}
function clearPanel() { charts.forEach(c => c.destroy()); charts = []; }
function chartBox(id, cap) { return `<div class="cap">${cap}</div><div class="chart"><canvas id="${id}"></canvas></div>`; }

const monthIdx = ym => MIDX[ym];
function climOf(arr, ym) { return arr && arr.mean ? arr.mean[+ym.slice(5) - 1] : null; }
function sensKpi(series, clim, ym) {
  const i = monthIdx(ym), sci = series.sci[i], cci = series.cci[i], cm = climOf(clim, ym);
  const an = sci != null && cm != null ? sci - cm : null;
  return `<div class="kpis"><div class="kpi"><b>${fmt(sci)} %</b><small>Cobertura de nieve</small></div>
    <div class="kpi"><b class="${an > 0 ? 'up' : 'down'}">${an == null ? '—' : (an > 0 ? '+' : '') + fmt(an)}</b><small>vs. promedio, pp</small></div>
    <div class="kpi"><b>${fmt(cci, 0)} %</b><small>Nubosidad</small></div></div>`;
}
function climSet(clim, color = '#9aa3ad') {
  return {label: 'Promedio histórico', color, dash: true, data: S.months.map(m => climOf(clim, m))};
}

function renderPanel() {
  clearPanel(); syncTabs();
  const el = $('#panel');
  if (state.tab === 'valid') return renderValid(el);
  if (state.tab === 'cuenca') return renderCuenca(el);
  renderResumen(el);
}
function updatePanelMonth() {
  if (state.tab === 'valid') return;
  const k = $('#kpiBox'); if (k) k.innerHTML = state.tab === 'cuenca' ? cuencaKpis() : resumenKpis();
  const r = $('#rankBox'); if (r) r.innerHTML = rankHtml();
  charts.forEach(c => c.draw());
}

/* --- resumen (todas las cuencas / 6 cuencas) */
function resumenKpis() {
  const p = state.prod, ym = state.ym;
  if (p === 'viirs' || p === 'modis') return sensKpi(S.nac[p], S.clim.nac[p], ym);
  const rows = productBasins(p).map(b => S[p][b.code] && S[p][b.code][ym]).filter(Boolean);
  if (!rows.length) return '<div class="empty">Sin datos en este mes.</div>';
  if (p === 'swe') {
    const vol = rows.reduce((a, r) => a + r.vol_hm3, 0), area = rows.reduce((a, r) => a + r.area_nieve, 0);
    const mean = rows.reduce((a, r) => a + r.mean, 0) / rows.length;
    return `<div class="kpis"><div class="kpi"><b>${fmt(vol, 0)}</b><small>Volumen, hm³</small></div><div class="kpi"><b>${fmt(mean, 0)}</b><small>SWE medio, mm</small></div>
      <div class="kpi"><b>${fmt(area, 0)}</b><small>Área con nieve, km²</small></div></div>
      <div class="meta">Calculado con ${rows.length} de ${productBasins(p).length} cuencas con dato este mes.</div>`;
  }
  const sci = rows.reduce((a, r) => a + r.sci, 0) / rows.length, cov = rows.reduce((a, r) => a + (r.cobertura || 0), 0) / rows.length;
  return `<div class="kpis"><div class="kpi"><b>${fmt(sci)} %</b><small>Cobertura de nieve</small></div><div class="kpi"><b>${rows.length} de ${productBasins(p).length}</b><small>Cuencas con dato</small></div>
    <div class="kpi"><b>${fmt(cov, 0)} %</b><small>Superficie con dato</small></div></div>`;
}
function rankRows() {
  const p = state.prod, ym = state.ym, i = monthIdx(ym);
  if (p === 'viirs' || p === 'modis') return P.basins.map(b => ({b, v: S.basin[b.id][p].sci[i]})).filter(r => r.v != null);
  return productBasins(p).map(b => {
    const r = S[p][b.code] && S[p][b.code][ym];
    return r ? {b, v: p === 'swe' ? r.mean : r.sci} : null;
  }).filter(Boolean);
}
function rankHtml() {
  const rows = rankRows().sort((a, b) => b.v - a.v), mx = Math.max(...rows.map(r => r.v), 1e-9);
  if (!rows.length) return '<div class="empty">Sin datos en este mes.</div>';
  const d = state.prod === 'swe' ? 0 : 1;
  return `<table class="rank"><tbody>${rows.map((r, k) => `<tr data-code="${r.b.code}" class="${state.basin === r.b.code ? 'sel' : ''}"><td class="i">${k + 1}</td>
    <td>${r.b.name.replace(/^Río /, '')}${r.b.six ? ' <span class="six">·10 m</span>' : ''}</td><td class="bar"><i style="width:${100 * r.v / mx}%"></i></td><td class="n">${fmt(r.v, d)}</td></tr>`).join('')}</tbody></table>`;
}
function renderResumen(el) {
  const p = state.prod, pr = PR[p];
  const scope = pr.scope === 'all' ? `${P.basins.length} cuencas` : `${productBasins(p).length} cuencas con dato`;
  const capRank = p === 'swe' ? 'SWE medio por cuenca, mm' : 'Cobertura por cuenca, %';
  el.innerHTML = `<h2>${pr.label}</h2><div class="meta">${scope} · ${months(p).length} meses disponibles</div>
    <div id="kpiBox">${resumenKpis()}</div>${chartBox('c1', p === 'swe' ? 'SWE medio, mm' : 'Cobertura de nieve, %')}
    <div class="cap">${capRank}</div><div id="rankBox">${rankHtml()}</div>`;
  if (p === 'viirs' || p === 'modis') {
    mkChart($('#c1'), S.months, [{label: pr.label, color: '#003050', data: S.nac[p].sci}, climSet(S.clim.nac[p])], {unit: '%', min: 0});
  } else {
    const axis = p === 'swe' ? months(p) : S.months;
    mkChart($('#c1'), axis, productBasins(p).filter(b => S[p][b.code]).map((b, k) => ({label: b.name.replace(/^Río /, ''), color: SIXCOL[k % SIXCOL.length],
      data: axis.map(m => S[p][b.code][m] ? (p === 'swe' ? S[p][b.code][m].mean : S[p][b.code][m].sci) : null)})), {unit: p === 'swe' ? 'mm' : '%', min: 0, d: p === 'swe' ? 0 : 1, full: p === 'swe'});
  }
}

/* --- cuenca */
function cuencaKpis() {
  const b = BYCODE[state.basin], p = state.prod, ym = state.ym;
  if (p === 'viirs' || p === 'modis') return sensKpi(S.basin[b.id][p], S.clim.basin[b.id][p], ym);
  const r = S[p][b.code] && S[p][b.code][ym];
  if (!r) return `<div class="empty">${S[p][b.code] ? 'Sin dato en este mes.' : 'Esta cuenca no tiene datos de ' + PR[p].label + '.'}</div>`;
  if (p === 'swe') return `<div class="kpis"><div class="kpi"><b>${fmt(r.mean, 0)}</b><small>SWE medio, mm</small></div><div class="kpi"><b>${fmt(r.vol_hm3, 0)}</b><small>Volumen, hm³</small></div>
    <div class="kpi"><b>${fmt(r.area_nieve, 0)}</b><small>Área con nieve, km²</small></div></div>`;
  return `<div class="kpis"><div class="kpi"><b>${fmt(r.sci)} %</b><small>Cobertura de nieve</small></div><div class="kpi"><b>${fmt(r.cci, 0)} %</b><small>Nubosidad</small></div>
    <div class="kpi"><b>${fmt(r.cobertura, 0)} %</b><small>Superficie con dato</small></div></div>`;
}
function renderCuenca(el) {
  if (!state.basin) { el.innerHTML = '<div class="empty">Elige una cuenca en el mapa o en la lista de la izquierda.</div>'; return; }
  const b = BYCODE[state.basin];
  el.innerHTML = `<h2>${b.name}</h2><div class="meta">${b.region} · ${fmt(b.area, 0)} km² · cód. ${b.code}</div><div id="kpiBox">${cuencaKpis()}</div>
    ${chartBox('c1', 'Cobertura de nieve (SCI), %')}`;
  mkChart($('#c1'), S.months, [{label: 'VIIRS', color: '#003050', data: S.basin[b.id].viirs.sci}, {label: 'MODIS', color: '#c8622e', data: S.basin[b.id].modis.sci},
    climSet(S.clim.basin[b.id].viirs)], {unit: '%', min: 0});
  if (S.swe[b.code]) {
    el.insertAdjacentHTML('beforeend', chartBox('c2', 'SWE medio, mm'));
    const sweIni = Object.keys(S.swe[b.code]).sort()[0], sweAxis = months('swe').filter(m => m >= sweIni);   // eje desde el primer mes de la cuenca
    mkChart($('#c2'), sweAxis, [{label: 'SWE', color: '#6a2f9e', data: sweAxis.map(m => S.swe[b.code][m] ? S.swe[b.code][m].mean : null)}], {unit: 'mm', min: 0, d: 0, full: true});
  }
  if (S.s2 && S.s2[b.code]) {
    el.insertAdjacentHTML('beforeend', chartBox('c3', 'Sentinel-2 (20 m), %'));
    mkChart($('#c3'), S.months, [{label: 'Sentinel-2', color: '#2a6f8f', data: S.months.map(m => S.s2[b.code][m] ? S.s2[b.code][m].sci : null)}], {unit: '%', min: 0});
  }
  if (S.hls[b.code]) {
    el.insertAdjacentHTML('beforeend', chartBox('c4', 'HLSS30 (30 m), %'));
    mkChart($('#c4'), S.months, [{label: 'HLSS30', color: '#3f7d4e', data: S.months.map(m => S.hls[b.code][m] ? S.hls[b.code][m].sci : null)}], {unit: '%', min: 0});
  }
}

/* --- validacion */
function renderValid(el) {
  const v = VAL, s = v.sensores, f = x => fmt(x, 2);
  el.innerHTML = `<h2>Validación</h2><div class="meta">Contra estaciones y cojines de nieve del proyecto</div>
    <div class="cap">VIIRS y MODIS vs. estaciones (${s.n.toLocaleString('es-CL')} días, ${s.n_est} estaciones)</div>
    <table><thead><tr><th></th><th class="n">VIIRS</th><th class="n">MODIS</th></tr></thead><tbody>
    ${[['Exactitud', 'exactitud'], ['Kappa', 'kappa'], ['Recall', 'recall'], ['Precisión', 'precision'], ['Falsa nieve', 'falsa_nieve']].map(([n, k]) => `<tr><td>${n}</td><td class="n">${f(s.viirs[k])}</td><td class="n">${f(s.modis[k])}</td></tr>`).join('')}</tbody></table>
    <div class="cap">Altura de nieve (SD) y SWE</div>
    <table><tbody><tr><td>Altura de nieve, validación cruzada: r</td><td class="n">${f(v.sd.r)}</td></tr><tr><td>Error absoluto medio, m</td><td class="n">${fmt(v.sd.mae, 3)}</td></tr>
    <tr><td>SWE vs. estaciones: r</td><td class="n">${f(v.swe.r)}</td></tr><tr><td>Sesgo SWE, mm</td><td class="n">${fmt(v.swe.sesgo, 0)}</td></tr>
    ${Object.entries(v.swe.est).map(([n, m]) => `<tr><td>${n} (geotiff 500 m): r · MAE mm</td><td class="n">${f(m.r)} · ${fmt(m.mae, 0)}</td></tr>`).join('')}</tbody></table>
    <div class="cap">HLSS30 vs. Portillo (diario, 30 m)</div>
    <table><thead><tr><th></th><th class="n">Todas</th><th class="n">Con control de calidad</th></tr></thead><tbody>
    ${[['Exactitud', 'exactitud'], ['Kappa', 'kappa'], ['Falsa nieve', 'falsa_nieve']].map(([n, k]) => `<tr><td>${n}</td><td class="n">${f(v.hls.todas[k])}</td><td class="n">${f(v.hls.qc[k])}</td></tr>`).join('')}</tbody></table>`;
}

/* ------------------------------------------------------------ arranque */
function init() {
  parseHash();
  const tag = {viirs: '375 m', modis: '500 m', s2: '20 m', hls: '30 m', swe: 'agua · 10 m'};
  const ORDER = ['modis', 'viirs', 'hls', 's2', 'swe'];         // de 500 m a 10 m
  $('#prodTabs').innerHTML = Object.entries(PR).sort(([a], [b]) => ORDER.indexOf(a) - ORDER.indexOf(b)).map(([k, p]) => `<button data-p="${k}" title="${(INFO[k] || {}).desc || ''}">${p.label}<small>${tag[k] || ''}</small></button>`).join('');
  fillBasinSel();
  $('#gen').textContent = 'Actualizado ' + P.generado;
  map.fitBounds(CHILE_B); initBasins(); setBase(state.base);
  const L = months(state.prod);
  state.ym = L.includes(state.ym) ? state.ym : nearest(L, state.ym || L[L.length - 1]);
  if (!MIDX[state.ym]) state.ym = L[L.length - 1];
  $('#prodTabs').onclick = e => { const b = e.target.closest('button'); if (b) { setProd(b.dataset.p); if (!state.basin) fitProduct(); } };
  $('#tabs').onclick = e => { const b = e.target.closest('button'); if (b) { state.tab = b.dataset.tab; renderPanel(); writeHash(); } };
  $('#baseSeg').onclick = e => { const b = e.target.closest('button'); if (b) { setBase(b.dataset.base); writeHash(); } };
  $('#basinSel').onchange = e => { selectBasin(e.target.value || null, true); if (!state.basin) fitProduct(); };
  $('#opac').oninput = e => { state.opac = e.target.value / 100; overlays.forEach(o => o.ov.setOpacity(state.opac)); };
  $('#outline').onchange = e => { state.outline = e.target.checked; restyleBasins(); };
  $('#btnPrev').onclick = () => { stopPlay(); step(-1); }; $('#btnNext').onclick = () => { stopPlay(); step(1); }; $('#btnPlay').onclick = togglePlay;
  $('#btnSpeed').onclick = cycleSpeed;
  $('#panel').onclick = e => { const tr = e.target.closest('tr[data-code]'); if (tr) selectBasin(tr.dataset.code, true); };
  $('#btnNotes').onclick = () => { $('#modal').hidden = false; };
  $('#modalClose').onclick = () => { $('#modal').hidden = true; };
  $('#modal').onclick = e => { if (e.target.id === 'modal') $('#modal').hidden = true; };
  document.addEventListener('keydown', e => {
    if (e.target.tagName === 'SELECT' || e.target.tagName === 'INPUT') return;
    if (e.key === 'ArrowLeft') { stopPlay(); step(-1); } else if (e.key === 'ArrowRight') { stopPlay(); step(1); } else if (e.key === ' ') { e.preventDefault(); togglePlay(); }
    else if (e.key === 'Escape') $('#modal').hidden = true;
  });
  window.addEventListener('resize', () => { drawTimeline(); map.invalidateSize(); });
  setProd(state.prod);
  if (state.basin) selectBasin(state.basin, true); else fitProduct();
}
// las 6 cuencas de alta resolución se ven diminutas a escala de Chile: se encuadra su extensión
function fitProduct() {
  const ly = Object.values(P.layers[state.prod] || {});
  if (PR[state.prod].scope === 'all' || !ly.length) { map.fitBounds(CHILE_B); return; }
  map.fitBounds(L.latLngBounds(ly.flatMap(l => l.bounds)), {padding: [20, 20]});
}
init();
