// GameLogger dashboard - Overclock lab: stability, load numbers, per-game profiles, efficiency, V/F.

function fpText(fp) {
  if (!fp) return '';
  const b = [];
  if (fp.mem_clock) b.push(`memory ${fmt(fp.mem_clock)} MHz`);
  if (fp.v_max) b.push(`max ${fmt(fp.v_max, 3)} V`);
  if (fp.clk_at_vmax) b.push(`${fmt(fp.clk_at_vmax)} MHz at that voltage`);
  if (fp.power_limit) b.push(`${fmt(fp.power_limit)} W limit`);
  if (fp.cpu_boost) b.push(`CPU up to ${fmt(fp.cpu_boost)} MHz`);
  return b.join(', ');
}
const STATUS_TXT = { proven: 'Proven stable', testing: 'Testing', unstable: 'Unstable', new: 'No sessions yet' };
function fmtPlayH(h) {
  if (h == null || !isFinite(h)) return '–';
  if (h <= 0) return '0 min';
  if (h < 1) return `${Math.max(1, Math.round(h * 60))} min`;
  return `${fmt(h, 1)} h`;
}

// Overclock lab tabs: Profiles (this file) and Curve history (curves.js). #/lab opens the tab you used last.
// Curve history reads an NVIDIA card's Afterburner profile file, so it's only offered where there is one (Settings, This PC).
function labTabs(on) {
  if (!feat('ab_curves')) return '';
  return `<div class="seg-tabs" id="labTabs" style="margin-top:10px">
    <button class="btn ghost ${on === 'profiles' ? 'on' : ''}" data-lt="profiles">Profiles</button>
    <button class="btn ghost ${on === 'curves' ? 'on' : ''}" data-lt="curves">Curve history</button></div>`;
}
function bindLabTabs() {
  const box = document.getElementById('labTabs'); if (!box) return;
  syncPill(box, box.querySelector('.on'), true);
  box.querySelectorAll('[data-lt]').forEach(b => b.onclick = () => {
    if (b.classList.contains('on')) return;
    try { localStorage.setItem('glLabTab', b.dataset.lt); } catch (e) { /* private mode */ }
    try { history.replaceState(null, '', '#/lab/' + b.dataset.lt); } catch (e) { /* ignore */ }
    route(true);
  });
}

// ---------------------------------------------------------------- the scoreboard: which profile, and how they compare
// A profile keeps one colour all over the lab. GameLogger's "profile N" is Afterburner's slot N. The colours (pages2.css
// --lp1..5) stay clear of green, amber and red, which already mean stable, warning and crashed here.
const LAB_PC = ['--lp1', '--lp2', '--lp3', '--lp4', '--lp5'];
function labColor(name, i = 0) {
  const n = (/^profile ([1-5])$/i.exec(name || '') || [])[1];
  if (n) return `var(${LAB_PC[n - 1]})`;
  return /^default$/i.test(name || '') ? 'var(--ink-3)' : `var(${LAB_PC[i % LAB_PC.length]})`;
}
const labByName = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: 'base' });
// the description, unless it only repeats the slot ("MSI Afterburner Profile 2") or is the Default placeholder
const labDesc = r => { const s = String((r && r.description) || '').trim(); return /^(msi )?(afterburner )?profile ?\d$/i.test(s) || /^whatever you're running now$/i.test(s) ? '' : s; };
const labPl = (k, one, many) => `${fmt(k)} ${k === 1 ? one : many}`;
function labHurt(r, short) {
  const p = [];
  if (r.crashes) p.push(labPl(r.crashes, 'crash', 'crashes'));
  if (r.driver_resets) p.push(short ? labPl(r.driver_resets, 'reset', 'resets') : labPl(r.driver_resets, 'driver reset', 'driver resets'));
  return p.join(short ? ', ' : ' and ') || 'no crashes';
}
const labSessionsHref = q => '#/sessions/' + encodeURIComponent('?' + new URLSearchParams(q));
const LAB_I = {
  fast: '<svg viewBox="0 0 24 24"><path d="M13 2L4.5 13.5H11L10 22l8.5-11.5H12z"/></svg>',
  eff: '<svg viewBox="0 0 24 24"><path d="M5 20c0-8.5 5.5-14 15-15-.8 9.4-6.4 15-15 15z"/><path d="M5 20l6.5-6.5"/></svg>',
  smooth: '<svg viewBox="0 0 24 24"><path d="M2 12c2.5 0 2.5-5 5-5s2.5 10 5 10 2.5-10 5-10 2.5 5 5 5"/></svg>',
  warn: '<svg viewBox="0 0 24 24"><path d="M12 3.5L22 20.5H2z"/><path d="M12 10v4.5M12 17.6v.1"/></svg>',
  star: '<svg viewBox="0 0 24 24"><path d="M12 3l2.6 5.6 6.1.7-4.5 4.2 1.2 6L12 16.6 6.6 19.5l1.2-6-4.5-4.2 6.1-.7z"/></svg>',
};
// the titles the lab hands out (stats.lab badges), each with the number that earned it. stats.lab awards them among the
// profiles that haven't crashed, so with only one of those it wins everything, even where it's worse than usual: a title
// shows only when two or more such profiles compete and the number really is better than usual.
const LAB_TITLE = {
  'Fastest stable': ['fast', r => `${signed(r.d_avg_fps, 1)} frame rate`, r => r.d_avg_fps > 0.5],
  'Fastest so far': ['fast', r => `${signed(r.d_avg_fps, 1)} frame rate`, r => r.d_avg_fps > 0.5],
  'Most efficient': ['eff', r => `${signed(r.d_fps_per_w, 1)} frames per watt`, r => r.d_fps_per_w > 0.5],
  'Smoothest': ['smooth', r => `${signed(r.d_score, 1, '')} smoothness points`, r => r.d_score > 0.5],
};
function labTitles(d) {
  const cands = d.profiles.filter(r => r.sessions && r.status !== 'unstable' && r.d_avg_fps != null);
  if (cands.length < 2) return [];
  return d.profiles.flatMap(r => (r.badges || []).filter(b => LAB_TITLE[b] && LAB_TITLE[b][2](r)).map(b => [b, r]));
}

// the answer first: the profile to run (stats.lab's verdict: the fastest proven one, else the fastest that hasn't crashed),
// how far it is from "proven", and what's wrong with the one Afterburner is on if that has crashed
function labHero(d) {
  const P = d.profiles.filter(r => r.sessions);
  if (!P.length) return '';
  const H = d.proven_hours || 10, by = Object.fromEntries(d.profiles.map(r => [r.profile, r]));
  const pick = (d.verdict && by[d.verdict.profile]) || null;
  const lead = pick || [...P].sort((a, b) => (b.crash_free_h || 0) - (a.crash_free_h || 0))[0];
  const col = labColor(lead.profile, d.profiles.indexOf(lead)), name = esc(lead.profile);
  const st = G.status || {}, act = by[st.active_profile || d.active || ''], rec = st.state === 'recording';
  const slot = feat('ab_curves') && (/^profile ([1-5])$/i.exec(lead.profile) || [])[1];
  let eyebrow, why;
  if (pick && pick.status === 'proven') {
    eyebrow = 'Your go-to profile';
    why = `Proven stable: ${fmtPlayH(pick.crash_free_h)} of gaming without a crash or driver reset${P.filter(r => r.status === 'proven').length > 1 ? ', and the fastest of your proven profiles' : ''}.`;
  } else if (pick) {
    eyebrow = 'Best bet so far';
    why = `No crashes or driver resets in ${fmtPlayH(pick.crash_free_h)} (${labPl(pick.sessions, 'session', 'sessions')} in ${labPl(pick.games, 'game', 'games')}). Another ${fmtPlayH(Math.max(0, H - (pick.crash_free_h || 0)))} like that and it counts as proven stable.`;
  } else {
    eyebrow = 'No safe pick yet';
    why = `Every profile you've played has crashed or reset the driver. ${name} has gone longest since its last one: ${fmtPlayH(lead.crash_free_h)}.`;
  }
  let now = '';
  if (act && act.profile === lead.profile) now = `<div class="lh-now on"><i class="dot${rec ? ' rec' : ''}"></i>${rec ? 'Recording on it now' : 'In use now'}</div>`;
  else if (act && act.sessions && act.status === 'unstable') now = `<div class="lh-now warn">${LAB_I.warn}<span>You're on <a href="#/lab/profiles/${encodeURIComponent(act.profile)}">${esc(act.profile)}</a> now, which has had ${labHurt(act)} in ${fmtPlayH(act.hours)}.</span></div>`;
  else if (act && act.profile !== 'Default') now = `<div class="lh-now"><span>You're on ${esc(act.profile)} now.</span></div>`;
  // the pick against your usual result in the same games, then any titles worth the name
  const vs = LAB_M.filter(m => lead[m.k] != null && isFinite(lead[m.k])).map(m => {
    const v = lead[m.k], tone = Math.abs(v) < m.same ? 'same' : (v > 0) === m.up ? 'good' : 'bad';
    return `<div class="lh-vs-r ${tone}"><span>${m.l}</span><b class="tnum">${tone === 'same' ? '≈ ' : ''}${signed(v, Math.abs(v) >= 10 ? 0 : 1, m.u)}</b></div>`;
  }).join('');
  const titles = labTitles(d).map(([b, r]) => {
    const [ic, val] = LAB_TITLE[b];
    return `<div class="lh-t" style="--tc:${labColor(r.profile, d.profiles.indexOf(r))}"><span class="ic">${LAB_I[ic]}</span><div><b>${esc(b)}</b><span>${esc(r.profile)} · ${esc(val(r))}</span></div></div>`;
  }).join('');
  const bad = P.filter(r => r.status === 'unstable' && r !== lead).sort((a, b) => labByName(a.profile, b.profile));
  const others = bad.length ? `<div class="lh-bad"><span class="lh-bad-l">Crashed</span>${bad.map(r => `<a class="lh-chip" href="#/lab/profiles/${encodeURIComponent(r.profile)}" style="--tc:${labColor(r.profile, d.profiles.indexOf(r))}"><i></i>${esc(r.profile)}<span>${labHurt(r, true)}</span></a>`).join('')}</div>` : '';
  const ring = ringGauge({ value: lead.crash_free_h || 0, max: H, size: 'md', color: pick ? col : 'var(--warning)', dec: 1, unit: 'h',
    sub: lead.status === 'proven' ? 'proven' : `of ${fmt(H)} h`, label: 'Crash-free', tip: TIPS.proven, roll: true });
  return `<div class="lab-hero${pick ? '' : ' none'}" id="labHero" data-prof="${name}" style="--pc:${col}">
    <svg class="lh-art" id="lhArt" viewBox="0 0 1000 120" preserveAspectRatio="none" aria-hidden="true"></svg>
    <div class="lh-ring">${ring}</div>
    <div class="lh-main">
      <div class="eyebrow">${eyebrow}</div>
      <h2 class="lh-title"><span class="lh-dot" aria-hidden="true"></span>${name}<span class="stamp ${esc(lead.status)}">${STATUS_TXT[lead.status] || ''}</span></h2>
      ${labDesc(lead) ? `<div class="lh-desc">${esc(labDesc(lead))}</div>` : ''}
      <p class="lh-why">${why}</p>
      ${now}
      <div class="lh-curve" id="lhCurve" hidden></div>
      <div class="lh-acts"><a class="btn" href="${labSessionsHref({ profile: lead.profile })}">Its sessions</a>${slot ? `<a class="btn ghost" href="#/lab/curves/${slot}">Curve history</a>` : ''}</div>
    </div>
    ${vs || titles || others ? `<div class="lh-side">
      ${vs ? `<div class="lh-vs-h">Against your usual in the same games${labEarly(lead) ? ' · early days' : ''} ${info('How this profile did against your typical result in each game it was played in, averaged over those games. ≈ means within normal session-to-session wobble.')}</div><div class="lh-vs">${vs}</div>` : ''}
      ${titles ? `<div class="lh-titles">${titles}</div>` : ''}${others}</div>` : ''}
  </div>`;
}
// the picked slot's curve as it is in Afterburner now, drawn faintly along the bottom of the hero (from /api/abhistory)
function labHeroCurve(h) {
  const hero = document.getElementById('labHero'), svg = document.getElementById('lhArt'), cap = document.getElementById('lhCurve');
  const m = hero && /^profile ([1-5])$/i.exec(hero.dataset.prof || '');
  if (!m || !svg || !h || !h.slots || hero.classList.contains('has-art')) return;
  const s = h.slots.find(x => x.slot === +m[1]), v = s && s.versions[s.versions.length - 1];
  const pts = ((v && v.points) || []).filter(p => p[0] >= 700 && p[0] <= 1150).map(p => [p[0], p[1] + p[2]]);
  if (pts.length < 4) return;
  const x0 = pts[0][0], x1 = pts[pts.length - 1][0], ys = pts.map(p => p[1]), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const X = mv => ((mv - x0) / Math.max(1, x1 - x0) * 1000).toFixed(1), Y = c => (114 - (c - y0) / Math.max(1, y1 - y0) * 90).toFixed(1);
  const line = pts.map((p, i) => `${i ? 'L' : 'M'}${X(p[0])} ${Y(p[1])}`).join(' ');
  svg.innerHTML = `<defs><linearGradient id="lhArtG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="currentColor" stop-opacity=".2"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></linearGradient></defs>
    <path d="${line} L1000 120 L0 120 Z" fill="url(#lhArtG)"/><path d="${line}" fill="none" stroke="currentColor" stroke-width="1.6" stroke-opacity=".6" vector-effect="non-scaling-stroke"/>`;
  hero.classList.add('has-art');
  const t = typeof chShape === 'function' ? chShape(v) : '';
  if (cap && t) { cap.innerHTML = `Afterburner's Profile ${m[1]} curve now: <b>${esc(t)}</b>`; cap.hidden = false; }
}

// every profile against your usual result in the same game, on the numbers that matter for an overclock
const LAB_M = [
  { k: 'd_avg_fps', l: 'Frame rate', u: '%', up: true, same: 1, min: 4, tip: 'Average frames per second against your usual in the same game. Under a frame cap this hardly moves.' },
  { k: 'd_p1_fps', l: '1% low', u: '%', up: true, same: 1.5, min: 6, tip: TIPS.p1 },
  { k: 'd_score', l: 'Smoothness', u: ' pts', up: true, same: 1.5, min: 6, tip: TIPS.score },
  { k: 'd_gpu_clock_load', l: 'GPU clock', u: '%', up: true, same: 0.4, min: 2, tip: 'The GPU clock while you play against your usual in the same game: how much faster (or slower) the card really runs on this profile.' },
  { k: 'd_gpu_power', l: 'GPU power', u: '%', up: false, same: 1, min: 4, tip: 'GPU power against your usual in the same game. Under a frame cap, fewer watts for the same frames is the win.' },
];
const labEarly = r => r.sessions < 5 || r.hours < 2;
function labBoard(d) {
  const R = d.profiles.filter(r => r.sessions && LAB_M.some(m => r[m.k] != null)).sort((a, b) => labByName(a.profile, b.profile));
  if (R.length < 2) return '';
  const M = LAB_M.filter(m => R.some(r => r[m.k] != null && isFinite(r[m.k])));
  const scale = {}, best = {};
  M.forEach(m => {
    scale[m.k] = Math.max(m.min, ...R.map(r => Math.abs(r[m.k] || 0)));
    const ranked = R.filter(r => !labEarly(r) && r[m.k] != null).sort((a, b) => m.up ? b[m.k] - a[m.k] : a[m.k] - b[m.k]);
    if (ranked.length >= 2 && Math.abs(ranked[0][m.k] - ranked[1][m.k]) >= m.same) best[m.k] = ranked[0].profile;
  });
  const cell = (r, m) => {
    const v = r[m.k];
    if (v == null || !isFinite(v)) return '<td class="lb-c"><span class="muted">–</span></td>';
    const w = Math.min(50, Math.abs(v) / scale[m.k] * 50), tone = Math.abs(v) < m.same ? 'same' : (v > 0) === m.up ? 'good' : 'bad';
    return `<td class="lb-c ${tone}"><span class="lb-bar" aria-hidden="true"><i class="${v >= 0 ? 'r' : 'l'}" style="--w:${w.toFixed(1)}%"></i></span>
      <span class="lb-v tnum">${signed(v, Math.abs(v) >= 10 ? 0 : 1, m.u)}</span>${best[m.k] === r.profile ? `<span class="lb-best" title="The best of your profiles here">${LAB_I.star}</span>` : ''}</td>`;
  };
  return `<div class="sec card lab-board"><div class="sec-h"><h2>How the profiles compare ${info('Each profile against your usual result in the same game, averaged over the games you played it in. The middle line is that usual result, so a demanding game doesn\'t count against whichever profile you happened to play it on.')}</h2><span class="muted">each against your usual result in the same game</span></div>
    <div class="tablewrap"><table class="lb"><thead><tr><th>Profile</th>${M.map(m => `<th class="lb-h">${m.l}${info(m.tip)}</th>`).join('')}</tr></thead><tbody>
    ${R.map(r => `<tr class="${labEarly(r) ? 'early' : ''}"><td class="lb-p"><a href="#/lab/profiles/${encodeURIComponent(r.profile)}"><span class="lb-dot" style="background:${labColor(r.profile, d.profiles.indexOf(r))}"></span><b>${esc(r.profile)}</b></a>
      <span class="lb-sub">${labPl(r.sessions, 'session', 'sessions')} · ${fmtPlayH(r.hours)}${labEarly(r) ? ' · early days' : ''}</span></td>${M.map(m => cell(r, m)).join('')}</tr>`).join('')}
    </tbody></table></div>
    <p class="small muted lb-note">Under a frame cap the frame rate hardly moves, so there the win is fewer watts for the same frames. Faded rows have fewer than 5 sessions or 2 hours behind them: a first look, not a verdict.</p></div>`;
}

// each game on each profile: one square per pair, coloured by how that profile did against your usual in that game
const LAB_GP = [
  { k: 'd', l: 'Frame rate', u: '%', up: true, same: 1, cap: 8 },
  { k: 'd_p1', l: '1% low', u: '%', up: true, same: 1.5, cap: 12 },
  { k: 'd_w', l: 'GPU power', u: '%', up: false, same: 1, cap: 8 },
  { k: 'd_score', l: 'Smoothness', u: ' pts', up: true, same: 1.5, cap: 10 },
];
let labGpK = 'd';
function labGpCard(d) {
  const X = d.matrix;
  if (!X || !X.profiles || X.profiles.length < 2 || !X.games || !X.games.length) return '';
  const avail = LAB_GP.filter(m => m.k === 'd' || X.cells.some(c => c[m.k] !== undefined));    // older GameLogger: frame rate only
  try { labGpK = localStorage.getItem('glLabGp') || 'd'; } catch (e) { labGpK = 'd'; }
  if (!avail.some(m => m.k === labGpK)) labGpK = 'd';
  return `<div class="sec card lab-gp"><div class="sec-h"><h2>Each game on each profile ${info('Each square is one profile in one game, against your usual result in that game. Games you\'ve only played on one profile have nothing to compare yet, so they show just the session count. Click a square to see those sessions.')}</h2>
      ${avail.length > 1 ? `<div class="seg" id="gpSeg" role="group" aria-label="What the squares compare">${avail.map(m => `<button type="button" data-k="${m.k}" aria-pressed="${m.k === labGpK}">${m.l}</button>`).join('')}</div>` : ''}</div>
    <div id="gpBox"></div>
    <div class="legend-line gp-legend"><span class="gp-scale" aria-hidden="true"><b>worse</b><i></i><b>better</b></span><span><i class="gp-last-k"></i>the profile you played it on last</span><span>click a square for all its sessions</span></div></div>`;
}
function labGpDraw(d) {
  const box = document.getElementById('gpBox'); if (!box) return;
  const X = d.matrix, m = LAB_GP.find(x => x.k === labGpK) || LAB_GP[0];
  const profs = [...X.profiles].sort(labByName), cell = {};
  X.cells.forEach(c => { cell[c.profile + '\u0001' + c.game] = c; });
  const last = {}, artOf = {};
  (d.by_game || []).forEach(g => { last[g.key] = g.current && g.current.profile; artOf[g.key] = g.art; });
  const ses = n => labPl(n, 'session', 'sessions');
  const rows = X.games.map(g => {
    const cs = profs.map(p => cell[p + '\u0001' + g.key] || { n: 0 });
    const solo = cs.filter(c => c.n > 0).length < 2;
    return `<tr class="${solo ? 'solo' : ''}"><td class="gp-g"><span class="game">${thumb(artOf[g.key], g.key, g.name)}<span>${esc(g.name)}</span></span></td>
      ${profs.map((p, i) => {
        const c = cs[i], v = c[m.k], lastMark = last[g.key] === p ? '<i class="gp-last" title="The profile you played this game on last"></i>' : '';
        if (!c.n) return `<td class="gp-c none">${lastMark}<span class="gp-n">–</span></td>`;
        const href = labSessionsHref({ game: g.key, profile: p });
        if (solo || v == null || !isFinite(v)) return `<td class="gp-c flat" data-href="${esc(href)}" title="${solo ? 'Only this profile has been played here, so there is nothing to compare it with yet' : 'Nothing to compare on this measure'}">${lastMark}<b class="tnum">${ses(c.n)}</b></td>`;
        const tone = Math.abs(v) < m.same ? 'same' : (v > 0) === m.up ? 'good' : 'bad';
        const tint = tone === 'same' ? 0 : Math.round(10 + Math.min(1, Math.abs(v) / m.cap) * 30);
        return `<td class="gp-c ${tone}" data-href="${esc(href)}" style="--t:${tint}%" title="${esc(p)} in ${esc(g.name)}: ${signed(v, 1, m.u)} against your usual there, over ${ses(c.n)} that count towards averages">${lastMark}<b class="tnum">${signed(v, Math.abs(v) >= 10 ? 0 : 1, m.u)}</b><span class="gp-n">${ses(c.n)}</span></td>`;
      }).join('')}</tr>`;
  });
  box.innerHTML = `<div class="tablewrap"><table class="gp-tbl"><thead><tr><th>Game</th>${profs.map(p => `<th class="gp-p"><span class="lb-dot" style="background:${labColor(p, d.profiles.findIndex(r => r.profile === p))}"></span>${esc(p)}</th>`).join('')}</tr></thead>
    <tbody>${rows.join('')}</tbody></table></div>`;
  box.querySelectorAll('td[data-href]').forEach(td => { td.tabIndex = 0; td.setAttribute('role', 'link'); td.onclick = () => go(td.dataset.href); td.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(td.dataset.href); } }; });
}
function labGpBind(d) {
  labGpDraw(d);
  const seg = document.getElementById('gpSeg'); if (!seg) return;
  syncPill(seg, seg.querySelector('[aria-pressed="true"]'), true);
  seg.querySelectorAll('button').forEach(b => b.onclick = () => {
    if (b.dataset.k === labGpK) return;
    labGpK = b.dataset.k; try { localStorage.setItem('glLabGp', labGpK); } catch (e) { /* private mode */ }
    seg.querySelectorAll('button').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
    syncPill(seg, b); labGpDraw(d);
  });
}

PAGES.lab = async function (arg) {
  // #/lab/profiles/<name> (a session's profile chip) opens the profiles tab with that card picked out
  const [a0, ...aRest] = String(arg || '').split('/');
  const focusProf = a0 === 'profiles' && aRest.length ? aRest.join('/') : null;
  let tab = a0 === 'curves' || a0 === 'profiles' ? a0 : null;
  if (tab) { try { localStorage.setItem('glLabTab', tab); } catch (e) { /* private mode */ } }
  else { try { tab = localStorage.getItem('glLabTab'); } catch (e) { /* private mode */ } }
  if (tab === 'curves' && !feat('ab_curves')) tab = 'profiles';
  if (tab === 'curves' && typeof PAGES.labCurves === 'function') return PAGES.labCurves(a0 === 'curves' ? aRest[0] : null);
  const d = await api('/api/lab');
  if (G.page !== 'lab') return;
  const P = d.profiles, H = d.proven_hours;
  const hasAny = P.some(r => r.sessions), LT = labTitles(d);
  const loadText = (r) => {
    const parts = [];
    if (r.gpu_clock_load != null) parts.push(`${fmt(r.gpu_clock_load)} MHz`);
    if (r.gpu_voltage_load != null) parts.push(`${fmt(r.gpu_voltage_load, 3)} V`);
    return parts.join(' at ');
  };
  const tempText = (r) => {
    if (r.gpu_temp_max == null && r.gpu_temp_peak == null) return '';
    if (r.gpu_temp_max == null) return `${fmt(r.gpu_temp_peak, 0)} °C peak`;
    const showPeak = r.gpu_temp_peak != null && Math.round(r.gpu_temp_peak) !== Math.round(r.gpu_temp_max);
    return `${fmt(r.gpu_temp_max, 0)} °C${showPeak ? ` <span class="muted">(peak ${fmt(r.gpu_temp_peak, 0)} °C)</span>` : ''}`;
  };
  const connText = (r) => {
    const parts = [];
    if (r.conn_temp_peak != null) {
      const c = r.conn_temp_peak > 67 ? 'var(--critical)' : r.conn_temp_peak >= 63 ? 'var(--warning)' : '';
      parts.push(`<span${c ? ` style="color:${c}"` : ''}>${fmt(r.conn_temp_peak, 0)} °C peak</span>`);
    }
    if (r.pin_peak != null) {
      const c = r.pin_peak > 9.8 ? 'var(--critical)' : r.pin_peak >= 9.5 ? 'var(--warning)' : '';
      parts.push(`<span${c ? ` style="color:${c}"` : ''}>${fmt(r.pin_peak, 1)} A max pin</span>`);
    }
    return parts.join(' <span class="muted">·</span> ');
  };

  const limitText = (r) => {
    const parts = [];
    if (r.lim_power != null && r.lim_power >= 1) parts.push(`${fmt(r.lim_power, 0)}% power`);
    if (r.lim_volt != null && r.lim_volt >= 1) parts.push(`${fmt(r.lim_volt, 0)}% voltage`);
    return parts.join(' <span class="muted">·</span> ');
  };
  // GameLogger's "profile N" is Afterburner's slot N, so its card can open that slot's saved versions
  const slotLink = (p) => {
    const n = feat('ab_curves') && (/^profile ([1-5])$/i.exec(p) || [])[1];
    return n ? `<a class="btn ghost" href="#/lab/curves/${n}" title="Every saved version of Afterburner's Profile ${n} slot, on one chart">Curve history</a>` : '';
  };

  const manualProf = featState('ab_tagging') !== 'ready';
  $app.innerHTML = `
    <div class="topline"><div><h1>Overclock lab ${info('Tracks every GPU overclock or undervolt profile you test: real gaming clocks, power savings, crash-free hours, and exact voltage/frequency curves.')}</h1><p class="sub">Stability, real load numbers, and which profile you use for each game.</p>${labTabs('profiles')}</div>
      <button class="btn primary" id="newP">New profile</button></div>
    ${!hasAny ? `<div class="card"><p class="ink2">Play a few sessions on each profile to track stability and real load numbers.</p></div>` : labHero(d)}
    <div class="sec garage">${P.map(r => {
      const load = loadText(r), temp = tempText(r), conn = feat('pins') ? connText(r) : '', lim = limitText(r);
      // the profile you're on now: Afterburner's as last seen, which is also what the game being recorded is tagged with
      const stt = G.status || {}, inUse = stt.active_profile === r.profile, recOn = inUse && stt.state === 'recording';
      const now = recOn ? '<span class="pc-now rec" title="The game being recorded is running on this profile"><i class="dot"></i>Recording</span>'
        : inUse ? '<span class="pc-now" title="The profile Afterburner was last seen on">In use</span>' : '';
      return `
      <div class="pcard st-${esc(r.status || 'new')}${recOn || inUse ? ' is-used' : ''}${manualProf && r.profile === d.active ? ' active' : ''}" data-prof="${esc(r.profile)}" style="--pc:${labColor(r.profile, P.indexOf(r))}">
        <div class="top"><div><div class="nm"><span class="lb-dot pc-dot" aria-hidden="true"></span>${esc(r.profile)}${now}</div>${r.description ? `<div class="small ink2" style="margin-top:2px">${esc(r.description)}</div>` : ''}
          ${LT.some(([, x]) => x === r) ? `<div class="pc-badges">${LT.filter(([, x]) => x === r).map(([b]) => `<span class="pc-badge">${LAB_I[LAB_TITLE[b][0]]}${esc(b)}</span>`).join('')}</div>` : ''}</div>
          <span class="stamp ${r.status}">${STATUS_TXT[r.status] || ''}</span></div>
        ${r.sessions ? `<div class="spec">
          ${load ? `<div>Under load ${info('Typical GPU clock speed (MHz) and voltage (V) while actively gaming on this profile.')}</div><div>${load}</div>` : ''}
          ${lim ? `<div>Limit hit ${info(TIPS.limiters)}</div><div>${lim}</div>` : ''}
          ${temp ? `<div>GPU temp ${info(TIPS.gputemp)}</div><div>${temp}</div>` : ''}
          ${conn ? `<div>12V connector ${info(TIPS.conn12v)}</div><div>${conn}</div>` : ''}
          <div>Played</div><div>${fmt(r.hours, 1)} h, ${r.sessions} session${r.sessions === 1 ? '' : 's'}, ${r.games} game${r.games === 1 ? '' : 's'}${r.last_ts ? ` <span class="muted">· ${fmtAgo(r.last_ts)}</span>` : ''}</div></div>
        <div><div style="display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:5px"><span class="ink2">Crash-free time ${info(TIPS.proven + ' If a game crashed because of a game bug or mod rather than your overclock, click Reset to exclude it.')}</span><span class="tnum">${fmt(r.crash_free_h, 1)} of ${fmt(H, 0)} h</span></div>
          <div class="meter"><i style="width:${Math.min(100, r.crash_free_h / H * 100)}%;background:${r.status === 'unstable' ? 'var(--critical)' : 'var(--good)'}"></i></div>
          <div class="chips" style="margin-top:8px">${r.crashes ? badge('critical', `${r.crashes} crash${r.crashes > 1 ? 'es' : ''}`) : '<span class="small muted">No crashes</span>'}
            ${r.driver_resets ? badge('critical', `${r.driver_resets} driver reset${r.driver_resets > 1 ? 's' : ''}`) : ''}${r.whea ? badge('serious', `${r.whea} WHEA`) : ''}
            ${r.crash_sessions && r.crash_sessions.length ? `<button class="btn" style="padding:3px 9px;font-size:12px" data-reset-crashes="${esc(r.profile)}">Reset (not OC crash)</button>` : ''}
            ${r.ignored_crashes && r.ignored_crashes.length ? `<button class="btn ghost" style="padding:3px 9px;font-size:12px" data-restore-crashes="${esc(r.profile)}">${r.ignored_crashes.length} ignored · Undo</button>` : ''}</div></div>` :
          `<p class="small ink2">${manualProf ? 'Pick it as the active profile and play: numbers appear after the first session.' : 'Numbers appear after your first session on this profile.'}</p>`}
        <div class="toolbar">${manualProf ? (r.profile !== d.active ? `<button class="btn" data-activate="${esc(r.profile)}">Use for next game</button>` : '<span class="chip">Active for the next game</span>') : ''}
          <button class="btn ghost" data-edit="${esc(r.profile)}">Edit</button>${slotLink(r.profile)}${!r.sessions && r.profile !== 'Default' ? `<button class="btn ghost danger" data-del="${esc(r.profile)}">Delete</button>` : ''}</div>
      </div>`;
    }).join('')}</div>
    ${labBoard(d)}
    ${labGpCard(d)}
    <div class="sec card"><div class="sec-h"><h2>Profiles by game ${info('Shows which overclock profile you used most recently in each game, and how long it has run without a graphics driver crash.')}</h2><span class="muted">last profile used and time played without a driver crash</span></div><div id="labGames"></div></div>
    <div class="sec card"><div class="sec-h"><h2>Recent crashes &amp; driver resets ${info(TIPS.crashvf)}</h2><span class="muted">what the GPU was running when it went down — click a row for the full session</span></div><div id="labCrashes"></div></div>
    <div class="sec card"><div class="sec-h"><h2>Power to hold your frame cap ${info(TIPS.powercap)}</h2><span class="muted">same fps for fewer watts wins</span></div><div id="labEff"><p class="muted">Loading...</p></div></div>
    <div class="sec card"><div class="sec-h"><h2>Voltage and clock by profile ${info(TIPS.vfcurve)}</h2><span class="muted">GPU samples while busy: the curve each profile really ran. Pick up to three.</span></div>
      <div class="chips" id="vfPick" style="margin-bottom:12px"></div><div id="vfLab"></div><div id="vfCrash"></div>
      <div class="small ink2" style="margin:18px 0 6px">Time at each voltage point ${info(TIPS.vfres)}</div><div id="vfRes"></div>
      <div id="vfCompare"></div></div>`;
  bindLabTabs();
  if (d.matrix) labGpBind(d);

  api('/api/efficiency').then(e => { const el = document.getElementById('labEff'); if (el) el.innerHTML = effCards(e.groups, { skipped: e.skipped, limit: Math.max(0, ...P.map(r => (r.fingerprint || {}).power_limit || 0)) || undefined }); }).catch(() => {});
  // profiles by game table
  const BG = d.by_game || [];
  const lg = document.getElementById('labGames');
  if (BG.length) {
    const drLabel = (cur) => {
      const dr = cur.driver_resets || cur.driver_reset_sessions;
      const parts = [];
      if (dr) parts.push(badge('critical', `${dr} driver reset${dr > 1 ? 's' : ''}`));
      if (cur.other_crashes) parts.push(dr
        ? `<span class="small muted">+ ${cur.other_crashes} game crash${cur.other_crashes > 1 ? 'es' : ''}</span>`
        : badge('warning', `${cur.other_crashes} game crash${cur.other_crashes > 1 ? 'es' : ''}`));
      return parts.length ? `<span class="chips">${parts.join('')}</span>` : '<span class="small muted">None</span>';
    };
    const otherLabel = (others) => {
      if (!others.length) return '<span class="muted">–</span>';
      return `<div class="chips">${others.map(o => {
        const dr = o.driver_resets || o.driver_reset_sessions;
        return `<span class="chip">${esc(o.profile)} <span class="muted">· ${fmtPlayH(o.clean_driver_h)} clean${dr ? ` (${dr} reset${dr > 1 ? 's' : ''})` : ''}</span></span>`;
      }).join('')}</div>`;
    };
    lg.innerHTML = `<div class="tablewrap"><table><thead><tr>
      <th>Game</th><th>Profile${info(TIPS.profile)}</th><th class="n">Without driver crash${info(TIPS.driverreset)}</th><th class="n">Played</th><th>Driver crashes${info(TIPS.driverreset)}</th><th>Other profiles</th>
    </tr></thead><tbody>${BG.map(g => {
      const cur = g.current;
      const hadDr = !!(cur.driver_resets || cur.driver_reset_sessions);
      const cleanCls = hadDr && cur.clean_driver_h <= 0 ? 'worse' : (!hadDr && cur.clean_driver_h > 0 ? 'better' : '');
      return `<tr class="click" data-href="#/game/${encodeURIComponent(g.key)}">
        <td><span class="game" style="max-width:240px">${thumb(g.art, g.key, g.name)}<span>${esc(g.name)}</span></span>${g.last_ts ? `<div class="small muted" style="padding-left:43px">${fmtAgo(g.last_ts)}</div>` : ''}</td>
        <td><span class="chip">${esc(cur.profile)}</span></td>
        <td class="n ${cleanCls}">${fmtPlayH(cur.clean_driver_h)}</td>
        <td class="n">${fmtPlayH(cur.hours)} <span class="muted">(${cur.sessions})</span></td>
        <td>${drLabel(cur)}</td>
        <td>${otherLabel(g.others)}</td>
      </tr>`;
    }).join('')}</tbody></table></div>`;
    bindRows(lg);
  } else lg.innerHTML = d.by_game === undefined
    ? '<p class="muted">Restart GameLogger to load per-game profile history.</p>'
    : '<p class="muted">Appears once profiles have sessions.</p>';

  // recent crashes & driver resets log
  const CRASH_KIND = { game_crash: 'Game crashed', game_hang: 'Game froze', gpu_driver_reset: 'Driver reset', system_crash: 'PC crashed', crash_reporter: 'Crash reporter' };
  const lc = document.getElementById('labCrashes');
  const fmtInto = (s) => s == null ? '–' : s < 60 ? `${Math.max(1, Math.round(s))} s` : fmtDur(s);
  const crashState = (c) => {
    if (c.v == null && c.clk == null) return '<span class="muted">No GPU sample</span>';
    const parts = [];
    if (c.v != null) parts.push(`${fmt(c.v, 3)} V`);
    if (c.clk != null) parts.push(`${fmt(c.clk)} MHz`);
    if (c.w != null) parts.push(`${fmt(c.w)} W`);
    const tipParts = [];
    if (c.peak_v != null && c.peak_clk != null) tipParts.push(`Peak near crash: ${fmt(c.peak_v, 3)} V, ${fmt(c.peak_clk)} MHz`);
    if (c.load != null) tipParts.push(`GPU load: ${fmt(c.load)}%`);
    return `<span class="tnum"${tipParts.length ? ` title="${esc(tipParts.join(' · '))}"` : ''}>${parts.join(' · ')}</span>`;
  };
  const crashRow = (c, ignored) => {
    const isDr = c.crash_type === 'gpu_driver_reset' || c.driver_resets > 0;
    const typeLbl = isDr && c.driver_resets > 1 ? `Driver reset ×${c.driver_resets}` : (CRASH_KIND[c.crash_type] || 'Crash');
    return `<tr class="click${ignored ? ' excluded' : ''}" data-href="#/session/${encodeURIComponent(c.id)}">
      <td class="nw">${fmtWhen(c.ts)}</td>
      <td><span class="game" style="max-width:220px">${thumb(c.art, c.game_key, c.game)}<span>${esc(c.game)}</span></span></td>
      <td><span class="chip">${esc(c.profile)}</span></td>
      <td>${badge(isDr ? 'critical' : 'warning', typeLbl)}</td>
      <td class="n">${fmtInto(c.into_s)}</td>
      <td>${crashState(c)}</td>
      <td class="n">${ignored
        ? `<button class="btn ghost" style="padding:3px 9px;font-size:12px" data-restore-one="${esc(c.id)}">Restore</button>`
        : `<button class="btn ghost" style="padding:3px 9px;font-size:12px" data-ignore-one="${esc(c.id)}" title="Don't count this as an overclock crash">Not OC</button>`}</td>
    </tr>`;
  };
  const crashTable = (list, ignored) => `<div class="tablewrap"><table><thead><tr>
    <th>When</th><th>Game</th><th>Profile</th><th>Type</th><th class="n">Into session</th><th>GPU at crash${info(TIPS.crashvf)}</th><th></th>
  </tr></thead><tbody>${list.map(c => crashRow(c, ignored)).join('')}</tbody></table></div>`;
  if (d.crash_log === undefined) {
    lc.innerHTML = '<p class="muted">Restart GameLogger to load the crash log.</p>';
  } else {
    const activeCr = d.crash_log.filter(c => !c.ignored);
    const ignoredCr = d.crash_log.filter(c => c.ignored);
    lc.innerHTML = (activeCr.length ? crashTable(activeCr, false) : '<p class="muted">No crashes or driver resets counted right now.</p>')
      + (ignoredCr.length ? `<details class="eff-more"><summary>Show ${ignoredCr.length} ignored crash${ignoredCr.length > 1 ? 'es' : ''}</summary>${crashTable(ignoredCr, true)}</details>` : '');
    bindRows(lc);
    lc.querySelectorAll('[data-ignore-one]').forEach(b => b.onclick = async () => {
      try { await post('/api/profile/crashes', { ids: [b.dataset.ignoreOne], ignored: true }); toast('Crash ignored (not counted as OC crash)'); route(true); }
      catch (e) { toast(e.message); }
    });
    lc.querySelectorAll('[data-restore-one]').forEach(b => b.onclick = async () => {
      try { await post('/api/profile/crashes', { ids: [b.dataset.restoreOne], ignored: false }); toast('Crash restored'); route(true); }
      catch (e) { toast(e.message); }
    });
  }

  // V/F
  const withData = P.filter(r => r.sessions);
  let picked = withData.slice(0, 3).map(r => r.profile);
  const pick = document.getElementById('vfPick');
  let vfSeq = 0;
  const drawVF = async () => {
    const seq = ++vfSeq;
    pick.innerHTML = withData.map(r => `<label class="chip" style="cursor:pointer"><input type="checkbox" value="${esc(r.profile)}" ${picked.includes(r.profile) ? 'checked' : ''} style="margin:0 4px 0 0">${esc(r.profile)}</label>`).join('');
    pick.querySelectorAll('input').forEach(i => i.onchange = () => {
      picked = i.checked ? [...picked, i.value].slice(-3) : picked.filter(x => x !== i.value); drawVF();
    });
    if (!picked.length) { document.getElementById('vfLab').innerHTML = '<p class="muted">Pick a profile.</p>'; document.getElementById('vfRes').innerHTML = ''; document.getElementById('vfCompare').innerHTML = ''; return; }
    const colors0 = ['--s1', '--s2', '--s3'];
    const res = picked.map((p, i) => ({ p, color: colors0[i], pts: (P.find(r => r.profile === p) || {}).vf_residency || [] })).filter(r => r.pts.length);
    if (res.length) {
      const volts = [...new Set(res.flatMap(r => r.pts.map(x => x.v)))].sort((a, b) => a - b);
      const val = (r, v) => { const x = r.pts.find(q => q.v === v); return x ? x.pct : null; };
      Charts.bars(document.getElementById('vfRes'), { labels: volts.map(v => fmt(v, 3)), labelStep: 'auto', height: 170, yCap: 100, unit: '%', fmt: v => fmt(v, v < 10 ? 1 : 0),
        series: res.map(r => ({ name: r.p, color: r.color, values: volts.map(v => val(r, v)) })), tipLabel: i => `${fmt(volts[i], 3)} V` });
    } else document.getElementById('vfRes').innerHTML = '<p class="muted">Needs sessions recorded with this version: older ones don\'t have it.</p>';
    const v = await api('/api/lab/vf?profiles=' + picked.map(encodeURIComponent).join('|'));
    if (seq !== vfSeq || !pick.isConnected) return;
    const vfLabEl = document.getElementById('vfLab');
    if (!vfLabEl) return;
    const colors = ['--s1', '--s2', '--s3'];
    const series = picked.map((p, i) => ({ name: p, color: colors[i], points: v.profiles[p] || [] })).filter(s => s.points.length);
    const KIND = { game_crash: 'Game crashed', gpu_driver_reset: 'Driver reset', system_crash: 'PC crashed', crash_reporter: 'Crash reporter' };
    const cr = v.crashes || [];
    if (cr.length) series.push({ name: 'Crashes', color: '--critical', marker: true,
      points: cr.map(c => [c.v, c.clk, `${KIND[c.kind] || 'Crash'}: ${c.game}, ${fmtDay(c.ts)} (${c.profile}), ${fmt(c.w)} W`]) });
    if (series.length) Charts.scatter(vfLabEl, { series, height: 320, alpha: .3, fmtX: x => fmt(x, 3), fmtY: y => fmt(y), unitX: 'V', unitY: 'MHz', xTitle: 'GPU core voltage (V)' });
    else vfLabEl.innerHTML = '<p class="muted">No voltage samples for these profiles.</p>';
    // where the crashes happened: the voltage points that keep coming up are the ones to back off
    const ce = document.getElementById('vfCrash');
    if (cr.length) {
      const by = {};
      cr.forEach(c => { const k = (Math.round(c.v / 0.01) * 0.01).toFixed(2); (by[k] = by[k] || []).push(c); });
      const rows = Object.entries(by).sort((a, b) => b[1].length - a[1].length || b[0] - a[0]);
      ce.innerHTML = `<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin:16px 0 6px;flex-wrap:wrap">
        <div class="small ink2">Crashes during play by voltage ${info(TIPS.crashvf)}</div>
        ${cr.length > 1 ? `<button class="btn ghost danger" style="padding:3px 9px;font-size:12px" id="vfDelAll">Delete all (${cr.length})</button>` : ''}</div>
        <div class="tablewrap"><table><thead><tr><th>Around</th><th class="n">Crashes</th><th class="n">Clock</th><th>Profiles</th><th>Last</th><th></th></tr></thead><tbody>
        ${rows.map(([vv, l]) => `<tr><td class="tnum">${vv} V</td><td class="n">${l.length}</td><td class="n">${fmt(l.reduce((a, c) => a + c.clk, 0) / l.length)} MHz</td><td>${esc([...new Set(l.map(c => c.profile))].join(', '))}</td>
          <td><a href="#/session/${encodeURIComponent(l[l.length - 1].id)}">${esc(l[l.length - 1].game)}, ${fmtDay(l[l.length - 1].ts)}</a></td>
          <td class="n"><button class="btn ghost danger" style="padding:3px 9px;font-size:12px" data-vf-del="${esc(vv)}">Delete</button></td></tr>`).join('')}</tbody></table></div>`;
      const delIds = async (ids, msg) => {
        try { await post('/api/profile/crashes', { ids, ignored: true }); toast(msg); route(true); }
        catch (e) { toast(e.message); }
      };
      const delAll = ce.querySelector('#vfDelAll');
      if (delAll) delAll.onclick = async () => {
        const ids = [...new Set(cr.map(c => c.id))];
        if (!await confirmBox('Delete all shown crashes?', `Remove ${ids.length} crash${ids.length > 1 ? 'es' : ''} from the chart and stop counting them against crash-free time and profile crash totals? You can still undo this later.`, 'Delete all', true)) return;
        delIds(ids, `${ids.length} crashes removed`);
      };
      ce.querySelectorAll('[data-vf-del]').forEach(b => b.onclick = async () => {
        const vv = b.dataset.vfDel;
        const list = by[vv] || [];
        if (!list.length) return;
        if (list.length === 1) {
          const c = list[0];
          if (!await confirmBox('Delete this crash?', `Remove the crash in ${c.game} (${fmtDay(c.ts)}, ${c.profile} at ${fmt(c.v, 3)} V / ${fmt(c.clk)} MHz) from the chart and stop counting it against crash-free time?`, 'Delete', true)) return;
          delIds([c.id], 'Crash removed');
          return;
        }
        modal(`<h2>Delete crashes around ${esc(vv)} V</h2>
          <p class="small ink2" style="margin:0">Pick which crashes to remove from the chart and profile crash totals:</p>
          <div id="vfDelList" style="display:grid;gap:8px;max-height:260px;overflow:auto">
            ${list.slice().reverse().map(c => `<label class="chips small" style="cursor:pointer"><input type="checkbox" value="${esc(c.id)}" checked><span><b>${esc(c.game)}</b> · ${fmtDay(c.ts)} · ${esc(c.profile)} <span class="muted">(${fmt(c.v, 3)} V, ${fmt(c.clk)} MHz${c.w != null ? `, ${fmt(c.w)} W` : ''})</span></span></label>`).join('')}
          </div>
          <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn danger" data-ok>Delete selected</button></div>`, (box, close) => {
          box.querySelector('[data-x]').onclick = close;
          box.querySelector('[data-ok]').onclick = async () => {
            const ids = [...new Set([...box.querySelectorAll('#vfDelList input:checked')].map(i => i.value))];
            if (!ids.length) return toast('Pick at least one crash');
            close();
            delIds(ids, `${ids.length} crash${ids.length > 1 ? 'es' : ''} removed`);
          };
        });
      });
    } else ce.innerHTML = v.all_crashes ? '<p class="small muted" style="margin-top:12px">No crashes during play on these profiles.</p>' : '<p class="small muted" style="margin-top:12px">No crashes during play on record. When one happens, the voltage and clock the GPU was at is marked here.</p>';
    // exact clock comparison at the same 5 mV steps (100% setting-independent hardware curve)
    const cmp = document.getElementById('vfCompare');
    if (res.length) {
      const maps = res.map(r => { const m = {}; r.pts.forEach(pt => { m[pt.v.toFixed(3)] = pt; }); return m; });
      const crByV = {};
      cr.forEach(c => { const k = (Math.round(c.v / 0.005) * 0.005).toFixed(3); (crByV[k] = crByV[k] || []).push(c); });
      const vSet = new Set();
      res.forEach(r => r.pts.forEach(pt => { if (pt.pct >= 1.5) vSet.add(pt.v.toFixed(3)); }));
      Object.keys(crByV).forEach(k => { if (maps.some(m => m[k])) vSet.add(k); });
      const vKeys = [...vSet].sort((a, b) => Number(a) - Number(b));
      let openCmp = false;
      try { openCmp = localStorage.getItem('gl.vfCompare') === '1'; } catch (e) { }
      if (vKeys.length) {
        cmp.innerHTML = `<details class="eff-more"${openCmp ? ' open' : ''} ontoggle="try{localStorage.setItem('gl.vfCompare',this.open?'1':'0')}catch(e){}">
          <summary>Compare exact clocks at each voltage (${vKeys.length} voltage points) ${info('Compares the exact MHz each profile ran at the exact same voltage — the purest way to see how much speed your overclock or undervolt adds regardless of game or settings.')}</summary>
          <div class="tablewrap"><table><thead><tr><th>Voltage</th>${res.map(r => `<th class="n">${esc(r.p)}</th>`).join('')}${cr.length ? '<th>Crashes</th>' : ''}</tr></thead><tbody>
          ${vKeys.map(vk => {
            const base = maps[0][vk] && maps[0][vk].clk;
            const hit = crByV[vk] || [];
            return `<tr><td class="tnum">${vk} V</td>${res.map((r, idx) => {
              const pt = maps[idx][vk];
              if (!pt || pt.clk == null) return '<td class="n muted">–</td>';
              let diff = '';
              if (idx > 0 && base != null) {
                const df = Math.round(pt.clk - base);
                if (df !== 0) diff = ` <span class="delta ${df > 0 ? 'better' : 'worse'}">(${df > 0 ? '+' : '−'}${Math.abs(df)})</span>`;
              }
              return `<td class="n">${fmt(pt.clk)} MHz${diff} <span class="small muted">${fmt(pt.pct, pt.pct < 10 ? 1 : 0)}%</span></td>`;
            }).join('')}${cr.length ? `<td>${hit.length ? badge('critical', `${hit.length} (${[...new Set(hit.map(x => x.profile))].join(', ')})`) : '<span class="muted">–</span>'}</td>` : ''}</tr>`;
          }).join('')}</tbody></table></div></details>`;
      } else cmp.innerHTML = '';
    } else cmp.innerHTML = '';
  };
  if (withData.length) drawVF(); else document.getElementById('vfLab').innerHTML = '<p class="muted">Appears once profiles have sessions.</p>';

  $app.querySelectorAll('[data-activate]').forEach(b => b.onclick = async () => { await post('/api/active_profile', { name: b.dataset.activate }); toast(`“${b.dataset.activate}” will be used for your next game`); loadProfiles(); route(true); });
  $app.querySelectorAll('[data-del]').forEach(b => b.onclick = async () => {
    if (!await confirmBox(`Delete “${b.dataset.del}”?`, 'It has no sessions, so nothing else changes.', 'Delete', true)) return;
    await post('/api/profile/delete', { name: b.dataset.del }); loadProfiles(); route(true);
  });
  $app.querySelectorAll('[data-edit]').forEach(b => b.onclick = () => {
    const r = P.find(x => x.profile === b.dataset.edit);
    modal(`<h2>Edit profile</h2><label class="small ink2" style="display:grid;gap:4px">Name<input type="text" id="pn" value="${esc(r.profile)}" maxlength="60"></label>
      <label class="small ink2" style="display:grid;gap:4px">Details<textarea id="pd" maxlength="300" placeholder="Offsets, curve points, power limit, undervolt, RAM timings">${esc(r.description || '')}</textarea></label>
      <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn primary" data-ok>Save</button></div>`, (box, close) => {
      box.querySelector('[data-x]').onclick = close;
      box.querySelector('[data-ok]').onclick = async () => {
        try { await post('/api/profile/rename', { old: r.profile, new: box.querySelector('#pn').value, description: box.querySelector('#pd').value }); close(); loadProfiles(); route(true); }
        catch (e) { toast(e.message); }
      };
    });
  });
  $app.querySelectorAll('[data-reset-crashes]').forEach(b => b.onclick = async () => {
    const r = P.find(x => x.profile === b.dataset.resetCrashes);
    const list = (r && r.crash_sessions) || [];
    if (!list.length) return;
    if (list.length === 1) {
      const c = list[0];
      if (!await confirmBox('Reset crash-free time?', `Don't count the crash in ${c.game} (${fmtDay(c.ts)}) as an overclock crash? Crash-free time for “${r.profile}” will go back to ${fmt(r.hours, 1)} h.`, 'Reset')) return;
      try {
        await post('/api/profile/crashes', { ids: [c.id], ignored: true });
        toast('Crash-free time reset');
        route(true);
      } catch (e) { toast(e.message); }
      return;
    }
    modal(`<h2>Reset crash-free time</h2>
      <p class="small ink2" style="margin:0">Pick which crashes on “${esc(r.profile)}” were not caused by the overclock:</p>
      <div id="rcList" style="display:grid;gap:8px;max-height:260px;overflow:auto">
        ${list.map(c => `<label class="chips small" style="cursor:pointer"><input type="checkbox" value="${esc(c.id)}" checked><span><b>${esc(c.game)}</b> · ${fmtDay(c.ts)} <span class="muted">(${esc(CRASH_KIND[c.crash_type] || 'Crash')})</span></span></label>`).join('')}
      </div>
      <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn primary" data-ok>Reset selected</button></div>`, (box, close) => {
      box.querySelector('[data-x]').onclick = close;
      box.querySelector('[data-ok]').onclick = async () => {
        const ids = [...box.querySelectorAll('#rcList input:checked')].map(i => i.value);
        if (!ids.length) return toast('Pick at least one crash');
        try {
          await post('/api/profile/crashes', { ids, ignored: true });
          close();
          toast('Crash-free time reset');
          route(true);
        } catch (e) { toast(e.message); }
      };
    });
  });
  $app.querySelectorAll('[data-restore-crashes]').forEach(b => b.onclick = async () => {
    const r = P.find(x => x.profile === b.dataset.restoreCrashes);
    const list = (r && r.ignored_crashes) || [];
    if (!list.length) return;
    if (!await confirmBox('Count ignored crashes again?', `Restore ${list.length} ignored crash${list.length > 1 ? 'es' : ''} on “${r.profile}” so they count towards crash-free time again?`, 'Restore')) return;
    try {
      await post('/api/profile/crashes', { ids: list.map(c => c.id), ignored: false });
      toast('Ignored crashes restored');
      route(true);
    } catch (e) { toast(e.message); }
  });
  document.getElementById('newP').onclick = newProfileDialog;
  // a "profile N" card covers every version of Afterburner's slot N; add how it has done since the slot's last edit,
  // so a re-tuned curve isn't judged on the old one's crashes. Filled in when Curve history and the sessions arrive.
  if (feat('ab_curves') && typeof chPlayed === 'function' && P.some(r => r.sessions && /^profile [1-5]$/i.test(r.profile))) {
    Promise.all([api('/api/abhistory'), api('/api/sessions?limit=5000')]).then(([h, sl]) => {
      if (G.page !== 'lab' || !$app.querySelector('.pcard')) return;
      labHeroCurve(h);
      const play = chPlayed(sl.sessions || [], d, h.slots);
      h.slots.forEach(s => {
        const v = s.versions[s.versions.length - 1];
        const card = v && [...$app.querySelectorAll('.pcard[data-prof]')].find(c => c.dataset.prof.toLowerCase() === `profile ${s.slot}`);
        const spec = card && card.querySelector('.spec');
        if (!spec || spec.querySelector('.pc-since')) return;
        const p = play[v.id], hurt = p && (p.crashes || p.resets);
        const what = !p ? 'not played since' : `${fmtPlayH(p.h)} played, ${hurt ? [p.crashes ? `${p.crashes} crash${p.crashes > 1 ? 'es' : ''}` : '', p.resets ? `${p.resets} driver reset${p.resets > 1 ? 's' : ''}` : ''].filter(Boolean).join(', ') : 'no crashes'}`;
        spec.insertAdjacentHTML('beforeend', `<div class="pc-since ${hurt ? 'bad' : p ? 'ok' : ''}"><span class="pc-since-k">Since last edit ${info(`Afterburner's Profile ${s.slot} slot was last changed then. This is what you've played on it since; the other numbers cover every version, and Curve history has each one.`)}</span>
          <span class="pc-since-v"><b>${fmtDay(v.ts)}</b> · ${what}</span></div>`);
      });
    }).catch(() => { /* the line just stays off */ });
  }
  if (focusProf) setTimeout(() => {           // after the router's scroll to the top
    if (G.page !== 'lab' || !location.hash.startsWith('#/lab/profiles/')) return;
    // used once: a refresh of this page (an edit, a reset, a re-analysis) stays where you are
    try { history.replaceState(null, '', '#/lab/profiles'); G.pageArg = 'profiles'; } catch (e) { /* ignore */ }
    const c = [...$app.querySelectorAll('.pcard[data-prof]')].find(x => x.dataset.prof === focusProf);
    if (!c) return;
    c.scrollIntoView({ behavior: REDUCED_MOTION() ? 'auto' : 'smooth', block: 'center' });
    c.classList.add('pc-flash'); setTimeout(() => c.classList.remove('pc-flash'), 1700);
  }, 140);
};

async function newProfileDialog() {
  let hint = '';
  try {
    const last = (await api('/api/sessions?limit=1')).sessions[0];
    if (last) { const s = await api('/api/session?id=' + encodeURIComponent(last.id)); hint = fpText((s.summary || {}).fingerprint); }
  } catch (e) { }
  const manualProf = featState('ab_tagging') !== 'ready';
  modal(`<h2>New overclock profile</h2>
    <label class="small ink2" style="display:grid;gap:4px">Name<input type="text" id="pn" maxlength="60" placeholder="For example: Curve 1.00 V, +3000 memory"></label>
    <label class="small ink2" style="display:grid;gap:4px">Details (optional)<textarea id="pd" maxlength="300" placeholder="Offsets, curve points, power limit, undervolt, RAM timings"></textarea></label>
    ${hint ? `<button class="btn ghost" id="fill" style="justify-self:start">Use what your last session measured</button><p class="small muted">${esc(hint)}</p>` : ''}
    ${manualProf ? '<label class="chips small"><input type="checkbox" id="pa" checked> Use it for the next game</label>' : ''}
    <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn primary" data-ok>Create profile</button></div>`, (box, close) => {
    const f = box.querySelector('#fill'); if (f) f.onclick = () => { box.querySelector('#pd').value = 'Measured: ' + hint; };
    box.querySelector('[data-x]').onclick = close;
    box.querySelector('[data-ok]').onclick = async () => {
      const name = box.querySelector('#pn').value.trim(); if (!name) return box.querySelector('#pn').focus();
      try {
        await post('/api/profile', { name, description: box.querySelector('#pd').value });
        const pa = box.querySelector('#pa');
        if (pa && pa.checked) await post('/api/active_profile', { name });
        close(); toast(`Profile “${name}” created`); loadProfiles(); route(true);
      } catch (e) { toast(e.message); }
    };
  });
}
