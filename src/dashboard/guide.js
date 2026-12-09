// GameLogger dashboard - Guide: how GameLogger works end to end, your own hotkeys drawn as keys, the smoothness scale
// (with where your last month sits on it), a searchable glossary of every number, and fixes for when something's off.
// Static: nothing on this page runs on a timer; the only motion is a one-shot entrance under full motion.
const GD_I = {
  pad: '<svg viewBox="0 0 24 24"><path d="M7 10h4M9 8v4"/><path d="M6.5 5h11a4 4 0 0 1 3.9 3.1l1 4.6a3 3 0 0 1-5.2 2.6L15.5 13h-7l-1.7 2.3a3 3 0 0 1-5.2-2.6l1-4.6A4 4 0 0 1 6.5 5z"/><path d="M15.5 9h.01M17.5 10.6h.01"/></svg>',
  frames: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8M12 17v4"/><path d="M6.5 13l3-3.5 2.5 2.5 2-2 3.5 3"/></svg>',
  chip: '<svg viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9.5" y="9.5" width="5" height="5" rx="1"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/></svg>',
  pulse: '<svg viewBox="0 0 24 24"><path d="M3 12h3l2-6 3 12 2.5-9 2 5 1.5-2H21"/></svg>',
  dash: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></svg>',
  power: '<svg viewBox="0 0 24 24"><path d="M12 3v8"/><path d="M6.3 6.8a8 8 0 1 0 11.4 0"/></svg>',
  layers: '<svg viewBox="0 0 24 24"><path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/></svg>',
  flag: '<svg viewBox="0 0 24 24"><path d="M5 21V4"/><path d="M5 4h11l-2 4 2 4H5"/></svg>',
  chart: '<svg viewBox="0 0 24 24"><path d="M3 3v18h18"/><path d="M7 15l4-5 3 3 5-7"/></svg>',
  search: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/></svg>',
  wave: '<svg viewBox="0 0 24 24"><path d="M2 12c2.5 0 2.5-5 5-5s2.5 10 5 10 2.5-10 5-10 2.5 5 5 5"/></svg>',
  bolt: '<svg viewBox="0 0 24 24"><path d="M13 2L4.5 13.5H11L10 22l8.5-11.5H12z"/></svg>',
  shield: '<svg viewBox="0 0 24 24"><path d="M12 3l8 3v6c0 4.5-3.4 8.2-8 9-4.6-.8-8-4.5-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/></svg>',
  spark: '<svg viewBox="0 0 24 24"><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/></svg>',
  keys: '<svg viewBox="0 0 24 24"><rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/></svg>',
  wrench: '<svg viewBox="0 0 24 24"><path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.5-.5-.5-2.5z"/></svg>',
  chev: '<svg viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg>',
  gauge: '<svg viewBox="0 0 24 24"><path d="M4.5 18a9 9 0 1 1 15 0"/><path d="M12 13l4-4"/><circle cx="12" cy="13" r="1.3"/></svg>',
};
const GD_CATS = [['frames', 'Frames and smoothness', 'wave'], ['power', 'Clocks and power', 'bolt'], ['stab', 'Stability and alerts', 'shield'], ['tools', 'Features', 'spark']];
const gdSlug = (t) => String(t).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
// "minute and a half", "30 seconds", "2 minutes": how long the trimmed start and end of a session are, in words
const gdSpan = (s) => { s = Math.round(Number(s) || 0); return s < 60 ? `${s} seconds` : s === 60 ? 'minute' : s === 90 ? 'minute and a half' : s % 60 === 0 ? `${s / 60} minutes` : `${fmt(s / 60, 1)} minutes`; };
function gdTrim(c) {
  const a = Number(c.trim_start_s ?? 90), b = Number(c.trim_end_s ?? 90);
  if (!a && !b) return { short: 'Nothing is trimmed from the start or end of a session', also: '' };
  const parts = [a ? `the first ${gdSpan(a)}` : '', b ? `the last ${gdSpan(b)}` : ''].filter(Boolean).join(' and ');
  return { short: parts.charAt(0).toUpperCase() + parts.slice(1), also: parts };
}

function gdTerms(c) {
  const tr = gdTrim(c);
  return [
    ['frames', 'Smoothness', 'From 0 to 100. Starts at 100 and loses points for uneven frame pacing, hitches, visible freezes and 1% lows far below the average. 90 and up is Excellent, 75 Good, 60 Fair, and below that Rough. The scale above shows how many points each one can take.'],
    ['frames', 'Average FPS', TIPS.avg],
    ['frames', '1% and 0.1% low', TIPS.p1],
    ['frames', 'Hitches per minute', TIPS.hitch],
    ['frames', 'Stutter causes', TIPS.causes],
    ['frames', 'Limited by', TIPS.limiter],
    ['frames', 'Composited frames', "Frames Windows' compositor handled (Composed: Flip) instead of going straight to the screen. They add latency; the usual causes are overlays, HDR switching or not being in true fullscreen. Shaded amber on the frame-time chart."],
    ['frames', 'Display latency', TIPS.latency],
    ['frames', 'Input to photon', TIPS.input],
    ['frames', 'Gameplay only', `${tr.also ? `Besides ${tr.also} of a session, time` : 'Time'} you were alt-tabbed, cutscenes locked at 30 or 60 fps and menus running at hundreds of fps are left out of a session's numbers. They're shaded grey and named on the charts. Turn it off in Settings.`],
    ['frames', 'Warm-up sessions', 'The first session after a new graphics driver or game version rebuilds shader caches, so it\'s left out of averages and the Overclock lab. Tick "Count it anyway" on the session if it ran normally.'],
    ['power', 'GPU clock', 'The core clock MSI Afterburner shows. The effective clock in the sensor table is averaged over idle moments too, so it reads 30 to 60 MHz lower.'],
    ['power', 'Power and voltage limit', "From the GPU's own limit flags. Power-limited: watts set the clock, so a better V/F curve or a higher power limit gains FPS. Voltage-limited: it's at the top of the curve, so the clock is your offset at max voltage."],
    ['power', 'What held the clock back', "The strip under the frame rate: for each moment, the GPU's own reason for not clocking higher. Power limit, temperature, voltage (the top of your curve), not fully busy (a frame cap or the CPU), or nothing at all."],
    ['power', 'Time at each voltage', TIPS.vfres],
    ['power', 'Power to hold the cap', 'When a game runs at a frame cap, a better undervolt shows up as the same fps for fewer watts. The Overclock lab and each game\'s page compare the GPU power each profile needs at the same cap (and with frame generation on or off), plus how busy the GPU was in each frame: the rest is headroom.'],
    ['power', 'Whole PC power and cost', TIPS.pcpower],
    ['power', 'Driver interruptions', TIPS.dpc],
    ['stab', 'Crashes and WHEA', "After each session the Windows event log is checked. Game crashes, graphics driver resets and PC restarts are counted against the active profile, except crashes Windows blames on a mod (a ReShade add-on, for example): those are shown but don't count. WHEA errors are hardware errors: with a CPU undervolt (Curve Optimizer, for example) or tight RAM timings they're an early warning."],
    ['stab', 'Proven stable', 'A profile with 10 hours of play since its last crash.'],
    ['stab', 'Alerts', 'A WHEA error the moment HWiNFO counts one, any sensor past a limit you set yourself (Settings, Alerts) and, on a PC with per-pin sensors (a WireView Pro II, or a card that reports its pins), any single 12V-2x6 pin over your limit (9.8 A unless you change it), any connector temperature over yours (67 °C) or any pin averaging more than 15% above or below the average pin for a minute while gaming plays an alarm and shows a notification, in games and out. Each one is marked on that session\'s first graph and listed on the Alarms page.'],
    ['stab', 'Crashes on the curve', TIPS.crashvf],
    ['tools', 'Setups', TIPS.setup],
    ['tools', 'Settings cost', TIPS.settingscost],
    ['tools', 'Your own graphs', 'Customise graphs on any session page: reorder or hide the graphs, or add one for any HWiNFO sensor (VRAM, hot spot, fan speed, each 12V pin, anything in the log). It applies to every session that still has its HWiNFO log.'],
    ['tools', 'Milestones', 'Medals for hours played, sessions, Excellent runs, days in a row, marathon sessions, hours in each game and crash-free hours on each overclock profile. Every ladder goes bronze, silver, gold, platinum; the Milestones page shows the next one and how close you are.'],
    ['tools', 'Recap', 'Your week, month, three months, year or all time in games: hours, top games, when you play, highlights, how it all ran. Copy it as text or save it as a picture to share.'],
    ['tools', 'Ask Claude', 'The button on each session opens a new chat in the Claude app with the session written out (numbers, findings, setup, sensors and a timeline) and the full HWiNFO and PresentMon logs attached, so Claude can dig into every sensor and every frame. On your phone, download the logs as a zip first and attach it with the + button.'],
    ['tools', 'Phone app', 'Settings, Phone app &amp; GameLogger, Set up my phone: point your phone\'s camera at the code. Android phones get the GameLogger app (one tap connects it); on iPhone, Add to Home Screen. The phone opens on Live and has your games and sessions too. It works on the same Wi-Fi while GameLogger is on.'],
    ['tools', 'Colours in tables', '<span class="delta pb">Purple</span> is a personal best for that game, <span class="delta better">green</span> better than your usual, <span class="delta worse">amber</span> worse.', true],
  ];
}

const GD_FIX = [
  ['No sensor data', 'The HWiNFO logging hotkey in HWiNFO must match the one in Settings (General & Hotkeys, HWiNFO). Turn GameLogger off and use Check setup in its window.'],
  ['No frame data', 'PresentMon needs admin rights. GameLogger gets them through its scheduled tasks; run Hamiltons GameLogger Setup again if they\'re missing.'],
  ['A game isn\'t detected', 'Settings, Games, Show list. If it\'s missing, add its folder under Extra game folders.'],
  ['Something isn\'t a game', 'Open it under Games and click Not a game.'],
  ['A hotkey does nothing', 'Another program may already use that combination: Settings shows a Problem line under the hotkey when that happens. Click the hotkey there and press a new one.'],
  ['The phone can\'t connect', 'GameLogger has to be on, and the phone on the same Wi-Fi as the PC. Settings, Phone app shows the address to use, and warns when Windows has the network set to Public (set it to Private).'],
  ['The dashboard says it\'s offline', 'GameLogger was turned off or is restarting. Turn it back on from the GameLogger icon; this page reconnects by itself.'],
  ['Stutter', 'GameLogger runs below normal priority and does nothing heavy while you play: no driver queries, no disk scans, just PresentMon, reading HWiNFO\'s log and four tiny driver-time readings a second. The dashboard goes still too: it stops every animation and update while a game is running. Each session checks whether its hitches kept time with HWiNFO\'s polling: look for Hitches vs sensor polling under Frame-time spread. If they\'re linked, or a game only stutters with HWiNFO open, switch off its drive (S.M.A.R.T.) and memory SPD sensors or set its polling period to 2000 ms.'],
];

// the 0-100 smoothness scale: four grade bands, where your last month sits, and the most points each fault can take
function gdScale(p) {
  const you = p && p.score != null ? Math.max(0, Math.min(100, p.score)) : null;
  const band = (cls, from, to, name, short) => `<i class="z ${cls}" style="--w:${to - from}"><span${short ? ` data-s="${short}"` : ''}>${name}</span></i>`;
  const parts = [
    ['1% lows', 30, 'Points go as the 1% low falls below 80% of the average; all 30 by the time it\'s 45%.'],
    ['Hitches', 25, 'Frames that take far longer than the ones around them. All 25 at 20 a minute.'],
    ['Pacing', 25, 'How many frames arrive evenly spaced. Points go below 97%, all 25 by 67%.'],
    ['Freezes', 20, 'Frames of 50 ms or more, the ones you see. All 20 at 600 an hour.'],
  ];
  return `<div class="gd-scale">
      <div class="gd-bar">${band('r', 0, 60, 'Rough')}${band('f', 60, 75, 'Fair')}${band('g', 75, 90, 'Good')}${band('e', 90, 100, 'Excellent', 'Exc')}
        ${you != null ? `<b class="gd-you${you > 84 ? ' hi' : you < 14 ? ' lo' : ''}" style="--at:${you.toFixed(1)}"><span>Your last 30 days <em style="color:${GRADE_C[p.grade] || 'var(--ink)'}">${fmt(p.score)}</em></span></b>` : ''}</div>
      <div class="gd-ticks" aria-hidden="true">${[0, 60, 75, 90, 100].map(v => `<span style="--at:${v}">${v}</span>`).join('')}</div>
    </div>
    <div class="gd-parts-h">Where the points go <span class="muted">most each one can take</span></div>
    <div class="gd-parts">${parts.map(([t, n, s], i) => `<div class="gd-part" style="--i:${i}"><div class="t"><b>${t}</b><span class="tnum">−${n}</span></div>
      <div class="b"><i style="--w:${n / 30}"></i></div><p>${esc(s)}</p></div>`).join('')}</div>`;
}

function gdFlow() {
  const st = G.status || {};
  const live = st.state === 'recording' ? { c: 'rec', t: `Recording ${st.game || 'now'}` } : st.state === 'viewer' ? { c: 'off', t: st.enabled ? 'Starting up' : 'Off right now' }
    : st.state ? { c: 'on', t: 'Watching for games' } : null;
  const node = (i, ico, t, s, extra = '', cls = '') => `<div class="gd-node${cls}" role="listitem" style="--i:${i}"><span class="gd-ic">${GD_I[ico]}</span><div><b>${t}</b><p>${s}</p>${extra}</div></div>`;
  const link = (i) => `<div class="gd-link" aria-hidden="true" style="--i:${i}"><i></i></div>`;
  return `<div class="gd-flow" role="list" aria-label="How a session is recorded">
    ${node(0, 'pad', 'Your game', 'Spotted the moment it starts. Nothing to press.')}${link(0)}
    <div class="gd-pair">${node(1, 'frames', 'PresentMon', 'Times every frame: pacing, latency, frame generation.')}${node(2, 'chip', 'HWiNFO', `Reads every sensor: clocks, power, temperatures${feat('pins') ? ', the 12V pins' : ', fans'}.`)}</div>${link(1)}
    ${node(3, 'pulse', 'GameLogger', 'Scores the session, finds what caused each stutter, checks for crashes.', live ? `<span class="gd-live ${live.c}"><i></i>${esc(live.t)}</span>` : '', ' core')}${link(2)}
    ${node(4, 'dash', 'This dashboard', 'Every session, game, comparison and record, explained.')}
  </div>`;
}

PAGES.guide = async function (arg) {
  const [sd, p] = await Promise.all([api('/api/settings').catch(() => ({ config: {} })), api('/api/playtime?days=30').catch(() => null)]);
  if (G.page !== 'guide') return;
  const c = sd.config || {}, tr = gdTrim(c), terms = gdTerms(c);
  const HK = [
    ['benchmark_hotkey', 'Start or stop a benchmark run', 'Rising beep: started. Falling beep: stopped.', sd.hotkey_error],
    ['screenshot_hotkey', 'HDR screenshot', 'The whole screen in full HDR, no overlay needed.', sd.shot_hotkey_error],
    ['compare_hotkey', 'Before and after', 'Press once, change a setting, press again.', sd.compare_hotkey_error],
    ['overlay_hotkey', 'Show or hide the in-game HUD', '', sd.overlay_hotkey_error],
    ['overlay_mode_hotkey', 'Cycle the HUD layout', 'Minimal bar, gaming HUD, full tuning.', sd.overlay_mode_hotkey_error],
  ];
  const steps = [
    ['power', 'Turning it on and off', 'The GameLogger icon on your desktop opens a small window with one switch. On: it opens HWiNFO and waits for games. Off: everything closes (the logger, PresentMon and the HWiNFO it opened; a HWiNFO you started yourself is left alone) until you turn it back on or restart Windows. It starts by itself when you sign in, and closing that window changes nothing.'],
    ['layers', 'Overclock profiles', feat('afterburner')
      ? 'Save each overclock you try in its own MSI Afterburner profile slot (1 to 5). Every session is tagged with the slot that was applied while you played, and the Overclock lab compares them: crash-free hours, clocks, power and frame rate.'
      : 'The Overclock lab keeps track of how stable your PC is (crash-free hours, driver resets and hardware errors) along with its clocks, power and frame rate. With MSI Afterburner installed, each session is also tagged with the Afterburner profile it ran on, so different overclocks can be compared.'],
    ['flag', 'Benchmark runs', `Press ${keycaps(c.benchmark_hotkey)} in a game to start a run and again to stop it. Do the same route or built-in benchmark on two profiles, then compare the runs: that's the cleanest A/B test you can get.`, true],
    ['chart', 'Reading a session', `Drag across the telemetry charts to select a stretch and see its numbers; double-click to zoom back out. Hover to read every channel at that moment. ${esc(tr.short)} (menus, loading, quitting) don't count towards a session's numbers: the charts show them shaded.`, true],
  ];
  const catOf = Object.fromEntries(GD_CATS.map(([k, l, i]) => [k, { l, i }]));
  $app.innerHTML = `<div class="gd">
    <section class="card gd-hero">
      <div class="gd-hero-t"><div class="eyebrow">Guide</div><h1 data-doc-title="Guide">How GameLogger works</h1>
        <p class="sub">It records every game you play without you pressing anything, then explains how it ran: how smooth, how fast, how hot, and why.</p>
        ${window.WhatsNew ? `<button type="button" class="btn gd-wn" id="gdWn">${WN_I.spark}What's new</button>` : ''}</div>
      ${gdFlow()}
    </section>

    <div class="sec grid gd-top">
      <div class="card gd-keys"><div class="sec-h"><h2>Your hotkeys</h2><a class="muted small" href="#/settings/general">Change them in Settings</a></div>
        <div class="gd-hk">${HK.map(([k, t, s, err], i) => `<div class="gd-hk-r" style="--i:${i}">${keycaps(c[k])}<div><b>${t}</b>${err ? `<p class="bad">Problem: ${esc(err)}</p>` : s ? `<p>${s}</p>` : ''}</div></div>`).join('')}</div>
        <div class="gd-dk"><div class="gd-dk-h">${GD_I.keys}In this dashboard</div>
          <div class="gd-dk-l">
            <span>${keycaps('CTRL+K')}<i class="or">or</i>${keycaps('/')}Jump anywhere</span>
            <span>${keycaps('CTRL+B')}Slim side bar</span>
            <span>${keycaps('ESC')}Close a popup</span>
            <span>${keycaps('?')}Every shortcut</span>
          </div>
          <button type="button" class="btn" id="gdAllKeys">${GD_I.keys}All shortcuts</button></div>
      </div>
      <div class="card gd-score"><div class="sec-h"><h2>The smoothness score</h2><span class="muted">0 to 100 for every session</span></div>
        ${gdScale(p)}</div>
    </div>

    <div class="sec"><div class="sec-h"><h2>The basics</h2><span class="muted">four things worth knowing</span></div>
      <div class="gd-steps">${steps.map(([ico, t, s, html], i) => `<div class="card gd-step" style="--i:${i}"><div class="gd-step-h"><span class="gd-ic sm">${GD_I[ico]}</span><span class="n tnum">${i + 1}</span></div>
        <h3>${t}</h3><p>${html ? s : esc(s)}</p></div>`).join('')}</div></div>

    <div class="sec card gd-gloss" id="gdGloss">
      <div class="sec-h"><h2>What the numbers mean</h2><label class="gd-find">${GD_I.search}<input type="search" id="gdQ" placeholder="Find a term…" aria-label="Find a term" autocomplete="off"></label></div>
      <div class="seg gd-cats" id="gdCats" role="group" aria-label="Topic"><button type="button" data-cat="" aria-pressed="true">All <small class="tnum">${terms.length}</small></button>${GD_CATS.map(([k, l]) => `<button type="button" data-cat="${k}" aria-pressed="false">${l} <small class="tnum">${terms.filter(t => t[0] === k).length}</small></button>`).join('')}</div>
      <div class="gd-terms" id="gdTerms">${terms.map(([cat, t, s, html]) => `<article class="gd-term" data-cat="${cat}" id="g-${gdSlug(t)}" data-t="${esc(t)}">
        <h3><span class="gd-ti c-${cat}">${GD_I[catOf[cat].i]}</span><span class="tt">${esc(t)}</span></h3><p${html ? ' data-html' : ''}>${html ? s : esc(s)}</p></article>`).join('')}</div>
      <p class="muted gd-none hide" id="gdNone">Nothing matches that. Try a shorter word.</p>
    </div>

    <div class="sec card gd-fix"><div class="sec-h"><h2>If something's not right</h2><span class="muted">click one to open it</span></div>
      ${GD_FIX.map(([q, a]) => `<details class="gd-q"><summary><span class="gd-ic xs">${GD_I.wrench}</span><span>${esc(q)}</span>${GD_I.chev}</summary><p>${esc(a)}</p></details>`).join('')}
    </div>
  </div>`;

  document.getElementById('gdAllKeys').onclick = () => openShortcutsHelp();
  const wnB = document.getElementById('gdWn'); if (wnB) wnB.onclick = () => WhatsNew.open();
  // glossary: topic chips and search together; matches highlighted in the term and its text
  const q = document.getElementById('gdQ'), seg = document.getElementById('gdCats'), list = document.getElementById('gdTerms');
  const cards = [...list.querySelectorAll('.gd-term')].map(el => {
    const p = el.querySelector('p'), tt = el.querySelector('.tt');
    return { el, p, tt, title: el.dataset.t, html: p.hasAttribute('data-html'), raw: p.innerHTML, text: p.textContent };
  });
  const mark = (text, needle) => {
    if (!needle) return esc(text);
    const lo = text.toLowerCase(); let out = '', i = 0, j;
    while ((j = lo.indexOf(needle, i)) >= 0) { out += esc(text.slice(i, j)) + `<mark>${esc(text.slice(j, j + needle.length))}</mark>`; i = j + needle.length; }
    return out + esc(text.slice(i));
  };
  let cat = '';
  const apply = () => {
    const n = q.value.trim().toLowerCase();
    let shown = 0;
    cards.forEach(x => {
      const hit = (!cat || x.el.dataset.cat === cat) && (!n || x.title.toLowerCase().includes(n) || x.text.toLowerCase().includes(n));
      x.el.classList.toggle('hide', !hit);
      if (!hit) return;
      shown++;
      x.tt.innerHTML = mark(x.title, n);
      x.p.innerHTML = x.html ? x.raw : mark(x.text, n);
    });
    document.getElementById('gdNone').classList.toggle('hide', shown > 0);
  };
  q.addEventListener('input', apply);
  seg.querySelectorAll('button').forEach(b => b.onclick = () => {
    cat = b.dataset.cat;
    seg.querySelectorAll('button').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
    if (typeof syncPill === 'function') syncPill(seg, b);
    apply();
  });
  if (typeof syncPill === 'function') syncPill(seg, seg.querySelector('[aria-pressed="true"]'), true);
  // #/guide/<term> opens straight onto that term
  const target = arg && document.getElementById('g-' + gdSlug(arg));
  if (target) {
    target.classList.add('gd-flash');
    requestAnimationFrame(() => target.scrollIntoView({ block: 'center', behavior: FX && FX.rich && FX.rich() ? 'smooth' : 'auto' }));
  }
};
