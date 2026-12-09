// GameLogger dashboard - core: helpers, components, shell, router.
const $app = document.getElementById('app');
const G = { status: {}, games: [], profiles: [], compare: new Set(), page: null };
(function tagClientDevice() {
  const host = location.hostname;
  const local = host === '127.0.0.1' || host === 'localhost' || host === '::1' || host === '[::1]';
  const hasIr = !!(window.GameLoggerIR && typeof window.GameLoggerIR.hasEmitter === 'function');
  const coarse = !!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches);
  const mobileUa = /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent || '');
  document.documentElement.classList.toggle('is-local', local);
  document.documentElement.classList.toggle('is-phone', hasIr || (!local && (coarse || mobileUa)));
})();

// ---------------------------------------------------------------- data
// prefetch(): data for a page you're about to open (hovering a link starts it). Each prefetched answer is used once,
// within 5 s, by the next api() call for the same URL; anything you change (post) throws them all away.
const _pre = new Map();
async function _getJson(p, signal) {
  const r = await fetch(p, { cache: 'no-store', signal });
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.error) throw new Error(j.error || r.statusText || 'Request failed');
  return j;
}
function prefetch(p, o = {}) {
  const hit = _pre.get(p);
  if (hit && performance.now() - hit.t < 5000) return hit.p;
  if (o.hover) _pre.forEach((v, k) => { if (v.hover && k !== p && /^\/api\/session\?/.test(k)) { v.ac.abort(); _pre.delete(k); } });  // one heavy session at a time
  const ac = new AbortController();
  const e = { t: performance.now(), ac, hover: !!o.hover };
  e.p = _getJson(p, ac.signal);
  e.p.catch(() => { if (_pre.get(p) === e) _pre.delete(p); });
  _pre.set(p, e);
  return e.p;
}
async function api(p) {
  if (G.rec) G.rec.push(p);
  const hit = _pre.get(p);
  if (hit && performance.now() - hit.t < 5000) {
    _pre.delete(p);
    try { return await hit.p; } catch (e) { /* aborted or failed: ask again */ }
  }
  return _getJson(p);
}
async function post(p, b) {
  _pre.forEach(v => v.ac.abort()); _pre.clear();
  const r = await fetch(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {}) });
  const j = await r.json().catch(() => ({})); if (!r.ok || j.error) throw new Error(j.error || r.statusText); return j;
}

// ---------------------------------------------------------------- formatting
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const LOCALE = 'en-GB';
const fmt = (v, d = 0) => v == null || !isFinite(v) ? '–' : Number(v).toLocaleString(LOCALE, { minimumFractionDigits: d, maximumFractionDigits: d });
const signed = (v, d = 1, unit = '%') => {
  if (v == null || !isFinite(v)) return '–';
  if (Math.abs(v) < 0.5 * Math.pow(10, -d)) return fmt(0, d) + unit;
  return (v > 0 ? '+' : '−') + fmt(Math.abs(v), d) + unit;
};
const dt = (ts, o) => new Date(ts * 1000).toLocaleString(LOCALE, o);
const fmtWhen = (ts) => dt(ts, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const fmtDay = (ts) => dt(ts, { day: 'numeric', month: 'short' });
const fmtTime = (ts) => dt(ts, { hour: '2-digit', minute: '2-digit' });
function fmtDur(s) { if (s == null) return '–'; const m = Math.round(s / 60); return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`; }
// money, in the currency picked in Settings. Amounts are kept in hundredths (pence, cents), the way prices are entered.
const CUR = { GBP: ['£', 'p'], EUR: ['€', 'c'], USD: ['$', '¢'], CAD: ['$', '¢'], AUD: ['$', 'c'], NZD: ['$', 'c'] };
const curCode = () => String((G.status && G.status.currency) || 'GBP').toUpperCase();
const curMinor = () => (CUR[curCode()] || [])[1] || null;           // 'p', 'c', '¢', or null (shown as the code)
// a total: 45 -> '45p', 320 -> '£3.20' (a currency without a symbol here: '3.20 SEK')
function fmtMoney(p) {
  if (p == null || !isFinite(p)) return '–';
  const c = curCode(), s = CUR[c];
  if (s && Math.abs(p) < 100) return `${fmt(p, Math.abs(p) < 10 ? 1 : 0)}${s[1]}`;
  const v = fmt(p / 100, 2);
  return s ? `${s[0]}${v}` : `${v} ${c}`;
}
// a rate (an hour, a kWh): 14.7 -> '14.7p' or '14.7¢' ('0.147 SEK')
const rateParts = (p, d = 1) => curMinor() ? [fmt(p, d), curMinor()] : [fmt(p == null ? p : p / 100, d + 1), ' ' + curCode()];
const fmtRate = (p, d = 1) => p == null || !isFinite(p) ? '–' : rateParts(p, d).join('');
function fmtClock(s) { s = Math.max(0, Math.floor(s || 0)); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60; return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(x).padStart(2, '0'); }
function fmtAgo(ts) {
  const s = Date.now() / 1000 - ts; if (s < 90) return 'just now'; if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`; const d = Math.round(s / 86400); return d === 1 ? 'yesterday' : `${d} days ago`;
}
const fmtMin = (v) => `${fmt(v, v < 10 ? 1 : 0)} min`;
// the same, by the names the 2.5 edition's pages use: a small amount such as the cost an hour
const minorParts = (v, d = 1) => rateParts(v, d);
const fmtMinor = (v, d = 1) => fmtRate(v, d);
const fmtBytes = (b) => b >= 1e9 ? fmt(b / 1e9, 1) + ' GB' : b >= 1e6 ? fmt(b / 1e6, b < 1e7 ? 1 : 0) + ' MB' : fmt(b / 1e3, 0) + ' KB';

// ---------------------------------------------------------------- components
const ICON = {
  critical: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="var(--critical)"/><path d="M5.5 5.5l5 5M10.5 5.5l-5 5" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/></svg>',
  serious: '<svg viewBox="0 0 16 16"><path d="M8 1.5l7 12.5H1z" fill="var(--serious)"/><path d="M8 6v3.6M8 11.6v.1" stroke="#fff" stroke-width="1.7" stroke-linecap="round"/></svg>',
  warning: '<svg viewBox="0 0 16 16"><path d="M8 1.5l7 12.5H1z" fill="var(--warning)"/><path d="M8 6v3.6M8 11.6v.1" stroke="#0b0b0b" stroke-width="1.7" stroke-linecap="round"/></svg>',
  record: '<svg viewBox="0 0 16 16"><path d="M8 1.2l2 4.3 4.7.6-3.4 3.2.9 4.7L8 11.7 3.8 14l.9-4.7L1.3 6.1 6 5.5z" fill="var(--pb)"/></svg>',
  good: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="var(--good)"/><path d="M4.6 8.2l2.2 2.2 4.6-4.6" stroke="#fff" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  info: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="6.6" fill="none" stroke="var(--ink-3)" stroke-width="1.4"/><path d="M8 7v4.2M8 4.7v.1" stroke="var(--ink-2)" stroke-width="1.8" stroke-linecap="round"/></svg>',
};
const LEVEL = { critical: 'Critical', serious: 'Serious', warning: 'Warning', record: 'Personal best', good: 'Good', info: 'Note' };
const badge = (lvl, text) => `<span class="status">${ICON[lvl] || ICON.info}${esc(text ?? LEVEL[lvl])}</span>`;
const GRADE_C = { Excellent: 'var(--good)', Good: 'var(--good)', Fair: 'var(--warning)', Rough: 'var(--critical)' };
function led(score, grade, opts = {}) {
  const n = opts.segments || 15, lit = score == null ? 0 : Math.max(1, Math.round(score / 100 * n)), c = GRADE_C[grade] || 'var(--ink-3)';
  let s = '';
  for (let i = 0; i < n; i++) s += `<i class="${i < lit ? 'on' : ''}" style="--i:${i}"></i>`;
  return `<span class="led ${opts.size || ''} ${opts.sweep ? 'sweep' : ''}" style="--c:${c}" role="img" aria-label="Smoothness ${score == null ? 'unknown' : fmt(score) + ' out of 100'}">${s}</span>`;
}
function gaugeColor(kind, v) {
  if (v == null || !isFinite(v)) return 'var(--ink-3)';
  if (kind === 'gpu_temp') return v >= 83 ? 'var(--critical)' : v >= 72 ? 'var(--warning)' : 'var(--s1)';
  if (kind === 'gpu_mem_temp') return v >= 95 ? 'var(--critical)' : v >= 85 ? 'var(--warning)' : 'var(--s2)';
  if (kind === 'cpu_temp') return v >= 87 ? 'var(--critical)' : v >= 75 ? 'var(--warning)' : 'var(--s3)';
  if (kind === 'pin') return v > 9.2 ? 'var(--critical)' : v >= 8.5 ? 'var(--warning)' : 'var(--s1)';
  if (kind === 'cpu_load') return v >= 90 ? 'var(--warning)' : 'var(--s3)';
  return 'var(--s1)';
}
// 270-degree motorsport dial gauge (pathLength=100 -> 75 is full 270 deg arc)
function ringGauge(o = {}) {
  const max = o.max || 100, min = o.min || 0, val = o.value;
  const pct = val == null || !isFinite(val) ? 0 : Math.max(0, Math.min(1, (val - min) / Math.max(1e-6, max - min)));
  const fill = +(pct * 75).toFixed(2);
  const sz = o.size || 'sm';
  const color = o.color || 'var(--s1)';
  const dec = o.dec ?? 0;
  const valTxt = val == null || !isFinite(val) ? '–' : fmt(val, dec);
  const roll = o.roll && val != null && isFinite(val) ? `data-roll="${val}" data-dec="${dec}"` : '';
  const unit = o.unit ? `<small>${esc(o.unit)}</small>` : '';
  const tip = o.title ? ` title="${esc(o.title)}"` : '';
  return `<div class="rg rg-${sz}${o.live ? ' rg-live' : ''}" style="--rc:${color};--rg-fill:${fill}"${o.id ? ` id="${esc(o.id)}"` : ''}${tip}>
    <div class="rg-dial">
      <svg viewBox="0 0 120 120" aria-hidden="true">
        <circle class="rg-trk" cx="60" cy="60" r="48" pathLength="100"/>
        <circle class="rg-val" cx="60" cy="60" r="48" pathLength="100" style="stroke-dasharray:${fill} 100"/>
      </svg>
      <div class="rg-mid">
        <div class="rg-num tnum" ${roll}>${valTxt}${unit}</div>
        ${o.sub ? `<div class="rg-sub" style="${o.subColor ? 'color:' + o.subColor : ''}">${esc(o.sub)}</div>` : ''}
      </div>
    </div>
    ${o.label ? `<div class="rg-lbl">${esc(o.label)}${o.tip ? ' ' + info(o.tip) : ''}</div>` : ''}
    ${o.foot ? `<div class="rg-foot">${esc(o.foot)}</div>` : ''}
  </div>`;
}
function updateRing(id, val, opts = {}) {
  const el = document.getElementById(id); if (!el) return;
  const max = opts.max || 100, min = opts.min || 0;
  const pct = val == null || !isFinite(val) ? 0 : Math.max(0, Math.min(1, (val - min) / Math.max(1e-6, max - min)));
  const fill = +(pct * 75).toFixed(2);
  if (opts.color) el.style.setProperty('--rc', opts.color);
  const arc = el.querySelector('.rg-val');
  if (arc) arc.style.strokeDasharray = `${fill} 100`;
  const num = el.querySelector('.rg-num');
  if (num) num.innerHTML = (val == null || !isFinite(val) ? '–' : fmt(val, opts.dec ?? 0)) + (opts.unit ? `<small>${esc(opts.unit)}</small>` : '');
  const sub = el.querySelector('.rg-sub');
  if (sub && opts.sub !== undefined) { sub.textContent = opts.sub || ''; if (opts.subColor) sub.style.color = opts.subColor; }
  const foot = el.querySelector('.rg-foot');
  if (foot && opts.foot !== undefined) foot.textContent = opts.foot || '';
}
function scoreCell(m) { return m.score == null ? '–' : `<span style="display:inline-flex;gap:8px;align-items:center">${led(m.score, m.grade, { size: 'sm', segments: 10 })}<span class="tnum">${fmt(m.score)}</span></span>`; }
const info = (t) => t ? `<span class="info" data-tip="${esc(t)}" tabindex="0" role="button" aria-label="${esc(t)}">i</span>` : '';
const infoTip = info;
// floating popover for every .info (i) icon: works on hover, click/tap, and keyboard focus without clipping or triggering parent links/labels
(function initInfoTips() {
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
    const p = ensure();
    const r = el.getBoundingClientRect();
    const pad = 12, gap = 9;
    p.style.left = '0px'; p.style.top = '0px';
    const pw = p.offsetWidth, ph = p.offsetHeight;
    const above = r.top - ph - gap >= pad || (window.innerHeight - r.bottom < ph + gap && r.top > window.innerHeight - r.bottom);
    const top = above ? Math.max(pad, r.top - ph - gap) : Math.min(window.innerHeight - ph - pad, r.bottom + gap);
    const cx = r.left + r.width / 2;
    const left = Math.max(pad, Math.min(window.innerWidth - pw - pad, cx - pw / 2));
    const ax = Math.max(14, Math.min(pw - 14, cx - left));
    p.dataset.pos = above ? 'top' : 'bottom';
    p.style.left = Math.round(left) + 'px';
    p.style.top = Math.round(top) + 'px';
    p.style.setProperty('--ax', Math.round(ax) + 'px');
  };
  const open = (el, pin = false) => {
    const txt = el && el.dataset && el.dataset.tip;
    if (!txt) return;
    clearTimeout(showT); clearTimeout(hideT);
    if (anchor && anchor !== el) anchor.classList.remove('open');
    anchor = el;
    pinned = pin;
    const p = ensure();
    p.textContent = txt;
    el.classList.add('open');
    place(el);
    p.classList.add('on');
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
    const delay = anchor ? 0 : 75;
    showT = setTimeout(() => { if (el.isConnected) open(el, false); }, delay);
  });
  document.addEventListener('mouseout', (e) => {
    const el = e.target.closest && e.target.closest('.info[data-tip]');
    if (!el) return;
    if (e.relatedTarget && (el.contains(e.relatedTarget) || (pop && pop.contains(e.relatedTarget)))) return;
    clearTimeout(showT);
    if (!pinned && el === anchor) schedHide();
  });
  document.addEventListener('focusin', (e) => {
    const el = e.target.closest && e.target.closest('.info[data-tip]');
    if (el) open(el, false);
  });
  document.addEventListener('focusout', (e) => {
    const el = e.target.closest && e.target.closest('.info[data-tip]');
    if (el && el === anchor && !pinned) close();
  });
  document.addEventListener('click', (e) => {
    const el = e.target.closest && e.target.closest('.info[data-tip]');
    if (el) {
      e.preventDefault(); e.stopPropagation();
      if (anchor === el && pinned) close(); else open(el, true);
      return;
    }
    if (pop && pop.contains(e.target)) return;
    if (anchor) close();
  }, true);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && anchor) { close(); return; }
    const el = e.target.closest && e.target.closest('.info[data-tip]');
    if (el && (e.key === 'Enter' || e.key === ' ')) {
      e.preventDefault(); e.stopPropagation();
      if (anchor === el && pinned) close(); else open(el, true);
    }
  });
  window.addEventListener('scroll', () => { if (anchor) close(); }, true);
  window.addEventListener('resize', () => { if (anchor) close(); });
  window.addEventListener('hashchange', close);
})();
function hueOf(s) { let h = 0; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) % 360; return h; }
const phBg = (key) => { const h = hueOf(key); return `linear-gradient(135deg, hsl(${h} 42% 34%), hsl(${(h + 50) % 360} 48% 16%))`; };
const initials = (name) => String(name || '?').split(/[\s:]+/).filter(w => /[A-Za-z0-9]/.test(w)).slice(0, 2).map(w => w[0]).join('').toUpperCase();
function cover(art, key, name, cls = 'cover') {
  if (art && art.header) return `<div class="${cls}" style="background-image:url('${esc(art.header)}')"></div>`;
  return `<div class="${cls}" style="background:${phBg(key)}"><div class="ph">${esc(initials(name))}</div></div>`;
}
// the nav's own icon, big and muted, for empty states
const emptyIco = (nav) => { const svg = document.querySelector(`.nav a[data-nav="${nav}"] svg`); return svg ? `<span class="eico" aria-hidden="true">${svg.outerHTML}</span>` : ''; };
function thumb(art, key, name) {
  return art && art.header ? `<img src="${esc(art.header)}" alt="" loading="lazy">` : `<span class="ph" style="background:${phBg(key)}"></span>`;
}
// a hotkey as keys on a keyboard: "CTRL+ALT+SHIFT+R" -> [Ctrl] + [Alt] + [Shift] + [R]; blank -> "Off"
const KEY_NAME = { CTRL: 'Ctrl', CONTROL: 'Ctrl', ALT: 'Alt', SHIFT: 'Shift', WIN: 'Win', SCROLLLOCK: 'Scroll Lock', NUMLOCK: 'Num Lock',
  PAUSE: 'Pause', PAUSEBREAK: 'Pause', BREAK: 'Pause', PRINTSCREEN: 'Print Screen', PRTSC: 'Print Screen', SNAPSHOT: 'Print Screen',
  PAGEUP: 'Page Up', PAGEDOWN: 'Page Down', INSERT: 'Insert', INS: 'Insert', DELETE: 'Delete', DEL: 'Delete', HOME: 'Home', END: 'End', ESC: 'Esc' };
const keyLabel = (k) => { const u = String(k).trim().toUpperCase(); return KEY_NAME[u] || (/^NUMPAD\d$/.test(u) ? 'Num ' + u.slice(6) : u); };
function keycaps(combo, cls = '') {
  const parts = String(combo || '').split('+').map(s => s.trim()).filter(Boolean);
  if (!parts.length) return `<span class="kcs off ${cls}">Off</span>`;
  return `<span class="kcs ${cls}">${parts.map(p => `<kbd class="kc">${esc(keyLabel(p))}</kbd>`).join('<i>+</i>')}</span>`;
}
// The wide hero art for a banner, or the header art when that hero turned out to be a near-black backdrop meant for a
// logo (fx.js measures each hero once, in the background, and swaps a dark one out wherever it's showing)
function heroArt(art) {
  if (!art) return '';
  const h = art.hero, hd = art.header;
  if (!h || !hd || !window.FX || !FX.heroDark) return h || hd || '';
  const dark = FX.heroDark(h);
  if (dark) return hd;
  if (dark == null) FX.checkHero(h, hd);
  return h;
}
// timing-screen colouring: purple = personal best, green = better than usual, amber = worse
function judge(v, base, best, higherBetter = true, tol = 3) {
  if (v == null || base == null) return '';
  if (best != null && (higherBetter ? v >= best - 1e-9 : v <= best + 1e-9)) return 'pb';
  const d = (v / base - 1) * 100 * (higherBetter ? 1 : -1);
  return d >= tol ? 'better' : d <= -tol ? 'worse' : '';
}
function deltaText(v, base, higherBetter = true, label = 'your usual') {
  if (v == null || base == null || !base) return '';
  const d = (v / base - 1) * 100; if (Math.abs(d) < 1) return `<span class="delta">level with ${label}</span>`;
  const good = higherBetter ? d > 0 : d < 0;
  return `<span class="delta ${good ? 'better' : 'worse'}">${d > 0 ? '▲' : '▼'} ${fmt(Math.abs(d), 0)}% vs ${label}</span>`;
}
const tile = (label, value, unit = '', extra = '', tip = '') =>
  `<div class="tile"><div class="l">${esc(label)}${tip ? info(tip) : ''}</div><div class="v">${value}${unit ? `<small>${esc(unit)}</small>` : ''}</div>${extra ? `<div class="d">${extra}</div>` : ''}</div>`;
// a tile whose number rolls in like an odometer when it first comes into view
const tileR = (label, num, dec = 0, unit = '', extra = '', tip = '') =>
  `<div class="tile"><div class="l">${esc(label)}${tip ? info(tip) : ''}</div><div class="v" ${num != null && isFinite(num) ? `data-roll="${num}" data-dec="${dec}"` : ''}>${fmt(num, dec)}${unit ? `<small>${esc(unit)}</small>` : ''}</div>${extra ? `<div class="d">${extra}</div>` : ''}</div>`;
const LIMITER = { gpu: 'GPU-bound', cpu: 'CPU-limited', mixed: 'Mixed', fps_cap: 'Capped', unknown: '–' };
const limiterText = (m) => m.limiter === 'fps_cap' && m.cap_fps ? `Capped at ${m.cap_fps}` : (LIMITER[m.limiter] || '–');
const CRASH = { game_crash: 'Game crash', game_hang: 'Hang', gpu_driver_reset: 'Driver reset', system_crash: 'PC crash', crash_reporter: 'Crash', mod_crash: 'Mod crash' };
function flags(m) {
  if (m.crash && CRASH[m.crash]) return badge(m.crash === 'mod_crash' ? 'serious' : 'critical', CRASH[m.crash]);
  if (m.whea) return badge('serious', `${m.whea} WHEA`);
  if (m.records) return badge('record', 'Best');
  if (m.warmup) return `<span title="First session after a driver or game update: not in averages">${badge('info', 'Warm-up')}</span>`;
  if (m.warns) return badge('warning', `${m.warns}`);
  if (m.short) return `<span title="Under 3 minutes of gameplay: still counts for crashes and play time, not for typical or best numbers">${badge('info', 'Short')}</span>`;
  return '';
}
function profileChip(p, source) {
  const tip = source === 'auto' ? 'Tagged automatically from the measured clocks and voltages'
    : source === 'afterburner' ? 'Read from MSI Afterburner while you played' : 'Overclock profile';
  return `<span class="chip ${source === 'auto' ? 'auto' : ''}" title="${tip}">${esc(p)}${source === 'auto' ? ' (auto)' : ''}</span>`;
}
// the same chip as a way into the Overclock lab, with that profile's card picked out (not inside clickable rows)
const profileLink = (p, source) => !p ? '' : `<a class="chip-a" href="#/lab/profiles/${encodeURIComponent(p)}" aria-label="${esc(p)}: open it in the Overclock lab">${profileChip(p, source)}</a>`;
const TIPS = {
  // Performance & frame pacing
  avg: 'Your average frames per second (FPS) while actually playing. Loading screens and pauses over a second are left out.',
  p1: 'The frame rate of your slowest 1% of frames. This matches how smooth a game actually feels much better than the average FPS.',
  p01: 'The frame rate of your slowest 0.1% of frames — the very worst stutters or momentary dips in the session.',
  score: 'Smoothness score out of 100: starts at 100 and loses points for uneven frame pacing, hitches, visible freezes, and 1% lows far below your average. 90+ is Excellent, 75+ Good, 60+ Fair.',
  hitch: 'Sudden stutters per minute: frames that took at least twice as long as the frames around them (and 4 ms or more longer). Shader compilation and loading new areas often show up here.',
  frametime: 'How many milliseconds each frame took to draw (lower is faster). A flat, steady line feels smooth; tall spikes are visible stutters. 60 fps = 16.7 ms, 120 fps = 8.3 ms.',
  fthist: 'Shows how many of your frames fell into each speed bracket (in milliseconds). Tall bars on the left mean fast, smooth frames; bars far to the right mean slowdowns or stutters.',
  pctcurve: 'Sorts all your frames from fastest (left) to slowest (right). A lower, flatter line is smoother — a sharp climb at the right end (99% / 99.9%) shows stutters.',
  limiter: 'What held your frame rate back most of the time: your GPU (working 90%+ of each frame), your CPU (GPU waiting on the processor), or a frame-rate cap you set.',
  cap: 'Percentage of your gameplay time spent locked at your frame-rate cap (within 1.5%). With Frame Generation turned on, this measures the final output frame rate you saw.',
  powercap: 'When a game is capped to a set FPS, a better overclock or undervolt doesn\'t raise FPS — instead it holds that same FPS using less electricity and heat. Fewer watts wins.',
  gpubusy: 'How much of each frame\'s time your graphics card was actively working. Anything left over is spare headroom before FPS starts dropping.',
  gpupower: 'Average electrical power drawn by the graphics card in watts (W). Lower watts at the same frame rate means less heat and quieter fans.',
  fpsperw: 'Frames per second delivered for every 100 watts of GPU power — a measure of efficiency. Higher is better.',
  jperframe: 'Joules of energy the graphics card used to draw each single frame. Lower means more efficient.',
  latency: 'Average system / PC latency (the same number NVIDIA\'s overlay shows as Average PC Latency): time from the game reading your input to that frame reaching the screen. Only recorded when the game sends Reflex latency markers — frame-timing estimates are not mixed in (mouse/controller and monitor delay aren\'t included).',
  input: 'Input to photon: time from a mouse click or key press until the next frame appears on screen. Only works with mouse and keyboard (not controllers) and shows a best-case figure.',
  composited: 'Frames that went through Windows\' desktop compositor instead of going straight to your monitor. Can add a touch of input lag — usually caused by overlays or not using fullscreen.',
  causes: 'For every stutter moment, checks whether the CPU (game logic) or GPU took the extra time, or if the CPU was waiting on Windows/drivers — plus whether heavy disk reads or a VRAM jump happened at the same instant.',
  dpc: 'Drivers (network, audio, USB, storage, graphics) briefly interrupt the CPU to do background work. If a core gets tied up for 30 ms or more, the game can stutter. GameLogger spots when this happens; the free tool LatencyMon can name which driver caused it.',
  hdr: 'Real brightness (in nits) sampled directly from what Windows sends to your HDR display, every 5 seconds while you play — without injecting into the game. For live scopes while you play, open HDRScopes under Tools.',
  rhythm: 'Checks whether your stutters happened on a regular beat matching HWiNFO\'s sensor reading interval. If they\'re linked, slowing HWiNFO polling down to 2000 ms (or turning off drive/RAM sensors) usually fixes it.',
  setup: 'Your game\'s resolution, upscaler (like DLSS), Frame Generation, HDR, and monitor — read from the game\'s settings where possible. Sessions on the same setup are compared against each other first.',
  settingscost: 'Whenever you change a graphics setting in-game, GameLogger compares your sessions just before and just after (matching overclock profile, Frame Generation, and FPS cap) so you can see the real FPS or power impact without noise.',
  benchrun: 'A short stretch you mark in-game (default hotkey Ctrl+Alt+Shift+B) to record a clean, repeatable route or built-in benchmark — ideal for fair before-and-after comparisons.',
  flags: 'Quick warning icons: Best = new personal record; Warm-up = first run after a driver/game update (rebuilding shaders, excluded from averages); Short = under 3 minutes; WHEA = hardware error; Crash = game or driver crashed.',
  gameplayonly: 'Automatically ignores menus, loading screens, alt-tabbed time, and 30/60 fps locked cutscenes so they don\'t skew your FPS averages. They still appear shaded grey on the graphs.',
  cmpalign: 'Elapsed lines sessions up second-by-second from the start (best for identical benchmark runs). Progress stretches them 0–100% so sessions of different lengths can still be compared.',

  // Overclocking, undervolting & GPU internals
  profile: 'A label for a specific GPU tuning setup (such as MSI Afterburner Profile 1–5, Stock, or an undervolt). Tagging sessions lets you compare performance, power use, and stability across profiles.',
  proven: 'A profile earns "Proven stable" after 10 hours of real gaming with zero crashes or graphics driver resets. "Testing" means it hasn\'t hit 10 hours yet; "Unstable" means it crashed recently.',
  vfcurve: 'Your GPU\'s Voltage/Frequency (V/F) curve: each voltage level (in volts or millivolts) maps to a target clock speed (in MHz). Raising MHz at the same voltage is overclocking; capping voltage lower while keeping high MHz is undervolting (cooler, quieter, less power).',
  vfres: 'Shows which voltage points your GPU actually spent time on while gaming. A flat undervolt shows one tall bar at the cap voltage; a power-limited card spreads down across lower voltages.',
  crashvf: 'The exact GPU voltage and clock speed right before a crash or driver reset. If crashes keep happening around the same voltage, lower the clock speed (or add a little voltage) at that point on your curve.',
  offset: 'How much to shift the clock speed up (+) or down (−) in MHz compared to your starting profile. 0 means leave it as it currently is.',
  frommv: 'Optional: only shift the V/F curve from this voltage upward (leaving lower voltages untouched). Set to 0 to shift the entire curve.',
  vramoc: 'Video memory (VRAM) clock offset in MHz. Faster VRAM boosts bandwidth, but pushing it too high can trigger silent error-correction (ECC) that actually slows FPS down before it crashes.',
  xbar: 'Crossbar (XBAR) clock offset in mVolt+: the internal highway moving data inside the GPU chip. Advanced setting — only available if you use mVolt+, and small gains come with stability risks.',
  sysclk: 'SYS clock offset in mVolt+: an internal GPU system clock. Advanced setting for enthusiasts using mVolt+; most people leave this off.',
  powerlimit: 'Maximum power the GPU is allowed to draw, as a percentage of stock (e.g. 100% = stock, 104% = slightly more headroom). Higher limits let the card hold higher clocks under heavy load, at the cost of more heat and power.',
  scratchslot: 'A temporary MSI Afterburner profile slot (1–5) that Clock Sweep and Stability Test use for test changes, so your main everyday profile stays untouched and is always restored afterwards.',
  limiters: 'What stopped the GPU from boosting even higher: Power limit (hit its watt cap), Voltage limit (reached the top of its V/F curve), or Temperature limit (too hot).',
  clocks: 'GPU core clock speed in MHz — how fast the graphics chip is running. Higher MHz generally means more FPS if power and temperatures allow.',
  effclock: 'Effective clock averages the clock speed across tiny idle gaps too, so it naturally reads 30–60 MHz lower than the regular clock MSI Afterburner shows.',
  gpuvolt: 'Core voltage feeding the GPU chip (in volts, V). Higher voltage lets the GPU reach higher speeds, but increases heat and power draw rapidly.',
  gputemp: 'Main graphics chip temperature (°C). Under ~75 °C is cool and healthy; above ~83 °C the card starts slowing itself down to stay safe.',
  hotspot: 'The single warmest temperature spot anywhere inside the GPU chip (usually 10–15 °C hotter than the main GPU temp). Staying under ~90 °C is healthy.',
  vramtemp: 'Temperature of the graphics card\'s video memory chips (memory junction). Modern GDDR6X/GDDR7 runs warmer than the core, and throttles around 105 °C.',
  cputemp: 'Processor temperature (°C). Modern CPUs safely run up to 85–95 °C under heavy load, though cooler is quieter.',
  gpuload: 'Percentage of time the GPU is busy. Near 95–100% means your graphics card is giving everything it has (normal when uncapped).',
  cpuload: 'How busy your processor is overall. Games often max out just 1 or 2 threads even when total CPU usage looks low.',
  cpuboost: 'Highest clock speed your fastest CPU core reached (in MHz). Shows whether your processor is boosting properly under gaming loads.',
  topthread: 'Usage of the single busiest CPU thread. Because many games rely on one main thread, this hitting 95–100% can limit your FPS even if total CPU usage is only 30%.',
  cpubusy: 'Compares how many milliseconds per frame the CPU spent preparing work versus how long the GPU spent drawing it. Whichever is higher is usually the bottleneck.',
  cputhrottle: 'Whether the CPU had to slow itself down because it got too hot. Ideally this should always be None.',
  stretch: 'Clock stretching happens when the GPU reports a high clock speed, but its actual effective speed lags behind — a sign of instability or power/voltage starvation.',
  ecc: 'Modern GPUs silently fix video memory errors (ECC) instead of crashing right away — which causes a sudden drop in FPS or clock stretching. Stopping on a >5% slowdown catches unstable VRAM overclocks early.',
  whea: 'Windows Hardware Error Architecture (WHEA): errors logged by Windows when hardware (CPU, RAM, or PCIe/GPU) makes a calculation or communication mistake. A clear early warning that an overclock, undervolt, or RAM tune is unstable.',
  driverreset: 'When the graphics driver crashes and recovers (often a brief black screen or game crash to desktop). Frequent resets usually mean a GPU overclock or undervolt is pushed too far.',
  rebar: 'Resizable BAR lets the CPU access all of the GPU\'s video memory at once instead of in small chunks. Usually best left On for modern games.',
  pcie: 'The motherboard slot connection speed for your GPU (e.g. Gen 5 x16 or Gen 4 x16). Drops at idle to save power, so only the "while playing" speed matters.',
  vbios: 'The firmware built into your graphics card that controls its default clocks, fan curve, and power limits.',
  presentmode: 'How the game sends finished frames to your monitor. "Hardware: Independent Flip" is best (lowest lag); "Composed: Flip" means Windows stepped in, which can add slight input lag.',

  // Power & 12V-2x6 safety
  pcpower: 'GPU, CPU, and RAM power are measured directly from HWiNFO; fans, motherboard, drives, pump, and power-supply losses are estimated to give a whole-PC wall-socket figure (usually within 5–10% of a plug-in meter). Set your electricity price in Settings.',
  conn12v: 'Monitors the 6 individual 12V power pins on modern high-wattage GPU power cables (requires a sensor device like Thermal Grizzly WireView or a supported GPU). Each pin is rated up to 9.2 A — uneven pins can warn of a loose or worn plug before it overheats.',
  pinmax: 'Highest electrical current (in amps) on any single pin of the GPU\'s 12V power cable. The connector is rated for 9.2 A per pin; going well over that generates excess heat.',
  pinspread: 'Difference in amps between the pin carrying the most current and the pin carrying the least. A small gap means the plug is seated evenly.',
  pinbalance: 'How far the busiest power pin sits above or below the average of all 6 pins (in %). A pin carrying much less than the rest may have poor contact, forcing extra current onto the others.',
  wireview: 'Temperature measured on the GPU power connector (e.g. via a WireView adapter). Keeps an eye on the plug so you get an early alarm if it ever runs hot.',
  v16: 'Voltage arriving at the GPU\'s 16-pin power input (normally right around 12.0 V). Big drops below ~11.6 V under load can indicate a loose cable or strained power supply.',
  ageing: 'Tracks slow long-term drift across weeks and months — such as temperatures creeping up at the same wattage or fans needing higher RPM — to warn when dust cleaning or fresh thermal paste is due.',

  // Clock Sweep & Stability Tester
  sweep: 'Automatically runs 3DMark repeatedly while stepping one GPU setting up each round, then charts the results so you can see where your overclock stops gaining real performance.',
  sweepnoise: 'Benchmark scores wobble slightly between identical runs (noise). A gain is only real when it rises clearly above that ± noise band.',
  sweepcool: 'Pauses between benchmark runs so the GPU cools back down to a consistent starting temperature — preventing heat soak from making later steps look artificially slower.',
  sweepdrop: 'Automatically ends the sweep early if scores start dropping below your best step (a sign of VRAM error correction or clock stretching), saving time.',
  gsyncoff: 'Temporarily disables G-SYNC, V-Sync, and driver FPS caps during benchmarking so nothing artificially caps your GPU\'s score, then switches them right back on when done.',
  cal3dmark: 'Teaches Clock Sweep where to click inside 3DMark to start a specific benchmark automatically. You only need to record the clicks once per test.',
  stabcurve: 'Tests a specific part of your GPU\'s Voltage/Frequency curve instead of just running flat-out. Single point locks one voltage; Voltage band holds a narrow range; Curve scan steps through multiple voltages to find weak spots.',
  curvelive: 'Stays inside the running game and changes the voltage cap on the fly without restarting, splitting your total test time across every selected voltage point.',
  rtss: 'RivaTuner Statistics Server (installed alongside MSI Afterburner). Lets Stability Test gently nudge the FPS cap up or down live so the GPU stays parked right on the exact voltage you want to test.',
  swings: 'During automated game roams, briefly eases the load (like looking at the sky or pausing) so the GPU jumps to its highest light-load boost clocks — where many overclocks secretly crash.',
  cappedturns: 'Caps FPS on every second game run to test partial-load mid-curve voltages, not just 100% maxed-out loads.',
  idlecheck: 'Sits quietly at desktop/idle for 25 seconds between runs to catch overclocks or undervolts that are fine under load but crash when dropping back to idle.',
  stconsistency: 'How closely your worst benchmark run matched your best run (100% = rock steady). Big drops can mean thermal throttling or background programs interfering.',
  sttopcurve: 'Percentage of active test time the GPU spent near the top of its voltage/frequency curve — where overclocks are hardest to keep stable.',
  ntfy: 'Sends instant push alerts to your phone (via the free ntfy app) if an overnight stability test crashes, finishes, or trips a safety limit while you\'re away from the PC.',

  // Tools & Game Setup cards
  hwinfo: 'Free hardware-monitoring app that GameLogger uses in the background to read your GPU/CPU temperatures, clocks, voltages, and power.',
  presentmon: 'Intel\'s lightweight frame-capture tool that GameLogger uses to record exact FPS, 1% lows, stutters, and PC latency for every frame.',
  hwpoll: 'How often HWiNFO takes a sensor snapshot. Faster polling catches brief spikes, but on some PCs polling faster than 1–2 seconds can cause tiny rhythmic stutters.',
  abauto: 'Automatically switches MSI Afterburner to a specific profile slot when this game launches, and switches back when you quit — great if one game needs a slightly gentler overclock.',
  connemergency: 'Safety fallback: if any 12V power pin stays over the emergency amp limit, GameLogger automatically drops Afterburner to a safer lower-power profile.',
  scskiller: 'Tracks pre-compiled game shaders (via SCSKiller) so you can compile shaders ahead of time after a driver update instead of suffering shader stutter while playing.',
  dlssrhi: 'Shows which NVIDIA DLSS DLL files this game uses and lets you safely update them to the newest versions cached by RHI (keeping .original backups so you can revert anytime).',
  modwatch: 'Watches your game\'s mod folders (read-only — never edits files) and alerts you if a game patch overwrites or removes mod files before you launch.',
};

// ---------------------------------------------------------------- session table (timing sheet)
// opts.byDay: a heading row for each day (Today, Yesterday, Thursday, then dates) with its sessions, time and crashes;
// the When column then shows only the time
const stDayKey = ts => { const x = new Date(ts * 1000); return x.getFullYear() * 10000 + x.getMonth() * 100 + x.getDate(); };
function stDayHead(list, cols) {
  const ts = list[0].start_ts, d = new Date(ts * 1000), now = new Date();
  const mid = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const ago = Math.round((mid(now) - mid(d)) / 864e5);
  const yr = d.getFullYear() !== now.getFullYear() ? { year: 'numeric' } : {}, wk = ago > 1 && ago < 7;
  const date = dt(ts, { ...(wk ? {} : { weekday: 'short' }), day: 'numeric', month: 'short', ...yr });
  const name = ago === 0 ? 'Today' : ago === 1 ? 'Yesterday' : wk ? dt(ts, { weekday: 'long' }) : '';
  const secs = list.reduce((a, s) => a + (s.duration_s || 0), 0);
  const resets = list.filter(s => s.m.crash === 'gpu_driver_reset').length, crashes = list.filter(s => s.m.crash && s.m.crash !== 'gpu_driver_reset').length;
  const bad = [crashes && `${crashes} crash${crashes > 1 ? 'es' : ''}`, resets && `${resets} driver reset${resets > 1 ? 's' : ''}`].filter(Boolean).join(' · ');
  return `<tr class="st-day"><td colspan="${cols}"><div class="st-day-h"><b>${esc(name || date)}</b>${name ? `<span class="st-day-d">${esc(date)}</span>` : ''}
    <span class="st-day-s">${list.length} session${list.length > 1 ? 's' : ''} · ${fmtDur(secs)}</span>${bad ? `<span class="st-day-x">${bad}</span>` : ''}</div></td></tr>`;
}
function sessionTable(rows, opts = {}) {
  const best = opts.best || {};
  const base = opts.base || {};
  const cols = (opts.select ? 1 : 0) + (opts.game !== false ? 1 : 0) + 9 + (opts.wide ? 3 : 0);
  let body = '';
  if (opts.byDay) {
    for (let i = 0; i < rows.length;) {
      const k = stDayKey(rows[i].start_ts); let j = i;
      while (j < rows.length && stDayKey(rows[j].start_ts) === k) j++;
      body += stDayHead(rows.slice(i, j), cols) + rows.slice(i, j).map(s => stRow(s, opts, base, best)).join('');
      i = j;
    }
  } else body = rows.map(s => stRow(s, opts, base, best)).join('');
  return `<div class="tablewrap"><table class="${opts.byDay ? 'st-byday' : ''}"><thead><tr>
    ${opts.select ? '<th class="opt" aria-label="Select"></th>' : ''}<th>When</th>${opts.game !== false ? '<th>Game</th>' : ''}<th class="opt">Profile${info(TIPS.profile)}</th><th class="n opt">Length</th>
<th>Smoothness${info(TIPS.score)}</th><th class="n">Avg${info(TIPS.avg)}</th><th class="n">1% low${info(TIPS.p1)}</th>${opts.wide ? `<th class="n opt">0.1% low${info(TIPS.p01)}</th>` : ''}<th class="n opt">Hitches${info(TIPS.hitch)}</th>
    <th class="opt">Limiter${info(TIPS.limiter)}</th>${opts.wide ? `<th class="n opt">GPU W${info(TIPS.gpupower)}</th><th class="n opt">GPU °C${info(TIPS.gputemp)}</th>` : ''}<th class="opt">Flags${info(TIPS.flags)}</th></tr></thead><tbody>
    ${body}
    </tbody></table></div>
    ${opts.legend !== false ? `<div class="legend-line"><span><i style="background:var(--pb)"></i>Personal best for the game</span><span><i style="background:var(--good-ink)"></i>Better than your usual</span><span><i style="background:var(--warning)"></i>Worse than your usual</span><span><span class="chip auto" style="padding:0 6px">auto</span> Profile recognised from clocks and voltages</span></div>` : ''}`;
}
function stRow(s, opts, base, best) {
  const m = s.m; const b = base[s.game_key] || base['*'] || {}; const bb = best[s.game_key] || {};
  return `<tr class="click ${s.excluded || m.warmup ? 'excluded' : ''}" data-href="#/session/${encodeURIComponent(s.id)}">
      ${opts.select ? `<td class="opt"><input type="checkbox" data-cmp="${esc(s.id)}" ${G.compare.has(s.id) ? 'checked' : ''} aria-label="Select for comparison"></td>` : ''}
      <td${opts.byDay ? ` class="st-t" title="${esc(fmtWhen(s.start_ts))}"` : ''}>${opts.byDay ? fmtTime(s.start_ts) : fmtWhen(s.start_ts)}${setupShort(m.setup) ? `<div class="small muted setupline">${esc(setupShort(m.setup))}</div>` : ''}</td>
      ${opts.game !== false ? `<td><span class="game">${thumb(s.art, s.game_key, s.game_name)}<span>${esc(s.game_name)}</span></span></td>` : ''}
      <td class="opt">${profileChip(s.profile, s.profile_source)}</td><td class="n opt">${fmtDur(s.duration_s)}</td>
      <td>${scoreCell(m)}</td>
      <td class="n ${judge(m.avg_fps, b.avg_fps, bb.avg_fps)}">${fmt(m.avg_fps)}</td>
      <td class="n ${judge(m.p1_fps, b.p1_fps, bb.p1_fps)}">${fmt(m.p1_fps)}</td>
      ${opts.wide ? `<td class="n opt">${fmt(m.p01_fps)}</td>` : ''}<td class="n opt">${fmt(m.hitches_pm, 1)}</td><td class="opt">${limiterText(m)}</td>
      ${opts.wide ? `<td class="n opt">${fmt(m.gpu_power)}</td><td class="n opt">${fmt(m.gpu_temp_max)}</td>` : ''}<td class="opt">${flags(m)}</td></tr>`;
}
// resolution, upscaler and frame generation: the monitor and HDR are left for the session page
const setupShort = (lab) => (lab || []).filter(x => !/ Hz$/.test(x) && x !== 'SDR' && x !== 'No FG').join(', ');
function bindRows(root = $app) {
  root.querySelectorAll('tr[data-href]').forEach(tr => tr.addEventListener('click', e => { if (e.target.closest('input,button,a,.info')) return; go(tr.dataset.href); }));
  root.querySelectorAll('input[data-cmp]').forEach(cb => cb.addEventListener('change', () => { cb.checked ? G.compare.add(cb.dataset.cmp) : G.compare.delete(cb.dataset.cmp); compareBar(); }));
}
function bestByGame(rows) {
  const best = {};
  rows.forEach(s => { if (s.excluded) return; const b = best[s.game_key] = best[s.game_key] || {}; ['avg_fps', 'p1_fps'].forEach(k => { const v = s.m[k]; if (v != null && (b[k] == null || v > b[k])) b[k] = v; }); });
  return best;
}
function medianBy(rows, key) {
  const out = {}, by = {};
  rows.forEach(s => { if (s.excluded) return; (by[s.game_key] = by[s.game_key] || []).push(s); });
  for (const g in by) { const o = out[g] = {}; ['avg_fps', 'p1_fps'].forEach(k => { const v = by[g].map(s => s.m[k]).filter(x => x != null).sort((a, b) => a - b); if (v.length >= 2) o[k] = v[Math.floor(v.length / 2)]; }); }
  return out;
}

// ---------------------------------------------------------------- motion helpers
// 'off' when you (Settings > Appearance) or Windows asked for no motion; FX also stops everything while the window rests
const REDUCED_MOTION = () => (window.FX ? FX.motion() === 'off' : !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches));

function rollNumbers(root = $app) {
  if (window.FX && FX.roll(root)) return;
  if (REDUCED_MOTION()) return;
  root.querySelectorAll('[data-roll]').forEach(el => {
    const target = Number(el.dataset.roll);
    if (!isFinite(target)) return;
    const dec = Number(el.dataset.dec || 0);
    const small = el.querySelector('small');
    const tn = el.firstChild && el.firstChild.nodeType === 3 ? el.firstChild : el.insertBefore(document.createTextNode(''), el.firstChild);
    const from = target * 0.12, dur = 460, t0 = performance.now();
    const step = (now) => {
      if (!el.isConnected) return;
      const p = Math.min(1, (now - t0) / dur);
      const e = 1 - Math.pow(1 - p, 3);
      tn.nodeValue = fmt(p >= 1 ? target : from + (target - from) * e, dec);
      if (small && !small.isConnected) el.append(small);
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  });
}

function observeBars(root = $app) {
  const els = [...root.querySelectorAll('.ms-next .bar, .meter, .bg-row .bar, td.effbar .bar, .costbar')];
  if (!els.length) return;
  if (REDUCED_MOTION() || !window.IntersectionObserver) { els.forEach(e => e.classList.add('inview')); return; }
  const io = new IntersectionObserver((entries) => {
    entries.forEach(en => { if (en.isIntersecting) { en.target.classList.add('inview'); io.unobserve(en.target); } });
  }, { threshold: 0.15 });
  els.forEach(e => { e.classList.add('anim-bar'); io.observe(e); });
}

function syncPill(box, active, immediate = false) {
  if (!box) return;
  let pill = box.querySelector(':scope > .seg-pill');
  if (!pill) { pill = document.createElement('span'); pill.className = 'seg-pill'; pill.setAttribute('aria-hidden', 'true'); box.prepend(pill); }
  if (!active) { pill.style.opacity = '0'; return; }
  const place = () => {
    if (!box.isConnected || !active.isConnected) return;
    const br = box.getBoundingClientRect(), ar = active.getBoundingClientRect();
    if (!ar.width) return;
    if (immediate || REDUCED_MOTION()) pill.style.transition = 'none';
    pill.style.width = ar.width + 'px';
    pill.style.height = ar.height + 'px';
    pill.style.transform = `translate(${ar.left - br.left}px, ${ar.top - br.top}px)`;
    pill.style.opacity = '1';
    if (immediate) requestAnimationFrame(() => { pill.style.transition = ''; });
  };
  requestAnimationFrame(place);
}

let _navInit = false;
function moveNavInd() {
  const nav = document.querySelector('.nav'); if (!nav) return;
  let ind = nav.querySelector('.nav-ind');
  if (!ind) { ind = document.createElement('span'); ind.className = 'nav-ind'; ind.setAttribute('aria-hidden', 'true'); nav.append(ind); }
  const act = nav.querySelector('a.active');
  if (!act) { ind.style.opacity = '0'; return; }
  const nr = nav.getBoundingClientRect(), ar = act.getBoundingClientRect();
  if (!ar.height) { ind.style.opacity = '0'; return; }
  const horiz = window.innerWidth <= 760;
  if (!_navInit || REDUCED_MOTION()) ind.style.transition = 'none';
  if (horiz) {
    ind.style.width = Math.max(16, ar.width - 14) + 'px';
    ind.style.height = '3px';
    ind.style.transform = `translate(${ar.left - nr.left + 7}px, ${ar.bottom - nr.top - 3}px)`;
  } else {
    ind.style.width = '3px';
    ind.style.height = '18px';
    ind.style.transform = `translate(0px, ${ar.top - nr.top + (ar.height - 18) / 2}px)`;
  }
  ind.style.opacity = '1';
  if (!_navInit) { _navInit = true; requestAnimationFrame(() => { ind.style.transition = ''; }); }
}
window.addEventListener('resize', () => requestAnimationFrame(moveNavInd));

// ---------------------------------------------------------------- overlays
// toasts stack at the bottom (newest last, three at most), each with an icon picked from what it says
const TOAST_ICON = {
  info: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7.5v.1"/></svg>',
  good: '<svg viewBox="0 0 24 24"><path d="M5 12.5l4.2 4.2L19 7"/></svg>',
  warn: '<svg viewBox="0 0 24 24"><path d="M12 3l10 18H2z"/><path d="M12 10v4.5M12 17.6v.1"/></svg>',
  bad: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/></svg>',
  pb: '<svg viewBox="0 0 24 24"><path d="M12 2.8l2.7 5.6 6.1.8-4.5 4.2 1.2 6L12 16.5 6.5 19.4l1.2-6L3.2 9.2l6.1-.8z"/></svg>',
  cam: '<svg viewBox="0 0 24 24"><path d="M3 8h3.5L8.5 5h7l2 3H21v11H3z"/><circle cx="12" cy="13" r="3.6"/></svg>',
  medal: '<svg viewBox="0 0 24 24"><path d="M8 2.5l2.6 5.2M16 2.5l-2.6 5.2"/><circle cx="12" cy="14.5" r="6.2"/><path d="M12 11.3l1 2 2.2.3-1.6 1.5.4 2.2-2-1.1-2 1.1.4-2.2-1.6-1.5 2.2-.3z"/></svg>',
};
function toastKind(msg) {
  const m = String(msg).toLowerCase();
  if (/milestone|personal best|record/.test(m)) return 'pb';
  if (/screenshot|shot a|comparison saved/.test(m)) return 'cam';
  if (/crash|error|failed|couldn't|could not|offline|not found|alert|over the limit/.test(m)) return 'bad';
  if (/warning|hot|limit|stopped|paused|not running|no game/.test(m)) return 'warn';
  if (/saved|started|done|copied|restored|updated|turned on|applied|opening/.test(m)) return 'good';
  return 'info';
}
// href: clicking the toast opens that page (it says so with a small arrow); otherwise a click just dismisses it
function toast(msg, ms = 2600, kind, href) {
  let box = document.querySelector('.toasts');
  if (!box) { box = document.createElement('div'); box.className = 'toasts'; box.setAttribute('role', 'status'); box.setAttribute('aria-live', 'polite'); document.body.append(box); }
  const k = kind || toastKind(msg);
  const t = document.createElement('div');
  t.className = `toast2 k-${k}`; t.style.setProperty('--tms', ms + 'ms');
  t.innerHTML = `<span class="ti">${TOAST_ICON[k] || TOAST_ICON.info}</span><span class="tm"></span><i class="tp"></i>`;
  t.querySelector('.tm').textContent = msg;
  box.append(t);
  const all = box.querySelectorAll('.toast2:not(.out)');
  if (all.length > 3) dismiss(all[0]);
  function dismiss(el) {
    if (el._gone) return; el._gone = true; clearTimeout(el._h);
    if (REDUCED_MOTION()) { el.remove(); return; }
    el.classList.add('out'); setTimeout(() => el.remove(), 230);
  }
  t._h = setTimeout(() => dismiss(t), ms);
  if (href) { t.classList.add('link'); t.title = 'Open'; t.insertAdjacentHTML('beforeend', '<svg class="tgo" viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg>'); }
  t.addEventListener('click', () => { dismiss(t); if (href) go(href); });
}
// Focus trap helper: keeps Tab / Shift+Tab inside the topmost open modal and restores prior focus on close.
function trapModalFocus(m) {
  const prev = document.activeElement;
  const focusables = () => [...m.querySelectorAll('a[href],button:not([disabled]),input:not([disabled]):not([type="hidden"]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])')]
    .filter(el => el.offsetParent !== null);
  const onTab = (e) => {
    if (e.key !== 'Tab') return;
    const ms = document.querySelectorAll('.modal:not(.closing)');
    if (ms.length && ms[ms.length - 1] !== m) return;
    const list = focusables();
    if (!list.length) return;
    const first = list[0], last = list[list.length - 1];
    if (e.shiftKey && (document.activeElement === first || !m.contains(document.activeElement))) {
      e.preventDefault(); last.focus();
    } else if (!e.shiftKey && (document.activeElement === last || !m.contains(document.activeElement))) {
      e.preventDefault(); first.focus();
    }
  };
  document.addEventListener('keydown', onTab);
  return () => {
    document.removeEventListener('keydown', onTab);
    if (prev && prev.isConnected && typeof prev.focus === 'function') {
      try { prev.focus({ preventScroll: true }); } catch (e) { }
    }
  };
}

function modal(html, onReady, onClose) {
  const m = document.createElement('div'); m.className = 'modal'; m.innerHTML = `<div class="box" role="dialog" aria-modal="true">${html}</div>`;
  let closed = false;
  const untrap = trapModalFocus(m);
  const onKey = (e) => {
    const ms = document.querySelectorAll('.modal:not(.closing)');
    if (ms.length && ms[ms.length - 1] !== m) return;
    if (e.key === 'Escape') { e.preventDefault(); close(); }
  };
  const close = () => {
    if (closed) return; closed = true;
    document.removeEventListener('keydown', onKey);
    untrap();
    if (onClose) onClose();
    if (REDUCED_MOTION()) { m.remove(); return; }
    m.classList.add('closing');
    setTimeout(() => m.remove(), 165);
  };
  m._close = close;
  m.addEventListener('click', e => { if (e.target === m) close(); });
  document.addEventListener('keydown', onKey);
  document.body.append(m); if (onReady) onReady(m.querySelector('.box'), close);
  const f = m.querySelector('input,textarea,select,button.primary,button'); if (f) f.focus();
  return close;
}
function confirmBox(title, text, okLabel, danger = false) {
  return new Promise(res => {
    let settled = false;
    const done = v => { if (settled) return; settled = true; res(v); };
    modal(`<h2>${esc(title)}</h2><p class="ink2">${esc(text)}</p><div class="acts"><button class="btn" data-x>Cancel</button><button class="btn ${danger ? 'danger' : 'primary'}" data-ok>${esc(okLabel)}</button></div>`,
      (box, close) => { box.querySelector('[data-x]').onclick = () => { done(false); close(); }; box.querySelector('[data-ok]').onclick = () => { done(true); close(); }; },
      () => done(false));
  });
}
// "Delete session": to Recently deleted (Settings), where it can be restored for 30 days
async function deleteSession(s, after) {
  const when = fmtWhen(s.start_ts), len = fmtDur(s.duration_s);
  const ok = await new Promise(res => {
    let settled = false;
    const done = v => { if (settled) return; settled = true; res(v); };
    modal(`<h2>Delete this session?</h2>
    <div class="kv small" style="margin:10px 0 12px"><div>Game</div><div>${esc(s.game_name)}</div><div>Played</div><div>${esc(when)}</div><div>Length</div><div>${esc(len)}</div></div>
    <p class="ink2">It stops counting everywhere: averages, the Overclock lab, insights, running cost and exports. Its logs move to Recently deleted in Settings, where you can restore it for 30 days.</p>
    <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn danger" data-ok>Delete</button></div>`,
      (box, close) => { box.querySelector('[data-x]').onclick = () => { done(false); close(); }; box.querySelector('[data-ok]').onclick = () => { done(true); close(); }; },
      () => done(false));
  });
  if (!ok) return false;
  try { await post('/api/session/delete', { id: s.id }); }
  catch (e) { toast(e.message, 5000); return false; }
  G.compare.delete(s.id); compareBar();
  refreshTower(); toast(`${s.game_name}, ${when} moved to Recently deleted (Settings)`, 4000);
  if (after) after();
  return true;
}
function compareBar() {
  let bar = document.getElementById('cmpbar');
  if (G.compare.size < 2) { if (bar) bar.remove(); return; }
  if (!bar) { bar = document.createElement('div'); bar.id = 'cmpbar'; bar.className = 'toast'; document.body.append(bar); }
  bar.style.display = 'flex'; bar.style.gap = '10px'; bar.style.alignItems = 'center';
  bar.innerHTML = `<span>${G.compare.size} sessions selected</span><button class="btn primary" id="cmpgo">Compare</button><button class="btn" id="cmpask">Ask Claude</button><button class="btn ghost" id="cmpclr">Clear</button>`;
  bar.querySelector('#cmpgo').onclick = () => { go('#/compare/' + [...G.compare].slice(0, 4).map(encodeURIComponent).join(',')); };
  bar.querySelector('#cmpask').onclick = () => askClaudeCompare([...G.compare].slice(0, 4));
  bar.querySelector('#cmpclr').onclick = () => { G.compare.clear(); compareBar(); $app.querySelectorAll('input[data-cmp]').forEach(c => c.checked = false); };
}

// ---------------------------------------------------------------- what this PC has (gamelogger/features.py)
// /api/status says which parts of the app apply here. Anything marked data-feature="x" is hidden while x is off
// (data-feature="x y" needs both), and feat('x') answers the same in code. Settings, This PC can show or hide any of
// them anyway. A GameLogger too old to say shows everything.
const FEATURES = ['afterburner', 'ab_curves', 'rtss', 'nvidia', 'rhi', 'scskiller', 'pins', 'clocksweep', 'claude', 'tv', 'phone_app', 'hdrfix'];
(function featureCss() {
  const s = document.createElement('style');
  s.textContent = FEATURES.map(k => `.no-feat-${k} [data-feature~="${k}"]`).join(',') + '{display:none!important}';
  document.head.appendChild(s);
})();
function feat(k) { const f = G.status && G.status.features; return !f || f[k] !== false; }
// pages that only make sense with a feature: opening one without it explains why instead
const PAGE_FEATURE = { sweep: ['clocksweep', 'Clock sweep and stability tests', 'They need an NVIDIA graphics card: they tune it through MSI Afterburner.'] };
function applyFeatures(prev) {
  const f = (G.status && G.status.features) || null;
  const root = document.documentElement;
  FEATURES.forEach(k => root.classList.toggle('no-feat-' + k, !!f && f[k] === false));
  const was = prev && prev.features ? JSON.stringify(prev.features) : null;
  if (f && was && was !== JSON.stringify(f)) {        // changed in Settings, or something was installed: redraw
    moveNavInd();
    if (G.page && !document.activeElement?.closest?.('input,textarea,select')) route(true);
  }
}
function featureGate(name) {
  const g = PAGE_FEATURE[name];
  if (!g || feat(g[0])) return false;
  $app.innerHTML = `<div class="card empty"><h2>${esc(g[1])} aren't set up here</h2><p>${esc(g[2])}</p>
    <p class="muted small">Settings, This PC shows what GameLogger found on this PC, and can show any part of the app anyway.</p>
    <a class="btn" href="#/settings/general">Open Settings</a></div>`;
  document.title = g[1] + ' - GameLogger';
  return true;
}

// ---------------------------------------------------------------- shell
function go(h) { if (location.hash === h) route(); else location.hash = h; }
async function refreshStatus() {
  if (document.hidden && G.status.state) return;      // window minimised or behind a game: nothing to update
  let st;
  try { st = await api('/api/status'); } catch (e) { G.offline = true; setState('off', 'Dashboard offline', 'GameLogger may have been turned off'); recTab(); return; }
  const prev = G.status; G.status = st;
  applyFeatures(prev);
  // back after being off: a page that failed to load in the meantime loads again by itself
  if (G.offline) { G.offline = false; if (document.querySelector('#routeErr:not([data-gone])')) route(); }
  if (window.FX) FX.onStatus(st);
  if (st.state === 'viewer') setState(st.processing ? 'warn' : '', st.processing ? 'Updating saved sessions' : (st.enabled ? 'Starting up' : 'GameLogger is off'),
    st.processing ? 'Re-analysing them with the new version' : 'Showing saved sessions');
  else if (st.state === 'recording') setState('rec', `Recording ${st.game}`, st.segment ? `Benchmark run in progress` : `${fmtClock(Date.now() / 1000 - st.since)} so far`);
  else if (st.state === 'sweep') {
    const ph = st.phase && st.phase !== 'Ready' ? st.phase : 'Clock sweep running';
    const isStab = /stability|teaching/i.test(ph);
    setState('warn', ph, 'Game logging paused', isStab ? '#/sweep/stability' : '#/sweep');
  }
  else if (st.state === 'pending') setState('warn', `Spotted ${st.game}`, 'Recording starts in a moment');
  else if (st.state === 'finishing' || st.processing) setState('warn', 'Saving session', st.game || 'Analysing');
  else if (st.state === 'stopping' || st.state === 'off') setState('warn', 'Turning off', st.phase || '');
  else if (st.hwinfo_error) setState('warn', 'Needs attention', 'HWiNFO isn\'t logging');
  else setState('on', 'Watching for games', 'Starts recording by itself');
  document.querySelectorAll('.live-dot').forEach(d => d.classList.toggle('hide', st.state !== 'recording'));
  const ap = document.getElementById('activeProfile');
  if (ap && document.activeElement !== ap && st.active_profile && ap.value !== st.active_profile) loadProfiles();
  const ca = st.alert || st.conn_alert;
  const pa = prev.alert || prev.conn_alert;
  if (ca && (!pa || pa.ts !== ca.ts) && Date.now() / 1000 - ca.ts < 120)
    toast(ca.msg || `Alert: ${ca.where} at ${ca.value} ${ca.unit} (limit ${ca.limit} ${ca.unit})`, 12000);
  const sk = st.last_skipped;
  if (sk && (!prev.last_skipped || prev.last_skipped.id !== sk.id) && Date.now() / 1000 - sk.ts < 120) toast(`${sk.game}: ${sk.msg}`, 8000);
  const ls = st.last_screenshot;
  const typing = Boolean(document.activeElement && document.activeElement.closest('input,textarea,select'));
  if (ls && (!prev.last_screenshot || prev.last_screenshot.id !== ls.id) && Date.now() / 1000 - ls.ts < 60) {
    toast(`${ls.hdr ? 'HDR screenshot' : 'Screenshot'} saved (${ls.game})`, 4000);
    if (G.page === 'screenshots' && !typing && !document.querySelector('.modal')) route(true);
  }
  const cp = st.compare_pending;
  if (cp && (!prev.compare_pending || prev.compare_pending.shot_id !== cp.shot_id) && Date.now() / 1000 - cp.ts < 60) {
    // name the comparison hotkey as it's set now (it can be changed, or recorded afresh, in Settings)
    const say = (k) => toast(`Comparison Shot A saved (${cp.game}). Change your setting, then press ${k} again`, 5500);
    api('/api/settings').then(d => { const k = ((d && d.config) || {}).compare_hotkey; say(k ? String(k).split('+').filter(Boolean).map(keyLabel).join('+') : 'the comparison hotkey'); })
      .catch(() => say('the comparison hotkey'));
    if (G.page === 'screenshots' && !typing && !document.querySelector('.modal')) route(true);
  } else if (!cp && prev.compare_pending && G.page === 'screenshots' && !typing && !document.querySelector('.modal')) {
    route(true);
  }
  const lc = st.last_comparison;
  if (lc && (!prev.last_comparison || prev.last_comparison.id !== lc.id) && Date.now() / 1000 - lc.ts < 60) {
    toast(`Comparison saved (${lc.game}) — open Screenshots → Comparisons`, 5000);
    if (G.page === 'screenshots' && !typing && !document.querySelector('.modal')) route(true);
  }
  if (prev.last_session && st.last_session && prev.last_session.id !== st.last_session.id) {
    const ls1 = String(st.last_session.msg || '').split('\n')[0];
    toast(`${st.last_session.game} saved${ls1 ? '\n' + ls1 : ''}`, ls1 ? 7000 : 2600, 'good', st.last_session.id ? '#/session/' + encodeURIComponent(st.last_session.id) : null); refreshTower();
    (st.last_session.milestones || []).slice(0, 2).forEach((m, i) => setTimeout(() => toast(`Milestone: ${m}`, 7000, 'medal'), 900 * (i + 1)));
    if ((st.last_session.milestones || []).length && G.page !== 'milestones') { try { localStorage.setItem('gl-ms-new', '1'); } catch (e) { } msDot(); }
    if (['overview', 'sessions', 'games'].includes(G.page)) route(true);
  }
  if (prev.state !== st.state && G.page === 'live') route(true);
  else if (prev.data_ver && st.data_ver !== prev.data_ver && st.state !== 'recording' && G.page !== 'live'
    && !(prev.last_session && st.last_session && prev.last_session.id !== st.last_session.id)
    && !document.activeElement?.closest?.('input,textarea,select')) { refreshTower(); route(true); }   // sessions re-analysed in the background
  if ((G.page === 'overview' || G.page === 'sessions') && typeof nowStrip === 'function') nowStrip();
  if (/^(games|game|overview)$/.test(G.page) && typeof liveMarks === 'function') liveMarks();
  towerLive(); recTab();
}
function setState(cls, title, sub, href = '#/live') {
  const s = document.getElementById('state');
  const html = `<span class="dot ${cls}"></span><span><b>${esc(title)}</b>${esc(sub || '')}</span>`;
  if (s._html === html && s.getAttribute('href') === href) return;      // unchanged: no repaint
  s._html = html; s.href = href; s.innerHTML = html;
  s.title = `${title}${sub ? ': ' + sub : ''}`;
}
async function loadProfiles() {
  try {
    const d = await api('/api/lab');
    G.profiles = d.profiles.map(p => p.profile);
    G.profileDesc = Object.fromEntries(d.profiles.map(p => [p.profile, p.description || '']));
    if (document.getElementById('chSlots') && typeof chDrawSlots === 'function') chDrawSlots();   // Curve history's Stats links
    const known = [...new Set(G.profiles)];
    const sel = document.getElementById('activeProfile');      // the side-panel picker was removed: sessions are
    if (sel) sel.innerHTML = known.map(p => `<option ${p === d.active ? 'selected' : ''}>${esc(p)}</option>`).join('');   // tagged from Afterburner
  } catch (e) { }
}
async function refreshTower() {
  try {
    const d = await api('/api/games'); G.games = d.games;
    const html = d.games.slice(0, 12).map(g => `
      <a href="#/game/${encodeURIComponent(g.key)}" title="${esc(g.name)}" data-gkey="${esc(g.key)}"><span class="bar" style="background:${g.last.score == null ? 'var(--led-off)' : GRADE_C[g.last.grade]}"></span>
      <span class="nm">${esc(g.name)}</span><span class="v">${fmt(g.last.p1_fps)}</span></a>`).join('') || '<span class="muted small" style="padding:0 10px">Games appear after your first session</span>';
    const tw = document.getElementById('tower');
    if (tw._html !== html) { tw._html = html; tw.innerHTML = html; }
    towerLive();
  } catch (e) { }
}
// the game being recorded gets a red dot in the side bar's list
function towerLive() {
  const st = G.status || {}, key = st.state === 'recording' ? st.game_key : null;
  document.querySelectorAll('#tower a[data-gkey]').forEach(a => a.classList.toggle('is-live', !!key && a.dataset.gkey === key));
}
// While a game is recorded the browser tab says so: a dot before the title and on the icon. Changed once per state
// change, never animated. Sweeps and stability tests keep their own "●" title (sweep.js). A hidden tab drops it and
// gets it back from the status check that runs when it's shown again.
let _favBase = null, _favRec = null;
function recTab() {
  // off, unreachable or hidden (no status checks then, so it could go stale): no dot
  const st = G.status || {}, on = st.state === 'recording' && !G.offline && !document.hidden;
  if (on && !document.title.startsWith('● ')) document.title = '● ' + document.title;
  else if (!on && st.state !== 'sweep' && document.title.startsWith('● ')) document.title = document.title.slice(2);
  const link = document.querySelector('link[rel="icon"]');
  if (!link) return;
  if (!_favBase) _favBase = link.href;
  if (!on) { if (link.href !== _favBase) link.href = _favBase; return; }
  if (_favRec) { if (link.href !== _favRec) link.href = _favRec; return; }
  if (_favRec === false) return;                       // drawing it failed once: keep the plain icon
  _favRec = false;
  const img = new Image();
  img.onload = () => {
    try {
      const c = document.createElement('canvas'); c.width = c.height = 64;
      const x = c.getContext('2d');
      x.drawImage(img, 0, 0, 64, 64);
      x.beginPath(); x.arc(47, 47, 14, 0, Math.PI * 2);
      x.fillStyle = '#e5484d'; x.fill(); x.lineWidth = 5; x.strokeStyle = '#0b0f14'; x.stroke();
      _favRec = c.toDataURL('image/png');
      if ((G.status || {}).state === 'recording') link.href = _favRec;
    } catch (e) { _favRec = false; }
  };
  img.src = _favBase;
}
// A look change (theme, accent) sweeps across the window as a growing circle from `from` (View Transitions).
// The centre lives in --vtx/--vty only for the sweep: game cards use an inherited --ty of their own.
function lookSweep(swap, from) {
  const root = document.documentElement;
  if (!(document.startViewTransition && from && window.FX && FX.rich())) { swap(); return Promise.resolve(); }
  const b = from.getBoundingClientRect();
  root.style.setProperty('--vtx', Math.round(b.left + b.width / 2) + 'px');
  root.style.setProperty('--vty', Math.round(b.top + b.height / 2) + 'px');
  root.classList.add('theme-vt');
  const vt = document.startViewTransition(swap);
  vt.ready.catch(() => { });
  return vt.finished.catch(() => { }).finally(() => {
    root.classList.remove('theme-vt'); root.style.removeProperty('--vtx'); root.style.removeProperty('--vty');
  });
}
// 'light', 'dark' or 'auto' (follow Windows), remembered per device; `also` runs in the same frame as the swap
function setTheme(next, from, also) {
  try { if (next === 'auto') localStorage.removeItem('gl-theme'); else localStorage.setItem('gl-theme', next); } catch (e) { }
  return lookSweep(() => {
    if (next === 'auto') delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = next;
    if (window.FX) FX.applyTheme();
    if (also) also();
  }, from);
}
document.getElementById('themeBtn').addEventListener('click', (e) => {
  const light = document.documentElement.classList.contains('is-light');
  setTheme(light ? 'dark' : 'light', e.currentTarget).then(() => route(true));      // charts redraw in the new colours
});
try { const t = localStorage.getItem('gl-theme'); if (t) document.documentElement.dataset.theme = t; } catch (e) { }
if (window.FX) FX.applyTheme();

// ---------------------------------------------------------------- command palette (Ctrl+K)
// Pages, games (with their art), recent sessions and quick actions (theme, accent, motion, side panel, benchmark runs),
// grouped, with fuzzy matching. It opens at once; recent sessions slot in when they arrive.
let _paletteOpening = false;
const PAL_I = {
  action: '<svg viewBox="0 0 24 24"><path d="M13 2L4.5 13.5H11L10 22l8.5-11.5H12z"/></svg>',
  play: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="4"/><path d="M10 8.5v7l6-3.5z"/></svg>',
  back: '<svg viewBox="0 0 24 24"><path d="M9 14L4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/></svg>',
  spark: '<svg viewBox="0 0 24 24"><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M18.5 15.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z"/></svg>',
  keys: '<svg viewBox="0 0 24 24"><rect x="2" y="6" width="20" height="12" rx="2.5"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/></svg>',
  theme: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><path d="M12 3.5v17A8.5 8.5 0 0 0 12 3.5z" fill="currentColor"/></svg>',
  rail: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M9 4v16"/></svg>',
  motion: '<svg viewBox="0 0 24 24"><path d="M3 12c3-6 6-6 9 0s6 6 9 0"/></svg>',
  flag: '<svg viewBox="0 0 24 24"><path d="M5 21V4M5 4h11l-2 4 2 4H5"/></svg>',
  cam: '<svg viewBox="0 0 24 24"><path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/></svg>',
  sliders: '<svg viewBox="0 0 24 24"><path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/></svg>',
  glow: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8"/></svg>',
  search: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/></svg>',
};
// every character of the query, in order; word starts, runs and a plain substring score higher
function palMatch(q, text) {
  if (!q) return { score: 0, hits: [] };
  const t = text.toLowerCase(), sub = t.indexOf(q);
  if (sub >= 0) return { score: 100 + (sub === 0 ? 40 : /[\s:\-_/(,.]/.test(t[sub - 1]) ? 25 : 0) - sub * 0.2 - t.length * 0.05, hits: Array.from({ length: q.length }, (_, k) => sub + k) };
  let i = 0, score = 0, run = 0; const hits = [];
  for (let j = 0; j < t.length && i < q.length; j++) {
    if (t[j] === q[i]) { const ws = j === 0 || /[\s:\-_/(,.]/.test(t[j - 1]); score += 1 + (ws ? 4 : 0) + run * 2; run++; hits.push(j); i++; }
    else run = 0;
  }
  if (i < q.length) return null;
  return { score: score - (hits[hits.length - 1] - hits[0]) * 0.15, hits };
}
// "ff7 reb" finds FINAL FANTASY VII REBIRTH, "acc" Assetto Corsa Competizione, "gow" Gears of War: numerals, initials,
// and words in any order
const PAL_ROMAN = { ii: 2, iii: 3, iv: 4, v: 5, vi: 6, vii: 7, viii: 8, ix: 9, x: 10, xi: 11, xii: 12, xiii: 13, xiv: 14, xv: 15, xvi: 16 };
const palNorm = s => String(s).toLowerCase().replace(/[™®©:,]/g, '').split(/\s+/).map(w => PAL_ROMAN[w] != null ? String(PAL_ROMAN[w]) : w).join(' ');
const palIni = s => palNorm(s).split(/[\s\-_/]+/).filter(Boolean).map(w => /^\d+$/.test(w) ? w : w[0]).join('');
// which letters of the label an initials match used: first letter of each word, whole numerals
function palIniHits(label, qc) {
  const hits = []; let pos = 0;
  for (const m of label.matchAll(/[^\s\-_/:,™®©]+/g)) {
    if (pos >= qc.length) break;
    const w = m[0].toLowerCase(), num = PAL_ROMAN[w] != null ? String(PAL_ROMAN[w]) : /^\d+$/.test(w) ? w : null;
    const u = num || w[0];
    if (!qc.startsWith(u, pos)) break;
    for (let k = 0; k < (num ? w.length : 1); k++) hits.push(m.index + k);
    pos += u.length;
  }
  return hits;
}
function palScore(q, i) {
  const cands = [];
  const a = palMatch(q, i.label); if (a) cands.push(a);
  const qn = palNorm(q), qc = qn.replace(/\s+/g, ''), norm = i.norm || (i.norm = palNorm(i.label));
  if (!a) { const n = palMatch(qn, norm); if (n) cands.push({ score: n.score * 0.95, hits: [] }); }
  const ini = i.ini || (i.ini = palIni(i.label));
  if (qc.length >= 2 && ini.startsWith(qc)) cands.push({ score: 135 + (qc.length === ini.length ? 10 : 0), hits: palIniHits(i.label, qc) });
  if (q.includes(' ')) {                      // every word somewhere, in any order
    let s = 0, hits = [], ok = true;
    for (const tk of q.split(/\s+/).filter(Boolean)) {
      // the label itself wins near-ties: only it can show which letters matched
      const tn = palNorm(tk), n = palMatch(tn, norm);
      const opts = [palMatch(tk, i.label), n && { score: n.score - 5, hits: [] },
        tn.length >= 2 && ini.startsWith(tn) ? { score: 135, hits: palIniHits(i.label, tn) } : null].filter(Boolean);
      if (!opts.length) { ok = false; break; }
      const m = opts.reduce((x, y) => (y.score > x.score ? y : x));
      s += m.score; hits = hits.concat(m.hits);
    }
    if (ok) cands.push({ score: s * 0.8, hits });
  }
  if (!cands.length && i.keys) { const b = palMatch(q, i.keys); if (b) cands.push({ score: b.score * 0.8, hits: [] }); }
  if (!cands.length && i.sub) { const c = palMatch(q, i.sub); if (c) cands.push({ score: c.score * 0.5, hits: [] }); }
  return cands.length ? cands.reduce((x, y) => (y.score > x.score ? y : x)) : null;
}
const palMark = (s, hits) => { if (!hits || !hits.length) return esc(s); const H = new Set(hits); return [...s].map((c, i) => H.has(i) ? `<mark>${esc(c)}</mark>` : esc(c)).join(''); };
function palItems(sessions) {
  const navIco = (href) => { const svg = document.querySelector(`.nav a[href="${href}"] svg`); return svg ? svg.outerHTML : PAL_I.search; };
  const page = (label, href, sub = 'Page', ico) => ({ kind: 'Pages', label, sub, href, ico: ico || navIco(href) });
  const items = palJumps();
  const rec = G.status && G.status.state === 'recording';
  // actions first: what you might want right now
  if (rec) {
    items.push({ kind: 'Actions', label: G.status.segment ? 'Stop benchmark run' : 'Start benchmark run', sub: G.status.game || 'Recording', ico: PAL_I.flag,
      run: () => post('/api/segment', { action: 'toggle' }).then(r => toast(r.state === 'started' ? `${r.segment.name} started` : r.state === 'stopped' ? `${r.segment.name} saved` : 'No game running')).catch(e => toast(e.message || 'Could not toggle the run', 4000)) });
    if (window.Screenshots && Screenshots.captureNow) items.push({ kind: 'Actions', label: 'Take a screenshot', sub: 'HDR screenshot of the game, now', ico: PAL_I.cam, run: () => Screenshots.captureNow({ delay_s: 0, source: G.status.local === false ? 'phone' : 'dashboard' }) });
  }
  const light = document.documentElement.classList.contains('is-light');
  items.push({ kind: 'Actions', label: light ? 'Switch to dark theme' : 'Switch to light theme', sub: 'Theme', ico: PAL_I.theme, keys: 'theme dark light mode', run: () => document.getElementById('themeBtn').click() });
  if (window.FX) {
    const oled = FX.prefs().oled === 'on';
    items.push({ kind: 'Actions', label: oled ? 'Pure black: turn off' : 'Pure black for OLED screens', sub: oled ? 'Back to the usual dark grey' : 'Dark theme on true black', ico: PAL_I.theme, keys: 'oled amoled true black dark theme',
      run: () => { FX.setPref('oled', oled ? 'off' : 'on'); if (!oled && document.documentElement.classList.contains('is-light')) setTheme('dark'); route(true); toast(oled ? 'Pure black off on this device' : 'Pure black on this device', 2200, 'good'); } });
  }
  if (window.FX) {
    const pr = FX.prefs();
    items.push({ kind: 'Actions', label: pr.rail === 'mini' ? 'Show the full side panel' : 'Collapse the side panel to icons', sub: 'Ctrl+B', ico: PAL_I.rail, keys: 'rail sidebar compact', run: () => FX.setPref('rail', pr.rail === 'mini' ? 'full' : 'mini') });
    [['full', 'Motion: full', 'Full motion', 'every animation and effect'], ['reduced', 'Motion: reduced', 'Reduced motion', 'gentle fades, nothing moves'], ['off', 'Motion: off', 'Motion off', 'no animation at all']].forEach(([v, l, t, s]) =>
      items.push({ kind: 'Actions', label: l, sub: s, ico: PAL_I.motion, keys: 'animation motion ' + t, cur: pr.motion === v, run: () => { FX.setPref('motion', v); toast(`${t} on this device`, 2200, 'good'); } }));
    Object.entries(FX.ACCENTS).forEach(([k, a]) => items.push({ kind: 'Actions', label: `Accent colour: ${a.name}`, sub: 'Colour', sw: light ? a.light : a.dark, keys: 'accent colour color theme ' + k, cur: pr.accent === k,
      run: () => { FX.setPref('accent', k); route(true); } }));
    items.push({ kind: 'Actions', label: pr.ambient === 'off' ? 'Turn the ambient backdrop on' : 'Turn the ambient backdrop off', sub: 'Backdrop', ico: PAL_I.glow, keys: 'ambient background backdrop', run: () => FX.setPref('ambient', pr.ambient === 'off' ? 'on' : 'off') });
    items.push({ kind: 'Actions', label: 'Appearance settings', sub: 'Theme, accent, motion and more', ico: PAL_I.sliders, keys: 'settings appearance look', href: '#/settings/appearance' });
  }
  [['30', 'month'], ['7', 'week'], ['365', 'year']].forEach(([n, w]) => items.push({ kind: 'Actions', label: `Play your ${w} in games`, sub: 'Recap as full-screen slides', ico: PAL_I.play,
    keys: 'recap story slides wrapped play ' + w, href: `#/recap/${n}/play` }));
  if (window.WhatsNew) items.push({ kind: 'Actions', label: "What's new in GameLogger", sub: 'Version 3.0', ico: PAL_I.spark, keys: 'whats new update changes features changelog', run: () => WhatsNew.open() });
  items.push({ kind: 'Actions', label: 'Keyboard shortcuts', sub: 'Or press ? anywhere', ico: PAL_I.keys, keys: 'keys hotkeys shortcuts help keyboard', run: () => openShortcutsHelp() });
  items.push(page('Overview', '#/'), page('Live', '#/live'), page('Games', '#/games'), page('Sessions', '#/sessions'), page('Recap', '#/recap', 'Your month in games'), page('Milestones', '#/milestones', 'Trophy cabinet'),
    page('Screenshots', '#/screenshots'), page('Screenshot comparisons', '#/screenshots/comparisons', 'Page', navIco('#/screenshots')),
    page('Overclock lab', '#/lab/profiles', 'Page', navIco('#/lab')));
  if (feat('ab_curves')) items.push(page('Curve history', '#/lab/curves', 'Overclock lab', navIco('#/lab')));
  if (feat('clocksweep')) items.push(page('Clock sweep', '#/sweep'), page('Stability test', '#/sweep/stability', 'Clock sweep', navIco('#/sweep')));
  items.push(page('Health', '#/health'), page('Alarms', '#/alarms'), page('Settings', '#/settings'), page('Guide', '#/guide'));
  // each overclock profile opens the lab with its card picked out
  [...new Set(G.profiles || [])].forEach(p => {
    const desc = (G.profileDesc || {})[p], now = (G.status || {}).active_profile === p;
    items.push({ kind: 'Pages', label: p, sub: [now ? 'In use now' : 'Overclock lab', desc].filter(Boolean).join(', ').slice(0, 90), ico: navIco('#/lab'),
      keys: 'overclock profile undervolt curve afterburner ' + (desc || ''), href: '#/lab/profiles/' + encodeURIComponent(p) });
  });
  PAL_SET.forEach(([tab, label, keys, need]) => { if (!need || (need[0] === '!' ? !feat(need.slice(1)) : feat(need))) items.push({ kind: 'Settings', label, sub: 'Settings, ' + SET_TAB_NAME[tab], ico: PAL_I.sliders, keys, run: () => openSetting(tab, label) }); });
  const artOf = {};
  (G.games || []).forEach(g => { artOf[g.key] = g.art; });
  (G.games || []).forEach(g => items.push({ kind: 'Games', label: g.name, sub: `${fmt(g.hours, g.hours < 10 ? 1 : 0)} h, ${g.sessions} session${g.sessions === 1 ? '' : 's'}${g.last && g.last.grade ? `, last ran ${g.last.grade.toLowerCase()}` : ''}`,
    href: '#/game/' + encodeURIComponent(g.key), img: g.art && g.art.header, key: g.key }));
  (sessions || []).forEach(s => items.push({ kind: 'Sessions', label: `${s.game_name}, ${fmtWhen(s.start_ts)}`,
    sub: [fmtDur(s.duration_s), s.m && s.m.grade ? `ran ${s.m.grade.toLowerCase()}` : '', s.profile].filter(Boolean).join(', '),
    href: '#/session/' + encodeURIComponent(s.id), img: (s.art && s.art.header) || (artOf[s.game_key] && artOf[s.game_key].header), key: s.game_key }));
  return items;
}
const PAL_ORDER = ['Jump back', 'Actions', 'Pages', 'Settings', 'Games', 'Sessions'];
// every Settings section, so Ctrl+K can open the right tab at the right card ("fps cap", "wireview", "backup"...)
const SET_TAB_NAME = { general: 'General & Hotkeys', appearance: 'Appearance', overlay: 'Overlay & Display', alerts: 'Alerts & Safety', power: 'Power & Cost', backups: 'Backups & Data' };
const PAL_SET = [
  ['general', 'Everyday recording', 'record recording start stop trim warm up minimum length'],
  ['general', 'In-game hotkeys', 'hotkeys shortcuts keys screenshot benchmark compare overlay'],
  ['general', 'HWiNFO', 'hwinfo sensors logging csv'],
  ['general', 'Phone app & GameLogger', 'phone app android iphone wifi lan network qr'],
  ['general', 'Games detection', 'games detect exe launcher ignore not a game'],
  ['appearance', 'Theme', 'dark light theme oled pure black amoled'],
  ['appearance', 'Accent colour', 'accent colour color'],
  ['appearance', 'Motion', 'animation motion reduced'],
  ['appearance', 'Backdrop & side panel', 'ambient backdrop rail side panel tint'],
  ['appearance', 'Zero cost while you play', 'performance gaming idle zero cost resources'],
  ['overlay', 'In-game HUD overlay', 'overlay hud osd rtss'],
  ['overlay', 'Per-game FPS cap defaults', 'fps cap limit rtss frame rate tv monitor', 'rtss'],
  ['overlay', 'HDR brightness analyser', 'hdr nits brightness analyser analyzer'],
  ['overlay', 'HDR screenshots & comparisons', 'hdr screenshots jxr sdr tone mapping discord comparisons'],
  ['alerts', '12V-2x6 WireView & hardware alerts', 'wireview connector 12vhpwr 12v-2x6 pin amps temperature alerts whea', 'pins'],
  ['alerts', 'Hardware alerts', 'whea hardware errors alerts alarm', '!pins'],
  ['alerts', 'Your own sensor limits', 'custom alerts sensor limits temperature'],
  ['power', 'Electricity & PSU', 'electricity price cost tariff psu efficiency currency money pounds euros dollars'],
  ['power', 'Estimated PC components', 'components cpu power estimate watts fans pump ram sticks'],
  ['general', 'This PC', 'this pc hardware features show hide graphics card processor memory found'],
  ['backups', 'Smart lightweight backups', 'backups restore saves afterburner profiles'],
  ['backups', 'Data & retention', 'data retention presentmon csv storage export re-analyse dpc'],
  ['backups', 'Recently deleted', 'deleted trash restore sessions'],
];
function openSetting(tab, title) {
  G.setFocus = title;
  const on = G.page === 'settings' && document.querySelector('.set-tab.active');
  if (on && on.dataset.stab === tab) { focusSetCard(); return; }
  const btn = G.page === 'settings' && document.querySelector(`.set-tab[data-stab="${tab}"]`);
  if (btn) { btn.click(); setTimeout(focusSetCard, 30); return; }
  location.hash = '#/settings/' + tab;          // PAGES.settings calls focusSetCard once it has drawn
}
function focusSetCard() {
  const t = G.setFocus; G.setFocus = null;
  if (!t) return;
  const card = [...document.querySelectorAll('.set-pane:not(.hide) .card')].find(c => { const h = c.querySelector('h2'); return h && h.textContent.trim().startsWith(t); });
  if (!card) return;
  card.scrollIntoView({ block: 'start', behavior: REDUCED_MOTION() ? 'auto' : 'smooth' });
  card.classList.remove('set-flash'); void card.offsetWidth; card.classList.add('set-flash');
  setTimeout(() => card.classList.remove('set-flash'), 1700);
}
// the game pages, sessions and comparisons you opened lately, newest first, for Ctrl+K's 'Jump back' (kept on this device)
function palRemember(name, arg, title) {
  if (!['game', 'session', 'compare'].includes(name) || !arg || !title) return;
  const href = location.hash; if (!href || href.length < 4) return;
  if (name === 'compare') { const n = String(arg).split(',').filter(Boolean).length; title = n > 1 ? `Comparing ${n} sessions` : 'Comparison'; }
  let L = []; try { L = JSON.parse(localStorage.getItem('gl-jump') || '[]'); } catch (e) { }
  if (!Array.isArray(L)) L = [];
  L = [{ href, name, title }, ...L.filter(x => x && x.href !== href)].slice(0, 8);
  try { localStorage.setItem('gl-jump', JSON.stringify(L)); } catch (e) { }
}
function palJumps() {
  let L = []; try { L = JSON.parse(localStorage.getItem('gl-jump') || '[]'); } catch (e) { }
  if (!Array.isArray(L)) return [];
  return L.filter(x => x && x.href && x.title && x.href !== location.hash).slice(0, 4).map(x => {
    const g = x.name === 'compare' ? null : (G.games || []).find(z => (x.name === 'game' && x.href === '#/game/' + encodeURIComponent(z.key)) || z.name === x.title);
    let sub = x.name === 'game' ? 'Game' : x.name === 'compare' ? 'Compare' : 'Session';
    const m = x.name === 'session' && /^#\/session\/(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})/.exec(x.href);
    if (m) sub = 'Session, ' + fmtWhen(new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]).getTime() / 1000);
    return { kind: 'Jump back', label: x.title, sub, href: x.href, img: g && g.art && g.art.header, key: g ? g.key : '', ico: PAL_I.back };
  });
}
async function openPalette() {
  if (_paletteOpening || document.querySelector('.palette')) return;
  _paletteOpening = true;
  try {
    let sessions = null, items = palItems(null);
    const p = document.createElement('div'); p.className = 'palette pal2';
    p.innerHTML = `<div class="box" role="dialog" aria-modal="true" aria-label="Command palette">
      <label class="pal-in">${PAL_I.search}<input type="search" placeholder="Search pages, games and sessions, or type a command" aria-label="Search" autocomplete="off" spellcheck="false"><kbd class="kbd">Esc</kbd></label>
      <div class="res" role="listbox"></div>
      <div class="pal-foot"><span><kbd class="kbd">↑</kbd><kbd class="kbd">↓</kbd> move</span><span><kbd class="kbd">Enter</kbd> open</span><span><kbd class="kbd">Esc</kbd> close</span><span class="sp"></span><span class="pal-n"></span></div></div>`;
    document.body.append(p);
    const inp = p.querySelector('input'), res = p.querySelector('.res'), cnt = p.querySelector('.pal-n');
    let sel = 0, shown = [], closed = false;
    const back = document.activeElement;
    const onDocEsc = (e) => { if (e.key === 'Escape') { e.preventDefault(); close(); } };
    const close = () => {
      if (closed) return; closed = true;
      document.removeEventListener('keydown', onDocEsc);
      if (back && back.focus && back.isConnected) try { back.focus({ preventScroll: true }); } catch (e) { }
      if (REDUCED_MOTION()) { p.remove(); return; }
      p.classList.add('closing'); setTimeout(() => p.remove(), 155);
    };
    document.addEventListener('keydown', onDocEsc);
    const render = () => {
      const q = inp.value.toLowerCase().trim();
      let list;
      if (!q) {            // nothing typed: a few of each, actions trimmed to the useful ones
        const by = k => items.filter(i => i.kind === k);
        list = [...by('Jump back'), ...by('Actions').filter(i => !i.sw && !/^Motion:/.test(i.label)).slice(0, 4), ...by('Pages'), ...by('Games').slice(0, 8), ...by('Sessions').slice(0, 6)].map(i => ({ i, m: { hits: [] } }));
      } else {            // typing searches everything once; the jump-back list would only repeat games and sessions
        list = items.filter(i => i.kind !== 'Jump back').map(i => { const m = palScore(q, i); return m ? { i, m } : null; }).filter(Boolean);
        // once something matches properly, letters scattered through a long label are just noise
        const top = list.reduce((t, x) => Math.max(t, x.m.score), 0);
        if (top >= 100) list = list.filter(x => x.m.score >= top * 0.4);
        const best = {};
        list.forEach(x => { best[x.i.kind] = Math.max(best[x.i.kind] ?? -1e9, x.m.score); });
        // near-equal matches keep their natural order (newest session first, pages as in the menu)
        list.sort((a, b) => (a.i.kind === b.i.kind ? Math.round(b.m.score / 6) - Math.round(a.m.score / 6) : best[b.i.kind] - best[a.i.kind]));
        const per = {}; list = list.filter(x => (per[x.i.kind] = (per[x.i.kind] || 0) + 1) <= 8);
      }
      if (!q) list.sort((a, b) => PAL_ORDER.indexOf(a.i.kind) - PAL_ORDER.indexOf(b.i.kind));
      shown = list.map(x => x.i);
      sel = Math.min(sel, Math.max(0, shown.length - 1));
      let html = '', last = '';
      list.forEach((x, k) => {
        const i = x.i;
        if (i.kind !== last) { last = i.kind; html += `<div class="pal-h">${i.kind === 'Sessions' && !q ? 'Recent sessions' : i.kind}</div>`; }
        const ico = i.img ? `<img src="${esc(i.img)}" alt="" loading="lazy">` : i.key ? `<span class="ph" style="background:${phBg(i.key)}"></span>` : i.sw ? `<span class="sw" style="--c:${i.sw}"></span>` : i.ico || PAL_I.action;
        html += `<div class="it${k === sel ? ' sel' : ''}" role="option" aria-selected="${k === sel}" data-k="${k}"><span class="ic${i.img || i.key ? ' art' : ''}">${ico}</span>
          <span class="tx"><span class="t">${palMark(i.label, x.m.hits)}</span>${i.sub ? `<span class="s">${esc(i.sub)}</span>` : ''}</span>${i.cur ? '<span class="cur">current</span>' : ''}<span class="go" aria-hidden="true">↵</span></div>`;
      });
      res.innerHTML = html || `<div class="pal-none">Nothing matches “${esc(inp.value.trim())}”</div>`;
      cnt.textContent = shown.length ? `${shown.length} result${shown.length === 1 ? '' : 's'}` : '';
    };
    const mark = () => {
      res.querySelectorAll('.it').forEach(el => { const on = +el.dataset.k === sel; el.classList.toggle('sel', on); el.setAttribute('aria-selected', String(on)); if (on) el.scrollIntoView({ block: 'nearest' }); });
    };
    const pick = (i) => {
      close(); if (!i) return;
      if (i.run) i.run(); else if (i.href) go(i.href);
    };
    inp.addEventListener('input', () => { sel = 0; render(); res.scrollTop = 0; });
    inp.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown') { sel = Math.min(shown.length - 1, sel + 1); mark(); e.preventDefault(); }
      else if (e.key === 'ArrowUp') { sel = Math.max(0, sel - 1); mark(); e.preventDefault(); }
      else if (e.key === 'PageDown') { sel = Math.min(shown.length - 1, sel + 6); mark(); e.preventDefault(); }
      else if (e.key === 'PageUp') { sel = Math.max(0, sel - 6); mark(); e.preventDefault(); }
      else if (e.key === 'Enter') { e.preventDefault(); pick(shown[sel]); } else if (e.key === 'Escape') close();
    });
    res.addEventListener('mousemove', e => { const it = e.target.closest('[data-k]'); if (it && +it.dataset.k !== sel) { sel = +it.dataset.k; mark(); } });
    res.addEventListener('click', e => { const it = e.target.closest('[data-k]'); if (it) pick(shown[+it.dataset.k]); });
    p.addEventListener('click', e => { if (e.target === p) close(); });
    render(); inp.focus();
    // recent sessions arrive a moment later
    api('/api/sessions?limit=60').then(d => { if (closed) return; sessions = d.sessions; items = palItems(sessions); const keep = shown[sel]; render(); const k = shown.indexOf(shown.find(x => keep && x.label === keep.label)); if (k >= 0 && k !== sel) { sel = k; mark(); } }).catch(() => { });
  } finally {
    _paletteOpening = false;
  }
}
// ---------------------------------------------------------------- keyboard shortcuts cheat-sheet (?)
async function openShortcutsHelp() {
  if (document.querySelector('.keys-help-modal')) return;
  let c = {};
  try { c = (await api('/api/settings')).config || {}; } catch (e) { }
  // a hotkey that's been switched off is saved blank: show "Off" for it, and the default only when it was never set
  const hot = (k, def, desc) => `<div class="hk-row"><span class="hk-keys">${keycaps(k == null ? def : k)}</span><span>${esc(desc)}</span></div>`;
  const row = (keys, desc) => `<div class="hk-row"><span class="hk-keys">${keys.map(k => `<kbd class="kbd">${esc(k)}</kbd>`).join(' ')}</span><span>${esc(desc)}</span></div>`;
  const m = document.createElement('div');
  m.className = 'modal keys-help-modal';
  m.innerHTML = `
    <div class="box keys-help-box" role="dialog" aria-modal="true" aria-label="Keyboard shortcuts">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:12px">
        <div><h2 style="margin:0">Keyboard shortcuts</h2><p class="small ink2" style="margin:2px 0 0">Press <kbd class="kbd">?</kbd> anytime to open this list. Change the in-game keys in <a href="#/settings">Settings</a>.</p></div>
        <button type="button" class="btn ghost" id="khClose" aria-label="Close">✕</button>
      </div>
      <div class="keys-help-grid">
        <div class="keys-group">
          <h3>In game</h3>
          ${hot(c.screenshot_hotkey, 'CTRL+ALT+SHIFT+S', 'Take an HDR or SDR screenshot')}
          ${hot(c.compare_hotkey, 'CTRL+ALT+SHIFT+C', 'Before and after comparison (press twice)')}
          ${hot(c.overlay_hotkey, 'CTRL+ALT+SHIFT+O', 'Show or hide the overlay')}
          ${hot(c.overlay_mode_hotkey, 'CTRL+ALT+SHIFT+M', 'Next overlay layout (bar, HUD, full)')}
          ${hot(c.benchmark_hotkey, 'CTRL+ALT+SHIFT+B', 'Start or stop a benchmark run')}
        </div>
        <div class="keys-group">
          <h3>Dashboard</h3>
          ${row(['Ctrl K', '/'], 'Quick jump palette (games, sessions, pages)')}
          ${row(['?'], 'Open keyboard shortcuts cheat-sheet')}
          ${row(['Esc'], 'Close the active popup or viewer')}
          ${row(['[', ']'], 'Previous / next session of the same game (on a session page)')}
          ${row(['Tab'], 'Cycle focus cleanly inside open popups')}
        </div>
        <div class="keys-group">
          <h3>Comparison viewer</h3>
          ${row(['←', '→'], 'Nudge slider 2% (hold Shift for 10%)')}
          ${row(['5'], 'Center slider to 50%')}
          ${row(['0', '1', '2', '4'], 'Zoom: Fit / 100% (1:1) / 200% / 400%')}
          ${row(['+', '−'], 'Zoom in / out (or scroll mouse wheel)')}
          ${row(['Space'], 'Hold to flash Shot B (or flip A/B)')}
          ${row(['H'], 'Toggle true HDR vs SDR view')}
          ${row(['X', 'L', 'F'], 'Swap A↔B / Toggle labels / Fullscreen')}
          ${row(['[', ']'], 'Previous / next comparison')}
        </div>
        <div class="keys-group">
          <h3>Screenshots and session charts</h3>
          ${row(['←', '→'], 'Previous / next screenshot (or scrub chart)')}
          ${row(['H'], 'Toggle HDR vs SDR in screenshot lightbox')}
          ${row(['Z'], 'Zoom a screenshot to actual pixels (or click it); drag to look around')}
          ${row(['Drag'], 'Select a time range on session charts')}
        </div>
        <div class="keys-group">
          <h3>Recap slides</h3>
          ${row(['→', 'Space'], 'Next slide (or tap the right side)')}
          ${row(['←'], 'Previous slide (or tap the left side)')}
          ${row(['Hold'], 'Pause the slide on screen')}
          ${row(['Esc'], 'Close the slides')}
        </div>
      </div>
    </div>`;
  const untrap = trapModalFocus(m);
  let closed = false;
  const onKey = (e) => {
    const ms = document.querySelectorAll('.modal:not(.closing)');
    if (ms.length && ms[ms.length - 1] !== m) return;
    if (e.key === 'Escape') { e.preventDefault(); close(); }
  };
  const close = () => {
    if (closed) return; closed = true;
    document.removeEventListener('keydown', onKey);
    untrap();
    m.remove();
  };
  m._close = close;
  m.addEventListener('click', e => { if (e.target === m || e.target.closest('a[href^="#"]')) close(); });
  m.querySelector('#khClose').onclick = close;
  document.addEventListener('keydown', onKey);
  document.body.append(m);
  m.querySelector('#khClose').focus();
}

document.addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openPalette(); }
  else if (e.key === '/' && !e.ctrlKey && !e.metaKey && !e.altKey && !e.target.closest('input,textarea,select')) { e.preventDefault(); openPalette(); }
  else if (e.key === '?' && !e.ctrlKey && !e.metaKey && !e.altKey && !e.target.closest('input,textarea,select')) { e.preventDefault(); openShortcutsHelp(); }
  // [ and ] step through a game's sessions, like they step through comparisons in the viewer
  else if ((e.key === '[' || e.key === ']') && G.page === 'session' && !e.ctrlKey && !e.metaKey && !e.altKey
    && !e.target.closest('input,textarea,select') && !document.querySelector('.modal, .palette, .shot-lb')) {
    const a = document.querySelector(`#app .s-nav a[title^="${e.key === '[' ? 'Previous' : 'Next'}"]`);
    if (a) { e.preventDefault(); a.click(); }
  }
});
document.getElementById('searchBtn').addEventListener('click', openPalette);
const _hkBtn = document.getElementById('helpKeysBtn');
if (_hkBtn) _hkBtn.addEventListener('click', openShortcutsHelp);

// ---------------------------------------------------------------- router
const PAGES = {};
// the page-in animation starts with the new page's first render (before it's painted), so the old page never flickers
let enterPending = false;
new MutationObserver(() => { if (enterPending) { enterPending = false; $app.classList.add('enter'); } }).observe($app, { childList: true });
let routeSeq = 0, routeBooted = false;
// A new page: its data is fetched first (usually already prefetched when you hovered the link), then the old and new
// pages cross over in one View Transition, with the game art flying from the card you clicked into the new banner.
// Refreshes of the same page (keep) and browsers without View Transitions swap in place as before.
async function route(keep) {
  const seq = ++routeSeq;
  const h = location.hash.replace(/^#\/?/, '');
  const [page, ...rest] = h.split('/');
  let arg = '';
  try { arg = decodeURIComponent(rest.join('/')); } catch (e) { arg = rest.join('/'); }
  const name = page || 'overview';
  const from = { name: G.page, arg: G.pageArg };
  G.page = name; G.pageArg = arg;
  if (keep) { _pre.forEach(v => v.ac.abort()); _pre.clear(); }
  if (!keep && routeBooted && window.FX && FX.motion() !== 'off' && document.startViewTransition && !document.hidden) {
    await FX.warm(name, arg);
    if (seq !== routeSeq) return;
    return FX.transition(() => renderRoute(seq, name, arg, keep, true), from, { name, arg });
  }
  routeBooted = true;
  return renderRoute(seq, name, arg, keep, false);
}
async function renderRoute(seq, name, arg, keep, viaVT) {
  document.querySelectorAll('.nav a').forEach(a => a.classList.toggle('active', a.dataset.nav === name || (a.dataset.nav === 'games' && name === 'game') || (a.dataset.nav === 'sessions' && name === 'session')));
  moveNavInd();
  Charts.reset();
  $app.classList.remove('enter'); enterPending = !keep && !viaVT;   // a new page rises in; a refresh of the same page doesn't
  if (keep) $app.classList.add('loading');
  if (window.FX && !keep) FX.pageStart();
  G.rec = keep ? null : [];
  try {
    if (!featureGate(name)) {
      const fn = PAGES[name] || PAGES.overview;
      await fn(arg);
    }
    if (seq !== routeSeq) return;
    if (window.FX && G.rec) FX.learn(name, arg, G.rec);
    if (!keep) window.scrollTo(0, 0);
    if (!keep) rollNumbers($app);
    observeBars($app);
    if (window.FX) { if (!keep) FX.pageEnd(); FX.decorate($app); }
    const h1 = document.querySelector('main h1');
    const h1Txt = h1 && h1.dataset.docTitle ? h1.dataset.docTitle : h1 ? [...h1.childNodes].filter(n => !(n.nodeType === 1 && n.classList.contains('info'))).map(n => n.textContent).join('').trim() : '';
    document.title = (h1Txt || 'GameLogger') + ' - GameLogger';
    recTab();
    if (!keep) palRemember(name, arg, h1Txt);
  } catch (e) {
    if (seq !== routeSeq) return;
    console.error(e);
    // gone for good (deleted, renamed) or just out of reach (GameLogger off): each gets its own way out
    const gone = /not found/i.test(e.message || ''), up = { session: ['#/sessions', 'All sessions'], game: ['#/games', 'All games'] }[name] || ['#/', 'Overview'];
    $app.innerHTML = `<div class="card empty" id="routeErr"${gone ? ' data-gone' : ''}><h2>${gone ? 'This isn\'t here any more' : 'This page couldn\'t load'}</h2><p>${esc(e.message)}</p>
      <p class="muted small">${gone ? 'It may have been deleted or renamed. Deleted sessions wait a while under <a href="#/settings/backups">Recently deleted</a> in Settings.'
        : 'If GameLogger was just turned off, open it again from the desktop shortcut: this page loads again by itself once it\'s back.'}</p>
      ${gone ? `<a class="btn" href="${up[0]}">${up[1]}</a>` : '<button type="button" class="btn" id="routeRetry">Try again</button>'}</div>`;
    const rb = document.getElementById('routeRetry'); if (rb) rb.onclick = () => route();
    document.title = (gone ? 'Not here any more' : 'Couldn\'t load') + ' - GameLogger';     // not the last page's name
  } finally { G.rec = null; }
  if (seq !== routeSeq) return;
  $app.classList.remove('loading'); enterPending = false;
  if (!keep) window.scrollTo(0, 0);
}
window.addEventListener('hashchange', () => { document.querySelectorAll('.modal').forEach(m => m._close ? m._close() : m.remove()); route(); });
document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshStatus(); else recTab(); });
// ---------------------------------------------------------------- tool shortcuts (bottom of the left panel)
const LAUNCH_ICON = '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 8h18"/><path d="M10 16l4-4M11 12h3v3"/></svg>';
async function loadLaunchers() {
  const el = document.getElementById('launchers'); if (!el) return;
  try {
    const d = await api('/api/launchers');
    if (!d.local || !d.launchers.length) { el.classList.add('hide'); return; }   // phone: these open on the PC only
    el.innerHTML = '<div class="launch-h">Tools</div>' + d.launchers.map(x => `
      <button type="button" data-i="${x.i}" class="${x.ok ? '' : 'missing'}" title="${x.ok ? 'Open ' + esc(x.name) : esc(x.name) + ' not found: set its path under launchers in config.json'}">
        ${LAUNCH_ICON}<span class="lbl">${esc(x.name)}</span></button>`).join('');
    el.classList.remove('hide');
    el.querySelectorAll('button').forEach(b => b.addEventListener('click', async () => {
      const name = b.querySelector('.lbl').textContent; b.disabled = true;
      try { await post('/api/launch', { i: +b.dataset.i }); toast('Opening ' + name + '…'); }
      catch (e) { toast(e.message, 5000); }
      finally { setTimeout(() => b.disabled = false, 1500); }
    }));
  } catch (e) { el.classList.add('hide'); }
}

// ---------------------------------------------------------------- what this PC can use
// feat('x') above says whether a part of the app is shown here. It also knows each feature as
// 'ready', 'install' (greyed out with an Install / Open button), 'hidden' (can't apply to this hardware) or 'off'
// (hidden in Settings, This PC), from /api/features: the Finish setting up list, the Install buttons and Clock sweep.
let FEAT = {}, FEATS = [], FEAT_PC = {}, POWER_SET = true;
let FEAT_READY = null;
async function loadFeatures() {
  try { const d = await api('/api/features'); FEAT = d.by_id || {}; FEATS = d.features || []; FEAT_PC = d.pc || {}; POWER_SET = d.power_set !== false; }
  catch (e) { /* keep the last answer */ }
  return FEAT;
}
const featState = id => FEAT[id] || 'ready';                // before the first answer everything shows, as before
const featShown = id => { const s = featState(id); return s !== 'hidden' && s !== 'off'; };
const featInfo = id => FEATS.find(x => x.id === id) || null;
// A small greyed card for a feature that only needs an app: what's missing and the button that fixes it.
function featNeedCard(id, title) {
  const f = featInfo(id); if (!f || f.state !== 'install') return '';
  return `<div class="card feat-need" style="opacity:.75"><div class="sec-h"><h2>${esc(title || f.name)}</h2><span class="muted">Not set up yet</span></div>
    <p class="small ink2" style="margin:0 0 8px">${esc(f.why || '')}</p>${f.action ? `<button class="btn" data-feat-act="${esc(f.id)}">${esc(f.action.label)}</button>` : ''}</div>`;
}
document.addEventListener('click', async ev => {
  const b = ev.target.closest('[data-feat-act]'); if (!b) return;
  b.disabled = true;
  try { const r = await post('/api/features/action', { id: b.dataset.featAct }); if (r && r.error) toast(r.error, 8000); else toast('Opening…'); }
  catch (e) { toast(e.message, 6000); }
  finally { setTimeout(() => { b.disabled = false; loadFeatures(); refreshStatus(); }, 4000); }
});

document.addEventListener('click', ev => {               // Overview, Finish setting up: power item, Not now
  const b = ev.target.closest('[data-power-later]'); if (!b) return;
  try { localStorage.setItem('glPowerLater', '1'); } catch (e) { /* private mode */ }
  const row = document.getElementById('setupPower'); if (row) row.remove();
  const list = document.getElementById('setupList');
  if (list && !list.querySelector('[data-feat-act]')) list.remove();
  toast('Running costs keep the typical values. Change them any time in Settings.');
});

document.addEventListener('click', ev => {               // Overview, Finish setting up: Hide
  const b = ev.target.closest('[data-hide-checklist]'); if (!b) return;
  try { localStorage.setItem('glChecklistHide', '1'); } catch (e) { /* private mode */ }
  const c = document.getElementById('setupList'); if (c) c.remove();
  toast('Hidden. Settings, This PC still lists everything.');
});

document.addEventListener('click', async ev => {         // Save a help file (Settings, home checklist)
  const b = ev.target.closest('[data-helpfile]'); if (!b) return;
  const label = b.textContent; b.disabled = true; b.textContent = 'Running the self-test…';
  try {
    const r = await post('/api/helpfile');
    toast(`Saved "${r.name}" on your Desktop. Attach it to an issue on Hamiltons GameLogger's GitHub page.`, 12000);
  } catch (e) {
    // from a phone (or if the PC call fails): download it instead
    location.href = '/api/helpfile.zip';
  } finally { b.disabled = false; b.textContent = label; }
});

function initTvQuickBar() {
  const bar = document.getElementById('tvQuick');
  if (!bar) return;
  const hasIr = !!(window.GameLoggerIR && typeof window.GameLoggerIR.hasEmitter === 'function' && window.GameLoggerIR.hasEmitter());
  let tvCfg = { hdmi_port: 4, hdmi_power_fix: true, configured: false };

  const showIfReady = () => {
    const onPhone = hasIr || (window.innerWidth <= 760 && tvCfg.configured);
    bar.classList.toggle('hide', !onPhone);     // the bar also has data-feature="tv": hidden on PCs without a TV set up
  };
  showIfReady();
  api('/api/remote/tv?probe=0').then(d => {
    if (d && d.tv) tvCfg = { ...tvCfg, ...d.tv };
    showIfReady();
  }).catch(() => {});

  const onBtn = document.getElementById('tvQuickOn');
  const dnBtn = document.getElementById('tvQuickVolDn');
  const upBtn = document.getElementById('tvQuickVolUp');

  if (onBtn) {
    onBtn.onclick = async () => {
      const hdmi = Number(tvCfg.hdmi_port || 4);
      const pfix = tvCfg.hdmi_power_fix !== false;
      onBtn.classList.add('busy');
      // Quietly wake PC monitors too if they were asleep
      post('/api/remote/tv/wake-display', {}).catch(() => {});
      if (hasIr) {
        try {
          window.GameLoggerIR.wakeAndSwitch(hdmi, pfix);
          toast(`Keep aiming at TV (~9s) — turning TV on to HDMI ${hdmi}…`, 4500);
        } catch (e) { toast('IR error: ' + e.message, 4000); }
      } else {
        try {
          await post('/api/remote/tv/power', { on: true });
          if (hdmi) setTimeout(() => post('/api/remote/tv/hdmi', { port: hdmi }).catch(() => {}), 3000);
          toast(`Turning TV on to HDMI ${hdmi}…`, 3200);
        } catch (e) { toast(e.message, 4000); }
      }
      setTimeout(() => onBtn.classList.remove('busy'), 9000);
    };
  }

  const sendVol = (dir) => {
    if (hasIr) {
      try { window.GameLoggerIR.send(dir === 'up' ? 'VOL_UP' : 'VOL_DOWN'); } catch (e) { }
    } else {
      post('/api/remote/tv/key', { key: dir === 'up' ? 'KEY_VOLUP' : 'KEY_VOLDOWN' }).catch(() => {});
    }
  };

  // Support both quick tap and press-and-hold repeat for TV volume
  const bindHold = (btn, dir) => {
    if (!btn) return;
    let holdT = null, repT = null, held = false;
    const stop = () => { clearTimeout(holdT); clearInterval(repT); holdT = null; repT = null; };
    btn.addEventListener('pointerdown', () => {
      held = false;
      sendVol(dir);
      holdT = setTimeout(() => {
        held = true;
        repT = setInterval(() => sendVol(dir), 220);
      }, 380);
    });
    btn.addEventListener('pointerup', stop);
    btn.addEventListener('pointercancel', stop);
    btn.addEventListener('pointerleave', stop);
    btn.addEventListener('click', (e) => { if (held) e.preventDefault(); });
  };
  bindHold(dnBtn, 'down');
  bindHold(upBtn, 'up');
}

function msDot() {
  let on = false; try { on = localStorage.getItem('gl-ms-new') === '1'; } catch (e) { }
  document.querySelectorAll('.nav a[data-nav="milestones"]').forEach(a => a.classList.toggle('has-new', on));
}
function boot() {
  initTvQuickBar(); msDot();
  FEAT_READY = loadFeatures(); setInterval(() => { if (!document.hidden) loadFeatures(); }, 60000);
  // the first page waits for the first status, so parts this PC doesn't have are never drawn and then taken away
  const first = refreshStatus();
  loadProfiles(); refreshTower(); loadLaunchers();
  // hidden behind a game: the side panel waits until it's looked at again (focus and visibility refresh it at once)
  setInterval(refreshStatus, 3000); setInterval(() => { if (!document.hidden) refreshTower(); }, 60000); setInterval(() => { if (!document.hidden) loadLaunchers(); }, 30000);
  let towerAt = Date.now();
  document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - towerAt > 30000) { towerAt = Date.now(); refreshTower(); } });
  window.addEventListener('focus', loadLaunchers);
  setInterval(() => post('/api/heartbeat').catch(() => { }), 10000); post('/api/heartbeat').catch(() => { });
  Promise.race([first, new Promise(r => setTimeout(r, 2500))]).catch(() => { }).then(() => route());
}
