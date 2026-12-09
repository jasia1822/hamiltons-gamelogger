// GameLogger dashboard - Settings > Appearance: theme, accent colour, motion, backdrop and side panel for this device.
// Stored in this browser only (localStorage), so the PC and a phone can each look their own way. The "zero cost"
// card shows, live, whether effects are running or paused right now and why.
const AP_THEMES = [
  ['dark', 'Dark', 'Easy on the eyes at night'],
  ['light', 'Light', 'For bright rooms and daytime'],
  ['auto', 'Match Windows', 'Follows the Windows colour mode'],
];
const AP_MOTION = [
  ['full', 'Full', 'Page morphs, rolling numbers, tilt and glow'],
  ['reduced', 'Reduced', 'Gentle fades, nothing slides or moves'],
  ['off', 'Off', 'Instant, no animation at all'],
  ['', 'Match Windows', 'Follows Windows animation effects'],
];
const AP_I = {
  check: '<svg viewBox="0 0 24 24"><path d="M5 12.5l4.2 4.2L19 7"/></svg>',
  game: '<svg viewBox="0 0 24 24"><path d="M7.5 7h9a5 5 0 0 1 0 10c-1.6 0-2.4-1.2-3.2-2h-2.6c-.8.8-1.6 2-3.2 2a5 5 0 0 1 0-10z"/><path d="M7.5 10v4M5.5 12h4"/><circle cx="15.5" cy="11" r=".6"/><circle cx="17.5" cy="13" r=".6"/></svg>',
  hidden: '<svg viewBox="0 0 24 24"><rect x="3" y="4.5" width="13" height="10" rx="2"/><path d="M8 19.5h13v-10"/></svg>',
  idle: '<svg viewBox="0 0 24 24"><path d="M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z"/></svg>',
};
const AP_LINE = 'M0 26 C8 22 14 28 22 21 S36 9 46 14 S62 24 72 15 S88 6 100 9';
const apThemeNow = () => { try { return localStorage.getItem('gl-theme') || 'auto'; } catch (e) { return 'auto'; } };
const apLight = () => document.documentElement.classList.contains('is-light');

// a tiny window of the app in one theme; "auto" is half of each
function apMock(kind) {
  const one = m => `<span class="ap-mock ${m}" aria-hidden="true"><i class="r"></i><i class="r1"></i><i class="r2"></i><i class="r3"></i><i class="h"></i>
    <i class="k k1"></i><i class="k k2"></i><i class="k k3"></i><span class="cv"><svg viewBox="0 0 100 34" preserveAspectRatio="none"><path class="f" d="${AP_LINE} L100 34 L0 34 Z"/><path class="l" d="${AP_LINE}"/></svg></span></span>`;
  return kind === 'auto' ? `<span class="ap-mock-duo">${one('dark')}${one('light')}</span>` : one(kind);
}

function apPreview() {
  const g = (G.games || []).find(x => x.art && x.art.header) || (G.games || [])[0];
  const l = (g && g.last) || {};
  const art = g && g.art && g.art.header;
  const grade = l.grade || 'Excellent';
  // a believable frame-rate trace for the chart: steady, one small dip
  const pts = Array.from({ length: 41 }, (_, i) => { const x = i * 5, y = 18 + Math.sin(i * 0.55) * 4 + Math.sin(i * 1.7) * 2 + (i === 27 ? 12 : i === 28 ? 6 : 0); return [x, Math.round(y * 10) / 10]; });
  const d = 'M' + pts.map(p => p.join(' ')).join(' L');
  return `<div class="ap-prev" id="apPrev" aria-hidden="true">
    <div class="ap-prev-art"${art ? ` style="background-image:url('${esc(art)}')"` : ''}><span class="grade-pill" style="--gc:${GRADE_C[grade] || 'var(--good)'}"><i></i>${esc(grade)}</span></div>
    <div class="ap-prev-body">
      <div class="ap-prev-nm">${esc(g ? g.name : 'Your game')}</div>
      <div class="ap-prev-k"><span><b>${l.p1_fps ? fmt(l.p1_fps) : 117}</b>1% low fps</span><span><b>${l.avg_fps ? fmt(l.avg_fps) : 138}</b>average</span><span><b>${l.score != null ? fmt(l.score) : 96}</b>smoothness</span></div>
      <svg class="ap-prev-ch" viewBox="0 0 200 40" preserveAspectRatio="none"><defs><linearGradient id="apPrevG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" class="s0"/><stop offset="1" class="s1"/></linearGradient></defs>
        <path class="f" d="${d} L200 40 L0 40 Z"/><path class="l" d="${d}"/></svg>
      <div class="ap-prev-btns"><span class="btn primary">Start a run</span><span class="btn">Compare</span><label class="switch"><input type="checkbox" checked tabindex="-1"><span></span></label></div>
    </div></div>`;
}

function apPane(active) {
  const pr = FX.prefs(), light = apLight(), theme = apThemeNow();
  const acc = FX.ACCENTS[pr.accent] || FX.ACCENTS.blue;
  const field = (k, label, hint, on) => `<div class="field"><div><div class="lbl">${label}</div><div class="hint">${hint}</div></div>
    <label class="switch"><input type="checkbox" data-ap="${k}" ${on ? 'checked' : ''}><span></span></label></div>`;
  return `<div class="grid g2 set-pane ap ${active ? '' : 'hide'}" data-pane="appearance" style="--acd:${acc.dark};--acl:${acc.light}">
    <div class="ap-col">
      <div class="card"><h2>Theme</h2>
        <p class="small ink2 ap-lead">Saved on this device only, so your phone can look different from the PC.</p>
        <div class="ap-themes" role="radiogroup" aria-label="Theme">
          ${AP_THEMES.map(([v, l, s]) => `<button type="button" class="ap-theme${theme === v ? ' on' : ''}" data-ap="theme" data-v="${v}" role="radio" aria-checked="${theme === v}">
            ${apMock(v)}<span class="ap-t"><b>${l}</b><span>${s}</span></span><span class="ap-tick">${AP_I.check}</span></button>`).join('')}
        </div>
        ${field('oled', 'Pure black for OLED', 'Dark theme only. Pages sit on true black, so an OLED screen switches those pixels off.', pr.oled === 'on')}
      </div>
      <div class="card"><h2>Accent colour</h2>
        <p class="small ink2 ap-lead">Buttons, links, charts and highlights, everywhere.</p>
        <div class="ap-accents" role="radiogroup" aria-label="Accent colour">
          ${Object.entries(FX.ACCENTS).map(([k, a]) => `<button type="button" class="ap-acc${pr.accent === k ? ' on' : ''}" data-ap="accent" data-v="${k}" role="radio" aria-checked="${pr.accent === k}" style="--c:${light ? a.light : a.dark};--k:${a.ink[light ? 1 : 0]}">
            <span class="ap-dot">${AP_I.check}</span><span class="ap-nm">${esc(a.name)}</span></button>`).join('')}
        </div>
      </div>
      <div class="card"><h2>Motion</h2>
        <p class="small ink2 ap-lead">Point at a style to see it. Whichever you pick, effects stop by themselves while you play.</p>
        <div class="ap-motion" role="radiogroup" aria-label="Motion">
          ${AP_MOTION.map(([v, l, s]) => `<button type="button" class="ap-mo${pr.motionSet === v ? ' on' : ''}" data-ap="motion" data-v="${v}" role="radio" aria-checked="${pr.motionSet === v}">
            <span class="ap-demo d-${v || 'auto'}" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span><span class="ap-t"><b>${l}</b><span${v ? '' : ' id="apMoAuto"'}>${s}</span></span><span class="ap-tick">${AP_I.check}</span></button>`).join('')}
        </div>
      </div>
    </div>
    <div class="ap-col">
      <div class="card ap-prev-card"><h2>Preview</h2>${apPreview()}</div>
      <div class="card"><h2>Backdrop &amp; side panel</h2>
        ${field('ambient', 'Ambient backdrop', 'A soft colour glow and grid behind every page. It holds still while you play.', pr.ambient !== 'off')}
        ${field('tint', 'Colour from game art', 'On a game\'s pages, the glow and highlights take their colour from its artwork.', pr.tint !== 'off')}
        ${field('rail', 'Compact side panel', 'Icons only, more room for pages. <kbd class="kbd">Ctrl</kbd> <kbd class="kbd">B</kbd> switches it any time.', pr.rail === 'mini')}
        <p class="small ink2 ap-zoom"><b>Bigger text for the TV across the room:</b> <kbd class="kbd">Ctrl</kbd> <kbd class="kbd">+</kbd> and <kbd class="kbd">Ctrl</kbd> <kbd class="kbd">−</kbd>,
          <kbd class="kbd">Ctrl</kbd> <kbd class="kbd">0</kbd> to reset. The browser keeps the size for this dashboard, on each device separately.</p>
      </div>
      <div class="card ap-zero"><h2>Zero cost while you play</h2>
        <div class="ap-now" id="apNow"><span class="ap-led"></span><span><b></b><span></span></span></div>
        <div class="ap-rules">
          <div class="ap-rule"><span class="ic">${AP_I.game}</span><div><b>While a game runs</b><span>Effects freeze and charts stop redrawing while GameLogger records a game, a clock sweep or a stability test.</span></div></div>
          <div class="ap-rule"><span class="ic">${AP_I.hidden}</span><div><b>In the background</b><span>Hidden, covered or not focused, the dashboard stops drawing and stops asking for updates.</span></div></div>
          <div class="ap-rule"><span class="ic">${AP_I.idle}</span><div><b>When left alone</b><span>After 45 seconds without the mouse or keyboard, the backdrop holds still until you come back.</span></div></div>
        </div>
      </div>
    </div>
  </div>`;
}

function apWire(root) {
  const pane = root.querySelector('[data-pane="appearance"]');
  if (!pane || !window.FX) return;
  const html = document.documentElement;
  const winReduce = () => !!(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
  let tintTok = 0;
  const tintPreview = () => {
    const prev = pane.querySelector('#apPrev'), art = prev && prev.querySelector('.ap-prev-art');
    if (!prev) return;
    const url = art && art.style.backgroundImage && (art.style.backgroundImage.match(/url\(["']?(.*?)["']?\)/) || [])[1];
    const tok = ++tintTok;
    if (!url || FX.prefs().tint === 'off') { prev.style.removeProperty('--apc'); return; }
    FX.artColor(url).then(c => { if (tok === tintTok && c) prev.style.setProperty('--apc', c); }).catch(() => { });
  };
  const now = () => {
    const el = pane.querySelector('#apNow'); if (!el) return;
    const c = html.classList, m = html.dataset.motion;
    const [state, title, why] = m === 'off' ? ['off', 'Motion is off', 'Nothing animates on this device.']
      : c.contains('gaming') ? ['paused', 'Paused for your game', 'A game or test is running, so effects are holding still.']
        : c.contains('rest') ? ['paused', 'Paused', 'This window is in the background.']
          : c.contains('idle') ? ['paused', 'Paused', 'No mouse or keyboard for 45 seconds.']
            : ['on', m === 'reduced' ? 'Gentle effects on' : 'Effects on', 'They pause the moment you click into a game.'];
    el.className = 'ap-now ' + state;
    el.querySelector('b').textContent = title; el.querySelector('span > span').textContent = why;
  };
  const sync = () => {
    const pr = FX.prefs(), light = apLight(), theme = apThemeNow();
    const acc = FX.ACCENTS[pr.accent] || FX.ACCENTS.blue;
    pane.style.setProperty('--acd', acc.dark); pane.style.setProperty('--acl', acc.light);
    const pick = (sel, cur) => pane.querySelectorAll(sel).forEach(b => { const on = b.dataset.v === cur; b.classList.toggle('on', on); b.setAttribute('aria-checked', String(on)); });
    pick('[data-ap="theme"]', theme); pick('[data-ap="accent"]', pr.accent); pick('[data-ap="motion"]', pr.motionSet);
    pane.querySelectorAll('[data-ap="accent"]').forEach(b => { const a = FX.ACCENTS[b.dataset.v]; if (a) { b.style.setProperty('--c', light ? a.light : a.dark); b.style.setProperty('--k', a.ink[light ? 1 : 0]); } });
    const sw = (k, on) => { const i = pane.querySelector(`input[data-ap="${k}"]`); if (i) i.checked = on; };
    sw('ambient', pr.ambient !== 'off'); sw('tint', pr.tint !== 'off'); sw('rail', pr.rail === 'mini'); sw('oled', pr.oled === 'on');
    const ol = pane.querySelector('input[data-ap="oled"]');
    if (ol) ol.closest('.field').classList.toggle('na', light && pr.oled === 'on');      // on, but hidden by the light theme
    pane.classList.toggle('oled-on', pr.oled === 'on');
    const auto = pane.querySelector('#apMoAuto');
    if (auto) auto.textContent = `Follows Windows animation effects, ${winReduce() ? 'off' : 'on'} right now`;
    now();
  };
  pane.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-ap]'); if (!b) return;
    const k = b.dataset.ap, v = b.dataset.v;
    if (k === 'theme') {
      if (apThemeNow() === v) return;
      setTheme(v, b, sync);
    } else if (k === 'accent') {
      if (FX.prefs().accent === v) return;
      lookSweep(() => { FX.setPref('accent', v); sync(); }, b);                      // the new colour washes out from the swatch
    } else if (k === 'motion') {
      FX.setPref('motion', v); sync();
      const nm = (AP_MOTION.find(x => x[0] === v) || [])[1];
      toast(v ? `${nm} motion on this device` : 'Motion follows Windows on this device', 2400, 'good');
    }
  });
  pane.querySelectorAll('input[data-ap]').forEach(inp => inp.addEventListener('change', () => {
    const k = inp.dataset.ap;
    if (k === 'oled') {
      const on = inp.checked, from = inp.closest('.switch');
      const go = () => { FX.setPref('oled', on ? 'on' : 'off'); sync(); };
      if (on && apLight()) setTheme('dark', from, go).then(() => toast('Dark theme on, in pure black', 2400, 'good'));
      else lookSweep(go, from);
      return;
    }
    if (k === 'ambient') FX.setPref('ambient', inp.checked ? 'on' : 'off');
    else if (k === 'tint') { FX.setPref('tint', inp.checked ? 'on' : 'off'); tintPreview(); }
    else if (k === 'rail') FX.setPref('rail', inp.checked ? 'mini' : 'full');
    sync();
  }));
  // the rail button, Ctrl+B and the window's own state all change <html>: keep the controls and the status honest
  const mo = new MutationObserver(() => { if (!pane.isConnected) { mo.disconnect(); return; } sync(); });
  mo.observe(html, { attributes: true, attributeFilter: ['class', 'data-motion', 'data-theme'] });
  sync(); tintPreview();
}
