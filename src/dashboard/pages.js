// GameLogger dashboard - overview, games, game, sessions, live, compare, health, settings, guide.

function gameMaps(games) {
  const base = {}, best = {};
  (games || []).forEach(g => { base[g.key] = { avg_fps: g.median_fps, p1_fps: g.median_p1 }; best[g.key] = { avg_fps: g.best_avg, p1_fps: g.best_p1 }; });
  return { base, best };
}
// a CSS-identifier-safe version of a game key (for view-transition names)
const vtKey = (k) => String(k || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 48) || 'x';
function gameCard(g, i = 0) {
  const art = g.art && g.art.header, gc = GRADE_C[g.last.grade] || 'var(--ink-3)';
  return `<a class="gcard" style="--i:${i}" href="#/game/${encodeURIComponent(g.key)}" data-vtk="${vtKey(g.key)}" data-gkey="${esc(g.key)}">
    <div class="cover" data-vt-art="${esc(g.key)}" style="${art ? `background-image:url('${esc(art)}')` : `background:${phBg(g.key)}`}">${art ? '' : `<div class="ph">${esc(initials(g.name))}</div>`}
      ${g.last.grade ? `<span class="grade-pill" style="--gc:${gc}"><i></i>${esc(g.last.grade)}</span>` : ''}</div>
    <div class="body"><div class="nm" title="${esc(g.name)}">${esc(g.name)}</div>
      <div class="row"><div class="stat"><div class="l">Last average</div><div class="v">${fmt(g.last.avg_fps)}</div></div>
        <div class="stat"><div class="l">1% low</div><div class="v">${fmt(g.last.p1_fps)}</div></div>
        <div class="stat" style="text-align:right"><div class="l">Smoothness</div><div class="v">${fmt(g.last.score)}</div></div></div>
      ${led(g.last.score, g.last.grade, { size: 'sm', segments: 20 })}
      <canvas data-spark="${esc(JSON.stringify(g.trend))}" aria-label="Average FPS over the last sessions"></canvas>
      <div class="muted small">${g.sessions} session${g.sessions === 1 ? '' : 's'}, ${fmt(g.hours, 1)} h, last played ${fmtAgo(g.last_ts)}</div>
    </div></a>`;
}
function drawSparks(root = $app) { root.querySelectorAll('canvas[data-spark]').forEach(c => Charts.spark(c, JSON.parse(c.dataset.spark))); }
// gmap: game name -> game (for its cover); opts.clampFrom: items from this index on keep their explanation to two lines
// (the session it opens has it in full)
function feedList(items, gmap = {}, opts = {}) {
  if (!items.length) return '<p class="muted">Nothing needs your attention. Crashes, WHEA errors, hot components and personal bests show up here.</p>';
  return items.map((f, i) => {
    const gs = (f.games || []).map(n => gmap[n]).filter(Boolean);
    const who = gs.length ? `<span class="f-gs" title="${esc(f.games.join(', '))}">${gs.slice(0, 3).map(g => thumb(g.art, g.key, g.name)).join('')}${gs.length > 3 ? `<b>+${gs.length - 3}</b>` : ''}</span>`
      : f.game ? `<span class="f-g">${esc(f.game)}</span>` : '';
    const meta = [f.count > 1 ? `${f.count} sessions` : '', f.ts ? fmtAgo(f.ts) : ''].filter(Boolean).join(' · ');
    const clamp = opts.clampFrom != null && i >= opts.clampFrom;
    return `<a class="finding" href="${f.href || (f.session_id ? '#/session/' + encodeURIComponent(f.session_id) : '#/game/' + encodeURIComponent(f.game_key || ''))}">
    ${ICON[f.level] || ICON.info}<div class="t">${esc(f.title)}</div><div class="side">${who}${meta ? `<span class="f-meta">${meta}</span>` : ''}</div>
    ${f.detail ? `<div class="dd${clamp ? ' clamp' : ''}"${clamp ? ` title="${esc(f.detail)}"` : ''}>${esc(f.detail)}</div>` : ''}</a>`;
  }).join('');
}

const agoLabel = v => v > -0.75 ? 'now' : v <= -90 ? `${fmt(-v / 60, 1)} min ago` : `${fmt(-v)} s ago`;

// ---------------------------------------------------------------- overview
PAGES.overview = async function () {
  if (FEAT_READY) await FEAT_READY;
  const d = await api('/api/overview');
  if (!d.totals.sessions) return emptyOverview();
  const L = d.latest, m = L.m, b = L.baseline || {}, w = d.week;
  const art = heroArt(L.art);
  const wkDelta = !w.prev_hours ? '' : fmt(w.hours, 1) === fmt(w.prev_hours, 1) ? 'about the same as last week'
    : `${w.hours > w.prev_hours ? 'up' : 'down'} from ${fmt(w.prev_hours, 1)} h last week`;
  const { base, best } = gameMaps(d.games);
  const artOf = Object.fromEntries(d.games.map(g => [g.key, g.art])), gByName = Object.fromEntries(d.games.map(g => [g.name, g]));
  const C = d.totals.crashes_30d, MC = d.totals.mod_crashes_30d || 0, pl = n => n > 1 ? 'es' : '';
  const crashLine = C ? `${C} crash${pl(C)} in the last 30 days${MC ? `, plus ${MC} in mods` : ''}.`
    : MC ? `No game or driver crashes in the last 30 days (${MC} in mods, which don't count against a profile).` : 'No crashes in the last 30 days.';
  const hr = new Date().getHours();
  const greet = hr < 5 ? 'Up late' : hr < 12 ? 'Good morning' : hr < 18 ? 'Good afternoon' : 'Good evening';
  const gcol = GRADE_C[m.grade] || 'var(--s1)';
  const fig = (label, v, bv, unit, tip, dec = 0, extra = '') => `<div class="ofig"><div class="l">${label} ${info(tip)}</div>
    <div class="big" ${v != null ? `data-roll="${v}" data-dec="${dec}"` : ''}>${fmt(v, dec)}<small>${unit}</small></div><div class="small">${extra || deltaText(v, bv)}</div></div>`;
  const feedAll = [...(d.trends || []).map(trendItem), ...d.feed];
  const wk7 = w.days.slice(-7), wkMax = Math.max(0.5, ...wk7.map(x => x.hours));
  const wkPct = w.prev_hours ? (w.hours / w.prev_hours - 1) * 100 : null;
  $app.innerHTML = `<div id="nowStrip"></div>
    <div class="topline ov-top"><div>
        <div class="eyebrow">Overview · ${new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' })}</div>
        <h1 data-doc-title="Overview">${greet}</h1>
        <p class="sub">${w.sessions ? `${fmt(w.hours, 1)} h played this week across ${w.sessions} session${w.sessions === 1 ? '' : 's'}${wkDelta ? ', ' + wkDelta : ''}.`
          : `${(G.status || {}).state === 'recording' ? 'Your first session this week is recording now' : 'Nothing played yet this week'}${w.prev_hours ? ` (${fmt(w.prev_hours, 1)} h last week)` : ''}.`} ${crashLine}</p></div>
      <div class="toolbar"><a class="btn" href="#/recap"><svg viewBox="0 0 24 24"><path d="M12 3l2.2 5.4L20 9l-4.4 3.8L17 19l-5-3-5 3 1.4-6.2L4 9l5.8-.6z"/></svg>Recap</a><a class="btn" href="#/sessions">All sessions</a></div></div>
    ${setupChecklist()}
    <div class="ohero" id="ovHero" data-href="#/session/${encodeURIComponent(L.id)}" tabindex="0" role="link" style="--glow:${gcol}">
      <div class="ohero-art" data-vt-art="${esc(L.game_key)}" style="${art ? `background-image:url('${esc(art)}')` : `background:${phBg(L.game_key)}`}"></div>
      <div class="ohero-in">
        <div class="ohero-meta"><span class="eyebrow">Last session</span><span>${fmtWhen(L.start_ts)}</span><span class="sep"></span><span>${fmtDur(L.duration_s)}</span>${profileLink(L.profile, L.profile_source)}</div>
        <h2 class="ohero-title">${esc(L.game_name)}</h2>
        <div class="ohero-figs">
          <div class="ohero-ring">${ringGauge({ value: m.score, max: 100, size: 'md', color: gcol, sub: m.grade || '', subColor: gcol, label: 'Smoothness', tip: TIPS.score, roll: true })}</div>
          ${fig('Average', m.avg_fps, b.avg_fps, 'fps', TIPS.avg)}
          ${fig('1% low', m.p1_fps, b.p1_fps, 'fps', TIPS.p1)}
          ${fig('0.1% low', m.p01_fps, b.p01_fps, 'fps', TIPS.p01)}
          ${m.at_cap_pct != null ? fig('At fps cap', m.at_cap_pct, null, '%', TIPS.cap, 1, `<span class="ink2">at ${fmt(m.cap_time_fps)} fps</span>`)
            : `<div class="ofig"><div class="l">At fps cap ${info(TIPS.cap)}</div><div class="big">–</div><div class="small ink2">${(m.active_s || 0) < 60 ? 'Too short to check' : 'No fps cap found'}</div></div>`}
        </div>
        ${led(m.score, m.grade, { segments: 30, size: 'sm', sweep: true })}
        <p class="headline">${esc(L.headline)}</p>
        <div class="chips" style="gap:8px 18px">${(L.insights || []).filter(i => ['critical', 'serious', 'warning', 'record'].includes(i.level)).slice(0, 3).map(i => badge(i.level, i.title)).join('')}</div>
      </div>
      <span class="ohero-go">Open session<svg viewBox="0 0 24 24"><path d="M5 12h14M13 6l6 6-6 6"/></svg></span>
    </div>
    <div class="kpis4">
      <div class="tile kpi" style="--kc:var(--s1)"><div class="l"><span class="kpi-i"><svg viewBox="0 0 24 24"><circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2.5M9 2h6"/></svg></span>This week</div>
        <div class="v" data-roll="${w.hours}" data-dec="1">${fmt(w.hours, 1)}<small>h</small></div>
        <div class="d">${wkPct == null ? 'first week on record' : !w.sessions ? `${(G.status || {}).state === 'recording' ? 'first one recording now' : 'nothing yet'}, ${fmt(w.prev_hours, 1)} h last week` : `<span class="delta ${wkPct >= 0 ? 'better' : 'worse'}">${wkPct >= 0 ? '▲' : '▼'} ${fmt(Math.abs(wkPct), 0)}%</span> vs last week`}</div>
        <div class="kpi-bars" aria-hidden="true">${wk7.map((x, i) => `<i style="--h:${(x.hours / wkMax * 100).toFixed(1)}%;--i:${i}" title="${dt(x.ts, { weekday: 'short' })}: ${fmt(x.hours, 1)} h"></i>`).join('')}</div></div>
      <div class="tile kpi" style="--kc:var(--s3)"><div class="l"><span class="kpi-i"><svg viewBox="0 0 24 24"><path d="M8 6h13M8 12h13M8 18h13"/><circle cx="4" cy="6" r=".8"/><circle cx="4" cy="12" r=".8"/><circle cx="4" cy="18" r=".8"/></svg></span>Sessions this week</div>
        <div class="v" data-roll="${w.sessions}" data-dec="0">${fmt(w.sessions)}</div>
        <div class="d">${fmt(w.prev_sessions || 0)} last week${(G.status || {}).state === 'recording' ? ', plus one recording now' : ''}</div></div>
      <div class="tile kpi" style="--kc:var(--pb)"><div class="l"><span class="kpi-i"><svg viewBox="0 0 24 24"><path d="M7 10h4M9 8v4"/><path d="M6.5 5h11a4 4 0 0 1 3.9 3.1l1 4.6a3 3 0 0 1-5.2 2.6L15.5 13h-7l-1.7 2.3a3 3 0 0 1-5.2-2.6l1-4.6A4 4 0 0 1 6.5 5z"/></svg></span>All time</div>
        <div class="v" data-roll="${d.totals.hours}" data-dec="${d.totals.hours < 10 ? 1 : 0}">${fmt(d.totals.hours, d.totals.hours < 10 ? 1 : 0)}<small>h</small></div>
        <div class="d">${fmt(d.totals.sessions)} sessions across ${fmt(d.totals.games)} games</div></div>
      <div class="tile kpi" style="--kc:${C ? 'var(--critical)' : 'var(--good)'}"><div class="l"><span class="kpi-i"><svg viewBox="0 0 24 24"><path d="M12 3l8 3v6c0 4.5-3.4 8.2-8 9-4.6-.8-8-4.5-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/></svg></span>Crashes, 30 days</div>
        <div class="v" data-roll="${C}" data-dec="0">${fmt(C)}</div>
        <div class="d">${C ? `${MC ? `plus ${MC} in mods, ` : ''}${d.totals.whea_30d ? `${d.totals.whea_30d} WHEA` : 'no WHEA errors'}` : `<span class="ok">Rock solid</span>${MC ? `, ${MC} mod crash${pl(MC)}` : ''}`}</div></div>
    </div>
    <div class="sec split">
      <div class="card ov-feed"><div class="sec-h"><h2>Worth a look ${info('Automatic highlights from the last 14 days: crashes, hardware errors, temperatures creeping up, or new personal bests.')}</h2><span class="muted">last 14 days</span></div>
        ${feedList(feedAll.slice(0, 5), gByName, { clampFrom: 1 })}
        ${feedAll.length > 5 ? `<details class="ov-more"><summary>${feedAll.length - 5} more</summary>${feedList(feedAll.slice(5), gByName, { clampFrom: 0 })}</details>` : ''}</div>
      <div class="card"><div class="sec-h"><h2>Play time</h2><span class="muted">hours per day, last 2 weeks</span></div><div id="wk"></div>
        ${byGame(w.by_game, artOf)}${costLine(d.cost)}</div>
    </div>
    ${milestoneCard(d.milestones)}
    <div class="sec"><div class="sec-h"><h2>Your games</h2><a class="muted small" href="#/games">See all ${d.games.length}</a></div>
      <div class="games">${d.games.slice(0, 8).map(gameCard).join('')}</div></div>
    <div class="sec card"><div class="sec-h"><h2>Recent sessions</h2><span class="muted">tick two or more to compare</span></div>
      ${sessionTable(d.recent.slice(0, 15), { base, best, select: true })}</div>`;
  const hero = document.getElementById('ovHero');
  if (hero) {
    hero.addEventListener('click', e => { if (e.target.closest('.info,a,button,input')) return; go(hero.dataset.href); });
    hero.addEventListener('keydown', e => { if (e.target === hero && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); go(hero.dataset.href); } });
  }
  if (window.FX) FX.tintFrom(art, L.game_key);
  if (window.WhatsNew) WhatsNew.card($app.querySelector('.ov-top'));
  drawSparks(); bindRows(); compareBar(); nowStrip(); liveMarks();
  const days = w.days;
  Charts.bars(document.getElementById('wk'), { labels: days.map(x => dt(x.ts, { weekday: 'narrow' })), values: days.map(x => x.hours), height: 160,
    fmt: v => v ? fmt(v, 1) : '', labelMin: 0.05, unit: 'h', tipLabel: i => dt(days[i].ts, { weekday: 'long', day: 'numeric', month: 'short' }) });
};
function costLine(c) {
  if (!c || !c.all) return '';
  const wk = c.week, mo = c.month;
  return `<div class="costline"><div class="small ink2">Electricity for gaming ${info(TIPS.pcpower)}</div>
    <div class="kv small" style="margin-top:6px"><div>This week</div><div class="tnum">${wk ? `${fmtMoney(wk.pence)}, ${fmt(wk.kwh, 1)} kWh` : 'nothing yet'}</div>
      <div>Last 30 days</div><div class="tnum">${mo ? `${fmtMoney(mo.pence)}, ${fmt(mo.kwh, 1)} kWh` : '–'}</div>
      <div>Last 90 days</div><div class="tnum">${c.d90 ? `${fmtMoney(c.d90.pence)}, ${fmt(c.d90.kwh, 1)} kWh` : '–'}</div>
      <div>Last year</div><div class="tnum">${c.year ? `${fmtMoney(c.year.pence)}, ${fmt(c.year.kwh, c.year.kwh < 100 ? 1 : 0)} kWh` : '–'}</div>
      <div>Average while playing</div><div class="tnum">${fmt(c.all.avg_w)} W, ${fmtRate(c.all.pence_ph)} an hour</div></div></div>`;
}
function trendItem(t) {
  const up = t.change > 0 ? 'up' : 'down';
  return { level: t.level === 'info' ? 'warning' : t.level, title: `${t.label} ${up} ${fmt(Math.abs(t.change), t.unit === 'A' ? 2 : t.unit === 'RPM' ? 0 : 1)} ${t.unit} since ${fmtDay(t.since)}`,
    detail: t.advice, game: 'Health', game_key: '', href: '#/health' };
}
const MS_ICON = {
  time: '<svg viewBox="0 0 24 24"><circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2.5M9 2h6"/></svg>',
  game: '<svg viewBox="0 0 24 24"><path d="M6.5 7h11a4 4 0 0 1 3.9 3.1l.8 3.6a2.6 2.6 0 0 1-4.6 2.2L16 14H8l-1.6 1.9a2.6 2.6 0 0 1-4.6-2.2l.8-3.6A4 4 0 0 1 6.5 7z"/></svg>',
  smooth: '<svg viewBox="0 0 24 24"><path d="M3 15c3 0 3-6 6-6s3 6 6 6 3-6 6-6"/></svg>',
  stable: '<svg viewBox="0 0 24 24"><path d="M12 3l8 3v6c0 4.5-3.4 8.2-8 9-4.6-.8-8-4.5-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/></svg>',
};
const msRow = m => `<a class="ms" href="#/session/${encodeURIComponent(m.session_id)}">${typeof mxBadge === 'function' ? mxBadge(m) : `<span class="ms-i k-${m.kind}" aria-hidden="true">${MS_ICON[m.kind] || MS_ICON.time}</span>`}
  <span><b>${esc(m.title)}</b><span class="small muted">${[...new Set([m.detail, m.game && !m.title.includes(m.game) ? m.game : ''])].concat(fmtAgo(m.ts)).filter(Boolean).map(esc).join(', ')}</span></span></a>`;
// "next up" goals as progress dials
const msDial = n => {
  const pct = Math.max(0, Math.min(100, n.value / Math.max(1e-9, n.goal) * 100));
  const unit = n.unit ? ' ' + n.unit : '';
  return `<div class="ms-dial">${ringGauge({ value: pct, max: 100, size: 'sm', color: pct >= 75 ? 'var(--good)' : 'var(--accent)', dec: 0, unit: '%', roll: true })}
    <div class="t">${esc(n.title)}</div><div class="s tnum">${fmt(n.value, n.unit === 'h' ? 1 : 0)} of ${fmt(n.goal)}${esc(unit)}</div></div>`;
};
function milestoneCard(ms) {
  if (!ms || (!ms.recent.length && !ms.next.length)) return '';
  return `<div class="sec card ms-card"><div class="sec-h"><h2>Milestones</h2><a class="muted small" href="#/milestones">See all</a></div>
    <div class="ms-wrap">
      <div class="ms-list">${ms.recent.map(msRow).join('') || '<p class="muted">Your first milestones arrive with your first sessions.</p>'}</div>
      ${ms.next.length ? `<div class="ms-next-wrap"><div class="eyebrow" style="margin-bottom:12px">Next up</div><div class="ms-dials">${ms.next.map(msDial).join('')}</div></div>` : ''}
    </div></div>`;
}
function byGame(list, artOf = {}) {
  if (!list || !list.length) return '';
  const top = list.slice(0, 6), max = Math.max(...top.map(g => g.hours), 0.01);
  return `<div class="bygame"><div class="small ink2">By game, last 2 weeks</div>
    ${top.map(g => `<a class="bg-row" href="#/game/${encodeURIComponent(g.key)}"><span class="nm" title="${esc(g.name)}">${thumb(artOf[g.key], g.key, g.name)}<span>${esc(g.name)}</span></span>
      <span class="bar"><i style="width:${Math.max(2, g.hours / max * 100).toFixed(1)}%"></i></span><span class="num">${g.hours < 1 ? fmt(g.hours * 60) + ' min' : fmt(g.hours, 1) + ' h'}</span></a>`).join('')}</div>`;
}
// "Recording now" strip at the top of the overview; refreshed by refreshStatus every 3 s.
function nowStrip() {
  const el = document.getElementById('nowStrip'), st = G.status || {};
  if (!el) return;
  if (st.state !== 'recording' && st.state !== 'pending') { el.innerHTML = ''; return; }
  const rec = st.state === 'recording';
  el.innerHTML = `<a class="nowstrip" href="#/live"><span class="dot ${rec ? 'rec' : 'warn'}"></span>
    <span><b>${rec ? 'Recording' : 'Spotted'} ${esc(st.game || '')}</b> ${rec ? `${fmtClock(Date.now() / 1000 - st.since)} so far${st.segment ? ', benchmark run in progress' : ''}` : 'recording starts in a moment'}</span>
    <span class="go">Open live view</span></a>`;
}
// the optional extras still to set up, until they're done or hidden
// one row per app to install or open, naming everything it brings (Afterburner alone adds profiles, FPS caps and
// Clock sweep), instead of one row per feature with the same button again and again
function checklistRows(todo) {
  const groups = [];
  todo.forEach(f => {
    const a = f.action || {}, k = a.setup || a.launch || a.url || f.id;
    let g = groups.find(x => x.k === k);
    if (!g) { g = { k, f, names: [] }; groups.push(g); }
    g.names.push(f.name);
  });
  return groups.map(({ f, names }) => {
    const a = f.action, title = a ? a.label.replace(/^(Install|Open|Get) (the )?/, '') : f.name;
    const what = a && a.launch ? (f.why || '')                       // installed, just needs opening once
      : names.length === 1 && names[0] === title ? 'Not installed yet' : `Adds: ${names.join(', ')}`;
    return `<div class="field"><div><div class="lbl">${esc(title.charAt(0).toUpperCase() + title.slice(1))}</div><div class="hint">${esc(what)}</div></div>${a ? `<button class="btn" data-feat-act="${esc(f.id)}">${esc(a.label)}</button>` : ''}</div>`;
  }).join('');
}
function setupChecklist() {
  let hidden = false; try { hidden = localStorage.getItem('glChecklistHide') === '1'; } catch (e) { /* private mode */ }
  const todo = FEATS.filter(f => f.state === 'install'), ready = FEATS.filter(f => f.state === 'ready' && f.id !== 'core');
  let powerLater = false; try { powerLater = localStorage.getItem('glPowerLater') === '1'; } catch (e) { /* private mode */ }
  // optional, never asked in Setup: running costs use typical values until these are set
  const power = !POWER_SET && !powerLater ? `<div class="field" id="setupPower"><div><div class="lbl">Power and running cost (optional)</div>
      <div class="hint">Running costs use typical values (an average electricity price, a 750 W power supply). Add your own for exact figures.</div></div>
      <div class="toolbar" style="gap:6px"><a class="btn" href="#/settings/power">Open Settings</a><button class="btn ghost" data-power-later>Not now</button></div></div>` : '';
  if (hidden || (!todo.length && !power)) return '';
  return `<div class="card sec" id="setupList"><div class="sec-h"><h2>Finish setting up</h2><button class="btn ghost" data-hide-checklist style="padding:4px 9px;font-size:12.5px">Hide</button></div>
    <p class="small ink2" style="margin:0 0 6px">All optional: GameLogger already logs every game. Each one adds a feature, and you can do them any time from Settings, This PC.</p>
    ${checklistRows(todo)}
    ${power}
    ${ready.length ? `<p class="small muted" style="margin:8px 0 0">Ready to use: ${ready.map(f => esc(f.name)).join(', ')}.</p>` : ''}
    <p class="small muted" style="margin:4px 0 0">Something not working? <button class="btn ghost" data-helpfile style="padding:2px 8px;font-size:12px">Save a help file</button></p></div>`;
}
// the game being recorded right now: a "Playing now" marker on its card and on its page (refreshStatus keeps it current)
function liveMarks() {
  const st = G.status || {}, key = st.state === 'recording' ? st.game_key : null;
  document.querySelectorAll('.gcard[data-gkey]').forEach(c => {
    const on = !!key && c.dataset.gkey === key, chip = c.querySelector('.gc-live');
    c.classList.toggle('is-live', on);
    if (on && !chip) c.querySelector('.cover').insertAdjacentHTML('beforeend', '<span class="gc-live"><i class="dot"></i>Playing now</span>');
    else if (!on && chip) chip.remove();
  });
  const gb = document.querySelector('.gbanner[data-gkey]');
  if (!gb) return;
  let pill = gb.querySelector('.gb-live');
  if (!key || gb.dataset.gkey !== key) { if (pill) pill.remove(); return; }
  if (!pill) {
    gb.insertAdjacentHTML('beforeend', '<a class="gb-live" href="#/live"><i class="dot"></i><span class="t"></span><span class="go">Live view</span></a>');
    pill = gb.querySelector('.gb-live');
  }
  pill.querySelector('.t').textContent = st.segment ? 'Playing now, benchmark run going' : `Playing now, ${fmtClock(Date.now() / 1000 - st.since)}`;
}
function emptyOverview() {
  const st = G.status || {};
  const sk = st.last_skipped;
  const recentSkip = sk && (Date.now() / 1000 - sk.ts < 3600);
  $app.innerHTML = `<div id="nowStrip"></div><div class="topline"><div><h1>Overview</h1></div></div>
    ${setupChecklist()}
    <div class="card empty">${emptyIco('overview')}<h2>Play something and it shows up here</h2>
      <p>${st.state === 'viewer' ? 'GameLogger is off right now. Turn it on from the desktop shortcut, then launch any game.' : 'GameLogger is watching. Launch any game and play for a couple of minutes; when you quit, the session appears here with its analysis.'}</p>
      ${recentSkip ? `<p class="small" style="color:var(--warning)">Last game spotted: <b>${esc(sk.game)}</b> — ${esc(sk.msg)}</p>` : ''}
      <p class="muted small">Tip: press Ctrl+Alt+Shift+B in a game to time a benchmark run${feat('afterburner') ? '. Each session is tagged with the MSI Afterburner profile it ran on, so the Overclock lab can compare them' : '. Testing an overclock or undervolt? Make a profile for it in the Overclock lab and pick it in the side panel before you play'}.</p>
      <a class="btn" href="#/guide">How it works</a></div>`;
  nowStrip();
}

// ---------------------------------------------------------------- games
const GAME_SORTS = [['recent', 'Recent'], ['played', 'Most played'], ['smooth', 'Smoothest'], ['fps', 'Highest fps'], ['name', 'A–Z']];
PAGES.games = async function () {
  const d = await api('/api/games');
  const all = d.games;
  if (!all.length) {
    $app.innerHTML = `<div class="topline"><div><div class="eyebrow">Library</div><h1>Games</h1></div></div><div class="card empty">${emptyIco('games')}<h2>No games yet</h2><p>Games appear here after their first session.</p></div>`;
    return;
  }
  let sortKey = sessionStorage.getItem('gl-games-sort') || 'recent';
  if (!GAME_SORTS.some(s => s[0] === sortKey)) sortKey = 'recent';
  const hours = all.reduce((a, g) => a + (g.hours || 0), 0);
  const most = [...all].sort((a, b) => b.hours - a.hours)[0];
  const smooth = [...all].filter(g => g.last.score != null).sort((a, b) => b.last.score - a.last.score)[0];
  $app.innerHTML = `<div class="topline"><div><div class="eyebrow">Library</div><h1>Games</h1>
        <p class="sub">${all.length} game${all.length === 1 ? '' : 's'} and ${fmt(hours, hours < 10 ? 1 : 0)} hours logged.${most ? ` Most played: <a class="sub-link" href="#/game/${encodeURIComponent(most.key)}">${esc(most.name)}</a> (${fmt(most.hours, 1)} h).` : ''}${smooth ? ` Smoothest last time: <a class="sub-link" href="#/game/${encodeURIComponent(smooth.key)}">${esc(smooth.name)}</a> (${fmt(smooth.last.score)}).` : ''}</p></div>
      <div class="toolbar"><label class="gsearch"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/></svg><input type="search" id="gq" placeholder="Filter games" aria-label="Filter games"></label>
        <div class="seg" id="gsort" role="group" aria-label="Sort games">${GAME_SORTS.map(([k, l]) => `<button type="button" data-k="${k}" aria-pressed="${k === sortKey}">${l}</button>`).join('')}</div></div></div>
    <div class="games" id="glist"></div><p class="muted" id="gnone" hidden style="padding:30px 4px">No games match.</p>`;
  const list = document.getElementById('glist'), q = document.getElementById('gq'), segBox = document.getElementById('gsort');
  const SORTF = {
    recent: (a, b) => b.last_ts - a.last_ts, played: (a, b) => b.hours - a.hours, name: (a, b) => a.name.localeCompare(b.name),
    smooth: (a, b) => (b.last.score ?? -1) - (a.last.score ?? -1), fps: (a, b) => (b.last.avg_fps ?? -1) - (a.last.avg_fps ?? -1),
  };
  const render = () => {
    const t = q.value.trim().toLowerCase();
    const rows = all.filter(g => !t || g.name.toLowerCase().includes(t)).sort(SORTF[sortKey]);
    list.innerHTML = rows.map(gameCard).join('');
    document.getElementById('gnone').hidden = rows.length > 0;
    drawSparks(list); liveMarks();
  };
  render();
  syncPill(segBox, segBox.querySelector('[aria-pressed="true"]'), true);
  segBox.querySelectorAll('button').forEach(b => b.onclick = () => {
    if (b.dataset.k === sortKey) return;
    sortKey = b.dataset.k; try { sessionStorage.setItem('gl-games-sort', sortKey); } catch (e) { }
    segBox.querySelectorAll('button').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
    syncPill(segBox, b);
    if (window.FX) FX.reflow(list, '.gcard', render); else render();
  });
  q.addEventListener('input', render);
};

// a personal best under a game-page tile opens the session that set it
const bestLink = (x) => !x ? '' : x.id
  ? `<a class="tile-best" href="#/session/${encodeURIComponent(x.id)}" title="Open the session that set it">Best <span class="delta pb">${fmt(x.value)}</span>${x.ts ? ` on ${fmtDay(x.ts)}` : ''}</a>`
  : `Best <span class="delta pb">${fmt(x.value)}</span>${x.ts ? ` on ${fmtDay(x.ts)}` : ''}`;
PAGES.game = async function (key) {
  const d = await api('/api/game?key=' + encodeURIComponent(key));
  const S = d.sessions, ok = S.filter(s => !s.excluded), b = d.baseline || {}, B = d.best || {};
  const art = heroArt(d.art);
  const base = { [key]: b }, best = { [key]: { avg_fps: B.avg_fps?.value, p1_fps: B.p1_fps?.value } };
  const lastG = S.length ? S[S.length - 1].m.grade : null;
  const gp = gamePick(d.profiles);
  G.gpick = Object.assign(G.gpick || {}, { [key]: gp });                     // the Afterburner card (gamesetup.js) shows it by its profile list
  $app.innerHTML = `
    <div class="gbanner" data-gkey="${esc(key)}" style="--glow:${GRADE_C[lastG] || 'var(--accent)'}">
      <div class="gbanner-art" data-vt-art="${esc(key)}" style="${art ? `background-image:url('${esc(art)}')` : `background:${phBg(key)}`}"></div>
      <div class="gbanner-in"><a class="crumb" href="#/games">Games</a>
        <div class="gbanner-row"><div><div class="eyebrow">${S.length} session${S.length === 1 ? '' : 's'} · ${fmt(d.hours, 1)} hours</div><h1 class="gbanner-title">${esc(d.name)}</h1>
          <p class="sub">Last played ${fmtAgo(S[S.length - 1].start_ts)}${lastG ? `, and it ran <b style="color:${GRADE_C[lastG]}">${esc(lastG.toLowerCase())}</b>` : ''}.</p></div>
          <div class="toolbar"><button class="btn" id="gRename">Rename</button><button class="btn" id="gHide">Not a game</button>
            ${ok.length >= 2 ? `<button class="btn primary" id="gCmp">Compare last two</button>` : ''}</div></div></div></div>
    <div class="tiles g-tiles">
      ${tileR('Typical average', b.avg_fps, 0, 'fps', bestLink(B.avg_fps), TIPS.avg)}
      ${tileR('Typical 1% low', b.p1_fps, 0, 'fps', bestLink(B.p1_fps), TIPS.p1)}
      ${tileR('Typical smoothness', b.score, 0, '/100', bestLink(B.score), TIPS.score)}
      ${tileR('Typical hitches', b.hitches_pm, 1, '/min', '', TIPS.hitch)}
      ${tileR('Typical GPU power', b.gpu_power, 0, 'W', '', TIPS.gpupower)}
      ${d.cost ? tileR('Running cost', curMinor() || d.cost.pence_ph == null ? d.cost.pence_ph : d.cost.pence_ph / 100, curMinor() ? 1 : 2, curMinor() ? `${curMinor()}/h` : ` ${curCode()}/h`, `${fmtMoney(d.cost.pence)} over ${fmt(d.cost.hours, 1)} h, ${fmt(d.cost.kwh, 1)} kWh`, TIPS.pcpower) : ''}
    </div>
    <div class="sec gs" id="gSetup"></div>
    <div class="sec grid g2">
      <div class="card"><div class="sec-h"><h2>FPS per session ${info('Tracks how your average FPS and 1% low changed over time. Vertical markers show when your graphics driver, game version, DLSS files, or settings changed.')}</h2><span class="muted">lines mark driver, game and DLSS changes</span></div><div id="gFps"></div></div>
      <div class="card"><div class="sec-h"><h2>Smoothness per session ${info(TIPS.score)}</h2><span class="muted">0 to 100, click a bar to open it</span></div><div id="gScore"></div></div>
    </div>
    ${(d.latency && (d.latency.n_on || d.latency.n_off)) || (d.vf_residency || []).length ? `<div class="sec grid g2">${latencyCard(d.latency)}${(d.vf_residency || []).length ? `<div class="card"><div class="sec-h"><h2>Where the GPU sits on its curve ${info(TIPS.vfcurve)}</h2><span class="muted">time at each voltage in this game ${info(TIPS.vfres)}</span></div><div id="gVf"></div></div>` : '<div></div>'}</div>` : ''}
    ${setupsCard(d.setups)}
    ${settingsCostCard(d.settings_cost)}
    <div class="sec card"><div class="sec-h"><h2>Power to hold the cap ${info(TIPS.powercap)}</h2><span class="muted">GPU power each profile needs for the same frame rate</span></div><div id="gEff"><p class="muted">Loading...</p></div></div>
    <div class="sec card"><div class="sec-h"><h2>Overclock profiles in this game ${info(TIPS.profile)}</h2><span class="muted">medians of each profile's sessions</span></div>
      ${gp ? `<div class="gpick ${gp.tone}">${ICON[gp.tone === 'good' ? 'good' : gp.tone === 'warn' ? 'warning' : 'info']}<span>${gp.html}</span><a href="#/lab/profiles">Overclock lab</a></div>` : ''}${profileTable(d.profiles, gp && gp.pick)}</div>
    <div class="sec card"><div class="sec-h"><h2>Sessions</h2><span class="muted">tick two or more to compare</span></div>${sessionTable([...S].reverse(), { game: false, base, best, select: true, byDay: true })}</div>`;
  bindRows(); compareBar(); liveMarks();
  if (window.FX) FX.tintFrom(art, key);
  // this game's medals under the title: hours on the per-game ladder (the trophy cabinet's steps) and its first Excellent run;
  // fetched after the page is up so it never holds it back
  if (typeof mxMini === 'function') api('/api/milestones').then(ms => {
    const box = document.querySelector('.gbanner-row > div');
    if (G.page !== 'game' || G.pageArg !== key || !box || box.querySelector('.g-ms')) return;
    const L = Object.assign({}, MX_LAD, ms.ladders || {}), th = L.game_hours;
    const E = (ms.earned || []).map(e => Object.assign({}, e, mxParse(e.key || '')));
    const g = (ms.games || []).find(x => x.key === key), hrs = g ? g.hours : d.hours;
    const M = mxMini(th, hrs, th.map(t => E.filter(e => e.lad === 'game_hours' && e.t === t && e.gkey === key)), 'h');
    const first = E.find(e => e.lad === 'first' && (e.gkey === key || e.game_key === key));
    box.insertAdjacentHTML('beforeend', `<div class="g-ms"><a class="g-medals" href="#/milestones" title="Hours in this game, on its Milestones ladder"><span class="mx-mini">${M.html}</span><span class="g-medals-t">${esc(M.foot)}</span></a>
      ${first ? `<a class="g-first" href="#/session/${encodeURIComponent(first.session_id)}" title="${esc(first.title)}">${MX_I.star}First Excellent run, ${esc(fmtDay(first.ts))}</a>` : ''}</div>`);
  }).catch(() => { });
  if (typeof loadGameSetup === 'function') loadGameSetup(key);      // gamesetup.js: Afterburner, SCSKiller, mod watch
  if (ok.length) {
    const vlines = [];
    const SHOWN = { 'NVIDIA driver': c => `Driver ${c.to}`, 'AMD driver': c => `Driver ${c.to}`, 'Intel driver': c => `Driver ${c.to}`, 'Graphics driver': c => `Driver ${c.to}`,
      'Game version': c => `Game ${c.to}`, 'DLSS Super Resolution': c => `DLSS ${c.to}`,
      'Mods spotted': () => 'Mods changed', 'Resizable BAR': c => `ReBAR ${c.to}`, 'Graphics settings': () => 'Settings changed' };
    ok.forEach((s, i) => {
      if (!i) return;
      const labels = (s.changes || []).filter(c => SHOWN[c.what]).map(c => SHOWN[c.what](c));
      if (labels.length) vlines.push({ x: i, label: labels.join(', '), short: labels[0] + (labels.length > 1 ? ` +${labels.length - 1}` : '') });
    });
    const common = { x: ok.map((_, i) => i), xLabels: ok.map(s => fmtDay(s.start_ts)), tipLabels: ok.map(s => `${fmtWhen(s.start_ts)}, ${s.profile}`), markers: true, onClick: i => go(`#/session/${encodeURIComponent(ok[i].id)}`) };
    Charts.line(document.getElementById('gFps'), { ...common, unit: 'fps', height: 230, fmtY: v => fmt(v), vlines, vlineRows: 2, series: [
      { name: 'Average', color: '--s1', values: ok.map(s => s.m.avg_fps) }, { name: '1% low', color: '--s2', values: ok.map(s => s.m.p1_fps) }] });
    Charts.bars(document.getElementById('gScore'), { labels: ok.map(s => fmtDay(s.start_ts)), values: ok.map(s => s.m.score), height: 230, yCap: 100, fmt: v => fmt(v),
      colors: ok.map(s => GRADE_C[s.m.grade] || '--s1'), tipLabel: i => `${fmtWhen(ok[i].start_ts)}, ${ok[i].m.grade || ''}, ${ok[i].profile}`, onClick: i => go(`#/session/${encodeURIComponent(ok[i].id)}`) });
  }
  api('/api/efficiency?game=' + encodeURIComponent(key)).then(e => { const el = document.getElementById('gEff'); if (el) el.innerHTML = effCards(e.groups, { game: false, skipped: e.skipped }); }).catch(() => {});
  const vr = d.vf_residency || [];
  if (vr.length && document.getElementById('gVf')) Charts.bars(document.getElementById('gVf'), { labels: vr.map(p => fmt(p.v, 3)), labelStep: 'auto', values: vr.map(p => p.pct), height: 180, yCap: 100, labelMin: 4,
    fmt: v => fmt(v, v < 10 ? 1 : 0) + '%', tipLabel: i => `${fmt(vr[i].v, 3)} V, ${fmt(vr[i].clk)} MHz typical` });
  const cmp = document.getElementById('gCmp');
  if (cmp) cmp.onclick = () => go('#/compare/' + ok.slice(-2).reverse().map(s => encodeURIComponent(s.id)).join(','));
  document.getElementById('gRename').onclick = () => modal(`<h2>Rename game</h2><input type="text" id="nn" value="${esc(d.name)}" maxlength="80"><div class="acts"><button class="btn" data-x>Cancel</button><button class="btn primary" data-ok>Rename</button></div>`,
    (box, close) => { box.querySelector('[data-x]').onclick = close; box.querySelector('[data-ok]').onclick = async () => { await post('/api/game/rename', { key, name: box.querySelector('#nn').value }); close(); refreshTower(); route(true); }; });
  document.getElementById('gHide').onclick = () => modal(`<h2>Stop logging ${esc(d.name)}?</h2><p class="ink2">GameLogger will ignore it from now on (useful for tools and launchers that were mistaken for games). You can undo this in Settings.</p>
      <label class="chips"><input type="checkbox" id="delS"> Also delete its ${S.length} logged session${S.length === 1 ? '' : 's'} (kept in Recently deleted for 30 days)</label>
      <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn danger" data-ok>Stop logging it</button></div>`,
    (box, close) => { box.querySelector('[data-x]').onclick = close; box.querySelector('[data-ok]').onclick = async () => { await post('/api/game/hide', { key, delete_sessions: box.querySelector('#delS').checked }); close(); refreshTower(); go('#/games'); toast(`${d.name} won't be logged any more`); }; });
};

// each setup this game was played with (resolution, upscaler, FG, HDR, monitor), play-time weighted
function setupsCard(rows) {
  if (!rows || !rows.length) return '';
  if (rows.length === 1 && rows[0].label.length < 2) return '';
  return `<div class="sec card"><div class="sec-h"><h2>Setups</h2><span class="muted">how each combination ran, weighted by play time ${info(TIPS.setup)}</span></div>
    <div class="tablewrap"><table><thead><tr><th>Setup</th><th class="n">Sessions</th><th class="n">Hours</th><th class="n">Avg fps</th><th class="n">1% low</th><th class="n">GPU W</th><th class="n">GPU busy</th><th class="n">Whole PC</th><th class="n">Cost</th></tr></thead><tbody>
    ${rows.map(r => `<tr class="click" data-href="#/session/${encodeURIComponent(r.last_id)}"><td style="white-space:normal"><div class="chips">${r.label.map(x => `<span class="chip">${esc(x)}</span>`).join('')}</div>${r.capped && r.cap ? `<div class="small muted" style="margin-top:4px">mostly capped at ${fmt(r.cap)} fps</div>` : ''}</td>
      <td class="n">${r.sessions}</td><td class="n">${fmt(r.hours, 1)}</td><td class="n">${fmt(r.avg_fps)}</td><td class="n">${fmt(r.p1_fps)}</td><td class="n">${fmt(r.gpu_power)}</td><td class="n">${r.gpu_busy_pct != null ? fmt(r.gpu_busy_pct) + '%' : '–'}</td>
      <td class="n">${r.pc_w != null ? fmt(r.pc_w) + ' W' : '–'}</td><td class="n">${r.pence_ph != null ? fmtRate(r.pence_ph) + '/h' : '–'}</td></tr>`).join('')}
    </tbody></table></div><p class="small muted" style="margin-top:8px">Your usual numbers on a session page come from sessions with the same setup once there are three of them.</p></div>`;
}

// what each change to the game's graphics settings did (stats.settings_cost)
function settingsCostCard(sc) {
  const head = (sub) => `<div class="sec-h"><h2>What your settings changes did</h2><span class="muted">${sub}</span></div>`;
  if (!sc) return `<div class="sec card">${head('graphics settings only')}<p class="muted">Appears after you change a graphics setting in the game and play a session or two either side on the same overclock profile and frame generation. Accessibility, controls, audio and gameplay options are ignored. ${info(TIPS.settingscost)}</p></div>`;
  const pct = (v, d = 0) => v == null ? '–' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${fmt(Math.abs(v), d)}%`;
  const cls = (v, goodUp, small) => v == null || Math.abs(v) < small ? '' : (v > 0) === goodUp ? 'better' : 'worse';
  const fgTxt = (a) => (a.fg_factors || []).map(x => x === 1 ? 'no frame gen' : `frame gen ${x}x`).join(' / ');
  const span = (a) => a.ts0 === a.ts1 || fmtDay(a.ts0) === fmtDay(a.ts1) ? fmtDay(a.ts1) : `${fmtDay(a.ts0)} to ${fmtDay(a.ts1)}`;
  const VERDICT = {
    better: ['good', 'Better'], worse: ['warning', 'Worse'], same: ['info', 'No real difference'],
    few: ['info', 'Too early to say'], muddied: ['serious', 'Not a fair comparison'],
  };
  const stat = (label, a, b, delta, unit, goodUp, d = 0, isPct = false) => {
    if (a == null || b == null) return '';
    const dv = isPct ? pct(delta, 1) : `${delta > 0 ? '+' : delta < 0 ? '−' : ''}${fmt(Math.abs(delta), d)}${unit ? ' ' + unit : ''}`;
    return `<div class="sc-stat"><div class="l">${label}</div><div class="v tnum">${fmt(a, d)} <span class="muted">→</span> <b>${fmt(b, d)}</b>${unit && !isPct ? `<small> ${unit}</small>` : ''}</div>
      <div class="d delta ${cls(delta, goodUp, isPct ? 1.5 : 3)}">${dv}</div></div>`;
  };
  const card = (e) => {
    const a = e.before, b = e.after, D = e.delta;
    const [lvl, word] = VERDICT[e.verdict] || ['info', ''];
    const metric = e.capped ? 'GPU power to hold the cap' : 'average frame rate';
    let why = '';
    if (e.verdict === 'muddied') why = `Something else changed too: ${esc(e.confounders.join('; '))}. The numbers below mix that in.`;
    else if (e.verdict === 'few') why = `Needs at least 2 sessions on each side to tell a real change from normal session-to-session variation.`;
    else if (e.verdict === 'same') why = `The ${metric} moved ${pct(e.metric_change_pct, 1)}, inside how much your sessions normally vary (±${fmt(e.noise_pct, 1)}%).`;
    else if (e.verdict) why = `The ${metric} moved ${pct(e.metric_change_pct, 1)}, more than your sessions normally vary (±${fmt(e.noise_pct, 1)}%).`;
    const changes = e.changes.map(c => `<li><b>${esc(c.name)}</b>: <span class="muted">${esc(c.from_txt ?? c.from)}</span> → <b>${esc(c.to_txt ?? c.to)}</b></li>`).join('')
      + (e.more ? `<li class="muted">and ${e.more} more</li>` : '');
    const also = (e.also || []).length ? `<div class="small muted" style="margin-top:4px">Also changed, look only: ${e.also.map(c => `${esc(c.name)} ${esc(c.from_txt)} → ${esc(c.to_txt)}`).join(', ')}</div>` : '';
    const same = [a.profiles.join(', '), fgTxt(b), b.capped ? `${fmt(b.cap)} fps cap` : 'no frame cap'].filter(Boolean).join(' · ');
    const stats = [
      e.capped ? stat('GPU power', a.gpu_power, b.gpu_power, D.gpu_power, 'W', false) : stat('Average fps', a.avg_fps, b.avg_fps, D.avg_fps, '', true, 0, true),
      stat('1% low', a.p1_fps, b.p1_fps, D.p1_fps, '', true, 0, true),
      e.capped ? stat('Average fps', a.avg_fps, b.avg_fps, D.avg_fps, '', true, 0, true) : stat('GPU power', a.gpu_power, b.gpu_power, D.gpu_power, 'W', false),
      stat('PC latency', a.pc_lat, b.pc_lat, D.pc_lat, 'ms', false, 0),
      stat('GPU busy', a.gpu_busy_pct, b.gpu_busy_pct, D.gpu_busy_pct, '%', false),
    ].join('');
    return `<div class="sc-ev"><div class="sc-top"><div><div class="sc-when">${fmtWhen(e.ts)}</div><ul class="sc-list">${changes}</ul>${also}</div>
        <div class="sc-verdict">${badge(lvl, word)}</div></div>
      ${why ? `<p class="small ink2" style="margin:8px 0 10px">${why}</p>` : ''}
      <div class="sc-stats">${stats}</div>
      <div class="small muted" style="margin-top:8px">Compared ${a.n} session${a.n === 1 ? '' : 's'} before (${span(a)}) with ${b.n} after (${span(b)})${e.matched ? `, all on ${esc(same)}` : ''}.
        <a href="#/session/${encodeURIComponent(e.id)}">Open the first session after</a></div></div>`;
  };
  const ev = sc.events || [];
  const shown = ev.slice(0, 3), rest = ev.slice(3);
  const per = (sc.per_setting || []).filter(r => r.times >= 2);
  const perTable = per.length ? `<details class="eff-more"><summary>Settings changed more than once on their own (${per.length})</summary>
    <div class="tablewrap"><table><thead><tr><th>Setting</th><th>Change</th><th class="n">Avg fps</th><th class="n">1% low</th><th class="n">GPU W</th><th class="n">Seen</th></tr></thead><tbody>
    ${per.map(r => `<tr><td title="${esc(r.key)}">${esc(r.name)}</td><td><span class="muted">${esc(r.from)}</span> → <b>${esc(r.to)}</b></td>
      <td class="n">${pct(r.avg_fps, 1)}</td><td class="n">${pct(r.p1_fps, 1)}</td><td class="n">${r.gpu_power == null ? '–' : `${r.gpu_power > 0 ? '+' : ''}${fmt(r.gpu_power)} W`}</td><td class="n">${r.times}x</td></tr>`).join('')}
    </tbody></table></div></details>` : '';
  return `<div class="sec card">${head(`graphics settings only · each change against up to ${sc.side} sessions either side on the same profile, frame gen and cap ${info(TIPS.settingscost)}`)}
    ${shown.map(card).join('')}
    ${rest.length ? `<details class="eff-more"><summary>${rest.length} earlier change${rest.length > 1 ? 's' : ''}</summary>${rest.map(card).join('')}</details>` : ''}
    ${perTable}</div>`;
}

function latencyCard(L) {
  if (!L || (!L.n_on && !L.n_off)) return '<div></div>';
  const fig = (label, s) => {
    if (!s) return `<div class="fig"><div class="l">${label}</div><div class="big">–</div><div class="small muted">no measured sessions yet</div></div>`;
    return `<div class="fig"><div class="l">${label}</div><div class="big">${fmt(s.ms)}<small>ms</small></div>
      <div class="small muted">${s.n} measured session${s.n > 1 ? 's' : ''}</div></div>`;
  };
  const fgLbl = L.on && L.on.fg_factors && L.on.fg_factors.length ? `Frame generation ${L.on.fg_factors.map(x => `${x}x`).join('/')}` : 'Frame generation on';
  const thin = (s) => s && (s.n < 2 || s.hours < 0.5);
  const note = L.cost_ms == null
    ? (L.n_on ? 'Play a session with frame generation off to see what it costs here.' : 'Play a session with frame generation on to see what it costs here.')
    : thin(L.on) || thin(L.off)
      ? `Not enough play on one side yet to say what frame generation costs here (${thin(L.off) ? 'frame generation off' : 'frame generation on'}: ${effPlural((thin(L.off) ? L.off : L.on).n, 'session')}, ${fmt((thin(L.off) ? L.off : L.on).hours, 1)} h).`
      : L.cost_ms < 1.5
        ? 'Frame generation makes no measurable difference to latency here.'
        : `Frame generation adds about <b>${fmt(L.cost_ms)} ms</b> here. Under 10 ms is hard to feel in most games; over 20 ms you may notice it in fast aiming.`;
  return `<div class="card"><div class="sec-h"><h2>System latency</h2><span class="muted">average PC latency, like NVIDIA's overlay ${info(TIPS.latency)}</span></div>
    <div class="figs" style="display:flex;gap:36px">${fig('Frame generation off', L.off)}${fig(fgLbl, L.on)}</div>
    <p class="ink2" style="margin-top:12px">${note}</p></div>`;
}
// the profile to use in one game: any crash or driver reset here rules a profile out, then smoothness and 1% lows decide;
// it says plainly when there's too little play to call it. { tone, pick (profile name or null), html }
function gamePick(rows) {
  const R = (rows || []).filter(r => r.sessions).sort((a, b) => b.hours - a.hours);
  if (R.length < 2) return null;
  const hurt = r => (r.crashes || 0) + (r.driver_resets || 0) > 0, early = r => r.sessions < 3 || r.hours < 0.5;
  const nm = r => `<b>${esc(r.profile)}</b>`, hrs = h => `${fmt(h, h < 10 ? 1 : 0)} h`;
  const ses = n => `${n} session${n === 1 ? '' : 's'}`;
  const and = a => a.length > 1 ? `${a.slice(0, -1).join(', ')} and ${a[a.length - 1]}` : a.join('');
  const hurtTxt = r => typeof labHurt === 'function' ? labHurt(r) : `${r.crashes || 0} crashes`;
  const clean = R.filter(r => !hurt(r)), down = R.filter(hurt);
  const downTxt = down.length ? ` Crashed here: ${and(down.map(r => `${esc(r.profile)} (${hurtTxt(r)} in ${hrs(r.hours)})`))}.` : '';
  if (!clean.length) return { tone: 'warn', pick: null,
    html: `No profile has run this game without a crash yet: ${down.map(r => `${esc(r.profile)} had ${hurtTxt(r)} in ${hrs(r.hours)}`).join('; ')}. A gentler profile set for this game in the Afterburner card above may hold.` };
  if (clean.length === 1) {
    const p = clean[0];
    return { tone: 'good', pick: p.profile, html: `${nm(p)} is the one to use here: no crashes in ${hrs(p.hours)} over ${ses(p.sessions)}${early(p) ? ', though that is still early' : ''}.${downTxt}` };
  }
  const solid = clean.filter(r => !early(r)), thin = clean.filter(early);
  const thinTxt = !thin.length ? '' : thin.length === 1
    ? ` ${esc(thin[0].profile)} has too little play here to compare yet (${ses(thin[0].sessions)}, ${hrs(thin[0].hours)}).`
    : ` ${and(thin.map(r => esc(r.profile)))} have too little play here to compare yet (${thin.every(r => r.sessions === thin[0].sessions) ? `${ses(thin[0].sessions)} each` : and(thin.map(r => ses(r.sessions)))}).`;
  if (solid.length < 2) {
    if (!solid.length) return { tone: '', pick: null, html: `None of them has crashed here, but there's too little play on each to call it yet.${downTxt}` };
    const p = solid[0];
    return { tone: '', pick: null, html: `${nm(p)} has the most crash-free play here (${hrs(p.hours)} over ${ses(p.sessions)}).${thinTxt}${downTxt}` };
  }
  const top = k => [...solid].filter(r => r[k] != null).sort((a, b) => b[k] - a[k]);
  const S = top('score'), P = top('p1_fps');
  const sOk = S.length > 1 && S[0].score - S[1].score >= 2, pOk = P.length > 1 && (P[0].p1_fps / P[1].p1_fps - 1) * 100 >= 2;
  const smo = () => `smoother (${fmt(S[0].score)} vs ${fmt(S[1].score)})`, low = () => `higher 1% lows (${fmt(P[0].p1_fps)} vs ${fmt(P[1].p1_fps)} fps)`;
  const all = solid.length > 2 ? 'All of these are' : 'Both are';
  let tone = 'good', pick = null, html;
  if (sOk && pOk && S[0] === P[0]) { pick = S[0].profile; html = `${nm(S[0])} runs it best so far: crash-free, ${smo()} and with ${low()}.`; }
  else if (sOk && pOk) { tone = ''; html = `${all} crash-free here. ${nm(S[0])} is ${smo()}; ${nm(P[0])} holds ${low()}.`; }
  else if (sOk) { pick = S[0].profile; html = `${nm(S[0])} runs it best so far: crash-free and ${smo()}, with 1% lows about the same.`; }
  else if (pOk) { pick = P[0].profile; html = `${nm(P[0])} runs it best so far: crash-free with ${low()}, and about as smooth.`; }
  else { tone = ''; html = `${all} crash-free here and within a hair of each other, so the one that needs the least power (above) is the better buy.`; }
  return { tone, pick, html: html + thinTxt + downTxt };
}
function profileTable(rows, pick) {
  rows = rows.filter(r => r.sessions);
  if (!rows.length) return '<p class="muted">No sessions yet.</p>';
  const bestAvg = Math.max(...rows.map(r => r.avg_fps || 0)), bestP1 = Math.max(...rows.map(r => r.p1_fps || 0));
  return `<div class="tablewrap"><table><thead><tr><th>Profile${info(TIPS.profile)}</th><th class="n">Sessions</th><th class="n">Hours</th><th class="n">Avg fps${info(TIPS.avg)}</th><th class="n">1% low${info(TIPS.p1)}</th>
    <th class="n">Smoothness${info(TIPS.score)}</th><th class="n">GPU clock${info(TIPS.clocks)}</th><th class="n">GPU W${info(TIPS.gpupower)}</th><th class="n">GPU mem °C${info(TIPS.vramtemp)}</th><th class="n">Crashes</th><th class="n">WHEA${info(TIPS.whea)}</th></tr></thead><tbody>
    ${rows.map(r => r.avg_fps == null && r.score == null ? `<tr><td>${profileLink(r.profile)}${pick && r.profile === pick ? '<span class="gpk">Best here</span>' : ''}</td><td class="n">${r.sessions}</td><td class="n">${fmt(r.hours, 1)}</td>
      <td colspan="8" class="muted" style="white-space:normal">Nothing counted yet: ${r.sessions > 1 ? 'these sessions were' : 'its only session was'} left out of averages (first after an update, or left out by you)</td></tr>` : `<tr><td>${profileLink(r.profile)}${pick && r.profile === pick ? '<span class="gpk">Best here</span>' : ''}</td><td class="n">${r.sessions}</td><td class="n">${fmt(r.hours, 1)}</td>
      <td class="n ${rows.length > 1 && r.avg_fps === bestAvg ? 'pb' : ''}">${fmt(r.avg_fps)}</td><td class="n ${rows.length > 1 && r.p1_fps === bestP1 ? 'pb' : ''}">${fmt(r.p1_fps)}</td>
      <td class="n">${fmt(r.score)}</td><td class="n">${fmt(r.gpu_clock_load)}</td><td class="n">${fmt(r.gpu_power)}</td><td class="n">${fmt(r.gpu_mem_temp_max)}</td>
      <td class="n">${r.crashes ? badge('critical', r.crashes) : '0'}</td><td class="n">${r.whea ? badge('serious', r.whea) : '0'}</td></tr>`).join('')}
    </tbody></table></div>`;
}

// ---------------------------------------------------------------- sessions
PAGES.sessions = async function (arg) {
  const [d, gm, lab, cal] = await Promise.all([api('/api/sessions?limit=1000'), api('/api/games'), api('/api/lab'), api('/api/calendar')]);
  let day = PT.day && cal.days[PT.day] ? PT.day : null;            // a day picked before the page refreshed itself stays picked
  PT.day = day;
  const { base, best } = gameMaps(gm.games);
  const profiles = lab.profiles.filter(p => p.sessions).map(p => p.profile);
  // the setup filter goes by each part on its own (4K, DLSS Quality, FG 2x, a monitor), so sessions of different games still match
  const setupParts = {};
  d.sessions.forEach(s => (s.m.setup || []).forEach(x => { setupParts[x] = (setupParts[x] || 0) + 1; }));
  const setups = Object.entries(setupParts).sort((a, b) => b[1] - a[1]).map(([x, n]) => [x, `${x} (${n})`]);
  $app.innerHTML = `<div id="nowStrip"></div><div class="topline"><div><h1>Sessions</h1><p class="sub">${d.sessions.length} logged. Tick two to four to compare them side by side.</p></div>
      <a class="btn" href="/api/export.csv" download>Export CSV</a></div>
    <div class="toolbar" style="margin-bottom:14px"><input type="search" id="fq" placeholder="Search games, notes, profiles" style="width:280px" aria-label="Search sessions">
      <select id="fg" aria-label="Game"><option value="">All games</option>${gm.games.map(g => `<option value="${esc(g.key)}">${esc(g.name)}</option>`).join('')}</select>
      <select id="fp" aria-label="Profile"><option value="">All profiles</option>${profiles.map(p => `<option>${esc(p)}</option>`).join('')}</select>
      ${setups.length > 1 ? `<select id="fs" aria-label="Setup"><option value="">Any setup</option>${setups.map(([k, l]) => `<option value="${esc(k)}">${esc(l)}</option>`).join('')}</select>` : ''}
      <label class="chips small"><input type="checkbox" id="fb"> Only with benchmark runs ${info(TIPS.benchrun)}</label></div>
    ${calendarCard(cal.days)}
    <div class="card" id="tbl"></div>`;
  const render = () => {
    const q = document.getElementById('fq').value.toLowerCase(), g = document.getElementById('fg').value, p = document.getElementById('fp').value, onlyB = document.getElementById('fb').checked;
    const su = (document.getElementById('fs') || {}).value;
    const rows = d.sessions.filter(s => (!g || s.game_key === g) && (!p || s.profile === p) && (!onlyB || s.m.segments) && (!su || (s.m.setup || []).includes(su))
      && (!day || isoDay(s.start_ts) === day)
      && (!q || s.game_name.toLowerCase().includes(q) || s.notes.toLowerCase().includes(q) || s.profile.toLowerCase().includes(q)));
    document.getElementById('tbl').innerHTML = rows.length ? sessionTable(rows, { base, best, select: true, byDay: true }) : '<p class="muted">No sessions match.</p>';
    bindRows(document.getElementById('tbl'));
  };
  ['fq', 'fg', 'fp', 'fb', 'fs'].forEach(id => { const e = document.getElementById(id); if (e) e.addEventListener('input', render); });
  // #/sessions/?game=..&profile=.. (the Overclock lab's squares and "Its sessions") sets the filters once, then leaves the URL
  const pre = new URLSearchParams(String(arg || '').replace(/^\?/, ''));
  if (pre.get('game') || pre.get('profile')) {
    [['fg', pre.get('game')], ['fp', pre.get('profile')]].forEach(([id, v]) => {
      const el = document.getElementById(id);
      if (el && v && [...el.options].some(o => o.value === v)) el.value = v;
    });
    day = null; PT.day = null;
    try { history.replaceState(null, '', '#/sessions'); G.pageArg = ''; } catch (e) { /* ignore */ }
  }
  // the play-time summary beside the calendar: a period, or the day you click (playtime.js)
  const hrs = {}, pref = {};
  d.sessions.forEach(s => { hrs[s.game_key] = (hrs[s.game_key] || 0) + (s.m.play_h || 0); });
  Object.keys(hrs).sort((a, b) => hrs[b] - hrs[a]).slice(0, PT_PAL.length).forEach((k, i) => { pref[k] = i; });
  const pt = initPlaytime({ pref, onDay: k => pick(k) });
  const mark = () => $app.querySelectorAll('.cal [data-day]').forEach(x => { x.classList.toggle('on', x.dataset.day === day); x.setAttribute('aria-pressed', String(x.dataset.day === day)); });
  function pick(k, fromCalendar) {
    day = k && cal.days[k] ? k : null;
    PT.day = day;
    mark(); render(); pt.reveal(!!(day && fromCalendar));
    return pt.show();
  }
  $app.querySelectorAll('.cal [data-day]').forEach(c => {
    c.onclick = () => pick(day === c.dataset.day ? null : c.dataset.day, true);
    c.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); c.click(); } };
  });
  mark(); render(); pt.show(); compareBar(); nowStrip();
};

const isoDay = ts => { const x = new Date(ts * 1000); return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`; };
// ---------------------------------------------------------------- live: the cockpit
let liveTimer = null;
// It animates on a phone or a second screen; on the gaming PC while a game runs it only updates in place (no tweens,
// no transitions), and charts that are scrolled out of view aren't redrawn at all.
const lvLively = () => !!window.FX && FX.rich() && !(document.documentElement.classList.contains('is-local') && document.documentElement.classList.contains('gaming'));
const LV_SCALES = [[60, 10], [90, 15], [120, 20], [150, 30], [180, 30], [240, 40], [300, 60], [360, 60], [480, 80], [600, 100], [1000, 200]];
const lvScaleFor = v => LV_SCALES.find(s => s[0] >= v) || LV_SCALES[LV_SCALES.length - 1];
const LV_C = 140, LV_R = 96, LV_LEDS = 16;
const lvDeg = p => 135 + 270 * Math.max(0, Math.min(1, p || 0));          // dial angle, clockwise from 3 o'clock
const lvPt = (deg, r) => { const a = deg * Math.PI / 180; return [(LV_C + r * Math.cos(a)).toFixed(1), (LV_C + r * Math.sin(a)).toFixed(1)]; };
function lvTicks(max, major) {
  const minor = major / (major % 3 === 0 ? 3 : 2);
  let s = '';
  for (let i = 0; i * minor <= max + 1e-6; i++) {
    const v = i * minor, big = Math.abs(v / major - Math.round(v / major)) < 1e-6, d = lvDeg(v / max);
    const [x1, y1] = lvPt(d, big ? 106 : 109), [x2, y2] = lvPt(d, 115);
    s += `<line class="${big ? 'mj' : 'mn'}" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"/>`;
    if (big) { const [tx, ty] = lvPt(d, 127); s += `<text x="${tx}" y="${ty}">${Math.round(v)}</text>`; }
  }
  return s;
}
// shift lights: red and amber at the bottom of the range, green through the middle, your accent at the cap
const lvLedColor = (v, max, cap) => v <= 30 ? 'var(--critical)' : v <= 60 ? 'var(--warning)' : (cap ? v >= cap * 0.96 : v >= max * 0.88) ? 'var(--accent)' : 'var(--good)';
// a frame-rate cap shows as most of the last two minutes sitting right at the top
function lvCap(vals, hint) {
  const v = vals.filter(x => x != null && isFinite(x)); if (v.length < 20) return null;
  const mx = Math.max(...v);
  if (hint && mx <= hint * 1.03 && mx >= hint * 0.95) return hint;
  return v.filter(x => x >= mx * 0.985).length / v.length >= 0.4 ? Math.round(mx) : null;
}
const LV_I = {
  low: '<svg viewBox="0 0 24 24"><path d="M3 6l6 6 4-4 8 8"/><path d="M3 20.5h18"/></svg>',
  smooth: '<svg viewBox="0 0 24 24"><path d="M2 12c2.5 0 2.5-5 5-5s2.5 10 5 10 2.5-10 5-10 2.5 5 5 5"/></svg>',
  hitch: '<svg viewBox="0 0 24 24"><path d="M13 2L4.5 13.5H11L10 22l8.5-11.5H12z"/></svg>',
  pace: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.5"/><path d="M12 1.5v3M12 19.5v3M1.5 12h3M19.5 12h3"/></svg>',
  cam: '<svg viewBox="0 0 24 24"><path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/></svg>',
  flag: '<svg viewBox="0 0 24 24"><path d="M5 21V4M5 4h11l-2 4 2 4H5"/></svg>',
  stop: '<svg viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2.5"/></svg>',
};
const lvRange = (id, uLabel, bLabel) => `<div class="lv-rng" id="${id}" aria-hidden="true"><i class="f"></i><b class="u" hidden data-l="${uLabel || 'usual'}"></b><b class="b" hidden data-l="${bLabel || 'best'}"></b></div>`;
function lvSetRange(id, now, usual, best, fixedHi) {
  const el = document.getElementById(id); if (!el) return;
  const want = fixedHi || Math.max(now || 0, usual || 0, best || 0) * 1.12;
  if (!el._hi || want > el._hi) el._hi = want || 1;                 // the scale only grows, so the markers don't wander
  const pc = v => v == null || !isFinite(v) ? null : Math.max(0, Math.min(1, v / el._hi));
  el.style.setProperty('--n', (pc(now) ?? 0).toFixed(4));
  [['u', usual], ['b', best]].forEach(([c, v]) => { const m = el.querySelector('.' + c), p = pc(v); m.hidden = p == null; if (p != null) m.style.left = (p * 100).toFixed(2) + '%'; });
}
const lvVs = (now, usual, higherBetter = true) => {
  if (now == null || usual == null || !usual) return '';
  const d = (now / usual - 1) * 100;
  if (Math.abs(d) < 1.5) return '<span class="delta">level with usual</span>';
  const good = higherBetter ? d > 0 : d < 0;
  return `<span class="delta ${good ? 'better' : 'worse'}">${d > 0 ? '▲' : '▼'} ${fmt(Math.abs(d))}%</span> vs usual`;
};

PAGES.live = async function () {
  clearInterval(liveTimer); liveTimer = null;
  const first = await api('/api/live');
  if (G.page !== 'live') return;
  if (!first.active) {
    const st = G.status;
    $app.innerHTML = `<div class="topline"><div><h1>Live</h1></div></div>
      <div class="card empty lv-standby">${emptyIco('live')}<h2>${st.state === 'viewer' ? 'GameLogger is off' : 'Standing by'}</h2>
        <p>${st.state === 'viewer' ? 'Turn it on from the desktop shortcut. This page then follows whatever you play.' : 'Start a game and this page fills in by itself: frame rate, frame times, clocks, power and temperatures, updated every second. It works from your phone too (Settings, Phone access).'}</p>
        ${st.hwinfo_error ? `<p>${badge('warning')} ${esc(st.hwinfo_error)}</p>` : ''}${st.presentmon_error ? `<p>${badge('warning')} ${esc(st.presentmon_error)}</p>` : ''}</div>`;
    clearInterval(liveTimer);
    liveTimer = setInterval(async () => { if (G.page !== 'live') { clearInterval(liveTimer); liveTimer = null; return; } if (document.hidden) return; const l = await api('/api/live').catch(() => null); if (G.page === 'live' && l && l.active) route(true); }, 3000);
    return;
  }
  const key = first.game_key, art = heroArt(first.art);
  let gm = (G.games || []).find(g => g.key === key) || null;          // your usual numbers in this game
  if (!gm) api('/api/games').then(d => { gm = (d.games || []).find(g => g.key === key) || null; }).catch(() => {});
  const mkLine = `x1="${LV_C + LV_R - 14}" y1="${LV_C}" x2="${LV_C + LV_R + 14}" y2="${LV_C}"`;
  $app.innerHTML = `
  <div class="lv" id="lv">
    <div class="gbanner lv-banner">
      <div class="gbanner-art" data-vt-art="${esc(key)}" style="${art ? `background-image:url('${esc(art)}')` : `background:${phBg(key)}`}"></div>
      <div class="gbanner-in">
        <div class="lv-pill"><span class="dot rec"></span><b>REC</b><span class="tnum" id="lvClock">${fmtClock(first.elapsed)}</span><span class="lv-runpill tnum" id="lvRunPill" hidden></span></div>
        <div class="gbanner-row">
          <div><div class="eyebrow lv-eyebrow">Live session ${profileLink(first.profile)}</div>
            <h1 class="gbanner-title">${esc(first.game)}</h1>
            <p class="sub" id="lvSub">Started at ${fmtTime(first.started)}</p></div>
          <div class="toolbar">
            <div class="seg-tabs" id="lvHudGrp" role="group" aria-label="In-game HUD overlay" title="Control GameLogger's in-game HUD overlay (works from your phone too)">
              <button type="button" class="btn ghost" data-hud-act="hide">HUD off</button>
              <button type="button" class="btn ghost" data-hud-act="bar">Bar</button>
              <button type="button" class="btn ghost" data-hud-act="hud">HUD</button>
              <button type="button" class="btn ghost" data-hud-act="full">Full</button>
            </div>
            <button class="btn" id="lvShot" title="Take an HDR screenshot right now (works from your phone too)">${LV_I.cam}Screenshot</button>
            <button class="btn primary" id="lvSeg">${LV_I.flag}<span>Start benchmark run</span></button>
          </div></div></div></div>
    <div class="lv-deck g-tiles">
      <div class="card lv-tach" id="lvTach">
        <div class="lv-leds" id="lvLeds" aria-hidden="true">${Array.from({ length: LV_LEDS }, (_, i) => `<i style="--i:${i}"></i>`).join('')}</div>
        <div class="lv-dial">
          <svg viewBox="0 0 280 280" aria-hidden="true">
            <defs><linearGradient id="lvGrad" x1="0" y1="0" x2="1" y2="0"><stop offset="0" class="g0"/><stop offset="1" class="g1"/></linearGradient></defs>
            <g class="lv-ticks" id="lvTicks"></g>
            <circle class="lv-trk" cx="${LV_C}" cy="${LV_C}" r="${LV_R}" pathLength="100"/>
            <circle class="lv-zone" id="lvZone" cx="${LV_C}" cy="${LV_C}" r="${LV_R}" pathLength="100"/>
            <circle class="lv-glow" id="lvGlow" cx="${LV_C}" cy="${LV_C}" r="${LV_R}" pathLength="100"/>
            <circle class="lv-val" id="lvVal" cx="${LV_C}" cy="${LV_C}" r="${LV_R}" pathLength="100"/>
            <g class="lv-mk mk-cap off" id="lvMkCap"><line ${mkLine}/></g>
            <g class="lv-mk mk-p1 off" id="lvMkP1"><line ${mkLine}/></g>
            <g class="lv-mk mk-avg off" id="lvMkAvg"><line ${mkLine}/></g>
            <g class="lv-tip off" id="lvTip"><circle cx="${LV_C + LV_R}" cy="${LV_C}" r="6.5"/></g>
          </svg>
          <div class="lv-mid"><div class="lv-fps tnum" id="lvFps">–</div><div class="lv-unit">fps</div></div>
          <div class="lv-chin tnum" id="lvMs"></div>
        </div>
        <div class="lv-legend">
          <span class="k avg"><i></i>Average <b class="tnum" id="lvAvgV">–</b></span>
          <span class="k p1"><i></i>1% low <b class="tnum" id="lvP1V">–</b></span>
          <span class="k cap" id="lvCapK" hidden><i></i>Cap <b class="tnum" id="lvCapV">–</b></span>
          <span class="k lat" id="lvLatK" hidden>PC latency <b class="tnum" id="lvLatV">–</b></span>
        </div>
        <p class="lv-note" id="lvBusy"></p>
      </div>
      <div class="lv-stats">
        <div class="tile kpi lv-stat" style="--kc:var(--s2)"><div class="l"><span class="kpi-i">${LV_I.low}</span>1% low so far ${info(TIPS.p1)}</div>
          <div class="v tnum" id="lvP1">–</div>${lvRange('lvP1R')}<div class="d" id="lvP1D">&nbsp;</div></div>
        <div class="tile kpi lv-stat" id="lvScT" style="--kc:var(--good)"><div class="l"><span class="kpi-i">${LV_I.smooth}</span>Smoothness so far ${info(TIPS.score)}</div>
          <div class="v tnum" id="lvSc">–</div>${lvRange('lvScR', 'usual', 'last')}<div class="d" id="lvScD">&nbsp;</div></div>
        <div class="tile kpi lv-stat" style="--kc:var(--warning)"><div class="l"><span class="kpi-i">${LV_I.hitch}</span>Hitches ${info(TIPS.hitch)}</div>
          <div class="v tnum" id="lvH">–</div><div class="lv-hbar" id="lvHBar" title="Hitches in each of the last 60 seconds">${'<i></i>'.repeat(60)}</div><div class="d" id="lvHD">&nbsp;</div></div>
        <div class="tile kpi lv-stat" style="--kc:var(--s1)"><div class="l"><span class="kpi-i">${LV_I.pace}</span>On pace ${info('Share of frames that took within 10% of the frames around them. Above 95% feels glassy; dips here show up as stutter even when the frame rate looks fine.')}</div>
          <div class="v tnum" id="lvPace">–</div>${lvRange('lvPaceR', 'last time')}<div class="d" id="lvPaceD">&nbsp;</div></div>
      </div>
    </div>
    <p class="small ink2 lv-count" id="lvCount"></p>
    <div class="sec grid g2 lv-scopes">
      <div class="card"><div class="sec-h"><h2>Frame times ${info(TIPS.frametime)}</h2><span class="muted">last 15 seconds, ms (lower is faster, flat is smooth)</span></div><div id="lvFt"></div></div>
      <div class="card"><div class="sec-h"><h2>Frame rate</h2><span class="muted">last 2 minutes</span></div><div id="lvFpsC"></div></div>
    </div>
    <div class="sec card lv-hw"><div class="sec-h"><h2>Hardware</h2><span class="muted" id="lvHwNote">live from HWiNFO, once a second</span></div><div class="lv-sens" id="lvSens"></div></div>
    <div class="sec grid g3 lv-trends">
      <div class="card"><div class="sec-h"><h2>GPU power</h2><span class="muted">last 3 minutes, W</span></div><div id="lvPw"></div></div>
      <div class="card"><div class="sec-h"><h2>Temperatures</h2><span class="muted">last 3 minutes, °C</span></div><div id="lvT"></div></div>
      <div class="card"><div class="sec-h"><h2>Load</h2><span class="muted">last 3 minutes, %</span></div><div id="lvU"></div></div>
    </div>
    <div class="sec card lv-runs" id="lvRuns"></div>
  </div>`;
  if (window.FX) FX.tintFrom(art, key);
  const $ = id => document.getElementById(id);
  const ftC = Charts.line($('lvFt'), { x: [0], series: [{ name: 'Frame time', color: '--s1', values: [null], width: 1.3, glow: true }], height: 210, unit: 'ms', fmtY: v => fmt(v, 1), yZero: true, xAxis: false, animate: false, liveBeacon: true });
  const fpsC = Charts.line($('lvFpsC'), { x: [0], series: [{ name: 'FPS', color: '--s1', values: [null], fill: true, glow: true }], height: 210, unit: 'fps', fmtY: v => fmt(v), fmtX: agoLabel, animate: false, liveBeacon: true });
  const pwC = Charts.line($('lvPw'), { x: [0], series: [{ name: 'GPU power', color: '--s2', values: [null], fill: true, glow: true }], height: 160, unit: 'W', fmtY: v => fmt(v), fmtX: agoLabel, animate: false });
  const tC = Charts.line($('lvT'), { x: [0], series: [{ name: 'GPU core', color: '--s1', values: [null], glow: true }, { name: 'GPU memory', color: '--s2', values: [null] }, { name: 'CPU', color: '--s3', values: [null] }], height: 160, unit: '°C', fmtY: v => fmt(v, 1), fmtX: agoLabel, animate: false });
  const uC = Charts.line($('lvU'), { x: [0], series: [{ name: 'GPU load', color: '--s1', values: [null], fill: true, glow: true }, { name: 'CPU total', color: '--s3', values: [null] }], height: 160, unit: '%', yMin: 0, yMax: 100, fmtY: v => fmt(v), fmtX: agoLabel, animate: false });
  const seg = $('lvSeg');
  seg.onclick = async () => { try { const r = await post('/api/segment', { action: 'toggle' }); toast(r.state === 'started' ? `${r.segment.name} started` : r.state === 'stopped' ? `${r.segment.name} saved` : 'No game running', 2600, r.state === 'stopped' ? 'good' : undefined); } catch (e) { toast(e.message, 4000); } };
  const hudGrp = $('lvHudGrp');
  if (hudGrp) {
    const syncHudBtns = (st) => {
      const active = (st && st.shown) ? (st.mode || 'hud') : 'hide';
      hudGrp.querySelectorAll('[data-hud-act]').forEach(b => b.classList.toggle('on', b.dataset.hudAct === active));
    };
    api('/api/overlay').then(syncHudBtns).catch(() => {});
    hudGrp.querySelectorAll('[data-hud-act]').forEach(b => b.onclick = async () => {
      const a = b.dataset.hudAct;
      try {
        const r = a === 'hide' ? await post('/api/overlay', { enabled: false }) : await post('/api/overlay', { enabled: true, mode: a });
        syncHudBtns({ shown: a !== 'hide', mode: a === 'hide' ? r.mode : a });
        const labels = { bar: 'Minimal Bar', hud: 'Gaming HUD', full: 'Full Tuning' };
        toast(a === 'hide' ? 'In-game HUD hidden' : `In-game HUD: ${labels[a] || a}`, 2400);
      } catch (e) { toast(e.message, 4000); }
    });
  }
  const lvShot = $('lvShot');
  if (lvShot) lvShot.onclick = () => Screenshots.captureNow({ btn: lvShot, delay_s: 0, source: G.status.local === false ? 'phone' : 'live' });
  const SENS = [
    { label: 'GPU clock', key: 'gpu_clock', unit: 'MHz', dec: 0, tip: TIPS.clocks },
    { label: 'GPU power', key: 'gpu_power', unit: 'W', dec: 0, tip: TIPS.gpupower },
    { label: 'GPU core', key: 'gpu_temp', unit: '°C', dec: 0, ring: { max: 95, kind: 'gpu_temp' }, tip: TIPS.gputemp },
    { label: 'GPU memory', key: 'gpu_mem_temp', unit: '°C', dec: 0, ring: { max: 110, kind: 'gpu_mem_temp' }, tip: TIPS.vramtemp },
    { label: 'CPU', key: 'cpu_temp', unit: '°C', dec: 0, ring: { max: 100, kind: 'cpu_temp' }, tip: TIPS.cputemp },
    { label: 'GPU load', key: 'gpu_load', unit: '%', dec: 0, ring: { max: 100, kind: 'load' }, tip: TIPS.gpuload },
    { label: 'CPU load', key: 'cpu_usage', unit: '%', dec: 0, ring: { max: 100, kind: 'cpu_load' }, tip: TIPS.cpuload },
    { label: 'Highest 12V pin', key: 'pin_max', unit: 'A', dec: 2, ring: { max: 10, kind: 'pin' }, tip: TIPS.pinmax },
  ].filter(s => s.key !== 'pin_max' || feat('pins'));
  const lv = $('lv'), tach = $('lvTach'), val = $('lvVal'), glow = $('lvGlow'), tip = $('lvTip');
  const ledEls = [...document.querySelectorAll('#lvLeds i')], hEls = [...document.querySelectorAll('#lvHBar i')];
  let started = first.started, prevHitches = null, prevBig = null, sensSig = '', scaleMax = 0, scaleMajor = 0, capNow = null, scaleSig = '', lastL = null, runsSig = '';
  // the benchmark-run hotkey as you've set it in Settings (read once; blank means it's switched off)
  let bmKey = 'CTRL+ALT+SHIFT+B';
  const bmHint = () => bmKey ? `press ${String(bmKey).split('+').filter(Boolean).map(keyLabel).join('+')} in the game to start or stop one` : 'the benchmark hotkey is off: set one in Settings to time runs';
  api('/api/settings').then(d => { const k = ((d && d.config) || {}).benchmark_hotkey; if (k != null) bmKey = k; const el = document.getElementById('lvBmHint'); if (el) el.textContent = bmHint(); }).catch(() => { });
  const hitchHist = new Array(60).fill(0);
  const tw = {};
  // a number that rolls to its new value (phone / second screen) or just changes (gaming PC)
  const setNum = (id, v, dec, unitHtml = '', anim = false) => {
    const el = $(id); if (!el) return;
    if (v == null || !isFinite(v)) { el.innerHTML = '–'; delete tw[id]; return; }
    const from = tw[id]; tw[id] = v;
    if (!anim || from == null || Math.abs(from - v) < Math.pow(10, -dec) * 0.4) { el.innerHTML = `${fmt(v, dec)}${unitHtml}`; return; }
    const t0 = performance.now(), dur = 380, token = (el._tw = (el._tw || 0) + 1);
    const step = (now) => {
      if (!el.isConnected || el._tw !== token) return;
      const p = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - p, 3);
      el.innerHTML = `${fmt(p >= 1 ? v : from + (v - from) * e, dec)}${unitHtml}`;
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  };
  const paintScale = () => {            // ticks, shift-light colours and the red zone: only when the scale or cap changes
    $('lvTicks').innerHTML = lvTicks(scaleMax, scaleMajor);
    ledEls.forEach((el, i) => el.style.setProperty('--c', lvLedColor((i + 0.5) / LV_LEDS * scaleMax, scaleMax, capNow)));
    $('lvZone').style.strokeDasharray = `${(Math.min(30, scaleMax) / scaleMax * 75).toFixed(2)} 100`;
  };
  const setMark = (id, v) => { const el = $(id); if (!el) return; el.classList.toggle('off', v == null || !isFinite(v)); if (v != null && isFinite(v)) el.style.setProperty('--a', lvDeg(v / scaleMax).toFixed(2) + 'deg'); };
  const setArc = (fps) => {
    const p = fps == null ? 0 : Math.max(0, Math.min(1, fps / scaleMax)), dash = `${(p * 75).toFixed(2)} 100`;
    val.style.strokeDasharray = dash; glow.style.strokeDasharray = dash;
    tip.style.setProperty('--a', lvDeg(p).toFixed(2) + 'deg'); tip.classList.toggle('off', fps == null);
    const lit = fps == null ? 0 : capNow && fps >= capNow * 0.985 ? LV_LEDS : Math.round(p * LV_LEDS);
    ledEls.forEach((el, i) => el.classList.toggle('on', i < lit));
    $('lvLeds').classList.toggle('max', lit === LV_LEDS);
  };
  const pulse = (cls) => { if (!lvLively()) return; tach.classList.remove('spike-warn', 'spike-crit'); void tach.offsetWidth; tach.classList.add(cls); };
  // charts scrolled out of view aren't redrawn; they catch up the moment they come back
  const DRAW = {
    lvFt: l => {
      if (!l.ft_trace || !l.ft_trace.length) return;
      ftC.o.x = l.ft_trace.map((_, i) => i); ftC.o.series[0].values = l.ft_trace;
      const a = l.stats && l.stats.avg_fps; ftC.o.hlines = a ? [{ y: 1000 / a, color: '--ink-3', label: `avg ${fmt(1000 / a, 1)} ms` }] : null;
      ftC.draw();
    },
    lvFpsC: l => {
      if (!l.fps_series || !l.fps_series.length) return;
      fpsC.o.x = l.fps_series.map(p => p[0]); fpsC.o.series[0].values = l.fps_series.map(p => p[1]);
      const s = l.stats || {};
      fpsC.o.hlines = [s.avg_fps ? { y: s.avg_fps, color: '--ink-2', label: `avg ${fmt(s.avg_fps)}` } : null, s.p1_low_fps ? { y: s.p1_low_fps, color: '--s2', label: `1% ${fmt(s.p1_low_fps)}` } : null].filter(Boolean);
      fpsC.draw();
    },
    lvPw: l => { const ss = l.sensor_series || {}; if (!(ss.t && ss.t.length > 1)) return; pwC.o.x = ss.t; pwC.o.series[0].values = ss.gpu_power || ss.t.map(() => null); pwC.draw(); },
    lvT: l => {
      const ss = l.sensor_series || {}; if (!(ss.t && ss.t.length > 1)) return;
      tC.o.x = ss.t; tC.o.series[0].values = ss.gpu_temp || ss.t.map(() => null); tC.o.series[1].values = ss.gpu_mem_temp || ss.t.map(() => null); tC.o.series[2].values = ss.cpu_temp || ss.t.map(() => null); tC.draw();
    },
    lvU: l => { const ss = l.sensor_series || {}; if (!(ss.t && ss.t.length > 1)) return; uC.o.x = ss.t; uC.o.series[0].values = ss.gpu_load || ss.t.map(() => null); uC.o.series[1].values = ss.cpu_usage || ss.t.map(() => null); uC.draw(); },
  };
  const vis = new Set();
  const io = window.IntersectionObserver ? new IntersectionObserver(ents => ents.forEach(e => {
    const id = e.target.id;
    if (e.isIntersecting) { const was = vis.has(id); vis.add(id); if (!was && lastL && DRAW[id]) DRAW[id](lastL); } else vis.delete(id);
  }), { rootMargin: '160px 0px' }) : null;
  Object.keys(DRAW).forEach(id => { const el = $(id); if (io && el) io.observe(el); });
  let firstTick = true;
  const stop = () => { clearInterval(liveTimer); liveTimer = null; if (io) io.disconnect(); };
  const tick = async () => {
    if (G.page !== 'live') { stop(); return; }
    if (document.hidden) return;          // minimised or behind the game: no polling, no redrawing
    let l; try { l = await api('/api/live'); } catch (e) { return; }
    if (G.page !== 'live' || !$('lvFps')) { stop(); return; }
    if (!l.active) { stop(); toast('Session ended, saving it now', 3200, 'good'); return route(true); }
    lastL = l; started = l.started;
    const anim = lvLively();
    lv.classList.toggle('lv-anim', anim);
    const s = l.stats || {}, fps = l.fps_now || null;
    // scale: from the cap (this session's, or the last one's if it still fits), else from what the game reaches; it only grows
    const series = (l.fps_series || []).map(p => p[1]);
    const cap = lvCap(series, gm && gm.last && gm.last.capped ? gm.last.cap_fps : null);
    const peak = Math.max(fps || 0, s.avg_fps || 0, ...series.filter(v => v != null && isFinite(v)));
    const [sm, mj] = lvScaleFor(Math.max(60, (cap || peak) * (cap ? 1.04 : 1.1)));
    if (sm > scaleMax || (cap && cap !== capNow)) { scaleMax = sm; scaleMajor = mj; }   // a newly found cap recalibrates the dial
    capNow = cap;
    const sig = scaleMax + '|' + capNow;
    if (sig !== scaleSig) { scaleSig = sig; paintScale(); }
    setArc(fps);
    setMark('lvMkAvg', s.avg_fps); setMark('lvMkP1', s.p1_low_fps); setMark('lvMkCap', capNow);
    setNum('lvFps', fps, 0, '', anim);
    $('lvFps').classList.toggle('dip', !!(fps && s.avg_fps && fps < s.avg_fps * 0.85));
    const ftRecent = (l.ft_trace || []).slice(-60).filter(v => v != null && isFinite(v)).sort((a, b) => a - b);
    $('lvMs').textContent = ftRecent.length ? `${fmt(ftRecent[ftRecent.length >> 1], 1)} ms` : '';
    $('lvAvgV').textContent = s.avg_fps ? fmt(s.avg_fps) : '–';
    $('lvP1V').textContent = s.p1_low_fps ? fmt(s.p1_low_fps) : '–';
    $('lvCapK').hidden = !capNow; if (capNow) $('lvCapV').textContent = fmt(capNow);
    $('lvLatK').hidden = l.pc_latency_now == null; if (l.pc_latency_now != null) $('lvLatV').textContent = `${fmt(l.pc_latency_now, 1)} ms`;
    $('lvBusy').textContent = s.frame_gen ? 'Frame generation on: lows and stutter follow the real frames'
      : l.gpu_busy_now != null ? `GPU busy ${fmt(l.gpu_busy_now)}% of each frame` : (l.frames_live ? '' : 'Waiting for frames from PresentMon');
    // the four instruments, each against your usual in this game
    setNum('lvP1', s.p1_low_fps || null, 0, '<small>fps</small>', anim);
    lvSetRange('lvP1R', s.p1_low_fps, gm && gm.median_p1, gm && gm.best_p1);
    $('lvP1D').innerHTML = gm && gm.median_p1 && s.p1_low_fps ? `${lvVs(s.p1_low_fps, gm.median_p1)}${gm.best_p1 ? ` · best <span class="delta pb">${fmt(gm.best_p1)}</span>` : ''}` : (s.avg_fps ? `Average ${fmt(s.avg_fps)} fps` : '&nbsp;');
    const gc = GRADE_C[s.grade] || 'var(--s1)';
    $('lvScT').style.setProperty('--kc', gc);
    setNum('lvSc', s.score != null ? s.score : null, 0, '<small>/100</small>', anim);
    lvSetRange('lvScR', s.score, gm && gm.median_score, null, 100);
    $('lvScD').innerHTML = s.grade ? `<b style="color:${gc}">${esc(s.grade)}</b>${gm && gm.median_score ? ` · usual ${fmt(gm.median_score)}` : ''}` : '&nbsp;';
    setNum('lvH', s.hitches_per_min != null ? s.hitches_per_min : null, 1, '<small>/min</small>', anim);
    $('lvHD').textContent = s.big_hitches != null ? `${fmt(s.big_hitches)} big (50 ms+), ${fmt(s.hitches || 0)} in all` : '';
    const newH = prevHitches != null && s.hitches != null ? Math.max(0, s.hitches - prevHitches) : 0;
    hitchHist.shift(); hitchHist.push(newH);
    hEls.forEach((el, i) => { const n = hitchHist[i]; el.className = n ? (n > 1 ? 'h2' : 'h1') : ''; });
    setNum('lvPace', s.pace10_pct != null ? s.pace10_pct : null, 1, '<small>%</small>', anim);
    lvSetRange('lvPaceR', s.pace10_pct, gm && gm.last && gm.last.pace_pct, null, 100);
    $('lvPaceD').innerHTML = s.frames ? `${fmt(s.frames)} frames checked${gm && gm.last && gm.last.pace_pct ? ` · last time ${fmt(gm.last.pace_pct, 1)}%` : ''}` : '&nbsp;';
    const recentPeak = l.ft_trace && l.ft_trace.length ? Math.max(...l.ft_trace.slice(-30).filter(v => v != null)) : 0;
    if (prevBig != null && (s.big_hitches || 0) > prevBig) pulse('spike-crit');
    else if ((prevHitches != null && (s.hitches || 0) > prevHitches) || recentPeak >= 45) pulse('spike-warn');
    prevHitches = s.hitches ?? prevHitches; prevBig = s.big_hitches ?? prevBig;
    $('lvCount').textContent = l.counting_in > 0
      ? `The numbers start counting in ${fmtClock(l.counting_in)}. The start of a session (menus, loading) isn't counted, and nor is the end when you quit; the graphs show everything.`
      : (!l.frames_live && l.presentmon_error ? `PresentMon: ${l.presentmon_error}` : '');
    $('lvSub').textContent = `Started at ${fmtTime(l.started)}${s.active_s ? `, ${fmtDur(s.active_s)} of play counted so far` : ''}`;
    // benchmark run: the button, the pill in the banner, and the lap board
    seg.classList.toggle('danger', !!l.segment); seg.classList.toggle('primary', !l.segment);
    seg.innerHTML = l.segment ? `${LV_I.stop}<span>Stop ${esc(l.segment.name)}</span>` : `${LV_I.flag}<span>Start benchmark run</span>`;
    const rp = $('lvRunPill'); rp.hidden = !l.segment; if (l.segment) rp.textContent = `${l.segment.name} ${fmtClock(l.segment.elapsed)}`;
    const isOpen = i => !!l.segment && i === l.runs.length - 1;
    const closed = l.runs.filter((_, i) => !isOpen(i)), bestLen = closed.length ? Math.max(...closed.map(r => r.length)) : 0;
    const rs = closed.map(r => r.name + Math.floor(r.length)).join('|') + (l.segment ? '*' + l.segment.name : '');
    const wOf = len => (bestLen ? Math.min(1, len / bestLen) : 1).toFixed(3);
    if (rs !== runsSig) {               // the board is rebuilt only when a run starts or ends; a running lap just ticks
      runsSig = rs;
      $('lvRuns').innerHTML = `<div class="sec-h"><h2>Benchmark runs ${info(TIPS.benchrun)}</h2><span class="muted" id="lvBmHint">${esc(bmHint())}</span></div>` +
        (l.runs.length ? `<div class="lv-laps">${l.runs.map((r, i) => { const open = isOpen(i);
          return `<div class="lap${open ? ' open' : ''}"><span class="n tnum">${i + 1}</span><span class="nm">${open ? '<span class="dot rec"></span>' : ''}${esc(r.name)}</span><span class="bar"><i style="--w:${wOf(r.length)}"></i></span><span class="t tnum">${fmtClock(r.length)}</span></div>`; }).join('')}</div>`
          : '<p class="muted">None yet. Runs give you clean, repeatable numbers to compare between overclock profiles.</p>');
    } else if (l.segment) {
      const lap = document.querySelector('#lvRuns .lap.open');
      if (lap) { lap.querySelector('.t').textContent = fmtClock(l.segment.elapsed); lap.querySelector('.bar i').style.setProperty('--w', wOf(l.segment.elapsed)); }
    }
    // hardware cluster
    const sens = l.sensors || {};
    const shown = SENS.filter(x => sens[x.key] != null), sg = $('lvSens');
    const ssig = shown.map(x => x.key).join(',');
    if (ssig !== sensSig) {
      sensSig = ssig;
      sg.innerHTML = shown.map(x => x.ring
        ? `<div class="lv-sn">${ringGauge({ id: 'lvRg_' + x.key, value: sens[x.key], max: x.ring.max, unit: x.unit, dec: x.dec, size: 'xs', live: true, color: gaugeColor(x.ring.kind, sens[x.key]), label: x.label, tip: x.tip })}</div>`
        : `<div class="lv-sn lv-read" id="lvTl_${x.key}"><div class="l">${esc(x.label)}${x.tip ? info(x.tip) : ''}</div><div class="v tnum">${fmt(sens[x.key], x.dec)}<small>${esc(x.unit)}</small></div></div>`).join('') ||
        `<div class="muted">${l.hwinfo_error ? esc(l.hwinfo_error) : 'Waiting for HWiNFO samples'}</div>`;
    } else {
      shown.forEach(x => {
        if (x.ring) updateRing('lvRg_' + x.key, sens[x.key], { max: x.ring.max, unit: x.unit, dec: x.dec, color: gaugeColor(x.ring.kind, sens[x.key]) });
        else { const v = document.querySelector(`#lvTl_${x.key} .v`); if (v) v.innerHTML = `${fmt(sens[x.key], x.dec)}<small>${esc(x.unit)}</small>`; }
      });
    }
    $('lvHwNote').textContent = l.hwinfo_error ? l.hwinfo_error : 'live from HWiNFO, once a second';
    Object.keys(DRAW).forEach(id => { if (firstTick || !io || vis.has(id)) DRAW[id](l); });
    firstTick = false;
  };
  const clock = () => { const c = $('lvClock'); if (c) c.textContent = fmtClock(Date.now() / 1000 - started); };
  await tick(); clock();
  if (G.page !== 'live') return;
  clearInterval(liveTimer);
  liveTimer = setInterval(() => { tick(); clock(); }, 1000);
};

// ---------------------------------------------------------------- compare
const CMP_COLORS = ['--s1', '--s2', '--s3', '--s4'];
function cmpResample(srcT, srcV, grid, scale, maxGap) {
  if (!srcT || !srcT.length) return grid.map(() => null);
  const ts = srcT.map(t => t * scale), last = ts[ts.length - 1], first = ts[0];
  let j = 0;
  return grid.map(x => {
    if (x < first - maxGap || x > last + maxGap) return null;
    while (j < ts.length - 1 && ts[j + 1] < x) j++;
    const a = ts[j], b = ts[j + 1];
    if (b != null && x >= a && x <= b && b - a <= maxGap * 4) {
      const f = (b === a) ? 0 : (x - a) / (b - a);
      return srcV[j] + (srcV[j + 1] - srcV[j]) * f;
    }
    if (Math.abs(a - x) <= maxGap) return srcV[j];
    if (b != null && Math.abs(b - x) <= maxGap) return srcV[j + 1];
    return null;
  });
}
// head to head: each run as a card (score, grade, the key numbers, how many rows of the table it wins) and, for two
// runs, a one-line verdict of what changed against the first
function cmpVs(I, rows, label) {
  const scored = rows.filter(r => r[3] != null), wins = I.map(() => 0);
  let counted = 0;
  scored.forEach(([, f, , hb]) => {
    const vals = I.map(f), ok = vals.filter(v => v != null);
    if (ok.length < 2) return;
    counted++;
    const best = hb ? Math.max(...ok) : Math.min(...ok);
    if (ok.every(v => v === best)) return;              // level everywhere: nobody takes that row
    vals.forEach((v, k) => { if (v === best) wins[k]++; });
  });
  // the badge goes to the smoothest run (a plain fact), not the most rows won: cooler or lighter runs win rows too
  const sc = I.map(it => (it.m || {}).score ?? null), hi = Math.max(...sc.filter(v => v != null));
  const champ = sc.filter(v => v === hi).length === 1 ? sc.indexOf(hi) : -1;
  const card = (it, k) => {
    const m = it.m || {}, g = m.grade || '', art = it.art && (it.art.header || it.art.hero);
    return `<div class="vs-c${k === champ ? ' win' : ''}" style="--kc:var(${CMP_COLORS[k]})">
      <div class="vs-art" style="${art ? `background-image:url('${esc(art)}')` : `background:${phBg(it.game_key)}`}"></div>
      ${k === champ ? `<span class="vs-crown">${ICON.record}Smoothest</span>` : ''}
      <div class="vs-b">
        <div class="vs-l"><i></i><span>${esc(label(it))}</span></div>
        <div class="vs-score"><b class="tnum"${m.score != null ? ` data-roll="${m.score}" data-dec="0"` : ''}>${fmt(m.score)}</b>${g ? `<span class="vs-g" style="--gc:${GRADE_C[g] || 'var(--ink-3)'}">${esc(g)}</span>` : ''}<span class="vs-sl">smoothness</span></div>
        <div class="vs-m"><span><b>${fmt(m.avg_fps)}</b>avg fps</span><span><b>${fmt(m.p1_fps)}</b>1% low</span><span><b>${fmt(m.hitches_pm, 1)}</b>hitches/min</span><span><b>${fmt(m.gpu_power)}</b>W</span></div>
        <div class="vs-w"><div class="vs-bar"><i style="width:${counted ? (wins[k] / counted * 100).toFixed(1) : 0}%"></i></div><span><b class="tnum">${wins[k]}</b> of ${counted} rows won</span></div>
      </div></div>`;
  };
  let verdict = '';
  if (I.length === 2) {
    const A = I[0].m || {}, B = I[1].m || {};
    const diffs = [['average fps', A.avg_fps, B.avg_fps, true], ['1% lows', A.p1_fps, B.p1_fps, true], ['0.1% lows', A.p01_fps, B.p01_fps, true],
      ['hitches', A.hitches_pm, B.hitches_pm, false], ['GPU power', A.gpu_power, B.gpu_power, false], ['GPU peak temperature', A.gpu_temp_max, B.gpu_temp_max, false]]
      .filter(x => x[1] && x[2] != null).map(([n, a, b, hb]) => ({ n, d: (b / a - 1) * 100, good: (b - a) * (hb ? 1 : -1) > 0 }))
      .filter(c => Math.abs(c.d) >= 1).sort((x, y) => Math.abs(y.d) - Math.abs(x.d));
    const say = c => `<b class="${c.good ? 'up' : 'down'}">${fmt(Math.abs(c.d), 1)}% ${c.n === 'hitches' ? (c.d < 0 ? 'fewer' : 'more') : (c.d > 0 ? 'higher' : 'lower')}</b> ${c.n}`;
    const ups = diffs.filter(c => c.good).slice(0, 2), downs = diffs.filter(c => !c.good).slice(0, 2);
    verdict = `<p class="vs-v">${!diffs.length ? 'Practically identical: nothing differs by more than 1%.'
      : `Against the first, <span class="vs-k" style="--kc:var(${CMP_COLORS[1]})">${esc(label(I[1]))}</span> had ${ups.map(say).join(' and ')}${ups.length && downs.length ? ', but ' : ''}${downs.map(say).join(' and ')}.`}</p>`;
  }
  return `<div class="vs n${I.length}">${I.map((it, k) => (k && I.length === 2 ? '<div class="vs-x" aria-hidden="true">VS</div>' : '') + card(it, k)).join('')}</div>${verdict}`;
}
PAGES.compare = async function (arg) {
  const ids = (arg || '').split(',').filter(Boolean);
  const recent = (await api('/api/sessions?limit=80')).sessions;
  if (ids.length < 2) {
    // one game at a time is the usual comparison: chips for the games in the last 80 sessions, busiest first
    const gs = {};
    recent.forEach(s => { const g = gs[s.game_key] = gs[s.game_key] || { key: s.game_key, name: s.game_name, art: s.art, n: 0 }; g.n++; });
    const games = Object.values(gs).sort((a, b) => b.n - a.n || a.name.localeCompare(b.name));
    let pickG = games.some(g => g.key === G.cmpGame) ? G.cmpGame : '';
    $app.innerHTML = `<div class="topline"><div><h1>Compare</h1><p class="sub">Pick two to four sessions or benchmark runs.</p></div></div>
      ${games.length > 1 ? `<div class="cmp-gf" role="group" aria-label="Show one game">
        <button class="cmp-g" data-g="">All games<b>${recent.length}</b></button>
        ${games.map(g => `<button class="cmp-g" data-g="${esc(g.key)}" title="${esc(g.name)}">${thumb(g.art, g.key, g.name)}<span>${esc(g.name)}</span><b>${g.n}</b></button>`).join('')}</div>` : ''}
      <div class="card" id="cmpT"></div>`;
    const draw = () => {
      $app.querySelectorAll('.cmp-g').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.g === pickG)));
      const t = document.getElementById('cmpT');
      t.innerHTML = sessionTable(pickG ? recent.filter(s => s.game_key === pickG) : recent, { select: true, legend: false, byDay: true, game: !pickG });
      bindRows(t);
    };
    $app.querySelectorAll('.cmp-g').forEach(b => b.addEventListener('click', () => { pickG = b.dataset.g; G.cmpGame = pickG; draw(); }));
    draw(); compareBar(); return;
  }
  const d = await api('/api/compare?ids=' + ids.map(encodeURIComponent).join(','));
  const I = d.items;
  const sameGame = new Set(I.map(i => i.game_key)).size === 1;
  const label = (it) => [it.label, sameGame ? null : it.game, it.profile, dt(it.start_ts, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })].filter(Boolean).join(', ');
  const rows = [
    ['Smoothness', it => it.m.score, 0, true, TIPS.score], ['Average fps', it => it.m.avg_fps, 0, true, TIPS.avg], ['1% low', it => it.m.p1_fps, 0, true, TIPS.p1],
    ['0.1% low', it => it.m.p01_fps, 0, true, TIPS.p01], ['Hitches per minute', it => it.m.hitches_pm, 1, false, TIPS.hitch], ['Frames of 50 ms or more', it => it.m.big_hitches, 0, false, 'Visible freezes lasting 50 milliseconds or longer (under 20 fps for that moment). Zero is ideal.'],
    ['GPU busy (% of frames)', it => it.m.gpu_bound_pct, 0, null, TIPS.gpubusy], ['GPU clock under load', it => it.m.gpu_clock_load, 0, true, TIPS.clocks],
    ['GPU power', it => it.m.gpu_power, 0, false, TIPS.gpupower], ['FPS per watt', it => it.m.avg_fps && it.m.gpu_power ? it.m.avg_fps / it.m.gpu_power : null, 3, true, 'How many frames per second you get for each watt of GPU power. Higher means better efficiency.'],
    ['GPU core peak °C', it => it.m.gpu_temp_max, 0, false, TIPS.gputemp], ['GPU memory peak °C', it => it.m.gpu_mem_temp_max, 0, false, TIPS.vramtemp], ['CPU peak °C', it => it.m.cpu_temp_max, 0, false, TIPS.cputemp],
  ];
  const ctxRows = [['Overclock profile', it => it.profile, TIPS.profile], ['Date', it => fmtWhen(it.start_ts)], ['Length', it => it.segment ? fmtClock(it.segment.length_s) : fmtDur(it.duration_s)],
    ['Driver', it => it.context.driver], ['DLSS', it => (it.context.upscaler_dlls || {})['DLSS Super Resolution']], ['Power limit', it => it.context.power_limit_w ? fmt(it.context.power_limit_w) + ' W' : null, TIPS.powerlimit],
    ['GPU memory clock', it => it.fingerprint?.mem_clock ? fmt(it.fingerprint.mem_clock) + ' MHz' : null, TIPS.vramoc], ['Highest GPU voltage', it => it.fingerprint?.v_max ? fmt(it.fingerprint.v_max, 3) + ' V' : null, TIPS.gpuvolt]];
  const withTs = I.filter(it => it.series && Object.keys(it.series).length);
  $app.innerHTML = `<div class="topline"><div><h1>Compare</h1><p class="sub">The first column is the reference. Differences are shown against it.</p></div>
      <div class="toolbar"><button class="btn primary" id="cmpAsk">Ask Claude to compare</button><button class="btn" id="cmpShare">Share card</button><button class="btn" id="cmpClear">Start over</button></div></div>
    ${I.length <= 4 ? cmpVs(I, rows, label) : `<div class="chips" style="margin-bottom:16px">${I.map((it, k) => `<span class="chip"><span class="key" style="background:var(${CMP_COLORS[k]})"></span>${esc(label(it))}</span>`).join('')}</div>`}
    <div class="card"><div class="tablewrap"><table><thead><tr><th></th>${I.map((it, k) => `<th class="n" style="white-space:normal;min-width:120px"><span class="key" style="display:inline-block;width:12px;height:3px;background:var(${CMP_COLORS[k]});margin-right:6px;vertical-align:middle"></span>${esc(label(it))}</th>`).join('')}</tr></thead><tbody>
      ${rows.map(([name, f, dd, hb, tip]) => { const vals = I.map(f); const ref = vals[0];
        const ok = vals.filter(v => v != null); const bestV = hb == null || !ok.length ? null : (hb ? Math.max(...ok) : Math.min(...ok));
        return `<tr><td>${esc(name)}${tip ? ' ' + info(tip) : ''}</td>${vals.map((v, k) => `<td class="n ${v != null && v === bestV && I.length > 1 ? 'pb' : ''}">${fmt(v, dd)}${k && v != null && ref ? ` <span class="delta ${hb == null ? '' : ((v - ref) * (hb ? 1 : -1) > 0 ? 'better' : (v - ref) * (hb ? 1 : -1) < 0 ? 'worse' : '')}" style="font-size:12px">${signed((v / ref - 1) * 100, 1)}</span>` : ''}</td>`).join('')}</tr>`; }).join('')}
      ${ctxRows.map(([name, f, tip]) => `<tr><td class="ink2">${esc(name)}${tip ? ' ' + info(tip) : ''}</td>${I.map(it => `<td class="n ink2">${esc(f(it) ?? '–')}</td>`).join('')}</tr>`).join('')}
    </tbody></table></div><div class="legend-line"><span><i style="background:var(--pb)"></i>Best in this comparison</span></div></div>
    ${withTs.length >= 2 ? `<div class="sec card flush" id="cmpTsCard">
      <div class="sec-h" style="padding:16px 18px 8px">
        <div><h2>Overlaid telemetry ${info('Plots all selected sessions on top of each other so you can spot where one ran faster, cooler, or drew less power.')}</h2><span class="muted small">Drag to zoom · Ctrl+scroll · Shift+drag to pan · ←/→ to step</span></div>
        <div class="toolbar">
          <div class="seg-tabs" id="cmpAlign" role="group" aria-label="Time alignment">
            <button class="btn ghost" data-mode="time">Elapsed (t=0)</button>
            <button class="btn ghost" data-mode="pct">Progress (%)</button>
          </div>${info(TIPS.cmpalign)}
          <button class="btn ghost" id="cmpPan" disabled>Pan</button>
          <button class="btn" id="cmpBack" disabled title="Step back one zoom level (Backspace)">Step out</button>
          <button class="btn" id="cmpReset" disabled>Reset zoom</button>
        </div>
      </div>
      <div id="cmpLanes" class="lanes" style="padding:4px 18px 14px"></div>
    </div>` : ''}
    <div class="sec grid g2">
      <div class="card"><div class="sec-h"><h2>Frame-time percentiles ${info(TIPS.pctcurve)}</h2><span class="muted">lower and flatter is better; the right-hand end is the stutter</span></div><div id="cPct"></div></div>
      <div class="card"><div class="sec-h"><h2>Where the frames landed ${info(TIPS.fthist)}</h2><span class="muted">% of frames in each frame-time band</span></div><div id="cHist"></div></div>
    </div>`;
  document.getElementById('cmpClear').onclick = () => { G.compare.clear(); go('#/compare'); };
  document.getElementById('cmpAsk').onclick = () => askClaudeCompare(I.map(it => it.session_id || it.id));
  document.getElementById('cmpShare').onclick = () => Share.compare(I.map(it => ({ ...it, profile: it.segment ? `${it.profile}, ${it.segment.name}` : it.profile })), I.map(label).join(' vs '));
  if (withTs.length >= 2) {
    const durs = withTs.map(it => it.series_duration_s || 0).filter(v => v > 0);
    const anySeg = I.some(it => it.segment);
    const ratio = durs.length >= 2 ? Math.max(...durs) / Math.max(1, Math.min(...durs)) : 1;
    let alignMode = (anySeg || ratio <= 1.6) ? 'time' : 'pct';
    let tempKey = ['gpu_temp', 'gpu_mem_temp', 'cpu_temp'].find(k => withTs.some(it => it.series[k])) || 'gpu_temp';
    const cmpLanes = document.getElementById('cmpLanes');
    const sharedHz = [...new Set(I.map(it => it.display_hz).filter(Boolean))];
    const hz = sharedHz.length === 1 ? Number(sharedHz[0]) : null;
    const renderOverlay = () => {
      const grp = Charts.group('cmp');
      grp.charts = []; grp.domain = null; grp.zoomStack = []; grp.panMode = false; grp.sel = null;
      cmpLanes.innerHTML = '';
      const N = 300;
      const maxDur = Math.max(...withTs.map(it => it.series_duration_s || 1));
      const useMin = alignMode === 'time' && maxDur >= 180;
      const xMax = alignMode === 'pct' ? 100 : (useMin ? maxDur / 60 : maxDur);
      const grid = Array.from({ length: N }, (_, i) => xMax * i / (N - 1));
      const fmtX = alignMode === 'pct' ? v => `${fmt(v)}%` : (useMin ? fmtMin : v => fmtClock(v));
      const fmtHover = alignMode === 'pct' ? v => `${fmt(v, 1)}%` : (useMin ? v => fmtClock(v * 60) : v => fmtClock(v));
      const scaleFor = (it) => alignMode === 'pct' ? (100 / Math.max(1, it.series_duration_s || 1)) : (useMin ? 1 / 60 : 1);
      const maxGap = xMax / 25;
      const buildSeries = (key) => I.map((it, k) => {
        const s = it.series && it.series[key];
        if (!s || !s.t || !s.t.length) return null;
        return { name: label(it), color: CMP_COLORS[k], values: cmpResample(s.t, s.v, grid, scaleFor(it), maxGap) };
      }).filter(Boolean);
      const tempAvail = [['gpu_temp', 'GPU core'], ['gpu_mem_temp', 'GPU memory'], ['cpu_temp', 'CPU']].filter(([k]) => withTs.some(it => it.series[k]));
      const ftH = [{ y: 8.33, label: '8.33 ms (120 fps)', color: '--ink-3', alpha: .55 }, { y: 16.67, label: '16.67 ms (60 fps)', color: '--ink-3', alpha: .65 }, { y: 50, label: '50 ms', color: '--warning', alpha: .7 }];
      const fpsH = hz ? [{ y: hz, label: `${fmt(hz)} Hz monitor`, color: '--accent', alpha: .7, includeIfNear: true }] : [];
      const specs = [
        { key: 'fps', title: 'Frame rate', unit: 'fps', h: 145, fmtY: v => fmt(v), hlines: fpsH },
        { key: 'ft', title: 'Frame time (median)', unit: 'ms', h: 135, fmtY: v => fmt(v, 1), yZero: true, yCap: 100, hlines: ftH },
        { key: 'gpu_clock', title: 'GPU clock', unit: 'MHz', h: 115, fmtY: v => fmt(v) },
        { key: 'gpu_power', title: 'GPU power', unit: 'W', h: 115, fmtY: v => fmt(v) },
        tempAvail.length ? { key: tempKey, title: 'Temperature', unit: '°C', h: 120, fmtY: v => fmt(v, 1), tempTabs: tempAvail } : null,
      ].filter(Boolean);
      const charts = [];
      specs.forEach(sp => {
        const ser = buildSeries(sp.key);
        if (!ser.length) return;
        const box = document.createElement('div'); box.className = 'lane';
        const tabs = sp.tempTabs && sp.tempTabs.length > 1
          ? `<span class="seg-tabs sm">${sp.tempTabs.map(([k, n]) => `<button class="btn ghost ${k === tempKey ? 'on' : ''}" data-tk="${k}">${esc(n)}</button>`).join('')}</span>` : '';
        box.innerHTML = `<div class="lane-h"><span>${esc(sp.title)} ${tabs}</span><span class="muted">${esc(sp.unit)}</span></div><div></div>`;
        cmpLanes.append(box);
        const c = Charts.line(box.lastElementChild, {
          group: 'cmp', brush: true, zoomable: true, unit: sp.unit, x: grid, domain: [0, xMax],
          minSpan: alignMode === 'pct' ? 2 : (useMin ? 0.05 : 2),
          height: sp.h, yZero: sp.yZero, yCap: sp.yCap, fmtX, fmtHover, fmtY: sp.fmtY,
          hlines: sp.hlines, valueLabels: true, legend: false, tip: false, padLeft: 50, series: ser,
        });
        charts.push(c);
        const tabBox = box.querySelector('.seg-tabs');
        if (tabBox) syncPill(tabBox, tabBox.querySelector('.on'), true);
        box.querySelectorAll('[data-tk]').forEach(b => b.onclick = () => { tempKey = b.dataset.tk; renderOverlay(); });
      });
      charts.forEach((c, i) => { c.o.xAxis = i === charts.length - 1; c.draw(); });
      const syncCmpBtns = () => {
        const pan = document.getElementById('cmpPan'), bk = document.getElementById('cmpBack'), rs = document.getElementById('cmpReset');
        if (rs) rs.disabled = !grp.domain;
        if (bk) bk.disabled = !grp.zoomStack.length && !grp.domain;
        if (pan) { pan.disabled = !grp.domain; pan.classList.toggle('on', !!(grp.domain && grp.panMode)); }
      };
      grp.onSelect = (range) => { if (range && charts.length) charts[0].zoom(range); syncCmpBtns(); };
      grp.onZoom = () => syncCmpBtns();
      document.getElementById('cmpBack').onclick = () => { if (charts.length) charts[0].zoomBack(); syncCmpBtns(); };
      document.getElementById('cmpReset').onclick = () => { if (charts.length) charts[0].zoom(null); syncCmpBtns(); };
      document.getElementById('cmpPan').onclick = () => { if (!grp.domain) return; grp.panMode = !grp.panMode; syncCmpBtns(); };
      const alignBox = document.getElementById('cmpAlign');
      document.querySelectorAll('#cmpAlign [data-mode]').forEach(b => b.classList.toggle('on', b.dataset.mode === alignMode));
      if (alignBox) syncPill(alignBox, alignBox.querySelector('.on'), !alignBox._pilInit);
      if (alignBox) alignBox._pilInit = true;
      syncCmpBtns();
    };
    document.querySelectorAll('#cmpAlign [data-mode]').forEach(b => b.onclick = () => { alignMode = b.dataset.mode; renderOverlay(); });
    renderOverlay();
    Charts.bindKeys('cmp', cmpLanes);
  }
  const withCurve = I.filter(it => it.pct_curve);
  if (withCurve.length) {
    const keep = (c) => c.filter(p => p[0] > 0 && p[0] < 100);
    const pcts = keep(withCurve[0].pct_curve).map(p => p[0]);
    Charts.line(document.getElementById('cPct'), { x: pcts.map((_, i) => i), xLabels: pcts.map(p => p + '%'), markers: true, height: 250, unit: 'ms', fmtY: v => fmt(v, 2),
      hlines: [{ y: 8.33, label: '8.33 ms', color: '--ink-3', alpha: .55 }, { y: 16.67, label: '16.67 ms', color: '--ink-3', alpha: .65 }, { y: 50, label: '50 ms', color: '--warning', alpha: .7 }],
      tipLabels: pcts.map(p => `${p}th percentile frame (${p === 99 ? '1% low' : p === 99.9 ? '0.1% low' : 'slower than ' + p + '% of frames'})`),
      series: withCurve.map(it => ({ name: label(it), color: CMP_COLORS[I.indexOf(it)], values: keep(it.pct_curve).map(p => p[1]) })) });
  } else document.getElementById('cPct').innerHTML = '<p class="muted">Per-frame data isn\'t available for these sessions any more.</p>';
  const withHist = I.filter(it => it.hist);
  if (withHist.length) {
    const H = withHist[0].hist.filter(h => h.lo < 100);
    Charts.bars(document.getElementById('cHist'), { labels: H.map(h => `${h.lo}-${h.hi}`), height: 250, yCap: 100, unit: '%', fmt: v => fmt(v, 1),
      tipLabel: i => `${H[i].lo}-${H[i].hi} ms`, series: withHist.map(it => ({ name: label(it), color: CMP_COLORS[I.indexOf(it)], values: it.hist.filter(h => h.lo < 100).map(h => h.pct) })) });
  }
};

// ---------------------------------------------------------------- health
// At a glance: each vital's latest reading against a comfortable range (judged on the last 10 sessions), its typical
// and worst values, and its history as a sparkline; then a one-line verdict over all of them.
const HL_V = [
  // key, label, unit, decimals, [watch from, check from], higher is worse, what the range means
  ['gpu_temp_max', 'GPU core peak', '°C', 0, [83, 88], true, 'Hottest GPU core reading of each session. Comfortable under 83 °C; graphics cards start holding their clocks back near 90 °C.'],
  ['gpu_mem_temp_max', 'GPU memory peak', '°C', 0, [96, 104], true, 'Hottest memory junction reading of each session. Comfortable under 96 °C.'],
  ['cpu_temp_max', 'CPU peak', '°C', 0, [85, 92], true, 'Hottest CPU reading of each session. Comfortable under 85 °C.'],
  ['pin_max', '12V-2x6 highest pin', 'A', 2, [9.2, 9.8], true, 'Highest current on any one pin of the GPU power connector in each session. Each pin is rated for 9.2 A.'],
  ['v16_min', '16-pin lowest voltage', 'V', 2, [11.6, 11.45], false, 'Lowest 12 V input reading of each session. Power supplies are allowed to dip to 11.4 V.'],
];
const HL_ST = { good: ['var(--good)', 'Healthy', '--good'], warning: ['var(--warning)', 'Watch', '--warning'], critical: ['var(--critical)', 'Check', '--critical'] };
const HL_HEART = '<svg viewBox="0 0 24 24"><path d="M20.8 8.6c0 5.2-8.8 10.9-8.8 10.9S3.2 13.8 3.2 8.6A4.6 4.6 0 0 1 12 6.4a4.6 4.6 0 0 1 8.8 2.2z"/><path d="M3.6 12.2h4.2l1.6-3 2.4 6 1.8-4h6.8"/></svg>';
function hlVitals(d) {
  const S = d.sessions, recent = S.slice(-10), now = Date.now() / 1000;
  const med = a => { const b = [...a].sort((x, y) => x - y), n = b.length; return n % 2 ? b[(n - 1) / 2] : (b[n / 2 - 1] + b[n / 2]) / 2; };
  const tiles = HL_V.filter(v => v[0] !== 'pin_max' || feat('pins')).map(([key, label, unit, dec, z, hi, tip]) => {
    const all = S.map(s => s[key]).filter(v => v != null), rec = recent.map(s => s[key]).filter(v => v != null);
    if (!all.length) return null;
    const latest = [...S].reverse().find(s => s[key] != null)[key];
    const worstRec = rec.length ? (hi ? Math.max(...rec) : Math.min(...rec)) : latest;
    const level = hi ? (worstRec >= z[1] ? 'critical' : worstRec >= z[0] ? 'warning' : 'good') : (worstRec <= z[1] ? 'critical' : worstRec <= z[0] ? 'warning' : 'good');
    const worst = hi ? Math.max(...all) : Math.min(...all);
    return { label, level, tip, html: `<div class="v" data-roll="${latest}" data-dec="${dec}">${fmt(latest, dec)}<small>${unit}</small></div>
      <div class="s">typical ${fmt(med(all), dec)} · ${hi ? 'highest' : 'lowest'} ${fmt(worst, dec)} ${unit}</div>
      <canvas data-hl="${esc(JSON.stringify(S.map(s => s[key])))}" data-c="${HL_ST[level][2]}" aria-hidden="true"></canvas>` };
  }).filter(Boolean);
  // stability: crashes, driver resets and hardware errors over the last 30 days
  const ev = d.events || [], ev30 = ev.filter(e => e.ts >= now - 30 * 86400);
  const crashes = ev30.filter(e => e.kind !== 'whea').length, whea = ev30.filter(e => e.kind === 'whea').reduce((t, e) => t + (e.count || 1), 0);
  const lastEv = ev.length ? Math.max(...ev.map(e => e.ts)) : null, since = lastEv ? Math.floor((now - lastEv) / 86400) : null;
  const stLevel = whea ? 'critical' : crashes ? 'warning' : 'good';
  tiles.push({ label: 'Stability', level: stLevel, tip: 'Game crashes, graphics driver resets and Windows hardware errors (WHEA) over the last 30 days. Hardware errors count most: they usually mean an unstable overclock or undervolt.',
    html: `<div class="v">${since == null ? 'No crashes' : since === 0 ? 'Today' : `<span data-roll="${since}" data-dec="0">${since}</span><small>day${since === 1 ? '' : 's'}</small>`}</div>
      <div class="s">${since == null ? 'nothing logged yet' : `since the last ${(CRASH[ev.find(e => e.ts === lastEv).kind] || 'hardware error').toLowerCase()}`} · ${crashes ? `${crashes} crash${crashes === 1 ? '' : 'es'} or reset${crashes === 1 ? '' : 's'}` : 'none'} in 30 days${whea ? `, ${whea} WHEA` : ''}</div>
      <div class="hl-dots" aria-hidden="true">${recent.map(s => { const e = ev.find(x => x.id === s.id); return `<i class="${e ? (e.kind === 'whea' ? 'c' : 'w') : ''}" title="${esc(fmtDay(s.ts) + ', ' + s.game)}"></i>`; }).join('')}</div>` });
  const bad = tiles.filter(t => t.level !== 'good'), worstL = bad.some(t => t.level === 'critical') ? 'critical' : bad.length ? 'warning' : 'good';
  const steady = (d.trends || []).filter(t => t.level === 'good').length, nTr = (d.trends || []).length;
  const head = !bad.length ? 'Everything looks healthy' : `${bad.length} thing${bad.length === 1 ? '' : 's'} to keep an eye on`;
  const sub = !bad.length ? 'Temperatures, power delivery and stability are all in a comfortable range over your last 10 sessions.'
    : `${bad.map(t => t.label).join(', ')}. Open the charts below to see when it happened.`;
  return `<div class="hl-top">
    <div class="card hl-verdict" style="--st:${HL_ST[worstL][0]}"><span class="ic">${HL_HEART}</span>
      <div><h2>${head}</h2><p class="small ink2">${esc(sub)}</p></div>
      <div class="chips"><span class="chip">${S.length} sessions checked</span>${nTr ? `<span class="chip">Ageing: ${steady} of ${nTr} steady</span>` : ''}</div></div>
    <div class="hl-vitals">${tiles.map(t => `<div class="card hl-v" style="--st:${HL_ST[t.level][0]}"><div class="l"><span>${esc(t.label)} ${info(t.tip)}</span><span class="st"><i></i>${HL_ST[t.level][1]}</span></div>${t.html}</div>`).join('')}</div>
  </div>`;
}
// Each sensor drawn faintly, session by session, under a bold average of the seven sessions around each one, so a slow
// creep (dust, tired paste, a connector warming up) stands out from the session-to-session noise. Too few sessions: as is.
function hlTrend(series, n) {
  if (n < 8) return series;
  return series.flatMap(s => {
    const v = s.values, avg = v.map((_, i) => {
      const w = v.slice(Math.max(0, i - 3), i + 4).filter(x => x != null && isFinite(x));
      return w.length >= 3 ? w.reduce((a, b) => a + b, 0) / w.length : null;
    });
    return [{ ...s, alpha: .4, width: 1.25, markerAlpha: .5 }, { name: s.name + ', average', color: s.color, values: avg, width: 2.6, glow: true, markers: false, tip: false, legend: false }];
  });
}
PAGES.health = async function () {
  if (FEAT_READY) await FEAT_READY;
  const d = await api('/api/health');
  if (!feat('pins')) d.trends = (d.trends || []).filter(t => !['spread_per_100w', 'conn_temp_max'].includes(t.key));   // connector parts hidden (This PC)
  const S = d.sessions;
  if (!S.length) { $app.innerHTML = `<div class="topline"><div><h1>Health</h1></div></div><div class="card empty">${emptyIco('health')}<h2>No sessions yet</h2></div>`; return; }
  const common = { x: S.map((_, i) => i), xLabels: S.map(s => fmtDay(s.ts)), tipLabels: S.map(s => `${fmtWhen(s.ts)}, ${s.game}`), markers: true, height: 220, onClick: i => go('#/session/' + encodeURIComponent(S[i].id)) };
  const hasPins = S.some(s => s.pin_max != null), has16 = S.some(s => s.v16_min != null);
  // the connector cards only on a PC with per-pin sensors (Settings, This PC); the 16-pin voltage whenever the card reports it
  const showPins = feat('pins'), show16 = has16 || showPins;
  const hasMem = S.some(s => s.vram_max != null || s.ram_max != null), hasPow = S.some(s => s.gpu_power != null), vt = d.vram_total_mb;
  $app.innerHTML = `<div class="topline"><div><h1>Health</h1><p class="sub">Temperatures, power delivery and stability across your last ${S.length} sessions. Click a point to open that session.${S.length >= 8 ? ' Thin lines are single sessions, bold ones the average of the seven around each.' : ''}</p></div></div>
    ${hlVitals(d)}
    <div class="grid g2">
      <div class="card"><div class="sec-h"><h2>Peak temperatures ${info('The single hottest temperature reached by your GPU core, GPU memory, and CPU during each session. Helps catch cooling issues early.')}</h2><span class="muted">°C, hottest moment of each session</span></div><div id="hPeak"></div></div>
      <div class="card"><div class="sec-h"><h2>Temperatures under load ${info('Average temperatures while the GPU was actively working. If these slowly creep up over months at the same wattage, dust buildup or ageing thermal paste may be the reason.')}</h2><span class="muted">°C, average while the GPU was busy. Creeping up at the same power can mean dust or tired paste</span></div><div id="hLoad"></div></div>
      ${hasMem ? `<div class="card"><div class="sec-h"><h2>Memory use</h2><span class="muted">GB, the most each session used${vt ? `. Your graphics card has ${fmt(vt / 1024)} GB` : ''}</span></div><div id="hMem"></div></div>` : ''}
      ${hasPow ? `<div class="card"><div class="sec-h"><h2>Graphics card power</h2><span class="muted">W, average while the GPU was busy. A sudden change usually means a new power limit, driver or setting</span></div><div id="hPow"></div></div>` : ''}
      ${showPins ? `<div class="card"><div class="sec-h"><h2>12V-2x6 connector ${info(TIPS.conn12v)}</h2><span class="muted">A, highest single pin and the worst gap between pins in each session. The Ageing section below compares the gap at the same power</span></div><div id="hPin"></div></div>` : ''}
      ${show16 ? `<div class="card"${showPins ? '' : ' style="grid-column:1 / -1"'}><div class="sec-h"><h2>16-pin input voltage ${info(TIPS.v16)}</h2><span class="muted">V, lowest reading per session</span></div><div id="hV"></div></div>` : ''}
    </div>
    <div class="sec card"><div class="sec-h"><h2>Ageing ${info(TIPS.ageing)}</h2><span class="muted">gaps that slowly grow as paste, pads and fans age, compared with your earliest sessions</span></div>
      ${(d.trends || []).length ? `<div class="trends">${d.trends.map(t => `<div class="trend">${t.level === 'good' ? badge('good', 'steady') : badge(t.level === 'info' ? 'warning' : t.level, 'changing')}
        <div class="t">${esc(t.label)}</div><div class="tnum">${fmt(t.first, t.unit === 'A' ? 2 : t.unit === 'RPM' ? 0 : 1)} to <b>${fmt(t.last, t.unit === 'A' ? 2 : t.unit === 'RPM' ? 0 : 1)}</b> ${esc(t.unit)}</div>${t.advice ? `<div class="small ink2">${esc(t.advice)}</div>` : ''}</div>`).join('')}</div>`
        : `<p class="muted">Needs at least 10 sessions over two weeks before it can say whether anything is drifting. Until then the charts below fill in session by session.</p>`}
      <div class="grid g2" style="margin-top:14px"><div><div class="small ink2">GPU hot spot and memory above the core, °C under load ${info('How many degrees hotter the GPU\'s internal hotspot (or memory chips) run compared to the main core sensor. A slowly widening gap is an early sign of worn thermal paste or pads.')}</div><div id="hAge"></div></div>
        <div><div class="small ink2">GPU fan speed for each 100 W, RPM ${info('How fast the GPU fans have to spin per 100 watts of heat. If RPM slowly climbs over time, the cooler may need cleaning.')}</div><div id="hFan"></div></div></div></div>
    <div class="sec card"><div class="sec-h"><h2>Stability log ${info('History of every game crash, graphics driver reset, and Windows hardware error (WHEA), along with which overclock profile was active.')}</h2><span class="muted">crashes, driver resets and WHEA errors, newest first</span></div>
      ${d.events.length ? `<div class="tablewrap"><table><thead><tr><th>When</th><th>What</th><th>Game</th><th>Profile</th></tr></thead><tbody>
        ${[...d.events].reverse().map(e => `<tr class="click" data-href="#/session/${encodeURIComponent(e.id)}"><td>${fmtWhen(e.ts)}</td><td>${e.kind === 'whea' ? badge('serious', `${e.count} WHEA error${e.count > 1 ? 's' : ''}`) : badge('critical', CRASH[e.kind] || e.kind)}</td><td>${esc(e.game)}</td><td>${profileChip(e.profile)}</td></tr>`).join('')}
      </tbody></table></div>` : '<p class="muted">Nothing logged. Crashes, graphics driver resets and WHEA hardware errors appear here with the profile that was active.</p>'}</div>`;
  bindRows();
  $app.querySelectorAll('canvas[data-hl]').forEach(cv => Charts.spark(cv, JSON.parse(cv.dataset.hl), { accent: cv.dataset.c, color: cv.dataset.c }));
  Charts.line(document.getElementById('hPeak'), { ...common, unit: '°C', fmtY: v => fmt(v, 1), series: hlTrend([
    { name: 'GPU core', color: '--s1', values: S.map(s => s.gpu_temp_max) }, { name: 'GPU memory junction', color: '--s2', values: S.map(s => s.gpu_mem_temp_max) }, { name: 'CPU', color: '--s3', values: S.map(s => s.cpu_temp_max) }], S.length) });
  Charts.line(document.getElementById('hLoad'), { ...common, unit: '°C', fmtY: v => fmt(v, 1), series: hlTrend([
    { name: 'GPU core', color: '--s1', values: S.map(s => s.gpu_temp_load) }, { name: 'GPU memory junction', color: '--s2', values: S.map(s => s.gpu_mem_temp_load) }], S.length) });
  const gb = v => v == null ? null : v / 1024;
  if (hasMem) Charts.line(document.getElementById('hMem'), { ...common, unit: 'GB', fmtY: v => fmt(v, 1), yZero: true, series: [
    { name: 'Video memory (VRAM)', color: '--s1', values: S.map(s => gb(s.vram_max)) }, { name: 'System memory (RAM)', color: '--s2', values: S.map(s => gb(s.ram_max)) }] });
  if (hasPow) Charts.line(document.getElementById('hPow'), { ...common, unit: 'W', fmtY: v => fmt(v), series: hlTrend([{ name: 'Graphics card power', color: '--s1', values: S.map(s => s.gpu_power) }], S.length) });
  if (showPins && hasPins) Charts.line(document.getElementById('hPin'), { ...common, unit: 'A', fmtY: v => fmt(v, 2),
    hlines: [{ y: 9.2, label: '9.2 A rating', color: '--warning', alpha: .85, includeIfNear: true }], series: hlTrend([
    { name: 'Highest pin', color: '--s1', values: S.map(s => s.pin_max) }, { name: 'Worst gap between pins', color: '--s2', values: S.map(s => s.pin_spread) } ], S.length) });
  else if (showPins) document.getElementById('hPin').innerHTML = '<p class="muted">No per-pin current readings in your HWiNFO logs yet. Once HWiNFO shows them (from a WireView Pro II, or a card that reports its pins), this fills in by itself.</p>';
  const hasAge = S.some(s => s.hotspot_delta != null || s.mem_delta != null);
  if (hasAge) Charts.line(document.getElementById('hAge'), { ...common, height: 190, unit: '°C', fmtY: v => fmt(v, 1), series: hlTrend([
    { name: 'Hot spot above core', color: '--s1', values: S.map(s => s.hotspot_delta) }, { name: 'Memory above core', color: '--s2', values: S.map(s => s.mem_delta) }], S.length) });
  else document.getElementById('hAge').innerHTML = '<p class="muted">Needs GPU hot spot or memory junction temperatures in the HWiNFO log.</p>';
  if (S.some(s => s.fan_per_100w != null)) Charts.line(document.getElementById('hFan'), { ...common, height: 190, unit: 'RPM', fmtY: v => fmt(v), series: hlTrend([{ name: 'Fan RPM per 100 W', color: '--s1', values: S.map(s => s.fan_per_100w) }], S.length) });
  else document.getElementById('hFan').innerHTML = '<p class="muted">Needs the GPU fan speed in the HWiNFO log.</p>';
  if (has16) Charts.line(document.getElementById('hV'), { ...common, unit: 'V', fmtY: v => fmt(v, 3), series: hlTrend([{ name: 'Lowest 16-pin voltage', color: '--s1', values: S.map(s => s.v16_min) }], S.length) });
  else if (show16) document.getElementById('hV').innerHTML = '<p class="muted">Your card doesn\'t report its 16-pin input voltage.</p>';
};

// ---------------------------------------------------------------- settings (clean tabbed layout + instant search)
// ---------------------------------------------------------------- hotkey fields: click, press the keys, saved
// Keys are named the way the server's winapi.VK table names them, and the server's own safety rule (winapi.check_hotkey)
// is applied first, so a combination that would swallow normal typing is refused before anything is sent.
const HK_CODE = { ScrollLock: 'SCROLLLOCK', NumLock: 'NUMLOCK', Pause: 'PAUSE', PrintScreen: 'PRINTSCREEN', PageUp: 'PAGEUP', PageDown: 'PAGEDOWN',
  Insert: 'INSERT', Delete: 'DELETE', Home: 'HOME', End: 'END' };
const HK_MODKEYS = ['Control', 'Alt', 'Shift', 'Meta', 'AltGraph', 'OS'];
const HK_SOLO = new Set(['PAUSE', 'SCROLLLOCK', 'NUMLOCK', 'END', 'PRINTSCREEN', ...Array.from({ length: 12 }, (_, i) => `F${i + 13}`)]);
function hkFromEvent(e) {
  const c = e.code || '';
  const main = HK_CODE[c] || (e.key === 'Pause' || e.key === 'Cancel' ? 'PAUSE' : null) || (/^Key[A-Z]$/.test(c) ? c.slice(3) : /^Digit\d$/.test(c) ? c.slice(5)
    : /^F([1-9]|1\d|2[0-4])$/.test(c) ? c : /^Numpad\d$/.test(c) ? 'NUMPAD' + c.slice(6) : null);
  const mods = [e.ctrlKey && 'CTRL', e.altKey && 'ALT', e.shiftKey && 'SHIFT', e.metaKey && 'WIN'].filter(Boolean);
  return { main: HK_MODKEYS.includes(e.key) ? null : main, mods, modOnly: HK_MODKEYS.includes(e.key) };
}
function hkProblem(mods, main) {
  if (HK_SOLO.has(main) || (/^F\d+$/.test(main) && mods.length >= 1) || mods.length >= 2) return '';
  return `${[...mods, main].map(keyLabel).join(' + ')} would stop working in every other program. Hold two of Ctrl, Alt and Shift with it (one is enough with an F-key).`;
}
function bindHotkeyFields(root) {
  root.querySelectorAll('.hk-field').forEach(f => {
    const inp = f.querySelector('.hk-in'), btn = f.querySelector('.hk-btn'), x = f.querySelector('.hk-x');
    let rec = false;
    const show = () => { btn.innerHTML = keycaps(inp.value); f.classList.toggle('is-off', !inp.value.trim()); };
    const wait = (mods = []) => { btn.innerHTML = mods.length ? `${keycaps(mods.join('+'))}<i class="hk-more">+ …</i>` : '<span class="hk-wait">Press the keys…</span>'; };
    const stop = () => { rec = false; f.classList.remove('rec', 'bad'); show(); };
    const commit = (v) => {
      stop();
      if (v === inp.value) return;
      inp.value = v; show();
      inp.dispatchEvent(new Event('change'));
    };
    const refuse = (msg) => {
      f.classList.remove('bad'); void f.offsetWidth; f.classList.add('bad');      // restart the one-shot shake
      wait(); toast(msg, 5000, 'warn');
    };
    btn.addEventListener('click', () => {
      if (rec) { stop(); return; }
      rec = true; f.classList.add('rec'); f.classList.remove('bad'); wait();
    });
    const press = (e) => {
      const k = hkFromEvent(e);
      if (k.modOnly) { wait(k.mods); return; }
      if (!k.main) { refuse("That key can't be a hotkey. Use a letter, a number, an F-key, Pause, Scroll Lock, Num Lock or End."); return; }
      const why = hkProblem(k.mods, k.main);
      if (why) { refuse(why); return; }
      commit([...k.mods, k.main].join('+'));
    };
    btn.addEventListener('keydown', e => {
      if (!rec) return;
      if (e.key === 'Tab' && !e.ctrlKey && !e.altKey) { stop(); return; }   // let focus move on
      e.preventDefault(); e.stopPropagation();
      if (e.repeat) return;
      if (e.key === 'Escape' && !e.ctrlKey && !e.altKey && !e.shiftKey) { stop(); return; }
      press(e);
    });
    btn.addEventListener('keyup', e => {
      if (!rec) return;
      e.preventDefault();                                     // a Space or Enter release mustn't click the button again
      if (e.code === 'PrintScreen') { press(e); return; }     // Windows only lets the release of Print Screen through
      wait(hkFromEvent(e).mods);
    });
    btn.addEventListener('blur', () => { if (rec) stop(); });
    inp.addEventListener('gl-saved', show);
    if (x) x.addEventListener('click', () => commit(''));
  });
}

PAGES.settings = async function (tabArg) {
  const [d, bkInit] = await Promise.all([
    api('/api/settings'),
    api('/api/backups').catch(() => ({ snapshots: [], saves: [], total_bytes: 0 })),
  ]);
  await loadFeatures();
  const c = d.config;
  // ft: a feature this field needs (data-feature, see core.js), e.g. 'pins' or 'pins afterburner'
  const fa = (ft) => ft ? ` data-feature="${ft}"` : '';
  const sw = (key, label, hint, tip = '', ft = '') => `<div class="field"${fa(ft)}><div><div class="lbl">${esc(label)}${tip ? info(tip) : ''}</div>${hint ? `<div class="hint">${esc(hint)}</div>` : ''}</div>
    <label class="switch"><input type="checkbox" data-k="${key}" ${c[key] ? 'checked' : ''}><span></span></label></div>`;
  const txt = (key, label, hint, w = 220, tip = '') => `<div class="field"><div><div class="lbl">${esc(label)}${tip ? info(tip) : ''}</div>${hint ? `<div class="hint">${esc(hint)}</div>` : ''}</div>
    <input type="text" data-k="${key}" value="${esc(c[key])}" style="width:${w}px"></div>`;
  const hk = (key, label, hint, offOk = true, tip = '') => `<div class="field"><div><div class="lbl">${esc(label)}${tip ? info(tip) : ''}</div>${hint ? `<div class="hint">${esc(hint)}</div>` : ''}</div>
    <div class="hk-field${c[key] ? '' : ' is-off'}"><input type="text" class="hk-in" data-k="${key}" value="${esc(c[key])}" tabindex="-1" aria-hidden="true">
      <button type="button" class="hk-btn" title="Click, then press the new keys (Esc cancels)" aria-label="${esc(label)}: click, then press the new keys">${keycaps(c[key])}</button>
      ${offOk ? `<button type="button" class="hk-x" title="Turn this hotkey off" aria-label="Turn ${esc(label)} off"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button>` : ''}</div></div>`;
  const num = (key, label, hint, min, max, step = 1, tip = '', ft = '') => `<div class="field"${fa(ft)}><div><div class="lbl">${esc(label)}${tip ? info(tip) : ''}</div>${hint ? `<div class="hint">${esc(hint)}</div>` : ''}</div>
    <input type="number" data-k="${key}" value="${esc(c[key])}" min="${min}" max="${max}" step="${step}" style="width:110px"></div>`;
  const off = !d.running;
  // this PC's parts, for labels ('RTX 4070', '7800X3D'), and what GameLogger found on it (Settings, This PC)
  const pcI = (d.this_pc && d.this_pc.pc) || {};
  const gpuS = pcI.gpu_short || 'graphics card';
  const cpuT = (() => { const t = String(pcI.cpu_short || '').split(/\s+/).filter(Boolean); const l = t[t.length - 1] || ''; return /\d/.test(l) ? l : (pcI.cpu_short || ''); })();
  const minorName = { p: 'Pence', c: 'Cents', '¢': 'Cents' }[curMinor()] || `Hundredths of a ${curCode()}`;
  const CURRENCIES = [['GBP', 'Pounds (£)'], ['EUR', 'Euros (€)'], ['USD', 'US dollars ($)'], ['CAD', 'Canadian dollars ($)'], ['AUD', 'Australian dollars ($)'],
    ['NZD', 'New Zealand dollars ($)'], ['CHF', 'Swiss francs (CHF)'], ['SEK', 'Swedish kronor (SEK)'], ['NOK', 'Norwegian kroner (NOK)'], ['DKK', 'Danish kroner (DKK)'],
    ['PLN', 'Polish złoty (PLN)'], ['CZK', 'Czech koruna (CZK)'], ['ZAR', 'South African rand (ZAR)'], ['INR', 'Indian rupees (INR)'], ['BRL', 'Brazilian reais (BRL)']];
  if (c.currency && !CURRENCIES.some(x => x[0] === c.currency)) CURRENCIES.push([c.currency, c.currency]);
  const FEAT_WHAT = {
    afterburner: 'Per-game profiles and the tray\'s profile menu',
    ab_curves: 'Overclock lab, Curve history (an NVIDIA card\'s Afterburner profile file)',
    rtss: 'Per-game FPS caps',
    nvidia: 'NVIDIA driver profile details on game pages',
    rhi: 'DLSS file updates on game pages (RHI, on an RTX card)',
    scskiller: 'The shader cache card on game pages and its notifications',
    pins: 'Connector cards, alerts and the HUD\'s pin bar (a WireView Pro II, or a card that reports its pins)',
    clocksweep: 'Clock sweep and the stability tests (on an NVIDIA card)',
    claude: 'Ask Claude buttons on sessions and comparisons (Save a help file works without it)',
    tv: 'Samsung TV controls on Remote and the side panel (choose Always show to set one up)',
    phone_app: 'The GameLogger app for Android phones (Settings, Phone app)',
    hdrfix: 'SDR copies of HDR screenshots, for sharing',
  };
  // the feature behind each part's Install or Open button (gamelogger/features.py PART_FEATURE)
  const PART_FEAT = { afterburner: 'ab_switching', ab_curves: 'ab_tagging', rtss: 'fps_cap', nvidia: 'nv_profile', rhi: 'dlss_update',
    scskiller: 'scskiller', pins: 'connector', clocksweep: 'find_limit', claude: 'ask_claude' };
  const thisPcCard = () => {
    const tp = d.this_pc;
    if (!tp || !tp.features) return '';
    const pcLine = [pcI.gpu_name ? `${pcI.gpu_name}${pcI.vram_mb ? ` (${fmt(pcI.vram_mb / 1024)} GB)` : ''}` : null, pcI.cpu_name, pcI.ram_gb ? `${pcI.ram_gb} GB memory` : null].filter(Boolean);
    return `<div class="card" style="grid-column:1 / -1"><h2>This PC ${info('GameLogger only shows the parts of the app that this PC can use: it looks for these programs and devices when it starts, and again every few minutes. Automatic follows what it finds; you can also show or hide any of them.')}</h2>
      <p class="small ink2" style="margin:0 0 10px">${pcLine.length ? esc(pcLine.join(' · ')) : 'Couldn\'t read the PC\'s parts.'}</p>
      <div class="tablewrap"><table><thead><tr><th>Part of GameLogger</th><th>On this PC</th><th>Show it</th></tr></thead><tbody>
      ${tp.features.filter(f => f.key !== 'tv').map(f => `<tr><td>${esc(f.label)}<div class="muted small">${esc(FEAT_WHAT[f.key] || '')}</div></td>
        <td class="nw">${f.found ? '<span class="tnum" style="color:var(--good)">Found</span>' : f.state === 'install' && f.action
          ? `<span class="muted">${esc(f.why || 'Not found')}</span><div style="margin-top:6px"><button class="btn" data-feat-act="${esc(PART_FEAT[f.key] || f.key)}">${esc(f.action.label)}</button></div>`
          : '<span class="muted">Not found</span>'}</td>
        <td><select data-feat="${esc(f.key)}" aria-label="Show ${esc(f.label)}"><option value="auto" ${f.override == null ? 'selected' : ''}>Automatic (${f.found ? 'shown' : 'hidden'})</option>
          <option value="show" ${f.override === true ? 'selected' : ''}>Always show</option><option value="hide" ${f.override === false ? 'selected' : ''}>Always hide</option></select></td></tr>`).join('')}
      </tbody></table></div></div>`;
  };

  const TABS = [
    ['general', 'General & Hotkeys', '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M2 12h3M19 12h3M4.9 19.1L7 17M17 7l2.1-2.1"/></svg>'],
    ['appearance', 'Appearance', '<svg viewBox="0 0 24 24"><path d="M12 3a9 9 0 1 0 0 18c1.2 0 1.8-.8 1.8-1.7 0-.5-.2-.9-.5-1.2-.3-.4-.5-.7-.5-1.2 0-.9.8-1.7 1.7-1.7H16.5a4.5 4.5 0 0 0 4.5-4.5C21 6.6 17 3 12 3z"/><circle cx="7.5" cy="11.5" r="1.1"/><circle cx="10.5" cy="7.5" r="1.1"/><circle cx="15.5" cy="7.8" r="1.1"/></svg>'],
    ['overlay', 'Overlay & Display', '<svg viewBox="0 0 24 24"><rect x="2" y="4" width="20" height="14" rx="2"/><path d="M8 21h8M12 18v3M6 9h5M6 12h8"/></svg>'],
    ['alerts', 'Alerts & Safety', '<svg viewBox="0 0 24 24"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 0 1-3.4 0"/></svg>'],
    ['power', 'Power & Cost', '<svg viewBox="0 0 24 24"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg>'],
    ['backups', 'Backups & Data', '<svg viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>'],
  ];
  let activeTab = TABS.some(t => t[0] === tabArg) ? tabArg : (sessionStorage.getItem('gl-set-tab') || 'general');
  if (!TABS.some(t => t[0] === activeTab)) activeTab = 'general';


  const ovMode = c.overlay_mode || 'hud';
  const ovTheme = c.overlay_theme || 'obsidian';
  const ovOp = Math.round((Number(c.overlay_opacity) || 0.84) * 100);
  const ovBr = Math.round((Number(c.overlay_brightness) || 0.88) * 100);
  const ovScTv = Number(c.overlay_scale_tv ?? 2.0);
  const ovScMon = Number(c.overlay_scale_monitor ?? 1.0);
  const OV_THEMES = [
    ['obsidian', 'Obsidian Cyan', '#48d0ff'],
    ['stealth', 'OLED Stealth', '#161d28'],
    ['emerald', 'Emerald', '#4cec9a'],
    ['amber', 'Amber Dash', '#ffc048'],
  ];
  const hasPinsFeat = feat('pins');
  const hasAbFeat = feat('afterburner');
  const hasFpsCapFeat = feat('rtss');

  $app.innerHTML = `
    <div class="topline">
      <div>
        <h1>Settings</h1>
        <p class="sub">Changes save as you make them.${off ? ' GameLogger is off, so changes apply the next time you turn it on.' : ''}</p>
      </div>
      <input type="search" id="setSearch" class="set-search" placeholder="Find any setting…" aria-label="Search settings">
    </div>

    <div class="set-bar">
      <div class="set-tabs" role="tablist" aria-label="Settings categories">
        ${TABS.map(([id, label, ico]) => `<button type="button" class="set-tab ${activeTab === id ? 'active' : ''}" role="tab" aria-selected="${activeTab === id}" data-stab="${id}">${ico}<span>${esc(label)}</span></button>`).join('')}
      </div>
    </div>

    <!-- TAB 1: GENERAL & HOTKEYS -->
    <div class="grid g2 set-pane ${activeTab === 'general' ? '' : 'hide'}" data-pane="general">
      <div class="card" style="grid-column:1 / -1"><div class="field"><div><div class="lbl">Something not working?</div>
        <div class="hint">GameLogger runs its self-test and saves one zip on your Desktop with its logs and settings (not your games, saves or recordings). Attach that zip to an issue on Hamiltons GameLogger's GitHub page.</div></div>
        <button class="btn primary" data-helpfile>Save a help file</button></div></div>

      <div class="card"><h2>Everyday recording</h2>
        ${sw('notify_on_session', 'Notification after each session', 'A Windows notification with the headline numbers when a game closes.')}
        <div class="field"><div><div class="lbl">Open the dashboard as</div><div class="hint">Its own window (Chrome or Edge app mode) or a normal browser tab.</div></div>
          <select data-k="dashboard_window"><option value="app" ${c.dashboard_window === 'app' ? 'selected' : ''}>Its own window</option><option value="browser" ${c.dashboard_window === 'browser' ? 'selected' : ''}>Browser tab</option></select></div>
        ${sw('fetch_art', 'Game artwork', 'Downloads each game\'s cover from Steam once, for these pages.')}
        ${sw('detect_afterburner_profile', 'Read the profile from MSI Afterburner', 'Matches applied Afterburner settings to Profile 1–5 and tags the session automatically.', TIPS.profile, 'afterburner')}
        ${sw('auto_correct_profile', 'Recognise overclock profiles automatically', 'Re-tags a session when its clocks and voltages clearly match another profile.', '', 'afterburner')}
        ${num('min_session_minutes', 'Shortest session to keep', 'Minutes. Shorter sessions are skipped unless the game crashed.', 0, 60)}
        ${num('trim_start_s', 'Leave out the first', 'Seconds at session start (menus, loading). Still shown shaded on charts.', 0, 900)}
        ${num('trim_end_s', 'Leave out the last', 'Seconds before quitting. Re-analyse under Backups & Data to apply to old sessions.', 0, 900)}
        ${sw('gameplay_only', 'Count gameplay only', 'Leaves out alt-tabbed stretches, locked cutscenes, and menus.', TIPS.gameplayonly)}
      </div>

      <div class="card"><h2>In-game hotkeys</h2>
        ${hk('benchmark_hotkey', 'Benchmark run start / stop', d.hotkey_error ? 'Problem: ' + d.hotkey_error : 'Rising beep = started, falling beep = stopped.')}
        ${sw('benchmark_beeps', 'Benchmark confirmation beeps')}
        ${hk('screenshot_hotkey', 'HDR / SDR screenshot', d.shot_hotkey_error ? 'Problem: ' + d.shot_hotkey_error : 'Snaps a full-resolution screenshot in-game, HDR or SDR. The cross turns it off.')}
        ${hk('compare_hotkey', 'Before / After comparison', d.compare_hotkey_error ? 'Problem: ' + d.compare_hotkey_error : 'Press once for Before, change a setting, press again for After. Default: Ctrl+Alt+Shift+C.')}
        ${hk('overlay_hotkey', 'In-game HUD show / hide', d.overlay_hotkey_error ? 'Problem: ' + d.overlay_hotkey_error : 'Instantly toggles GameLogger\'s in-game HUD overlay.')}
        ${hk('overlay_mode_hotkey', 'In-game HUD cycle layout', d.overlay_mode_hotkey_error ? 'Problem: ' + d.overlay_mode_hotkey_error : 'Cycles Minimal Bar → Gaming HUD → Full Tuning.')}
        ${sw('screenshot_beeps', 'Screenshot & comparison chime', 'Plays a short chime to confirm captures.')}
      </div>

      <div class="card"><h2>HWiNFO ${info(TIPS.hwinfo)}</h2>
        ${hk('hwinfo_hotkey', 'HWiNFO logging hotkey', 'Must match HWiNFO → Configure Sensors → General → Sensor Logging hotkey.', false)}
        <div class="field"><div><div class="lbl">How often HWiNFO logs ${info(TIPS.hwpoll)}</div><div class="hint">Polling period${d.hwinfo_poll_now ? `, currently ${d.hwinfo_poll_now >= 1000 ? fmt(d.hwinfo_poll_now / 1000, d.hwinfo_poll_now % 1000 ? 2 : 0) + ' s' : d.hwinfo_poll_now + ' ms'}` : ''}. Changing restarts HWiNFO when idle.</div></div>
          <select data-k="hwinfo_poll_ms" data-num>${[[0, 'As set in HWiNFO'], [300, '0.3 s'], [500, '0.5 s'], [750, '0.75 s'], [1000, '1 s'], [2000, '2 s (HWiNFO default)'], [3000, '3 s']].map(([v, l]) => `<option value="${v}" ${Number(c.hwinfo_poll_ms) === v ? 'selected' : ''}>${l}</option>`).join('')}</select></div>
        ${sw('hwinfo_minimise', 'Minimise HWiNFO when GameLogger opens it', 'Keeps sensors logging quietly in the background.')}
        ${sw('close_hwinfo_when_off', 'Close HWiNFO when GameLogger is off', 'Leaves your PC as it was before turning GameLogger on.')}
        ${txt('hwinfo_path', 'HWiNFO location', d.hwinfo_exe ? 'Found: ' + d.hwinfo_exe : 'Leave blank to find automatically.', 280)}
      </div>

      <div class="card"><h2>Phone app &amp; GameLogger</h2>
        <div id="phoneSetup"></div>
        <div class="kv small" style="margin-top:14px"><div>Version</div><div>${esc(d.version)}</div><div>Data folder</div><div>${esc(d.data_dir)}</div><div>PresentMon</div><div>${esc(d.presentmon_exe || 'not found')}</div></div>
        ${d.running ? `<div class="field" style="margin-top:12px"><div><div class="lbl">Turn GameLogger off</div><div class="hint">Saves any active session and closes PresentMon, HWiNFO, and GameLogger cleanly.</div></div><button class="btn danger" id="turnOff">Turn off</button></div>` : ''}
      </div>

      <div class="card" style="grid-column:1 / -1"><h2>Games detection</h2>
        <div class="grid g2">
          <div>
            <div class="field"><div><div class="lbl">Extra game folders</div><div class="hint">Steam, Epic, GOG, Ubisoft, EA, Xbox, Battle.net, Riot, Rockstar, Amazon and Wargaming are found automatically. Add any other folders (one per line).</div></div></div>
            <textarea data-k="extra_game_dirs" data-list rows="3">${esc((c.extra_game_dirs || []).join('\n'))}</textarea>
          </div>
          <div>
            <div class="field"><div><div class="lbl">Ignored games</div><div class="hint">Names never recorded (one per line, * wildcard works).</div></div></div>
            <textarea data-k="exclude_game_names" data-list rows="3">${esc((c.exclude_game_names || []).join('\n'))}</textarea>
          </div>
        </div>
        <div class="field" style="margin-top:10px"><div><div class="lbl">Games GameLogger can see</div><div class="hint">Verify a game is detected before launching it.</div></div><button class="btn" id="libs">Show list</button></div>
        <div id="libList"></div>
      </div>
      ${thisPcCard()}
    </div>

    <!-- APPEARANCE (this device only: appearance.js) -->
    ${typeof apPane === 'function' && window.FX ? apPane(activeTab === 'appearance') : ''}

    <!-- TAB 2: OVERLAY & DISPLAY -->
    <div class="grid g2 set-pane ${activeTab === 'overlay' ? '' : 'hide'}" data-pane="overlay">
      <div class="card"><h2>In-game HUD overlay</h2>
        <p class="small ink2" style="margin:0 0 8px">A sharp glass HUD drawn over borderless and windowed games. Nothing is injected into the game, so it sits happily alongside ReShade, RenoDX, Luma and other mods.</p>
        <div class="ov-preview-stage" id="ovPrevStage">
          <img id="ovPrevImg" alt="Live preview of GameLogger in-game HUD" src="/api/overlay/preview.png">
          <span class="ov-preview-cap">Live preview, using this PC's real sensors</span>
        </div>
        ${sw('overlay_enabled', 'Enable in-game HUD overlay', 'Shows automatically while a game is in focus (or toggle anytime with ' + (c.overlay_hotkey || 'CTRL+ALT+SHIFT+O') + ').')}
        ${sw('overlay_always_show', 'Preview overlay on Desktop now', 'Draws the real overlay window on your desktop right now so you can check screen corner, scaling, and brightness.')}
        <div class="ov-preset-row" role="group" aria-label="Overlay layout preset">
          <button type="button" class="ov-preset ${ovMode === 'bar' ? 'active' : ''}" data-ov-mode="bar"><b>Minimal Bar</b><span>Slim 1-line glass telemetry strip</span></button>
          <button type="button" class="ov-preset ${ovMode === 'hud' ? 'active' : ''}" data-ov-mode="hud"><b>Gaming HUD</b><span>FPS + graph + ${esc(pcI.gpu_short || 'GPU')}${feat('pins') ? ' + 6-pin bay' : ''} + HDR</span></button>
          <button type="button" class="ov-preset ${ovMode === 'full' ? 'active' : ''}" data-ov-mode="full"><b>Full Tuning</b><span>Adds hotspot, fan, wall W &amp; ${esc(curMinor() || curCode())}/hr</span></button>
        </div>
        <div class="small ink2" style="margin:2px 0 4px;font-weight:600">Visual style</div>
        <div class="ov-theme-row" role="group" aria-label="Overlay visual theme">
          ${OV_THEMES.map(([tid, tlbl, tcol]) => `<button type="button" class="ov-theme-btn ${ovTheme === tid ? 'active' : ''}" data-ov-theme="${tid}"><span class="ov-swatch" style="background:${tcol}"></span><span>${esc(tlbl)}</span></button>`).join('')}
        </div>
        <div class="field"><div><div class="lbl">Screen position</div><div class="hint">Follows whichever monitor or TV the game is running on.</div></div>
          <select data-k="overlay_position">
            ${[['top-right', 'Top right'], ['top-left', 'Top left'], ['top-center', 'Top center (best for Bar)'], ['bottom-right', 'Bottom right'], ['bottom-left', 'Bottom left']].map(([v, l]) => `<option value="${v}" ${c.overlay_position === v ? 'selected' : ''}>${l}</option>`).join('')}
          </select></div>
        <div class="field"><div><div class="lbl">HUD size on a TV</div><div class="hint">Used automatically whenever a game runs on a TV.</div></div>
          <div class="ov-range-wrap"><input type="range" id="ovTvRange" min="0.75" max="3.5" step="0.05" value="${esc(ovScTv)}" data-k="overlay_scale_tv" data-num><span class="ov-range-val" id="ovTvVal">${ovScTv.toFixed(2)}×</span></div></div>
        <div class="field"><div><div class="lbl">HUD size on a monitor</div><div class="hint">Used automatically whenever a game runs on a monitor.</div></div>
          <div class="ov-range-wrap"><input type="range" id="ovMonRange" min="0.75" max="3.5" step="0.05" value="${esc(ovScMon)}" data-k="overlay_scale_monitor" data-num><span class="ov-range-val" id="ovMonVal">${ovScMon.toFixed(2)}×</span></div></div>
        <div class="field"><div><div class="lbl">Background opacity</div><div class="hint">Translucent glass (35%) to solid dark (100%).</div></div>
          <div class="ov-range-wrap"><input type="range" id="ovOpRange" min="0.35" max="1" step="0.05" value="${esc(c.overlay_opacity ?? 0.84)}" data-k="overlay_opacity" data-num><span class="ov-range-val" id="ovOpVal">${ovOp}%</span></div></div>
        <div class="field"><div><div class="lbl">OLED text brightness</div><div class="hint">Lower values are easier on the eyes in HDR and kinder to OLED screens.</div></div>
          <div class="ov-range-wrap"><input type="range" id="ovBrRange" min="0.45" max="1" step="0.05" value="${esc(c.overlay_brightness ?? 0.88)}" data-k="overlay_brightness" data-num><span class="ov-range-val" id="ovBrVal">${ovBr}%</span></div></div>
        ${sw('overlay_show_graph', 'Show live frametime sparkline graph')}
        ${sw('overlay_show_pins', 'Show the 12V-2x6 per-pin bars', '', '', 'pins')}
        ${sw('overlay_show_cpu', `Show the ${cpuT ? cpuT + ' ' : ''}CPU & RAM row`)}
        ${sw('overlay_show_hdr', 'Show live HDR peak & average nits')}
        ${sw('overlay_show_power', `Show whole-PC wall watts & ${curMinor() || curCode()}/hr (Full mode)`)}
      </div>

      <div style="display:grid;gap:16px;align-content:start">
        <div class="card" data-feature="rtss"><h2>Per-game FPS cap defaults</h2>
          <p class="small ink2" style="margin:0 0 8px">FPS capping (through RivaTuner) is <b>off by default</b> for every game — turn it on per game from its Game page. When set to Auto by screen, GameLogger uses these two targets. 0 means automatic: a few fps under the screen's refresh rate${d.fps_auto ? ` (${fmt(d.fps_auto)} fps on your main screen right now)` : ''}.</p>
          ${num('fps_cap_tv', 'Cap on a TV', 'FPS limit used when a game runs on a TV. 0 = automatic.', 0, 360, 1)}
          ${num('fps_cap_monitor', 'Cap on a monitor', 'FPS limit used when a game runs on a monitor. 0 = automatic.', 0, 360, 1)}
          <div class="field"><div><div class="lbl">Screens that are TVs</div><div class="hint">Most TVs are recognised by name. If yours isn't, add its ID here, one per line.${(d.hdr_displays || []).length ? ` Screens seen here: ${esc(d.hdr_displays.map(x => x.label === x.key ? x.key : `${x.key} (${x.label})`).join(', '))}.` : ''}</div></div></div>
          <textarea data-k="fps_cap_tv_pnps" data-list rows="2" aria-label="Screens that are TVs">${esc((c.fps_cap_tv_pnps || []).join('\n'))}</textarea>
        </div>

        <div class="card"><h2>HDR brightness analyser ${info(TIPS.hdr)}</h2>
          <p class="small ink2" style="margin:0 0 8px">Reads the real HDR signal Windows sends to your display via DXGI Desktop Duplication. <b>Off by default</b> because keeping Windows 4K HDR Desktop Duplication open costs ~3–4% GPU FPS while playing — turn it on only when calibrating a game's HDR sliders, or use <b>Test now</b> below (zero ongoing FPS cost). HDR screenshots${c.screenshot_hotkey ? ` (${keycaps(c.screenshot_hotkey)})` : ''} still work in full HDR with this off.</p>
          ${sw('hdr_sampling', 'Continuous HDR brightness logging while playing', 'Uses Windows DXGI FP16 capture (~3–4% GPU cost at 4K HDR). Leave off for zero FPS loss.')}
          <div id="hdrTargets">${(d.hdr_displays || []).map(x => `<div class="field"><div><div class="lbl">${esc(x.label)} peak target</div><div class="hint">Safe peak brightness in nits (${esc(x.key)}).</div></div><input type="number" data-hdr-key="${esc(x.key)}" value="${x.target}" min="100" max="10000" step="50" style="width:96px"></div>`).join('')}</div>
          ${num('hdr_target_default', 'Other HDR displays', 'Peak target in nits. 0 = the peak Windows reports for the screen (1,000 if it reports none).', 0, 10000, 50)}
          <div class="field"><div><div class="lbl">Test HDR capture right now</div><div class="hint" id="hdrProbeOut">Checks whether GameLogger can read your current display's live HDR signal.</div></div><button class="btn" id="hdrProbe">Test now</button></div>
        </div>

        <div class="card"><h2>HDR screenshots &amp; comparisons</h2>
          <p class="small ink2" style="margin:0 0 8px">Full-resolution HDR capture straight from Windows with automatic <b>hdrfix</b> SDR copies for Discord.</p>
          <div class="field" data-feature="hdrfix"><div><div class="lbl">Default SDR tone-mapping (hdrfix)</div><div class="hint">Maps HDR highlights cleanly for Discord/SDR copies.</div></div>
            <select data-k="screenshot_tone_map">${Object.entries(Screenshots.TONE_LABELS).map(([k, lbl]) => `<option value="${k}" ${c.screenshot_tone_map === k ? 'selected' : ''}>${esc(lbl)}</option>`).join('')}</select></div>
          ${num('screenshot_exposure', 'Default SDR exposure', 'Stops (−2.5 to +2.5). 0 uses hdrfix default.', -2.5, 2.5, 0.1, '', 'hdrfix')}
          ${sw('screenshot_keep_hdr', 'Keep HDR masters (.jxr + browser HDR PNG)', 'Lets you view in true HDR and re-tone SDR later.')}
          <div class="field"><div><div class="lbl">hdrfix converter</div><div class="hint">${d.hdrfix_exe ? 'Ready' : 'Not found in GameLogger\'s tools folder.'}</div></div><a class="btn" href="#/screenshots">Open gallery</a></div>
        </div>
      </div>
    </div>

    <!-- TAB 3: ALERTS & SAFETY -->
    <div class="grid g2 set-pane ${activeTab === 'alerts' ? '' : 'hide'}" data-pane="alerts">
      <div class="card"><h2>${feat('pins') ? '12V-2x6 connector &amp; hardware alerts' : 'Hardware alerts'}</h2>
        ${sw('connector_alerts', 'Alarm when the 12V-2x6 connector goes over a limit', 'Checks every HWiNFO reading in games and out. Plays an audible alarm, pops a Windows/phone alert, and flashes on the in-game overlay.', TIPS.conn12v, 'pins')}
        ${num('pin_alert_a', 'Highest current on any one pin', 'Amps. 12V-2x6 is rated 9.2 A per pin.', 5, 15, 0.1, TIPS.pinmax, 'pins')}
        ${num('conn_temp_alert_c', 'Highest connector temperature', '°C. Hottest of the connector sensor readings.', 30, 110, 1, TIPS.wireview, 'pins')}
        ${num('pin_balance_alert_pct', 'Pin imbalance alert', '%. Alerts when any pin averages this far above or below the others (>215 W). 0 = off.', 0, 50, 1, TIPS.pinbalance, 'pins')}
        ${num('pin_balance_alert_s', 'Imbalance hold time', 'Seconds averaged so brief spikes don\'t trigger it.', 10, 600, 5, '', 'pins')}
        ${sw('conn_emergency', 'Emergency profile fallback', 'Off until you pick one of your own profiles below: if a pin stays above the emergency limit, switches Afterburner to that safer profile.', TIPS.connemergency, 'pins afterburner')}
        ${num('conn_emergency_a', 'Emergency pin current', 'Amps.', 5, 20, 0.1, '', 'pins afterburner')}
        ${num('conn_emergency_s', 'Emergency hold time', 'Seconds.', 2, 120, 1, '', 'pins afterburner')}
        ${num('conn_emergency_slot', 'Emergency Afterburner profile slot', 'The Afterburner profile (1–5) that holds your safe, lower-power settings.', 1, 5, 1, '', 'pins afterburner')}
        ${sw('whea_alerts', 'Alarm immediately on any WHEA hardware error', 'Catches an unstable CPU or memory overclock or undervolt straight away.', TIPS.whea)}
      </div>

      <div class="card"><h2>Your own sensor limits</h2>
        <div class="field"><div><div class="lbl">Custom HWiNFO alarms</div><div class="hint">Alert when any HWiNFO sensor goes above or below your limit (optionally held for a few seconds).</div></div><button class="btn primary" id="alAdd">Add a limit</button></div>
        <div id="alList"></div>
      </div>
    </div>

    <!-- TAB 4: POWER & COST -->
    <div class="grid g2 set-pane ${activeTab === 'power' ? '' : 'hide'}" data-pane="power">
      <div class="card"><h2>Electricity &amp; PSU ${info(TIPS.pcpower)}</h2>
        <p class="small ink2" style="margin:0 0 8px">GPU, CPU and RAM are measured by HWiNFO; these fill in the rest for whole-PC wall watts and running cost. Updates every session straight away.</p>
        <div class="field"><div><div class="lbl">Currency</div><div class="hint">Used for every running cost in the app.</div></div>
          <select data-k="currency">${CURRENCIES.map(([code, lbl]) => `<option value="${code}" ${curCode() === code ? 'selected' : ''}>${esc(lbl)}</option>`).join('')}</select></div>
        ${curMinor() ? num('electricity_p_per_kwh', 'Electricity price', `${minorName} per kWh, from your bill (e.g. ${{ GBP: '24.5p', EUR: '30c', USD: '17¢', CAD: '13¢', AUD: '30c', NZD: '32c' }[curCode()] || '25'}).`, 0, 200, 0.1)
          : `<div class="field"><div><div class="lbl">Electricity price</div><div class="hint">${esc(curCode())} per kWh, from your bill (e.g. 2.50).</div></div>
          <input type="number" data-k="electricity_p_per_kwh" data-x100 value="${esc(+(Number(c.electricity_p_per_kwh) / 100).toFixed(4))}" min="0" max="100000" step="0.01" style="width:110px"></div>`}
        ${num('psu_watts', 'Power supply rating', 'Watts, from the label on the power supply (e.g. 850).', 200, 3000, 50)}
        <div class="field"><div><div class="lbl">Power supply efficiency rating</div><div class="hint">Its 80 Plus grade, used to estimate the power lost as heat.</div></div>
          <select data-k="psu_grade">${['bronze', 'gold', 'platinum', 'titanium'].map(g => `<option value="${g}" ${c.psu_grade === g ? 'selected' : ''}>${g[0].toUpperCase() + g.slice(1)}</option>`).join('')}</select></div>
      </div>

      <div class="card"><h2>Estimated PC components</h2>
        ${num('pc_case_fans', 'Case and radiator fans', 'Scaled by fan RPM from HWiNFO.', 0, 30)}
        ${num('pc_fan_w', 'One fan at full speed', 'Watts at 2,000 RPM (typically 1.5–3 W).', 0, 15, 0.1)}
        ${num('pc_pump_w', 'Liquid cooler pump', 'Watts (typically 3–5 W). 0 with an air cooler.', 0, 30, 0.5)}
        ${num('pc_board_w', 'Motherboard and chipset', 'Watts (typically 15–25 W).', 0, 100, 1)}
        ${num('pc_ram_sticks', 'Memory sticks', 'Used when HWiNFO can\'t count them or read their power. 0 = assume 2.', 0, 16)}
        ${num('pc_other_w', 'USB devices and lighting', 'Keyboard, mouse, audio, wheel/pedals, RGB.', 0, 200, 1)}
      </div>
    </div>

    <!-- TAB 5: BACKUPS & DATA -->
    <div class="grid g2 set-pane ${activeTab === 'backups' ? '' : 'hide'}" data-pane="backups">
      <div class="card" id="bkCard"><h2>Smart lightweight backups</h2>
        <p class="small ink2" style="margin:0 0 8px">Only backs up small, important files — GameLogger settings &amp; database${hasAbFeat ? ', MSI Afterburner profiles' : ''}, game graphics &amp; HDR mod configs, plus a single rolling latest save per game (replaced once a day on exit so it stays tiny).</p>
        ${sw('auto_backups', 'Automatic daily backup snapshot', 'Keeps the last 20 lightweight snapshots (usually just a few MB total).')}
        ${sw('backup_latest_saves', 'Back up latest save file on game exit (once per day)', 'Keeps 1 rolling latest save per game, replaced next time you play on a new day.')}
        <div id="bkSummary" style="margin:10px 0 12px"></div>
        <div class="toolbar">
          <button type="button" class="btn primary" id="bkNow">Back up now</button>
          <button type="button" class="btn" id="bkRestoreBtn">Restore…</button>
          <button type="button" class="btn ghost" id="bkOpenDir">Open folder</button>
        </div>
      </div>

      <div class="card"><h2>Data &amp; retention</h2>
        ${num('presentmon_csv_days', 'Keep PresentMon\'s full logs for', 'Days (~30 MB/hr). 0 disables keeping raw CSVs.', 0, 365, 1, TIPS.presentmon)}
        ${num('raw_retention_days', 'Keep per-frame data for', 'Days. Summaries & charts stay forever. 0 keeps everything.', 0, 3650)}
        ${sw('dpc_sampling', 'Measure driver interruptions (DPC)', 'Spots driver stutter while playing (<0.1% of one core).', TIPS.dpc)}
        ${storageBlock(d.storage)}
        <div class="field"><div><div class="lbl">GameLogger's data folder</div><div class="hint">${esc(d.data_dir)}</div></div><button class="btn" id="openData">Open folder</button></div>
        <div class="field"><div><div class="lbl">Re-analyse every session</div><div class="hint">Recomputes everything from saved raw data in the background.</div></div><button class="btn" id="reproc">Re-analyse</button></div>
        <div class="field"><div><div class="lbl">Export</div><div class="hint">Every session's key numbers as a CSV spreadsheet.</div></div><a class="btn" href="/api/export.csv" download>Download CSV</a></div>
      </div>

      <div class="card" id="recentlyDeleted" style="grid-column:1 / -1">${deletedBlock(d.deleted || [], d.deleted_keep_days || 30)}</div>
    </div>`;

  // Tab switching
  const panes = [...$app.querySelectorAll('.set-pane')];
  const tabBtns = [...$app.querySelectorAll('.set-tab')];
  const searchInp = document.getElementById('setSearch');
  const setTab = (id) => {
    activeTab = id;
    try { sessionStorage.setItem('gl-set-tab', id); } catch (e) { }
    if (searchInp && searchInp.value) { searchInp.value = ''; applySearch(''); }
    tabBtns.forEach(b => { const on = b.dataset.stab === id; b.classList.toggle('active', on); b.setAttribute('aria-selected', on ? 'true' : 'false'); });
    panes.forEach(p => p.classList.toggle('hide', p.dataset.pane !== id));
    const want = id === 'general' ? '#/settings' : '#/settings/' + id;
    if (location.hash !== want) history.replaceState(null, '', want);
  };
  tabBtns.forEach(b => b.onclick = () => setTab(b.dataset.stab));
  if (G.setFocus) setTimeout(focusSetCard, 140);      // opened from Ctrl+K: scroll to the section asked for, after the page has settled
  if (typeof apWire === 'function') apWire($app);

  // Instant cross-tab settings search
  const applySearch = (raw) => {
    const q = raw.trim().toLowerCase();
    if (!q) {
      panes.forEach(p => { p.classList.remove('search-all'); p.classList.toggle('hide', p.dataset.pane !== activeTab); });
      $app.querySelectorAll('.field, .card').forEach(el => el.classList.remove('search-hide'));
      return;
    }
    panes.forEach(p => { p.classList.remove('hide'); p.classList.add('search-all'); });
    $app.querySelectorAll('.set-pane .card').forEach(card => {
      const h2 = (card.querySelector('h2')?.textContent || '').toLowerCase();
      const fields = [...card.querySelectorAll('.field')];
      if (!fields.length) {
        card.classList.toggle('search-hide', !card.textContent.toLowerCase().includes(q));
        return;
      }
      let any = h2.includes(q);
      fields.forEach(f => {
        const hit = h2.includes(q) || f.textContent.toLowerCase().includes(q);
        f.classList.toggle('search-hide', !hit);
        if (hit) any = true;
      });
      card.classList.toggle('search-hide', !any);
    });
  };
  if (searchInp) searchInp.oninput = (e) => applySearch(e.target.value);

  const save = async (k, v) => {
    try {
      await post('/api/settings', { [k]: v });
      toast(k === 'hwinfo_poll_ms' && v ? (d.running ? 'Saved. HWiNFO restarts with the new polling period when idle.' : 'Saved. Applies next time GameLogger turns on.')
        : k === 'currency' ? 'Saved. Check the electricity price is in the new currency.' : 'Saved', k === 'currency' ? 6000 : 4000);
      if (k === 'allow_lan') setTimeout(() => route(true), 1200);
      if (k === 'currency') { if (G.status) G.status.currency = String(v).toUpperCase(); setTimeout(() => route(true), 250); }
      return true;
    } catch (e) { toast(e.message, 4500); return false; }
  };

  $app.querySelectorAll('[data-k]').forEach(inp => {
    const k = inp.dataset.k;
    if (inp.type !== 'checkbox') inp.dataset.prev = inp.value;
    inp.addEventListener('change', async () => {
      const prevChecked = inp.type === 'checkbox' ? !inp.checked : null;
      let v = inp.type === 'checkbox' ? inp.checked : inp.value;
      if (inp.dataset.list !== undefined) v = inp.value.split('\n').map(x => x.trim()).filter(Boolean);
      if (inp.type === 'number' || inp.dataset.num !== undefined) {
        if (String(inp.value).trim() === '' || !inp.checkValidity() || !isFinite(Number(inp.value))) {
          inp.value = inp.dataset.prev ?? inp.defaultValue ?? '';
          toast('Enter a valid number', 3500);
          return;
        }
        v = Number(v);
        if (inp.dataset.x100 !== undefined) v = Math.round(v * 100000) / 1000;      // typed in whole units, kept in hundredths
      }
      const ok = await save(k, v);
      if (!ok) {
        if (inp.type === 'checkbox') inp.checked = prevChecked;
        else inp.value = inp.dataset.prev ?? '';
      } else if (inp.type !== 'checkbox') {
        inp.dataset.prev = inp.value;
      }
      inp.dispatchEvent(new CustomEvent('gl-saved', { detail: { ok } }));
    });
  });
  bindHotkeyFields($app);

  // Live HUD preview refresher in Settings -> Overlay & Display
  const ovState = {
    mode: ovMode,
    theme: ovTheme,
    opacity: Number(c.overlay_opacity ?? 0.84),
    brightness: Number(c.overlay_brightness ?? 0.88),
    graph: c.overlay_show_graph !== false,
    pins: hasPinsFeat && c.overlay_show_pins !== false,
    cpu: c.overlay_show_cpu !== false,
    hdr: c.overlay_show_hdr !== false,
    power: c.overlay_show_power !== false,
  };
  let ovPrevTimer = null;
  const refreshOvPreview = () => {
    const img = document.getElementById('ovPrevImg');
    if (!img) return;
    if (ovPrevTimer) clearTimeout(ovPrevTimer);
    ovPrevTimer = setTimeout(() => {
      const qs = new URLSearchParams({
        mode: ovState.mode,
        theme: ovState.theme,
        opacity: String(ovState.opacity),
        brightness: String(ovState.brightness),
        graph: ovState.graph ? '1' : '0',
        pins: ovState.pins ? '1' : '0',
        cpu: ovState.cpu ? '1' : '0',
        hdr: ovState.hdr ? '1' : '0',
        power: ovState.power ? '1' : '0',
        t: String(Date.now()),
      });
      img.src = '/api/overlay/preview.png?' + qs.toString();
    }, 60);
  };

  const tvR = document.getElementById('ovTvRange'), tvV = document.getElementById('ovTvVal');
  if (tvR) tvR.addEventListener('input', () => {
    if (tvV) tvV.textContent = `${Number(tvR.value).toFixed(2)}×`;
  });
  const monR = document.getElementById('ovMonRange'), monV = document.getElementById('ovMonVal');
  if (monR) monR.addEventListener('input', () => {
    if (monV) monV.textContent = `${Number(monR.value).toFixed(2)}×`;
  });
  const opR = document.getElementById('ovOpRange'), opV = document.getElementById('ovOpVal');
  if (opR) opR.addEventListener('input', () => {
    ovState.opacity = Number(opR.value);
    if (opV) opV.textContent = `${Math.round(ovState.opacity * 100)}%`;
    refreshOvPreview();
  });
  const brR = document.getElementById('ovBrRange'), brV = document.getElementById('ovBrVal');
  if (brR) brR.addEventListener('input', () => {
    ovState.brightness = Number(brR.value);
    if (brV) brV.textContent = `${Math.round(ovState.brightness * 100)}%`;
    refreshOvPreview();
  });
  for (const [ck, sk] of [['overlay_show_graph', 'graph'], ['overlay_show_pins', 'pins'], ['overlay_show_cpu', 'cpu'], ['overlay_show_hdr', 'hdr'], ['overlay_show_power', 'power']]) {
    const cb = $app.querySelector(`[data-k="${ck}"]`);
    if (cb) cb.addEventListener('change', () => { ovState[sk] = cb.checked; refreshOvPreview(); });
  }

  // Overlay layout preset & visual theme buttons
  $app.querySelectorAll('[data-ov-mode]').forEach(btn => btn.onclick = async () => {
    const m = btn.dataset.ovMode;
    if (await save('overlay_mode', m)) {
      ovState.mode = m;
      $app.querySelectorAll('[data-ov-mode]').forEach(b => b.classList.toggle('active', b.dataset.ovMode === m));
      refreshOvPreview();
    }
  });
  $app.querySelectorAll('[data-ov-theme]').forEach(btn => btn.onclick = async () => {
    const th = btn.dataset.ovTheme;
    if (await save('overlay_theme', th)) {
      ovState.theme = th;
      $app.querySelectorAll('[data-ov-theme]').forEach(b => b.classList.toggle('active', b.dataset.ovTheme === th));
      refreshOvPreview();
    }
  });

  // Backups summary & Selective Restore modal
  let bkData = bkInit;
  const drawBkSummary = () => {
    const el = document.getElementById('bkSummary');
    if (!el) return;
    const sn = bkData.snapshots || [];
    const sv = bkData.saves || [];
    const latest = sn[0] ? fmtWhen(sn[0].ts) : 'None yet';
    el.innerHTML = `<div class="kv small">
      <div>Saved snapshots</div><div class="tnum"><b>${sn.length}</b> (latest: ${esc(latest)})</div>
      <div>Rolling game saves</div><div class="tnum"><b>${sv.length}</b> game${sv.length === 1 ? '' : 's'}</div>
      <div>Total backup size</div><div class="tnum"><b>${fmtBytes(bkData.total_bytes || 0)}</b></div>
    </div>`;
  };
  drawBkSummary();
  const refreshBk = async () => { try { bkData = await api('/api/backups'); drawBkSummary(); } catch (e) { } };

  const bkNow = document.getElementById('bkNow');
  if (bkNow) bkNow.onclick = async () => {
    bkNow.disabled = true; bkNow.textContent = 'Backing up…';
    try {
      const r = await post('/api/backups/create', {});
      toast(`Backup saved (${fmtBytes(r.snapshot.total_bytes || 0)})`, 4000);
      await refreshBk();
    } catch (e) { toast(e.message, 5000); }
    finally { bkNow.disabled = false; bkNow.textContent = 'Back up now'; }
  };
  const bkOpen = document.getElementById('bkOpenDir');
  if (bkOpen) bkOpen.onclick = () => post('/api/backups/open-folder', {}).catch(e => toast(e.message, 4000));
  const bkRes = document.getElementById('bkRestoreBtn');
  if (bkRes) bkRes.onclick = async () => {
    await refreshBk();
    openBackupRestoreModal(bkData, refreshBk);
  };

  // Settings, Phone app: one button turns phone access on; the QR code opens /phone on the phone, which gives Android
  // the GameLogger app (one tap connects it) and iPhone the Add to Home Screen steps
  const ph = document.getElementById('phoneSetup');
  if (ph) {
    const lanD = d.lan || {}, addrs = lanD.addresses || [], port = lanD.port || 8765;
    const hasApk = !!lanD.apk;
    const hn = location.hostname, onPc = ['127.0.0.1', 'localhost', '::1', '[::1]'].includes(hn);
    const warn = (t) => `<div class="gpick warn" style="margin:8px 0">${ICON.warning}<span>${t}</span></div>`;
    if (!onPc) {
      const inApp = !!(window.GameLoggerApp && window.GameLoggerApp.changePc);
      ph.innerHTML = `<div class="field"><div><div class="lbl">This phone</div><div class="hint">Connected to GameLogger at ${esc(location.host)}. Settings only change on the PC itself.</div></div>${inApp ? '<button class="btn" id="phChange">Change PC</button>' : ''}</div>`;
      const b = document.getElementById('phChange');
      if (b) b.onclick = () => window.GameLoggerApp.changePc();
    } else if (!c.allow_lan) {
      ph.innerHTML = `<div class="field"><div><div class="lbl">GameLogger on your phone</div><div class="hint">Live stats while you play, screenshots and the in-game HUD, plus your games and sessions. ${hasApk ? 'Android phones get the GameLogger app' : 'Android phones add it to their Home screen'} and iPhones add it to their Home Screen. The phone needs to be on the same Wi-Fi as this PC.</div></div><button class="btn primary" id="phSetup">Set up my phone</button></div>`;
      document.getElementById('phSetup').onclick = async (ev) => {
        ev.target.disabled = true;
        if (!(await save('allow_lan', true))) ev.target.disabled = false;
      };
    } else {
      let h = '';
      if (!d.running) h += warn('GameLogger is off, so your phone can\'t connect yet. Switch it on from the desktop shortcut.');
      if (lanD.private === false) h += warn('Windows has this network set to <b>Public</b>, so it won\'t let your phone in. In Windows Settings, open Network &amp; internet, then your Wi-Fi or Ethernet connection, and set Network profile type to <b>Private</b>. <button class="btn ghost" data-ph-again style="padding:2px 8px;font-size:12px">Check again</button>');
      if (!addrs.length) h += warn('This PC isn\'t connected to a network your phone can reach. Connect it to your Wi-Fi or router, then <button class="btn ghost" data-ph-again style="padding:2px 8px;font-size:12px">check again</button>.');
      else {
        const base = `${addrs[0]}:${port}`;
        h += `<div style="display:flex;gap:18px;align-items:center;flex-wrap:wrap;margin:10px 0 6px">
          <div class="qr"><canvas id="qr"></canvas></div>
          <div style="flex:1;min-width:220px">
            <div class="lbl">Set up your phone</div>
            <ol class="small ink2" style="margin:6px 0 8px;padding-left:20px;display:grid;gap:6px">
              <li>Point your phone's camera at this code and open the link.</li>
              <li>${hasApk ? '<b>Android:</b> install the GameLogger app, then tap <b>Connect</b>.' : '<b>Android:</b> open GameLogger, then <b>Add to Home screen</b>.'}<br><b>iPhone:</b> open GameLogger, then Share, <b>Add to Home Screen</b>.</li>
            </ol>
            <div class="hint">No camera? In the phone's browser, go to <b id="phUrl">http://${esc(base)}/phone</b>.${hasApk ? ` The app asks for <b id="phAddr">${esc(base)}</b>.` : ''}${addrs.length > 1 ? `<br>Using a VPN or multiple adapters? Try another address: ${addrs.map((a, i) => `<button type="button" class="btn ghost" data-ph-ip="${esc(a)}" style="padding:1px 7px;font-size:12px;margin:2px 2px 0 0${i === 0 ? ';font-weight:700' : ''}">${esc(`${a}:${port}`)}</button>`).join('')}` : ''}</div>
          </div></div>`;
      }
      h += `<div class="field"><div><div class="lbl">Phone access is on</div><div class="hint">Phones on this Wi-Fi can open GameLogger while it's running: they can watch, take screenshots and switch the HUD. Everything else only changes on this PC.</div></div><button class="btn ghost" id="phOff">Turn off</button></div>`;
      ph.innerHTML = h;
      const drawPhoneQr = (ip) => {
        const b = `${ip}:${port}`;
        const uEl = document.getElementById('phUrl'); if (uEl) uEl.textContent = `http://${b}/phone`;
        const aEl = document.getElementById('phAddr'); if (aEl) aEl.textContent = b;
        try { QR.draw(document.getElementById('qr'), `http://${b}/phone`); } catch (e) { /* no canvas */ }
        ph.querySelectorAll('[data-ph-ip]').forEach(btn => { btn.style.fontWeight = btn.dataset.phIp === ip ? '700' : ''; });
      };
      if (addrs.length) drawPhoneQr(addrs[0]);
      ph.querySelectorAll('[data-ph-ip]').forEach(btn => { btn.onclick = () => drawPhoneQr(btn.dataset.phIp); });
      ph.querySelectorAll('[data-ph-again]').forEach(b => { b.onclick = () => route(true); });
      document.getElementById('phOff').onclick = () => save('allow_lan', false);
    }
  }

  // Settings, This PC: show or hide a part of the app, or leave it to what GameLogger finds
  $app.querySelectorAll('select[data-feat]').forEach(sel => sel.addEventListener('change', async () => {
    const over = Object.assign({}, c.features || {});
    if (sel.value === 'auto') delete over[sel.dataset.feat]; else over[sel.dataset.feat] = sel.value === 'show';
    if (await save('features', over)) { c.features = over; await refreshStatus(); route(true); }
  }));

  document.getElementById('openData').onclick = () => post('/api/open-folder', {}).catch(e => toast(e.message, 4000));
  document.getElementById('reproc').onclick = async () => { try { await post('/api/reprocess', {}); toast('Re-analysing in the background. Pages update as sessions finish.', 4000); } catch (e) { toast(e.message, 4000); } };
  document.getElementById('libs').onclick = async () => {
    try {
      const L = (await api('/api/libraries')).games;
      document.getElementById('libList').innerHTML = `<div class="tablewrap" style="max-height:320px;overflow:auto"><table><thead><tr><th>Game</th><th>Store</th><th>Folder</th></tr></thead><tbody>
        ${L.map(g => `<tr><td>${esc(g.name)}</td><td>${esc(g.source)}</td><td class="muted small">${esc(g.root)}</td></tr>`).join('')}</tbody></table></div>`;
    } catch (e) { toast(e.message, 4000); }
  };
  alertsEditor(c.custom_alerts || []);
  const hdrTargets = { ...(c.hdr_targets || {}) };
  $app.querySelectorAll('[data-hdr-key]').forEach(inp => {
    inp.dataset.prev = inp.value;
    inp.addEventListener('change', () => {
      const v = Number(inp.value);
      if (!isFinite(v) || v < 100 || v > 10000) { inp.value = inp.dataset.prev; toast('Enter a value between 100 and 10000 nits', 3500); return; }
      inp.dataset.prev = String(Math.round(v));
      hdrTargets[inp.dataset.hdrKey] = Math.round(v);
      save('hdr_targets', hdrTargets);
    });
  });
  const hdrProbeBtn = document.getElementById('hdrProbe');
  if (hdrProbeBtn) hdrProbeBtn.onclick = async () => {
    const out = document.getElementById('hdrProbeOut');
    out.textContent = 'Checking live display…';
    try {
      const r = await api('/api/hdr/probe');
      if (!r.ok) { out.textContent = r.error || 'Capture unavailable.'; return; }
      const fr = r.frame;
      const oi = r.output || {};
      if (!fr) out.textContent = r.note || `Display ready (${oi.hdr_active ? 'HDR active' : 'SDR'}, Windows max ${fmt(oi.win_max_nits)} nits).`;
      else if (fr.hdr) out.textContent = `Working (${r.ms} ms): HDR active — current screen peak ${fmt(fr.p999)} nits (max ${fmt(fr.peak)}), avg ${fmt(fr.avg)} nits, Windows max ${fmt(oi.win_max_nits)} nits.`;
      else out.textContent = `Working (${r.ms} ms): display is currently in SDR (Windows HDR is off).`;
    } catch (e) { out.textContent = e.message; }
  };
  bindDeleted(d.deleted_keep_days || 30);
  const offBtn = document.getElementById('turnOff');
  if (offBtn) offBtn.onclick = async () => {
    if (!await confirmBox('Turn GameLogger off?', 'Any session in progress is saved first. HWiNFO, PresentMon and GameLogger then close and it stays off after a restart.', 'Turn off', true)) return;
    try { await post('/api/control/off', {}); toast('Turning off. You can close this window.', 6000); } catch (e) { toast(e.message, 5000); }
  };
};

// Selective backup restore modal (pick date + checkboxes for each part + optional latest game saves)
function openBackupRestoreModal(bkData, onDone) {
  const snaps = bkData.snapshots || [];
  const saves = bkData.saves || [];
  if (!snaps.length && !saves.length) {
    toast('No backups yet — click "Back up now" first.', 4000);
    return;
  }
  let selSnapId = snaps[0] ? snaps[0].id : null;
  const checkedParts = new Set();
  const checkedSaves = new Set();
  modal(`<div class="bk-modal-inner"></div>`, (box, close) => {
    box.classList.add('bk-modal-box');
    const draw = () => {
      const snap = snaps.find(s => s.id === selSnapId) || snaps[0] || null;
      const parts = (snap && snap.parts) || {};
      const partDefs = [
        ['config', 'GameLogger settings (config.json)'],
        ['database', 'GameLogger database (sessions & profiles)'],
        ...(featShown('ab_tagging') || parts.afterburner ? [['afterburner', 'MSI Afterburner profiles (.cfg)']] : []),
        ['game_settings', 'Game graphics & HDR mod settings'],
      ];
      const gsItems = (parts.game_settings && parts.game_settings.items) || [];
      box.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px">
          <div><h2 style="margin:0">Restore from backup</h2><p class="small ink2" style="margin:2px 0 0">A fresh safety backup is always taken automatically before restoring.</p></div>
          <button type="button" class="btn ghost" data-x aria-label="Close">✕</button>
        </div>
        ${snaps.length ? `
          <div>
            <div class="small ink2" style="margin-bottom:6px;font-weight:600">1. Choose a backup date</div>
            <div class="bk-dates">
              ${snaps.map(s => {
                const trig = s.trigger === 'auto' ? 'Daily' : s.trigger === 'pre-restore' ? 'Pre-restore' : 'Manual';
                const pCnt = Object.keys(s.parts || {}).length;
                return `<button type="button" class="bk-date-row ${s.id === selSnapId ? 'selected' : ''}" data-sid="${esc(s.id)}">
                  <span><b>${esc(fmtWhen(s.ts))}</b> <span class="chip" style="padding:1px 6px;font-size:10.5px;margin-left:6px">${trig}</span></span>
                  <span class="small muted tnum">${pCnt} parts · ${fmtBytes(s.total_bytes || 0)}</span>
                </button>`;
              }).join('')}
            </div>
          </div>
          <div>
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
              <span class="small ink2" style="font-weight:600">2. Choose which parts to restore</span>
              <span class="small"><button type="button" class="linkbtn small" id="bkSelAll">Select all</button> · <button type="button" class="linkbtn small" id="bkSelNone">Clear</button></span>
            </div>
            <div class="bk-parts">
              ${partDefs.map(([k, lbl]) => {
                const p = parts[k];
                const disabled = !p;
                const warn = k === 'afterburner' && bkData.afterburner_running ? ' <span style="color:var(--warning)">(close Afterburner first)</span>' : '';
                const checked = !disabled && checkedParts.has(k);
                return `<div class="bk-part-row">
                  <label style="${disabled ? 'opacity:.45' : ''}"><input type="checkbox" data-bk-part="${k}" ${disabled ? 'disabled' : ''} ${checked ? 'checked' : ''}><span>${esc(lbl)}${warn}</span></label>
                  <span class="small muted tnum">${p ? `${p.files} file${p.files === 1 ? '' : 's'} · ${fmtBytes(p.bytes || 0)}` : 'not in backup'}</span>
                </div>`;
              }).join('')}
              ${gsItems.length ? `<details class="eff-more" style="margin-top:4px"><summary class="small muted">Inspect ${gsItems.length} backed-up game settings &amp; HDR mod files</summary>
                <div class="small muted tnum" style="max-height:130px;overflow:auto;margin-top:6px;display:grid;gap:3px">${gsItems.map(it => `<div>${esc(it.game_name || it.game_key || '')} — ${esc(it.name || '')} (${fmtBytes(it.bytes || 0)})</div>`).join('')}</div></details>` : ''}
            </div>
          </div>` : ''}
        ${saves.length ? `
          <div>
            <div class="small ink2" style="margin-bottom:6px;font-weight:600">${snaps.length ? '3. ' : ''}Latest game saves (rolling daily slot)</div>
            <div class="bk-parts">
              ${saves.map(sv => `<div class="bk-part-row">
                <label><input type="checkbox" data-bk-save="${esc(sv.slug)}" ${checkedSaves.has(sv.slug) ? 'checked' : ''}><span><b>${esc(sv.game_name)}</b> <span class="muted small">· ${esc(fmtWhen(sv.ts))}</span></span></label>
                <span class="small muted tnum">${(sv.files || []).length} file${(sv.files || []).length === 1 ? '' : 's'} · ${fmtBytes(sv.total_bytes || 0)}</span>
              </div>`).join('')}
            </div>
          </div>` : ''}
        <div class="acts">
          <button type="button" class="btn" data-x>Cancel</button>
          <button type="button" class="btn primary" id="bkDoRestore">Restore selected</button>
        </div>`;

      box.querySelectorAll('[data-x]').forEach(b => b.onclick = close);
      box.querySelectorAll('[data-bk-part]').forEach(cb => cb.onchange = () => {
        if (cb.checked) checkedParts.add(cb.dataset.bkPart); else checkedParts.delete(cb.dataset.bkPart);
      });
      box.querySelectorAll('[data-bk-save]').forEach(cb => cb.onchange = () => {
        if (cb.checked) checkedSaves.add(cb.dataset.bkSave); else checkedSaves.delete(cb.dataset.bkSave);
      });
      const selAll = box.querySelector('#bkSelAll');
      if (selAll) selAll.onclick = () => {
        box.querySelectorAll('[data-bk-part]:not(:disabled)').forEach(cb => { cb.checked = true; checkedParts.add(cb.dataset.bkPart); });
      };
      const selNone = box.querySelector('#bkSelNone');
      if (selNone) selNone.onclick = () => {
        box.querySelectorAll('[data-bk-part]').forEach(cb => { cb.checked = false; });
        checkedParts.clear();
      };
      box.querySelectorAll('[data-sid]').forEach(b => b.onclick = () => { selSnapId = b.dataset.sid; draw(); });
      box.querySelector('#bkDoRestore').onclick = async () => {
        const chosenParts = [...box.querySelectorAll('[data-bk-part]:checked')].map(x => x.dataset.bkPart);
        const chosenSaves = [...box.querySelectorAll('[data-bk-save]:checked')].map(x => x.dataset.bkSave);
        if (!chosenParts.length && !chosenSaves.length) return toast('Tick at least one item to restore', 3500);
        const btn = box.querySelector('#bkDoRestore');
        btn.disabled = true; btn.textContent = 'Restoring…';
        try {
          const r = await post('/api/backups/restore', { snapshot_id: selSnapId, parts: chosenParts, save_slugs: chosenSaves });
          const msg = (r.restored || []).length ? 'Restored: ' + r.restored.join(', ') : 'Nothing restored';
          toast(r.errors && r.errors.length ? `${msg} (warnings: ${r.errors.join('; ')})` : msg, 6000);
          close();
          if (onDone) onDone();
          if (chosenParts.includes('config') || chosenParts.includes('database')) route(true);
        } catch (e) {
          toast(e.message || 'Restore failed', 6000);
          btn.disabled = false; btn.textContent = 'Restore selected';
        }
      };
    };
    draw();
  });
}

// Settings, Recently deleted: sessions deleted from their page, kept for a while so they can be restored
function deletedBlock(list, days) {
  const local = G.status.local !== false;
  return `<h2>Recently deleted</h2>
    <p class="small ink2" style="margin:6px 0 0">Deleted sessions don't count anywhere. They're kept here for ${days} days, then removed for good.${local ? '' : ' Restore or delete them from the PC itself.'}</p>
    ${list.length ? list.map(x => { const left = Math.max(0, Math.ceil((x.expires_ts - Date.now() / 1000) / 86400));
      return `<div class="field delrow"><div><div class="lbl">${esc(x.game_name || x.id)}</div>
        <div class="hint">${x.start_ts ? esc(fmtWhen(x.start_ts)) : ''}, ${esc(fmtDur(x.duration_s))}${x.profile ? ', ' + esc(x.profile) : ''}. Deleted ${esc(fmtAgo(x.deleted_ts))}, ${left <= 1 ? 'removed for good within a day' : `removed for good in ${left} days`}${x.bytes ? ` (${fmtBytes(x.bytes)})` : ''}.</div></div>
        ${local ? `<div class="toolbar"><button class="btn" data-restore="${esc(x.id)}">Restore</button><button class="btn danger" data-purge="${esc(x.id)}">Delete permanently</button></div>` : ''}</div>`; }).join('')
      : '<p class="muted" style="margin-top:10px">Nothing deleted. Use Delete session on a session\'s page to remove one, for example a game left open for a few minutes.</p>'}`;
}
function bindDeleted(days) {
  const box = document.getElementById('recentlyDeleted'); if (!box) return;
  const redraw = async () => { try { const r = await api('/api/deleted'); box.innerHTML = deletedBlock(r.sessions, r.keep_days); bindDeleted(r.keep_days); } catch (e) { toast(e.message, 4000); } };
  const find = id => box.querySelector(`[data-restore="${CSS.escape(id)}"]`)?.closest('.field')?.querySelector('.lbl')?.textContent || 'This session';
  box.querySelectorAll('[data-restore]').forEach(b => b.onclick = async () => {
    b.disabled = true;
    try { await post('/api/deleted/restore', { id: b.dataset.restore }); toast(`${find(b.dataset.restore)} restored`); refreshTower(); }
    catch (e) { toast(e.message, 5000); b.disabled = false; return; }
    redraw();
  });
  box.querySelectorAll('[data-purge]').forEach(b => b.onclick = async () => {
    const name = find(b.dataset.purge);
    if (!await confirmBox(`Delete ${name} permanently?`, 'Its analysis and raw logs are removed for good. This can\'t be undone.', 'Delete permanently', true)) return;
    try { await post('/api/deleted/purge', { id: b.dataset.purge }); toast('Deleted permanently'); }
    catch (e) { toast(e.message, 5000); return; }
    redraw();
  });
}

// disk space GameLogger uses (processor.storage_bytes with detail)
function storageBlock(st) {
  if (!st.kinds) return `<div class="field"><div><div class="lbl">Storage used</div><div class="hint">${fmtBytes(st.total)} in total, ${fmtBytes(st.raw)} of it per-frame and sensor detail.</div></div></div>`;
  const all = st.everything || st.total || 1, top = Math.max(...st.kinds.map(k => k.bytes), 1);
  const disk = st.disk;
  const used = disk ? 1 - disk.free / disk.total : null;
  return `<div class="sub-h" style="margin-top:14px"><b>Storage used: ${fmtBytes(all)}</b></div>
    <div class="kv small" style="margin-top:8px;grid-template-columns:1fr auto">${st.kinds.filter(k => k.bytes).map(k => `<div><div>${esc(k.name)}</div><div class="meter" style="margin-top:3px"><span style="width:${(k.bytes / top * 100).toFixed(1)}%"></span></div></div><div class="tnum" style="align-self:end">${fmtBytes(k.bytes)}</div>`).join('')}</div>
    ${(st.games || []).length ? `<details class="sets" style="margin-top:10px"><summary>By game</summary><div class="kv small" style="margin-top:6px">${st.games.map(g => `<div>${esc(g.name)} <span class="muted">(${g.sessions} session${g.sessions > 1 ? 's' : ''})</span></div><div class="tnum">${fmtBytes(g.bytes)}</div>`).join('')}</div></details>` : ''}
    <div class="kv small" style="margin-top:10px">
      ${st.per_hour ? `<div>For each hour you play</div><div class="tnum">about ${fmtBytes(st.per_hour)}</div>` : ''}
      ${st.projection && st.projection.days ? `<div>At your usual ${fmt(st.projection.hours_per_day, 1)} h a day, with these keep times</div><div class="tnum">levels off around ${fmtBytes(st.projection.bytes)}</div>` : ''}
      ${st.projection && !st.projection.days ? `<div>At your usual ${fmt(st.projection.hours_per_day, 1)} h a day, keeping everything</div><div class="tnum">grows about ${fmtBytes(st.projection.per_year)} a year</div>` : ''}
      ${disk ? `<div>Free on ${esc(disk.drive)}</div><div class="tnum">${fmtBytes(disk.free)} of ${fmtBytes(disk.total)} (${fmt(used * 100)}% full)</div>` : ''}</div>`;
}

// your own sensor limits (config custom_alerts, watched live by guard.py)
function alertsEditor(rules) {
  const box = document.getElementById('alList');
  if (!box) return;
  const nice = n => (n || '').replace(/\s*\[[^\]]*\]\s*$/, '');
  const save = async list => { try { await post('/api/settings', { custom_alerts: list }); rules = list; draw(); toast('Saved'); } catch (e) { toast(e.message, 5000); } };
  const draw = () => {
    box.innerHTML = rules.length ? `<div class="tablewrap"><table><thead><tr><th>Sensor</th><th>Alarm when</th><th class="n">For</th><th>On</th><th></th></tr></thead><tbody>
      ${rules.map((r, i) => `<tr><td style="white-space:normal"><b>${esc(nice(r.name))}</b><div class="small muted">${esc(r.group || '')}${r.occ ? ` (number ${r.occ + 1} of that name)` : ''}</div></td>
        <td>${r.op === '<' ? 'below' : 'above'} ${fmt(r.value, r.unit === 'V' ? 3 : 2)} ${esc(r.unit || '')}</td><td class="n">${r.for_s ? r.for_s + ' s' : 'at once'}</td>
        <td><label class="switch"><input type="checkbox" data-on="${i}" ${r.on !== false ? 'checked' : ''}><span></span></label></td>
        <td><button class="btn ghost" data-edit="${i}">Edit</button><button class="btn ghost" data-del="${i}">Remove</button></td></tr>`).join('')}</tbody></table></div>`
      : '<p class="small muted">None yet. Ideas: GPU memory junction above 95 °C, hot spot above 90 °C, +12V below 11.6 V, CPU above 90 °C.</p>';
    box.querySelectorAll('[data-on]').forEach(cb => cb.onchange = () => save(rules.map((r, i) => i === +cb.dataset.on ? { ...r, on: cb.checked } : r)));
    box.querySelectorAll('[data-del]').forEach(b => b.onclick = () => save(rules.filter((_, i) => i !== +b.dataset.del)));
    box.querySelectorAll('[data-edit]').forEach(b => b.onclick = () => edit(+b.dataset.edit));
  };
  const edit = async (idx) => {
    const cur = idx == null ? null : rules[idx];
    let cat = null, pick = cur ? { name: cur.name, group: cur.group, occ: cur.occ, unit: cur.unit } : null;
    modal(`<h2>${cur ? 'Edit limit' : 'Add a limit'}</h2>
      <input id="alFind" type="search" placeholder="Search sensors: memory junction, hot spot, +12V, CPU" autocomplete="off">
      <div id="alRes" class="gcres"><p class="muted small">Loading sensors from your newest session's HWiNFO log</p></div>
      <div id="alPicked" class="small"></div>
      <div class="toolbar"><select id="alOp"><option value=">">Above</option><option value="<">Below</option></select>
        <input id="alVal" type="number" step="any" style="width:110px" placeholder="Value"><span id="alUnit" class="muted"></span>
        <label class="small ink2">for <input id="alFor" type="number" min="0" max="3600" style="width:70px" value="${cur ? cur.for_s : 0}"> s</label></div>
      <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn primary" id="alOk">${cur ? 'Save' : 'Add'}</button></div>`, (m, close) => {
      m.style.width = 'min(620px, 100%)';
      if (cur) { m.querySelector('#alOp').value = cur.op; m.querySelector('#alVal').value = cur.value; }
      const showPick = () => {
        m.querySelector('#alPicked').innerHTML = pick ? `Watching <b>${esc(nice(pick.name))}</b> <span class="muted">${esc(pick.group || '')}${pick.now != null ? `, ${fmt(pick.min, 2)} to ${fmt(pick.max, 2)} ${esc(pick.unit)} last session` : ''}</span>` : '<span class="muted">Pick a sensor above.</span>';
        m.querySelector('#alUnit').textContent = pick ? pick.unit : '';
      };
      const drawRes = () => {
        const res = m.querySelector('#alRes');
        if (!cat) return;
        if (!cat.length) { res.innerHTML = '<p class="muted small">No HWiNFO log found in your sessions yet. Play a game first.</p>'; return; }
        const words = m.querySelector('#alFind').value.trim().toLowerCase().split(/\s+/).filter(Boolean);
        const hits = cat.filter(c => words.every(w => (c.name + ' ' + c.group).toLowerCase().includes(w))).slice(0, 50);
        res.innerHTML = hits.length ? hits.map(c => `<button class="gchit btn ghost" style="text-align:left;justify-content:flex-start" data-i="${c.i}"><span><b>${esc(nice(c.name))}</b> <span class="muted">${esc(c.unit)}, ${fmt(c.min, 2)} to ${fmt(c.max, 2)}</span><br><span class="small muted">${esc(c.group)}</span></span></button>`).join('')
          : '<p class="muted small">No sensor matches that.</p>';
        res.querySelectorAll('[data-i]').forEach(b => b.onclick = () => {
          const c = cat.find(x => x.i === +b.dataset.i);
          pick = { name: c.name, group: c.group, occ: c.occ, unit: c.unit, min: c.min, max: c.max, now: c.max };
          if (!m.querySelector('#alVal').value) m.querySelector('#alVal').value = Number((c.max * 1.05).toPrecision(3));
          showPick();
        });
      };
      showPick();
      m.querySelector('#alFind').oninput = drawRes;
      api('/api/sensors').then(r => { cat = r.sensors || []; drawRes(); }).catch(() => { cat = []; drawRes(); });
      m.querySelector('[data-x]').onclick = close;
      m.querySelector('#alOk').onclick = () => {
        const v = parseFloat(m.querySelector('#alVal').value);
        if (!pick) return toast('Pick a sensor first');
        if (!isFinite(v)) return toast('Enter the value to alarm at');
        const r = { id: cur ? cur.id : 'a' + Date.now().toString(36), name: pick.name, group: pick.group || '', occ: pick.occ || 0, unit: pick.unit || '',
          op: m.querySelector('#alOp').value, value: v, for_s: Math.max(0, parseInt(m.querySelector('#alFor').value || '0', 10) || 0), on: cur ? cur.on !== false : true };
        close(); save(idx == null ? [...rules, r] : rules.map((x, i) => i === idx ? r : x));
      };
    });
  };
  document.getElementById('alAdd').onclick = () => edit(null);
  draw();
}

// ---------------------------------------------------------------- guide
// PAGES.guide lives in guide.js


// ---------------------------------------------------------------- power to hold the cap (stats.efficiency)
// One tile per game x cap x frame generation: GPU watts big, with a gauge against the power limit and GPU busy as a ring.
// Once a game has been played on more than one profile the tile becomes a head-to-head: a bar per profile, the saving on top.
// Every number is still in the table under "All the numbers".
const artSlug = (key) => String(key).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 80) || 'game';
const effHue = (w, lim) => { const f = Math.max(0, Math.min(1, (w || 0) / lim)); return Math.round(150 - Math.max(0, f - 0.45) / 0.55 * 115); };
const fgText = (g) => g.frame_gen ? `Frame gen${g.fg_factor > 1 ? ` ${g.fg_factor}x` : ''}` : '';
const modsText = (g) => (g.mods || []).map(m => m.replace(/ proxy.*$/, ' proxy')).join(', ');
const effMode = (g) => `${g.capped ? `${g.cap} fps cap` : 'Uncapped'}${g.frame_gen ? ', ' + fgText(g).toLowerCase() : ''}${(g.mods || []).length ? ', mods' : ''}`;
const effPlural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;

function effRing(pct) {
  const r = 30, c = 2 * Math.PI * r, v = Math.max(0, Math.min(100, pct || 0));
  const sub = pct == null ? '' : pct >= 95 ? 'maxed out' : `${fmt(100 - pct)}% spare`;
  return `<div class="eff-ring">
    <div class="dial"><svg viewBox="0 0 76 76" aria-hidden="true"><circle cx="38" cy="38" r="${r}" class="trk"/>
      <circle cx="38" cy="38" r="${r}" class="val" style="--c:${c.toFixed(1)};stroke-dasharray:${(c * v / 100).toFixed(1)} ${c.toFixed(1)}"/></svg>
      <b class="tnum">${pct == null ? '–' : fmt(pct)}<small>%</small></b></div>
    <div class="cap">GPU busy ${info(TIPS.gpubusy)}${sub ? `<span>${sub}</span>` : ''}</div></div>`;
}

const effStat = (l, v, unit = '', tip = '') =>
  `<div class="s"><div class="l">${l}${tip ? ' ' + info(tip) : ''}</div><div class="v">${v}${unit ? `<small>${unit}</small>` : ''}</div></div>`;

function effTile(g, opts, lim, i) {
  const P = g.profiles, multi = P.length > 1, best = P.find(r => r.profile === g.best) || P[0];
  const tags = `<div class="eff-tags">${g.capped ? `<span class="eff-tag cap">${g.cap} fps cap</span>` : '<span class="eff-tag">Uncapped</span>'}${g.frame_gen ? `<span class="eff-tag fg">${fgText(g)}</span>` : ''}${(g.mods || []).length ? `<span class="eff-tag" title="${esc('Mods found in the game folder: ' + modsText(g) + '. Only sessions with the same mods are compared.')}">Mods</span>` : ''}</div>`;
  const head = opts.game === false ? '' :
    `<a class="eff-art" href="#/game/${encodeURIComponent(g.game_key)}" title="Open ${esc(g.game)}" style="background-image:url('/art/${artSlug(g.game_key)}-header.jpg'),${phBg(g.game_key)}">
      <span class="nm">${esc(g.game)}</span>${tags}</a>`;
  let body, win = false;
  if (!multi) {
    const r = best, w = r.gpu_power;
    body = `<div class="eff-main"><div class="eff-w">
        <div class="l">${g.capped ? 'GPU power to hold it' : 'GPU power'}</div>
        <div class="big"><b class="tnum">${fmt(w)}</b><small>W</small></div>
        <div class="eff-gauge" title="${fmt(w)} W of your ${fmt(lim)} W limit (${fmt((w || 0) / lim * 100)}%)"><i style="width:${Math.min(100, (w || 0) / lim * 100).toFixed(1)}%;--h:${effHue(w, lim)}"></i></div>
        <div class="eff-scale"><span>0</span><span>${fmt(lim)} W limit</span></div></div>
      ${effRing(r.gpu_busy_pct)}</div>
      <div class="eff-stats">${g.capped
        ? effStat('1% low', fmt(r.p1_fps), 'fps', 'Frame rate of your slowest 1% of frames') + effStat('Whole PC', fmt(r.pc_w), 'W', 'Whole PC from the wall, estimated') + effStat('Per hour', fmtRate(r.pence_ph), '', 'Electricity cost for each hour played')
        : effStat('Avg fps', fmt(r.avg_fps)) + effStat('1% low', fmt(r.p1_fps), 'fps', 'Frame rate of your slowest 1% of frames') + effStat('Per 100 W', fmt((r.fps_per_w || 0) * 100, 1), 'fps', 'Frames per second for each 100 W of GPU power')}</div>`;
  } else {
    const val = r => g.capped ? (r.gpu_power || 0) : (r.fps_per_w || 0) * 100;
    const max = Math.max(...P.map(val), 1);
    let v = '';
    const sgn = (x) => `${x > 0 ? '+' : x < 0 ? '−' : ''}${fmt(Math.abs(x), 1)}%`;
    if (g.vs && (g.verdict === 'unexplained' || g.verdict === 'few')) {
      const what = g.capped ? 'power' : 'fps per watt';
      const why = g.verdict === 'few'
        ? `${effPlural(Math.min(...P.map(r => r.sessions)), 'session')} on one profile isn't enough: power and fps change with where you are in the game.`
        : `A ${sgn(g.measured_pct)} gap in ${what}, but the two profiles' voltages${g.clk_diff_pct != null ? ` and clocks (${sgn(g.clk_diff_pct)})` : ''} only account for about ${sgn(g.expected_pct || 0)}. The sessions differ in scene or settings, not the overclock.`;
      v = `<div class="eff-verdict" title="${esc(`Measured ${sgn(g.measured_pct)}; the profiles explain ${g.expected_pct != null ? sgn(g.expected_pct) : '?'}; sessions vary ±${fmt(g.noise_pct, 1)}% on their own`)}"><b>?</b><span><strong>Can't tell yet</strong><br>${why}</span></div>`;
    } else if (g.vs && g.verdict === 'same') {
      v = `<div class="eff-verdict"><b>≈</b><span>No real difference: the ${sgn(g.measured_pct)} gap is within how much sessions vary on their own (±${fmt(g.noise_pct, 1)}%)</span></div>`;
    } else if (g.capped && g.vs && g.saving_w != null) {
      const p1 = g.p1_change_pct == null ? '' : Math.abs(g.p1_change_pct) < 2 ? ', same 1% lows' : g.p1_change_pct > 0 ? `, 1% lows +${fmt(g.p1_change_pct, 1)}%` : `, 1% lows −${fmt(-g.p1_change_pct, 1)}%`;
      win = g.saving_w > 5;
      v = win ? `<div class="eff-verdict good"><b class="tnum">−${fmt(g.saving_w)} W</b><span><strong>${esc(g.best)}</strong> vs ${esc(g.vs)}<br>${fmt(g.saving_pct)}% less power${p1}</span></div>`
        : `<div class="eff-verdict"><b>≈</b><span>Every profile needs about the same power for ${g.cap} fps</span></div>`;
    } else if (!g.capped && g.vs && g.eff_gain_pct != null) {
      win = Math.abs(g.eff_gain_pct) >= 3;
      v = win ? `<div class="eff-verdict good"><b class="tnum">+${fmt(g.eff_gain_pct, 1)}%</b><span><strong>${esc(g.best)}</strong> vs ${esc(g.vs)}<br>more fps for each watt</span></div>`
        : `<div class="eff-verdict"><b>≈</b><span>Profiles are within a few percent on fps per watt</span></div>`;
    }
    const bars = P.map((r, j) => `<div class="eff-bar ${r.profile === g.best ? 'best' : ''}" style="--j:${j}">
        <div class="top">${profileChip(r.profile)}<span class="tnum">${g.capped ? `${fmt(r.gpu_power)} W` : `${fmt(val(r), 1)} fps/100 W`}</span></div>
        <div class="track"><i style="width:${(val(r) / max * 100).toFixed(1)}%"></i></div>
        <div class="sub">${g.capped ? '' : `${fmt(r.gpu_power)} W · `}GPU busy ${fmt(r.gpu_busy_pct)}% · 1% low ${fmt(r.p1_fps)} · ${effPlural(r.sessions, 'session')}</div></div>`).join('');
    body = v + `<div class="eff-bars">${bars}</div>`;
  }
  const few = multi && P.some(r => r.sessions < 2) && g.verdict !== 'few';
  const hours = P.reduce((a, r) => a + (r.hours || 0), 0);
  const leftOut = g.left_out_not_gpu ? `<div class="small muted" style="margin-top:8px">${effPlural(g.left_out_not_gpu, 'session')} left out: the CPU or the scene set the frame rate, not the GPU.</div>` : '';
  const foot = `${leftOut}<div class="eff-foot">${multi ? `<span>${P.length} profiles</span>` : profileChip(best.profile)}
    <span>${few ? `<span class="eff-few" title="Some profiles have one session here. Power depends on where you are in the game, so play the same area (or mark a benchmark run) on each for a fair read.">${ICON.warning}more sessions needed</span> · ` : ''}${effPlural(g.sessions, 'session')} · ${fmt(hours, 1)} h</span></div>`;
  return `<div class="eff-tile ${win ? 'win' : ''}" style="--i:${i}">${head}<div class="eff-body">${opts.game === false ? tags : ''}${body}${foot}</div></div>`;
}

function effTable(groups, opts) {
  const showGame = opts.game !== false;
  const rows = groups.flatMap(g => g.profiles.map(r => `<tr class="${r.profile === g.best && g.profiles.length > 1 ? 'eff-best' : ''}">
    ${showGame ? `<td>${esc(g.game)}</td>` : ''}<td>${esc(effMode(g))}</td><td>${profileChip(r.profile)}</td><td class="n">${r.sessions}</td>
    <td class="n">${fmt(r.gpu_power)} W</td><td class="n opt">${fmt(r.cpu_power)} W</td><td class="n opt">${fmt(r.gpu_clock_load)}</td><td class="n opt">${fmt(r.gpu_voltage_load, 3)}</td>
    <td class="n">${fmt(r.gpu_busy_pct)}%</td><td class="n">${fmt(r.avg_fps)}</td><td class="n">${fmt(r.p1_fps)}</td><td class="n opt">${fmt((r.fps_per_w || 0) * 100, 1)}</td>
    <td class="n opt">${fmt(r.j_per_frame, 2)} J</td><td class="n">${r.pc_w != null ? `${fmt(r.pc_w)} W` : '–'}</td><td class="n opt">${fmtRate(r.pence_ph)}</td></tr>`)).join('');
  return `<div class="tablewrap"><table><thead><tr>${showGame ? '<th>Game</th>' : ''}<th>Mode</th><th>Profile${info(TIPS.profile)}</th><th class="n">Sessions</th><th class="n">GPU power${info(TIPS.gpupower)}</th>
    <th class="n opt">CPU</th><th class="n opt">GPU MHz${info(TIPS.clocks)}</th><th class="n opt">Volts${info(TIPS.gpuvolt)}</th><th class="n">GPU busy${info(TIPS.gpubusy)}</th>
    <th class="n">Avg fps${info(TIPS.avg)}</th><th class="n">1% low${info(TIPS.p1)}</th><th class="n opt">fps/100 W${info(TIPS.fpsperw)}</th><th class="n opt">Per frame${info(TIPS.jperframe)}</th>
    <th class="n">Whole PC${info(TIPS.pcpower)}</th><th class="n opt">Per hour</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function effSkipped(list, opts = {}) {
  if (!list || !list.length) return '';
  return `<div class="eff-hint">${ICON.info}<span>Not compared: ${list.map(x => `${opts.game === false ? '' : `<b>${esc(x.game)}</b> `}uncapped${x.frame_gen ? `, frame gen ${x.fg_factor}x` : ''}${(x.mods || []).length ? ', with mods' : ''} (${effPlural(x.sessions, 'session')})`).join('; ')}. The CPU or the scene set the frame rate there, so fps per watt would measure where you were, not the profile. Cap the frame rate, or mark the same benchmark run on each profile, to compare.</span></div>`;
}

function effCards(groups, opts = {}) {
  if (!groups.length) return (opts.skipped && opts.skipped.length) ? effSkipped(opts.skipped, opts) : `<p class="muted">Fills in as you play: needs sessions with GPU power in the HWiNFO log.</p>`;
  const top = Math.max(0, ...groups.flatMap(g => g.profiles.map(r => r.gpu_power || 0)));
  const lim = Math.ceil(Math.max(opts.limit || Math.max(150, top * 1.15), top) / 50) * 50;
  const capped = groups.filter(g => g.capped), loose = groups.filter(g => !g.capped);
  const names = [...new Set(groups.flatMap(g => g.profiles.map(r => r.profile)))];
  let i = 0;
  const grid = list => `<div class="eff-grid">${list.map(g => effTile(g, opts, lim, i++)).join('')}</div>`;
  const sub = (t, s) => `<div class="eff-sub">${t}<span>${s}</span></div>`;
  const hint = groups.some(g => g.profiles.length > 1) || (opts.skipped || []).length ? '' :
    `<div class="eff-hint">${ICON.info}<span>${names.length === 1 ? `Everything so far is on <b>${esc(names[0])}</b>.` : 'No game has been played on more than one profile yet.'} Play any of these on another profile and its tile turns into a head-to-head showing the watts saved.</span></div>`;
  // uncapped tiles are hidden by default (folded away under a toggle that remembers your choice),
  // unless there are no capped ones to show, in which case they're all there is
  let showLoose = false;
  try { showLoose = localStorage.getItem('gl.effUncapped') === '1'; } catch (e) { }
  const looseBox = !loose.length ? '' : !capped.length ? grid(loose)
    : `<details class="eff-loose"${showLoose ? ' open' : ''} ontoggle="try{localStorage.setItem('gl.effUncapped',this.open?'1':'0')}catch(e){}">
      <summary><span class="eff-sub">Uncapped<span>more fps for each watt wins</span></span><span class="eff-toggle"><span class="eff-s">Show ${loose.length}</span><span class="eff-h">Hide</span></span></summary>
      ${grid(loose)}</details>`;
  return hint
    + (capped.length ? (loose.length && opts.game !== false ? sub('At a frame cap', 'same fps, so fewer watts wins') : '') + grid(capped) : '')
    + looseBox
    + effSkipped(opts.skipped, opts)
    + `<details class="eff-more"><summary>All the numbers</summary>${effTable(groups, opts)}</details>`;
}
