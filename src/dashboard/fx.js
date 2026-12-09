// GameLogger dashboard - FX: the motion engine. Zero-cost rest mode, ambient colour from game art, page transitions
// with shared-element morphs, odometer numbers, pointer spotlight + card tilt, scroll reveals, confetti.
// Loaded right after core.js. Performance contract (also at the top of fx.css): nothing animates while the window is
// hidden or unfocused (html.rest), after 45 s without input (html.idle), and no ambient effects run while a game is
// recorded or a sweep/stability test runs (html.gaming). JS animations here are one-shots that check the same flags.
const FX = (() => {
  const root = document.documentElement;
  const LS = {
    get(k, d = null) { try { const v = localStorage.getItem(k); return v == null ? d : v; } catch (e) { return d; } },
    set(k, v) { try { if (v == null) localStorage.removeItem(k); else localStorage.setItem(k, String(v)); } catch (e) { } },
  };
  const mq = (q) => (window.matchMedia ? matchMedia(q) : { matches: false, addEventListener() { } });
  const MQ_REDUCE = mq('(prefers-reduced-motion: reduce)');
  const MQ_LIGHT = mq('(prefers-color-scheme: light)');
  const MQ_FINE = mq('(hover: hover) and (pointer: fine)');
  const on = (t, ev, fn, o) => t.addEventListener(ev, fn, o);

  // ------------------------------------------------------------ preferences (per device: the PC and a phone can differ)
  const ACCENTS = {
    blue: { name: 'Telemetry blue', dark: '#4fa6ff', light: '#1d6fd6', ink: ['#071626', '#ffffff'] },
    violet: { name: 'Purple sector', dark: '#a98bff', light: '#6d45e0', ink: ['#140a2e', '#ffffff'] },
    emerald: { name: 'Green flag', dark: '#2fd08a', light: '#0f8f5c', ink: ['#03170e', '#ffffff'] },
    amber: { name: 'Amber dash', dark: '#ffb547', light: '#b06a00', ink: ['#1f1300', '#ffffff'] },
    red: { name: 'Rosso', dark: '#ff5f5f', light: '#cf2f36', ink: ['#240406', '#ffffff'] },
    cyan: { name: 'Ice', dark: '#3fd4f0', light: '#0b84a0', ink: ['#031a20', '#ffffff'] },
    pink: { name: 'Neon', dark: '#ff6ad5', light: '#c02c93', ink: ['#26061c', '#ffffff'] },
  };
  const motion = () => { const m = LS.get('gl-motion', ''); return m === 'full' || m === 'reduced' || m === 'off' ? m : (MQ_REDUCE.matches ? 'off' : 'full'); };
  const isLight = () => { const t = root.dataset.theme; return t ? t === 'light' : MQ_LIGHT.matches; };
  const resting = () => root.classList.contains('rest');
  const rich = () => root.dataset.motion === 'full' && !resting();             // rich, interaction-time effects allowed
  const prefs = () => ({ motion: motion(), motionSet: LS.get('gl-motion', ''), accent: LS.get('gl-accent', 'blue'),
    rail: LS.get('gl-rail', 'full'), ambient: LS.get('gl-ambient', 'on'), tint: LS.get('gl-tint', 'on'), oled: LS.get('gl-oled', 'off') });

  function applyTheme() {
    const light = isLight();
    root.classList.toggle('is-light', light);
    root.classList.toggle('is-oled', !light && LS.get('gl-oled') === 'on');        // pure black: OLED pixels switch off
    const a = ACCENTS[LS.get('gl-accent', 'blue')] || ACCENTS.blue;
    if (a === ACCENTS.blue) { root.style.removeProperty('--accent'); root.style.removeProperty('--accent-ink'); }
    else { root.style.setProperty('--accent', light ? a.light : a.dark); root.style.setProperty('--accent-ink', a.ink[light ? 1 : 0]); }
    // index.html paints this accent before any script loads, in either theme
    const now = a === ACCENTS.blue ? null : [a.dark, a.light, a.ink[0], a.ink[1]].join('|');
    if (LS.get('gl-accent-now') !== now) LS.set('gl-accent-now', now);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = light ? '#eef2f7' : root.classList.contains('is-oled') ? '#000000' : '#0b0f14';
  }
  function syncHover() { root.classList.toggle('fx-hover', root.dataset.motion === 'full' && MQ_FINE.matches && !resting()); }
  function applyPrefs() {
    root.dataset.motion = motion();
    root.classList.toggle('rail-mini', LS.get('gl-rail') === 'mini');
    root.classList.toggle('no-ambient', LS.get('gl-ambient') === 'off');
    applyTheme(); syncHover();
  }
  function setPref(k, v) {
    const key = { motion: 'gl-motion', accent: 'gl-accent', rail: 'gl-rail', ambient: 'gl-ambient', tint: 'gl-tint', oled: 'gl-oled' }[k];
    if (!key) return;
    LS.set(key, v === '' ? null : v);
    applyPrefs();
    if (k === 'rail' && typeof moveNavInd === 'function') setTimeout(moveNavInd, 380);
    if (k === 'tint' && v === 'off') tint(null, true);
  }
  MQ_LIGHT.addEventListener && MQ_LIGHT.addEventListener('change', applyTheme);
  MQ_REDUCE.addEventListener && MQ_REDUCE.addEventListener('change', applyPrefs);
  applyPrefs();

  // ------------------------------------------------------------ rest / idle / gaming
  function syncRest() {
    const r = (document.hidden || !document.hasFocus()) && LS.get('gl-awake') !== '1';     // gl-awake: testing aid
    if (r !== resting()) { root.classList.toggle('rest', r); syncHover(); }
  }
  on(window, 'focus', syncRest); on(window, 'blur', syncRest); on(document, 'visibilitychange', syncRest);
  let idleT = 0, lastPoke = 0;
  function poke() {
    if (root.classList.contains('idle')) root.classList.remove('idle');
    const now = Date.now(); if (now - lastPoke < 1000) return; lastPoke = now;
    clearTimeout(idleT); idleT = setTimeout(() => root.classList.add('idle'), 45000);
  }
  ['pointermove', 'pointerdown', 'keydown', 'wheel', 'touchstart'].forEach(ev => on(window, ev, poke, { passive: true, capture: true }));
  syncRest(); poke();
  function onStatus(st) {
    const g = !!st && (st.state === 'recording' || st.state === 'pending' || st.state === 'sweep');
    root.classList.toggle('gaming', g);
  }

  // ------------------------------------------------------------ ambient backdrop + colour from game art
  let amb = null;
  function ambient() {
    if (amb) return amb;
    amb = document.createElement('div'); amb.className = 'ambient'; amb.setAttribute('aria-hidden', 'true');
    amb.innerHTML = '<i class="a1"></i><i class="a2"></i><i class="a3"></i>';
    document.body.prepend(amb);
    return amb;
  }
  const colorMem = new Map();
  // load an image for a quick canvas read (onload rather than decode(), which can wait indefinitely in a page that isn't painting)
  const loadPic = (url) => new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = () => rej(new Error('art')); i.src = url; });
  function toHex(r, g, b) { return '#' + [r, g, b].map(v => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, '0')).join(''); }
  function hsl2rgb(h, s, l) {
    const k = n => (n + h / 30) % 12, a = s * Math.min(l, 1 - l);
    const f = n => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
    return [f(0) * 255, f(8) * 255, f(4) * 255];
  }
  // the most characteristic vivid colour of a piece of art, nudged to a usable brightness (cached per image)
  async function artColor(url) {
    if (colorMem.has(url)) return colorMem.get(url);
    const cached = LS.get('gl-amb2:' + url);
    if (cached) { colorMem.set(url, cached); return cached; }
    const img = await loadPic(url);
    const W = 48, H = 26, cv = document.createElement('canvas'); cv.width = W; cv.height = H;
    const cx = cv.getContext('2d', { willReadFrequently: true }); cx.drawImage(img, 0, 0, W, H);
    const d = cx.getImageData(0, 0, W, H).data;
    const bins = Array.from({ length: 24 }, () => ({ w: 0, r: 0, g: 0, b: 0 }));
    for (let i = 0; i < d.length; i += 4) {
      const r = d[i], g = d[i + 1], b = d[i + 2], mx = Math.max(r, g, b), mn = Math.min(r, g, b);
      const l = (mx + mn) / 510, c = (mx - mn) / 255, s = c === 0 ? 0 : c / (1 - Math.abs(2 * l - 1));
      if (l < 0.1 || l > 0.92 || s < 0.2) continue;
      let h = mx === r ? ((g - b) / (mx - mn)) % 6 : mx === g ? (b - r) / (mx - mn) + 2 : (r - g) / (mx - mn) + 4;
      h = (h * 60 + 360) % 360;
      const w = s * s * c * (1 - Math.abs(l - 0.5));
      const bin = bins[Math.floor(h / 15) % 24]; bin.w += w; bin.r += r * w; bin.g += g * w; bin.b += b * w;
    }
    // neighbouring bins vote together so one hue split across two bins still wins
    let best = -1, bw = 0;
    bins.forEach((x, i) => { const v = x.w + 0.6 * (bins[(i + 23) % 24].w + bins[(i + 1) % 24].w); if (v > bw) { bw = v; best = i; } });
    let out = null;
    if (best >= 0 && bins[best].w > 0.5) {
      const x = bins[best], r = x.r / x.w, g = x.g / x.w, b = x.b / x.w;
      const mx = Math.max(r, g, b) / 255, mn = Math.min(r, g, b) / 255, l = (mx + mn) / 2, c = mx - mn;
      let h = 0;
      if (c) { h = mx === r / 255 ? (((g - b) / 255 / c) % 6) : mx === g / 255 ? (b - r) / 255 / c + 2 : (r - g) / 255 / c + 4; h = (h * 60 + 360) % 360; }
      const s = c ? c / (1 - Math.abs(2 * l - 1)) : 0;
      out = toHex(...hsl2rgb(h, Math.max(0.55, Math.min(0.9, s * 1.15)), Math.max(0.52, Math.min(0.64, l * 1.1))));
    }
    if (out) { colorMem.set(url, out); LS.set('gl-amb2:' + url, out); }
    return out;
  }
  const keyColor = (key) => { const h = typeof hueOf === 'function' ? hueOf(key) : 210; return toHex(...hsl2rgb(h, 0.7, 0.58)); };
  let tintTok = 0, tintClaimed = false;
  function tint(color, force) {
    tintClaimed = true;
    const el = ambient();
    const off = LS.get('gl-tint') === 'off';
    if (color && !off) { el.style.setProperty('--amb', color); root.style.setProperty('--amb-c', color); }
    else { el.style.removeProperty('--amb'); root.style.removeProperty('--amb-c'); }
    if (force) tintClaimed = false;
  }
  // Some store "hero" images are a dark backdrop made to sit behind a logo, close to black on their own. Each hero is
  // measured once on a tiny canvas, when the browser is idle, and the answer kept for good; a dark one is swapped for
  // the game's header art wherever it is showing (and from then on chosen up front by heroArt() in core.js).
  const darkMem = new Map(), darkBusy = new Set();
  let tintArt = null;
  function heroDark(url) {
    if (!url) return null;
    if (darkMem.has(url)) return darkMem.get(url);
    const v = LS.get('gl-dark:' + url);
    if (v !== '1' && v !== '0') return null;
    darkMem.set(url, v === '1'); return v === '1';
  }
  function checkHero(url, alt) {
    if (!url || !alt || heroDark(url) != null || darkBusy.has(url)) return;
    darkBusy.add(url);
    const run = async () => {
      const img = await loadPic(url);
      const W = 48, H = 16, cv = document.createElement('canvas'); cv.width = W; cv.height = H;
      const cx = cv.getContext('2d', { willReadFrequently: true }); cx.drawImage(img, 0, 0, W, H);
      const d = cx.getImageData(0, 0, W, H).data;
      let sum = 0;
      for (let i = 0; i < d.length; i += 4) sum += 0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2];
      const dark = sum / (W * H) / 255 < 0.07;
      darkMem.set(url, dark); LS.set('gl-dark:' + url, dark ? '1' : '0');
      if (!dark) return;
      document.querySelectorAll('[style*="background-image"]').forEach(el => {
        const bg = el.style.backgroundImage;
        if (bg && bg.includes(url)) el.style.backgroundImage = bg.split(url).join(alt);
      });
      if (tintArt && tintArt.url === url && tintArt.tok === tintTok) tintFrom(alt, tintArt.key);
    };
    const later = window.requestIdleCallback ? (f) => requestIdleCallback(f, { timeout: 2500 }) : (f) => setTimeout(f, 300);
    later(() => run().catch(() => { }).finally(() => darkBusy.delete(url)));
  }
  function tintFrom(url, key) {
    tintClaimed = true;
    const tok = ++tintTok;
    tintArt = url ? { url, key, tok } : null;
    if (!url) { tint(key ? keyColor(key) : null); return; }
    const mem = colorMem.get(url) || LS.get('gl-amb2:' + url);
    if (mem) { tint(mem); return; }
    artColor(url).then(c => { if (tok === tintTok) tint(c || (key ? keyColor(key) : null)); }).catch(() => { if (tok === tintTok && key) tint(keyColor(key)); });
  }
  function pageStart() { tintClaimed = false; tintArt = null; }
  function pageEnd() { if (!tintClaimed) { ++tintTok; tint(null); tintClaimed = false; } }

  // ------------------------------------------------------------ pointer: spotlight ring + 3D tilt on game cards
  const SPOT = '.card, .tile, .gauge, .pcard, .vital-card, .gcard';
  let pmRaf = 0, pmEv = null, tiltEl = null;
  function untilt() {
    if (!tiltEl) return;
    tiltEl.classList.remove('tilting'); tiltEl.style.removeProperty('--rx'); tiltEl.style.removeProperty('--ry');
    tiltEl = null;
  }
  function pmApply() {
    pmRaf = 0;
    const e = pmEv; if (!e || !root.classList.contains('fx-hover')) { untilt(); return; }
    const t = e.target instanceof Element ? e.target : null;
    let sp = t && t.closest(SPOT), n = 0;
    while (sp && n < 2) {
      const r = sp.getBoundingClientRect();
      sp.style.setProperty('--mx', Math.round(e.clientX - r.left) + 'px'); sp.style.setProperty('--my', Math.round(e.clientY - r.top) + 'px');
      sp = sp.parentElement && sp.parentElement.closest(SPOT); n++;
    }
    const g = t && t.closest('.gcard');
    if (g !== tiltEl) untilt();
    if (g) {
      tiltEl = g;
      const r = g.getBoundingClientRect(), px = (e.clientX - r.left) / r.width - 0.5, py = (e.clientY - r.top) / r.height - 0.5;
      g.classList.add('tilting');
      g.style.setProperty('--ry', (px * 10).toFixed(2) + 'deg'); g.style.setProperty('--rx', (-py * 8).toFixed(2) + 'deg');
    }
  }
  on(document, 'pointermove', (e) => { if (e.pointerType !== 'mouse') return; pmEv = e; if (!pmRaf) pmRaf = requestAnimationFrame(pmApply); }, { passive: true });
  on(document, 'mouseout', (e) => { if (!e.relatedTarget) { pmEv = null; untilt(); } });
  on(window, 'blur', untilt);

  // ------------------------------------------------------------ odometer numbers (CSS transforms, GPU-composited)
  function odometer(el, target, dec) {
    const txt = typeof fmt === 'function' ? fmt(target, dec) : String(target);
    if (!/\d/.test(txt)) return false;
    const cs = getComputedStyle(el);
    let lh = parseFloat(cs.lineHeight);
    if (!isFinite(lh)) lh = parseFloat(cs.fontSize) * 1.2 || 40;
    [...el.childNodes].forEach(n => { if (n.nodeType === 3) n.remove(); });
    const w = document.createElement('span');
    w.className = 'odo'; w.setAttribute('aria-hidden', 'true'); w.style.setProperty('--lh', lh + 'px');
    const strip = '<b>0</b><b>1</b><b>2</b><b>3</b><b>4</b><b>5</b><b>6</b><b>7</b><b>8</b><b>9</b>';
    const digits = [];
    w.innerHTML = [...txt].map(ch => {
      if (ch >= '0' && ch <= '9') { digits.push(+ch); return `<span class="odo-c"><span class="odo-g">${ch}</span><span class="odo-s">${strip}${strip}</span></span>`; }
      return `<span class="odo-x">${ch === '<' ? '&lt;' : ch === '&' ? '&amp;' : ch}</span>`;
    }).join('');
    el.insertBefore(w, el.firstChild);
    const label = txt + (el.querySelector('small') ? ' ' + el.querySelector('small').textContent : '');
    el.setAttribute('aria-label', label);
    const strips = [...w.querySelectorAll('.odo-s')];
    void w.offsetWidth;
    let maxD = 0;
    strips.forEach((s, i) => {
      const dur = 760 + i * 120 + Math.random() * 90; maxD = Math.max(maxD, dur);
      s.style.setProperty('--d', Math.round(dur) + 'ms');
      s.style.transform = `translateY(${-(10 + digits[i]) * lh}px)`;
    });
    setTimeout(() => {
      if (w.isConnected) w.replaceWith(document.createTextNode(txt));
      el.removeAttribute('aria-label');
    }, maxD + 80);
    return true;
  }
  let rollIO = null;
  const inView = (el, pad = 0) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.bottom > -pad && r.top < innerHeight + pad && r.right > 0 && r.left < innerWidth; };
  function roll(scope) {
    if (!rich()) return true;                    // the final numbers are already in the markup
    const els = [...scope.querySelectorAll('[data-roll]')];
    if (!els.length) return true;
    const run = (el) => {
      if (el._rolled || !el.isConnected || !rich()) return;
      el._rolled = true;
      const v = Number(el.dataset.roll);
      if (isFinite(v)) odometer(el, v, Number(el.dataset.dec || 0));
    };
    requestAnimationFrame(() => {
      if (!rollIO && window.IntersectionObserver) rollIO = new IntersectionObserver(ents => ents.forEach(en => { if (en.isIntersecting) { rollIO.unobserve(en.target); run(en.target); } }), { threshold: 0.4 });
      els.forEach(el => { if (inView(el)) run(el); else if (rollIO) rollIO.observe(el); });
    });
    return true;
  }

  // ------------------------------------------------------------ scroll reveals: mark what may fade in as it scrolls into view
  const RV = 'main > .sec > .card, main > .sec.grid > .card, main > .grid > .card, main .games > .gcard, main .garage > .pcard, main .trends > .trend';
  function decorate(scope = document) {
    if (!CSS.supports || !CSS.supports('animation-timeline: view()')) return;
    scope.querySelectorAll(RV).forEach(el => { if (!inView(el)) el.classList.add('fx-rv'); });
  }

  // ------------------------------------------------------------ prefetch: data for the next page, so its transition is instant
  const WARM = {
    overview: () => ['/api/overview'],
    games: () => ['/api/games'],
    game: k => (k ? ['/api/game?key=' + encodeURIComponent(k)] : null),
    session: id => (id ? ['/api/session?id=' + encodeURIComponent(id)] : null),
    sessions: () => ['/api/sessions?limit=1000', '/api/games', '/api/lab', '/api/calendar'],
    live: () => ['/api/live'],
    recap: a => (typeof rcDays === 'function' ? ['/api/playtime?days=' + rcDays(a)] : null),
  };
  const learned = new Map();
  const NO_LEARN = /^\/api\/(status|heartbeat|live|overlay|launchers)\b/;
  function learn(name, arg, urls) {
    if (WARM[name]) return;
    const u = [...new Set(urls.filter(x => !NO_LEARN.test(x)))].slice(0, 6);
    learned.set(name + '/' + arg, u);
  }
  const parseHash = (h) => {
    const s = String(h || '').replace(/^#\/?/, ''); const [page, ...rest] = s.split('/');
    let arg = ''; try { arg = decodeURIComponent(rest.join('/')); } catch (e) { arg = rest.join('/'); }
    return { name: page || 'overview', arg };
  };
  const depsFor = (name, arg) => { const f = WARM[name]; const u = f ? f(arg) : null; return u || learned.get(name + '/' + arg) || null; };
  function warmHash(h) {
    if (typeof prefetch !== 'function') return;
    const { name, arg } = parseHash(h);
    const urls = depsFor(name, arg);
    if (urls) urls.forEach(u => prefetch(u, { hover: true }));
  }
  function warm(name, arg, ms = 380) {
    const urls = depsFor(name, arg);
    if (!urls || !urls.length || typeof prefetch !== 'function') return Promise.resolve(false);
    const all = Promise.all(urls.map(u => prefetch(u).catch(() => null))).then(() => true);
    return Promise.race([all, new Promise(r => setTimeout(() => r(false), ms))]);
  }
  let hovT = 0, hovHref = '';
  on(document, 'pointerover', (e) => {
    const a = e.target.closest && e.target.closest('a[href^="#/"], [data-href^="#/"]');
    if (!a) return;
    const h = a.getAttribute('href') || a.dataset.href;
    if (h === hovHref) return;
    hovHref = h; clearTimeout(hovT);
    hovT = setTimeout(() => warmHash(h), a.matches('tr') ? 140 : 60);
  }, { passive: true });
  on(document, 'pointerout', (e) => { if (!e.relatedTarget || !e.relatedTarget.closest || !e.relatedTarget.closest('a[href^="#/"], [data-href^="#/"]')) { clearTimeout(hovT); hovHref = ''; } }, { passive: true });

  // ------------------------------------------------------------ page transitions
  let clickArt = null;
  on(document, 'pointerdown', (e) => {
    const a = e.target.closest && e.target.closest('a[href], [data-href]');
    clickArt = a ? (a.matches('[data-vt-art]') ? a : a.querySelector('[data-vt-art]')) : null;
    if (a) { const h = a.getAttribute('href') || a.dataset.href; if (h && h.startsWith('#/')) warmHash(h); }
  }, { capture: true, passive: true });
  const vtOK = () => typeof document.startViewTransition === 'function' && root.dataset.motion !== 'off' && !document.hidden;
  let tagged = [];
  const tag = (el, name) => { el.style.viewTransitionName = name; tagged.push(el); };
  const clearTags = () => { tagged.forEach(el => { el.style.viewTransitionName = ''; el.style.viewTransitionClass = ''; }); tagged = []; };
  const pickArt = (key) => { if (!key) return null; for (const el of document.querySelectorAll('[data-vt-art]')) if (el.dataset.vtArt === key && inView(el)) return el; return null; };
  function transition(update, from, to) {
    if (!vtOK()) return update();
    clearTags();
    let oldEl = clickArt && clickArt.isConnected && inView(clickArt) ? clickArt : null;
    clickArt = null;
    if (!oldEl) oldEl = pickArt(from.name === 'game' ? from.arg : to.name === 'game' ? to.arg : '');
    const key = oldEl ? oldEl.dataset.vtArt : '';
    if (oldEl && root.dataset.motion === 'full') tag(oldEl, 'game-art');
    let vt;
    try {
      vt = document.startViewTransition(async () => {
        await update();
        const newEl = key && root.dataset.motion === 'full' ? pickArt(key) : null;
        if (newEl) tag(newEl, 'game-art');
        else if (oldEl) { oldEl.style.viewTransitionName = ''; }
      });
    } catch (e) { clearTags(); return update(); }
    vt.ready.catch(() => { });              // an aborted transition rejects `ready`: the page still renders
    vt.finished.finally(clearTags).catch(() => { });
    return vt.updateCallbackDone.catch(() => { });
  }
  // re-order a list with every item sliding to its new place (games sort, filters)
  function reflow(container, itemSel, update) {
    if (!vtOK() || root.dataset.motion !== 'full' || !container) return update();
    const items = [...container.querySelectorAll(itemSel)].slice(0, 80);
    items.forEach((el, i) => { if (el.dataset.vtk) { el.style.viewTransitionName = 'gc-' + el.dataset.vtk; el.style.viewTransitionClass = 'gc'; tagged.push(el); } });
    let vt;
    try {
      vt = document.startViewTransition(() => {
        clearTags(); update();
        [...container.querySelectorAll(itemSel)].slice(0, 80).forEach(el => { if (el.dataset.vtk) { el.style.viewTransitionName = 'gc-' + el.dataset.vtk; el.style.viewTransitionClass = 'gc'; tagged.push(el); } });
      });
    } catch (e) { clearTags(); return update(); }
    vt.ready.catch(() => { });
    vt.finished.finally(clearTags).catch(() => { });
  }

  // ------------------------------------------------------------ confetti: one burst, only while you're looking
  function confetti(x, y, opts = {}) {
    if (!rich() || document.hidden || root.classList.contains('gaming') && !opts.force) return;
    const cv = document.createElement('canvas'); cv.className = 'fx-confetti';
    const dpr = Math.min(2, window.devicePixelRatio || 1), W = innerWidth, H = innerHeight;
    cv.width = W * dpr; cv.height = H * dpr; cv.style.width = W + 'px'; cv.style.height = H + 'px';
    document.body.append(cv);
    const cx = cv.getContext('2d'); cx.scale(dpr, dpr);
    const css = getComputedStyle(root);
    const cols = opts.colors || ['--pb', '--accent', '--good-ink', '--warning', '--s2'].map(v => css.getPropertyValue(v).trim() || '#fff').concat('#ffffff');
    const P = [], N = opts.n || 150;
    x = x ?? W / 2; y = y ?? H * 0.35;
    for (let i = 0; i < N; i++) {
      const a = -Math.PI / 2 + (Math.random() - 0.5) * (opts.spread || 2.1), v = 6 + Math.random() * 10;
      P.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v - 2, w: 5 + Math.random() * 6, h: 3 + Math.random() * 6, r: Math.random() * 6.3,
        vr: (Math.random() - 0.5) * 0.35, c: cols[i % cols.length], s: Math.random() < 0.25 });
    }
    const t0 = performance.now(); let last = t0;
    const step = (now) => {
      const dt = Math.min(3, (now - last) / 16.67); last = now;
      const el = (now - t0) / 1000;
      cx.clearRect(0, 0, W, H);
      for (const p of P) {
        p.vy += 0.3 * dt; p.vx *= Math.pow(0.986, dt); p.vy *= Math.pow(0.986, dt);
        p.x += p.vx * dt; p.y += p.vy * dt; p.r += p.vr * dt;
        cx.save(); cx.translate(p.x, p.y); cx.rotate(p.r); cx.globalAlpha = Math.max(0, Math.min(1, 2.4 - el));
        cx.fillStyle = p.c;
        if (p.s) { cx.beginPath(); cx.arc(0, 0, p.w * 0.38, 0, 6.29); cx.fill(); }
        else cx.fillRect(-p.w / 2, -p.h / 2 * Math.abs(Math.cos(p.r * 2)), p.w, p.h * Math.abs(Math.cos(p.r * 2)) + 0.6);
        cx.restore();
      }
      if (el < 2.5 && !document.hidden && !resting()) requestAnimationFrame(step); else cv.remove();
    };
    requestAnimationFrame(step);
  }

  // ------------------------------------------------------------ rail: collapse to icons (Ctrl+B or the chevron)
  function initRail() {
    document.querySelectorAll('.nav a').forEach(a => { const l = a.querySelector('.lbl'); if (l && !a.title) a.title = l.textContent; });
    const btn = document.getElementById('railTog');
    if (btn) btn.addEventListener('click', () => setPref('rail', root.classList.contains('rail-mini') ? 'full' : 'mini'));
    on(document, 'keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'b' && !e.target.closest('input,textarea,select')) {
        e.preventDefault(); setPref('rail', root.classList.contains('rail-mini') ? 'full' : 'mini');
      }
    });
  }

  function init() { ambient(); initRail(); }
  if (document.readyState === 'loading') on(document, 'DOMContentLoaded', init); else init();

  return { motion, rich, resting, prefs, setPref, applyTheme, applyPrefs, ACCENTS, onStatus, tint, tintFrom, artColor, keyColor, heroDark, checkHero,
    pageStart, pageEnd, roll, odometer, decorate, warm, learn, transition, reflow, confetti, inView, parseHash };
})();
window.FX = FX;          // core.js and the page scripts check window.FX (a top-level const isn't a window property)
