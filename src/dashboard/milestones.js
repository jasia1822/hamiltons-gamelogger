'use strict';
/* Milestones: the trophy cabinet.
   Every milestone line (hours, sessions, Excellent sessions, days in a row, long sittings, hours per game, crash-free
   hours per overclock profile) is drawn as a ladder of medals: lit in bronze, silver, gold or platinum once earned, a
   progress ring on the next one, dashed for the ones still ahead. Click a medal to open the session that earned it.
   Static once drawn: the only motion is a one-shot entrance (full motion only) and hover effects.
   The extra totals (per-game hours, current streak, longest session...) come from newer back ends; without them the
   page still works from the earned list alone. */

const MX_LAD = {
  hours: [1, 5, 10, 25, 50, 100, 250, 500, 1000, 2000], game_hours: [5, 10, 25, 50, 100, 200, 500],
  sessions: [10, 25, 50, 100, 250, 500, 1000], stable: [5, 10, 25, 50, 100, 250, 500], excellent: [1, 10, 25, 50, 100, 250],
  marathon: [2, 3, 4, 6], streak: [3, 7, 14, 30, 60],
};
const MX_TIERS = [['plat', 'Platinum'], ['gold', 'Gold'], ['silver', 'Silver'], ['bronze', 'Bronze'], ['star', 'Firsts']];
const MX_I = {
  stack: '<svg viewBox="0 0 24 24"><path d="M12 3l9 5-9 5-9-5z"/><path d="M3 12.5l9 5 9-5M3 17l9 5 9-5"/></svg>',
  cal: '<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="16" rx="2.5"/><path d="M3 10h18M8 3v4M16 3v4M8.5 15.5l2.2 2.2 4.6-4.6"/></svg>',
  glass: '<svg viewBox="0 0 24 24"><path d="M6 3h12M6 21h12"/><path d="M7.5 3v2.5C7.5 8.9 12 9.6 12 12s-4.5 3.1-4.5 6.5V21M16.5 3v2.5c0 3.4-4.5 4.1-4.5 6.5s4.5 3.1 4.5 6.5V21"/></svg>',
  star: '<svg viewBox="0 0 24 24"><path d="M12 3.2l2.6 5.5 6 .8-4.4 4.2 1.1 6-5.3-2.9-5.3 2.9 1.1-6-4.4-4.2 6-.8z"/></svg>',
};
const mxIcon = lad => ({ hours: MS_ICON.time, sessions: MX_I.stack, excellent: MS_ICON.smooth, first: MX_I.star, streak: MX_I.cal,
  marathon: MX_I.glass, game_hours: MS_ICON.game, stable: MS_ICON.stable })[lad] || MS_ICON.time;
const mxShort = t => t >= 1000 ? t / 1000 + 'k' : String(t);
const mxH = h => h < 1 ? fmt(Math.max(1, h * 60)) + ' min' : fmt(h, 1) + ' h';
// tier by how far up its ladder a step is: the first quarter bronze, then silver, gold, platinum
function mxTier(i, n) { const f = n > 1 ? i / (n - 1) : 1; return f < .25 ? 'bronze' : f < .5 ? 'silver' : f < .75 ? 'gold' : 'plat'; }
// what a milestone key means: which ladder, which step (and which game or profile)
function mxParse(key) {
  let m;
  if ((m = /^excellent_game_(.+)$/.exec(key))) return { lad: 'first', gkey: m[1] };
  if ((m = /^hours_(\d+)$/.exec(key))) return { lad: 'hours', t: +m[1] };
  if ((m = /^sessions_(\d+)$/.exec(key))) return { lad: 'sessions', t: +m[1] };
  if ((m = /^excellent_(\d+)$/.exec(key))) return { lad: 'excellent', t: +m[1] };
  if ((m = /^streak_(\d+)_/.exec(key))) return { lad: 'streak', t: +m[1] };
  if ((m = /^marathon_(\d+)$/.exec(key))) return { lad: 'marathon', t: +m[1] };
  if ((m = /^game_(.+)_(\d+)$/.exec(key))) return { lad: 'game_hours', gkey: m[1], t: +m[2] };
  if ((m = /^stable_(.+)_(\d+)_(\d+)$/.exec(key))) return { lad: 'stable', profile: m[1], t: +m[2] };
  return { lad: '' };
}
function mxTierOf(e, L = MX_LAD) {
  const p = e.lad != null ? e : mxParse(e.key || '');
  if (p.lad === 'first') return 'star';
  const th = L[p.lad], i = th ? th.indexOf(p.t) : -1;
  return i < 0 ? 'bronze' : mxTier(i, th.length);
}
// a small medal for a milestone row (overview card, timeline)
function mxBadge(m) {
  const p = mxParse(m.key || '');
  return `<span class="mx-badge mt-${mxTierOf(p)}" aria-hidden="true">${mxIcon(p.lad || (m.kind === 'game' ? 'game_hours' : m.kind === 'stable' ? 'stable' : m.kind === 'smooth' ? 'excellent' : 'hours'))}</span>`;
}

// where a ladder stands: `best` is the furthest point reached (earned steps count even if a run since restarted),
// `nx` the next step not yet reached, `fill` how far along the rail that is (0..1)
function mxState(th, value, lists, mono) {
  let top = -1;
  lists.forEach((L, i) => { if (L.length || (mono && value != null && value >= th[i])) top = i; });
  const best = Math.max(value == null ? -Infinity : value, top >= 0 ? th[top] : -Infinity);
  const nx = th.findIndex(t => t > best);
  let fill = 0;
  if (nx === -1) fill = 1;
  else if (nx > 0) { const a = th[nx - 1], b = th[nx]; fill = (nx - 1 + Math.max(0, Math.min(1, (best - a) / (b - a)))) / Math.max(1, th.length - 1); }
  return { nx, fill, earned: i => lists[i].length > 0 || (mono && value != null && value >= th[i]) };
}

// one ladder of medals
function mxTrack(o) {
  const th = o.th, n = th.length, v = o.value, lists = th.map(t => o.entries(t));
  const S = mxState(th, v, lists, o.mono);
  const nodes = th.map((t, i) => {
    const L = lists[i], tier = mxTier(i, n), label = (o.short || mxShort)(t), name = o.title(t);
    if (S.earned(i)) {
      const e = L[0];
      const tip = `${name}${e ? ', earned ' + fmtDay(e.ts) : ''}${L.length > 1 ? ` (${L.length} times)` : ''}`;
      const inner = `<span class="mx-mw"><span class="mx-medal"><b>${esc(label)}</b></span>${L.length > 1 ? `<i class="mx-x">×${L.length}</i>` : ''}</span>
        <span class="mx-cap">${e ? esc(fmtDay(e.ts)) : 'Earned'}</span>`;
      const nw = L.some(x => x.isNew) ? ' is-new' : '';
      return e ? `<a class="mx-node mt-${tier} is-earned${nw}" style="--i:${i}" href="#/session/${encodeURIComponent(e.session_id)}" title="${esc(tip)}" aria-label="${esc(tip)}">${inner}</a>`
        : `<span class="mx-node mt-${tier} is-earned${nw}" style="--i:${i}" title="${esc(tip)}">${inner}</span>`;
    }
    if (i === S.nx) {
      const pc = v == null ? null : Math.max(0, Math.min(1, v / t));
      const tip = `${name}: ${pc == null ? 'next up' : `${o.fmtV(v)} so far (${Math.round(pc * 100)}%)`}`;
      return `<span class="mx-node mt-${tier} is-next" style="--i:${i}" title="${esc(tip)}" aria-label="${esc(tip)}"><span class="mx-mw">
        <svg class="mx-ring" viewBox="0 0 56 56" aria-hidden="true"><circle class="tr" cx="28" cy="28" r="26" pathLength="100"/>${pc ? `<circle class="vl" cx="28" cy="28" r="26" pathLength="100" stroke-dasharray="${(pc * 100).toFixed(1)} 100"/>` : ''}</svg>
        <span class="mx-medal"><b>${esc(label)}</b></span></span><span class="mx-cap tnum">${pc == null ? 'Next' : esc(`${o.fmtV(v)} / ${label}`)}</span></span>`;
    }
    return `<span class="mx-node mt-${tier} is-locked" style="--i:${i}" title="${esc(name)}: still ahead"><span class="mx-mw"><span class="mx-medal"><b>${esc(label)}</b></span></span><span class="mx-cap" aria-hidden="true">&nbsp;</span></span>`;
  }).join('');
  return `<div class="mx-scroll"><div class="mx-track" style="--n:${n};--fill:${S.fill.toFixed(4)}"><div class="mx-rail" aria-hidden="true"><i></i></div>${nodes}</div></div>`;
}

// a row of small medals (game cards)
function mxMini(th, value, lists, unit) {
  const S = mxState(th, value, lists, true);
  const html = th.map((t, i) => {
    const earned = S.earned(i), cls = (earned ? 'is-earned' : i === S.nx ? 'is-next' : 'is-locked') + (lists[i].some(x => x.isNew) ? ' is-new' : '');
    const pc = i === S.nx && value != null ? Math.max(0, Math.min(1, value / t)) : 0;
    const tip = `${t} ${unit}${earned ? ': earned' : i === S.nx && value != null ? `: ${mxH(value)} so far` : ''}`;
    return `<i class="mx-mm mt-${mxTier(i, th.length)} ${cls}" style="--pc:${pc.toFixed(3)}" title="${esc(tip)}">${mxShort(t)}</i>`;
  }).join('');
  const foot = S.nx === -1 ? 'Every step earned' : value != null ? `${mxH(th[S.nx] - value)} to ${th[S.nx]} ${unit}` : `Next: ${th[S.nx]} ${unit}`;
  return { html, foot };
}

// the laurel wreath round the count
function mxWreath() {
  const cx = 86, cy = 86, R = 64, rad = d => d * Math.PI / 180, f = x => x.toFixed(1);
  const P = (deg, r = R) => [cx + r * Math.cos(rad(deg)), cy + r * Math.sin(rad(deg))];
  let leaves = '';
  for (const side of [-1, 1]) {                       // left branch, right branch; both grow from the bottom up
    for (let i = 0; i < 9; i++) {
      const deg = 90 - side * (26 + i * 16.5), tang = deg - side * 90, sc = 1 - i * 0.045, [sx, sy] = P(deg);
      for (const off of [-1, 1]) {                    // an inner and an outer leaf at each joint
        const rot = tang + side * off * 34, len = 10.5 * sc;
        const x = sx + len * Math.cos(rad(rot)), y = sy + len * Math.sin(rad(rot));
        leaves += `<ellipse cx="${f(x)}" cy="${f(y)}" rx="${f(len)}" ry="${f(4.4 * sc)}" transform="rotate(${f(rot)} ${f(x)} ${f(y)})"/>`;
      }
    }
  }
  const arc = (a, b, sweep) => { const [x1, y1] = P(a), [x2, y2] = P(b); return `M${f(x1)} ${f(y1)}A${R} ${R} 0 0 ${sweep} ${f(x2)} ${f(y2)}`; };
  const star = [...Array(10)].map((_, k) => { const r = k % 2 ? 3.2 : 7.5, a = rad(-90 + k * 36); return `${f(cx + r * Math.cos(a))},${f(cy + R + 2 + r * Math.sin(a))}`; }).join(' ');
  return `<svg viewBox="0 0 172 172" aria-hidden="true"><defs>
      <linearGradient id="mxGold" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff1c1"/><stop offset=".45" stop-color="#f2c14e"/><stop offset="1" stop-color="#9c6a0e"/></linearGradient>
      <radialGradient id="mxDisc"><stop offset="0" stop-color="#f2c14e" stop-opacity=".2"/><stop offset="1" stop-color="#f2c14e" stop-opacity="0"/></radialGradient></defs>
    <circle cx="${cx}" cy="${cy}" r="49" fill="url(#mxDisc)" stroke="#f2c14e" stroke-opacity=".42" stroke-width="1.2"/>
    <circle cx="${cx}" cy="${cy}" r="54" fill="none" stroke="#f2c14e" stroke-opacity=".35" stroke-width="1.4" stroke-dasharray=".1 4.2" stroke-linecap="round"/>
    <path d="${arc(108, 256, 1)}${arc(72, -76, 0)}" fill="none" stroke="#c8952a" stroke-width="2.2" stroke-linecap="round"/>
    <g fill="url(#mxGold)">${leaves}</g>
    <polygon points="${star}" fill="url(#mxGold)" stroke="#9c6a0e" stroke-width=".8" stroke-linejoin="round"/></svg>`;
}

PAGES.milestones = async function () {
  const d = await api('/api/milestones');
  const T = d.totals || {}, L = Object.assign({}, MX_LAD, d.ladders || {});
  const E = (d.earned || []).map(e => Object.assign({}, e, mxParse(e.key || '')));
  const by = (lad, t, fn) => E.filter(e => e.lad === lad && e.t === t && (!fn || fn(e)));
  let seen = null;
  try { const v = localStorage.getItem('gl-ms-seen'); seen = v == null ? null : +v; } catch (e) { }
  if (seen != null) E.forEach(e => { if ((e.ts || 0) > seen) e.isNew = true; });
  const nNew = E.filter(e => e.isNew).length;
  try { localStorage.setItem('gl-ms-seen', String(E.reduce((m, e) => Math.max(m, e.ts || 0), seen || 0))); localStorage.removeItem('gl-ms-new'); } catch (e) { }
  document.querySelectorAll('.nav a[data-nav="milestones"]').forEach(a => a.classList.remove('has-new'));

  // ---- the ladders
  const ROWS = [
    { lad: 'hours', name: 'Hours played', sub: `${fmt(T.hours || 0, 1)} h so far`, value: T.hours, mono: true, fmtV: x => fmt(x, 1),
      title: t => `${t} hour${t === 1 ? '' : 's'} played`, more: (v, g) => `${mxH(g - v)} to go` },
    { lad: 'sessions', name: 'Sessions recorded', sub: `${fmt(T.sessions || 0)} so far`, value: T.sessions, mono: true, fmtV: x => fmt(x),
      title: t => `${t} sessions recorded`, more: (v, g) => `${fmt(g - v)} more session${g - v === 1 ? '' : 's'}` },
    { lad: 'excellent', name: 'Excellent sessions', sub: `${fmt(T.excellent || 0)} so far`, value: T.excellent, mono: true, fmtV: x => fmt(x),
      title: t => t === 1 ? 'First Excellent session' : `${t} Excellent sessions`, more: (v, g) => `${fmt(g - v)} more Excellent session${g - v === 1 ? '' : 's'}` },
    { lad: 'streak', name: 'Days in a row', value: T.current_streak_days, fmtV: x => fmt(x),
      sub: T.best_streak_days ? `Best run ${T.best_streak_days} days${T.current_streak_days != null ? `, current ${T.current_streak_days}` : ''}` : 'Play on days back to back',
      title: t => `Played ${t} days in a row`, more: (v, g) => `${fmt(g - v)} more day${g - v === 1 ? '' : 's'} in a row` },
    { lad: 'marathon', name: 'Long sittings', value: T.longest_h, mono: true, fmtV: x => fmt(x, 1), short: t => t + 'h',
      sub: T.longest_h != null ? `Longest so far ${fmtDur(T.longest_h * 3600)}` : 'Hours in one session',
      title: t => `A ${t}-hour session`, more: (v, g) => `One sitting of ${g} hours` },
  ];
  const ladders = `<div class="sec"><div class="card mx-ladders"><div class="sec-h"><h2>Ladders</h2><span class="muted small">Each step lights up when you reach it. Click a medal to open the session that earned it.</span></div>
    ${ROWS.map((r, k) => `<div class="mx-lad" style="--row:${k}">
      <div class="mx-lad-h"><span class="mx-ic" aria-hidden="true">${mxIcon(r.lad)}</span><div><b>${esc(r.name)}</b><span>${esc(r.sub)}</span></div></div>
      ${mxTrack({ th: L[r.lad], value: r.value, mono: r.mono, entries: t => by(r.lad, t), fmtV: r.fmtV, title: r.title, short: r.short })}
    </div>`).join('')}</div></div>`;

  // ---- per game
  let games = (d.games || []).slice();
  if (!games.length) {                       // older back end: the games that have earned something
    const seen = new Map();
    E.forEach(e => { const k = e.game_key || e.gkey; if (k && !seen.has(k) && (e.lad === 'game_hours' || e.lad === 'first')) seen.set(k, { key: k, name: e.game, art: e.art, hours: null }); });
    games = [...seen.values()];
  }
  const firstOf = key => E.find(e => (e.lad === 'first' && (e.gkey === key || e.game_key === key)) || (e.lad === 'excellent' && e.t === 1 && e.game_key === key));
  const cands = [];
  const shelf = games.slice(0, 12).map(g => {
    const th = L.game_hours, M = mxMini(th, g.hours, th.map(t => by('game_hours', t, e => e.gkey === g.key)), 'h');
    const nx = th.find(t => g.hours != null && t > g.hours);
    if (nx && g.hours != null) cands.push({ title: `${nx} hours in ${g.name || 'this game'}`, v: g.hours, goal: nx, more: `${mxH(nx - g.hours)} more` });
    const first = firstOf(g.key), art = g.art && g.art.header;
    return `<a class="mx-g" href="#/game/${encodeURIComponent(g.key)}">
      <span class="mx-g-art" style="${art ? `background-image:url('${esc(art)}')` : `background:${phBg(g.key)}`}"></span>
      ${first ? `<span class="mx-g-star" title="${esc(first.title)}, ${esc(fmtDay(first.ts))}">${MX_I.star}Excellent</span>` : ''}
      <span class="mx-g-body"><span class="mx-g-top"><b title="${esc(g.name || '')}">${esc(g.name || g.key)}</b><span>${g.hours != null ? esc(mxH(g.hours)) : ''}</span></span>
        <span class="mx-mini">${M.html}</span><span class="mx-g-foot">${esc(M.foot)}</span></span></a>`;
  }).join('');

  // ---- crash-free by profile
  let profs = (d.profiles || []).slice();
  if (!d.profiles) (d.next || []).forEach(n => { const m = /crash-free on (.+)$/.exec(n.title || ''); if (m) profs.push({ profile: m[1], hours: n.value }); });
  E.filter(e => e.lad === 'stable').forEach(e => { if (!profs.some(p => p.profile === e.profile)) profs.push({ profile: e.profile, hours: null }); });
  const stable = profs.slice(0, 6).map((p, k) => {
    const th = L.stable, nx = th.find(t => p.hours != null && t > p.hours);
    if (nx && p.hours != null) cands.push({ title: `${nx} hours crash-free on ${p.profile}`, v: p.hours, goal: nx, more: `${mxH(nx - p.hours)} more without a crash` });
    return `<div class="mx-lad" style="--row:${k}"><div class="mx-lad-h"><span class="mx-ic" aria-hidden="true">${MS_ICON.stable}</span>
      <div><b>${esc(p.profile)}</b><span>${p.hours != null ? `${esc(mxH(p.hours))} since the last crash` : 'Earned before'}</span></div></div>
      ${mxTrack({ th, value: p.hours, entries: t => by('stable', t, e => e.profile === p.profile), fmtV: x => fmt(x, 1), title: t => `${t} hours crash-free on ${p.profile}` })}</div>`;
  }).join('');

  // ---- the closest thing to earn next
  ROWS.forEach(r => {
    if (r.value == null) return;
    const th = L[r.lad], S = mxState(th, r.value, th.map(t => by(r.lad, t)), r.mono);
    if (S.nx >= 0 && r.value < th[S.nx]) cands.push({ title: r.title(th[S.nx]), v: r.value, goal: th[S.nx], more: r.more(r.value, th[S.nx]) });
  });
  const close = cands.filter(c => c.goal > 0 && c.v >= 0).sort((a, b) => b.v / b.goal - a.v / a.goal)[0];

  // ---- hero
  const tiers = {}; E.forEach(e => { const t = mxTierOf(e, L); tiers[t] = (tiers[t] || 0) + 1; });
  const hero = `<div class="card mx-hero">
    <div class="mx-emblem">${mxWreath()}<div class="mx-count"><b data-roll="${E.length}" data-dec="0">${E.length}</b><span>earned</span></div></div>
    <div class="mx-hero-txt"><div class="eyebrow">Trophy cabinet</div><h1>Milestones</h1>
      <p class="sub">${fmt(T.hours || 0, 1)} h over ${fmt(T.sessions || 0)} sessions, ${fmt(T.excellent || 0)} of them Excellent.${T.best_streak_days ? ` Best run: ${T.best_streak_days} days in a row.` : ''}</p>
      ${nNew ? `<div class="mx-newline"><i class="mx-new">New</i>${nNew === 1 ? 'One medal' : `${nNew} medals`} since you last looked</div>` : ''}
      <div class="mx-tchips">${MX_TIERS.filter(([k]) => tiers[k]).map(([k, nm]) => `<span class="mx-tchip mt-${k}"><i></i><b>${tiers[k]}</b>${nm}</span>`).join('') || '<span class="muted small">Your first medal arrives with your first session.</span>'}</div></div>
    ${close ? `<div class="mx-closest">${ringGauge({ value: Math.round(close.v / close.goal * 100), max: 100, size: 'sm', color: 'var(--accent)', dec: 0, unit: '%', roll: true })}
      <div class="mx-cl-t"><div class="eyebrow">Closest</div><b>${esc(close.title)}</b><span>${esc(close.more)}</span></div></div>` : ''}
  </div>`;

  // ---- timeline
  const months = new Map();
  E.forEach(e => { const k = new Date(e.ts * 1000).toLocaleDateString('en-GB', { month: 'long', year: 'numeric' }); if (!months.has(k)) months.set(k, []); months.get(k).push(e); });
  const tl = [...months].map(([mo, list]) => `<div class="mx-tl-m">${esc(mo)}</div>${list.map(e => {
    const sub = [e.game && !e.title.includes(e.game) ? e.game : '', e.detail && e.detail !== e.game ? e.detail : ''].filter(Boolean).join(', ');
    return `<a class="mx-tl-i" href="#/session/${encodeURIComponent(e.session_id)}">${mxBadge(e)}<span class="mx-tl-t"><b>${esc(e.title)}</b>${sub ? `<span>${esc(sub)}</span>` : ''}</span><span class="mx-tl-d">${e.isNew ? '<i class="mx-new">New</i>' : ''}${esc(fmtDay(e.ts))}</span></a>`;
  }).join('')}`).join('');

  $app.innerHTML = `${hero}${ladders}
    ${shelf ? `<div class="sec"><div class="card mx-shelf"><div class="sec-h"><h2>Per game</h2><span class="muted small">Hours in each game: ${L.game_hours.join(', ')}</span></div><div class="mx-games">${shelf}</div></div></div>` : ''}
    <div class="grid g2 sec mx-bottom">
      ${stable ? `<div class="card mx-stable"><div class="sec-h"><h2>Crash-free by profile</h2><span class="muted small">Hours on each overclock profile without a crash</span></div>${stable}</div>` : ''}
      <div class="card mx-time"><div class="sec-h"><h2>Unlocked</h2><span class="muted small">${E.length} so far</span></div>
        <div class="mx-tl">${tl || '<p class="muted">Your first milestone arrives with your first session.</p>'}</div></div>
    </div>`;
  // narrow screens: a ladder that doesn't fit scrolls sideways, starts on the next medal and fades at the edges it can scroll to
  $app.querySelectorAll('.mx-scroll').forEach(s => {
    if (s.scrollWidth <= s.clientWidth + 2) return;
    const edge = () => { s.classList.toggle('l', s.scrollLeft > 4); s.classList.toggle('r', s.scrollLeft + s.clientWidth < s.scrollWidth - 4); };
    const nx = s.querySelector('.is-next') || [...s.querySelectorAll('.is-earned')].pop();
    if (nx) s.scrollLeft = Math.max(0, nx.offsetLeft + nx.offsetWidth / 2 - s.clientWidth / 2);
    s.addEventListener('scroll', edge, { passive: true }); edge();
  });
};
