// Climat La Côte : affichage. Le navigateur ne recalcule aucun indicateur : il lit data/climat.json
// (produit et validé chaque jour par pipeline/compute.py), dessine et applique les règles de phrases.
'use strict';
(() => {
// ================= utilitaires =================
const $ = id => document.getElementById(id);
const avg = a => { const b = a.filter(v => v != null && !isNaN(v)); return b.length ? b.reduce((p, c) => p + c, 0) / b.length : NaN; };
const fmt = (v, d = 1) => (v == null || isNaN(v)) ? '–' : v.toFixed(d).replace('.', ',').replace('-', '−');
const sgn = (v, d = 1) => isNaN(v) ? '–' : (v > 0 ? '+' : '') + fmt(v, d);
const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const MONTHS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre'];
const MSHORT = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.'];
const dateFr = iso => { const [y, m, d] = iso.split('-').map(Number); return `${d} ${MONTHS[m - 1]} ${y}`; };
const REPO = 'https://github.com/rmcd0/climat-lacote';

let DATA = null, MANIFEST = null;

// Présentation des indicateurs (sens de lecture, décimales) ; les définitions viennent de climat.json.
const IMETA = {
  temp_moyenne_annuelle: { d: 1, heat: 1, grp: 'Température', per: '' },
  jours_ete: { d: 0, heat: 1, grp: 'Chaleur', per: ' par an' },
  jours_canicule: { d: 1, heat: 1, grp: 'Chaleur', per: ' par an' },
  jours_tres_chauds: { d: 1, heat: 1, grp: 'Chaleur', per: ' par an' },
  nuits_tropicales: { d: 1, heat: 1, grp: 'Chaleur', per: ' par an' },
  jours_gel: { d: 0, heat: -1, grp: 'Froid', per: ' par an' },
  jours_sans_degel: { d: 1, heat: -1, grp: 'Froid', per: ' par an' },
  ensoleillement_annuel: { d: 0, heat: 0, grp: 'Soleil', per: ' par an' },
  pluie_annuelle: { d: 0, heat: 0, grp: 'Pluie', per: ' par an' },
  pluie_max_journaliere: { d: 0, heat: 0, grp: 'Pluie', per: '' },
  jours_fortes_pluies: { d: 1, heat: 0, grp: 'Pluie', per: ' par an' },
  plus_longue_periode_seche: { d: 0, heat: 0, grp: 'Pluie', per: '' },
  jours_neige_fraiche: { d: 0, heat: -1, grp: 'Neige', per: ' par hiver' },
};
const order = () => (DATA.order || Object.keys(DATA.indicators)).filter(k => DATA.indicators[k]);
const meta = k => IMETA[k] || { d: 1, heat: 0, grp: '', per: '' };
const IND = k => DATA.indicators[k];
const stName = st => (DATA.stations[st] || {}).name || st;
const stShort = st => (DATA.stations[st] || {}).short || st;
const stLbl = st => `${stName(st)} (${(DATA.stations[st] || {}).altitude_m} m)`;
const homog = st => !!(DATA.stations[st] || {}).homogeneous;

// Séries annuelles : [{x: année, v: valeur}] triées.
function points(obj) { return Object.entries(obj || {}).map(([y, v]) => ({ x: +y, v })).sort((a, b) => a.x - b.x); }
function serie(k, st) {
  const ind = IND(k); if (!ind) return null;
  const s = ind.series[st]; if (!s) return null;
  return { pts: points(s.values), homog: !!s.homogeneous, official: !!s.official_value, manual: s.manual_era_until, start: s.start, excluded: s.excluded || {} };
}
// Cumul annuel de pluie : la série homogénéisée officielle a priorité si elle existe pour la station.
function serieRain(k, st) {
  const ind = IND(k);
  if (ind && ind.official_long && ind.official_long[st]) return { pts: points(ind.official_long[st].values), homog: true, official: true, manual: null };
  return serie(k, st);
}
const between = (pts, a, b) => pts.filter(p => p.x >= a && p.x <= b && !isNaN(p.v)).map(p => p.v);
const periodMean = (pts, a, b, min) => { const v = between(pts, a, b); return v.length >= min ? avg(v) : NaN; };

// ================= statistiques =================
function mannKendall(p0) {
  const p = p0.filter(d => !isNaN(d.v)), n = p.length; if (n < 10) return null;
  let S = 0; const sl = [];
  for (let i = 0; i < n - 1; i++) for (let j = i + 1; j < n; j++) { const d = p[j].v - p[i].v; S += d > 0 ? 1 : d < 0 ? -1 : 0; sl.push(d / (p[j].x - p[i].x)); }
  const ties = {}; p.forEach(d => { ties[d.v] = (ties[d.v] || 0) + 1; });
  let tc = 0; for (const k in ties) { const t = ties[k]; if (t > 1) tc += t * (t - 1) * (2 * t + 5); }
  const vs = (n * (n - 1) * (2 * n + 5) - tc) / 18, z = S > 0 ? (S - 1) / Math.sqrt(vs) : S < 0 ? (S + 1) / Math.sqrt(vs) : 0;
  const erf = x => { const t = 1 / (1 + .3275911 * Math.abs(x)), y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - .284496736) * t + .254829592) * t * Math.exp(-x * x); return x >= 0 ? y : -y; };
  const pv = 2 * (1 - .5 * (1 + erf(Math.abs(z) / Math.SQRT2)));
  sl.sort((a, b) => a - b); const sen = sl.length % 2 ? sl[(sl.length - 1) / 2] : (sl[sl.length / 2 - 1] + sl[sl.length / 2]) / 2;
  return { n, z, p: pv, sen };
}
// Moyenne glissante sur 10 ans : chaque point est la moyenne de l'année et des 9 précédentes
// (au moins 8 années valides). Vérifiable au tableur, pas de lissage statistique.
function rolling10(pts) {
  return pts.map(q => { const v = between(pts, q.x - 9, q.x); return v.length >= 8 ? avg(v) : null; });
}
function mkFmt(m, unit, d, isHomog) {
  if (!m) return 'Série trop courte pour un test de tendance.';
  const ind = isHomog ? '' : ' (indicatif : série non homogénéisée)';
  if (m.p >= .05) return `Pas de tendance statistiquement significative sur ${m.n} ans${ind}.`;
  const slope = Math.abs(m.sen) < 1e-9 ? 'pente médiane nulle (beaucoup d’années à zéro)' : `${sgn(m.sen * 10, d || 1)} ${unit} par décennie (pente de Sen)`;
  return `Tendance significative ${m.z > 0 ? 'à la hausse' : 'à la baisse'} sur ${m.n} ans : ${slope} ; Mann-Kendall, p ${m.p < .001 ? '< 0,001' : '= ' + fmt(m.p, 3)}${ind}.`;
}

// ================= graphiques =================
const tip = $('tip');
const showTip = (e, t) => { tip.textContent = t; tip.style.opacity = 1; tip.style.left = Math.max(8, Math.min(e.clientX + 12, innerWidth - tip.offsetWidth - 8)) + 'px'; tip.style.top = (e.clientY - 38) + 'px'; };
const hideTip = () => { tip.style.opacity = 0; };
function niceStep(r) { const raw = r / 5, p = 10 ** Math.floor(Math.log10(raw || 1)), m = raw / p; return (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * p; }
function bars(svg, rows, o) {
  const W = svg.clientWidth, H = svg.clientHeight; if (!W || !rows.length) return;
  const ml = 44, mr = 8, mt = 10, mb = 24;
  const vals = rows.map(r => r.v).concat(o.line ? o.line.filter(v => v != null) : []).filter(v => !isNaN(v));
  let lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
  if (o.base != null) { lo = Math.min(...vals); hi = Math.max(...vals); }
  const pad = (hi - lo) * .08 || 1; hi += pad; if (lo < 0 || o.base != null) lo -= pad;
  const base = o.base != null ? lo : 0;
  const y = v => mt + (hi - v) / (hi - lo) * (H - mt - mb);
  const bw = (W - ml - mr) / rows.length, autoTe = Math.max(1, Math.ceil(Math.max(...rows.map(r => String(r.lab ?? '').length)) * 6.6 / bw)), gap = rows.length > 40 ? Math.min(1, bw * .25) : Math.max(2, bw * .28), step = niceStep(hi - lo);
  let g = '';
  for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) g += `<line x1="${ml}" x2="${W - mr}" y1="${y(t)}" y2="${y(t)}" style="stroke:var(--line)" ${Math.abs(t) < 1e-9 ? '' : 'stroke-dasharray="2 3"'}/><text x="${ml - 6}" y="${y(t) + 4}" text-anchor="end">${o.tick ? o.tick(t) : fmt(t, step < 1 ? 1 : 0)}</text>`;
  rows.forEach((r, i) => {
    const x = ml + i * bw + gap / 2, w = Math.max(1, bw - gap);
    if (!isNaN(r.v)) { const y0 = y(Math.max(base, r.v)), h = Math.abs(y(r.v) - y(base)); g += `<rect x="${x}" y="${y0}" width="${w}" height="${Math.max(h, .5)}" rx="${w > 8 ? 3 : 0}" style="fill:${r.c || o.col(r.v, i)}" ${r.op ? `opacity="${r.op}"` : ''}/>`; }
    if (i % (o.tickEvery || autoTe) === 0) g += `<text x="${x + w / 2}" y="${H - 6}" text-anchor="middle">${esc(r.lab)}</text>`;
  });
  if (o.line) { let d = ''; o.line.forEach((v, i) => { if (v == null || isNaN(v)) return; d += (d ? 'L' : 'M') + (ml + i * bw + bw / 2) + ',' + y(v); }); g += `<path d="${d}" fill="none" style="stroke:var(--ink)" stroke-width="2"/>`; }
  rows.forEach((r, i) => { g += `<rect data-i="${i}" x="${ml + i * bw}" y="${mt}" width="${bw}" height="${H - mt - mb}" fill="transparent"/>`; });
  svg.innerHTML = g;
  svg.onmousemove = e => { const i = e.target.dataset && e.target.dataset.i; if (i != null) showTip(e, rows[i].tip); else hideTip(); };
  svg.onmouseleave = hideTip;
}
function fig(el, c) {
  const rows = c.rows.filter(r => !isNaN(r.v));
  el.innerHTML = `${c.h2 ? `<h2>${esc(c.title)}</h2>` : `<h3>${esc(c.title)}</h3>`}${c.sub ? `<p class="sub">${esc(c.sub)}</p>` : ''}<div class="chart"><svg role="img" aria-label="${esc(c.title)}" style="${c.h ? 'height:' + c.h + 'px' : ''}"></svg></div>${c.key || ''}${c.note ? `<p class="note">${c.note}</p>` : ''}<details><summary>Voir les données</summary><div class="scroll"><table class="num"><tr><th>${esc(c.col0 || 'Période')}</th><th>${esc(c.col1 || 'Valeur')}</th></tr>${rows.map(r => `<tr><td>${esc(r.full || r.lab)}</td><td>${esc(r.txt ?? fmt(r.v, c.d ?? 1))}</td></tr>`).join('')}</table></div></details>`;
  bars(el.querySelector('svg'), c.rows, c.opts || {});
}

// ================= état =================
let zone = 'centre', mInd = 'jours_canicule';
let LASTFULL, REF, RECENT, NORM, PRE, GREF;
const zOf = () => DATA.zones.find(z => z.id === zone) || DATA.zones[0];

// Station utilisée pour un indicateur dans la zone (première qui a la série).
function stationFor(k, z) {
  if (k === 'jours_neige_fraiche') return [z.snow_station];
  if (meta(k).grp === 'Pluie') return [z.rain_station, z.temperature, ...z.precip_snow];
  return [z.temperature];
}
function pick(k, z) {
  for (const st of stationFor(k, z)) {
    const s = meta(k).grp === 'Pluie' ? serieRain(k, st) : serie(k, st);
    if (s && s.pts.length) return { st, s };
  }
  return null;
}
const unitOf = k => IND(k).unit;
const fv = (k, v) => fmt(v, meta(k).d);
const decRows = (s) => {
  if (!s || !s.pts.length) return [];
  const first = Math.floor(s.pts[0].x / 10) * 10, out = [];
  for (let d = first; d <= LASTFULL; d += 10) {
    const v = between(s.pts, d, d + 9), cur = d + 9 > LASTFULL;
    if (v.length >= (cur ? 5 : 8)) out.push({ d, v: avg(v), manual: s.manual != null && d <= s.manual });
  }
  return out;
};

// ================= page 1 =================
const RdBu = ['#053061', '#2166ac', '#4393c3', '#92c5de', '#d1e5f0', '#fddbc7', '#f4a582', '#d6604d', '#b2182b', '#67001f'];
const stripeClass = a => Math.max(0, Math.min(9, Math.floor((a + 2.5) / 5 * 10)));
function geneva() { return serie('temp_moyenne_annuelle', 'GVE').pts.filter(p => p.x >= DATA.defaults.geneve_long_series_start); }
function headline() {
  const pts = geneva(), roll = rolling10(pts);
  const pre = between(pts, PRE[0], PRE[1]), last = pts[pts.length - 1].x, l10 = between(pts, last - 9, last);
  const ok = pre.length >= 24 && l10.length >= 8, preM = avg(pre), m10 = avg(l10) - preM;
  return { ok, m10, preM, last, first: last - 9, roll, pts, ref: periodMean(pts, GREF[0], GREF[1], 24) };
}
function renderHier() {
  const z = zOf(), H = headline();
  let t;
  if (!H.ok) t = `Les données disponibles ne couvrent pas assez la période ${PRE[0]}–${PRE[1]} pour mesurer le réchauffement`;
  else if (H.m10 >= .3) t = `La région de La Côte s’est réchauffée de <b>${sgn(H.m10)} °C</b> depuis la fin du XIXᵉ siècle`;
  else if (H.m10 <= -.3) t = `La région de La Côte s’est refroidie de <b>${fmt(-H.m10)} °C</b> depuis la fin du XIXᵉ siècle`;
  else t = 'La température de La Côte n’a pas changé de façon nette depuis la fin du XIXᵉ siècle';
  $('hTitle').innerHTML = t;
  $('hFacts').innerHTML = H.ok ? `<span>Moyenne des 10 dernières années comparée à ${PRE[0]}–${PRE[1]}, à Genève-Cointrin, station de référence de la région</span><span>Moyenne ${H.first}–${H.last} : <b>${fmt(H.preM + H.m10)} °C</b></span><span>Moyenne ${PRE[0]}–${PRE[1]} : <b>${fmt(H.preM)} °C</b></span><span>Pour comparaison, Suisse entière : <b>+3,0 °C</b> (<a href="https://www.meteoswiss.admin.ch/climate/the-climate-of-switzerland/climate-monitor.html">MétéoSuisse</a>, autre méthode)</span>` : '';
  $('hLead').textContent = `Chaque bande est une année depuis ${H.pts[0].x} à Genève-Cointrin (série homogénéisée de MétéoSuisse, la plus longue de la région) : bleu plus frais, rouge plus chaud que la moyenne ${GREF[0]}–${GREF[1]}.`;
  const sv = $('stripes'), W = sv.clientWidth, Hh = sv.clientHeight, bw = W / H.pts.length;
  sv.innerHTML = H.pts.map((d, i) => `<rect data-i="${i}" x="${i * bw}" y="0" width="${bw + .6}" height="${Hh}" fill="${RdBu[stripeClass(d.v - H.ref)]}"/>`).join('');
  sv.onmousemove = e => { const i = e.target.dataset.i; if (i != null) { const d = H.pts[i]; showTip(e, `${d.x} : ${fmt(d.v)} °C (${sgn(d.v - H.ref)} °C)`); } }; sv.onmouseleave = hideTip;
  $('ax0').textContent = H.pts[0].x; $('ax1').textContent = H.pts[H.pts.length - 1].x;

  // Ce qui a changé
  const st = z.temperature, alt = (DATA.stations[st] || {}).altitude_m || 0;
  const kInd = alt > 1000 ? ['temp_moyenne_annuelle', 'jours_ete', 'jours_gel', 'jours_sans_degel', 'ensoleillement_annuel', 'jours_neige_fraiche']
    : ['temp_moyenne_annuelle', 'jours_ete', 'jours_canicule', 'jours_tres_chauds', 'nuits_tropicales', 'jours_gel', 'jours_sans_degel', 'ensoleillement_annuel', 'jours_neige_fraiche'];
  $('kTitle').textContent = `Ce qui a changé depuis ${REF[0]}–${REF[1]}`;
  $('kSrc').textContent = `Zone ${z.name} · station ${stLbl(st)} · moyenne ${REF[0]}–${REF[1]} comparée à ${RECENT[0]}–${RECENT[1]}. Ces écarts portent sur les 30 dernières années seulement ; le réchauffement depuis la fin du XIXᵉ siècle (${PRE[0]}–${PRE[1]}), mesurable uniquement à Genève, est donné en haut de page.`;
  const up = [], dn = [], eq = [], cards = [];
  for (const k of kInd) {
    const p = pick(k, z); if (!p) continue;
    const m = meta(k), ind = IND(k), a = periodMean(p.s.pts, REF[0], REF[1], 24), b = periodMean(p.s.pts, RECENT[0], RECENT[1], 8);
    const where = p.st !== st ? ` · mesuré à ${stShort(p.st)}` : '';
    if (isNaN(a) || isNaN(b)) continue;
    const diff = b - a, rel = a ? diff / Math.abs(a) : NaN;
    const big = ind.unit === '°C' ? Math.abs(diff) >= .3 : (Math.abs(diff) >= (m.d ? .5 : 1) && (isNaN(rel) || Math.abs(rel) >= .1));
    const cls = !big || m.heat === 0 ? 'eq' : (diff > 0) === (m.heat > 0) ? 'up' : 'dn';
    const label = ind.name.replace(/ \(.*\)$/, '').toLowerCase();
    if (big) (diff > 0 ? up : dn).push(`${label} (${sgn(diff, m.d)} ${ind.unit})`); else eq.push(label);
    cards.push(`<div class="kpi"><div class="n ${cls}">${fv(k, a)} → ${fv(k, b)} <small>${esc(ind.unit + m.per)}</small></div><div class="l">${esc(ind.name)}</div><div class="d">${REF[0]}–${REF[1]} → ${RECENT[0]}–${RECENT[1]}${esc(where)}</div></div>`);
  }
  $('kpis').innerHTML = cards.join('');
  $('kSum').innerHTML = [up.length ? `<b>En hausse</b> : ${esc(up.join(', '))}.` : '', dn.length ? `<b>En baisse</b> : ${esc(dn.join(', '))}.` : '', eq.length ? `<b>Peu de changement</b> : ${esc(eq.join(', '))}.` : ''].filter(Boolean).join(' ') + (homog(st) ? '' : ' Série non homogénéisée : un changement d’instrument peut créer un saut artificiel.');

  // Anomalies Genève
  const an = H.pts.map(d => d.v - H.ref), tlA = H.roll.map(v => v == null ? null : v - H.ref);
  const since = H.pts.filter(d => d.x >= 1990), above = since.filter(d => d.v > H.ref).length;
  fig($('fAnom'), { h2: 1, title: `Depuis 1990, ${above} années sur ${since.length} ont été plus chaudes que la moyenne ${GREF[0]}–${GREF[1]}`, sub: `Genève-Cointrin, série homogénéisée · écart de la température annuelle à la moyenne ${GREF[0]}–${GREF[1]} · la ligne est la moyenne des 10 dernières années, année après année`, rows: H.pts.map((d, i) => ({ lab: d.x, v: an[i], txt: sgn(an[i]) + ' °C', tip: `${d.x} : ${sgn(an[i])} °C` })), opts: { col: v => v >= 0 ? 'var(--hot)' : 'var(--cold)', line: tlA, tickEvery: Math.ceil(H.pts.length / (innerWidth < 600 ? 5 : 9)), tick: t => sgn(t) }, col0: 'Année', col1: 'Écart (°C)', h: 280, key: '<div class="key"><span><i style="background:var(--cold)"></i>Plus frais</span><span><i style="background:var(--hot)"></i>Plus chaud</span><span><i style="background:var(--ink);height:2px"></i>Moyenne sur 10 ans</span></div>', note: mkFmt(mannKendall(H.pts), '°C', 2, true) });

  // Saisons (moyennes mensuelles officielles)
  const mon = (DATA.monthly[st] || {}).values || {};
  const mv = (y, m) => mon[`${y}-${String(m).padStart(2, '0')}`];
  const seasonPts = months => { const out = []; for (let y = 1860; y <= LASTFULL; y++) { const v = months.map(([dy, m]) => mv(y + dy, m)); if (v.every(x => x != null)) out.push({ x: y, v: avg(v) }); } return out; };
  const SE = [['Hiver', [[-1, 12], [0, 1], [0, 2]]], ['Printemps', [[0, 3], [0, 4], [0, 5]]], ['Été', [[0, 6], [0, 7], [0, 8]]], ['Automne', [[0, 9], [0, 10], [0, 11]]]];
  const sd = SE.map(([l, ms]) => { const p = seasonPts(ms); return { l, d: periodMean(p, RECENT[0], RECENT[1], 8) - periodMean(p, REF[0], REF[1], 24) }; });
  const valid = sd.filter(x => !isNaN(x.d));
  $('sLead').textContent = `Écart de température de chaque saison entre la moyenne ${REF[0]}–${REF[1]} et les 10 dernières années complètes (${RECENT[0]}–${RECENT[1]}).`;
  $('sSrc').textContent = `Station ${stLbl(st)} · moyennes mensuelles officielles de MétéoSuisse`;
  if (!valid.length) { $('sTitle').textContent = `Saisons : pas de comparaison possible avec ${REF[0]}–${REF[1]} pour cette station`; $('seasons').innerHTML = ''; }
  else {
    const warm = valid.filter(x => x.d >= .3).length, cool = valid.filter(x => x.d <= -.3).length;
    $('sTitle').textContent = warm === 4 ? `Les quatre saisons sont plus chaudes qu’en ${REF[0]}–${REF[1]}` : cool === 4 ? `Les quatre saisons sont plus fraîches qu’en ${REF[0]}–${REF[1]}` : `${warm} saison${warm > 1 ? 's' : ''} sur 4 nettement plus chaude${warm > 1 ? 's' : ''} qu’en ${REF[0]}–${REF[1]}`;
    const mx = Math.max(1, ...valid.map(x => Math.abs(x.d)));
    $('seasons').innerHTML = sd.map(x => `<div class="srow"><span>${x.l}</span><div class="strack" role="img" aria-label="${x.l} : ${isNaN(x.d) ? 'non disponible' : sgn(x.d) + ' °C'}"><i style="${x.d >= 0 ? `left:50%;width:${x.d / mx * 50}%` : `left:${50 + x.d / mx * 50}%;width:${-x.d / mx * 50}%`};background:${x.d >= 0 ? 'var(--hot)' : 'var(--cold)'}"></i></div><span class="v">${isNaN(x.d) ? '–' : sgn(x.d) + ' °C'}</span></div>`).join('') + '<p class="note">Seuil d’affichage « nettement » : 0,3 °C.</p>';
  }

  // Décennies
  const hk = (alt > 1000 ? ['jours_ete', 'jours_gel', 'jours_sans_degel'] : ['jours_ete', 'jours_canicule', 'jours_tres_chauds', 'nuits_tropicales', 'jours_gel', 'jours_sans_degel']).concat(['jours_neige_fraiche']);
  const colOf = k => ({ jours_ete: 'var(--acc)', jours_gel: 'var(--cold)', jours_sans_degel: 'var(--cold)', jours_neige_fraiche: 'var(--cold)' }[k] || 'var(--hot)');
  $('dSrc').textContent = `Zone ${z.name} · moyenne annuelle par décennie (décennie en cours : ${Math.floor(LASTFULL / 10) * 10}–${LASTFULL})`;
  const figs = hk.map(k => ({ k, p: pick(k, z) })).filter(x => x.p);
  $('gHeat').innerHTML = figs.map(x => `<figure data-k="${x.k}"></figure>`).join('');
  for (const { k, p } of figs) {
    const ind = IND(k), m = meta(k), dr = decRows(p.s), manual = dr.some(r => r.manual);
    fig($('gHeat').querySelector(`[data-k=${k}]`), {
      title: ind.name, sub: `${stLbl(p.st)} · ${ind.unit}${m.per}`,
      rows: dr.map(x => ({ lab: x.d + 's', full: `${x.d}–${x.d + 9}`, v: x.v, op: x.manual ? .45 : null, txt: fv(k, x.v) + (x.manual ? ' (relevés manuels)' : ''), tip: `${x.d}s : ${fv(k, x.v)} ${ind.unit}${m.per}${x.manual ? ' · relevés manuels' : ''}` })),
      opts: { col: () => colOf(k) }, col0: 'Décennie', col1: `${ind.unit}${m.per}`, d: m.d,
      note: mkFmt(mannKendall(p.s.pts), ind.unit, m.d, p.s.homog) + (manual ? ' Barres pâles : décennies relevées à la main (avant 1981), à comparer avec prudence.' : '') + ` Données depuis ${p.s.pts[0].x}.`,
    });
  }

  // Pluies
  const rk = ['pluie_annuelle', 'pluie_max_journaliere', 'jours_fortes_pluies', 'plus_longue_periode_seche'];
  const rfigs = rk.map(k => ({ k, p: pick(k, z) })).filter(x => x.p);
  const sig = rfigs.map(x => ({ ...x, m: mannKendall(x.p.s.pts) })).filter(x => x.m && x.m.p < .05);
  $('rTitle').textContent = !sig.length ? 'Pluies : pas de tendance nette, mais une forte variabilité d’une année à l’autre'
    : `Pluies : tendance significative pour ${sig.map(x => IND(x.k).name.replace(/ \(.*\)$/, '').toLowerCase() + (x.m.z > 0 ? ' (hausse' : ' (baisse') + (x.p.s.homog ? ')' : ', indicatif)')).join(', ')}`;
  $('gRain').innerHTML = rfigs.map(x => `<figure data-k="${x.k}"></figure>`).join('');
  for (const { k, p } of rfigs) {
    const ind = IND(k), m = meta(k), te = Math.ceil(p.s.pts.length / (innerWidth < 600 ? 5 : 8));
    fig($('gRain').querySelector(`[data-k=${k}]`), {
      title: ind.name, sub: `${stLbl(p.st)}${p.s.homog ? ' · série homogénéisée' : ''} · depuis ${p.s.pts[0].x}`,
      rows: p.s.pts.map(r => ({ lab: r.x, v: r.v, txt: fmt(r.v, m.d), tip: `${r.x} : ${fmt(r.v, m.d)} ${ind.unit}` })),
      opts: { col: () => k === 'plus_longue_periode_seche' ? 'var(--sand)' : 'var(--cold)', tickEvery: te }, col0: 'Année', col1: ind.unit, d: m.d,
      note: mkFmt(mannKendall(p.s.pts), ind.unit, m.d, p.s.homog),
    });
  }

  // Où en est l'année ?
  const keys = Object.keys(mon).sort(), last12 = keys.slice(-12);
  const normOf = m => { const v = []; for (let y = NORM[0]; y <= NORM[1]; y++) { const x = mv(y, m); if (x != null) v.push(x); } return v.length >= 24 ? avg(v) : NaN; };
  const yr = last12.map(key => { const [y, m] = key.split('-').map(Number), v = mon[key] - normOf(m); return { y, m, lab: MSHORT[m - 1], full: `${MONTHS[m - 1]} ${y}`, v, txt: sgn(v) + ' °C', tip: `${MONTHS[m - 1]} ${y} : ${sgn(v)} °C` }; });
  const lastM = yr[yr.length - 1], ytd = yr.filter(r => r.y === lastM.y && !isNaN(r.v)), ya = avg(ytd.map(r => r.v));
  let yt; if (!ytd.length) yt = 'Pas encore assez de mesures cette année';
  else if (Math.abs(ya) < .2) yt = `De janvier à ${MONTHS[lastM.m - 1]} ${lastM.y}, la température à ${stShort(st)} est restée proche de la normale ${NORM[0]}–${NORM[1]}`;
  else yt = `De janvier à ${MONTHS[lastM.m - 1]} ${lastM.y}, il a fait en moyenne ${fmt(Math.abs(ya))} °C ${ya > 0 ? 'de plus' : 'de moins'} que la normale ${NORM[0]}–${NORM[1]} à ${stShort(st)}`;
  $('yTitle').textContent = yt;
  $('yLead').textContent = `Écart de chaque mois à sa normale ${NORM[0]}–${NORM[1]}. Un mois isolé relève de la météo ; seule une série d'années dit quelque chose du climat.`;
  fig($('fYear'), { title: 'Les 12 derniers mois publiés', sub: `${stLbl(st)} · moyennes mensuelles officielles · le mois en cours n'est pas encore publié`, rows: yr, opts: { col: v => v >= 0 ? 'var(--hot)' : 'var(--cold)', tick: t => sgn(t) }, col0: 'Mois', col1: 'Écart (°C)', h: 200, note: 'Rappel : un mois chaud ou froid ne prouve ni n’infirme le réchauffement ; seules des décennies de mesures le peuvent.' });
}

// ================= page 3 =================
const VOLS = [['Santé', 'Nuits tropicales, canicules'], ['Ville et aménagement', 'Jours d’été, îlots de chaleur'], ['Énergie et bâtiments', 'Chauffage et rafraîchissement'], ['Eau, sécheresses et crues', 'Périodes sèches, fortes pluies'], ['Le Léman', 'Température et brassage du lac'], ['Agriculture et vigne', 'Gel tardif, chaleur'], ['Forêts et biodiversité', 'Sécheresses, saisons de végétation'], ['Neige, tourisme et loisirs', 'Enneigement du Jura'], ['Économie, travail et infrastructures', 'Chaleur au travail, réseaux']];
function renderImpacts() { $('vols').innerHTML = VOLS.map(([t, d]) => `<div><b>${esc(t)}</b><p class="sim" style="margin:6px 0 0">${esc(d)} · en préparation</p></div>`).join(''); }

// ================= méthode =================
const VARS = { tmax: ['température maximale', '°C'], tmin: ['température minimale', '°C'], precip: ['pluie du jour (6 h–6 h UTC)', 'mm'], snow_new: ['neige fraîche (relevé de 6 h UTC)', 'cm'] };
const OPS = { '>=': '≥', '>': '>', '<': '<', '<=': '≤' };
function definition(k) {
  const ind = IND(k), c = ind.condition;
  const cond = c ? `${VARS[c.var][0]} ${OPS[c.op]} ${fmt(c.threshold, c.threshold % 1 ? 1 : 0)} ${VARS[c.var][1]}` : '';
  switch (ind.aggregation) {
    case 'count': return `Nombre de jours où la ${cond}${ind.season === 'winter' ? ', compté par hiver (1er juillet–30 juin, affiché sous l’année de fin)' : ', par année civile'}`;
    case 'longest_run': return `Plus longue suite de jours consécutifs où la ${cond}${ind.run_boundary === 'split' ? ' ; une période est coupée au 31 décembre, comme le fait MétéoSuisse' : ''}`;
    case 'mean': return 'Moyenne annuelle de la température journalière';
    case 'sum': return k === 'ensoleillement_annuel' ? 'Somme annuelle de la durée d’ensoleillement' : 'Cumul annuel de la pluie';
    case 'max': return 'Plus fort cumul de pluie en un jour (6 h–6 h UTC) de l’année';
    default: return ind.aggregation;
  }
}
const COLL = { nbcn: 'homogénéisée (NBCN)', nbcn_precip: 'homogénéisée (NBCN-précip)', smn: 'station automatique', nime: 'réseau manuel' };
function seriesDesc(k) {
  const ind = IND(k), out = [];
  for (const [st, s] of Object.entries(ind.series)) out.push(`${stShort(st)} depuis ${s.start} (${COLL[s.collection] || s.collection}${s.official_value ? ', valeur officielle' : ''})`);
  for (const [st, s] of Object.entries(ind.official_long || {})) out.push(`${stShort(st)}, série longue officielle (${COLL[s.collection] || s.collection})`);
  return out.join(' ; ');
}
const RULES = () => [
  ['Titre de la page 1', `Moyenne des 10 dernières années complètes à Genève moins la moyenne ${PRE[0]}–${PRE[1]} : « s’est réchauffée de X » si X ≥ 0,3 °C, « s’est refroidie » si X ≤ −0,3 °C, sinon « n’a pas changé de façon nette ». Sans au moins 24 années valides en ${PRE[0]}–${PRE[1]} et 8 sur les 10 dernières : pas de chiffre.`],
  ['Graphique des anomalies', `Nombre d’années depuis 1990 au-dessus de la moyenne ${GREF[0]}–${GREF[1]} de Genève, compté dans les données.`],
  ['Ce qui a changé', `Moyenne ${REF[0]}–${REF[1]} (au moins 24 années valides) contre moyenne des 10 dernières années complètes (au moins 8). « En hausse » ou « en baisse » si l’écart atteint 0,3 °C pour une température ; pour les autres indicateurs, au moins 1 unité (0,5 pour ceux affichés avec une décimale) et au moins 10 %. Sinon « peu de changement ».`],
  ['Saisons', `« Nettement plus chaude » si l’écart atteint 0,3 °C ; le titre compte les saisons concernées.`],
  ['Pluies', 'Titre neutre sauf si le test de Mann-Kendall est significatif (p < 0,05) pour au moins un indicateur ; il nomme alors lesquels, dans quel sens, et précise « indicatif » pour une série non homogénéisée.'],
  ['Où en est l’année', `« Proche de la normale » si l’écart moyen des mois publiés de l’année est inférieur à 0,2 °C, sinon l’écart chiffré.`],
  ['Phrases de tendance', 'Texte selon le résultat du test : « significative à la hausse / à la baisse » avec la pente de Sen, ou « pas de tendance statistiquement significative » ; « indicatif » si la série n’est pas homogénéisée.'],
];
function renderMethode() {
  $('toc').innerHTML = [['m-princ', 'Principes'], ['m-data', 'Données'], ['m-st', 'Stations'], ['m-ind', 'Indicateurs'], ['m-calc', 'Calculs'], ['m-val', 'Validation'], ['m-txt', 'Phrases générées'], ['m-tab', 'Chiffres par station'], ['m-pipe', 'Chaîne de traitement'], ['m-web', 'Web et accessibilité'], ['m-host', 'Hébergement'], ['m-lim', 'Limites'], ['m-bp', 'Reproduire'], ['m-src', 'Sources']].map(([i, l]) => `<a href="#methode" data-go="${i}">${l}</a>`).join('');
  document.querySelectorAll('#toc [data-go]').forEach(a => a.onclick = e => { e.preventDefault(); const t = $(a.dataset.go); t.setAttribute('tabindex', '-1'); t.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion:reduce)').matches ? 'auto' : 'smooth' }); t.focus({ preventScroll: true }); });
  $('zTbl').innerHTML = '<tr><th>Zone</th><th>Communes (exemples)</th><th>Température</th><th>Pluie</th><th>Neige</th></tr>' + DATA.zones.map(z => `<tr><td>${esc(z.name)}</td><td>${esc(z.communes)}</td><td>${esc(stName(z.temperature))}</td><td>${esc(stName(z.rain_station))}</td><td>${esc(stName(z.snow_station))}</td></tr>`).join('');
  $('stTbl').innerHTML = '<tr><th>Code</th><th>Station</th><th>Altitude</th><th>Mesures depuis</th><th>Homogénéisée</th></tr>' + Object.entries(DATA.stations).map(([c, s]) => `<tr><td>${c}</td><td>${esc(s.name)}</td><td>${s.altitude_m} m</td><td>${esc(s.since)}</td><td>${s.homogeneous ? 'oui (série NBCN)' : 'non'}</td></tr>`).join('');
  $('indTbl').innerHTML = '<tr><th>Indicateur</th><th>Définition</th><th>Unité</th><th>Stations et sources</th></tr>' + order().map(k => `<tr><td>${esc(IND(k).name)}</td><td>${esc(definition(k))}</td><td>${esc(IND(k).unit)}</td><td>${esc(seriesDesc(k))}</td></tr>`).join('');
  const D = DATA.defaults;
  $('calcList').innerHTML = [
    `<b>Année complète</b> : au moins ${D.min_completeness_year_pct} % des jours mesurés. Une année incomplète est exclue, jamais comblée par interpolation ; l’année en cours n’est jamais comptée.`,
    `<b>Références</b> : ${REF[0]}–${REF[1]} pour comparer les trois zones (seule période de 30 ans commune, après le passage aux mesures automatiques) ; pour Genève seulement, ${PRE[0]}–${PRE[1]} (référence préindustrielle de MétéoSuisse) et ${GREF[0]}–${GREF[1]} ; normale mensuelle ${NORM[0]}–${NORM[1]}.`,
    `<b>« Maintenant »</b> : moyenne des 10 dernières années complètes (${RECENT[0]}–${RECENT[1]}).`,
    '<b>Moyenne annuelle de température</b> : valeur officielle publiée par MétéoSuisse (série homogénéisée pour Genève), contrôlée par notre propre recalcul (voir « Validation »).',
    '<b>Comptes de jours</b> : à Genève, pour la température, valeurs annuelles officielles de MétéoSuisse (série homogénéisée), contrôlées par notre recalcul ; ailleurs, et pour la pluie et la neige, calculés à partir des valeurs journalières, avec les seuils du tableau des indicateurs.',
    '<b>Maxima et périodes sèches</b> : calculés à partir des valeurs journalières.',
    '<b>Saisons et « Où en est l’année ? »</b> : moyennes mensuelles officielles de MétéoSuisse. L’hiver regroupe décembre de l’année précédente, janvier et février.',
    `<b>Chiffre principal</b> : moyenne des températures annuelles officielles de Genève sur les 10 dernières années complètes, moins leur moyenne ${PRE[0]}–${PRE[1]} (référence préindustrielle de MétéoSuisse). Calcul refaisable au tableur à partir des valeurs téléchargeables. Le chiffre suisse affiché à côté vient de MétéoSuisse, qui utilise une courbe de tendance lissée : les deux ne se comparent qu’en ordre de grandeur.`,
    '<b>Ligne du graphique des écarts</b> : moyenne glissante sur 10 ans (l’année et les 9 précédentes, au moins 8 valides).',
    '<b>Moyennes par décennie</b> : au moins 8 années valides sur 10 (5 pour la décennie en cours).',
    '<b>Tendance</b> : test non paramétrique de Mann-Kendall (seuil 5 %) et pente de Sen, sur les valeurs annuelles. Marquée « indicative » pour une série non homogénéisée.',
    '<b>Arrondis</b> : uniquement à l’affichage.',
  ].map(x => `<li>${x}</li>`).join('');
  const V = DATA.validations;
  $('valTbl').innerHTML = '<tr><th>Indicateur (station)</th><th>Valeur officielle</th><th>Années</th><th>Tolérance</th><th>Écarts</th><th>Écarts connus</th><th>Résultat</th></tr>' + Object.entries(V).map(([k, v]) => `<tr><td>${esc(k.replace(/^(\w+)/, m => IND(m) ? IND(m).name : m))}</td><td><code>${esc(v.param)}</code></td><td>${v.first ?? '–'}–${v.last ?? '–'} (${v.years_compared})</td><td>${v.tolerance}</td><td>${v.mismatches + (v.pending || 0)}</td><td>${v.known_differences.length}</td><td class="${v.ok ? (v.pending ? '' : 'ok') : 'ko'}">${v.ok ? (v.pending ? 'révision en cours' : 'conforme') : 'écart'}</td></tr>`).join('');
  const kd = Object.entries(V).flatMap(([k, v]) => v.known_differences.map(d => ({ k, ...d })));
  $('valKnown').innerHTML = kd.length ? `<p class="note">Écarts connus et expliqués : ${kd.map(d => `${d.year} (nous ${fmt(d.ours, 0)}, MétéoSuisse ${fmt(d.official, 0)})`).join(', ')}. Raison : ${esc(kd[0].reason)}.</p>` : '';
  const pend = Object.values(V).filter(v => v.pending);
  if (pend.length) $('valKnown').innerHTML += `<p class="note"><b>Révision en cours</b> depuis le ${dateFr(pend[0].pending_since)} : ${esc(pend[0].pending_reason)}. Pour les indicateurs marqués ainsi, le site affiche la valeur officielle révisée ; notre recalcul diffère encore. Le contrôle strict reprend automatiquement dès que MétéoSuisse met à jour ce fichier.</p>`;
  $('ruleTbl').innerHTML = '<tr><th>Où</th><th>Règle</th></tr>' + RULES().map(([a, b]) => `<tr><td>${a}</td><td>${esc(b)}</td></tr>`).join('');
  const keys = order();
  if (!keys.includes(mInd)) mInd = keys[0];
  $('mInds').innerHTML = keys.map(k => `<button data-k="${k}" aria-pressed="${k === mInd}">${esc(IND(k).name.replace(/ \(.*\)$/, ''))}</button>`).join('');
  const ind = IND(mInd), sts = Object.keys(ind.series), m = meta(mInd);
  const allDec = [...new Set(sts.flatMap(st => decRows(serie(mInd, st)).map(r => r.d)))].sort();
  $('tbl').innerHTML = `<caption class="sim" style="text-align:left;caption-side:bottom;padding-top:6px">${esc(definition(mInd))} · ${esc(ind.unit + m.per)}</caption><tr><th>Décennie</th>${sts.map(st => `<th>${esc(stName(st))}</th>`).join('')}</tr>` + allDec.map(d => `<tr><td>${d}–${d + 9}</td>${sts.map(st => { const r = decRows(serie(mInd, st)).find(x => x.d === d); return `<td>${r ? fv(mInd, r.v) : '–'}</td>`; }).join('')}</tr>`).join('');
  if (MANIFEST) {
    const ver = MANIFEST.code_version && MANIFEST.code_version !== 'local' ? `<a href="${REPO}/commit/${esc(MANIFEST.code_version)}">${esc(MANIFEST.code_version.slice(0, 7))}</a>` : 'locale';
    $('manifestInfo').innerHTML = `Dernier calcul : ${esc(MANIFEST.generated_utc.replace('T', ' ').replace('Z', ' UTC'))} · données jusqu’au ${dateFr(MANIFEST.data_until)} · version du code ${ver} · ${MANIFEST.sources.length} fichiers sources (<a href="data/manifest.json">manifeste avec empreintes</a>)${MANIFEST.run_url ? ` · <a href="${esc(MANIFEST.run_url)}">journal d’exécution</a>` : ''}.`;
  }
}

// ================= navigation =================
const VIEWS = { hier: renderHier, demain: () => {}, impacts: renderImpacts, methode: renderMethode };
let cur = 'hier';
function draw() { try { VIEWS[cur](); } catch (err) { console.error(err); const v = $('v-' + cur); if (!v.querySelector('.err')) v.insertAdjacentHTML('afterbegin', '<p class="err">Une erreur empêche l’affichage de cette page. Merci de la signaler sur le dépôt public.</p>'); } }
function route() {
  const h = location.hash.slice(1); cur = VIEWS[h] ? h : 'hier';
  for (const k in VIEWS) $('v-' + k).classList.toggle('on', k === cur);
  document.querySelectorAll('nav a').forEach(a => { if (a.getAttribute('href') === '#' + cur) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  $('zctl').hidden = cur !== 'hier';
  document.title = ({ hier: 'Hier et aujourd’hui', demain: 'Demain', impacts: 'Ce que ça change', methode: 'Sources et méthode' })[cur] + ' · Climat La Côte';
  draw();
}
function setTheme(t) { const r = document.documentElement; if (t === 'auto') delete r.dataset.theme; else r.dataset.theme = t; try { localStorage.setItem('theme', t); } catch (e) { } document.querySelectorAll('#theme button').forEach(b => b.setAttribute('aria-pressed', b.dataset.t === t)); }

async function start() {
  let th = 'auto'; try { th = localStorage.getItem('theme') || 'auto'; } catch (e) { }
  document.querySelectorAll('#theme button').forEach(b => { b.setAttribute('aria-pressed', b.dataset.t === th); b.onclick = () => setTheme(b.dataset.t); });
  try {
    const [d, m] = await Promise.all([fetch('data/climat.json').then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }), fetch('data/manifest.json').then(r => { if (!r.ok) throw new Error(r.status); return r.json(); })]);
    DATA = d; MANIFEST = m;
  } catch (e) {
    $('stamp').innerHTML = '<span class="err" style="display:block;margin:0">Les données n’ont pas pu être chargées. Réessayez plus tard ; si le problème dure, merci de le signaler sur le dépôt public.</span>';
    return;
  }
  const until = MANIFEST.data_until, [uy, um, ud] = until.split('-').map(Number);
  LASTFULL = (um === 12 && ud === 31) ? uy : uy - 1;
  REF = DATA.reference.common; NORM = DATA.reference.monthly_normal; PRE = DATA.reference.geneve_preindustrial; GREF = DATA.reference.geneve_wmo;
  RECENT = [LASTFULL - DATA.reference.recent_years + 1, LASTFULL];
  $('stamp').textContent = `Données MétéoSuisse jusqu’au ${dateFr(until)} · mise à jour automatique chaque lundi · toutes les valeurs sont vérifiées contre MétéoSuisse avant publication`;
  {
    const age = (Date.now() - Date.parse(MANIFEST.generated_utc)) / 36e5;
    if (age > 15 * 24) { $('lateTxt').textContent = `Données retardées : dernier calcul validé le ${dateFr(MANIFEST.generated_utc.slice(0, 10))}. Les chiffres restent valables, mais ne sont pas à jour.`; $('late').hidden = false; }
  }
  $('lnkChangelog').href = REPO + '/blob/main/CHANGELOG.md';
  const sel = $('zone'); sel.innerHTML = DATA.zones.map(z => `<option value="${z.id}">${esc(z.name)} (${esc(z.communes.split(',')[0])}…)</option>`).join('');
  try { const c = localStorage.getItem('zone'); if (DATA.zones.some(z => z.id === c)) zone = c; } catch (e) { }
  if (!DATA.zones.some(z => z.id === zone)) zone = DATA.zones[0].id;
  sel.value = zone; sel.onchange = () => { zone = sel.value; try { localStorage.setItem('zone', zone); } catch (e) { } draw(); };
  $('mInds').onclick = e => { const k = e.target.dataset.k; if (k) { mInd = k; draw(); } };
  $('copy').onclick = async () => {
    const lines = ['indicateur,station,annee,valeur,serie'];
    for (const k of order()) { const ind = DATA.indicators[k];
      for (const [st, s] of Object.entries(ind.series)) for (const p of points(s.values)) lines.push([k, st, p.x, p.v, s.homogeneous ? 'homogeneisee' : 'brute'].join(','));
      for (const [st, s] of Object.entries(ind.official_long || {})) for (const p of points(s.values)) lines.push([k, st, p.x, p.v, 'officielle_longue'].join(','));
    }
    try { await navigator.clipboard.writeText(lines.join('\n') + '\n# Source : MétéoSuisse ; calcul Climat La Côte (CC BY 4.0)\n'); $('copied').textContent = 'Copié.'; } catch (e) { $('copied').textContent = 'Copie refusée par le navigateur.'; }
  };
  addEventListener('hashchange', () => { route(); scrollTo(0, 0); $('main').focus({ preventScroll: true }); });
  let rw = 0; const ro = new ResizeObserver(() => { if (innerWidth !== rw) { rw = innerWidth; draw(); } }); ro.observe(document.body);
  route();
}
start();
})();
