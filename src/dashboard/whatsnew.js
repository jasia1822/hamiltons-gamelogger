'use strict';
// ---------------------------------------------------------------- what's new: version 3.0 (and the December 2026 dashboard update)
// A slim card at the top of Overview until you close it (or open the full list), and the full list in a popup that
// Ctrl+K and the Guide can also open. Remembered per device; nothing here runs unless it's on screen.
const WN_VER = '3.0';                            // bumped for each release, so the Overview card shows once more
const WN_I = {
  spark: '<svg viewBox="0 0 24 24"><path d="M12 2.5l1.9 5.6 5.6 1.9-5.6 1.9L12 17.5l-1.9-5.6L4.5 10l5.6-1.9z"/><path d="M19 15.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/></svg>',
  play: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="4"/><path d="M10 8.5v7l6-3.5z"/></svg>',
  medal: '<svg viewBox="0 0 24 24"><path d="M8 2.5h8l-2.7 6.7M8 2.5l2.7 6.7"/><circle cx="12" cy="15" r="6.2"/><path d="M12 12.2l.85 1.75 1.9.27-1.38 1.33.33 1.9L12 16.55l-1.7.9.33-1.9-1.38-1.33 1.9-.27z"/></svg>',
  book: '<svg viewBox="0 0 24 24"><path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z"/><path d="M4 20.5A2.5 2.5 0 0 0 6.5 23H20v-5"/><path d="M9 8h7M9 11.5h5"/></svg>',
  key: '<svg viewBox="0 0 24 24"><rect x="2" y="6" width="20" height="12" rx="2.5"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/></svg>',
  gauge: '<svg viewBox="0 0 24 24"><path d="M4.2 17.5a9 9 0 1 1 15.6 0"/><path d="M12 13.5l4-5"/><circle cx="12" cy="14" r="1.6"/></svg>',
  vs: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="7" height="16" rx="2"/><rect x="14" y="4" width="7" height="16" rx="2"/><path d="M6.5 9v6M17.5 12v3"/></svg>',
  img: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2.5"/><circle cx="9" cy="10" r="1.8"/><path d="M21 16l-5-5-8 9"/></svg>',
  palette: '<svg viewBox="0 0 24 24"><path d="M12 3a9 9 0 1 0 0 18c1.2 0 1.8-.8 1.8-1.7 0-.5-.2-.9-.5-1.2-.3-.4-.5-.7-.5-1.2 0-.9.8-1.7 1.7-1.7H16.5a4.5 4.5 0 0 0 4.5-4.5C21 6.6 17 3 12 3z"/><circle cx="7.5" cy="11.5" r="1.1"/><circle cx="10.5" cy="7.5" r="1.1"/><circle cx="15.5" cy="7.8" r="1.1"/></svg>',
  search: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/></svg>',
  pulse: '<svg viewBox="0 0 24 24"><path d="M3 12h4l2.5-6 4 12 2.5-6H21"/></svg>',
  pad: '<svg viewBox="0 0 24 24"><path d="M7 10h4M9 8v4"/><path d="M6.5 5h11a4 4 0 0 1 3.9 3.1l1 4.6a3 3 0 0 1-5.2 2.6L15.5 13h-7l-1.7 2.3a3 3 0 0 1-5.2-2.6l1-4.6A4 4 0 0 1 6.5 5z"/><path d="M15.5 9.5h.01M17.5 11h.01"/></svg>',
  bell: '<svg viewBox="0 0 24 24"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 0 1-3.4 0"/></svg>',
  grid: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="7.5" height="7.5" rx="1.6"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="1.6"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="1.6"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.6"/></svg>',
  cal: '<svg viewBox="0 0 24 24"><rect x="3" y="4.5" width="18" height="16.5" rx="2.5"/><path d="M3 9.5h18M8 2.5v4M16 2.5v4M7.5 13.5h3M7.5 17h6"/></svg>',
  x: '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>',
  go: '<svg viewBox="0 0 24 24"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
  pc: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/><path d="M7 8h4M7 11h7"/></svg>',
  coin: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M15 9.2a3 3 0 0 0-2.6-1.2c-1.7 0-2.9.9-2.9 2.2 0 3 5.8 1.6 5.8 4.4 0 1.3-1.3 2.3-3.1 2.3a3.4 3.4 0 0 1-2.9-1.4M12 6v1.9M12 16.9V18"/></svg>',
  cap: '<svg viewBox="0 0 24 24"><path d="M4.2 17.5a9 9 0 1 1 15.6 0"/><path d="M8 17.5h8"/><path d="M12 13.5V8"/></svg>',
};
// n: new in this version (marked New, and they're the chips on the Overview card)
const WN = [
  { n: 1, i: 'pc', c: 'var(--accent)', t: 'Fits this PC', s: 'This PC', d: 'GameLogger only shows what this PC can use: cards for Afterburner, RivaTuner, a WireView, a Samsung TV and other extras stay out of the way until they are there. Settings, This PC shows what it found and can show or hide anything.', href: '#/settings/general', go: 'Open This PC', run: 'thispc' },
  { n: 1, i: 'coin', c: 'var(--good)', t: 'Your own currency', s: 'Currency', d: 'Running costs in pounds, euros, dollars or any other currency, with your own electricity price.', href: '#/settings/power', go: 'Power & Cost' },
  { n: 1, i: 'cap', c: 'var(--s3)', t: 'Automatic FPS caps', s: 'FPS caps', d: 'An FPS cap of 0 now means automatic: a few fps under the refresh rate of the screen the game is on, TV or monitor.', href: '#/settings/overlay', go: 'FPS caps' },
  { n: 1, i: 'pulse', c: 'var(--warning)', t: 'HDRScopes included', d: 'Live HDR scopes for any game: waveform, histogram, vectorscope and peak nits, read from the real signal Windows sends to your screen. It is under Tools in the side bar.', run: 'hdrscopes', go: 'Open HDRScopes' },
  { i: 'grid', c: 'var(--lp1, var(--s1))', t: 'Profile scoreboard', d: 'The Overclock lab opens on your go-to profile and how close it is to proven, then every profile against your usual, and each game on each profile by frame rate, 1% lows, power or smoothness.', href: '#/lab/profiles', go: 'Open the lab' },
  { i: 'pad', c: 'var(--good)', t: 'Best profile per game', d: 'Each game page says which overclock profile has held up there, and says so plainly when there is too little play to tell. The Afterburner card points to it.', href: '#/games', go: 'Pick a game' },
  { i: 'cal', c: 'var(--s3)', t: 'Sessions by day', d: 'Sessions sit under Today, Yesterday and the date, each with its play time and any crashes. Compare can pick from one game at a time.', href: '#/sessions', go: 'Open Sessions' },
  { i: 'play', c: 'var(--s2)', t: 'Recap slides', d: 'Your week, month or year as full-screen slides. Press Play on Recap, then keep it as a picture with Share card.', href: '#/recap/30/play', go: 'Play your month' },
  { i: 'medal', c: 'var(--s4)', t: 'Trophy cabinet', d: 'Milestones are medal ladders now, with their own place in the side bar. New medals glow until you have seen them, and game pages show theirs.', href: '#/milestones', go: 'Open Milestones' },
  { i: 'book', c: 'var(--s1)', t: 'A proper Guide', d: 'What every number means, your own hotkeys, how the smoothness score adds up, and fixes for common problems.', href: '#/guide', go: 'Open the Guide' },
  { i: 'key', c: 'var(--pb)', t: 'Record a hotkey', d: 'In Settings, click a hotkey and press the keys you want. Anything that would get in the way of typing is refused.', href: '#/settings/general', go: 'Change hotkeys' },
  { i: 'pad', c: 'color-mix(in srgb, var(--s1) 50%, var(--s3))', t: 'Game pages', d: 'Each game shows its medals and its first Excellent run, its charts mark what changed between sessions, and the game you are playing is marked live.', href: '#/games', go: 'Pick a game' },
  { i: 'gauge', c: 'var(--s3)', t: 'Live cockpit', d: 'A redesigned Live page. While a game runs it only changes numbers in place, with no animation at all.', href: '#/live', go: 'Open Live' },
  { i: 'pulse', c: 'var(--good)', t: 'Health trends', d: 'Bold average lines over the per-session temperatures, pin currents and voltages, so a slow creep stands out.', href: '#/health', go: 'Open Health' },
  { i: 'vs', c: 'var(--serious)', t: 'Head to head', d: 'Compare opens with a card for each run, the rows it wins, and a one-line verdict on what changed.', href: '#/compare', go: 'Open Compare' },
  { i: 'img', c: 'var(--accent)', t: 'Share cards and zoom', d: 'Sessions, comparisons and recaps turn into pictures to send. Click a screenshot for actual pixels, drag to look around, and press H to flip HDR and SDR on the same spot.', href: '#/screenshots', go: 'Open Screenshots' },
  { i: 'palette', c: 'color-mix(in srgb, var(--pb) 55%, var(--s2))', t: 'Your look', d: 'Light, dark or pure black for OLED, seven accent colours, and as much or as little motion as you like. Saved for each device.', href: '#/settings/appearance', go: 'Appearance' },
  { i: 'bell', c: 'var(--warning)', t: 'After every game', d: 'When a game closes, the pop-up in the dashboard says how it ran. Click it to open that session.', href: '#/sessions', go: 'Recent sessions' },
  { i: 'search', c: 'var(--ink-2)', t: 'Ctrl+K finds anything', d: 'Games, sessions, overclock profiles, pages, actions and every Settings section (try fps cap), with the pages you opened last at the top. Initials work (gow) and so do numerals (ff7).', run: 'palette', go: 'Try it' },
];
const wnSeen = () => { try { return localStorage.getItem('gl-wn') === WN_VER; } catch (e) { return true; } };
const wnMark = () => { try { localStorage.setItem('gl-wn', WN_VER); } catch (e) { } };
function wnDrop() {
  const c = document.querySelector('.wn-card'); if (!c) return;
  if (window.FX && FX.motion() === 'off') { c.remove(); return; }
  c.style.height = c.offsetHeight + 'px'; void c.offsetHeight;
  c.classList.add('out'); setTimeout(() => c.remove(), 320);
}
function wnOpen() {
  if (document.querySelector('.wn-box')) return;
  wnMark();
  const tile = (w, k) => {
    const inner = `<span class="wn-ic">${WN_I[w.i]}</span><b>${esc(w.t)}${w.n ? '<span class="wn-new">New</span>' : ''}</b><span class="wn-d">${esc(w.d)}</span><span class="wn-go">${esc(w.go)}${WN_I.go}</span>`;
    return w.href && !w.run ? `<a class="wn-t" href="${w.href}" style="--c:${w.c};--i:${k}">${inner}</a>`
      : `<button type="button" class="wn-t" data-wn="${w.run}" style="--c:${w.c};--i:${k}">${inner}</button>`;
  };
  modal(`<div class="wn-hd"><span class="wn-spark">${WN_I.spark}</span>
      <div class="wn-ht"><div class="eyebrow">Version 3.0</div><h2>What's new in GameLogger</h2>
        <p>GameLogger now fits itself to each PC, and the dashboard had a big update. Recording and analysis work as before, and none of it runs while you play.</p></div>
      <button type="button" class="btn ghost wn-x" aria-label="Close">${WN_I.x}</button></div>
    <div class="wn-grid">${WN.map(tile).join('')}</div>
    <div class="wn-ft"><span>Updates keep your sessions, settings and Clock sweep results.</span><button type="button" class="btn primary" data-wn="ok">Got it</button></div>`,
  (box, close) => {
    box.classList.add('wn-box');
    box.setAttribute('aria-label', "What's new");
    box.addEventListener('click', (e) => {
      if (e.target.closest('.wn-x') || e.target.closest('[data-wn="ok"]')) { close(); return; }
      if (e.target.closest('[data-wn="palette"]')) { close(); setTimeout(() => openPalette(), 60); return; }
      if (e.target.closest('[data-wn="thispc"]')) { close(); setTimeout(() => openSetting('general', 'This PC'), 60); return; }
      if (e.target.closest('[data-wn="hdrscopes"]')) { close(); wnOpenTool('HDRScopes'); return; }
      if (e.target.closest('a[href^="#"]')) close();
    });
    const ok = box.querySelector('[data-wn="ok"]'); if (ok) ok.focus();
  }, wnDrop);
}
// opens one of the side bar's Tools by name (they open on the PC itself, not on a phone)
async function wnOpenTool(name) {
  try {
    const d = await api('/api/launchers');
    const x = (d.launchers || []).find(l => String(l.name || '').toLowerCase() === name.toLowerCase());
    if (!d.local) return toast(name + ' opens on the PC itself');
    if (!x || !x.ok) return toast(name + " isn't on this PC: run Hamiltons GameLogger Setup again to add it");
    await post('/api/launch', { i: x.i });
    toast('Opening ' + name + '…');
  } catch (e) { toast("Couldn't open " + name + ': ' + (e && e.message || e)); }
}
// the card on Overview, put in after its title row
function wnCard(after) {
  if (!after || wnSeen() || document.querySelector('.wn-card')) return;
  const el = document.createElement('div');
  el.className = 'wn-card';
  el.innerHTML = `<span class="wn-spark">${WN_I.spark}</span>
    <div class="wn-txt"><b>New in GameLogger 3.0</b><span>It fits itself to this PC, shows running costs in your own currency, and can set FPS caps from each screen's refresh rate.</span></div>
    <div class="wn-chips">${WN.filter(w => w.s).map(w => `<a class="wn-chip" href="${w.href}" style="--c:${w.c}">${WN_I[w.i]}${esc(w.s)}</a>`).join('')}</div>
    <div class="wn-acts"><button type="button" class="btn" data-wn="all">See all ${WN.length}</button>
      <button type="button" class="wn-close" aria-label="Hide this card">${WN_I.x}</button></div>`;
  after.after(el);
  el.addEventListener('click', (e) => {
    if (e.target.closest('[data-wn="all"]')) wnOpen();
    else if (e.target.closest('.wn-close')) { wnMark(); wnDrop(); }
    else if (e.target.closest('.wn-chip[href="#/settings/general"]')) { e.preventDefault(); openSetting('general', 'This PC'); }
  });
}
window.WhatsNew = { open: wnOpen, card: wnCard, seen: wnSeen };
