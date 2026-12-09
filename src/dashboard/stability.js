// GameLogger dashboard - Stability test (a mode of the Clock sweep tab): loop benchmarks and games for a set time,
// stop at the first crash. The engine is ClockSweep/stability.py; this draws the form, the live view and the results.

const ST_KIND = { '3dmark': '3DMark', cmd_bench: 'Benchmark', taught_bench: 'Menu benchmark', roam: 'Roam' };
const ST_RUN_S = { '3dmark': 170, cmd_bench: 150 };
const ST_FAIL = { crash: 'Crash', hang: 'Stopped responding', tdr: 'Driver reset', whea: 'WHEA error', regression: 'VRAM / slowdown',
  safety: 'Safety stop', telemetry: 'Telemetry lost', dialog: 'Error box', stall: 'GPU went idle', launch: "Didn't start",
  stopped: 'Stopped', error: 'Error', bsod: 'Blue screen', system_crash: 'PC crash', restart: 'PC restarted', engine: 'Engine stopped' };
const ST_BLAME = { mod: 'Mod DLL', driver: 'NVIDIA driver', game: 'Game code', whea_pcie: 'PCIe / GPU WHEA', whea_cpu: 'CPU WHEA' };
const ST_RES = { passed: ['Passed', 'good'], failed: ['Failed', 'bad'], stopped: ['Stopped', 'meh'], interrupted: ['Interrupted', 'bad'],
  error: ['Error', 'meh'], running: ['Running', 'meh'] };
const ST_LIMIT = { core: { name: 'Core curve', step: 15, hint: 'Shifts your Profile curve down a step after each crash (start 0 = your curve as it is)' },
  vram: { name: 'VRAM', step: 250, hint: 'Lowers the memory offset a step after each crash' },
  xbar: { name: 'XBAR', step: 50, hint: 'Lowers the XBAR offset in mVolt+ a step after each crash' } };
const ST_MODES = { single: 'One test', cycle: 'Cycle through', limit: 'Find my limit', curve: 'Target curve' };
const ST_MODE_TXT = {
  single: 'Runs one benchmark again and again, or roams one game, for the time you set.',
  cycle: 'Takes turns, sharing the time equally: the minutes next to each test are the turn length you\'d like, and it picks the whole number of rounds that fits your total so every test gets the same time.',
  limit: 'Runs the ticked tests at a setting; if anything crashes it lowers that setting a step and tries again, until one level passes.',
  curve: 'Caps your GPU curve ceiling on the scratch slot and steers live RTSS framerate so a game sits at the exact voltage point, band, or step-by-step curve scan you want to test.',
};

const stLS = (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } };
const stSave = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode */ } };
let stMode = stLS('glStabMode2', 'single');
let stData = null, stSel = null, stShowTok = 0, stLastBusy = null, stHistSig = '';
const stPick = stLS('glStabPick', {});          // test id -> { on, minutes }
let stSingle = stLS('glStabSingle', null);      // test id picked in "One test" mode
let stTotal = stLS('glStabTotal', 60);
const stOpt = Object.assign({ sync: false, whea: true, swings: true, frames: true, cap: false, capFps: 60, idleCheck: false, stopReg: true, profile: 'now' }, stLS('glStabOpt', {}));
const stLim = Object.assign({ what: 'core', start: 0, step: 15, count: 6, levelMin: 20, confirmMin: 0, fromMv: 0 }, stLS('glStabLim', {}));
const stCurve = Object.assign({ sub: 'point', mv: 950, loMv: 925, hiMv: 975, stepMv: 25, stepMin: 5, scanPts: [], rtss: true, live: true }, stLS('glStabCurve', {}));
const stChecked = new Set();
let stDismissedId = stLS('glStabDismiss', '');
let stClockTimer = null, stLogPaused = false, stLiveKey = '';
let stTelCtx = null, stLiveTel = { key: '', charts: [], grp: null, lanes: null, readout: null };

function stTests() {
  const d = stData || { games: [], cals: [] };
  const out = d.cals.map(n => ({ test: '3dmark:' + n, name: '3DMark ' + n, kind: '3dmark', ready: true, sub: 'Opens, runs, reads the score, closes, repeats' }));
  for (const g of d.games) out.push({ test: g.id, name: g.name, kind: g.type, ready: g.ready, sub: g.type_text, game: g });
  return out;
}

function stRunEstimate(t) {
  if (t.kind === 'taught_bench') return ((t.game && t.game.bench_s) || 90) + ((t.game && t.game.repeat_steps) ? 20 : 100);
  return ST_RUN_S[t.kind] || null;
}

// ---------------------------------------------------------------- plans
function stCurveScanList() {
  if (Array.isArray(stCurve.scanPts) && stCurve.scanPts.length) return [...stCurve.scanPts].sort((a, b) => a - b);
  let lo = Math.max(800, Math.min(1125, +stCurve.loMv || 875));
  let hi = Math.max(800, Math.min(1125, +stCurve.hiMv || 1025));
  if (lo > hi) [lo, hi] = [hi, lo];
  const step = Math.max(10, Math.min(100, +stCurve.stepMv || 25));
  const pts = [];
  for (let v = lo; v <= hi && pts.length < 20; v += step) pts.push(Math.round(v));
  return pts.length ? pts : [lo];
}

function stCurvePts() {
  const k = String(stOpt.profile || 'now');
  return (stData && stData.curve_profiles && stData.curve_profiles[k]) || (stData && stData.curve_pts) || [];
}

function stProfLabel(p) {
  return p === 'stock' ? 'at stock clocks' : /^\d$/.test(String(p)) ? `on Profile${p}` : 'on applied clocks';
}

function stCurveMhzAt(pts, mv) {
  if (!pts || !pts.length) return null;
  let best = null;
  for (const p of pts) if (p.mv <= mv + 0.5) best = p.mhz;
  return best != null ? best : pts[0].mhz;
}

function stCurrentPlan() {
  const tests = stTests();
  const items = stMode === 'single' ? (stSingle ? [{ test: stSingle, minutes: stTotal }] : [])
    : tests.filter(t => t.ready && stPick[t.test] && stPick[t.test].on).map(t => ({ test: t.test, minutes: stPick[t.test].minutes || 10 }));
  return { mode: stMode, items, total_min: stTotal, options: { ...stOpt }, search: stMode === 'limit' ? { ...stLim } : null,
    curve: stMode === 'curve' ? { ...stCurve, scanPts: [...(stCurve.scanPts || [])] } : null };
}

function stBuiltinPlans() {
  const tests = stTests().filter(t => t.ready);
  const bench = tests.filter(t => t.kind === '3dmark' || t.kind === 'cmd_bench');
  const out = [];
  if (bench.length) out.push({ name: 'Quick 15-min check', builtin: true, mode: bench.length > 1 ? 'cycle' : 'single', total_min: 15,
    items: bench.slice(0, 2).map(t => ({ test: t.test, minutes: bench.length > 1 ? 7 : 15 })), options: { swings: true, frames: true, cap: false, profile: 'now' } });
  if (tests.length) out.push({ name: 'Overnight cycle (8 h)', builtin: true, mode: 'cycle', total_min: 480,
    items: tests.map(t => ({ test: t.test, minutes: t.kind === 'roam' ? 30 : 20 })), options: { swings: true, frames: true, cap: true, capFps: 60, profile: 'now' } });
  return out;
}

function stApplyPlan(p) {
  stMode = (p.mode === 'cycle' || p.mode === 'limit' || p.mode === 'curve') ? p.mode : 'single';
  Object.values(stPick).forEach(x => { x.on = false; });
  for (const it of p.items || []) {
    stPick[it.test] = stPick[it.test] || { on: false, minutes: 10 };
    stPick[it.test].on = true;
    if (p.mode !== 'single') stPick[it.test].minutes = it.minutes;
  }
  if (stMode === 'single' && p.items && p.items[0]) stSingle = p.items[0].test;
  stTotal = p.total_min || stTotal;
  Object.assign(stOpt, p.options || {});
  if (p.search) Object.assign(stLim, p.search);
  if (p.curve) Object.assign(stCurve, p.curve);
  stPersist();
  stBindForm();
  toast(`Loaded “${p.name}”`);
}

function stPersist() {
  stSave('glStabMode2', stMode); stSave('glStabTotal', stTotal); stSave('glStabOpt', stOpt);
  stSave('glStabLim', stLim); stSave('glStabCurve', stCurve); stSave('glStabSingle', stSingle); stSave('glStabPick', stPick);
}

// ---------------------------------------------------------------- the form
function stPlanText() {
  const el = document.getElementById('stPlan'); if (!el) return;
  const tests = stTests(), total = Math.max(1, stTotal) * 60;
  const pills = (xs) => xs.map(x => `<span class="sw-step-pill">${esc(x)}</span>`).join('<span class="muted">→</span>');
  const picked = stMode === 'single' ? tests.filter(x => x.test === stSingle) : tests.filter(t => t.ready && stPick[t.test] && stPick[t.test].on);
  const hasRoam = picked.some(t => t.kind === 'roam'), hasGame = picked.some(t => t.kind !== '3dmark');
  const extras = [stOpt.swings && hasRoam ? 'light-load swings in roams' : null, stOpt.cap && hasGame ? `every other game run capped at ${stOpt.capFps} fps` : null,
    stOpt.profile === 'stock' ? 'at stock clocks' : /^\d$/.test(String(stOpt.profile)) ? `on Profile${stOpt.profile}` : null].filter(Boolean);
  const ex = extras.length && stMode !== 'limit' ? `<span class="muted">· ${esc(extras.join(' · '))}</span>` : '';
  if (stMode === 'single') {
    const t = tests.find(x => x.test === stSingle && x.ready);
    if (!t) { el.innerHTML = '<span class="muted">Pick a test that\'s ready.</span>'; return; }
    const per = stRunEstimate(t);
    el.innerHTML = `<span class="muted">${t.kind === 'roam' ? `Loads your save and roams for ${fmtDur(total)}` : `Runs it again and again for ${fmtDur(total)}${per ? ` (about ${Math.max(1, Math.round(total / per))} runs)` : ''}`}:</span>${pills([t.name])}${ex}`;
    return;
  }
  const on = tests.filter(t => t.ready && stPick[t.test] && stPick[t.test].on);
  if (!on.length) { el.innerHTML = `<span class="muted">Tick ${stMode === 'cycle' ? 'two or more tests to cycle through' : 'the tests to run at each level'}.</span>`; return; }
  if (stMode === 'limit') {
    const L = ST_LIMIT[stLim.what], vals = [];
    const cnt = Math.max(1, stLim.count || 1), step = Math.max(5, stLim.step || 5), lmin = Math.max(3, stLim.levelMin || 3), cmin = Math.max(0, stLim.confirmMin || 0);
    for (let k = 0; k < cnt; k++) vals.push(stLim.start - step * k);
    const lab = v => stLim.what === 'core' ? signed(v, 0, ' MHz') : stLim.what === 'vram' ? (v >= 0 ? `+${v}` : String(v)) : signed(v, 0, '');
    el.innerHTML = `<span class="muted">${esc(L.name)}: each level runs ${esc(on.map(t => t.name).join(' + '))} for ${lmin} min${cmin ? ` (+${cmin} min confirm)` : ''}, stopping at the first level that passes (up to ${fmtDur((cnt * lmin + cmin) * 60)}):</span>` + pills(vals.map(lab));
    return;
  }
  if (stMode === 'curve') {
    const pts = stCurvePts(), profTxt = esc(stProfLabel(stOpt.profile));
    const sub = stCurve.sub || 'point';
    if (sub === 'scan') {
      const scanPts = stCurveScanList(), live = stCurve.live !== false;
      if (live) {
        const per = Math.max(0.5, stTotal / Math.max(1, scanPts.length));
        el.innerHTML = `<span class="muted">Live curve scan ${profTxt}: stays in the game for ${fmtDur(total)}, cycling ${scanPts.length} points (~${fmt(per, per < 5 ? 1 : 0)} min each)${stCurve.rtss ? ' · live RTSS cap' : ''}:</span>`
          + pills(scanPts.map(v => `${v} mV`));
      } else {
        const smin = Math.max(2, +stCurve.stepMin || 5);
        el.innerHTML = `<span class="muted">Curve scan ${profTxt}: tests ${esc(on.map(t => t.name).join(' + '))} for ${smin} min at each voltage (${fmtDur(scanPts.length * smin * 60)} total)${stCurve.rtss ? ' · live RTSS cap' : ''}:</span>`
          + pills(scanPts.map(v => `${v} mV`));
      }
      return;
    }
    const lo = sub === 'point' ? stCurve.mv : Math.min(stCurve.loMv, stCurve.hiMv);
    const hi = sub === 'point' ? stCurve.mv : Math.max(stCurve.loMv, stCurve.hiMv);
    const mhz = stCurveMhzAt(pts, hi);
    const targetTxt = sub === 'point' ? `${hi} mV${mhz ? ` (${mhz} MHz)` : ''}` : `${lo}–${hi} mV${mhz ? ` (ceiling ${mhz} MHz)` : ''}`;
    el.innerHTML = `<span class="muted">Target curve (${esc(targetTxt)}, ${profTxt}): runs ${esc(on.map(t => t.name).join(' + '))} for ${fmtDur(total)}${stCurve.rtss ? ' · live RTSS cap' : ''}:</span>`
      + pills([sub === 'point' ? `${hi} mV ceiling` : `${lo}–${hi} mV band`]);
    return;
  }
  // same sums as stability._equal_turns: whole rounds at about the minutes you set, every test the same share
  const pref = on.reduce((a, t) => a + (stPick[t.test].minutes || 10), 0) / on.length;
  const rounds = Math.max(1, Math.round(total / 60 / (pref * on.length))), per = total / 60 / (rounds * on.length);
  el.innerHTML = `<span class="muted">Equal turns for ${fmtDur(total)}: ${rounds} round${rounds > 1 ? 's' : ''} of ${fmt(per, per % 1 ? 1 : 0)} min each, so every test gets ${fmtDur(total / on.length)} (load and launch time is shared out evenly):</span>`
    + pills(on.map(t => `${t.name} ${fmt(per, per % 1 ? 1 : 0)} min`)) + ex;
}

function stPickerHTML() {
  const tests = stTests(), ready = tests.filter(t => t.ready), unready = tests.filter(t => !t.ready);
  if (stMode === 'single' && !ready.some(t => t.test === stSingle)) stSingle = (ready[0] || {}).test || null;
  const multi = stMode !== 'single';
  const cards = ready.length ? `<div class="st-pick-grid">${ready.map(t => {
    const p = stPick[t.test] || (stPick[t.test] = { on: false, minutes: t.kind === 'roam' ? 15 : 10 });
    const checked = multi ? p.on : t.test === stSingle;
    return `<div class="st-row ${checked ? 'on' : ''}">
      <label style="display:contents;cursor:pointer">
        <input type="${multi ? 'checkbox' : 'radio'}" name="stPick" data-st="${esc(t.test)}" ${checked ? 'checked' : ''}>
        <span class="st-name"><b>${esc(t.name)}</b><span class="small muted">${esc(ST_KIND[t.kind] || t.kind)}</span></span>
      </label>
      ${stMode === 'cycle' ? `<span class="st-min"><input type="number" min="1" max="600" value="${p.minutes}" data-st-min="${esc(t.test)}" aria-label="${esc(t.name)} minutes"> min</span>` : ''}
    </div>`;
  }).join('')}</div>` : `<div class="st-unready-bar"><span>No games or 3DMark calibrations are ready yet.</span><button type="button" class="btn primary" data-go-setup style="padding:4px 10px;font-size:12px">Open Setup</button></div>`;
  const noCal = !((stData && stData.cals) || []).length;
  const setupN = unready.length + (noCal ? 1 : 0);
  const tail = ready.length && setupN ? `<div class="st-unready-bar"><span>${setupN} item${setupN === 1 ? '' : 's'} not set up yet${unready.length ? ` (${esc(unready.map(t => t.name).join(', '))})` : ''}</span><button type="button" class="btn ghost" data-go-setup style="padding:3px 9px;font-size:12px">Open Setup →</button></div>` : '';
  return cards + tail;
}

function stPlansHTML() {
  const plans = stBuiltinPlans().concat((stData.plans || []).map(p => ({ ...p, builtin: false })));
  if (!plans.length) return '';
  return `<div class="st-plans"><span class="small muted">Quick load:</span>${plans.map((p, i) => `<span class="st-plan ${p.builtin ? 'builtin' : ''}">
      <button class="btn ghost" data-plan="${i}">${esc(p.name)}</button>${p.builtin ? '' : `<button class="chip-x" data-plan-del="${esc(p.name)}" title="Delete this plan">×</button>`}</span>`).join('')}</div>`;
}

function stSwitch(id, label, hint, on, tip = '') {
  return `<div class="st-opt-row"><div><div class="lbl">${label}${tip ? infoTip(tip) : ''}</div>${hint ? `<div class="hint">${hint}</div>` : ''}</div><label class="switch"><input type="checkbox" id="${id}" ${on ? 'checked' : ''}><span></span></label></div>`;
}

function stMountVfChart(wrap, pts, onPick) {
  if (!wrap || !pts || pts.length < 2) return;
  if (wrap._vfCleanup) { wrap._vfCleanup(); wrap._vfCleanup = null; }
  const sub = stCurve.sub || 'point';
  const loBand = Math.min(+stCurve.loMv || 925, +stCurve.hiMv || 975);
  const hiBand = Math.max(+stCurve.loMv || 925, +stCurve.hiMv || 975);
  const targetMv = Math.max(800, Math.min(1125, +stCurve.mv || 950));
  const ceilMv = sub === 'point' ? targetMv : hiBand;
  const scanSel = new Set(stCurveScanList());
  const minV = Math.min(825, pts[0].mv), maxV = Math.max(1090, pts[pts.length - 1].mv);
  const allM = pts.map(p => p.mhz);
  const T = Charts.ticks(Math.min(...allM) - 50, Math.max(...allM) + 50, 3);
  const ceilMhz = stCurveMhzAt(pts, ceilMv) ?? pts[pts.length - 1].mhz;
  const FONT = '11px Bahnschrift, "DIN Alternate", "Segoe UI", system-ui, sans-serif';
  const FONT_BD = '600 11.5px Bahnschrift, "DIN Alternate", "Segoe UI", system-ui, sans-serif';
  const H = 186;

  wrap.classList.add('chart');
  wrap.textContent = '';
  const stage = document.createElement('div'); stage.style.position = 'relative';
  const cv = document.createElement('canvas');
  const ov = document.createElement('canvas'); ov.className = 'ov';
  const tip = document.createElement('div'); tip.className = 'tip';
  stage.append(cv, ov); wrap.append(stage, tip);

  let W = 0, P = null, xOf = null, yOf = null, hoverPt = null;
  const setup = (el, w, h) => {
    const dpr = window.devicePixelRatio || 1;
    el.width = Math.round(w * dpr); el.height = Math.round(h * dpr);
    el.style.width = w + 'px'; el.style.height = h + 'px';
    const ctx = el.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); return ctx;
  };

  const drawBase = () => {
    const w = wrap.clientWidth;
    if (!w) return;
    W = w;
    const ctx = setup(cv, w, H); setup(ov, w, H);
    ctx.font = FONT;
    const lw = Math.max(40, ...T.list.map(v => ctx.measureText(fmt(v)).width)) + 12;
    P = { l: lw, r: 16, t: 16, b: 26 };
    xOf = mv => P.l + ((mv - minV) / Math.max(1, maxV - minV)) * (w - P.l - P.r);
    yOf = mhz => H - P.b - ((mhz - T.lo) / Math.max(1, T.hi - T.lo)) * (H - P.t - P.b);
    const acc = Charts.col('--accent');

    // Dashed grid
    ctx.strokeStyle = Charts.col('--grid'); ctx.lineWidth = 1;
    ctx.save(); ctx.setLineDash([2, 3]);
    T.list.forEach(m => { const y = Math.round(yOf(m)) + 0.5; ctx.beginPath(); ctx.moveTo(P.l, y); ctx.lineTo(w - P.r, y); ctx.stroke(); });
    [850, 900, 950, 1000, 1050].filter(v => v >= minV && v <= maxV).forEach(v => {
      const x = Math.round(xOf(v)) + 0.5; ctx.beginPath(); ctx.moveTo(x, P.t); ctx.lineTo(x, H - P.b); ctx.stroke();
    });
    ctx.restore();
    ctx.fillStyle = Charts.col('--ink-3'); ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
    T.list.forEach(m => ctx.fillText(fmt(m), P.l - 7, Math.round(yOf(m)) + 0.5));
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    [850, 900, 950, 1000, 1050].filter(v => v >= minV && v <= maxV).forEach(v => ctx.fillText(String(v), xOf(v), H - P.b + 6));
    ctx.strokeStyle = Charts.col('--axis'); ctx.beginPath(); ctx.moveTo(P.l, H - P.b + 0.5); ctx.lineTo(w - P.r, H - P.b + 0.5); ctx.stroke();

    // Soft curve area fill + line
    ctx.beginPath(); ctx.moveTo(xOf(pts[0].mv), H - P.b);
    pts.forEach(p => ctx.lineTo(xOf(p.mv), yOf(p.mhz)));
    ctx.lineTo(xOf(pts[pts.length - 1].mv), H - P.b); ctx.closePath();
    const g = ctx.createLinearGradient(0, P.t, 0, H - P.b);
    g.addColorStop(0, swAlpha(acc, 0.14)); g.addColorStop(1, swAlpha(acc, 0.01));
    ctx.fillStyle = g; ctx.fill();

    ctx.strokeStyle = Charts.col('--ink-2'); ctx.lineWidth = 2; ctx.lineJoin = 'round'; ctx.lineCap = 'round';
    ctx.beginPath(); pts.forEach((p, idx) => idx ? ctx.lineTo(xOf(p.mv), yOf(p.mhz)) : ctx.moveTo(xOf(p.mv), yOf(p.mhz))); ctx.stroke();

    // Target point / band / scan overlay
    if (sub === 'point') {
      const x1 = xOf(Math.max(minV, targetMv - 10)), x2 = xOf(Math.min(maxV, targetMv + 10));
      const xc = xOf(targetMv), yc = yOf(ceilMhz);
      ctx.fillStyle = swAlpha(acc, 0.14); ctx.fillRect(x1, P.t, Math.max(4, x2 - x1), H - P.t - P.b);
      ctx.save(); ctx.setLineDash([5, 4]); ctx.strokeStyle = acc; ctx.lineWidth = 1.8;
      ctx.beginPath(); ctx.moveTo(xc, yc); ctx.lineTo(w - P.r, yc); ctx.stroke(); ctx.restore();
      ctx.beginPath(); ctx.arc(xc, yc, 9.5, 0, 7); ctx.fillStyle = swAlpha(acc, 0.22); ctx.fill();
      ctx.beginPath(); ctx.arc(xc, yc, 5, 0, 7); ctx.fillStyle = acc; ctx.fill();
      ctx.lineWidth = 2; ctx.strokeStyle = Charts.col('--panel'); ctx.stroke();
      const lbl = `${targetMv} mV · ${fmt(ceilMhz)} MHz`;
      ctx.font = FONT_BD;
      const bw = ctx.measureText(lbl).width + 12;
      const bx = Math.min(w - P.r - bw - 2, Math.max(P.l + 4, xc + 10));
      const by = Math.max(P.t + 2, yc - 24);
      ctx.fillStyle = Charts.col('--panel'); ctx.globalAlpha = 0.92; swRrect(ctx, bx, by, bw, 18, 4.5); ctx.fill(); ctx.globalAlpha = 1;
      ctx.strokeStyle = swAlpha(acc, 0.5); ctx.lineWidth = 1; swRrect(ctx, bx, by, bw, 18, 4.5); ctx.stroke();
      ctx.fillStyle = Charts.col('--ink'); ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.fillText(lbl, bx + 6, by + 9.5);
    } else if (sub === 'band') {
      const x1 = xOf(Math.max(minV, loBand)), x2 = xOf(Math.min(maxV, hiBand)), yc = yOf(ceilMhz);
      ctx.fillStyle = swAlpha(acc, 0.15); ctx.fillRect(x1, P.t, Math.max(4, x2 - x1), H - P.t - P.b);
      ctx.save(); ctx.setLineDash([5, 4]); ctx.strokeStyle = acc; ctx.lineWidth = 1.8;
      ctx.beginPath(); ctx.moveTo(x2, yc); ctx.lineTo(w - P.r, yc); ctx.stroke(); ctx.restore();
      ctx.strokeStyle = acc; ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.moveTo(x1, P.t); ctx.lineTo(x1, H - P.b); ctx.moveTo(x2, P.t); ctx.lineTo(x2, H - P.b); ctx.stroke();
      const lbl = `${loBand}–${hiBand} mV (cap ${fmt(ceilMhz)} MHz)`;
      ctx.font = FONT_BD;
      const bw = ctx.measureText(lbl).width + 12;
      const bx = Math.min(w - P.r - bw - 2, Math.max(P.l + 4, (x1 + x2 - bw) / 2));
      ctx.fillStyle = Charts.col('--panel'); ctx.globalAlpha = 0.92; swRrect(ctx, bx, P.t + 3, bw, 18, 4.5); ctx.fill(); ctx.globalAlpha = 1;
      ctx.strokeStyle = swAlpha(acc, 0.5); ctx.lineWidth = 1; swRrect(ctx, bx, P.t + 3, bw, 18, 4.5); ctx.stroke();
      ctx.fillStyle = Charts.col('--ink'); ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(lbl, bx + bw / 2, P.t + 12.5);
    } else {
      pts.filter(p => scanSel.has(Math.round(p.mv)) || [...scanSel].some(s => Math.abs(s - p.mv) <= 3)).forEach(p => {
        const px = xOf(p.mv), py = yOf(p.mhz);
        ctx.beginPath(); ctx.arc(px, py, 8, 0, 7); ctx.fillStyle = swAlpha(acc, 0.2); ctx.fill();
        ctx.beginPath(); ctx.arc(px, py, 4.4, 0, 7); ctx.fillStyle = acc; ctx.fill();
        ctx.lineWidth = 1.8; ctx.strokeStyle = Charts.col('--panel'); ctx.stroke();
      });
    }
    ctx.font = FONT;
    drawOverlay();
  };

  const drawOverlay = () => {
    if (!P || !W) return;
    const ctx = ov.getContext('2d'); const dpr = window.devicePixelRatio || 1;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
    tip.textContent = '';
    if (!hoverPt) { tip.style.display = 'none'; return; }

    const p = hoverPt, px = xOf(p.mv), py = yOf(p.mhz), acc = Charts.col('--accent');
    ctx.save(); ctx.setLineDash([3, 3]); ctx.strokeStyle = swAlpha('--ink-2', 0.45); ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(Math.round(px) + 0.5, P.t); ctx.lineTo(Math.round(px) + 0.5, H - P.b);
    ctx.moveTo(P.l, Math.round(py) + 0.5); ctx.lineTo(px, Math.round(py) + 0.5); ctx.stroke(); ctx.restore();
    ctx.beginPath(); ctx.arc(px, py, 10, 0, 7); ctx.fillStyle = swAlpha(acc, 0.25); ctx.fill();
    ctx.beginPath(); ctx.arc(px, py, 5, 0, 7); ctx.fillStyle = acc; ctx.fill();
    ctx.lineWidth = 2; ctx.strokeStyle = Charts.col('--panel'); ctx.stroke();

    const mvTxt = `${Math.round(p.mv)} mV`;
    ctx.font = FONT_BD;
    const bw = ctx.measureText(mvTxt).width + 10;
    const bx = Math.min(W - P.r - bw, Math.max(P.l, px - bw / 2));
    ctx.fillStyle = Charts.col('--ink'); ctx.globalAlpha = 0.9; swRrect(ctx, bx, H - P.b + 4, bw, 17, 4); ctx.fill(); ctx.globalAlpha = 1;
    ctx.fillStyle = Charts.col('--panel'); ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(mvTxt, bx + bw / 2, H - P.b + 13);

    const hdr = document.createElement('div'); hdr.className = 'h'; hdr.textContent = mvTxt; tip.append(hdr);
    const r1 = document.createElement('div'); r1.className = 'r';
    const k = document.createElement('span'); k.className = 'keydot'; k.style.background = acc;
    const b = document.createElement('b'); b.textContent = `${fmt(p.mhz)} MHz`;
    const m = document.createElement('span'); m.className = 'm'; m.textContent = `${p.offset >= 0 ? '+' : ''}${p.offset} MHz`;
    r1.append(k, b, m); tip.append(r1);
    const hint = document.createElement('div'); hint.className = 'sub';
    hint.textContent = sub === 'scan' ? 'Click to toggle point' : 'Click to select';
    tip.append(hint);

    tip.style.display = 'block';
    const tw = tip.offsetWidth, th = tip.offsetHeight;
    let left = px + 14; if (left + tw > W - 4) left = px - tw - 14; if (left < 4) left = 4;
    tip.style.left = left + 'px';
    tip.style.top = Math.max(4, Math.min(H - th - 4, py - th * 0.45)) + 'px';
  };

  const nearest = (e) => {
    const r = cv.getBoundingClientRect(), mx = e.clientX - r.left;
    let best = pts[0], bd = Infinity;
    for (const p of pts) { const d = Math.abs(xOf(p.mv) - mx); if (d < bd) { bd = d; best = p; } }
    return best;
  };
  cv.style.cursor = 'pointer';
  cv.addEventListener('pointermove', (e) => { if (!xOf) return; const p = nearest(e); if (p !== hoverPt) { hoverPt = p; drawOverlay(); } });
  cv.addEventListener('pointerleave', (e) => { if (e.pointerType !== 'touch' && hoverPt) { hoverPt = null; drawOverlay(); } });
  cv.addEventListener('click', (e) => { if (!xOf) return; const p = nearest(e); if (p && onPick) onPick(Math.round(p.mv)); });

  const ro = new ResizeObserver(() => requestAnimationFrame(drawBase));
  ro.observe(wrap);
  drawBase();
  wrap._vfCleanup = () => ro.disconnect();
}

function stCurveSvgHTML(pts) {
  const sub = stCurve.sub || 'point';
  const rtssOk = !!(stData && stData.rtss);
  const loBand = Math.min(+stCurve.loMv || 925, +stCurve.hiMv || 975);
  const hiBand = Math.max(+stCurve.loMv || 925, +stCurve.hiMv || 975);
  const targetMv = Math.max(800, Math.min(1125, +stCurve.mv || 950));
  const ceilMv = sub === 'point' ? targetMv : hiBand;
  const scanSel = new Set(stCurveScanList());
  const presets = [850, 875, 900, 925, 950, 975, 1000, 1025, 1050];

  const svgInner = (pts && pts.length >= 2)
    ? '<div id="stVfChart" class="st-vf-chart"></div>'
    : '<div class="small muted" style="padding:10px 0">Curve graph unavailable right now - pick a voltage below.</div>';

  const subHints = {
    point: 'Click a point on the curve or preset pill below to test that single voltage.',
    band: 'Click points or enter low/high limits to hold GPU voltage inside that band.',
    scan: 'Steps through each selected voltage point one after another and maps pass/fail.',
  };
  const subTabs = `<div class="seg-tabs" id="stCurveSub">${[['point', 'Single point'], ['band', 'Voltage band'], ['scan', 'Curve scan']].map(([k, l]) =>
    `<button type="button" class="btn ghost ${sub === k ? 'on' : ''}" data-cs="${k}">${l}</button>`).join('')}</div>`;
  const rtssBadge = rtssOk
    ? '<span class="chip" style="color:var(--good-ink)" title="RTSS is running and ready to steer FPS mid-run">RTSS ready</span>'
    : '<span class="chip" style="border-color:var(--warning)" title="Start RivaTuner Statistics Server to enable live FPS steering">RTSS not running</span>';

  const pillRow = `<div class="st-vf-pts">${presets.map(mv => {
    const mhz = stCurveMhzAt(pts, mv);
    const on = sub === 'point' ? Math.abs(targetMv - mv) < 3 : sub === 'band' ? (mv >= loBand && mv <= hiBand) : scanSel.has(mv);
    return `<button type="button" class="st-vf-pt ${on ? 'on' : ''}" data-cv-pill="${mv}">${mv} mV${mhz ? ` · ${mhz}` : ''}</button>`;
  }).join('')}</div>`;

  const numBox = (id, label, val, min, max, step, hint, tip = '') => `<div class="st-num-cell"><div class="lbl">${label}${tip ? infoTip(tip) : ''}</div>
    <input type="number" id="${id}" value="${val}" min="${min}" max="${max}" step="${step}">
    ${hint ? `<div class="hint">${hint}</div>` : ''}</div>`;
  let fields = '';
  if (sub === 'point') {
    const mhz = stCurveMhzAt(pts, targetMv);
    fields = numBox('stCurveMv', 'Target voltage (mV)', targetMv, 800, 1125, 5, mhz ? `Locks ceiling at ${mhz} MHz` : '', TIPS.vfcurve);
  } else if (sub === 'band') {
    fields = numBox('stCurveLo', 'Low bound (mV)', loBand, 800, 1125, 5, 'Minimum target', 'Lowest voltage you want the GPU to drop to while testing this section of the curve.')
      + numBox('stCurveHi', 'Ceiling (mV)', hiBand, 800, 1125, 5, 'Caps boost here', 'Highest voltage allowed on the scratch curve, so the GPU cannot boost past the top of this band.');
  } else {
    const live = stCurve.live !== false;
    const per = stTotal / Math.max(1, scanSel.size);
    const scanHint = `${scanSel.size} pts (${live ? `~${fmt(per, per < 5 ? 1 : 0)} min each over ${fmtDur(stTotal * 60)}` : fmtDur(scanSel.size * Math.max(2, +stCurve.stepMin || 5) * 60)})${stCurve.scanPts && stCurve.scanPts.length ? ' · <a href="#" id="stCurveResetScan">Reset</a>' : ''}`;
    fields = numBox('stCurveLo', 'Start (mV)', loBand, 800, 1125, 5, '', 'Lowest voltage point to include in the scan.')
      + numBox('stCurveHi', 'End (mV)', hiBand, 800, 1125, 5, '', 'Highest voltage point to include in the scan.')
      + numBox('stCurveStep', 'Step (mV)', +stCurve.stepMv || 25, 10, 100, 5, scanHint, 'Gap between each voltage point tested (e.g. 25 mV tests 875, 900, 925…).')
      + (live ? '' : numBox('stCurveMin', 'Min / point', +stCurve.stepMin || 5, 2, 60, 1, '', 'How many minutes to test at each voltage point before moving on.'));
  }
  const liveSwitch = sub === 'scan' ? stSwitch('stCurveLive', 'Cycle live in-game', 'Stays in the game and steps voltage ceilings in real time, dividing total time across the points', stCurve.live !== false, TIPS.curvelive) : '';
  const rtssSwitch = stSwitch('stCurveRtss', 'Steer GPU load live with RTSS', 'Adjusts RTSS FPS limit mid-run without restarting games, and puts your limit back afterwards', stCurve.rtss !== false, TIPS.rtss);

  return `<div class="st-vf-box">
    <div class="st-vf-head"><div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">${subTabs}${infoTip(TIPS.stabcurve)}</div>${rtssBadge}</div>
    <p class="small muted" style="margin:0 0 8px">${subHints[sub]}</p>
    ${svgInner}
    ${pillRow}
    <div class="st-num-grid">${fields}</div>
    <div style="margin-top:6px">${liveSwitch}${rtssSwitch}</div>
  </div>`;
}

const ST_MODE_CARDS = {
  single: ['One test', 'Repeat one benchmark or roam one game.'],
  cycle: ['Cycle mix', 'Take turns across multiple games & benchmarks.'],
  limit: ['Find my limit', 'Step clocks down after crashes until stable.'],
  curve: ['Target curve', 'Lock & test one voltage point, band, or scan.'],
};

function stFormHTML() {
  const m = stMode, limit = m === 'limit', curve = m === 'curve';
  const showTotal = !limit && !(curve && (stCurve.sub || 'point') === 'scan' && stCurve.live === false);
  const info = (stData && stData.info) || {};
  const num = (id, label, val, hint, min, max, step = 1, tip = '') => `<div class="st-num-cell"><div class="lbl">${label}${tip ? infoTip(tip) : ''}</div>
    <input type="number" id="${id}" value="${val}" min="${min}" max="${max}" step="${step}">
    ${hint ? `<div class="hint">${hint}</div>` : ''}</div>`;
  const limitFields = limit ? `<div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:8px">
      <div class="seg-tabs" id="stLimWhat">${Object.entries(ST_LIMIT).map(([k, v]) => `<button type="button" class="btn ghost ${k === stLim.what ? 'on' : ''}" data-lw="${k}">${esc(v.name)}</button>`).join('')}</div>
      <span class="small muted">${esc(ST_LIMIT[stLim.what].hint)}</span></div>
    <div class="st-num-grid">
      ${num('stLimStart', stLim.what === 'core' ? 'Start offset (MHz)' : 'Start at (MHz)', stLim.start, stLim.what === 'core' ? '0 = current curve' : stLim.what === 'vram' ? `Now +${fmt(info.vram)}` : `XBAR ${info.xbar && info.xbar.enabled ? signed(info.xbar.offset_mhz, 0, '') : 'off'}`, -600, 4000, 5, stLim.what === 'core' ? TIPS.offset : stLim.what === 'vram' ? TIPS.vramoc : TIPS.xbar)}
      ${num('stLimStep', 'Step down (MHz)', stLim.step, '', 5, 1000, 5, 'If the test crashes, the overclock is lowered by this amount and tested again until one level passes cleanly.')}
      ${num('stLimCount', 'Max steps', stLim.count, '', 1, 12, 1, 'Maximum number of step-downs to try before giving up.')}
      ${num('stLimMin', 'Min / level', stLim.levelMin, '20-30 min recommended', 3, 240, 1, 'How many minutes a clock level must survive without crashing to count as a pass.')}
      ${num('stLimConfirm', 'Confirm soak (min)', stLim.confirmMin || 0, '0 = off', 0, 240, 5, 'Optional extra test time on the first passing level to make sure it wasn\'t just lucky. 0 switches it off.')}
      ${stLim.what === 'core' ? num('stLimFrom', 'From voltage (mV)', stLim.fromMv, '0 = whole curve', 0, 1200, 5, TIPS.frommv) : ''}
    </div>` : '';
  const curveBox = curve ? stCurveSvgHTML(stCurvePts()) : '';
  const profCell = !limit ? `<div class="st-num-cell"><div class="lbl">Test profile ${infoTip('Which MSI Afterburner profile to stress-test. "Stock clocks" temporarily disables overclocks so you can check whether a crash is caused by the game itself. Your original settings are always restored afterwards.')}</div>
    <select id="stProf"><option value="now">Applied now</option><option value="stock">Stock clocks</option>${[1, 2, 3, 4, 5].map(p => `<option value="${p}">Profile${p}</option>`).join('')}</select>
    <div class="hint">${curve ? 'Source V/F curve (restored afterwards)' : 'Restored when done'}</div></div>` : '';
  const local = !!(swLastData && swLastData.local);
  return `<div class="sec-h" style="margin-bottom:6px"><h2>New stability test ${infoTip('Runs real games and 3DMark unattended to test if an overclock or undervolt is truly stable, stopping immediately on a crash, driver reset, or safety limit.')}</h2>${stPlansHTML()}</div>
    <div class="st-blk">
      <div class="st-blk-h"><span class="st-blk-title"><span class="st-blk-n">1</span>Test type ${infoTip('One test loops a single game or benchmark. Cycle mix rotates through several. Find my limit lowers your overclock step-by-step after crashes until stable. Target curve tests specific voltages on your GPU curve.')}</span><span class="small muted">${esc(ST_MODE_TXT[m])}</span></div>
      <div class="st-mode-grid" id="stModes">${Object.entries(ST_MODE_CARDS).map(([k, [ttl, desc]]) =>
        `<button type="button" class="st-mode-card ${k === m ? 'on' : ''}" data-m="${k}"><b>${ttl}</b><span>${desc}</span></button>`).join('')}</div>
    </div>
    <div class="st-blk">
      <div class="st-blk-h"><span class="st-blk-title"><span class="st-blk-n">2</span>Pick tests</span><span class="small muted">${m === 'single' ? 'Choose one test' : 'Tick one or more'}</span></div>
      <div id="stPicker">${stPickerHTML()}</div>
    </div>
    <div class="st-blk">
      <div class="st-blk-h"><span class="st-blk-title"><span class="st-blk-n">3</span>${curve ? 'Voltage target &amp; profile' : limit ? 'Step-down settings' : 'Duration &amp; profile'}</span></div>
      ${curveBox}
      ${showTotal ? `<div class="st-num-grid">
        <div class="st-num-cell" style="grid-column:span 2"><div class="lbl">${m === 'single' ? 'Run for' : 'Total time'} (minutes)</div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
            <div class="st-dur-chips" style="margin-top:0">${[15, 30, 60, 120, 240, 480].map(x => `<button type="button" class="btn ghost ${stTotal === x ? 'on' : ''}" data-st-tot="${x}">${x < 60 ? x + 'm' : x / 60 + 'h'}</button>`).join('')}</div>
            <input type="number" id="stTotal" value="${stTotal}" min="1" max="1440" style="width:92px">
          </div></div>
        ${profCell}
      </div>` : (profCell ? `<div class="st-num-grid">${profCell}</div>` : '')}
      ${limitFields}
    </div>
    <details class="st-opts" ${stLS('glStabOptOpen', false) ? 'open' : ''}><summary>Advanced options <span class="small muted" id="stOptSum"></span></summary>
      <div class="st-opt-grid">
        ${stSwitch('stSwings', 'Light-load swings', 'Pauses or looks at sky during roams to stress peak boost points', stOpt.swings, TIPS.swings)}
        ${curve && stCurve.rtss ? '' : `<div class="st-opt-row"><div><div class="lbl">Alternate capped turns ${infoTip(TIPS.cappedturns)}</div><div class="hint">Caps every other game run at this FPS</div></div>
          <div style="display:flex;gap:6px;align-items:center"><input type="number" id="stCapFps" value="${stOpt.capFps}" min="20" max="240" style="width:66px" ${stOpt.cap ? '' : 'disabled'}><label class="switch"><input type="checkbox" id="stCap" ${stOpt.cap ? 'checked' : ''}><span></span></label></div></div>`}
        ${stSwitch('stIdleCheck', 'Idle drop check', 'Pauses 25s at idle between runs to catch load-to-idle crashes', stOpt.idleCheck, TIPS.idlecheck)}
        ${stSwitch('stStopReg', 'Stop on slowdown / ECC', 'Fails if FPS drops or clock stretching exceeds 5%', stOpt.stopReg, TIPS.ecc)}
        ${stSwitch('stFrames', 'Record frame times', 'Logs 1% lows and stutters with PresentMon', stOpt.frames, TIPS.presentmon)}
        ${stSwitch('stSync', 'Turn off G-SYNC & V-Sync', 'Gives maximum GPU load during testing', stOpt.sync, TIPS.gsyncoff)}
        ${stSwitch('stWhea', 'Stop on WHEA errors', 'Stops if Windows logs a CPU, memory or PCIe hardware error', stOpt.whea, TIPS.whea)}
      </div>
    </details>
    <div class="sw-plan" id="stPlan"></div>
    <div class="toolbar"><button class="btn primary" id="stGo">${limit ? 'Start finding my limit' : curve ? 'Start target curve test' : 'Start stability test'}</button><button class="btn ghost" id="stSavePlan">Save as plan</button>${local ? '' : '<span class="small muted">Start tests from the PC. You can stop one from your phone.</span>'}</div>`;
}

function stOptSummary() {
  const el = document.getElementById('stOptSum'); if (!el) return;
  el.textContent = [stOpt.swings ? 'swings' : null, stOpt.cap ? `capped ${stOpt.capFps} fps` : null, stOpt.idleCheck ? 'idle check' : null,
    stOpt.stopReg ? 'ECC guard' : null, stOpt.frames ? 'frame times' : null, stOpt.sync ? 'sync off' : null, stOpt.whea ? 'WHEA stop' : null].filter(Boolean).join(' · ');
}

function stBindForm() {
  const f = document.getElementById('stForm'); if (!f || !stData) return;
  f.innerHTML = stFormHTML();
  swSyncPills(f, true);
  f.querySelectorAll('#stModes [data-m]').forEach(b => b.onclick = () => { stMode = b.dataset.m; stPersist(); stBindForm(); });
  f.querySelectorAll('[data-go-setup]').forEach(b => b.onclick = () => {
    swMode = 'setup'; try { localStorage.setItem('glSweepMode', swMode); history.replaceState(null, '', '#/sweep/setup'); } catch (e) { /* ignore */ }
    PAGES.sweep('setup');
  });
  f.querySelectorAll('#stLimWhat [data-lw]').forEach(b => b.onclick = () => {
    stLim.what = b.dataset.lw; stLim.step = ST_LIMIT[stLim.what].step;
    const info = stData.info || {};
    stLim.start = stLim.what === 'core' ? 0 : stLim.what === 'vram' ? (info.vram || 3000) : ((info.xbar && info.xbar.enabled && info.xbar.offset_mhz) || 0);
    stPersist(); stBindForm();
  });
  f.querySelectorAll('[data-st]').forEach(i => i.onchange = () => {
    if (stMode === 'single') stSingle = i.dataset.st; else stPick[i.dataset.st].on = i.checked;
    f.querySelectorAll('.st-row').forEach(r => { const x = r.querySelector('input[data-st]'); r.classList.toggle('on', !!(x && x.checked)); });
    stPersist(); stPlanText();
  });
  f.querySelectorAll('[data-st-min]').forEach(i => { i.onclick = e => e.stopPropagation(); i.oninput = () => { stPick[i.dataset.stMin].minutes = Math.max(1, +i.value || 10); stPersist(); stPlanText(); }; });
  const syncDurChips = () => f.querySelectorAll('[data-st-tot]').forEach(x => x.classList.toggle('on', +x.dataset.stTot === stTotal));
  f.querySelectorAll('[data-st-tot]').forEach(b => b.onclick = () => { document.getElementById('stTotal').value = b.dataset.stTot; stTotal = +b.dataset.stTot; syncDurChips(); stPersist(); stPlanText(); });
  const tot = document.getElementById('stTotal'); if (tot) tot.oninput = (e) => { stTotal = Math.max(1, +e.target.value || 60); syncDurChips(); stPersist(); stPlanText(); };
  [['stLimStart', 'start', -600], ['stLimStep', 'step', 5], ['stLimCount', 'count', 1], ['stLimMin', 'levelMin', 3], ['stLimConfirm', 'confirmMin', 0], ['stLimFrom', 'fromMv', 0]].forEach(([id, k, minV]) => {
    const e = document.getElementById(id); if (e) e.oninput = () => { const raw = Number(e.value); stLim[k] = isFinite(raw) ? Math.max(minV, raw) : minV; stPersist(); stPlanText(); };
  });
  const pickMv = (mv) => {
    const sub = stCurve.sub || 'point';
    if (sub === 'point') stCurve.mv = mv;
    else if (sub === 'band') {
      if (Math.abs(mv - stCurve.loMv) <= Math.abs(mv - stCurve.hiMv)) stCurve.loMv = Math.min(mv, stCurve.hiMv);
      else stCurve.hiMv = Math.max(mv, stCurve.loMv);
    } else {
      const cur = new Set(stCurveScanList());
      if (cur.has(mv) && cur.size > 1) cur.delete(mv);
      else cur.add(mv);
      stCurve.scanPts = [...cur].sort((a, b) => a - b);
    }
    stPersist(); stBindForm();
  };
  f.querySelectorAll('#stCurveSub [data-cs]').forEach(b => b.onclick = () => { stCurve.sub = b.dataset.cs; stPersist(); stBindForm(); });
  stMountVfChart(document.getElementById('stVfChart'), stCurvePts(), pickMv);
  f.querySelectorAll('[data-cv-pill]').forEach(b => { b.onclick = () => pickMv(+b.dataset.cvPill); });
  const rScan = document.getElementById('stCurveResetScan');
  if (rScan) rScan.onclick = (ev) => { ev.preventDefault(); stCurve.scanPts = []; stPersist(); stBindForm(); };
  [['stCurveMv', 'mv', 800, 1125], ['stCurveLo', 'loMv', 800, 1125], ['stCurveHi', 'hiMv', 800, 1125], ['stCurveStep', 'stepMv', 10, 100], ['stCurveMin', 'stepMin', 2, 60]].forEach(([id, k, minV, maxV]) => {
    const e = document.getElementById(id);
    if (e) e.onchange = () => { const raw = Number(e.value); stCurve[k] = isFinite(raw) ? Math.max(minV, Math.min(maxV, Math.round(raw))) : minV; if (k === 'loMv' || k === 'hiMv' || k === 'stepMv') stCurve.scanPts = []; stPersist(); stBindForm(); };
  });
  const cLive = document.getElementById('stCurveLive');
  if (cLive) cLive.onchange = () => { stCurve.live = cLive.checked; stPersist(); stPlanText(); stBindForm(); };
  const cRtss = document.getElementById('stCurveRtss');
  if (cRtss) cRtss.onchange = () => { stCurve.rtss = cRtss.checked; stPersist(); stPlanText(); stBindForm(); };
  const pr = document.getElementById('stProf'); if (pr) { pr.value = String(stOpt.profile || 'now'); pr.onchange = () => { stOpt.profile = pr.value; stPersist(); if (stMode === 'curve') stBindForm(); else stPlanText(); }; }
  [['stSwings', 'swings'], ['stCap', 'cap'], ['stIdleCheck', 'idleCheck'], ['stStopReg', 'stopReg'], ['stFrames', 'frames'], ['stSync', 'sync'], ['stWhea', 'whea']].forEach(([id, k]) => {
    const e = document.getElementById(id); if (e) e.onchange = () => {
      stOpt[k] = e.checked;
      if (k === 'cap') { const cf = document.getElementById('stCapFps'); if (cf) cf.disabled = !e.checked || !(swLastData && swLastData.local); }
      stPersist(); stOptSummary(); stPlanText();
    };
  });
  const cf = document.getElementById('stCapFps'); if (cf) cf.oninput = () => { stOpt.capFps = Math.max(20, Math.min(240, +cf.value || 60)); stPersist(); stOptSummary(); stPlanText(); };
  const det = f.querySelector('.st-opts'); if (det) det.ontoggle = () => stSave('glStabOptOpen', det.open);
  f.querySelectorAll('[data-plan]').forEach(b => b.onclick = () => {
    const plans = stBuiltinPlans().concat(stData.plans || []);
    const p = plans[+b.dataset.plan]; if (p) stApplyPlan(p);
  });
  f.querySelectorAll('[data-plan-del]').forEach(b => b.onclick = async () => {
    if (!await confirmBox(`Delete the plan “${b.dataset.planDel}”?`, 'Only the saved plan goes; no results are touched.', 'Delete', true)) return;
    try { const r = await post('/api/stability/plan', { action: 'delete', name: b.dataset.planDel }); stData.plans = r.plans; stBindForm(); } catch (e) { toast(e.message, 5000); }
  });
  document.getElementById('stSavePlan').onclick = () => modal(`<h2>Save as plan</h2><form id="stPlanForm"><p class="small ink2" style="margin:0">Saves the tests, times and options so you can load them with one tap.</p>
      <input type="text" id="stPlanName" maxlength="40" placeholder="e.g. Weekend check" style="width:100%;margin-top:10px" required>
      <div class="acts"><button type="button" class="btn" data-x>Cancel</button><button type="submit" class="btn primary" id="stPlanOk">Save</button></div></form>`, (box, close) => {
    box.querySelector('[data-x]').onclick = close;
    box.querySelector('#stPlanForm').onsubmit = async (ev) => {
      ev.preventDefault();
      try { const r = await post('/api/stability/plan', { plan: { ...stCurrentPlan(), name: box.querySelector('#stPlanName').value } }); stData.plans = r.plans; close(); toast('Plan saved'); stBindForm(); }
      catch (e) { toast(e.message, 5000); }
    };
  });
  document.getElementById('stGo').onclick = stStart;
  stOptSummary();
  stPlanText();
  stDisable();
}

function stDisable() {
  const busy = !!(swLastData && swLastData.running), local = !!(swLastData && swLastData.local);
  const go = document.getElementById('stGo'); if (go) go.disabled = busy || !local;
  const sp = document.getElementById('stSavePlan'); if (sp) sp.disabled = !local;
  const cf = document.getElementById('stCapFps'); if (cf) cf.disabled = !local || !stOpt.cap;
  document.querySelectorAll('#stForm [data-plan-del]').forEach(b => { b.disabled = !local; });
  document.querySelectorAll('#stGames button').forEach(b => { b.disabled = busy || !local; });
  document.querySelectorAll('#stPush button, #stPush input').forEach(b => { b.disabled = !local; });
  document.querySelectorAll('#stHist [data-del-st]').forEach(b => { b.disabled = !local || (busy && b.dataset.delSt === (((swLastData || {}).status || {}).id)); });
}

function stJobOptions() {
  return { swings: stOpt.swings, frames: stOpt.frames, cap_fps: stOpt.cap ? stOpt.capFps : 0, sync_off: stOpt.sync,
    stop_on_whea: stOpt.whea, idle_check: stOpt.idleCheck, stop_on_regression: stOpt.stopReg };
}

async function stStart() {
  const tests = stTests();
  const plan = stCurrentPlan();
  if (!plan.items.length) return toast(stMode === 'single' ? 'Pick a test first' : 'Tick at least one test');
  const names = plan.items.map(i => (tests.find(t => t.test === i.test) || {}).name);
  const games = plan.items.some(i => !i.test.startsWith('3dmark:'));
  const job = { kind: 'stability', mode: (stMode === 'limit' || stMode === 'curve') ? (plan.items.length > 1 ? 'cycle' : 'single') : stMode, items: plan.items, total_min: stTotal, ...stJobOptions() };
  let what;
  if (stMode === 'limit') {
    const step = Math.max(5, stLim.step || 5), count = Math.max(1, stLim.count || 1), lmin = Math.max(3, stLim.levelMin || 3), cmin = Math.max(0, stLim.confirmMin || 0);
    const per = plan.items.length > 1 ? Math.max(1, Math.round(lmin / plan.items.length)) : lmin;
    job.items = plan.items.map(i => ({ test: i.test, minutes: per }));
    job.search = { what: stLim.what, start: stLim.start, step, max_steps: count, level_min: lmin, confirm_min: cmin, from_mv: stLim.fromMv };
    what = `${ST_LIMIT[stLim.what].name}: each level runs ${names.join(' + ')} for ${lmin} min${cmin ? ` (+${cmin} min confirm)` : ''}, lowering it a step after each crash. Your own settings are backed up and put back at the end.`;
  } else if (stMode === 'curve') {
    const sub = stCurve.sub || 'point', pTxt = stProfLabel(stOpt.profile);
    if (stOpt.profile && stOpt.profile !== 'now') job.profile = stOpt.profile;
    if (stCurve.rtss) job.cap_fps = 0;
    if (sub === 'point') {
      job.curve = { mode: 'point', mv: +stCurve.mv || 950, rtss: stCurve.rtss !== false };
      what = `Target curve point ${job.curve.mv} mV (${pTxt}): ${names.join(' → ')} for ${fmtDur(stTotal * 60)}. Your settings and RTSS cap are backed up and restored afterwards.`;
    } else if (sub === 'band') {
      const lo = Math.min(+stCurve.loMv || 925, +stCurve.hiMv || 975), hi = Math.max(+stCurve.loMv || 925, +stCurve.hiMv || 975);
      job.curve = { mode: 'band', lo_mv: lo, hi_mv: hi, rtss: stCurve.rtss !== false };
      what = `Target curve band ${lo}–${hi} mV (${pTxt}): ${names.join(' → ')} for ${fmtDur(stTotal * 60)}. Your settings and RTSS cap are backed up and restored afterwards.`;
    } else {
      const pts = stCurveScanList(), live = stCurve.live !== false;
      if (live) {
        job.total_min = stTotal;
        job.curve = { mode: 'scan', points: pts, live: true, rtss: stCurve.rtss !== false };
        what = `Live curve scan (${pTxt}) across ${pts.length} points (${pts[0]}–${pts[pts.length - 1]} mV over ${fmtDur(stTotal * 60)}): ${names.join(' + ')}.`;
      } else {
        const smin = Math.max(2, +stCurve.stepMin || 5);
        const per = plan.items.length > 1 ? Math.max(1, Math.round(smin / plan.items.length)) : smin;
        job.items = plan.items.map(i => ({ test: i.test, minutes: per }));
        job.total_min = pts.length * smin;
        job.curve = { mode: 'scan', points: pts, step_min: smin, live: false, rtss: stCurve.rtss !== false };
        what = `Curve scan (${pTxt}) across ${pts.length} points (${pts[0]}–${pts[pts.length - 1]} mV, ${smin} min each): ${names.join(' + ')}.`;
      }
    }
  } else {
    if (stOpt.profile && stOpt.profile !== 'now') job.profile = stOpt.profile;
    what = `${names.join(' → ')} for ${fmtDur(stTotal * 60)}.`;
  }
  const titlePrompt = stMode === 'limit' ? 'Start finding your limit?' : stMode === 'curve' ? 'Start target curve test?' : 'Start the stability test?';
  if (!await confirmBox(titlePrompt, `${what} Games and 3DMark open and close by themselves${games ? ' and roam tests use your keyboard and mouse' : ''}, so leave the PC alone until it finishes (Ctrl+Alt+End takes back control).`, 'Start')) return;
  try { await post('/api/sweep/start', job); toast('Stability test started'); swRefresh(); }
  catch (e) { toast(e.message, 7000); }
}

// ---------------------------------------------------------------- tests card + phone alerts
function stGamesHTML(d, busy) {
  const dis = busy || !(swLastData || {}).local ? 'disabled' : '';
  const rows = (stData.games || []).map(g => {
    const state = g.type === 'cmd_bench' ? (g.launch_ok ? 'Ready: no teaching needed' : 'Launch path not found')
      : g.steps ? `Taught ${esc(g.taught || '')} · ${g.steps} step${g.steps > 1 ? 's' : ''}${g.bench_s ? ` · ${g.bench_s} s bench` : ''}${g.repeat_steps ? ` · loops in-game (${g.repeat_steps} step${g.repeat_steps > 1 ? 's' : ''})` : ''}${g.ingame_w ? ` · ~${g.ingame_w} W` : ''}` : 'Needs teaching before it can run';
    return `<div class="st-game">
      <div><b>${esc(g.name)}</b> <span class="chip">${esc(ST_KIND[g.type] || g.type)}</span> <span class="chip" style="${g.ready ? 'color:var(--good-ink)' : 'border-color:var(--warning);color:var(--warning)'}">${g.ready ? 'Ready' : 'Needs setup'}</span>
        <div class="small muted">${state}</div>
        ${g.note ? `<div class="small muted">${esc(g.note)}</div>` : ''}</div>
      <div class="toolbar">${g.type !== 'cmd_bench' ? `<button class="btn ${g.steps ? '' : 'primary'}" data-teach="${esc(g.id)}" ${dis}>${g.steps ? 'Re-teach' : 'Teach'}</button>` : ''}
        ${g.type !== 'cmd_bench' && g.ready ? `<button class="btn ghost" data-dry="${esc(g.id)}" ${dis} title="Start it and do what a test turn does, without recording a test">Dry run</button>` : ''}
        <button class="btn ghost" data-st-edit="${esc(g.id)}" ${dis}>Settings</button></div>
    </div>`;
  }).join('');
  const cals = stData.cals || [], calMap = (swLastData && swLastData.calibrations) || {};
  const calRows = cals.length ? cals.map(n => {
    const c = calMap[n] || {};
    return `<div class="st-game">
      <div><b>3DMark ${esc(n)}</b> <span class="chip">3DMark</span> <span class="chip" style="color:var(--good-ink)">Ready</span>
        <div class="small muted">${c.saved ? `Trained ${esc(c.saved)}` : 'Ready'}${c.steps ? ` · ${c.steps.length} click${c.steps.length === 1 ? '' : 's'}` : ''}</div></div>
      <div class="toolbar"><button class="btn" data-recal="${esc(n)}" ${dis}>Re-train</button>
        <button class="btn ghost danger" data-del-cal="${esc(n)}" ${dis}>Delete</button></div>
    </div>`;
  }).join('') : `<div class="st-game"><div><b>3DMark</b> <span class="chip">3DMark</span> <span class="chip" style="border-color:var(--warning);color:var(--warning)">Needs setup</span>
      <div class="small muted">No 3DMark benchmarks trained yet</div></div>
      <div class="toolbar"><button class="btn primary" id="stCal" ${dis}>Train 3DMark</button></div></div>`;
  return `${calRows}${rows}
    <div class="toolbar" style="margin-top:10px"><button class="btn ghost" id="stAddCal" ${dis}>+ Train 3DMark benchmark</button><button class="btn ghost" id="stAdd" ${dis}>+ Add a game</button></div>
    <details class="st-help-fold"><summary>How automatic crash detection &amp; backups work</summary>
      <div class="small ink2" style="padding-top:8px;display:grid;gap:6px">
        <div>A test stops straight away and triggers an alarm/notification on crash, exit, hang, error dialog, failed 3DMark run, NVIDIA driver reset (Afterburner and mVolt+ restart automatically), WHEA error, idle drop, or safety limit trip.</div>
        <div>Roam tests back up saves to <span class="tnum">ClockSweep\\save-backups</span>. Press <b>Ctrl + Alt + End</b> on the PC to take back control anytime.</div>
      </div>
    </details>`;
}

function stPushHTML() {
  const p = (stData && stData.push) || {};
  const url = p.topic ? `${p.server || 'https://ntfy.sh'}/${p.topic}` : '';
  const local = !!(swLastData && swLastData.local);
  return `${stSwitch('stPushOn', 'Send alerts to my phone', 'Uses the free ntfy app. Messages go through ntfy\'s server (or your own, below), so they say what happened, never anything private', p.enabled)}
    ${p.enabled && url ? `<div class="st-push-sub">
      <div class="qr" id="stQrWrap"><canvas id="stQr"></canvas></div>
      <div style="display:grid;gap:6px;min-width:0">
        <div class="small ink2">1. Install <b>ntfy</b> on your phone. 2. Tap <b>+</b> and subscribe to this topic (or scan the code):</div>
        <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap"><div class="tnum st-topic" style="flex:1;min-width:160px">${esc(p.topic)}</div><button class="btn ghost" id="stPushCopy" style="padding:6px 10px">Copy topic</button></div>
        <div class="small muted">Server ${esc(p.server)}. <a href="${esc(url)}" target="_blank" rel="noopener">Open in ntfy</a> · anyone who knows the topic name can read it, so keep it to yourself.</div>
        <div class="toolbar"><button class="btn" id="stPushTest" ${local ? '' : 'disabled'}>Send a test</button><button class="btn ghost" id="stPushEdit" ${local ? '' : 'disabled'}>Change topic or server</button></div>
      </div></div>
      ${stSwitch('stPushAll', 'Also send GameLogger\'s sensor alerts', 'Pin current, connector temperature, WHEA and your own sensor limits, whenever GameLogger raises them - not just during tests', p.all_alerts)}` : ''}`;
}

function stBindPush() {
  const el = document.getElementById('stPush'); if (!el || !stData) return;
  el.innerHTML = stPushHTML();
  const p = stData.push || {};
  const send = async (body, msg) => {
    try { const r = await post('/api/stability/push', body); stData.push = r.push; stBindPush(); if (msg) toast(msg, 5000); return true; }
    catch (e) { toast(e.message, 7000); return false; }
  };
  const on = document.getElementById('stPushOn'); if (on) on.onchange = () => send({ enabled: on.checked }, on.checked ? 'Phone alerts on - subscribe to the topic in ntfy' : 'Phone alerts off');
  const all = document.getElementById('stPushAll'); if (all) all.onchange = () => send({ all_alerts: all.checked });
  const t = document.getElementById('stPushTest'); if (t) t.onclick = () => send({ action: 'test' }, 'Sent - it should pop up on your phone in a few seconds');
  const cp = document.getElementById('stPushCopy'); if (cp && p.topic) cp.onclick = async () => {
    try { await navigator.clipboard.writeText(p.topic); toast('Topic copied'); }
    catch (e) { toast('Select and copy the topic manually', 3500); }
  };
  const ed = document.getElementById('stPushEdit');
  if (ed) ed.onclick = () => modal(`<h2>Phone alerts</h2><form id="stPushForm">
      <div style="display:grid;gap:10px;margin-top:6px">
        <label style="display:grid;gap:4px;font-size:13px"><span class="ink2">Topic (6-64 letters, numbers, - or _)</span><input type="text" id="stPT" value="${esc(p.topic || '')}" style="width:100%" required></label>
        <label style="display:grid;gap:4px;font-size:13px"><span class="ink2">Server</span><input type="text" id="stPS" value="${esc(p.server || 'https://ntfy.sh')}" style="width:100%" required></label>
      </div><div class="acts"><button type="button" class="btn" data-x>Cancel</button><button type="submit" class="btn primary" id="stPOk">Save</button></div></form>`, (box, close) => {
    box.querySelector('[data-x]').onclick = close;
    box.querySelector('#stPushForm').onsubmit = async (ev) => {
      ev.preventDefault();
      if (await send({ topic: box.querySelector('#stPT').value, server: box.querySelector('#stPS').value }, 'Saved - subscribe to the new topic in ntfy')) close();
    };
  });
  const cv = document.getElementById('stQr'), wrap = document.getElementById('stQrWrap');
  if (cv && p.topic && window.QR) {
    try { QR.draw(cv, `${p.server || 'https://ntfy.sh'}/${p.topic}`, 3); }
    catch (e) { if (wrap) wrap.innerHTML = '<div class="small muted" style="width:120px">Address too long for QR — use Open in ntfy</div>'; }
  }
  stDisable();
}

async function stTeach(gid) {
  const g = (stData.games || []).find(x => x.id === gid); if (!g) return;
  const bench = g.type === 'taught_bench';
  const text = bench
    ? `${g.name} starts. Use the PC's keyboard and mouse in 3 quick steps:\n1. Navigate to the benchmark and start it, then press F9 as soon as it starts.\n2. Let it finish and press F10 when results appear.\n3. (Optional) Stay in the game, go back to the menu and start the benchmark a second time, then press F9 when it starts so loops repeat without closing the game (or press F10 to skip). Ctrl+Alt+End cancels.`
    : `${g.name} starts. When its window appears, use the PC's keyboard and mouse (not the controller) to get into the game as you normally would, e.g. a key on the title screen, then Continue. Every key and click in the game is recorded with its timing. Press F9 as soon as you're in control. It then roams for 20 seconds so you can check it, and closes the game. Tip: save somewhere quiet first (a town or a bench), as that's where every test turn starts.`;
  if (!await confirmBox(`Teach ${g.name}?`, text, 'Start')) return;
  try { await post('/api/sweep/start', { kind: 'teach', game: gid }); toast(`Starting ${g.name}…`); swRefresh(); }
  catch (e) { toast(e.message, 7000); }
}

async function stDry(gid) {
  const g = (stData.games || []).find(x => x.id === gid); if (!g) return;
  if (!await confirmBox(`Dry run ${g.name}?`, `${g.name} starts and does exactly what a test turn does: your taught steps, then ${g.type === 'roam' ? '30 seconds of roaming' : '25 seconds of its benchmark'}, then it closes. Nothing is recorded. Hands off the keyboard and mouse while it runs.`, 'Start')) return;
  try { await post('/api/sweep/start', { kind: 'dryrun', game: gid }); toast(`Starting ${g.name}…`); swRefresh(); }
  catch (e) { toast(e.message, 7000); }
}

function stEditDialog(gid, isNew) {
  const g = isNew ? { id: '', name: '', type: 'roam', launch: '', exe_names: [], roam: { walk: true, camera_speed: 5 } } : (stData.games || []).find(x => x.id === gid);
  if (!g) return;
  const row = (label, inner, hint) => `<label style="display:grid;gap:4px;font-size:13px"><span class="ink2">${label}</span>${inner}${hint ? `<span class="small muted">${hint}</span>` : ''}</label>`;
  const r = g.roam || {};
  const steps = (g.step_list || []).map((s, i) => `<div class="st-step" data-si="${i}"><span class="st-step-n">${i + 1}</span><b>${esc(s.name)}</b>
      <label>after <input type="number" step="0.1" min="0" max="600" value="${s.delay ?? 0}" data-sd="${i}"> s</label>
      ${s.t === 'click' ? '<span></span>' : `<label>hold <input type="number" step="0.05" min="0.03" max="3" value="${s.hold ?? 0.08}" data-sh="${i}"> s</label>`}
      <button class="chip-x" data-sx="${i}" title="Remove this step">×</button></div>`).join('');
  modal(`<h2>${isNew ? 'Add a game' : esc(g.name)}</h2><form id="geForm">
    <div style="display:grid;gap:12px;margin-top:6px">
      ${isNew ? row('Name', `<input type="text" id="geName" maxlength="60" style="width:100%" required>`) : ''}
      ${isNew ? row(`Kind of test ${infoTip('Roam loads a save and automatically walks/spins the camera in-game. Menu benchmark clicks through menus to loop the game\'s built-in benchmark.')}`, `<select id="geType"><option value="roam">Roam (no benchmark: load the save and walk about)</option><option value="taught_bench">Menu benchmark (taught once, relaunched each run)</option></select>`) : ''}
      ${row('Launch', `<input type="text" id="geLaunch" value="${esc(g.launch || '')}" style="width:100%">`, 'A Steam app number, a steam:// link, or the full path of the game\'s .exe or .bat')}
      ${g.type === 'cmd_bench' ? row('Arguments', `<input type="text" id="geArgs" value="${esc(g.args || '')}" style="width:100%">`) : ''}
      ${row('Game process', `<input type="text" id="geExe" value="${esc((g.exe_names || []).join(', '))}" style="width:100%" placeholder="e.g. ff7rebirth_.exe">`, 'The .exe that owns the game window (teaching fills it in if it\'s wrong)')}
      ${g.type === 'roam' || isNew ? `<div id="geRoamWrap" style="display:grid;gap:12px">${row('Save folder to back up first', `<input type="text" id="geSave" value="${esc(g.save_dir || '')}" style="width:100%">`, 'Leave empty to skip the backup')}
        <div class="field" style="padding:4px 0;border:0"><div><div class="lbl">Walk about</div><div class="hint">Off = stand still and only turn the camera</div></div><label class="switch"><input type="checkbox" id="geWalk" ${r.walk !== false ? 'checked' : ''}><span></span></label></div>
        ${row(`Camera turn speed: <b id="geSpdV">${r.camera_speed || 5}</b>`, `<input type="range" id="geSpd" min="1" max="10" value="${r.camera_speed || 5}">`)}</div>` : ''}
      ${g.type === 'taught_bench' && !isNew ? row('Benchmark length (seconds)', `<input type="number" id="geBench" value="${g.bench_s || ''}" min="10" max="1800" style="width:110px">`, 'Measured when you taught it (F9 to F10)') : ''}
      ${!isNew && g.type !== 'cmd_bench' ? row(`Extra waiting for loads ${infoTip('Adds extra padding to long loading-screen pauses in case the game loads slightly slower than when you taught it.')}`, `<select id="geSlack">${[[1, 'None (exact taught timings)'], [1.25, '25% longer (default)'], [1.5, '50% longer'], [2, 'Twice as long']].map(([v, t]) => `<option value="${v}" ${(g.slack || 1.25) == v ? 'selected' : ''}>${t}</option>`).join('')}</select>`, 'Waits over 4 s (loading) are stretched by this. Every press also waits until the game is responding') : ''}
      ${steps ? `<div><div class="sw-kv-lbl" style="margin-bottom:6px">Taught steps</div><div class="st-steps">${steps}</div><div class="small muted" style="margin-top:4px">"after" is the wait since the step before (the first: since the game's window appeared).</div></div>` : ''}
    </div>
    <div class="acts">${!isNew && g.steps ? '<button type="button" class="btn ghost" id="geForget">Forget teaching</button>' : ''}${!isNew && g.custom ? '<button type="button" class="btn ghost danger" id="geDel">Remove</button>' : ''}
      <button type="button" class="btn" data-x>Cancel</button><button type="submit" class="btn primary" id="geSave2">${isNew ? 'Add' : 'Save'}</button></div></form>`, (box, close) => {
    box.style.width = 'min(640px, 100%)';
    const v = id => { const e = box.querySelector('#' + id); return e ? e.value : undefined; };
    box.querySelector('[data-x]').onclick = close;
    const spd = box.querySelector('#geSpd'); if (spd) spd.oninput = () => { box.querySelector('#geSpdV').textContent = spd.value; };
    const gt = box.querySelector('#geType'), rw = box.querySelector('#geRoamWrap');
    const syncType = () => { if (gt && rw) rw.style.display = gt.value === 'roam' ? 'grid' : 'none'; };
    if (gt) { gt.onchange = syncType; syncType(); }
    let removed = new Set();
    box.querySelectorAll('[data-sx]').forEach(b => b.onclick = (e) => { e.preventDefault(); removed.add(+b.dataset.sx); b.closest('.st-step').remove(); });
    const send = async (extra) => {
      const typ = v('geType') || g.type;
      const body = { id: g.id, launch: v('geLaunch'), exe_names: v('geExe'), ...extra };
      if (isNew) Object.assign(body, { new: true, name: v('geName'), type: typ });
      if (v('geArgs') !== undefined) body.args = v('geArgs');
      if (typ === 'roam' && v('geSave') !== undefined) body.save_dir = v('geSave');
      if (typ === 'roam' && box.querySelector('#geWalk')) body.roam = { walk: box.querySelector('#geWalk').checked, camera_speed: +v('geSpd') };
      if (v('geBench')) body.bench_s = +v('geBench');
      if (v('geSlack')) body.slack = +v('geSlack');
      if ((g.step_list || []).length && !extra.forget) {
        body.steps_edit = (g.step_list || []).map((s, i) => i).filter(i => !removed.has(i)).map(i => ({ i, delay: +(box.querySelector(`[data-sd="${i}"]`) || {}).value, hold: (box.querySelector(`[data-sh="${i}"]`) || {}).value }));
      }
      try { await post('/api/stability/game', body); close(); toast(isNew ? 'Added - now teach it' : 'Saved'); stLoad(true); }
      catch (e) { toast(e.message, 6000); }
    };
    box.querySelector('#geForm').onsubmit = (ev) => { ev.preventDefault(); send({}); };
    const fg = box.querySelector('#geForget'); if (fg) fg.onclick = () => send({ forget: true });
    const del = box.querySelector('#geDel');
    if (del) del.onclick = async () => {
      if (!await confirmBox(`Remove ${g.name}?`, 'Removes it from the test list (its past results stay).', 'Remove', true)) return;
      try { await post('/api/stability/game/delete', { id: g.id }); close(); stLoad(true); } catch (e) { toast(e.message, 6000); }
    };
  });
}

function stValTxt(v, unit, dec) { return v == null ? '–' : `${fmt(v, dec ?? (unit === 'fps' ? 1 : 0))}${unit ? ' ' + unit : ''}`; }

// ---------------------------------------------------------------- small charts & live runner
function stTimeline(runs, interactive = false) {
  if (!runs || !runs.length) return '';
  const total = runs.reduce((a, r) => a + Math.max(20, r.dur || r.dur_s || 60), 0);
  const parts = [];
  runs.forEach((r, i) => {
    if (i > 0 && r.level && runs[i - 1].level && r.level !== runs[i - 1].level) parts.push('<span class="st-tl-sep"></span>');
    const ok = r.ok, cls = ok ? 'good' : (r.kind || r.fail_kind) === 'stopped' ? 'meh' : 'bad';
    const d = r.dur ?? r.dur_s;
    const tip = `#${r.n || i + 1} ${r.name}${r.level ? ' @ ' + r.level : ''}${r.capped ? ` (capped ${r.capped} fps)` : ''} · ${ok ? 'OK' : (ST_FAIL[r.kind || r.fail_kind] || 'failed')}${d != null ? ' · ' + fmtClock(d) : ''}`;
    parts.push(`<i class="${cls} ${r.capped ? 'cap' : ''}" ${interactive ? `data-run-idx="${i}"` : ''} style="flex-grow:${Math.max(20, d || 60) / total * 1000}" title="${esc(tip)}"></i>`);
  });
  return `<div class="st-tl" role="img" aria-label="Runs, in order">${parts.join('')}</div>` +
    (interactive ? `<div class="st-tl-legend"><span><i style="background:var(--good)"></i>Pass</span><span><i style="background:var(--good);background-image:repeating-linear-gradient(135deg,transparent 0 3px,rgba(0,0,0,.35) 3px 5px)"></i>Capped</span><span><i style="background:var(--warning)"></i>Stopped</span><span><i style="background:var(--critical)"></i>Fail</span><span class="muted">Click any bar to inspect run</span></div>` : '');
}

function stResetGroup(name) {
  const grp = Charts.group(name);
  (grp.charts || []).forEach(c => {
    try { c.ro && c.ro.disconnect(); } catch (e) {}
    try { if (c._up) window.removeEventListener('pointerup', c._up); } catch (e) {}
  });
  grp.charts = [];
  grp.domain = null;
  grp.zoomStack = [];
  grp.panMode = false;
  grp.sel = null;
  grp.onCursor = null;
  grp.onSelect = null;
  grp.onZoom = null;
  return grp;
}

function stSparkToTel(spark, startedTs) {
  if (!spark || spark.length < 2) return null;
  const firstTs = Number(spark[0][0]) || 0;
  const stTs = Number(startedTs) || firstTs;
  const baseTs = stTs && Math.abs(firstTs - stTs) <= 3600 ? Math.min(stTs, firstTs) : firstTs;
  const t = [], gpu_clock = [], gpu_power = [], hotspot = [], gpu_voltage = [];
  let prev = 0;
  for (const p of spark) {
    let rel = Math.round(((Number(p[0]) || 0) - baseTs) * 100) / 100;
    if (rel < prev) rel = prev;
    prev = rel;
    t.push(rel);
    gpu_clock.push(p[1] > 0 ? p[1] : null);
    gpu_power.push(p[2] != null ? p[2] : null);
    hotspot.push(p[3] > 0 ? p[3] : null);
    gpu_voltage.push(p[4] > 0 ? p[4] : null);
  }
  return { source: 'spark', base_ts: baseTs, samples: spark.length, t, gpu_clock, gpu_power, hotspot, gpu_voltage };
}

function stUpdateLiveTel(host, st) {
  if (!host || !st || !st.spark || st.spark.length < 2) {
    if (stLiveTel.key) {
      stResetGroup('st_live');
      stLiveTel = { key: '', charts: [], grp: null, lanes: null, readout: null };
    }
    if (host) host.innerHTML = '';
    return;
  }
  const tel = stSparkToTel(st.spark, st.started);
  if (!tel) return;
  const x = tel.t.map(s => s / 60);
  const span = [Math.min(0, x[0]), Math.max(0.25, x[x.length - 1])];
  const defs = [
    { id: 'gpu_clock', title: 'GPU clock', unit: 'MHz', dec: 0, h: 90, color: '--s1', vals: tel.gpu_clock, fill: true },
    { id: 'gpu_voltage', title: 'GPU voltage', unit: 'V', dec: 3, h: 78, color: '--s1', vals: tel.gpu_voltage, fill: false },
    { id: 'gpu_power', title: 'GPU power', unit: 'W', dec: 0, h: 86, color: '--s1', vals: tel.gpu_power, fill: false },
    { id: 'hotspot', title: 'GPU hotspot', unit: '°C', dec: 1, h: 86, color: '--s2', vals: tel.hotspot, fill: false },
  ].filter(d => d.vals.some(v => v != null));
  if (!defs.length) { host.innerHTML = ''; return; }

  const key = `${st.id || 'live'}:${defs.map(d => d.id).join(',')}`;
  const renderReadout = (xv) => {
    if (!stLiveTel.readout || !stLiveTel.readout.isConnected) return;
    if (xv != null) {
      const rows = stLiveTel.charts.map(c => ({ title: c.title, vals: c.valuesAt(xv) }));
      stLiveTel.readout.innerHTML = `<div class="rt">${fmtClock(xv * 60)}</div>` +
        rows.map(r => `<div><div class="small muted">${esc(r.title)}</div>${r.vals.map(v => `<div class="row"><span><i style="background:${v.color}"></i>${esc(v.name)}</span><b>${v.value == null ? '–' : (v.fmt ? v.fmt(v.value) : v.value)} <small class="muted">${esc(v.unit || '')}</small></b></div>`).join('')}</div>`).join('');
    } else {
      const lastT = tel.t[tel.t.length - 1] || 0;
      const latest = defs.map(d => {
        let v = null;
        for (let i = d.vals.length - 1; i >= 0; i--) if (d.vals[i] != null) { v = d.vals[i]; break; }
        return `<div class="row"><span><i style="background:var(${d.color})"></i>${esc(d.title)}</span><b>${v == null ? '–' : fmt(v, d.dec)} <small class="muted">${esc(d.unit)}</small></b></div>`;
      }).join('');
      stLiveTel.readout.innerHTML = `<div class="rt">${fmtClock(lastT)}</div><div class="small ink2">Live trace — hover any chart to inspect earlier points.</div>${latest}`;
    }
  };

  if (stLiveTel.key !== key || !stLiveTel.lanes || !stLiveTel.lanes.isConnected) {
    const grp = stResetGroup('st_live');
    host.innerHTML = `<div class="st-live-tel"><div class="telemetry"><div class="lanes" id="stLiveLanes"></div><div class="readout"><div class="sticky" id="stLiveReadout"></div></div></div></div>`;
    const lanes = document.getElementById('stLiveLanes');
    const readout = document.getElementById('stLiveReadout');
    const charts = [];
    defs.forEach((d, idx) => {
      const box = document.createElement('div');
      box.className = 'lane';
      box.innerHTML = `<div class="lane-h"><span>${esc(d.title)}</span><span class="muted">${esc(d.unit)}</span></div><div></div>`;
      lanes.append(box);
      const c = Charts.line(box.lastElementChild, {
        group: 'st_live', brush: true, unit: d.unit, fmtX: fmtMin, fmtHover: v => fmtClock(v * 60),
        legend: false, tip: false, animate: false, liveBeacon: true, domain: span, padLeft: 50,
        x: x, xAxis: idx === defs.length - 1, height: d.h, fmtY: v => fmt(v, d.dec),
        series: [{ name: d.title, color: d.color, values: d.vals, fill: d.fill }],
      });
      c.title = d.title;
      charts.push(c);
    });
    stLiveTel = { key, charts, grp, lanes, readout, _hover: null, _renderReadout: renderReadout };
    grp.onCursor = (xv) => { stLiveTel._hover = xv; stLiveTel._renderReadout(xv); };
    Charts.bindKeys('st_live', lanes);
    renderReadout(null);
  } else {
    stLiveTel.charts.forEach((c, idx) => {
      const d = defs[idx];
      if (!d) return;
      c.o.x = x;
      c.o.domain = span;
      c.o.series[0].values = d.vals;
      c.draw();
    });
    stLiveTel._renderReadout = renderReadout;
    renderReadout(stLiveTel._hover);
  }
}

function stStopClock() {
  if (stClockTimer) { clearInterval(stClockTimer); stClockTimer = null; }
  stLiveKey = '';
  if (stLiveTel.key) {
    stResetGroup('st_live');
    stLiveTel = { key: '', charts: [], grp: null, lanes: null, readout: null };
  }
}

function stCurveLiveHTML(cl) {
  if (!cl) return '';
  const tgt = cl.lo_mv === cl.hi_mv ? `${cl.target_mv} mV` : `${cl.lo_mv}–${cl.hi_mv} mV`;
  const stMap = { on_target: ['On target', 'var(--good-ink)'], too_high: ['Steering down', 'var(--warning)'], too_low: ['Raising load', 'var(--warning)'], waiting: ['Waiting for load', 'var(--ink-3)'] };
  const [stTxt, stCol] = stMap[cl.state] || ['Active', 'var(--ink-2)'];
  const stepBadge = cl.step_n > 1 ? `<span><span class="muted">Step</span> <b>${(cl.step_i ?? 0) + 1}/${cl.step_n}</b>${cl.step_left_s != null ? ` · next in ${fmtClock(cl.step_left_s)}` : ''}</span>` : '';
  return `<div class="st-curve-live">
    ${stepBadge}
    <span><span class="muted">Target</span> <b>${esc(tgt)}</b></span>
    <span><span class="muted">Now</span> <b>${cl.actual_mv != null ? cl.actual_mv + ' mV' : '–'}</b>${cl.actual_mhz != null ? ` · ${cl.actual_mhz} MHz` : ''}</span>
    <span><span class="muted">RTSS cap</span> <b>${cl.cap_fps ? cl.cap_fps + ' fps' : 'unlimited'}</b>${cl.fps != null ? ` (${fmt(cl.fps, 0)} fps)` : ''}</span>
    <span><span class="muted">On target</span> <b>${cl.on_target_pct != null ? fmt(cl.on_target_pct, 0) + '%' : '–'}</b></span>
    <span class="chip" style="color:${stCol}">${stTxt}</span>
  </div>`;
}

async function stDeleteIds(ids) {
  const list = [...new Set((ids || []).filter(Boolean))];
  if (!list.length) return;
  let ok = 0;
  for (const id of list) {
    try {
      await post('/api/stability/delete', { id });
      ok++;
      stChecked.delete(id);
      if (stSel === id) stSel = null;
      if (((swLastData || {}).status || {}).id === id) { stDismissedId = id; stSave('glStabDismiss', stDismissedId); }
    } catch (e) { toast(e.message, 5000); }
  }
  if (!stSel) { const det = document.getElementById('stDetail'); if (det) { stTelCtx = null; stResetGroup('st_tl'); det.innerHTML = '<p class="muted">No test picked.</p>'; } }
  if (ok) toast(`Deleted ${ok} stability test${ok === 1 ? '' : 's'}`);
  await stLoad(true);
  if (typeof swRefresh === 'function') swRefresh();
}

function stRenderLive(liveEl, st, d, busy) {
  if (!busy && st.id && st.id === stDismissedId) { stStopClock(); stLiveKey = ''; liveEl.innerHTML = ''; return; }
  const key = `${st.id || ''}:${st.kind || ''}:${busy ? 1 : 0}`;
  const teach = st.kind === 'teach' || st.kind === 'dryrun';
  const applyJob = st.kind === 'stab_apply';
  const now = Date.now() / 1000;
  const res = ST_RES[st.result] || null;
  const head = busy ? (teach ? esc(st.title || 'Teaching') : applyJob ? esc(st.title || 'Applying setting') : (st.curve_live ? 'Target curve running' : st.levels ? 'Finding your limit' : 'Stability test running'))
    : teach ? (st.kind === 'dryrun' ? 'Dry run finished' : 'Teaching finished') : applyJob ? 'Setting applied' : res ? `Stability test ${res[0].toLowerCase()}` : st.state === 'failed' ? 'Stability test could not start' : 'Last stability test';
  const phase = busy ? (st.phase || 'running') : (res ? res[0] : st.state);
  const cur = st.current || {};
  const total = st.total_s || 0, el = st.started ? Math.min(total || 1e9, now - st.started) : 0;
  const pct = total ? Math.max(0, Math.min(100, el / total * 100)) : 0;
  const tally = (st.tally || []).map(t => {
    const vals = t.vals || [];
    const avg = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
    return `<span class="chip"><b>${esc(t.name)}</b>&nbsp;${t.ok}/${t.runs} run${t.runs > 1 ? 's' : ''} ok${avg != null ? ` · avg ${stValTxt(avg, t.unit)}` : ''}${vals.length > 1 ? ` (${stValTxt(Math.min(...vals), '', t.unit === 'fps' ? 1 : 0)}–${stValTxt(Math.max(...vals), '', t.unit === 'fps' ? 1 : 0)})` : ''}</span>`;
  }).join('');
  const lv = st.levels && st.level_i != null ? st.levels[st.level_i] : null;
  const levels = st.levels ? st.levels.map((x, i) => `<span class="st-lv ${x.result === 'pass' ? 'good' : x.result === 'fail' ? 'bad' : i === st.level_i && busy ? 'now' : ''}" title="${esc(x.fail || '')}">${esc(x.label)}</span>`).join('') : '';
  const curTxt = busy && !teach && !applyJob && cur.name ? `${lv ? `Level ${st.level_i + 1} of ${st.levels.length}: <b>${esc(lv.label)}</b> · ` : ''}<b>${esc(cur.name)}</b> · ${cur.phase === 'roaming' ? 'turn' : 'run'} ${cur.run || 1} · ${esc(cur.phase || '')}${cur.until ? ` until ${fmtTime(cur.until)}` : ''}` : '';
  const cls = !busy && res ? res[1] : '';

  if (stLiveKey !== key || !document.getElementById('swLog')) {
    stLiveKey = key;
    liveEl.innerHTML = `<div class="card sw-live ${busy ? 'glow' : ''} st-live ${cls}">
      <div class="sw-live-head">
        <div class="sw-live-title">${busy ? '<span class="dot rec"></span>' : ''}<h2>${head}</h2><span class="sw-phase ${busy && teach ? 'wait' : ''}" id="stLivePhase">${esc(phase)}</span></div>
        <div class="chips">${st.title && !teach && !applyJob ? `<span class="muted small">${esc(st.title)}</span>` : ''}<span class="chip ${busy && st.eta_s ? '' : 'hide'}" id="stLiveEta">${busy && st.eta_s ? esc(swEta(st.eta_s)) + (st.levels ? ' at most' : '') : ''}</span>${(!busy && st.id) ? '<button type="button" class="btn ghost" id="stDismissLive" style="padding:2px 9px;font-size:12px">Dismiss</button>' : ''}</div>
      </div>
      <div class="card st-prompt ${busy && st.prompt ? '' : 'hide'}" id="stLivePrompt"><b>${esc(st.prompt || '')}</b></div>
      <div class="${busy && !teach && !applyJob && total ? '' : 'hide'}" id="stLiveMeterWrap">
        <div class="small ink2" style="margin-bottom:6px">Elapsed <b class="tnum" id="stLiveEl">${fmtClock(el)}</b> of ${st.levels ? 'up to ' : ''}${fmtClock(total)}</div>
        <div class="meter" style="margin-bottom:10px"><i id="stLiveBar" style="width:${pct}%;background:var(--accent)"></i></div>
      </div>
      <div class="st-levels ${levels ? '' : 'hide'}" id="stLiveLevels">${levels}</div>
      <div class="small ink2 ${curTxt ? '' : 'hide'}" id="stLiveCur" style="margin-bottom:6px">${curTxt}</div>
      <div id="stLiveCurveLive">${busy && !teach && !applyJob ? stCurveLiveHTML(st.curve_live) : ''}</div>
      <div id="stLiveTl">${!teach ? stTimeline(st.runs_brief) : ''}</div>
      <div class="chips ${tally ? '' : 'hide'}" id="stLiveTally" style="margin:8px 0 10px">${tally}</div>
      <div id="stLiveVitals">${busy && !teach && !applyJob ? swVitalsHTML(st.live, null, (d.info || {}).limits || {}) : ''}</div>
      <div id="stLiveSparks"></div>
      <p class="st-verdict-line ${!busy && st.verdict ? '' : 'hide'}" id="stLiveVerdict" style="margin:0 0 10px"><b>${esc(st.verdict || '')}</b></p>
      <div class="st-log-bar"><span class="small muted">Engine log</span><div class="toolbar"><button type="button" class="btn ghost" id="stLogPause" style="padding:2px 8px;font-size:11.5px">${stLogPaused ? 'Resume scroll' : 'Pause scroll'}</button><button type="button" class="btn ghost" id="stLogCopy" style="padding:2px 8px;font-size:11.5px">Copy</button></div></div>
      <pre class="sw-log" id="swLog">${esc((st.log || []).slice(-60).join('\n'))}</pre>
      ${busy && !applyJob ? `<div class="toolbar" style="margin-top:12px"><button class="btn danger" id="swStop">${st.kind === 'teach' ? 'Cancel teaching' : st.kind === 'dryrun' ? 'Stop dry run' : 'Stop test'}</button><span class="small muted">${teach ? 'Closes the game, nothing is saved.' : 'Closes the game or 3DMark, puts your settings back and saves the test as stopped. Ctrl+Alt+End on the PC does the same.'}</span></div>` : ''}
    </div>`;
    stUpdateLiveTel(document.getElementById('stLiveSparks'), busy && !teach && !applyJob ? st : null);
    stBindLive(teach);
    const dis = document.getElementById('stDismissLive');
    if (dis) dis.onclick = () => { stDismissedId = st.id || ''; stSave('glStabDismiss', stDismissedId); stLiveKey = ''; liveEl.innerHTML = ''; };
    const pb = document.getElementById('stLogPause');
    if (pb) pb.onclick = () => { stLogPaused = !stLogPaused; pb.textContent = stLogPaused ? 'Resume scroll' : 'Pause scroll'; if (!stLogPaused) { const l = document.getElementById('swLog'); if (l) l.scrollTop = l.scrollHeight; } };
    const cb = document.getElementById('stLogCopy');
    if (cb) cb.onclick = async () => { try { await navigator.clipboard.writeText((document.getElementById('swLog') || {}).textContent || ''); toast('Log copied'); } catch (e) { toast('Select log text to copy', 3000); } };
    const lg0 = document.getElementById('swLog'); if (lg0 && !stLogPaused) lg0.scrollTop = lg0.scrollHeight;
  } else {
    const phEl = document.getElementById('stLivePhase'); if (phEl) phEl.textContent = phase;
    const etaEl = document.getElementById('stLiveEta');
    if (etaEl) { etaEl.classList.toggle('hide', !(busy && st.eta_s)); if (busy && st.eta_s) etaEl.textContent = swEta(st.eta_s) + (st.levels ? ' at most' : ''); }
    const prEl = document.getElementById('stLivePrompt');
    if (prEl) { prEl.classList.toggle('hide', !(busy && st.prompt)); if (busy && st.prompt) prEl.firstElementChild.textContent = st.prompt; }
    const lvEl = document.getElementById('stLiveLevels');
    if (lvEl) { lvEl.classList.toggle('hide', !levels); if (levels) lvEl.innerHTML = levels; }
    const cEl = document.getElementById('stLiveCur');
    if (cEl) { cEl.classList.toggle('hide', !curTxt); if (curTxt) cEl.innerHTML = curTxt; }
    const clEl = document.getElementById('stLiveCurveLive'); if (clEl) clEl.innerHTML = busy && !teach && !applyJob ? stCurveLiveHTML(st.curve_live) : '';
    const tlEl = document.getElementById('stLiveTl'); if (tlEl && !teach) tlEl.innerHTML = stTimeline(st.runs_brief);
    const tyEl = document.getElementById('stLiveTally');
    if (tyEl) { tyEl.classList.toggle('hide', !tally); if (tally) tyEl.innerHTML = tally; }
    const vEl = document.getElementById('stLiveVitals'); if (vEl) vEl.innerHTML = busy && !teach && !applyJob ? swVitalsHTML(st.live, null, (d.info || {}).limits || {}) : '';
    stUpdateLiveTel(document.getElementById('stLiveSparks'), busy && !teach && !applyJob ? st : null);
    const vdEl = document.getElementById('stLiveVerdict');
    if (vdEl) { vdEl.classList.toggle('hide', !(!busy && st.verdict)); if (!busy && st.verdict) vdEl.firstElementChild.textContent = st.verdict; }
    const lg = document.getElementById('swLog');
    if (lg) {
      const atBottom = lg.scrollHeight - lg.scrollTop - lg.clientHeight < 28;
      const txt = (st.log || []).slice(-60).join('\n');
      if (lg.textContent !== txt) { lg.textContent = txt; if (!stLogPaused && atBottom) lg.scrollTop = lg.scrollHeight; }
    }
  }
  if (stClockTimer) { clearInterval(stClockTimer); stClockTimer = null; }
  if (busy && !teach && !applyJob && st.started && total) {
    stClockTimer = setInterval(() => {
      const elNode = document.getElementById('stLiveEl'), barNode = document.getElementById('stLiveBar');
      if (!elNode || !barNode) { clearInterval(stClockTimer); stClockTimer = null; return; }
      const s = Math.min(total, Math.max(0, Date.now() / 1000 - st.started));
      elNode.textContent = fmtClock(s);
      barNode.style.width = Math.max(0, Math.min(100, s / total * 100)) + '%';
    }, 1000);
  }
}

function stBindLive(teach) {
  const s = document.getElementById('swStop');
  if (s) s.onclick = async () => {
    if (await confirmBox(teach ? 'Cancel?' : 'Stop the stability test?', teach ? 'The game closes and nothing is saved.' : 'The current game or 3DMark run is closed, your settings are put back and the test is saved as stopped.', 'Stop', true)) {
      await post('/api/sweep/stop'); toast('Stopping…');
    }
  };
}

// ---------------------------------------------------------------- results
function stHistHTML(h, busy, runningId) {
  if (!h.length) return '<p class="muted">No stability tests yet.</p>';
  const local = !!(swLastData && swLastData.local);
  const avail = h.filter(x => !(busy && x.id === runningId));
  const availIds = new Set(avail.map(x => x.id));
  for (const id of [...stChecked]) if (!availIds.has(id)) stChecked.delete(id);
  const stoppedIds = avail.filter(x => ['stopped', 'interrupted', 'error'].includes(x.result)).map(x => x.id);
  const allChk = avail.length && avail.every(x => stChecked.has(x.id));
  const bar = local ? `<div class="toolbar" style="margin-bottom:8px;justify-content:space-between">
    <div class="toolbar"><button type="button" class="btn danger" id="stDelSel" ${stChecked.size ? '' : 'disabled'} style="padding:4px 10px;font-size:12.5px">Delete selected${stChecked.size ? ` (${stChecked.size})` : ''}</button>
      ${stoppedIds.length ? `<button type="button" class="btn ghost" id="stDelStopped" style="padding:4px 10px;font-size:12.5px">Clear stopped / failed setup (${stoppedIds.length})</button>` : ''}</div>
    <span class="small muted">${h.length} saved run${h.length === 1 ? '' : 's'}</span>
  </div>` : '';
  return bar + `<div class="tablewrap"><table><thead><tr>${local ? `<th style="width:28px"><input type="checkbox" id="stChkAll" aria-label="Select all" ${allChk ? 'checked' : ''} ${avail.length ? '' : 'disabled'}></th>` : ''}<th>Test</th><th>When</th><th class="n">Ran for</th><th class="n">Runs</th><th>Result</th><th></th></tr></thead><tbody>
    ${h.map(x => { const r = ST_RES[x.result] || ['?', 'meh'];
      const dis = !local || (busy && x.id === runningId);
      const vtxt = (x.verdict || '').replace(/^(PASSED|FAILED|STOPPED|INTERRUPTED)[^:]*:\s*/i, '');
      return `<tr class="sw-hist-row ${x.id === stSel ? 'sel' : ''}" data-sth="${esc(x.id)}" style="cursor:pointer">
        ${local ? `<td><input type="checkbox" data-st-chk="${esc(x.id)}" aria-label="Select ${esc(x.title)}" ${stChecked.has(x.id) ? 'checked' : ''} ${dis ? 'disabled' : ''}></td>` : ''}
        <td class="st-title-cell"><b>${stTitleLinked(x.title)}</b>${x.mode === 'search' ? ' <span class="chip">Limit</span>' : x.mode === 'curve' ? ` <span class="chip">Curve${x.curve_mode === 'scan' ? ' scan' : ''}</span>` : ''}${x.recheck ? ' <span class="chip">Re-check</span>' : ''}</td><td class="nw small">${esc(x.started)}</td>
        <td class="n small tnum">${x.elapsed_s != null ? fmtDur(x.elapsed_s) : '–'}</td><td class="n small tnum">${x.runs}</td>
        <td class="small st-verdict-cell"><span class="st-res ${r[1]}">${r[0]}</span> <span class="ink2">${esc(vtxt)}</span></td>
        <td class="n"><button class="btn ghost danger" style="padding:2px 8px;font-size:12px" data-del-st="${esc(x.id)}" ${dis ? 'disabled' : ''}>Delete</button></td></tr>`; }).join('')}
  </tbody></table></div>`;
}

// "... on Profile4" in a test's title opens that profile's card in the Overclock lab
const stTitleLinked = t => esc(t || '').replace(/\bon Profile ?(\d)\b/i, (m, n) =>
  `on <a class="st-prof" href="#/lab/profiles/${encodeURIComponent('profile ' + n)}" title="Open profile ${n} in the Overclock lab">Profile ${n}</a>`);
function stCoverageHTML(c, test) {
  if (!c || (c.top_pct == null && !c.max_mhz && !(c.vbins && c.vbins.length))) return '';
  const low = c.top_pct != null && c.top_pct < 5;
  const vTopMv = c.v_top ? Math.round(c.v_top * 1000) : null;
  const crashMv = c.crash_v ? Math.floor(c.crash_v * 1000 / 25) * 25 : null;
  const mxBin = Math.max(1, ...((c.vbins || []).map(b => b.pct)));
  const vbins = (c.vbins || []).length ? `<div class="st-vbins">${c.vbins.map(b => {
    const isTop = vTopMv && b.mv >= vTopMv - 15, isCrash = crashMv != null && b.mv === crashMv;
    return `<div class="st-vbin ${isCrash ? 'crash' : isTop ? 'top' : ''}"><span class="tnum ink2">${b.mv}–${b.mv + 25} mV</span>
      <div class="st-vbin-bar"><i style="width:${Math.max(2, b.pct / mxBin * 100)}%"></i></div>
      <span class="tnum muted" style="text-align:right">${fmt(b.pct, 0)}%${isCrash ? ' ×' : ''}</span></div>`;
  }).join('')}</div>` : '';
  return `<div class="st-cov ${low ? 'warn' : ''}"><div class="sw-kv-lbl" style="margin-bottom:4px">Coverage &amp; voltage bands ${infoTip('Shows which voltage points on your GPU\'s curve actually got tested. An overclock can pass heavy loads yet still crash at a higher light-load voltage if that band wasn\'t exercised.')}</div>
    <div class="small ink2">${c.top_pct != null ? `<b>${fmt(c.top_pct, 1)}%</b> of loaded time at top of curve (${fmt(c.v_top, 3)} V+, ${fmt(c.top_mhz)} MHz) · ` : ''}peak <b>${fmt(c.max_mhz)} MHz</b> · <b>${c.swings || 0}</b> big load swing${c.swings === 1 ? '' : 's'}${c.crash_v ? ` · <span style="color:var(--critical)">crash @ ${fmt(c.crash_v, 3)} V / ${fmt(c.crash_mhz)} MHz</span>` : ''}</div>
    ${vbins}
    ${low ? `<div class="small" style="color:var(--warning);margin-top:6px">It spent little time near your curve ceiling. Light-load swings, capped runs or a roam test cover light-load points better.</div>` : ''}</div>`;
}

function stPreCrashHTML(fail) {
  const cs = fail && fail.crash_snap;
  if (!cs) return '';
  const cell = (k, v, u) => v != null ? `<div><span>${k}</span><b>${esc(v)}${u || ''}</b></div>` : '';
  const body = [cell('Clock', cs.clk != null ? fmt(cs.clk) : null, ' MHz'), cell('Eff clock', cs.eff_clk != null ? fmt(cs.eff_clk) : null, ' MHz'), cell('Voltage', cs.volt != null ? fmt(cs.volt, 3) : null, ' V'),
    cell('Power', cs.power != null ? fmt(cs.power) : null, ' W'), cell('Hotspot', cs.hotspot != null ? fmt(cs.hotspot, 1) : null, ' °C'),
    cell('VRAM', cs.vram_t != null ? fmt(cs.vram_t, 1) : null, ' °C'), cell('Max pin', cs.pin_max != null ? fmt(cs.pin_max, 2) : null, ' A'),
    cell('Connector', cs.conn_t != null ? fmt(cs.conn_t, 1) : null, ' °C'), cell('CPU', cs.cpu_t != null ? fmt(cs.cpu_t, 1) : null, ' °C')].filter(Boolean).join('');
  return body ? `<div class="sw-kv-lbl" style="margin-top:8px">Readings at crash instant</div><div class="st-precrash">${body}</div>` : '';
}

function stCurveResultHTML(t) {
  const cv = t && t.curve;
  if (!cv) return '';
  if (cv.mode === 'scan') {
    const chips = (cv.steps || []).map(st => {
      const cls = st.result === 'pass' ? 'pass' : st.result === 'fail' ? 'fail' : '';
      const sub = st.result === 'fail' ? esc(ST_FAIL[st.fail_kind] || 'Failed') : st.on_target_pct != null ? `${fmt(st.on_target_pct, 0)}% on target` : (st.result || '–');
      return `<div class="st-scan-chip ${cls}" title="${esc(st.fail || '')}"><b>${st.mv} mV</b>${st.mhz ? ` <span class="muted">${st.mhz} MHz</span>` : ''}<div class="small ${cls ? '' : 'muted'}">${sub}</div></div>`;
    }).join('');
    return `<div class="sw-kv-lbl" style="margin:12px 0 4px">Curve health map (${cv.lo_mv}–${cv.hi_mv} mV, ${cv.step_min} min per point) ${infoTip('Pass/fail map for each voltage point tested. Any failed voltage point needs a slightly lower clock offset in MSI Afterburner.')}</div><div class="st-scan-map">${chips}</div>`;
  }
  const pcts = (t.runs || []).map(r => r.curve && r.curve.on_target_pct).filter(x => x != null);
  const avgPct = pcts.length ? Math.round(pcts.reduce((a, b) => a + b, 0) / pcts.length) : null;
  const tgt = cv.mode === 'point' ? `${cv.mv} mV ceiling` : `${cv.lo_mv}–${cv.hi_mv} mV band`;
  return `<div class="st-cov" style="margin-top:10px"><div class="sw-kv-lbl" style="margin-bottom:4px">Target curve ${infoTip(TIPS.stabcurve)}</div>
    <div class="small ink2">Targeted <b>${esc(tgt)}</b>${cv.cap_mhz ? ` (${cv.cap_mhz} MHz cap)` : ''}${avgPct != null ? ` · spent <b>${avgPct}%</b> of loaded time on target` : ''}${cv.rtss ? ' · live RTSS steering' : ''}.</div></div>`;
}

function stDetailHTML(d) {
  const t = d.test, r = ST_RES[t.result] || ['?', 'meh'], c = d.coverage || {};
  const local = !!(swLastData && swLastData.local);
  const sett = Object.entries(t.settings || {}).map(([k, v]) => `<span class="chip"><b>${esc(k)}</b>&nbsp;${esc(v)}</span>`).join('');
  const allRuns = t.runs || [];
  const fail = allRuns.find(x => !x.ok && x.fail_kind && x.fail_kind !== 'stopped') || (t.result !== 'passed' && t.result !== 'stopped' && t.result !== 'running' ? { fail: t.verdict || 'Stopped with an error', name: t.title, fail_kind: t.result } : null);
  const s = t.search;
  const anyFrames = (d.summary || []).some(x => x.fps_avg != null);
  const okCount = allRuns.filter(x => x.ok).length;
  const maxHot = (d.summary || []).reduce((m, x) => x.max_hotspot_c != null ? Math.max(m ?? 0, x.max_hotspot_c) : m, null);
  const maxPin = (d.summary || []).reduce((m, x) => x.max_pin_a != null ? Math.max(m ?? 0, x.max_pin_a) : m, null);
  const maxConn = (d.summary || []).reduce((m, x) => x.max_conn_c != null ? Math.max(m ?? 0, x.max_conn_c) : m, null);

  const rows = (d.summary || []).map(x => `<tr><td><b>${esc(x.name)}</b>${x.level ? ` <span class="small muted">@ ${esc(x.level)}</span>` : ''}${x.capped_runs ? ` <span class="small muted">(${x.capped_runs} capped)</span>` : ''}${x.fg_factor ? ` <span class="chip">${x.fg_factor}x FG</span>` : ''}</td><td class="n tnum">${x.ok}/${x.runs}</td><td class="n tnum">${fmtDur(x.secs)}</td>
      <td class="n tnum">${x.mean != null ? `${stValTxt(x.mean, x.unit)} <span class="small muted">(${stValTxt(x.min, '', x.unit === 'fps' ? 1 : 0)}–${stValTxt(x.max, '', x.unit === 'fps' ? 1 : 0)})</span>` : '–'}</td>
      <td class="n tnum">${x.stability_pct != null ? fmt(x.stability_pct, 1) + '%' : '–'}</td>
      ${anyFrames ? `<td class="n tnum">${x.low1_min != null ? fmt(x.low1_min, 1) : '–'}</td><td class="n tnum">${x.stutters_min != null ? fmt(x.stutters_min, 2) : '–'}</td>` : ''}
      <td class="n tnum">${x.top_pct != null ? fmt(x.top_pct, 1) + '%' : '–'}</td><td class="n tnum">${fmt(x.max_mhz)}</td>
      <td class="n tnum">${x.stretch_pct != null ? fmt(x.stretch_pct, 1) + '%' : '–'}</td><td class="n tnum">${x.avg_power != null ? fmt(x.avg_power) : '–'}</td>
      <td class="n tnum">${fmt(x.max_hotspot_c, 1)}</td><td class="n tnum">${fmt(x.max_mem_junction_c, 1)}</td><td class="n tnum">${fmt(x.max_conn_c, 1)}</td><td class="n tnum">${fmt(x.max_pin_a, 2)}</td></tr>`).join('');
  const runs = allRuns.map((x, idx) => { const cv = (x.hw || {}).cov || {}, fr = x.frames || {};
    return `<tr data-run-row="${idx}"><td class="tnum">${x.n ?? '–'}</td><td>${esc(x.name)}${x.level ? ` <span class="small muted">@ ${esc(x.level)}</span>` : ''}${x.capped ? ` <span class="small muted">(${x.capped} fps cap)</span>` : ''}${x.perf_warn ? ` <span class="chip" style="border-color:var(--warning)" title="${esc(x.perf_warn)}">Slowdown</span>` : ''}</td><td class="nw small">${x.start ? fmtTime(x.start) : '–'}</td><td class="n small tnum">${x.dur_s != null ? fmtClock(x.dur_s) : '–'}</td>
      <td class="small">${x.ok ? '<span class="st-res good">OK</span>' : `<span class="st-res ${x.fail_kind === 'stopped' ? 'meh' : 'bad'}">${esc(ST_FAIL[x.fail_kind] || x.fail_kind || 'Fail')}</span>`}${x.blame ? ` <span class="chip">${esc(ST_BLAME[x.blame] || x.blame)}</span>` : ''}</td>
      <td class="n tnum">${x.value != null ? stValTxt(x.value, x.unit) : '–'}</td>${anyFrames ? `<td class="n tnum">${fr.low1_fps != null ? fmt(fr.low1_fps, 1) : '–'}</td><td class="n tnum">${fr.stutters ?? '–'}</td>` : ''}
      <td class="n tnum">${cv.top_pct != null ? fmt(cv.top_pct, 0) + '%' : '–'}</td><td class="n tnum">${fmt(cv.max_mhz)}</td><td class="n tnum">${fmt((x.hw || {}).max_hotspot_c, 1)}</td><td class="n tnum">${fmt((x.hw || {}).max_pin_a, 2)}</td></tr>`; }).join('');
  const evs = (t.events || []).map(e => `<li><span class="tnum muted">${esc(e.when)}</span> ${e.blame ? `<span class="chip">${esc(ST_BLAME[e.blame] || e.blame)}</span> ` : ''}${esc(e.text)}</li>`).join('');
  const backs = Object.entries(t.save_backups || {}).map(([k, p]) => `<div class="small muted">Saves backed up before ${esc(k)}: <span class="tnum">${esc(p)}</span></div>`).join('');
  const levels = s ? `<div class="sw-kv-lbl" style="margin:12px 0 6px">Levels tried (${esc(ST_LIMIT[s.what] ? ST_LIMIT[s.what].name : s.what)}, ${s.level_min} min${s.confirm_min ? ` + ${s.confirm_min} min confirm` : ''})</div>
    <div class="st-levels">${(s.levels || []).map(x => `<span class="st-lv ${x.result === 'pass' ? 'good' : x.result === 'fail' ? 'bad' : ''}" title="${esc(x.fail || '')}">${esc(x.label)}${x.result === 'fail' ? ` · ${esc(ST_FAIL[x.fail_kind] || 'crash')}` : x.result === 'pass' ? (x.confirmed ? ' · confirmed' : ' · passed') : ''}</span>`).join('')}</div>
    ${s.found ? `<div class="toolbar" style="margin-top:8px">${s.applied ? `<span class="chip" style="color:var(--good-ink)">Applied ${esc(s.applied.label)} on ${esc(s.applied.when)}</span>` : `<button class="btn primary" id="stApply" ${local ? '' : 'disabled'}>Apply ${esc(s.found.label)}</button><span class="small muted">${s.what === 'xbar' ? 'Saves it into mVolt+\'s startup profile' : 'Saves it into your Afterburner profile'} (backup first)</span>`}</div>` : ''}` : '';
  const re = t.recheck_of ? `<div class="small ink2" style="margin-top:8px">Re-check of <a href="#" data-open-st="${esc(t.recheck_of.id)}">${esc(t.recheck_of.title || 'an earlier test')}</a>.</div>` : '';
  const showFailCard = fail && t.result !== 'passed';
  const passedSearchFail = fail && t.result === 'passed' && s ? `<details style="margin:8px 0"><summary class="small ink2" style="cursor:pointer">Earlier step crash note (${esc(fail.level || '')}: ${esc(ST_FAIL[fail.fail_kind] || 'crash')})</summary><div class="small muted" style="margin-top:4px">${esc(fail.fail)}${stPreCrashHTML(fail)}</div></details>` : '';
  return `<div class="st-verdict ${r[1]}"><span class="st-res ${r[1]}">${r[0]}</span><b>${esc(t.verdict || 'Still running')}</b></div>
    ${re}
    ${showFailCard ? `<div class="card st-failbox"><b>What happened:</b> ${esc(fail.fail)}${fail.blame ? ` <span class="chip">${esc(ST_BLAME[fail.blame] || fail.blame)}</span>` : ''}
      <div class="small muted" style="margin-top:4px">${esc(fail.name)}${fail.level ? ' @ ' + esc(fail.level) : ''}${fail.start ? ' · ' + fmtWhen(fail.start) : ''}${fail.dur_s != null ? ` · ${fmtClock(fail.dur_s)} into the run` : ''}</div>
      ${stPreCrashHTML(fail)}
      <div class="toolbar" style="margin-top:10px">${!t.recheck_of && !s && fail.test ? `<button class="btn" id="stRecheck" ${local ? '' : 'disabled'}>Was it the overclock? Re-check at stock</button>` : ''}<button class="btn" id="stReuse">Load into form</button><button class="btn ghost" id="stAsk">Ask Claude</button><button class="btn ghost danger" id="stDelCur" ${(!local || t.result === 'running') ? 'disabled' : ''}>Delete test</button></div></div>`
      : `<div class="toolbar" style="margin:10px 0"><button class="btn" id="stReuse">Load into form</button><button class="btn ghost" id="stAsk">Ask Claude</button><button class="btn ghost danger" id="stDelCur" ${(!local || t.result === 'running') ? 'disabled' : ''}>Delete test</button></div>${passedSearchFail}`}
    <div class="kpis" style="margin:10px 0 12px">
      <div class="k"><div class="l">Runtime</div><div class="v tnum">${fmtDur(t.elapsed_s || 0)}</div></div>
      <div class="k"><div class="l">Runs passed</div><div class="v tnum">${okCount}/${allRuns.length}</div></div>
      <div class="k"><div class="l">Peak / Top curve ${infoTip(TIPS.sttopcurve)}</div><div class="v tnum">${fmt(c.max_mhz)} <small>MHz</small>${c.top_pct != null ? ` <span class="small muted">(${fmt(c.top_pct, 1)}%)</span>` : ''}</div></div>
      <div class="k"><div class="l">Worst Hotspot / Conn / Pin ${infoTip('Hottest GPU internal spot, hottest 12V power connector reading, and highest single-pin current recorded during this test.')}</div><div class="v tnum" style="font-size:16px">${maxHot != null ? fmt(maxHot, 1) + '°' : '–'} / ${maxConn != null ? fmt(maxConn, 1) + '°' : '–'} / ${maxPin != null ? fmt(maxPin, 2) + ' A' : '–'}</div></div>
    </div>
    <div class="small ink2" style="margin:0 0 8px">Started ${esc(t.started)} · ${t.mode === 'cycle' ? 'cycling' : t.mode === 'search' ? 'finding the limit' : t.mode === 'curve' ? 'target curve' : 'one test'}${(t.options || {}).sync_off ? ' · G-SYNC/V-Sync off' : ''}${(t.options || {}).swings ? ' · light-load swings' : ''}${(t.options || {}).cap_fps ? ` · capped runs at ${t.options.cap_fps} fps` : ''}${(t.options || {}).idle_check ? ' · idle check' : ''}${(t.options || {}).stop_on_whea === false ? ' · WHEA ignored' : ''}</div>
    ${sett ? `<div class="sw-kv-lbl" style="margin-bottom:5px">Tested on</div><div class="chips" style="margin-bottom:12px">${sett}</div>` : ''}
    ${levels}
    ${stCurveResultHTML(t)}
    ${stCoverageHTML(c, t)}
    <div class="sec card flush st-tel-card" id="stTelCard">
      <div class="sec-h"><h2>Telemetry</h2>
        <div class="toolbar">
          <span class="muted small">Drag to select · Ctrl+scroll to zoom · Shift+drag to pan · ←/→ to step</span>
          <button type="button" class="btn ghost" id="stTPan" disabled title="Drag across charts to pan while zoomed">Pan</button>
          <button type="button" class="btn" id="stTZoom" disabled>Zoom in</button>
          <button type="button" class="btn" id="stTBack" disabled title="Step back one zoom level (Backspace)">Step out</button>
          <button type="button" class="btn" id="stTReset" disabled>Show whole test</button>
        </div>
      </div>
      <div class="telemetry">
        <div class="lanes" id="stLanes"><p class="muted small" style="padding:14px 0">Loading telemetry…</p></div>
        <div class="readout"><div class="sticky" id="stReadout"></div></div>
      </div>
    </div>
    ${allRuns.length ? `<div class="sw-kv-lbl" style="margin:12px 0 5px">Runs in order</div>${stTimeline(allRuns.map(x => ({ ...x, dur: x.dur_s, kind: x.fail_kind })), true)}` : ''}
    ${rows ? `<div class="tablewrap st-sum-tbl" style="margin-top:12px"><table><thead><tr><th>Test</th><th class="n">Runs</th><th class="n">Time</th><th class="n">Result (min–max)</th><th class="n">Consist.${infoTip(TIPS.stconsistency)}</th>${anyFrames ? `<th class="n">1% low${infoTip(TIPS.p1)}</th><th class="n">Stut/m${infoTip(TIPS.hitch)}</th>` : ''}<th class="n">Top %${infoTip(TIPS.sttopcurve)}</th><th class="n">Peak MHz</th><th class="n">Stretch${infoTip(TIPS.stretch)}</th><th class="n">Avg W</th><th class="n">Hot °C${infoTip(TIPS.hotspot)}</th><th class="n">VRAM °C${infoTip(TIPS.vramtemp)}</th><th class="n">Conn °C${infoTip(TIPS.wireview)}</th><th class="n">Pin A${infoTip(TIPS.pinmax)}</th></tr></thead><tbody>${rows}</tbody></table></div>` : '<p class="muted">No runs recorded.</p>'}
    ${evs ? `<div class="sw-kv-lbl" style="margin:12px 0 5px">What Windows logged during the test</div><ul class="small" style="margin:0;padding-left:18px;display:grid;gap:3px">${evs}</ul>` : ''}
    ${runs ? `<details id="stRunsDet" style="margin-top:12px"><summary class="small ink2" style="cursor:pointer">Every run (${allRuns.length})</summary><div class="tablewrap st-sum-tbl" style="margin-top:8px"><table><thead><tr><th>#</th><th>Test</th><th>Started</th><th class="n">Length</th><th>Result</th><th class="n">Score / fps</th>${anyFrames ? '<th class="n">1% low</th><th class="n">Stutters</th>' : ''}<th class="n">Top</th><th class="n">Peak MHz</th><th class="n">Hotspot</th><th class="n">Pin A</th></tr></thead><tbody>${runs}</tbody></table></div></details>` : ''}
    ${backs ? `<div style="margin-top:10px">${backs}</div>` : ''}`;
}

function stRecheckDialog(t) {
  const fail = (t.runs || []).find(x => !x.ok && x.fail_kind && x.fail_kind !== 'stopped');
  if (!fail) return;
  const mins = Math.max(15, Math.min(120, Math.round(((t.elapsed_s || 900) / 60) * 1.5 / 5) * 5));
  modal(`<h2>Was it the overclock?</h2><form id="rcForm">
    <p class="small ink2" style="margin:0">Runs <b>${esc(fail.name)}</b> again on safe settings. If it runs clean, the crash points at your overclock; if it crashes there too, it's the game, its mods or something else. Your own settings are backed up first and put back at the end.</p>
    <div style="display:grid;gap:10px;margin-top:10px">
      <label style="display:grid;gap:4px;font-size:13px"><span class="ink2">Run it on</span><select id="rcProf"><option value="stock">Stock clocks (curve, VRAM, XBAR and SYS offsets all off)</option>${[1, 2, 3, 4, 5].map(p => `<option value="${p}">Afterburner Profile${p}</option>`).join('')}</select></label>
      <label style="display:grid;gap:4px;font-size:13px"><span class="ink2">For (minutes)</span><input type="number" id="rcMin" value="${mins}" min="5" max="600" style="width:110px"><span class="small muted">The crash came ${fmtDur(t.elapsed_s || 0)} in, so this gives it about half as long again to show up.</span></label>
    </div>
    <div class="acts"><button type="button" class="btn" data-x>Cancel</button><button type="submit" class="btn primary" id="rcGo">Start re-check</button></div></form>`, (box, close) => {
    box.querySelector('[data-x]').onclick = close;
    box.querySelector('#rcForm').onsubmit = async (ev) => {
      ev.preventDefault();
      const o = t.options || {};
      const job = { kind: 'stability', mode: 'single', items: [{ test: fail.test, minutes: +box.querySelector('#rcMin').value }], total_min: +box.querySelector('#rcMin').value,
        profile: box.querySelector('#rcProf').value, recheck_of: t.id, swings: o.swings !== false, frames: o.frames !== false, cap_fps: o.cap_fps || 0, sync_off: !!o.sync_off, stop_on_whea: o.stop_on_whea !== false };
      close();
      try { await post('/api/sweep/start', job); toast('Re-check started'); swRefresh(); } catch (e) { toast(e.message, 7000); }
    };
  });
}

function stMountTelemetry(d, tel) {
  const card = document.getElementById('stTelCard');
  const lanes = document.getElementById('stLanes');
  const readout = document.getElementById('stReadout');
  const grp = stResetGroup('st_tl');
  stTelCtx = null;
  if (!card || !lanes || !readout) return;
  if (!tel || !tel.t || tel.t.length < 2) { card.style.display = 'none'; return; }
  card.style.display = '';
  lanes.textContent = '';

  const t = d.test || {}, allRuns = t.runs || [];
  const x = tel.t.map(s => s / 60);
  const span = [Math.min(0, x[0]), Math.max(0.1, x[x.length - 1], (t.elapsed_s || 0) / 60)];
  const L = [];
  const has = k => Array.isArray(tel[k]) && tel[k].some(v => v != null);

  const lim = [];
  if (has('lim_power')) {
    let st = null;
    tel.lim_power.forEach((v, i) => {
      if (v != null && v >= 0.5) { if (st == null) st = i; }
      else if (st != null) { lim.push({ x0: x[st], x1: x[i], color: '--warning', alpha: .1 }); st = null; }
    });
    if (st != null) lim.push({ x0: x[st], x1: x[x.length - 1], color: '--warning', alpha: .1 });
  }

  const baseTs = Number(tel.base_ts) || Number(t.started_ts) || 0;
  const runBands = [], crashLines = [];
  if (baseTs) {
    allRuns.forEach((r, idx) => {
      if (r.start && r.end && r.end >= r.start) {
        const x0 = (r.start - baseTs) / 60, x1 = (r.end - baseTs) / 60;
        if (x1 >= -1 && x0 <= span[1] + 1) {
          runBands.push({ x0: Math.max(span[0], x0), x1: Math.min(span[1], x1), color: '--accent', alpha: .06, label: allRuns.length <= 12 ? (r.level || `#${r.n || idx + 1}`) : null });
        }
      }
      if (!r.ok && r.fail_kind && r.fail_kind !== 'stopped' && (r.end || r.start)) {
        const cx = ((r.end || r.start) - baseTs) / 60;
        if (cx >= -1 && cx <= span[1] + 1) crashLines.push({ x: Math.max(span[0], Math.min(span[1], cx)), color: '--critical', label: ST_FAIL[r.fail_kind] || 'Crash' });
      }
    });
  }
  const runBandsQuiet = runBands.map(b => ({ ...b, label: null }));

  const voltHlines = [];
  if (t.curve) {
    if (t.curve.mode === 'point' && t.curve.mv) {
      voltHlines.push({ y: t.curve.mv / 1000, label: `Target ${t.curve.mv} mV`, color: '--accent', alpha: .75, dash: [5, 4], includeIfNear: true });
    } else if (t.curve.lo_mv && t.curve.hi_mv) {
      voltHlines.push({ y: t.curve.lo_mv / 1000, label: `${t.curve.lo_mv} mV`, color: '--accent', alpha: .65, dash: [5, 4], includeIfNear: true });
      voltHlines.push({ y: t.curve.hi_mv / 1000, label: `${t.curve.hi_mv} mV`, color: '--accent', alpha: .65, dash: [5, 4], includeIfNear: true });
    }
  }

  const lane = (title, unit, opts) => {
    const box = document.createElement('div');
    box.className = 'lane';
    box.innerHTML = `<div class="lane-h"><span>${esc(title)}</span><span class="muted">${esc(unit)}</span></div><div></div>`;
    lanes.append(box);
    const c = Charts.line(box.lastElementChild, {
      group: 'st_tl', brush: true, unit, fmtX: fmtMin, fmtHover: v => fmtClock(v * 60),
      legend: opts.series.length > 1, tip: false, domain: span, padLeft: 50, ...opts,
    });
    c.title = title;
    L.push(c);
    return c;
  };

  let labelledRun = false;
  const firstBands = () => {
    const out = labelledRun ? [...runBandsQuiet, ...lim] : [...runBands, ...lim];
    labelledRun = true;
    return out;
  };

  const limStrip = typeof limitStrip === 'function' ? limitStrip(tel) : null;
  if (limStrip) lane('What held the GPU clock back', '', { x, height: 30, padLeft: 50, strip: limStrip, bands: [], series: [], legend: true });

  const clkKey = has('gpu_clock') ? 'gpu_clock' : 'gpu_eff_clock';
  if (has(clkKey)) {
    lane('GPU clock', 'MHz', { x, height: 110, fmtY: v => fmt(v), bands: firstBands(), vlines: crashLines, series: [{ name: 'GPU clock', color: '--s1', values: tel[clkKey], fill: true }] });
  }
  if (has('gpu_load')) {
    lane('GPU usage', '%', { x, height: 105, yMin: 0, yMax: 100, fmtY: v => fmt(v), bands: [...runBandsQuiet, ...lim], series: [{ name: 'GPU load', color: '--s1', values: tel.gpu_load }] });
  }
  if (has('gpu_voltage')) {
    lane('GPU voltage', 'V', { x, height: 90, fmtY: v => fmt(v, 3), bands: firstBands(), vlines: crashLines, hlines: voltHlines, series: [{ name: 'GPU voltage', color: '--s1', values: tel.gpu_voltage }] });
  }
  if (has('gpu_power')) {
    lane('GPU power' + (lim.length ? ' (shaded: at the power limit)' : ''), 'W', { x, height: 110, fmtY: v => fmt(v), bands: firstBands(), series: [{ name: 'GPU power', color: '--s1', values: tel.gpu_power }] });
  }
  const temps = [['GPU core', 'gpu_temp', '--s1'], ['GPU hotspot', 'hotspot', '--s4'], ['GPU memory', 'gpu_mem_temp', '--s2'], ['CPU', 'cpu_temp', '--s3']].filter(p => has(p[1]));
  if (temps.length) {
    lane('Temperatures', '°C', { x, height: 130, fmtY: v => fmt(v, 1), bands: runBandsQuiet, series: temps.map(p => ({ name: p[0], color: p[2], values: tel[p[1]] })) });
  }
  if (has('conn_pin_max')) {
    lane('Highest 12V pin current', 'A', { x, height: 90, fmtY: v => fmt(v, 2), yZero: true, bands: runBandsQuiet, hlines: [{ y: 9.2, label: '9.2 A rating', color: '--warning', alpha: .85, includeIfNear: true }], series: [{ name: 'Highest pin', color: '--s1', values: tel.conn_pin_max }] });
  }
  if (has('conn_temp')) {
    lane('Connector temp', '°C', { x, height: 85, fmtY: v => fmt(v, 1), bands: runBandsQuiet, series: [{ name: 'Connector', color: '--s2', values: tel.conn_temp }] });
  }

  if (!L.length) { card.style.display = 'none'; return; }
  L.forEach((c, i) => { c.o.xAxis = i === L.length - 1; c.draw(); });
  Charts.bindKeys('st_tl', lanes);

  let sel = null;
  const rangeSummary = (r) => {
    const t0s = r[0] * 60, t1s = r[1] * 60;
    const statsFor = (arr) => {
      if (!arr) return null;
      let sum = 0, cnt = 0, mx = -Infinity;
      for (let i = 0; i < tel.t.length; i++) {
        if (tel.t[i] < t0s || tel.t[i] > t1s) continue;
        const v = arr[i];
        if (v != null && isFinite(v)) { sum += v; cnt++; if (v > mx) mx = v; }
      }
      return cnt ? { avg: sum / cnt, max: mx } : null;
    };
    const clk = statsFor(tel[clkKey]), vlt = statsFor(tel.gpu_voltage), pwr = statsFor(tel.gpu_power), hot = statsFor(tel.hotspot || tel.gpu_temp), pin = statsFor(tel.conn_pin_max);
    return `<div class="sel-card"><div class="small ink2">Selected ${fmtClock(t0s)} to ${fmtClock(t1s)} (${fmtClock(Math.max(0, t1s - t0s))})</div>
      ${clk ? `<div class="row"><span>GPU clock</span><b>${fmt(clk.avg)} MHz</b></div>` : ''}
      ${vlt ? `<div class="row"><span>GPU voltage</span><b>${fmt(vlt.avg, 3)} V</b></div>` : ''}
      ${pwr ? `<div class="row"><span>GPU power</span><b>${fmt(pwr.avg)} W</b></div>` : ''}
      ${hot ? `<div class="row"><span>Hotspot peak</span><b>${fmt(hot.max, 1)} °C</b></div>` : ''}
      ${pin ? `<div class="row"><span>Pin peak</span><b>${fmt(pin.max, 2)} A</b></div>` : ''}
      <div class="sel-acts"><button type="button" class="btn" data-st-zoomsel>Zoom in</button><button type="button" class="btn ghost" data-st-clearsel>Clear</button></div></div>`;
  };

  const panBtn = document.getElementById('stTPan'), zoomBtn = document.getElementById('stTZoom'), backBtn = document.getElementById('stTBack'), resetBtn = document.getElementById('stTReset');
  const syncButtons = () => {
    if (zoomBtn) zoomBtn.disabled = !sel;
    if (resetBtn) resetBtn.disabled = !grp.domain;
    if (backBtn) backBtn.disabled = !grp.zoomStack.length && !grp.domain;
    if (panBtn) { panBtn.disabled = !grp.domain; panBtn.classList.toggle('on', !!(grp.domain && grp.panMode)); }
  };
  const zoomTo = (d2) => { if (L.length) L[0].zoom(d2); syncButtons(); };

  const idle = () => {
    const srcNote = tel.source === 'spark' ? ' (2s summary)' : ` · ${fmt(tel.samples)} samples`;
    readout.innerHTML = `<div class="rt">${fmtMin(span[1])}</div><div class="small ink2">Hover the charts or press ←/→ to read every channel${srcNote}. Drag across a chart to inspect or zoom a stretch.</div>${sel ? rangeSummary(sel) : ''}`;
    const z = readout.querySelector('[data-st-zoomsel]'), c = readout.querySelector('[data-st-clearsel]');
    if (z) z.onclick = () => zoomTo(sel);
    if (c) c.onclick = () => { grp.sel = null; sel = null; L.forEach(ch => ch.overlay()); idle(); syncButtons(); };
  };

  grp.onCursor = (xv) => {
    if (xv == null) return idle();
    const rows = L.map(c => ({ title: c.title, vals: c.valuesAt(xv) }));
    readout.innerHTML = `<div class="rt">${fmtClock(xv * 60)}</div>` + rows.map(r => `<div><div class="small muted">${esc(r.title)}</div>${r.vals.map(v => `<div class="row"><span><i style="background:${v.color}"></i>${esc(v.name)}</span><b>${v.value == null ? '–' : (v.fmt ? v.fmt(v.value) : v.value)} <small class="muted">${esc(v.unit || '')}</small></b></div>`).join('')}</div>`).join('');
  };
  grp.onSelect = (range) => { sel = range; syncButtons(); idle(); };
  grp.onZoom = () => syncButtons();

  if (zoomBtn) zoomBtn.onclick = () => sel && zoomTo(sel);
  if (backBtn) backBtn.onclick = () => { if (L.length) L[0].zoomBack(); syncButtons(); };
  if (resetBtn) resetBtn.onclick = () => zoomTo(null);
  if (panBtn) panBtn.onclick = () => { if (!grp.domain) return; grp.panMode = !grp.panMode; syncButtons(); };

  stTelCtx = { grp, L, baseTs, span, setSel: (r) => { sel = r; grp.sel = r; L.forEach(ch => ch.overlay()); grp.onSelect(r); } };
  syncButtons();
  idle();
}

async function stShow() {
  const el = document.getElementById('stDetail'); if (!el || !stSel) return;
  const tok = ++stShowTok, want = stSel;
  try {
    const d = await api('/api/stability/detail?id=' + encodeURIComponent(want));
    if (tok !== stShowTok || stSel !== want || !document.getElementById('stDetail')) return;
    el.innerHTML = stDetailHTML(d);
    const t = d.test;
    const rc = document.getElementById('stRecheck'); if (rc) rc.onclick = () => stRecheckDialog(t);
    const ru = document.getElementById('stReuse');
    if (ru) ru.onclick = () => {
      const o = t.options || {}, sr = t.search, cv = t.curve;
      const p = {
        name: t.title || 'Previous test',
        mode: t.mode === 'search' ? 'limit' : t.mode,
        items: (t.items || []).map(x => ({ test: x.test, minutes: x.minutes || 10 })),
        total_min: Math.max(1, Math.round((t.planned_s || 3600) / 60)),
        options: { swings: o.swings !== false, frames: o.frames !== false, cap: !!o.cap_fps, capFps: o.cap_fps || 60,
          sync: !!o.sync_off, whea: o.stop_on_whea !== false, idleCheck: !!o.idle_check, stopReg: !!o.stop_on_regression, profile: o.profile || 'now' },
        search: sr ? { what: sr.what, start: (sr.levels && sr.levels[0] && sr.levels[0].value) || 0,
          step: sr.levels && sr.levels.length > 1 ? Math.abs(sr.levels[0].value - sr.levels[1].value) : 15,
          count: (sr.levels || []).length || 6, levelMin: sr.level_min || 20, confirmMin: sr.confirm_min || 0, fromMv: sr.from_mv || 0 } : null,
        curve: cv ? { sub: cv.mode || 'point', mv: cv.mv || 950, loMv: cv.lo_mv || 925, hiMv: cv.hi_mv || 975,
          scanPts: cv.mode === 'scan' && Array.isArray(cv.points) ? cv.points : [], stepMin: cv.step_min || 5,
          live: cv.live !== false, rtss: cv.rtss !== false } : null,
      };
      stApplyPlan(p);
      document.getElementById('stForm')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    };
    const ask = document.getElementById('stAsk');
    if (ask) ask.onclick = () => askClaudeAbout({ title: 'Ask Claude about this stability test', what: 'the test written out (verdict, coverage, every run)',
      logs: 'its files', brief: `/api/stability/brief?id=${encodeURIComponent(t.id)}`, exportUrl: '/api/stability/export', exportBody: { id: t.id },
      zip: `/api/stability/logs.zip?id=${encodeURIComponent(t.id)}` });
    const delCur = document.getElementById('stDelCur');
    if (delCur) delCur.onclick = async () => {
      if (!await confirmBox('Delete this stability test?', 'Removes its results permanently (save backups are kept).', 'Delete', true)) return;
      stDeleteIds([t.id]);
    };
    const ap = document.getElementById('stApply');
    if (ap) ap.onclick = async () => {
      const f = t.search.found, what = t.search.what;
      if (what === 'xbar') {
        if (!await confirmBox(`Apply ${f.label}?`, 'Saves it into mVolt+\'s startup profile (taking a backup first) and restarts it.', 'Apply')) return;
        try { await post('/api/sweep/start', { kind: 'stab_apply', id: t.id }); toast(`Applying ${f.label}…`); swRefresh(); } catch (e) { toast(e.message, 6000); }
        return;
      }
      // a core limit is saved one curve step (15 MHz) below where it passed, for a safety margin; it can be changed here
      const suggest = what === 'core' && f.value > 15 ? f.value - 15 : f.value;
      abSavePicker({ title: `Save your ${what === 'core' ? 'core clock' : 'memory'} result`,
        intro: what === 'core' ? `The test passed at ${f.label}. Saving 15 MHz below that leaves a little safety margin for other games.` : `The test passed at ${f.label}.`,
        value: suggest, valueLabel: what === 'core' ? 'Core offset to save' : 'Memory offset to save', unit: 'MHz',
        onSave: async (slot, overwrite, value) => {
          await post('/api/sweep/start', { kind: 'stab_apply', id: t.id, target_slot: slot, overwrite, value });
          toast(`Saving ${value >= 0 ? '+' : ''}${value} MHz to Profile ${slot}…`); swRefresh();
        } });
    };
    el.querySelectorAll('[data-open-st]').forEach(a => a.onclick = (ev) => { ev.preventDefault(); stSel = a.dataset.openSt; stRenderHist(true); stShow(); });
    el.querySelectorAll('[data-run-idx]').forEach(seg => seg.onclick = () => {
      const idx = seg.dataset.runIdx;
      el.querySelectorAll('[data-run-idx]').forEach(s2 => s2.classList.toggle('hi', s2 === seg));
      const det = document.getElementById('stRunsDet'); if (det) det.open = true;
      el.querySelectorAll('[data-run-row]').forEach(tr => tr.classList.toggle('st-run-hi', tr.dataset.runRow === idx));
      const row = el.querySelector(`[data-run-row="${idx}"]`);
      if (row) row.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      const r = (t.runs || [])[+idx];
      if (r && r.start && r.end && stTelCtx && stTelCtx.baseTs) {
        const range = [Math.max(stTelCtx.span[0], (r.start - stTelCtx.baseTs) / 60), Math.min(stTelCtx.span[1], (r.end - stTelCtx.baseTs) / 60)];
        if (range[1] > range[0]) {
          stTelCtx.setSel(range);
          Charts.flash('st_tl');
        }
      }
    });
    let tel = null;
    try { tel = await api('/api/stability/telemetry?id=' + encodeURIComponent(want)); }
    catch (e) { tel = stSparkToTel(t.spark, t.started_ts); }
    if (tok !== stShowTok || stSel !== want || !document.getElementById('stLanes')) return;
    stMountTelemetry(d, tel);
  } catch (e) { if (tok === stShowTok) el.innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
}

function stRenderHist(force) {
  const el = document.getElementById('stHist'); if (!el || !stData) return;
  const busy = !!(swLastData && swLastData.running), rid = ((swLastData || {}).status || {}).id;
  const chkSig = [...stChecked].sort().join(',');
  const sig = JSON.stringify(stData.history.map(x => [x.id, x.result, x.runs, x.elapsed_s, x.verdict])) + stSel + busy + chkSig;
  if (!force && sig === stHistSig) return;
  stHistSig = sig;
  el.innerHTML = stHistHTML(stData.history, busy, rid);
  el.querySelectorAll('[data-sth]').forEach(r => r.onclick = (ev) => {
    if (ev.target.closest('[data-del-st], input[type=checkbox], a')) return;
    stSel = r.dataset.sth; stRenderHist(true); stShow();
    document.getElementById('stDetail')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  });
  const chkAll = document.getElementById('stChkAll');
  if (chkAll) chkAll.onchange = () => {
    stData.history.forEach(x => { if (!(busy && x.id === rid)) { if (chkAll.checked) stChecked.add(x.id); else stChecked.delete(x.id); } });
    stRenderHist(true);
  };
  el.querySelectorAll('[data-st-chk]').forEach(cb => cb.onchange = (ev) => {
    ev.stopPropagation();
    if (cb.checked) stChecked.add(cb.dataset.stChk); else stChecked.delete(cb.dataset.stChk);
    stRenderHist(true);
  });
  const delSel = document.getElementById('stDelSel');
  if (delSel) delSel.onclick = async () => {
    const ids = [...stChecked];
    if (!ids.length) return;
    if (!await confirmBox(`Delete ${ids.length} stability test${ids.length === 1 ? '' : 's'}?`, 'Removes the selected results permanently (save backups are kept).', 'Delete', true)) return;
    stDeleteIds(ids);
  };
  const delStop = document.getElementById('stDelStopped');
  if (delStop) delStop.onclick = async () => {
    const ids = stData.history.filter(x => ['stopped', 'interrupted', 'error'].includes(x.result) && !(busy && x.id === rid)).map(x => x.id);
    if (!ids.length) return;
    if (!await confirmBox(`Clear ${ids.length} stopped / failed setup test${ids.length === 1 ? '' : 's'}?`, 'Deletes every stability test marked Stopped, Interrupted, or Error (passed and failed tests are kept).', 'Clear', true)) return;
    stDeleteIds(ids);
  };
  el.querySelectorAll('[data-del-st]').forEach(b => b.onclick = async (ev) => {
    ev.stopPropagation();
    if (!await confirmBox('Delete this stability test?', 'Removes its results permanently (save backups are kept).', 'Delete', true)) return;
    stDeleteIds([b.dataset.delSt]);
  });
  if (!stSel && stData.history.length) { stSel = stData.history[0].id; stRenderHist(true); stShow(); }
}

function stLayoutHTML() {
  const local = !swLastData || swLastData.local;
  const formCard = `<div class="card" id="stForm"><p class="muted">Loading…</p></div>`;
  const resultsCards = `
    <div class="sec card"><div class="sec-h"><h2>Stability results</h2><span class="muted">Pick a test below</span></div><div id="stDetail"><p class="muted">No test picked.</p></div></div>
    <div class="sec card st-hist-card"><div class="sec-h"><h2>All stability tests</h2></div><div id="stHist"></div></div>`;
  if (!local) {
    return resultsCards + `<details class="st-setup-fold card"><summary>New stability test (PC only)</summary><div style="margin-top:12px">${formCard}</div></details>`;
  }
  return formCard + resultsCards;
}

async function stLoad(forceForm = false) {
  try { stData = await api('/api/stability'); } catch (e) { const f = document.getElementById('stForm'); if (f) f.innerHTML = `<p class="muted">${esc(e.message)}</p>`; return; }
  if (G.page !== 'sweep' || (swMode !== 'stab' && swMode !== 'setup')) return;
  const sb = document.getElementById('swSetupBadge');
  if (sb && stData) {
    const need = ((stData.cals || []).length ? 0 : 1) + (stData.games || []).filter(g => !g.ready).length;
    sb.innerHTML = need ? `<span class="st-setup-dot">${need}</span>` : '';
  }
  const f = document.getElementById('stForm');
  const editing = f && document.activeElement && f.contains(document.activeElement);
  if (f && (forceForm || !editing)) stBindForm();
  const gEl = document.getElementById('stGames');
  if (gEl) {
    gEl.innerHTML = stGamesHTML(stData, !!(swLastData && swLastData.running));
    gEl.querySelectorAll('[data-teach]').forEach(b => b.onclick = () => stTeach(b.dataset.teach));
    gEl.querySelectorAll('[data-dry]').forEach(b => b.onclick = () => stDry(b.dataset.dry));
    gEl.querySelectorAll('[data-st-edit]').forEach(b => b.onclick = () => stEditDialog(b.dataset.stEdit));
    const add = document.getElementById('stAdd'); if (add) add.onclick = () => stEditDialog(null, true);
    const cal = document.getElementById('stCal'); if (cal) cal.onclick = () => swCalDialog(swLastData, 'Steel Nomad');
    const addCal = document.getElementById('stAddCal'); if (addCal) addCal.onclick = () => swCalDialog(swLastData, '');
    gEl.querySelectorAll('[data-recal]').forEach(b => b.onclick = () => swCalDialog(swLastData, b.dataset.recal));
    gEl.querySelectorAll('[data-del-cal]').forEach(b => b.onclick = async () => {
      if (!await confirmBox(`Delete “3DMark ${b.dataset.delCal}”?`, 'You can train it again anytime later.', 'Delete', true)) return;
      try {
        await post('/api/sweep/cal/delete', { name: b.dataset.delCal });
        if (swCalName === b.dataset.delCal) swCalName = null;
        toast('Benchmark removed');
        swRefresh();
        stLoad(true);
      } catch (e) { toast(e.message, 5000); }
    });
  }
  if (document.getElementById('stPush')) stBindPush();
  if (document.getElementById('stHist')) {
    stRenderHist(true);
    if (stSel) stShow();
  }
  stDisable();
}

async function stLoadHist() {
  try { const d = await api('/api/stability'); if (stData) { stData.history = d.history; stRenderHist(); } } catch (e) { /* next tick */ }
}

// called by swRefresh every 2.5 s while the Stability mode is showing
function stTick(d) {
  const busy = !!d.running, st = d.status || {};
  stDisable();
  if (stLastBusy && !busy) stLoad(false);                   // a test, teaching or dry run just finished
  else if (busy && st.kind === 'stability' && st.id) {
    if (stData && !stData.history.some(x => x.id === st.id) && stTick._for !== st.id && Date.now() / 1000 - (st.started || 0) > 8) {
      stTick._for = st.id; stSel = st.id; stLoad(false);
    } else if (stSel === st.id && JSON.stringify(st.tally || []) !== stTick._t) { stTick._t = JSON.stringify(st.tally || []); stShow(); stLoadHist(); }
  }
  stLastBusy = busy;
}
