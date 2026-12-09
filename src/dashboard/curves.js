// GameLogger dashboard - Overclock lab > Curve history: every version of your MSI Afterburner profile slots,
// kept automatically, and up to three of them on one chart. Read-only: nothing here changes Afterburner.
// Engine: gamelogger/abhistory.py (watches the profile file and read your earlier backup copies once).

const CH_COLORS = ['--s1', '--s2', '--s3'];
const CH_FOCUS = [875, 1100];          // mV: the part of the curve the chart opens on (where games run)
let chD = null, chIdx = {}, chPick = null, chView = 'clock', chRange = 'focus', chSlot = null;
let chFlash = null;                    // the slot a profile card's Curve history button opened: picked out for a moment
let chPlay = null;                     // version id -> what was played on it ({ n, h, crashes, resets }), once sessions are in
const CH_PLAY_TIP = 'Sessions GameLogger recorded on this profile from when this version was saved until the next one. Crashes you reset as not the overclock\'s fault are left out, as on the Profiles tab. Copies found in old backups are dated by the backup, so the split around those is approximate.';

// each session on "profile N" goes to slot N's version that was saved last before the session started
// (also used by the Profiles tab, with the slots passed in)
function chPlayed(sessions, lab, slots) {
  const out = {}, ign = new Set();
  ((lab && lab.profiles) || []).forEach(p => (p.ignored_crashes || []).forEach(c => ign.add(c.id)));
  (slots || chD.slots).forEach(s => {
    const vs = s.versions, name = `profile ${s.slot}`; if (!vs.length) return;
    sessions.forEach(x => {
      if (String(x.profile || '').toLowerCase() !== name || !(x.start_ts >= vs[0].ts)) return;
      let i = vs.length - 1; while (i > 0 && vs[i].ts > x.start_ts) i--;
      const o = out[vs[i].id] = out[vs[i].id] || { n: 0, h: 0, crashes: 0, resets: 0 };
      const m = x.m || {}, live = !ign.has(x.id);
      o.n++; o.h += m.play_h || 0;
      if (live && m.crash && m.crash !== 'interrupted' && m.crash !== 'mod_crash') o.crashes++;
      if (live && !x.excluded && !m.warmup) o.resets += m.driver_resets || 0;
    });
  });
  return out;
}
function chPlayedCell(p) {
  if (!p) return '<span class="small muted">No sessions</span>';
  const bad = (p.crashes ? badge('critical', `${p.crashes} crash${p.crashes > 1 ? 'es' : ''}`) : '')
    + (p.resets ? badge('critical', `${p.resets} driver reset${p.resets > 1 ? 's' : ''}`) : '');
  return `<b class="nw">${fmtPlayH(p.h)}</b><div class="small muted">${p.n} session${p.n === 1 ? '' : 's'}</div>`
    + (bad ? `<div class="chips" style="margin-top:5px">${bad}</div>` : '<div class="small" style="color:var(--good-ink)">No crashes</div>');
}
const CH_TIP = 'GameLogger keeps a copy of each Afterburner profile slot every time you save a change, plus what it found in your earlier backup copies. Pick up to three versions to see exactly what changed. Nothing here changes Afterburner.';
const CH_CMP_TIP = 'Clock: the curve as Afterburner showed it when that version was saved (base clock plus your offset). Offset: only what you set at each voltage point, which is exact. Afterburner\'s base curve moves a few MHz with GPU temperature, so small clock differences between days can be that rather than an edit.';

function chPrefs(save) {
  try {
    if (save) {
      localStorage.setItem('glCurvePick', JSON.stringify(chPick || []));
      localStorage.setItem('glCurveView', chView); localStorage.setItem('glCurveRange', chRange);
      if (chSlot) localStorage.setItem('glCurveSlot', String(chSlot));
      return;
    }
    const p = JSON.parse(localStorage.getItem('glCurvePick') || 'null'); if (Array.isArray(p) && !chPick) chPick = p;
    chView = localStorage.getItem('glCurveView') || chView; chRange = localStorage.getItem('glCurveRange') || chRange;
    if (!chSlot) chSlot = +localStorage.getItem('glCurveSlot') || null;
  } catch (e) { /* private mode */ }
}

const chVolt = mv => `${fmt(mv / 1000, 3)} V`;
const chMHz = d => `${d > 0 ? '+' : d < 0 ? '−' : '±'}${fmt(Math.abs(d))} MHz`;
const chMem = m => m == null ? '–' : `${m >= 0 ? '+' : '−'}${fmt(Math.abs(m) / 1000)}`;
const chEff = p => p[1] + p[2];
const chCap = s => s.charAt(0).toUpperCase() + s.slice(1);
const chKey = i => `<span class="ch-key" style="background:var(${CH_COLORS[i]})"></span>`;
const chSmallBtn = (attr, label) => `<button class="btn ghost" style="padding:3px 9px;font-size:12px" ${attr}>${label}</button>`;
function chCur(slot) { const s = chD.slots.find(x => x.slot === slot); return s && s.versions.length ? s.versions[s.versions.length - 1] : null; }
const chIsNow = v => !!v && v.source !== 'draft' && (chCur(v.slot) || {}).id === v.id;
function chName(v) {
  if (!v) return '';
  if (v.source === 'draft') return `Draft: ${v.where}`;
  return chIsNow(v) ? `Profile ${v.slot} (now)` : `Profile ${v.slot}, ${fmtWhen(v.ts)}`;
}
function chMode(v) {
  if (v.core == null) return '';
  if (v.core === 1000000 || Math.abs(v.core) > 400000) return 'Curve';
  return `Offset ${chMHz(Math.round(v.core / 1000))}`;
}
function chSettings(v) {
  return [chMode(v), v.power != null ? `${v.power}% power` : '', v.mem != null ? `memory ${chMem(v.mem)}` : '',
    v.volt ? `voltage +${v.volt}%` : ''].filter(Boolean).join(' · ');
}
// a flat undervolt: the curve stays at one clock from some voltage to the top ({mv, clk}), else null
function chFlat(v) {
  const pts = v.points || []; if (pts.length < 3) return null;
  const top = chEff(pts[pts.length - 1]); let i = pts.length - 1;
  while (i > 0 && chEff(pts[i - 1]) >= top - 8) i--;
  return pts[i][0] < pts[pts.length - 1][0] - 60 ? { mv: pts[i][0], clk: top } : null;
}
// a short description of the curve's shape: where a flat undervolt starts, or the clocks at familiar voltages
function chShape(v) {
  const pts = v.points || []; if (!pts.length) return '';
  const f = chFlat(v);
  if (f) return `Flat at ${fmt(f.clk)} MHz from ${chVolt(f.mv)}`;
  const at = mv => { const p = pts.find(q => q[0] === mv); return p ? `${fmt(mv / 1000, 2)} V ${fmt(chEff(p))}` : null; };
  const marks = [900, 950, 1000].map(at).filter(Boolean);
  return marks.length ? marks.join(' · ') + ' MHz' : '';
}
// the change from point a to point b: your offset change where Afterburner's base curve is the same (it drifts a
// few MHz with temperature), or the change in clock where the base curve itself moved (a driver or BIOS change)
const chPtDiff = (a, b) => Math.round(Math.abs(b[1] - a[1]) <= 20 ? b[2] - a[2] : chEff(b) - chEff(a));
function chOffDiff(a, b) {
  const am = new Map((a.points || []).map(p => [p[0], p]));
  return (b.points || []).filter(p => am.has(p[0])).map(p => [p[0], chPtDiff(am.get(p[0]), p)]);
}
function chCurveText(diffs) {
  const g = [];
  diffs.forEach(([mv, d]) => { const l = g[g.length - 1]; if (l && l.d === d) l.to = mv; else g.push({ d, from: mv, to: mv }); });
  const ch = g.filter(x => x.d !== 0);
  if (!ch.length) return '';
  const rng = x => x.from === x.to ? chVolt(x.from) : `${fmt(x.from / 1000, 3)}–${chVolt(x.to)}`;
  if (ch.length <= 3) return ch.map(x => `${chMHz(x.d)} at ${rng(x)}`).join(', ');
  const lo = Math.min(...ch.map(x => x.d)), hi = Math.max(...ch.map(x => x.d));
  return `curve reshaped from ${chVolt(ch[0].from)} to ${chVolt(ch[ch.length - 1].to)} (${chMHz(lo)} to ${chMHz(hi)})`;
}
function chChanges(a, b) {
  const out = [];
  if (chMode(a) !== chMode(b)) out.push(`${chMode(a)} → ${chMode(b)}`);
  if (a.power !== b.power) out.push(`power ${a.power}% → ${b.power}%`);
  if (a.mem !== b.mem) out.push(`memory ${chMem(a.mem)} → ${chMem(b.mem)}`);
  if ((a.volt || 0) !== (b.volt || 0)) out.push(`voltage +${a.volt || 0}% → +${b.volt || 0}%`);
  if (chMode(a) !== 'Curve' && chMode(b) !== 'Curve') return out;
  const fa = chFlat(a), fb = chFlat(b);
  if (fa && !fb) out.push(`flat ${fmt(fa.clk)} MHz undervolt → full curve`);
  else if (!fa && fb) out.push(`full curve → flat at ${fmt(fb.clk)} MHz from ${chVolt(fb.mv)}`);
  else if (fa && fb && (Math.abs(fa.clk - fb.clk) > 8 || fa.mv !== fb.mv)) out.push(`flat ${fmt(fa.clk)} MHz from ${chVolt(fa.mv)} → ${fmt(fb.clk)} MHz from ${chVolt(fb.mv)}`);
  else { const t = chCurveText(chOffDiff(a, b)); if (t) out.push(t); }
  return out;
}
function chDefault() {
  const ids = [], ap = chD.slots.find(s => s.applied && s.versions.length);
  if (ap) ids.push(chCur(ap.slot).id);
  [1, 2, 3, 4, 5].forEach(n => { const c = chCur(n); if (c && ids.length < 2 && !ids.includes(c.id)) ids.push(c.id); });
  return ids;
}
function chTabsOn(id, key, val) {
  const box = document.getElementById(id); if (!box) return;
  box.querySelectorAll(`[data-${key}]`).forEach(b => b.classList.toggle('on', b.dataset[key] === String(val)));
  syncPill(box, box.querySelector('.on'));
}
function chShow(ids) {
  chPick = ids.filter(Boolean).slice(0, 3); chDrawCompare(); chDrawSlots();
  const c = document.getElementById('chCmpCard'); if (c) c.scrollIntoView({ behavior: REDUCED_MOTION() ? 'auto' : 'smooth', block: 'start' });
}

PAGES.labCurves = async function (focus) {
  const d = await api('/api/abhistory');
  if (G.page !== 'lab') return;
  chD = d; chIdx = {};
  d.slots.forEach(s => s.versions.forEach(v => { chIdx[v.id] = v; }));
  d.library.forEach(v => { chIdx[v.id] = v; });
  chPrefs(false);
  // #/lab/curves/<slot> (a profile card's Curve history button): that slot's versions below, its curve on the chart
  const fv = +focus ? chCur(+focus) : null;
  if (fv) {
    chSlot = fv.slot;
    const prev = (chPick || []).filter(id => chIdx[id]);
    if (!prev.includes(fv.id)) chPick = [fv.id, ...prev].slice(0, 3);
  }
  const any = d.slots.some(s => s.versions.length);
  const since = any ? Math.min(...d.slots.flatMap(s => s.versions.map(v => v.ts))) : null;
  const seg = (id, key, cur, opts) => `<div class="seg-tabs sm" id="${id}">${opts.map(([v, l]) => `<button class="btn ghost ${cur === v ? 'on' : ''}" data-${key}="${v}">${l}</button>`).join('')}</div>`;
  $app.innerHTML = `
    <div class="topline"><div><h1>Curve history ${info(CH_TIP)}</h1><p class="sub">Every version of your Afterburner profiles, kept automatically. Compare up to three on one chart.</p>${labTabs('curves')}</div>
      ${d.local ? `<div class="toolbar"><button class="btn" id="chOpen" title="Every version of Afterburner's profile file that GameLogger has kept">Open kept copies</button></div>` : ''}</div>
    ${!any ? `<div class="card empty"><h2>No Afterburner profiles found</h2><p>GameLogger reads the graphics card's profile file in MSI Afterburner's Profiles folder. Save a profile in Afterburner and it appears here.</p></div>` : `
    <div class="sec"><div class="sec-h"><h2>Your profile slots</h2><span class="muted">${d.unsaved ? 'What Afterburner has applied right now isn’t saved in any slot · ' : ''}history since ${fmtDay(since)} · click a slot to add it to the chart</span></div><div class="ch-slots" id="chSlots"></div></div>
    <div class="sec card" id="chCmpCard"><div class="sec-h"><h2>Compare curves ${info(CH_CMP_TIP)}</h2>
      <div class="ch-ctl">${seg('chViewTabs', 'cv', chView, [['clock', 'Clock'], ['offset', 'Offset']])}${seg('chRangeTabs', 'cr', chRange, [['focus', '0.875–1.10 V'], ['full', 'Full curve']])}</div></div>
      <div class="ch-picked" id="chPicked"></div><div id="chChart"></div><div class="ch-sum" id="chSum"></div><div id="chDiff"></div></div>
    <div class="sec card"><div class="sec-h"><h2>Version history</h2>${seg('chSlotTabs', 'hs', chSlot, d.slots.map(s => [String(s.slot), `Profile ${s.slot}`]))}</div><div id="chHist"></div></div>
    ${d.library.length ? `<div class="sec card"><div class="sec-h"><h2>Saved drafts ${info('Profile files saved in the Edited folders inside your Afterburner Backups folder. They may never have been applied, so they’re kept apart from the history. “Used” means the same settings appear in a slot’s history.')}</h2><span class="muted">${d.library.length} from your Edited folders</span></div><div id="chLib"></div></div>` : ''}`}`;
  bindLabTabs();
  const ob = document.getElementById('chOpen');
  if (ob) ob.onclick = async () => { try { await post('/api/abhistory/open', {}); toast('Opening the folder…'); } catch (e) { toast(e.message, 5000); } };
  if (!any) return;
  chDrawCompare(); chDrawSlots(); chDrawHist(); chDrawLib();
  // what was played on each version: filled in when the sessions arrive, so the page doesn't wait for them
  Promise.all([api('/api/sessions?limit=5000'), api('/api/lab')]).then(([sl, lab]) => {
    if (G.page !== 'lab' || chD !== d || !document.getElementById('chHist')) return;
    chPlay = chPlayed(sl.sessions || [], lab); chDrawHist(); chDrawSlots();
  }).catch(() => { /* the column just stays off */ });
  syncPill(document.getElementById('chViewTabs'), document.querySelector('#chViewTabs .on'), true);
  syncPill(document.getElementById('chRangeTabs'), document.querySelector('#chRangeTabs .on'), true);
  document.querySelectorAll('#chViewTabs [data-cv]').forEach(b => b.onclick = () => { chView = b.dataset.cv; chTabsOn('chViewTabs', 'cv', chView); chDrawCompare(); });
  document.querySelectorAll('#chRangeTabs [data-cr]').forEach(b => b.onclick = () => { chRange = b.dataset.cr; chTabsOn('chRangeTabs', 'cr', chRange); chDrawCompare(); chDrawSlots(); });
  document.querySelectorAll('#chSlotTabs [data-hs]').forEach(b => b.onclick = () => { chSlot = +b.dataset.hs; chDrawHist(); });
  if (fv) setTimeout(() => {                   // after the router's scroll to the top; a redraw meanwhile keeps it
    if (G.page !== 'lab' || !location.hash.startsWith('#/lab/curves/')) return;
    try { history.replaceState(null, '', '#/lab/curves'); G.pageArg = 'curves'; } catch (e) { /* ignore */ }   // used once, as on Profiles
    const c = [...document.querySelectorAll('#chSlots [data-pick]')].find(x => x.dataset.pick === fv.id);
    if (!c) return;
    chFlash = fv.id; c.classList.add('pc-flash');
    setTimeout(() => { chFlash = null; document.querySelectorAll('#chSlots .pc-flash').forEach(x => x.classList.remove('pc-flash')); }, 1700);
  }, 140);
};

function chDrawSlots() {
  const el = document.getElementById('chSlots'); if (!el) return;
  const [lo, hi] = chRange === 'focus' ? CH_FOCUS : [0, 1e9];
  el.innerHTML = chD.slots.map(s => {
    const v = chCur(s.slot);
    if (!v) return `<div class="card ch-slot off"><div class="hd"><b>Profile ${s.slot}</b></div><p class="small muted" style="margin:0">Not saved in Afterburner.</p></div>`;
    const k = (chPick || []).indexOf(v.id);
    // the GameLogger profile this slot is ("profile N"): its sessions, crashes and load numbers are on the Profiles tab
    const gp = (G.profiles || []).find(p => p.toLowerCase() === `profile ${s.slot}`);
    // how the version in the slot now has done (once the sessions are in)
    const pl = chPlay && chPlay[v.id], hurt = pl && (pl.crashes || pl.resets);
    const since = !chPlay ? '' : `<div class="small" style="color:${hurt ? 'var(--critical)' : pl ? 'var(--good-ink)' : 'var(--ink-3)'}">This version: ${!pl ? 'not played yet'
      : `${fmtPlayH(pl.h)} played, ${hurt ? [pl.crashes ? `${pl.crashes} crash${pl.crashes > 1 ? 'es' : ''}` : '', pl.resets ? `${pl.resets} driver reset${pl.resets > 1 ? 's' : ''}` : ''].filter(Boolean).join(', ') : 'no crashes'}`}</div>`;
    const stats = gp ? ` <span style="white-space:nowrap">·<a class="ch-link" href="#/lab/profiles/${encodeURIComponent(gp)}" title="${esc(gp)} on the Profiles tab: time played, crash-free hours and load numbers">Stats</a></span>` : '';
    return `<div class="card ch-slot${k >= 0 ? ' on' : ''}${chFlash === v.id ? ' pc-flash' : ''}" data-pick="${esc(v.id)}" tabindex="0" role="button" aria-pressed="${k >= 0}" title="${k >= 0 ? 'Remove from' : 'Add to'} the chart">
      <div class="hd"><b>${k >= 0 ? chKey(k) : ''}Profile ${s.slot}</b>${s.applied ? '<span class="stamp proven">Applied now</span>' : ''}</div>
      <div class="small ${s.label ? 'ink2' : 'muted'}">${esc(s.label || 'No label')}${chD.local ? ` <button class="ch-link" data-label="${s.slot}">${s.label ? 'Edit' : 'Add one'}</button>` : ''}</div>
      <canvas data-spark="${s.slot}" aria-hidden="true"></canvas>
      <div class="small">${esc(chSettings(v))}</div>
      <div class="small ink2">${esc(chShape(v))}</div>
      <div class="small muted">Last changed ${fmtDay(v.ts)} · ${s.versions.length} version${s.versions.length === 1 ? '' : 's'}${stats}</div>${since}</div>`;
  }).join('');
  el.querySelectorAll('canvas[data-spark]').forEach(cv => {
    const v = chCur(+cv.dataset.spark), k = (chPick || []).indexOf(v.id);
    Charts.spark(cv, (v.points || []).filter(p => p[0] >= lo && p[0] <= hi).map(chEff), { accent: k >= 0 ? CH_COLORS[k] : '--ink-3' });
  });
  el.querySelectorAll('[data-pick]').forEach(c => {
    const go = () => {
      const id = c.dataset.pick;
      if (chPick.includes(id)) { if (chPick.length > 1) chPick = chPick.filter(x => x !== id); else return toast('Keep at least one curve on the chart'); }
      else if (chPick.length >= 3) return toast('The chart holds three curves: remove one first');
      else chPick = [...chPick, id];
      chDrawCompare(); chDrawSlots();
    };
    c.onclick = (e) => { if (!e.target.closest('[data-label], a')) go(); };
    c.onkeydown = (e) => { if ((e.key === 'Enter' || e.key === ' ') && e.target === c) { e.preventDefault(); go(); } };
  });
  el.querySelectorAll('[data-label]').forEach(b => b.onclick = (e) => { e.stopPropagation(); chLabelDialog(+b.dataset.label); });
}

function chOptions() {
  const opt = (v, text) => `<option value="${esc(v.id)}" ${chPick.includes(v.id) ? 'disabled' : ''}>${esc(text)}</option>`;
  return chD.slots.filter(s => s.versions.length).map(s => `<optgroup label="${esc(`Profile ${s.slot}${s.label ? ' · ' + s.label : ''}`)}">${s.versions.slice().reverse().map(v =>
    opt(v, (chIsNow(v) ? `Now (since ${fmtDay(v.ts)})` : fmtWhen(v.ts)) + (v.note ? ` · ${v.note}` : ''))).join('')}</optgroup>`).join('')
    + (chD.library.length ? `<optgroup label="Saved drafts">${chD.library.slice().reverse().map(v => opt(v, v.where)).join('')}</optgroup>` : '');
}

function chDrawCompare() {
  const host = document.getElementById('chChart'); if (!host) return;
  chPick = (chPick || []).filter(id => chIdx[id]).slice(0, 3);
  if (!chPick.length) chPick = chDefault();
  chPrefs(true);
  const V = chPick.map(id => chIdx[id]);
  const pk = document.getElementById('chPicked');
  pk.innerHTML = V.map((v, i) => `<span class="chip"><span class="key" style="background:var(${CH_COLORS[i]})"></span>${esc(chName(v))}${V.length > 1 ? `<button class="chip-x" data-unpick="${esc(v.id)}" aria-label="Remove from the chart" title="Remove">×</button>` : ''}</span>`).join('')
    + (V.length < 3 ? `<select id="chAdd" aria-label="Add a curve to the chart"><option value="">+ Add a curve…</option>${chOptions()}</select>` : '');
  pk.querySelectorAll('[data-unpick]').forEach(b => b.onclick = () => { chPick = chPick.filter(x => x !== b.dataset.unpick); chDrawCompare(); chDrawSlots(); });
  const add = pk.querySelector('#chAdd');
  if (add) add.onchange = () => { if (add.value) { chPick = [...chPick, add.value].slice(0, 3); chDrawCompare(); chDrawSlots(); } };
  if (!V.length) { host.innerHTML = '<p class="muted">Pick a profile slot above.</p>'; return; }
  const [lo, hi] = chRange === 'focus' ? CH_FOCUS : [0, 1e9];
  const mvs = [...new Set(V.flatMap(v => (v.points || []).map(p => p[0]).filter(mv => mv >= lo && mv <= hi)))].sort((a, b) => a - b);
  const maps = V.map(v => new Map((v.points || []).map(p => [p[0], p])));
  const val = p => chView === 'offset' ? p[2] : chEff(p);
  Charts.line(host, {
    x: mvs.map(mv => mv / 1000), height: 320, unit: 'MHz', legend: false, valueLabels: true,
    fmtY: y => fmt(y), fmtX: x => fmt(x, 3) + ' V',
    series: V.map((v, i) => ({ name: chName(v), color: CH_COLORS[i], width: 2, values: mvs.map(mv => maps[i].has(mv) ? val(maps[i].get(mv)) : null) })),
  });
  // each curve's settings, then what's different from the first one
  document.getElementById('chSum').innerHTML = V.map((v, i) => `<div>${chKey(i)}<b>${esc(chName(v))}</b>${v.note ? ` <span class="muted">“${esc(v.note)}”</span>` : ''}
      <div class="small ink2 ch-ind">${esc([chSettings(v), chShape(v)].filter(Boolean).join(' · '))}</div></div>`).join('')
    + V.slice(1).map((v, i) => { const c = chChanges(V[0], v);
      return `<div class="ch-vs">${chKey(i + 1)}<b>${esc(chName(v))}</b> compared with <b>${esc(chName(V[0]))}</b>: ${c.length ? esc(c.map(chCap).join(' · ')) : 'same settings'}</div>`; }).join('');
  // the voltage points that differ, with the exact change
  const dEl = document.getElementById('chDiff');
  if (V.length < 2) { dEl.innerHTML = '<p class="small muted" style="margin-top:12px">Add a second curve to see exactly what’s different at each voltage.</p>'; return; }
  const rows = mvs.filter(mv => V.slice(1).some((v, i) => { const a = maps[0].get(mv), b = maps[i + 1].get(mv); return a && b && chPtDiff(a, b) !== 0; }));
  if (!rows.length) { dEl.innerHTML = `<p class="small muted" style="margin-top:12px">No curve differences ${chRange === 'focus' ? 'between 0.875 and 1.10 V' : 'anywhere on the curve'}.</p>`; return; }
  let open = false; try { open = localStorage.getItem('glCurveDiff') === '1'; } catch (e) { /* private mode */ }
  dEl.innerHTML = `<details class="eff-more"${open ? ' open' : ''} ontoggle="try{localStorage.setItem('glCurveDiff',this.open?'1':'0')}catch(e){}">
    <summary>Voltage points that differ (${rows.length})</summary>
    <div class="tablewrap"><table><thead><tr><th>Voltage</th>${V.map((v, i) => `<th class="n">${chKey(i)}${esc(chName(v))}</th>`).join('')}</tr></thead><tbody>
    ${rows.map(mv => `<tr><td class="tnum">${chVolt(mv)}</td>${V.map((v, i) => {
      const p = maps[i].get(mv); if (!p) return '<td class="n muted">–</td>';
      let dd = '';
      const a = maps[0].get(mv);
      if (i > 0 && a) { const df = chPtDiff(a, p); if (df) dd = ` <span class="delta ${df > 0 ? 'better' : 'worse'}">(${df > 0 ? '+' : '−'}${Math.abs(df)})</span>`; }
      return `<td class="n">${fmt(val(p))} MHz${dd}</td>`;
    }).join('')}</tr>`).join('')}
    </tbody></table></div><p class="small muted" style="margin:8px 0 0">In brackets: the change compared with the first curve, ignoring the few MHz Afterburner's base curve drifts with GPU temperature.</p></details>`;
}

function chDrawHist() {
  const el = document.getElementById('chHist'); if (!el) return;
  if (!chSlot || !chD.slots.some(s => s.slot === chSlot && s.versions.length))
    chSlot = (chD.slots.find(s => s.applied && s.versions.length) || chD.slots.find(s => s.versions.length) || chD.slots[0]).slot;
  chPrefs(true);
  chTabsOn('chSlotTabs', 'hs', chSlot);
  const s = chD.slots.find(x => x.slot === chSlot), vs = s.versions;
  if (!vs.length) { el.innerHTML = '<p class="muted">No copies of this slot found.</p>'; return; }
  const src = v => v.source === 'live' ? 'Saved in Afterburner' : v.where === 'GameLogger daily backup' ? v.where : `Backup: ${v.where}`;
  const same = v => {
    const f = v.same_as && chIdx[v.same_as]; if (!f) return '';
    return `<div class="small ink2">${f.slot === v.slot ? `Back to how it was on ${fmtWhen(f.ts)}` : `Same as Profile ${f.slot} on ${fmtWhen(f.ts)}`}</div>`;
  };
  el.innerHTML = `${s.label ? `<p class="small ink2" style="margin:0 0 10px">${esc(s.label)}</p>` : ''}
    <div class="tablewrap"><table><thead><tr><th>Saved</th>${chPlay ? `<th>Played on it ${info(CH_PLAY_TIP)}</th>` : ''}<th>What changed</th><th>Settings</th><th></th></tr></thead><tbody>
    ${vs.map((v, i) => ({ v, prev: vs[i - 1] })).reverse().map(({ v, prev }) => {
      const now = chIsNow(v), ch = prev ? chChanges(prev, v) : null;
      return `<tr>
        <td class="ch-when"><b class="nw">${fmtWhen(v.ts)}</b>${now ? ' <span class="stamp proven">Now</span>' : ''}<div class="small muted">${esc(src(v))}</div></td>
        ${chPlay ? `<td class="ch-played">${chPlayedCell(chPlay[v.id])}</td>` : ''}
        <td>${ch ?(ch.length ? esc(ch.map(chCap).join(' · ')) : '<span class="muted">Same curve (only Afterburner\'s base curve moved)</span>') : '<span class="muted">Earliest copy found</span>'}${same(v)}${v.note ? `<div class="small">“${esc(v.note)}”</div>` : ''}</td>
        <td class="small ink2">${esc(chSettings(v))}<div>${esc(chShape(v))}</div></td>
        <td><div class="ch-acts">${!now ? chSmallBtn(`data-cmp-now="${esc(v.id)}"`, 'Compare with now') : ''}${prev ? chSmallBtn(`data-cmp-prev="${esc(v.id)}"`, 'vs previous') : ''}${chD.local ? chSmallBtn(`data-note="${esc(v.id)}"`, v.note ? 'Edit note' : 'Note') : ''}</div></td></tr>`;
    }).join('')}</tbody></table></div>`;
  el.querySelectorAll('[data-cmp-now]').forEach(b => b.onclick = () => chShow([chCur(chSlot).id, b.dataset.cmpNow]));
  el.querySelectorAll('[data-cmp-prev]').forEach(b => b.onclick = () => { const i = vs.findIndex(x => x.id === b.dataset.cmpPrev); if (i > 0) chShow([vs[i - 1].id, vs[i].id]); });
  el.querySelectorAll('[data-note]').forEach(b => b.onclick = () => chNoteDialog(b.dataset.note));
}

function chDrawLib() {
  const el = document.getElementById('chLib'); if (!el) return;
  el.innerHTML = `<details class="eff-more" style="margin-top:0"><summary>Show the ${chD.library.length} saved drafts</summary>
    <div class="tablewrap"><table><thead><tr><th>Draft</th><th>For</th><th>Saved</th><th>Curve</th><th></th></tr></thead><tbody>
    ${chD.library.slice().reverse().map(v => { const h = v.in_history && chIdx[v.in_history]; return `<tr>
      <td>${esc(v.where)}${h ? `<div class="small ink2">Used: same as Profile ${h.slot} on ${fmtWhen(h.ts)}</div>` : ''}${v.note ? `<div class="small">“${esc(v.note)}”</div>` : ''}</td>
      <td class="nw">Profile ${v.slot}</td><td class="nw">${fmtWhen(v.ts)}</td><td class="small ink2">${esc(chShape(v))}</td>
      <td><div class="ch-acts">${chSmallBtn(`data-lib="${esc(v.id)}"`, `Compare with Profile ${v.slot} now`)}${chD.local ? chSmallBtn(`data-note="${esc(v.id)}"`, v.note ? 'Edit note' : 'Note') : ''}</div></td></tr>`; }).join('')}
    </tbody></table></div></details>`;
  el.querySelectorAll('[data-lib]').forEach(b => b.onclick = () => { const v = chIdx[b.dataset.lib], c = chCur(v.slot); chShow([c && c.id, v.id]); });
  el.querySelectorAll('[data-note]').forEach(b => b.onclick = () => chNoteDialog(b.dataset.note));
}

function chTextDialog(title, sub, value, placeholder, maxlength, onSave) {
  modal(`<h2>${esc(title)}</h2><p class="small ink2" style="margin:0">${esc(sub)}</p>
    <input type="text" id="chTxt" maxlength="${maxlength}" value="${esc(value)}" placeholder="${esc(placeholder)}">
    <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn primary" data-ok>Save</button></div>`, (box, close) => {
    const inp = box.querySelector('#chTxt'); inp.focus(); inp.select();
    box.querySelector('[data-x]').onclick = close;
    const save = async () => { try { await onSave(inp.value); close(); route(true); } catch (e) { toast(e.message, 5000); } };
    box.querySelector('[data-ok]').onclick = save;
    inp.onkeydown = (e) => { if (e.key === 'Enter') save(); };
  });
}
function chLabelDialog(slot) {
  const s = chD.slots.find(x => x.slot === slot);
  chTextDialog(`Label Profile ${slot}`, 'What this slot is for. It shows on the Profiles tab and in per-game profile switching too.', s.label || '',
    'For example: Main overclock', 80, async (label) => { await post('/api/abhistory/label', { slot, label }); toast('Label saved'); if (typeof loadProfiles === 'function') loadProfiles(); });
}
function chNoteDialog(id) {
  const v = chIdx[id]; if (!v) return;
  chTextDialog('Note', chName(v), v.note || '', 'For example: crashed after an hour around 1.000 V', 200,
    async (note) => { await post('/api/abhistory/note', { id, note }); toast(note.trim() ? 'Note saved' : 'Note removed'); });
}
