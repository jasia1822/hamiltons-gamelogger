// GameLogger on/off panel.
try { const _t = localStorage.getItem('gl-theme'); if (_t) document.documentElement.dataset.theme = _t; } catch (e) { }
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = (v, d = 0) => v == null || !isFinite(v) ? '–' : Number(v).toLocaleString('en-GB', { minimumFractionDigits: d, maximumFractionDigits: d });
const fmtWhen = (ts) => new Date(ts * 1000).toLocaleString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
function fmtClock(s) { s = Math.max(0, Math.floor(s || 0)); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60; return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(x).padStart(2, '0'); }
const GRADE_C = { Excellent: 'var(--good)', Good: 'var(--good)', Fair: 'var(--warning)', Rough: 'var(--critical)' };
const ICON = {
  ok: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="var(--good)"/><path d="M4.6 8.2l2.2 2.2 4.6-4.6" stroke="#fff" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  warn: '<svg viewBox="0 0 16 16"><path d="M8 1.5l7 12.5H1z" fill="var(--warning)"/><path d="M8 6v3.6M8 11.6v.1" stroke="#0b0b0b" stroke-width="1.7" stroke-linecap="round"/></svg>',
  fail: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="var(--critical)"/><path d="M5.5 5.5l5 5M10.5 5.5l-5 5" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/></svg>',
};
let S = null, checkAsked = 0, pending = false, prevMode = null, fixing = '';
// what the check area says while a Fix it button's fix runs (the check then runs again by itself)
const FIX_MSG = {
  hotkey: "Setting HWiNFO's logging hotkey. HWiNFO may open and close a few times.",
  hwinfo_window: "Changing HWiNFO's settings so it opens straight to its sensors.",
  hwinfo_poll: 'Setting HWiNFO to record every 2 seconds.',
};

// html.rest while this window is hidden or not focused (you clicked into a game): every looping animation freezes
// (panel.css) and the panel asks for its state far less often
function syncRest() { document.documentElement.classList.toggle('rest', document.hidden || !document.hasFocus()); }
syncRest();

// the precision bezel round the power button: 60 ticks, drawn once
(function bezel() {
  const g = $('ticks'); if (!g) return;
  let s = '';
  for (let i = 0; i < 60; i++) {
    const a = i / 60 * Math.PI * 2, mj = i % 5 === 0, r0 = mj ? 90 : 92, r1 = 96;
    const p = r => [(100 + Math.sin(a) * r).toFixed(2), (100 - Math.cos(a) * r).toFixed(2)];
    const [x0, y0] = p(r0), [x1, y1] = p(r1);
    s += `<line x1="${x0}" y1="${y0}" x2="${x1}" y2="${y1}"${mj ? ' class="mj"' : ''}/>`;
  }
  g.innerHTML = s;
})();

function pulseBtn(cls) {
  const b = $('pbtn'); if (!b) return;
  b.classList.remove('ripple-on', 'ripple-off'); void b.offsetWidth; b.classList.add(cls);
}
function igniteShift() {
  const sh = $('shift'); if (!sh) return;
  sh.classList.remove('ignited'); void sh.offsetWidth; sh.classList.add('ignited');
  setTimeout(() => sh.classList.remove('ignited'), 950);
}

async function get(p) { const r = await fetch(p, { cache: 'no-store' }); if (!r.ok) throw new Error(r.statusText || 'Request failed'); return r.json(); }
async function post(p, b) {
  const r = await fetch(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {}) });
  const j = await r.json().catch(() => ({})); if (!r.ok || j.error) throw new Error(j.error || r.statusText); return j;
}
function showErr(msg) { $('err').classList.toggle('hide', !msg); $('errTxt').textContent = msg || ''; }

const info = (t) => t ? `<span class="info" data-tip="${esc(t)}" tabindex="0" role="button" aria-label="${esc(t)}">i</span>` : '';
(function initPanelTips() {
  let pop = null, anchor = null, pinned = false, showT = null, hideT = null;
  const ensure = () => {
    if (pop) return pop;
    pop = document.createElement('div');
    pop.className = 'info-pop';
    pop.setAttribute('role', 'tooltip');
    pop.addEventListener('pointerenter', () => { clearTimeout(hideT); });
    pop.addEventListener('pointerleave', (e) => { if (!pinned && (!anchor || !anchor.contains(e.relatedTarget))) schedHide(); });
    document.body.append(pop);
    return pop;
  };
  const place = (el) => {
    const p = ensure(), r = el.getBoundingClientRect(), pad = 10, gap = 8;
    p.style.left = '0px'; p.style.top = '0px';
    const pw = p.offsetWidth, ph = p.offsetHeight;
    const above = r.top - ph - gap >= pad || (window.innerHeight - r.bottom < ph + gap && r.top > window.innerHeight - r.bottom);
    const top = above ? Math.max(pad, r.top - ph - gap) : Math.min(window.innerHeight - ph - pad, r.bottom + gap);
    const cx = r.left + r.width / 2;
    const left = Math.max(pad, Math.min(window.innerWidth - pw - pad, cx - pw / 2));
    const ax = Math.max(14, Math.min(pw - 14, cx - left));
    p.dataset.pos = above ? 'top' : 'bottom';
    p.style.left = Math.round(left) + 'px'; p.style.top = Math.round(top) + 'px';
    p.style.setProperty('--ax', Math.round(ax) + 'px');
  };
  const open = (el, pin = false) => {
    const txt = el && el.dataset && el.dataset.tip;
    if (!txt) return;
    clearTimeout(showT); clearTimeout(hideT);
    if (anchor && anchor !== el) anchor.classList.remove('open');
    anchor = el; pinned = pin;
    const p = ensure(); p.textContent = txt; el.classList.add('open'); place(el); p.classList.add('on');
  };
  const close = () => {
    clearTimeout(showT); clearTimeout(hideT);
    if (anchor) anchor.classList.remove('open');
    anchor = null; pinned = false;
    if (pop) pop.classList.remove('on');
  };
  const schedHide = () => { clearTimeout(hideT); hideT = setTimeout(() => { if (!pinned) close(); }, 140); };
  document.addEventListener('mouseover', (e) => {
    const el = e.target.closest && e.target.closest('.info[data-tip]');
    if (!el || el === anchor) return;
    clearTimeout(hideT); clearTimeout(showT);
    showT = setTimeout(() => { if (el.isConnected) open(el, false); }, anchor ? 0 : 75);
  });
  document.addEventListener('mouseout', (e) => {
    const el = e.target.closest && e.target.closest('.info[data-tip]');
    if (!el) return;
    if (e.relatedTarget && (el.contains(e.relatedTarget) || (pop && pop.contains(e.relatedTarget)))) return;
    clearTimeout(showT); if (!pinned && el === anchor) schedHide();
  });
  document.addEventListener('focusin', (e) => { const el = e.target.closest && e.target.closest('.info[data-tip]'); if (el) open(el, false); });
  document.addEventListener('focusout', (e) => { const el = e.target.closest && e.target.closest('.info[data-tip]'); if (el && el === anchor && !pinned) close(); });
  document.addEventListener('click', (e) => {
    const el = e.target.closest && e.target.closest('.info[data-tip]');
    if (el) { e.preventDefault(); e.stopPropagation(); if (anchor === el && pinned) close(); else open(el, true); return; }
    if (pop && pop.contains(e.target)) return;
    if (anchor) close();
  }, true);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && anchor) { close(); return; }
    const el = e.target.closest && e.target.closest('.info[data-tip]');
    if (el && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); e.stopPropagation(); if (anchor === el && pinned) close(); else open(el, true); }
  });
  window.addEventListener('scroll', () => { if (anchor) close(); }, true);
  window.addEventListener('resize', () => { if (anchor) close(); });
})();

function row(dot, name, value, hint, tip = '') {
  return `<div class="r"><span class="dot ${dot}"></span><span>${esc(name)}${tip ? ' ' + info(tip) : ''}</span><span class="v">${esc(value)}</span>${hint ? `<span class="hint">${esc(hint)}</span>` : ''}</div>`;
}

function render(s) {
  const wasMode = prevMode;
  S = s;
  const L = s.logger || {}, mode = s.mode;
  prevMode = mode;
  const rec = mode === 'on' && L.state === 'recording';
  document.body.className = 'panel ' + ({ on: rec ? 'on rec' : 'on', off: 'off', starting: 'busy', stopping: 'busy stopping' }[mode] || '');
  if (wasMode && wasMode !== 'on' && mode === 'on') { igniteShift(); pulseBtn('ripple-on'); }
  const btn = $('pbtn');
  btn.disabled = mode === 'starting' || mode === 'stopping' || pending;
  btn.setAttribute('aria-label', mode === 'on' ? 'Turn GameLogger off' : 'Turn GameLogger on');
  let title = 'Off', sub = 'Nothing is running. Your PC is exactly as it was before GameLogger.';
  if (mode === 'starting') { title = 'Turning on'; sub = s.phase || 'Starting GameLogger'; }
  else if (mode === 'stopping') { title = 'Turning off'; sub = s.phase || 'Closing everything'; }
  else if (rec) { title = 'Recording'; sub = `${L.game}${L.segment ? '. Benchmark run in progress' : ''}`; }
  else if (mode === 'on') {
    title = 'On';
    const sk = L.last_skipped, recentSkip = sk && Date.now() / 1000 - sk.ts < 900 && (!L.last_session || sk.ts > L.last_session.ts);
    sub = L.state === 'pending' ? `Spotted ${L.game}. Recording starts in a moment.`
      : (L.state === 'finishing' || L.processing) ? 'Saving your last session'
        : L.state === 'starting' ? (L.phase || 'Getting ready')
          : recentSkip ? `${sk.game}: ${sk.msg}` : 'Watching for games. Recording starts by itself.';
  }
  $('ptitle').textContent = title; $('psub').textContent = sub;
  const td = s.today || {};
  const meta = (rec ? `<span class="ppill rec"><i></i>REC <b>${fmtClock(Date.now() / 1000 - L.since)}</b></span>` : '')
    + (td.sessions ? `<span class="ppill">Today <b>${td.sessions}</b> session${td.sessions === 1 ? '' : 's'}, <b>${fmt(td.hours, td.hours < 10 ? 1 : 0)} h</b></span>` : '');
  const pm = $('pmeta');
  if (pm._html !== meta) { pm._html = meta; pm.innerHTML = meta; }

  let rows = '';
  const hwTip = 'Free hardware-monitoring app GameLogger uses in the background to read your GPU/CPU temperatures, clocks, voltages, and power.';
  const pmTip = 'Intel\'s lightweight frame-capture tool GameLogger uses to record exact FPS, 1% lows, stutters, and PC latency.';
  if (mode === 'on' || mode === 'stopping') {
    rows += row(L.admin === false ? 'warn' : 'on', 'GameLogger', L.admin === false ? 'Running without admin rights' : 'Running');
    rows += row(L.hwinfo_error ? 'warn' : 'on', 'HWiNFO', L.hwinfo_error ? 'Not logging' : 'Logging', L.hwinfo_error || '', hwTip);
    rows += row(L.presentmon_error ? 'warn' : rec ? 'rec' : 'on', 'PresentMon', L.presentmon_error ? 'Problem' : rec ? 'Recording frames' : 'Ready', L.presentmon_error || '', pmTip);
    if (L.hotkey_error) rows += row('warn', 'Benchmark hotkey', 'Unavailable', L.hotkey_error);
    rows += row(s.setup_ok ? 'on' : '', 'Starts with Windows', s.setup_ok ? 'Yes' : 'No');
  } else {
    rows += row('', 'GameLogger', mode === 'starting' ? 'Starting' : 'Closed');
    rows += row(s.processes.hwinfo ? 'warn' : '', 'HWiNFO', s.processes.hwinfo ? 'Open (not by GameLogger)' : 'Closed', '', hwTip);
    rows += row(s.processes.presentmon ? 'warn' : '', 'PresentMon', s.processes.presentmon ? 'Running' : 'Closed', '', pmTip);
    rows += row(s.setup_ok ? 'on' : '', 'Starts with Windows', s.setup_ok ? 'Yes' : 'No');
  }
  const rowsEl = $('rows');
  if (rowsEl._lastHtml !== rows) {
    rowsEl._lastHtml = rows;
    rowsEl.innerHTML = rows;
  }
  if (!s.setup_ok) showErr('GameLogger isn\'t fully installed yet. Run Hamiltons GameLogger Setup again.');
  else showErr(s.error);

  const pb = $('profBlock');
  if (pb) pb.classList.toggle('hide', s.show_profile_picker === false);
  const sel = $('prof');
  if (sel && document.activeElement !== sel) {
    sel.innerHTML = s.profiles.map(p => `<option ${p === s.active_profile ? 'selected' : ''}>${esc(p)}</option>`).join('');
  }
  const last = $('last');
  if (s.last) {
    const m = s.last.m, a = s.last.art || {};
    last.classList.remove('hide');
    const lastHtml = `${a.header ? `<img src="${esc(a.header)}" alt="" onerror="this.style.visibility='hidden'">` : '<span class="ph" style="background:var(--panel-3)"></span>'}
      <div><div class="muted small">Last session, ${fmtWhen(s.last.start_ts)}</div><div class="g">${esc(s.last.game_name)}</div>
      <div class="n"><span><b>${fmt(m.avg_fps)}</b> fps</span><span><b>${fmt(m.p1_fps)}</b> 1% low</span>${m.score != null ? `<span>smoothness <b style="color:${GRADE_C[m.grade] || 'inherit'}">${fmt(m.score)}</b></span>` : ''}</div></div>`;
    if (last._lastHtml !== lastHtml) {
      last._lastHtml = lastHtml;
      last.innerHTML = lastHtml;
    }
    last.onclick = (e) => { e.preventDefault(); post('/panel/api/open', { what: 'session', id: s.last.id }).catch(err => showErr(err.message)); };
  } else last.classList.add('hide');
  $('openLive').classList.toggle('hide', !rec);
  $('check').disabled = mode !== 'off';
  $('check').title = mode === 'off' ? 'Checks HWiNFO, the hotkey, PresentMon and your game libraries' : 'Turn GameLogger off first';
  $('ver').textContent = 'v' + s.version;
  const doc = $('doc');
  let docHtml = '';
  if (s.doctor && checkAsked && s.doctor.ts * 1000 >= checkAsked - 2000) {
    fixing = '';
    docHtml = `<b>Setup check</b>` + s.doctor.items.map(i => `<div class="it">${ICON[i.status] || ICON.warn}<span>${esc(i.msg)}</span>${i.detail ? `<span class="d">${esc(i.detail)}</span>` : ''}${i.fix && i.fix_label ? `<span class="fx"><button class="btn" data-fix="${esc(i.fix)}">${esc(i.fix_label)}</button></span>` : ''}</div>`).join('');
  } else if (checkAsked) {
    docHtml = `<b>Setup check</b><span class="ink2">${fixing ? esc(fixing) + ' Then the check runs again, which takes up to two minutes.' : 'Running the check. This takes up to a minute.'}</span>`;
  }
  doc.classList.toggle('hide', !docHtml);
  if (docHtml && doc._lastHtml !== docHtml) {
    doc._lastHtml = docHtml;
    doc.innerHTML = docHtml;
  }
}

// Every second while you're using this window, every 5 s while it's visible but you're in a game, every 30 s while
// hidden. Each poll is also the heartbeat that keeps the panel running (it closes after 150 s of silence).
let pollT = 0;
const cadence = () => document.hidden ? 30000 : document.hasFocus() || pending ? 1000 : 5000;
async function poll() {
  clearTimeout(pollT);
  try { render(await get('/panel/api/state')); }
  catch (e) { $('ptitle').textContent = 'Panel closed'; $('psub').textContent = 'Open GameLogger again from the desktop shortcut.'; }
  clearTimeout(pollT); pollT = setTimeout(poll, cadence());
}
window.addEventListener('focus', () => { syncRest(); poll(); });
window.addEventListener('blur', syncRest);
document.addEventListener('visibilitychange', () => { syncRest(); if (!document.hidden) poll(); });

$('pbtn').onclick = async () => {
  if (!S || pending) return;
  pending = true;
  const on = S.mode !== 'on';
  pulseBtn(on ? 'ripple-on' : 'ripple-off');
  document.body.className = 'panel busy' + (on ? '' : ' stopping');
  $('ptitle').textContent = on ? 'Turning on' : 'Turning off';
  $('psub').textContent = on ? 'Starting GameLogger' : (S.logger && S.logger.state === 'recording' ? 'Saving your session first' : 'Closing everything');
  try { await post('/panel/api/toggle', { on }); } catch (e) { showErr(e.message); }
  pending = false; poll();
};
$('prof').onchange = async (e) => { try { await post('/panel/api/profile', { name: e.target.value }); } catch (err) { showErr(err.message); } };
$('newProf').onclick = () => { $('npForm').classList.remove('hide'); $('npName').focus(); };
$('npX').onclick = () => $('npForm').classList.add('hide');
$('npForm').onsubmit = async (e) => {
  e.preventDefault(); const name = $('npName').value.trim(); if (!name) return;
  try { await post('/panel/api/profile/new', { name }); $('npName').value = ''; $('npForm').classList.add('hide'); poll(); } catch (err) { showErr(err.message); }
};
$('openDash').onclick = () => post('/panel/api/open', { what: 'dashboard' }).catch(e => showErr(e.message));
$('openLive').onclick = () => post('/panel/api/open', { what: 'live' }).catch(e => showErr(e.message));
$('check').onclick = async () => { checkAsked = Date.now(); try { await post('/panel/api/check'); } catch (e) { showErr(e.message); } poll(); };
$('doc').addEventListener('click', async (e) => {
  const b = e.target.closest && e.target.closest('[data-fix]');
  if (!b || b.disabled) return;
  const fix = b.dataset.fix;
  b.disabled = true;
  try {
    const r = await post('/panel/api/fix', { fix });
    if (r.rechecks) { checkAsked = Date.now(); fixing = FIX_MSG[fix] || 'Fixing it.'; }
    else if (fix === 'setup') b.textContent = 'Setup is opening. Windows asks before it starts.';
    else b.disabled = false;
  } catch (err) { showErr(err.message); b.disabled = false; }
  poll();
});
$('errX').onclick = () => { post('/panel/api/dismiss').catch(() => { }); showErr(''); };
window.addEventListener('pagehide', () => navigator.sendBeacon && navigator.sendBeacon('/panel/api/bye', new Blob(['{}'], { type: 'application/json' })));
try { if (window.outerWidth > 640 || window.outerHeight > 960) window.resizeTo(456, 830); } catch (e) { }
poll();
