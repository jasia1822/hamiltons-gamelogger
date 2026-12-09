// GameLogger dashboard - Recap: your week, month, season, year or all time in games, told big. Same numbers as the
// play-time summary on the Sessions page (stats.playtime on the server, helpers from playtime.js), laid out as a story.
const RC_PERIODS = [[7, 'Week'], [30, 'Month'], [90, '3 months'], [365, 'Year'], [0, 'All time']];
const RC_TITLE = { 7: 'Your week in games', 30: 'Your month in games', 90: 'Your season in games', 365: 'Your year in games', 0: 'Your games, all time' };
const RC_NOUN = { 7: 'week', 30: 'month', 90: 'three months', 365: 'year', 0: 'time so far' };
const RC_MEDAL = ['#f5c542', '#c9d3de', '#d58a52'];
const RC_I = {
  clock: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  pad: '<svg viewBox="0 0 24 24"><path d="M7 10h4M9 8v4"/><path d="M6.5 5h11a4 4 0 0 1 3.9 3.1l1 4.6a3 3 0 0 1-5.2 2.6L15.5 13h-7l-1.7 2.3a3 3 0 0 1-5.2-2.6l1-4.6A4 4 0 0 1 6.5 5z"/></svg>',
  flame: '<svg viewBox="0 0 24 24"><path d="M12 22c4 0 7-2.7 7-6.8 0-4.3-3.3-6.3-4.2-10.2-2.4 1.6-3.6 3.9-3.3 6.6C10.3 10.4 9.3 9 9.2 7.4 6.8 9.2 5 11.9 5 15.2 5 19.3 8 22 12 22z"/><path d="M12 22c-1.8 0-3-1.3-3-3.1 0-1.9 1.5-2.9 2.4-4.4.9 1.5 3.6 2.4 3.6 4.4 0 1.8-1.2 3.1-3 3.1z"/></svg>',
  trophy: '<svg viewBox="0 0 24 24"><path d="M8 4h8v5a4 4 0 0 1-8 0z"/><path d="M8 6H4.5a3 3 0 0 0 3.6 4M16 6h3.5a3 3 0 0 1-3.6 4M12 13v4M8.5 21h7M9.5 17h5v4h-5z"/></svg>',
  bolt: '<svg viewBox="0 0 24 24"><path d="M13 2L4.5 13.5H11L10 22l8.5-11.5H12z"/></svg>',
  shield: '<svg viewBox="0 0 24 24"><path d="M12 3l8 3v6c0 4.5-3.4 8.2-8 9-4.6-.8-8-4.5-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/></svg>',
  shieldx: '<svg viewBox="0 0 24 24"><path d="M12 3l8 3v6c0 4.5-3.4 8.2-8 9-4.6-.8-8-4.5-8-9V6z"/><path d="M12 8v5"/><path d="M12 16.2v.1"/></svg>',
  wave: '<svg viewBox="0 0 24 24"><path d="M2 12c2.5 0 2.5-5 5-5s2.5 10 5 10 2.5-10 5-10 2.5 5 5 5"/></svg>',
  cal: '<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/></svg>',
  long: '<svg viewBox="0 0 24 24"><circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2.5M9 2h6"/></svg>',
  rough: '<svg viewBox="0 0 24 24"><path d="M3 12h3l2-6 3 12 2.5-9 2 5 1.5-2H21"/></svg>',
  copy: '<svg viewBox="0 0 24 24"><rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg>',
  img: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="M21 16l-5-5-8 9"/></svg>',
  play: '<svg viewBox="0 0 24 24"><path d="M7 4.5v15l12.5-7.5z"/></svg>',
};
function rcDays(arg) {
  if (arg != null) arg = String(arg).replace(/\/?play$/, '');
  const n = arg === '' || arg == null ? NaN : Number(arg);
  if (RC_TITLE[n] !== undefined) return n;
  try { const v = localStorage.getItem('gl.rcDays'); if (v !== null && RC_TITLE[+v] !== undefined) return +v; } catch (e) { }
  return 30;
}
// a number for the odometer: minutes under an hour, hours (one decimal below 100) above
const rcHrs = (h) => { const m = (h || 0) * 60; return m < 59.5 ? { v: Math.max(m > 0 ? 1 : 0, Math.round(m)), dec: 0, unit: 'min' } : { v: +(h.toFixed(h < 100 ? 1 : 0)), dec: h < 100 ? 1 : 0, unit: h < 1.05 ? 'hour' : 'hours' }; };
const rcRoll = (h, cls = '') => { const x = rcHrs(h); return `<span class="${cls}" data-roll="${x.v}" data-dec="${x.dec}">${fmt(x.v, x.dec)}</span>`; };
const rcArt = (art) => heroArt(art);
function rcPersona(p) {
  const w = p.when || {}, hb = w.habit;
  const tags = [];
  if (w.weekend_share != null && (p.covered_days || 0) >= 14 && w.weekend_share >= 55) tags.push('Weekend warrior');
  if (p.streak && p.streak.best >= 7) tags.push('Streak keeper');
  if (!hb) return { name: 'Player', line: '', tags };
  if (hb.hours > 12) return { name: 'Any-time player', line: 'Your play time is spread right through the day.', tags };
  const mid = (hb.start + hb.hours / 2) % 24;
  const name = mid >= 5 && mid < 11 ? 'Early bird' : mid >= 11 && mid < 17 ? 'Daytime player' : mid >= 17 && mid < 22 ? 'Evening player' : 'Night owl';
  return { name, line: `Half your play time is between ${ptHH(hb.start)} and ${ptHH(hb.start + hb.hours)}.`, tags };
}

// 24 wedges round a clock face, midnight at the top; your peak hours lit in the accent
function rcClock(byHour, hb) {
  const C = 120, r0 = 50, r1 = 112, max = Math.max(...byHour, 1e-9), spread = hb && hb.hours > 12;
  const pk = h => hb && !spread && ((h - hb.start + 24) % 24) < hb.hours;
  const P = (a, r) => `${(C + r * Math.cos(a)).toFixed(2)} ${(C + r * Math.sin(a)).toFixed(2)}`;
  const wedge = (h, v) => {
    const a0 = (h * 15 - 90 + 1.4) * Math.PI / 180, a1 = ((h + 1) * 15 - 90 - 1.4) * Math.PI / 180;
    const r = r0 + 5 + (r1 - r0 - 5) * Math.sqrt(v / max);           // area, not radius, tracks the hours
    return `M${P(a0, r0)} L${P(a0, r)} A${r.toFixed(2)} ${r.toFixed(2)} 0 0 1 ${P(a1, r)} L${P(a1, r0)} A${r0} ${r0} 0 0 0 ${P(a0, r0)}Z`;
  };
  const labels = [[0, '00'], [6, '06'], [12, '12'], [18, '18']].map(([h, t]) => { const a = (h * 15 - 90) * Math.PI / 180; return `<text x="${(C + 124 * Math.cos(a)).toFixed(1)}" y="${(C + 124 * Math.sin(a)).toFixed(1)}">${t}</text>`; }).join('');
  return `<svg class="rc-clock" viewBox="-10 -10 260 260" role="img" aria-label="Play time by hour of the day">
    <circle class="g" cx="${C}" cy="${C}" r="${r1}"/><circle class="g" cx="${C}" cy="${C}" r="${(r0 + r1) / 2}"/>
    ${byHour.map((v, h) => `<path class="${!v ? 'z' : pk(h) ? 'pk' : ''}" style="--i:${h}" d="${wedge(h, v || 0)}"><title>${ptHH(h)} to ${ptHH(h + 1)}: ${v ? ptHoursText(v) : 'nothing'}</title></path>`).join('')}
    ${labels}</svg>`;
}

function rcPodium(games, total) {
  return `<div class="rc-pod">${games.slice(0, 3).map((g, i) => {
    const a = rcArt(g.art), share = total ? g.hours / total * 100 : 0, x = rcHrs(g.hours);
    return `<a class="rc-pc r${i + 1}" href="#/game/${encodeURIComponent(g.key)}" style="--medal:${RC_MEDAL[i]}" title="${esc(g.name)}">
      <div class="art" data-vt-art="${esc(g.key)}" style="${a ? `background-image:url('${esc(a)}')` : `background:${phBg(g.key)}`}"></div>
      <span class="rk" aria-label="Number ${i + 1}">${i + 1}</span>
      <div class="body"><div class="nm">${esc(g.name)}</div>
        <div class="hrs"><b data-roll="${x.v}" data-dec="${x.dec}">${fmt(x.v, x.dec)}</b><small>${x.unit}</small><span class="share">${fmt(share)}% of your play</span></div>
        <div class="meta">${ptPlural(g.sessions, 'session')}${g.avg_fps ? ` · ${fmt(g.avg_fps)} fps` : ''}${g.score != null ? ` · <b style="color:${GRADE_C[g.grade]}">${esc(g.grade)}</b>` : ''}${g.crashes ? ` · <span class="bad">${ptPlural(g.crashes, 'crash')}</span>` : ''}</div></div></a>`;
  }).join('')}</div>`;
}
function rcRest(games, total) {
  const rest = games.slice(3, 10);
  if (!rest.length) return '';
  const max = Math.max(...rest.map(g => g.hours), 1e-9);
  return `<div class="rc-list">${rest.map((g, i) => `<a class="rc-li" href="#/game/${encodeURIComponent(g.key)}" title="${esc(g.name)}"><span class="rk tnum">${i + 4}</span>${thumb(g.art, g.key, g.name)}
      <span class="nm">${esc(g.name)}</span><span class="bar"><i style="--w:${(g.hours / max).toFixed(3)}"></i></span><span class="hrs tnum">${ptHoursText(g.hours)}</span></a>`).join('')}
    ${games.length > 10 ? `<div class="pt-more">and ${ptPlural(games.length - 10, 'more game')}</div>` : ''}</div>`;
}
function rcWeek(p) {
  const w = p.when || {}, wd = w.by_weekday || [], wmax = Math.max(0, ...wd);
  if (!(wmax > 0) || (p.covered_days || 0) < 7) return '';
  const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'], top = wd.indexOf(wmax);
  return `<div class="rc-week" role="img" aria-label="Play time by day of the week. ${DAYS[top]}s are your busiest.">${wd.map((v, i) => `<div class="d${i === top ? ' pk' : ''}${i >= 5 ? ' we' : ''}" style="--i:${i}" title="${DAYS[i]}s: ${v ? ptHoursText(v) : 'nothing'}">
      <span class="v tnum">${v ? ptHoursText(v) : ''}</span><i style="--h:${v ? Math.max(4, v / wmax * 100).toFixed(1) : 0}%"></i><span class="l">${DAYS[i].slice(0, 3)}</span></div>`).join('')}</div>
    <p class="small ink2 rc-wtxt">${DAYS[top]}s are your busiest day${w.weekend_share != null ? `, and ${fmt(w.weekend_share)}% of your play is at weekends` : ''}.</p>`;
}
function rcHl(kind, label, value, sub, href, kc, art) {
  const tag = href ? 'a' : 'div';
  return `<${tag} class="card rc-hl"${href ? ` href="${esc(href)}"` : ''} style="--kc:${kc}">
    ${art ? `<div class="rc-hl-art" style="background-image:url('${esc(art)}')"></div>` : ''}
    <div class="l"><span class="kpi-i">${RC_I[kind]}</span>${esc(label)}</div><div class="v">${value}</div><div class="s">${sub}</div></${tag}>`;
}
function rcText(p, days) {
  const lines = [`${RC_TITLE[days]} (GameLogger)`, `${ptHoursText(p.hours)} played across ${ptPlural(p.count, 'session')} on ${ptPlural(p.days_played, 'day')}`];
  if (p.games[0]) lines.push(`Most played: ${p.games[0].name} (${ptHoursText(p.games[0].hours)})`);
  if (p.score != null) lines.push(`Smoothness: ${fmt(p.score)}/100 (${p.grade})`);
  if (p.streak && p.streak.best) lines.push(`Longest streak: ${ptPlural(p.streak.best, 'day')} in a row`);
  if (p.records) lines.push(`${ptPlural(p.records, 'personal best')}`);
  if (p.cost) lines.push(`Electricity: ${fmtMoney(p.cost.pence)} (${fmt(p.cost.kwh, 1)} kWh)`);
  return lines.join('\n');
}
// what the share card needs (share.js draws it): the headline, top three games, smoothness, streak, play style, records
function rcCard(p, days, range) {
  const x = rcHrs(p.hours), st = p.streak || {}, c = p.cost;
  return {
    title: RC_TITLE[days], range, big: x, persona: rcPersona(p).name, score: p.score, grade: p.grade, streak: st.best || 0, records: p.records || 0,
    line: `across ${ptPlural(p.count, 'session')} on ${ptPlural(p.days_played, 'day')}`,
    games: p.games.slice(0, 3).map(g => ({ key: g.key, name: g.name, art: g.art, hours: g.hours, hrs: ptHoursText(g.hours),
      sub: [ptPlural(g.sessions, 'session'), g.avg_fps ? `avg ${fmt(g.avg_fps)} fps` : '', g.grade || ''].filter(Boolean).join(' · ') })),
    foot: [ptPlural(p.games.length, 'game'), c ? `about ${fmtMoney(c.pence)} of electricity` : ''].filter(Boolean).join(', '),
  };
}
const rcCopied = (ok) => toast(ok ? 'Recap copied, ready to paste' : "Couldn't reach the clipboard here", ok ? 2600 : 4000, ok ? 'good' : 'warn');
async function rcCopy(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch (e) { }
  const ta = document.createElement('textarea'); ta.value = text; ta.style.cssText = 'position:fixed;opacity:0;top:0;left:0';
  document.body.append(ta); ta.select();
  let ok = false; try { ok = document.execCommand('copy'); } catch (e) { }
  ta.remove(); return ok;
}

function rcBody(p, days) {
  const lab = PT_LABEL[days] || `Last ${days} days`;
  if (!p.count) return `<div class="card empty rc-empty">${emptyIco('sessions')}<h2>Nothing played in the ${esc(lab.toLowerCase())}</h2>
    <p>${p.has_history ? 'Pick a longer stretch above to see your recap.' : 'Your recap fills in as you play: every session GameLogger records counts.'}</p></div>`;
  const top = p.games[0], heroArt = top ? rcArt(top.art) : '', x = rcHrs(p.hours), pers = rcPersona(p);
  const pv = p.prev, before = days === 365 ? 'the year before' : days === 7 ? 'the week before' : `the ${days} days before`;
  let vs = '';
  if (pv && pv.hours != null) {
    const dh = p.hours - pv.hours;
    vs = Math.abs(dh) < 0.05 ? `<span class="delta">the same as ${before}</span>` : `<span class="delta ${dh > 0 ? 'better' : 'worse'}">${dh > 0 ? '▲' : '▼'} ${ptHoursText(Math.abs(dh))}</span> on ${before}`;
  }
  const perDay = p.days_played ? p.hours / p.days_played : 0;
  const st = p.streak || {}, c = p.cost;
  const artOf = (key) => { const g = p.games.find(z => z.key === key) || (G.games || []).find(z => z.key === key); return g ? rcArt(g.art) : ''; };
  // highlights
  const hl = [];
  if (p.longest) hl.push(rcHl('long', 'Longest session', fmtDur(p.longest.duration_s), `${esc(p.longest.game)}, ${fmtDay(p.longest.start_ts)}`, `#/session/${encodeURIComponent(p.longest.id)}`, 'var(--s1)', artOf(p.longest.game_key)));
  if (p.smoothest) hl.push(rcHl('wave', 'Smoothest', `<span style="color:${GRADE_C[p.smoothest.grade]}">${fmt(p.smoothest.score)}</span><small>/100</small>`, `${esc(p.smoothest.game)}, ${fmtDay(p.smoothest.start_ts)}`, `#/session/${encodeURIComponent(p.smoothest.id)}`, 'var(--good)', artOf(p.smoothest.game_key)));
  if (p.roughest && (!p.smoothest || p.roughest.id !== p.smoothest.id)) hl.push(rcHl('rough', 'Roughest', `<span style="color:${GRADE_C[p.roughest.grade]}">${fmt(p.roughest.score)}</span><small>/100</small>`, `${esc(p.roughest.game)}, ${fmtDay(p.roughest.start_ts)}`, `#/session/${encodeURIComponent(p.roughest.id)}`, 'var(--critical)', artOf(p.roughest.game_key)));
  if (p.busiest && p.days_played > 1) hl.push(rcHl('cal', 'Busiest day', ptHoursText(p.busiest.hours), `${ptDate(p.busiest.date, { weekday: 'long', day: 'numeric', month: 'short' })}, ${ptPlural(p.busiest.sessions, 'session')}`, '#/sessions', 'var(--s4)', ''));
  // stability
  const crashTxt = !p.crashes && !p.whea ? (p.mod_crashes ? `${fmt(p.mod_crashes)} in mods, which don't count against your PC` : 'No crashes, driver resets or WHEA errors.')
    : [p.driver_resets ? ptPlural(p.driver_resets, 'driver reset') : '', p.mod_crashes ? `${fmt(p.mod_crashes)} more in mods` : '', p.whea ? ptPlural(p.whea, 'WHEA error') : ''].filter(Boolean).join(', ');
  const clean = !p.crashes && !p.whea;
  return `
    <section class="rc-hero">
      <div class="rc-hero-art"${heroArt ? ` style="background-image:url('${esc(heroArt)}')"` : ''}></div>
      <div class="rc-hero-in">
        <div class="rc-k">You played</div>
        <div class="rc-big"><span class="n tnum" data-roll="${x.v}" data-dec="${x.dec}">${fmt(x.v, x.dec)}</span><span class="u">${x.unit}</span></div>
        <div class="rc-line">across <b>${ptPlural(p.count, 'session')}</b> on <b>${ptPlural(p.days_played, 'day')}</b>${days ? ` of ${fmt(p.span_days)}` : ''}${perDay ? `, about ${ptHoursText(perDay)} on the days you played` : ''}.${vs ? ` ${vs}.` : ''}</div>
        <div class="rc-chips">
          ${top ? `<a class="rc-chip" href="#/game/${encodeURIComponent(top.key)}">${RC_I.pad}<span>Most played <b>${esc(top.name)}</b></span></a>` : ''}
          <span class="rc-chip">${RC_I.clock}<span><b>${esc(pers.name)}</b></span></span>
          ${st.best ? `<span class="rc-chip">${RC_I.flame}<span>Best streak <b>${ptPlural(st.best, 'day')}</b></span></span>` : ''}
          ${p.records ? `<span class="rc-chip pb">${RC_I.trophy}<span><b>${ptPlural(p.records, 'personal best')}</b></span></span>` : ''}
        </div>
      </div>
    </section>
    <div class="sec">
      <div class="sec-h"><h2>Your top games</h2><span class="muted">by time played</span></div>
      ${rcPodium(p.games, p.hours)}${rcRest(p.games, p.hours)}
    </div>
    <div class="sec grid rc-when">
      <div class="card rc-clock-card"><div class="sec-h"><h2>When you play</h2><span class="muted">by hour of the day</span></div>
        <div class="rc-clock-wrap">${rcClock((p.when || {}).by_hour || new Array(24).fill(0), (p.when || {}).habit)}
          <div class="rc-clock-mid"><div class="t">${esc(pers.name)}</div>${(p.when || {}).habit && (p.when.habit.hours <= 12) ? `<div class="s tnum">${ptHH(p.when.habit.start)}–${ptHH(p.when.habit.start + p.when.habit.hours)}</div>` : ''}</div></div>
        <p class="small ink2 rc-wtxt">${esc(pers.line)}${pers.tags.length ? ` ${pers.tags.map(t => `<span class="chip">${esc(t)}</span>`).join(' ')}` : ''}</p></div>
      <div class="card rc-week-card"><div class="sec-h"><h2>Your week</h2><span class="muted">hours by day</span></div>
        ${rcWeek(p) || '<p class="muted">Needs a week or more of history.</p>'}
        <div class="rc-streak">
          <span class="fl${st.current >= 2 ? ' lit' : ''}">${RC_I.flame}</span>
          <div><div class="v tnum">${fmt(st.current || 0)} <small>day${st.current === 1 ? '' : 's'} in a row</small></div>
            <div class="s">${st.current >= 2 && st.since ? `since ${ptDate(st.since, { weekday: 'short', day: 'numeric', month: 'short' })}` : st.current === 1 ? (st.today ? 'you played today' : 'you played yesterday') : 'no streak right now'}${st.best > (st.current || 0) ? ` · best ${ptPlural(st.best, 'day')}` : ''}</div></div>
        </div></div>
    </div>
    ${hl.length ? `<div class="sec"><div class="sec-h"><h2>Highlights</h2><span class="muted">click one to open it</span></div><div class="rc-hls">${hl.join('')}</div></div>` : ''}
    <div class="sec grid rc-ran">
      <div class="card rc-score"><div class="sec-h"><h2>How it all ran</h2><span class="muted">weighted by time played</span></div>
        <div class="rc-score-in">${ringGauge({ value: p.score, max: 100, size: 'lg', color: GRADE_C[p.grade] || 'var(--s1)', sub: p.grade || '', subColor: GRADE_C[p.grade] || '', roll: true })}
          <div class="rc-mix">${p.score != null ? ptMix(p.mix) : '<span class="muted">No frame data in this stretch.</span>'}</div></div></div>
      <div class="card rc-stab" style="--kc:${clean ? 'var(--good)' : 'var(--critical)'}"><div class="sec-h"><h2>Stability</h2><span class="muted">crashes and hardware errors</span></div>
        <div class="rc-stab-in"><span class="kpi-i big">${RC_I.shield}</span>
          <div><div class="v">${clean ? '<span class="ok">Rock solid</span>' : `<span class="bad tnum">${fmt(p.crashes || 0)}</span> <small>crash${p.crashes === 1 ? '' : 'es'}</small>`}</div>
          <div class="s">${esc(crashTxt)}</div>${p.last_crash && !clean ? `<a class="small" href="#/session/${encodeURIComponent(p.last_crash.id)}">Newest: ${esc(CRASH[p.last_crash.crash] || 'crash')} in ${esc(p.last_crash.game)}, ${fmtDay(p.last_crash.start_ts)}</a>` : ''}</div></div></div>
      <div class="card rc-pbs" style="--kc:var(--pb)"><div class="sec-h"><h2>Personal bests</h2><span class="muted">new records set</span></div>
        <div class="rc-stab-in"><span class="kpi-i big">${RC_I.trophy}</span>
          <div><div class="v tnum" data-roll="${p.records || 0}" data-dec="0">${fmt(p.records || 0)}</div>
          <div class="s">${p.last_record ? `Newest: best ${esc(p.last_record.label)} in ${esc(p.last_record.game)}${p.last_record.value != null ? ` (<span class="delta pb">${fmt(p.last_record.value)}</span>)` : ''}` : 'None in this stretch yet.'}</div>
          ${p.last_record && p.last_record.id ? `<a class="small" href="#/session/${encodeURIComponent(p.last_record.id)}">Open that session</a>` : ''}</div></div></div>
      <div class="card rc-cost" style="--kc:var(--warning)"><div class="sec-h"><h2>Electricity ${info(TIPS.pcpower)}</h2><span class="muted">the whole PC, from the wall</span></div>
        <div class="rc-stab-in"><span class="kpi-i big">${RC_I.bolt}</span>
          <div><div class="v tnum">${c ? fmtMoney(c.pence) : '–'}</div>
          <div class="s">${c ? `${fmt(c.kwh, c.kwh < 10 ? 2 : 1)} kWh at ${fmtRate(c.pence_ph)} an hour, ${fmt(c.avg_w)} W on average` : 'Needs GPU power in the HWiNFO log.'}</div></div></div></div>
    </div>`;
}

PAGES.recap = async function (arg) {
  const play = /(^|\/)play$/.test(arg || '');             // #/recap/30/play opens straight into the slides
  if (play) arg = String(arg).replace(/\/?play$/, '');
  let days = rcDays(arg);
  const p = await api('/api/playtime?days=' + days);
  if (G.page !== 'recap') return;
  const range = (q, d) => {
    if (!d) return q.from_ts ? `since ${dt(q.from_ts, { day: 'numeric', month: 'short', year: 'numeric' })}` : '';
    const yr = new Date(q.from_ts * 1000).getFullYear() !== new Date(q.to_ts * 1000).getFullYear();   // a year back: say which year
    const f = ts => dt(ts, { day: 'numeric', month: 'short', ...(yr ? { year: 'numeric' } : {}) });
    return `${f(q.from_ts)} to ${f(q.to_ts)}`;
  };
  $app.innerHTML = `<div class="topline rc-top"><div><div class="eyebrow" id="rcEye">Recap · ${esc(range(p, days))}</div>
      <h1 id="rcH1" data-doc-title="Recap">${esc(RC_TITLE[days])}</h1></div>
    <div class="toolbar"><div class="seg" id="rcSeg" role="group" aria-label="Period">${RC_PERIODS.map(([n, l]) => `<button type="button" data-days="${n}" aria-pressed="${n === days}">${l}</button>`).join('')}</div>
      <button class="btn primary rc-play" id="rcPlay" title="Your recap as full-screen slides">${RC_I.play}Play</button>
      <button class="btn" id="rcCopy" title="Copy a short text summary to paste anywhere">${RC_I.copy}Copy summary</button>
      ${window.Share ? `<button class="btn" id="rcShare" title="A picture of this recap to save or share">${RC_I.img}Share card</button>` : ''}</div></div>
    <div id="rcBody">${rcBody(p, days)}</div>`;
  let cur = p;
  if (window.FX) FX.tintFrom(p.games[0] ? rcArt(p.games[0].art) : '', p.games[0] ? p.games[0].key : '');
  const seg = document.getElementById('rcSeg');
  syncPill(seg, seg.querySelector('[aria-pressed="true"]'), true);
  document.getElementById('rcCopy').onclick = async () => rcCopied(await rcCopy(rcText(cur, days)));
  document.getElementById('rcPlay').onclick = () => { if (!cur.count) { toast('Nothing played in this stretch yet', 3000); return; } rcStory(cur, days, range(cur, days)); };
  if (play) {
    history.replaceState(null, '', '#/recap/' + days); G.pageArg = String(days);
    if (cur.count) setTimeout(() => { if (G.page === 'recap' && !document.querySelector('.rcs')) rcStory(cur, days, range(cur, days)); }, 280);
    else toast('Nothing played in this stretch yet', 3000);
  }
  const shareBtn = document.getElementById('rcShare');
  if (shareBtn) shareBtn.onclick = () => { if (!cur.count) { toast('Nothing played in this stretch yet', 3000); return; } Share.recap(rcCard(cur, days, range(cur, days))); };
  let tok = 0;
  seg.querySelectorAll('button').forEach(b => b.onclick = async () => {
    const n = +b.dataset.days; if (n === days) return;
    seg.querySelectorAll('button').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
    syncPill(seg, b);
    try { localStorage.setItem('gl.rcDays', String(n)); } catch (e) { }
    const my = ++tok;
    let q; try { q = await api('/api/playtime?days=' + n); } catch (e) { toast(e.message, 4000); return; }
    if (my !== tok || G.page !== 'recap') return;
    days = n; cur = q; G.pageArg = String(n);
    history.replaceState(null, '', '#/recap/' + n);
    const swap = () => {
      document.getElementById('rcBody').innerHTML = rcBody(q, n);
      document.getElementById('rcH1').textContent = RC_TITLE[n];
      document.getElementById('rcEye').textContent = `Recap · ${range(q, n)}`;
      rollNumbers(document.getElementById('rcBody'));
      if (window.FX) { FX.decorate(document.getElementById('rcBody')); FX.tintFrom(q.games[0] ? rcArt(q.games[0].art) : '', q.games[0] ? q.games[0].key : ''); }
    };
    if (document.startViewTransition && window.FX && FX.rich()) { const vt = document.startViewTransition(swap); vt.ready.catch(() => { }); vt.finished.catch(() => { }); } else swap();
  });
};

// ---------------------------------------------------------------- story mode: the recap as full-screen slides
// Opened from the Play button. Tap the right of the screen (or press the right arrow / space) for the next slide, the left
// for the one before, Esc to close. With full motion each slide moves on by itself after a few seconds; holding the
// pointer down pauses it, and nothing here runs once it's closed.
const RCS_MS = 6500;
function rcSlides(p, days, rangeTxt) {
  const S = [], top = p.games[0], x = rcHrs(p.hours), pers = rcPersona(p), st = p.streak || {}, w = p.when || {};
  const artOf = (key) => { const g = p.games.find(z => z.key === key) || (G.games || []).find(z => z.key === key); return g ? heroArt(g.art) : ''; };
  const pv = p.prev, before = days === 365 ? 'the year before' : days === 7 ? 'the week before' : `the ${days} days before`;
  let vs = '';
  if (days && pv && pv.hours != null) {
    const dh = p.hours - pv.hours;
    vs = Math.abs(dh) < 0.05 ? `The same as ${before}.` : `That's <b class="${dh > 0 ? 'up' : 'down'}">${ptHoursText(Math.abs(dh))} ${dh > 0 ? 'more' : 'less'}</b> than ${before}.`;
  }
  S.push({ cls: 'intro', html: `<div class="rcs-logo"><img src="/assets/icon-192.png" alt=""></div><div class="rcs-k">${esc(rangeTxt)}</div>
    <h2 class="rcs-h">${esc(RC_TITLE[days])}</h2><p class="rcs-p">Tap, or press the right arrow, to go through it.</p>` });
  S.push({ cls: 'hours', html: `<div class="rcs-k">You played</div>
    <div class="rcs-big"><b class="tnum" data-roll="${x.v}" data-dec="${x.dec}">${fmt(x.v, x.dec)}</b><span>${x.unit}</span></div>
    <p class="rcs-p">across <b>${ptPlural(p.count, 'session')}</b> on <b>${ptPlural(p.days_played, 'day')}</b>${days ? ` out of ${fmt(p.span_days)}` : ''}.</p>${vs ? `<p class="rcs-p sm">${vs}</p>` : ''}` });
  if (top) {
    const share = p.hours ? top.hours / p.hours * 100 : 0;
    S.push({ cls: 'top', art: heroArt(top.art), html: `<div class="rcs-k">Your most played</div><h2 class="rcs-h">${esc(top.name)}</h2>
      <p class="rcs-p"><b>${ptHoursText(top.hours)}</b> over ${ptPlural(top.sessions, 'session')}, ${fmt(share)}% of all your play.</p>
      ${top.grade ? `<p class="rcs-p sm">It ran <b style="color:${GRADE_C[top.grade]}">${esc(top.grade.toLowerCase())}</b>${top.avg_fps ? `, ${fmt(top.avg_fps)} fps on average` : ''}.</p>` : ''}` });
  }
  if (p.games.length > 1) S.push({ cls: 'podium', html:`<div class="rcs-k">Your top ${Math.min(3, p.games.length)}</div>
    <div class="rcs-pod">${p.games.slice(0, 3).map((g, i) => { const a = (g.art || {}).header; return `<div class="rcs-pc" style="--i:${i};--medal:${RC_MEDAL[i]}">
      <div class="art" style="${a ? `background-image:url('${esc(a)}')` : `background:${phBg(g.key)}`}"></div><span class="rk">${i + 1}</span>
      <b title="${esc(g.name)}">${esc(g.name)}</b><span class="tnum">${ptHoursText(g.hours)}</span></div>`; }).join('')}</div>` });
  if ((w.by_hour || []).some(v => v > 0)) S.push({ cls: 'when', html: `<div class="rcs-k">When you play</div><h2 class="rcs-h">${esc(pers.name)}</h2>
    <div class="rcs-clock">${rcClock(w.by_hour, w.habit)}</div><p class="rcs-p sm">${esc(pers.line)}</p>` });
  if (p.score != null) S.push({ cls: 'score', html: `<div class="rcs-k">How it all ran</div>
    <div class="rcs-ring">${ringGauge({ value: p.score, max: 100, size: 'lg', color: GRADE_C[p.grade] || 'var(--s1)', sub: p.grade || '', subColor: GRADE_C[p.grade] || '', roll: true })}</div>
    <p class="rcs-p sm">Smoothness out of 100, weighted by time played.</p>` });
  if (p.longest) S.push({ cls: 'long', art: artOf(p.longest.game_key), html: `<div class="rcs-k">Your longest sitting</div>
    <div class="rcs-big md"><b>${esc(fmtDur(p.longest.duration_s))}</b></div><p class="rcs-p"><b>${esc(p.longest.game)}</b>, ${esc(fmtDay(p.longest.start_ts))}.</p>` });
  if (p.smoothest) S.push({ cls: 'smooth', art: artOf(p.smoothest.game_key), html: `<div class="rcs-k">Your smoothest session</div>
    <div class="rcs-big md"><b style="color:${GRADE_C[p.smoothest.grade] || 'var(--good)'}" data-roll="${p.smoothest.score}" data-dec="0">${fmt(p.smoothest.score)}</b><span>/100</span></div>
    <p class="rcs-p"><b>${esc(p.smoothest.game)}</b>, ${esc(fmtDay(p.smoothest.start_ts))}.</p>` });
  if (st.best >= 2 || p.records) S.push({ cls: 'streak', html: `<div class="rcs-duo">
    ${st.best >= 2 ? `<div><span class="rcs-ico fl">${RC_I.flame}</span><div class="rcs-big md"><b data-roll="${st.best}" data-dec="0">${fmt(st.best)}</b><span>days</span></div><p class="rcs-p sm">in a row, your best run${st.current >= 2 ? `. You're on ${fmt(st.current)} right now` : ''}.</p></div>` : ''}
    ${p.records ? `<div><span class="rcs-ico pb">${RC_I.trophy}</span><div class="rcs-big md"><b data-roll="${p.records}" data-dec="0">${fmt(p.records)}</b><span>${p.records === 1 ? 'record' : 'records'}</span></div><p class="rcs-p sm">personal bests set${p.last_record ? `, the newest in ${esc(p.last_record.game)}` : ''}.</p></div>` : ''}</div>` });
  const clean = !p.crashes && !p.whea;
  S.push({ cls: clean ? 'stab ok' : 'stab bad', html: `<span class="rcs-ico sh">${clean ? RC_I.shield : RC_I.shieldx}</span><div class="rcs-k">Stability</div>
    <h2 class="rcs-h">${clean ? 'Rock solid' : `${fmt(p.crashes || 0)} crash${p.crashes === 1 ? '' : 'es'}`}</h2>
    <p class="rcs-p sm">${clean ? (p.mod_crashes ? `Not one crash your PC caused. ${fmt(p.mod_crashes)} came from mods, which don't count.` : 'No crashes, no driver resets, no hardware errors.') : [p.driver_resets ? ptPlural(p.driver_resets, 'driver reset') : '', p.whea ? ptPlural(p.whea, 'WHEA error') : ''].filter(Boolean).join(', ') || 'Open Health for the details.'}</p>` });
  S.push({ cls: 'outro', html: `<div class="rcs-k">That was</div><h2 class="rcs-h">${esc(days ? RC_TITLE[days].replace(/^Your/, 'your') : 'everything so far')}</h2>
    <div class="rcs-acts">${window.Share ? `<button type="button" class="btn primary" data-rcs="share">${RC_I.img}Share card</button>` : ''}
      <button type="button" class="btn" data-rcs="copy">${RC_I.copy}Copy summary</button><button type="button" class="btn" data-rcs="again">Watch again</button></div>` });
  return S;
}

function rcStory(p, days, rangeTxt) {
  if (document.querySelector('.rcs') || !p.count) return;
  const S = rcSlides(p, days, rangeTxt), back = document.activeElement;
  const auto = !!(window.FX && FX.motion() === 'full');
  const el = document.createElement('div');
  el.className = 'rcs' + (auto ? ' auto' : '');
  el.setAttribute('role', 'dialog'); el.setAttribute('aria-modal', 'true'); el.setAttribute('aria-label', RC_TITLE[days]);
  el.style.setProperty('--rcs-ms', RCS_MS + 'ms');
  el.innerHTML = `<div class="rcs-bg"></div><div class="rcs-bars" aria-hidden="true">${S.map(() => '<i><b></b></i>').join('')}</div>
    <button type="button" class="rcs-x" aria-label="Close"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button>
    <button type="button" class="rcs-nav prev" aria-label="Previous slide"></button><button type="button" class="rcs-nav next" aria-label="Next slide"></button>
    <div class="rcs-stage" aria-live="polite"></div>`;
  document.body.append(el);
  document.documentElement.classList.add('rcs-open');
  const stage = el.querySelector('.rcs-stage'), bars = [...el.querySelectorAll('.rcs-bars i')];
  const top = p.games[0];
  if (top && window.FX) FX.artColor(heroArt(top.art) || (top.art || {}).header || '').then(c => { if (c) el.style.setProperty('--rcs-c', c); }).catch(() => { });
  let i = -1;
  const show = (n) => {
    if (n < 0 || n >= S.length || n === i) return;
    i = n;
    const s = S[i];
    stage.innerHTML = `<section class="rcs-s rcs-${s.cls}">${s.art ? `<div class="rcs-art" style="background-image:url('${esc(s.art)}')"></div>` : ''}<div class="rcs-in">${s.html}</div></section>`;
    bars.forEach((b, k) => { b.className = k < i ? 'done' : k === i ? 'cur' : ''; });
    void bars[i].offsetWidth;                  // restart the fill on the current bar
    rollNumbers(stage);
    el.classList.toggle('last', i === S.length - 1);
    const acts = stage.querySelector('.rcs-acts');
    if (acts) acts.addEventListener('click', async (e) => {
      const b = e.target.closest('[data-rcs]'); if (!b) return;
      if (b.dataset.rcs === 'share') Share.recap(rcCard(p, days, rangeTxt));
      else if (b.dataset.rcs === 'copy') rcCopied(await rcCopy(rcText(p, days)));
      else if (b.dataset.rcs === 'again') { i = -1; show(0); }
    });
  };
  const close = () => {
    document.removeEventListener('keydown', onKey, true);
    document.documentElement.classList.remove('rcs-open');
    el.classList.add('out');
    setTimeout(() => el.remove(), window.FX && FX.motion() !== 'off' ? 260 : 0);
    if (back && back.focus) back.focus();
  };
  const onKey = (e) => {
    if (document.querySelector('.modal')) return;          // the share card's own popup is on top
    if (e.key === 'Escape') { e.preventDefault(); close(); }
    else if (e.key === 'ArrowRight' || e.key === ' ' || e.key === 'PageDown') { e.preventDefault(); show(i + 1); }
    else if (e.key === 'ArrowLeft' || e.key === 'PageUp') { e.preventDefault(); show(i - 1); }
    else if (e.key === 'Home') { e.preventDefault(); show(0); }
    else if (e.key === 'End') { e.preventDefault(); show(S.length - 1); }
  };
  document.addEventListener('keydown', onKey, true);
  el.querySelector('.rcs-x').onclick = close;
  // a tap moves on; pressing and holding pauses the timer instead (and the release then doesn't count as a tap)
  let downAt = 0, holdT = 0;
  el.querySelectorAll('.rcs-nav').forEach(b => {
    b.addEventListener('pointerdown', () => { downAt = Date.now(); clearTimeout(holdT); holdT = setTimeout(() => el.classList.add('held'), 220); });
    b.addEventListener('click', () => { if (downAt && Date.now() - downAt > 350) { downAt = 0; return; } downAt = 0; show(i + (b.classList.contains('prev') ? -1 : 1)); });
  });
  ['pointerup', 'pointercancel', 'pointerleave'].forEach(t => el.addEventListener(t, () => { clearTimeout(holdT); el.classList.remove('held'); }));
  // the bar filling up is the timer: when it's full, on to the next slide (full motion only)
  if (auto) el.querySelector('.rcs-bars').addEventListener('animationend', (e) => { if (e.target.parentElement === bars[i] && i < S.length - 1) show(i + 1); });
  show(0);
  el.querySelector('.rcs-x').focus({ preventScroll: true });
}