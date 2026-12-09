// GameLogger dashboard - play time on the Sessions page: the calendar, and beside it a summary of a period or of the
// day you click (stats.playtime on the server). Click a day to see it, click it again (or Back) for the period.

const PT_LABEL = { 7: 'Last 7 days', 30: 'Last 30 days', 90: 'Last 90 days', 365: 'Last year', 0: 'All time' };
const PT_SEG = [[7, '7 days'], [30, '30 days'], [90, '90 days'], [365, 'Year'], [0, 'All time']];
const PT_PAL = ['--s1', '--s2', '--s3', '--s4', '--pb'];
const PT_MIX = [['Excellent', 'var(--good)'], ['Good', 'color-mix(in srgb, var(--good) 45%, var(--panel-3))'],
  ['Fair', 'var(--warning)'], ['Rough', 'var(--critical)']];
const PT = { day: null };                 // the day picked on the calendar; kept while the page refreshes itself
window.addEventListener('hashchange', () => { PT.day = null; });

const ptHours = (h) => { if (h == null) return ['–', '']; const m = h * 60; return m < 59.5 ? [fmt(Math.max(m, m > 0 ? 1 : 0)), 'min'] : [fmt(h, h < 100 ? 1 : 0), 'h']; };
const ptHoursText = (h) => ptHours(h).join(' ');
const ptHH = (h) => `${String(h % 24).padStart(2, '0')}:00`;
const ptDate = (iso, o) => new Date(iso + 'T12:00').toLocaleDateString('en-GB', o);
const ptPlural = (n, word) => `${fmt(n)} ${word}${n === 1 ? '' : 's'}`;
const PT_CHEV = { prev: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3.5L5.5 8l4.5 4.5"/></svg>', next: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3.5L10.5 8 6 12.5"/></svg>' };

// a game keeps its colour wherever it shows up here: your five most played get one each, others borrow a free one
function ptColours(games, pref) {
  const used = new Set(), out = {};
  games.forEach(g => { const p = pref[g.key]; if (p != null && !used.has(p)) { out[g.key] = PT_PAL[p]; used.add(p); } });
  games.forEach(g => {
    if (out[g.key]) return;
    const free = PT_PAL.findIndex((_, i) => !used.has(i));
    if (free >= 0) { out[g.key] = PT_PAL[free]; used.add(free); } else out[g.key] = '--ink-3';
  });
  return out;
}

// ---------------------------------------------------------------- the calendar (one square per day)
function calendarCard(days) {
  const keys = Object.keys(days || {});
  if (!keys.length) return '';
  const end = new Date(); end.setHours(12, 0, 0, 0);
  // grows with your history: about four months to begin with, a full year once there is one
  const first = new Date(keys.sort()[0] + 'T12:00'), weeks = Math.max(18, Math.min(53, Math.ceil((end - first) / 6048e5) + 2));
  const start = new Date(end); start.setDate(start.getDate() - 7 * (weeks - 1) - ((end.getDay() + 6) % 7));
  const maxH = Math.max(0.5, ...keys.map(k => days[k].hours));
  const lvl = h => !h ? 0 : h < maxH * 0.15 ? 1 : h < maxH * 0.35 ? 2 : h < maxH * 0.6 ? 3 : 4;
  const cols = [], months = [];
  for (let d = new Date(start), w = 0; d <= end; w++) {
    const col = [];
    for (let i = 0; i < 7; i++, d.setDate(d.getDate() + 1)) {
      if (d > end) { col.push('<i class="c pad"></i>'); continue; }
      const k = isoDay(d.getTime() / 1000), e = days[k];
      if (d.getDate() === 1) months.push([w, d.toLocaleDateString('en-GB', { month: 'short' })]);
      const title = `${d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })}: ${e ? `${ptHoursText(e.hours)}, ${ptPlural(e.sessions, 'session')} (${e.games.join(', ')})${e.crashes ? `, ${e.crashes} crash${e.crashes > 1 ? 'es' : ''}` : ''}${e.records ? `, ${ptPlural(e.records, 'personal best')}` : ''}` : 'no games'}`;
      col.push(`<i class="c l${lvl(e && e.hours)}${e && e.crashes ? ' crash' : ''}${e && e.records ? ' pb' : ''}" ${e ? `data-day="${k}" tabindex="0" role="button" aria-label="${esc(title)}"` : ''} title="${esc(title)}"></i>`);
    }
    cols.push(`<div class="cw">${col.join('')}</div>`);
  }
  const total = keys.reduce((a, k) => a + days[k].hours, 0);
  return `<div class="card sec pt-card" style="margin-top:0"><div class="pt" id="pt">
    <div class="pt-cal">
      <div class="sec-h"><h2>${weeks >= 52 ? 'Your year' : 'Your play time'}</h2></div>
      <div class="cal-wrap"><div class="cal-m">${months.map(([w, m]) => `<span style="grid-column:${w + 1}">${esc(m)}</span>`).join('')}</div><div class="cal">${cols.join('')}</div></div>
      <div class="cal-key small muted"><span>Less</span>${[0, 1, 2, 3, 4].map(l => `<i class="c l${l}"></i>`).join('')}<span>More</span><span class="sp"></span><i class="c l2 crash"></i><span>crash</span><i class="c l2 pb"></i><span>personal best</span></div>
      <div class="small muted pt-fill" style="margin-top:8px">${ptHoursText(total)} over ${ptPlural(keys.length, 'day')} on record. Click a day for its summary, and again to go back.</div>
      <div class="pt-when pt-fill" id="ptWhen"></div>
    </div>
    <div class="pt-sum" id="ptSum" aria-busy="true"><p class="muted">Adding up your play time</p></div>
  </div></div>`;
}

// ---------------------------------------------------------------- small pieces
const ptFig = (label, value, unit, sub, tip) => `<div class="pt-fig"><div class="l">${esc(label)}${tip ? info(tip) : ''}</div>
  <div class="v">${value}${unit ? `<small>${unit}</small>` : ''}</div>${sub ? `<div class="d">${sub}</div>` : ''}</div>`;

// how the play time split between Excellent, Good, Fair and Rough sessions
function ptMix(mix) {
  if (!mix) return '';
  const parts = PT_MIX.filter(([g]) => mix[g] >= 0.5);
  // whole percentages that still add up to 100 (largest remainder), so the words never say 55% and 46%
  const whole = {}; let left = 100;
  parts.forEach(([g]) => { whole[g] = Math.floor(mix[g]); left -= whole[g]; });
  parts.slice().sort((a, b) => (mix[b[0]] % 1) - (mix[a[0]] % 1)).slice(0, Math.max(0, left)).forEach(([g]) => { whole[g]++; });
  const top = parts.slice().sort((a, b) => mix[b[0]] - mix[a[0]]).slice(0, 2).map(([g]) => `${whole[g]}% ${g}`).join(', ');
  return `<span class="pt-mix" role="img" aria-label="${esc(top)}">${parts.map(([g, c]) => `<i style="width:${mix[g]}%;background:${c}" title="${g}: ${fmt(mix[g])}% of the play time"></i>`).join('')}</span><span>${esc(top)}</span>`;
}
const ptScoreFig = (score, grade, mix, tip, extra = '') => ptFig('Smoothness', score == null ? '–' : fmt(score),
  grade ? `<span style="color:${GRADE_C[grade]}">${esc(grade)}</span>` : '', score == null ? 'no frame data' : ptMix(mix) + (extra ? `<span>${esc(extra)}</span>` : ''), tip);

// one line of the highlights: a session, a day (opens it here) or just a fact
function ptHl(label, value, sub, link) {
  const inner = `<span class="l">${esc(label)}</span><span class="v">${value}</span><span class="s">${sub}</span>`;
  if (link && link.day) return `<button type="button" class="pt-hl" data-pday="${esc(link.day)}" title="Show this day">${inner}</button>`;
  if (link && link.href) return `<a class="pt-hl" href="${esc(link.href)}">${inner}</a>`;
  return `<div class="pt-hl">${inner}</div>`;
}
const ptSess = (x) => ({ href: `#/session/${encodeURIComponent(x.id)}` });
const ptReal = (c) => c && c !== 'interrupted' && c !== 'mod_crash';

// ---------------------------------------------------------------- a period: last 7/30/90 days, a year, everything
function ptPeriod(p, pref, days) {
  const lab = PT_LABEL[days] || `Last ${days} days`;
  const range = days ? `${fmtDay(p.from_ts)} to ${fmtDay(p.to_ts)}` : p.from_ts ? `since ${dt(p.from_ts, { day: 'numeric', month: 'short', year: 'numeric' })}` : '';
  const seg = `<div class="seg" role="group" aria-label="Period">${PT_SEG.map(([n, l]) => `<button type="button" data-days="${n}" aria-pressed="${n === days}">${l}</button>`).join('')}</div>`;
  const head = `<div class="pt-head"><div><h3 class="pt-title">${esc(lab)}</h3><div class="small muted">${esc(range)}</div></div>${seg}</div>`;
  if (!p.count) return head + `<div class="pt-empty"><p>Nothing played in the ${esc(lab.toLowerCase())}.</p>
    ${p.has_history ? `<button type="button" class="btn" data-days="0">Show all time</button>` : ''}</div>`;

  const pv = p.prev, before = days === 365 ? 'the year before' : `the ${days} days before`;
  let playedSub = `about ${ptHoursText(p.hours / Math.max(1, p.days_played))} on the days you played`;
  if (pv) {
    const dh = p.hours - pv.hours;
    playedSub = Math.abs(dh) < 0.05 ? `the same as ${before}` : `${dh > 0 ? '▲' : '▼'} ${ptHoursText(Math.abs(dh))} on ${before}`;
  }
  const [hv, hu] = ptHours(p.hours), c = p.cost;
  const figs = `<div class="pt-figs">
    ${ptFig('Played', hv, hu, playedSub)}
    ${ptFig('Sessions', fmt(p.count), '', `on ${fmt(p.days_played)} of ${ptPlural(p.span_days, 'day')}`)}
    ${ptFig('Electricity', c ? fmtMoney(c.pence) : '–', '', c ? `${fmt(c.kwh, c.kwh < 10 ? 2 : 1)} kWh, ${fmtRate(c.pence_ph)} an hour` : 'needs GPU power in the HWiNFO log', TIPS.pcpower)}
    ${ptScoreFig(p.score, p.grade, p.mix, 'Every session that counts towards your averages, weighted by how long you played it.')}
  </div>`;

  const col = ptColours(p.games, pref), top = p.games.slice(0, 6), maxH = Math.max(...top.map(g => g.hours), 1e-9);
  const games = top.map(g => `<a class="pt-game" href="#/game/${encodeURIComponent(g.key)}" title="${esc(g.name)}">${thumb(g.art, g.key, g.name)}
      <span class="nm">${esc(g.name)}</span><span class="hrs">${ptHoursText(g.hours)}</span>
      <span class="r2"><span class="bar"><i style="width:${(g.hours / maxH * 100).toFixed(1)}%;background:var(${col[g.key]})"></i></span>
        <span class="meta">${ptPlural(g.sessions, 'session')}${g.score != null ? `, smoothness <b style="color:${GRADE_C[g.grade]}">${fmt(g.score)}</b>` : ''}</span></span></a>`).join('')
    + (p.games.length > top.length ? `<div class="pt-more">and ${ptPlural(p.games.length - top.length, 'more game')}</div>` : '');

  const hl = [];
  if (p.longest) hl.push(ptHl('Longest session', fmtDur(p.longest.duration_s), `${fmtDay(p.longest.start_ts)}, ${esc(p.longest.game)}`, ptSess(p.longest)));
  if (p.smoothest) hl.push(ptHl('Smoothest', `<span style="color:${GRADE_C[p.smoothest.grade]}">${fmt(p.smoothest.score)}</span>`, `${fmtDay(p.smoothest.start_ts)}, ${esc(p.smoothest.game)}`, ptSess(p.smoothest)));
  if (p.roughest) hl.push(ptHl('Roughest', `<span style="color:${GRADE_C[p.roughest.grade]}">${fmt(p.roughest.score)}</span>`, `${fmtDay(p.roughest.start_ts)}, ${esc(p.roughest.game)}`, ptSess(p.roughest)));
  if (p.busiest && p.days_played > 1) hl.push(ptHl('Busiest day', ptHoursText(p.busiest.hours), `${ptDate(p.busiest.date, { weekday: 'short', day: 'numeric', month: 'short' })}, ${ptPlural(p.busiest.sessions, 'session')}`, { day: p.busiest.date }));
  const st = p.streak, longest = st.best > st.current ? `the longest here was ${ptPlural(st.best, 'day')}` : '';
  hl.push(ptHl('Days in a row', fmt(st.current), st.current >= 2 ? [`since ${ptDate(st.since, { weekday: 'short', day: 'numeric', month: 'short' })}`, longest].filter(Boolean).join('; ')
    : st.current === 1 ? [st.today ? 'you played today' : 'you played yesterday', longest].filter(Boolean).join('; ') : longest || 'none right now'));
  if (p.records && p.last_record) hl.push(ptHl('Personal bests', fmt(p.records), `newest: best ${esc(p.last_record.label)} in ${esc(p.last_record.game)}`, ptSess(p.last_record)));
  if (!p.crashes && !p.whea) hl.push(ptHl('Crashes', '<span class="ok">None</span>', p.mod_crashes ? `${fmt(p.mod_crashes)} in mods, which don't count` : 'no crashes, driver resets or WHEA errors'));
  else if (!p.crashes) hl.push(ptHl('Crashes', '0', `but ${ptPlural(p.whea, 'WHEA error')}`));
  else {
    const dr = p.driver_resets;
    const bits = [dr ? (dr === p.crashes ? (dr === 1 ? 'a driver reset' : 'all driver resets') : `${ptPlural(dr, 'driver reset')}`) : '',
      p.mod_crashes ? `${fmt(p.mod_crashes)} more in mods` : '', p.whea ? ptPlural(p.whea, 'WHEA error') : ''].filter(Boolean);
    hl.push(ptHl('Crashes', `<span class="bad">${fmt(p.crashes)}</span>`, esc(bits.join(', ') || `the newest in ${p.last_crash.game}`), p.last_crash ? ptSess(p.last_crash) : null));
  }

  return head + figs + `<div class="pt-cols"><div><h3 class="pt-sub">Games</h3>${games}</div><div><h3 class="pt-sub">Highlights</h3><div class="pt-hls">${hl.join('')}</div></div></div>`;
}

// ---------------------------------------------------------------- one day
function ptSessLabel(s) {
  return `${s.game}, ${fmtTime(s.start_ts)} to ${fmtTime(s.end_ts)}, ${fmtDur(s.duration_s)}${s.score != null ? `, smoothness ${fmt(s.score)} ${s.grade}` : ''}`;
}

// the day as a strip of sessions on a clock, each one coloured by its game with its smoothness grade underneath
function ptTimeline(d, col) {
  const S = d.sessions;
  if (!S.length) return '';
  const H = 3600;
  const a0 = new Date(S[0].start_ts * 1000); a0.setMinutes(0, 0, 0);
  const b0 = new Date(Math.max(...S.map(s => s.end_ts)) * 1000);
  if (b0.getMinutes() || b0.getSeconds()) { b0.setMinutes(0, 0, 0); b0.setHours(b0.getHours() + 1); }
  let a = a0.getTime() / 1000, b = b0.getTime() / 1000;
  while (b - a < 3 * H) { b += H; if (b - a < 3 * H) a -= H; }       // at least three hours across
  const span = b - a, X = t => ((t - a) / span * 100).toFixed(3);
  const step = span <= 8 * H ? H : span <= 16 * H ? 2 * H : 3 * H;
  const ticks = [];
  for (let t = a; t <= b + 1; t += step) ticks.push(t);
  const grid = ticks.slice(1, -1).map(t => `<i class="tl-tick" style="left:${X(t)}%"></i>`).join('');
  const axis = ticks.map((t, i) => `<span class="${i === 0 ? 'f' : i === ticks.length - 1 ? 'e' : ''}" style="left:${X(t)}%">${fmtTime(t)}</span>`).join('');
  const blocks = S.map((s, i) => {
    const w = Math.max(0.6, (s.end_ts - s.start_ts) / span * 100);
    return `<a class="tl-b${s.warmup ? ' wu' : ''}${s.excluded ? ' ex' : ''}" data-i="${i}" href="#/session/${encodeURIComponent(s.id)}"
      style="left:${X(s.start_ts)}%;width:${w.toFixed(3)}%;--c:var(${col[s.game_key] || '--ink-3'});--gc:${s.grade ? GRADE_C[s.grade] : 'transparent'}"
      aria-label="${esc(ptSessLabel(s))}"><span>${fmtDur(s.duration_s)}</span></a>`
      + (ptReal(s.crash) ? `<i class="tl-m crash" style="left:${X(s.end_ts)}%" title="${esc(CRASH[s.crash] || 'Crash')}"></i>` : '')
      + (s.records ? `<i class="tl-m pb" style="left:${X(s.start_ts)}%" title="Personal best"></i>` : '');
  }).join('');
  const legend = d.games.length > 1 ? `<div class="tl-key">${d.games.map(g => `<span><i class="sw" style="background:var(${col[g.key]})"></i>${esc(g.name)}</span>`).join('')}</div>` : '';
  return `<div class="tl"><div class="tl-track">${grid}${blocks}</div><div class="tl-axis">${axis}</div><div class="pt-tip" role="tooltip"></div></div>${legend}`;
}

function ptTip(s, col) {
  const flags = [ptReal(s.crash) ? `<span class="bad">${esc(CRASH[s.crash] || 'Crash')}</span>` : s.crash === 'mod_crash' ? 'Crashed in a mod' : '',
    s.records ? `<span style="color:var(--pb)">${ptPlural(s.records, 'personal best')}</span>` : '', s.whea ? `<span class="bad">${ptPlural(s.whea, 'WHEA error')}</span>` : '',
    s.warmup ? 'First session after an update (not in averages)' : '', s.excluded ? 'Left out of averages' : ''].filter(Boolean);
  return `<div class="h"><i class="sw" style="background:var(${col[s.game_key] || '--ink-3'})"></i>${esc(s.game)}</div>
    <div class="ink2">${fmtTime(s.start_ts)} to ${fmtTime(s.end_ts)}, ${fmtDur(s.duration_s)}</div>
    ${s.score != null ? `<div class="r">${led(s.score, s.grade, { size: 'sm', segments: 10 })}<b>${fmt(s.score)}</b><span style="color:${GRADE_C[s.grade]}">${esc(s.grade)}</span></div>` : ''}
    ${s.avg_fps ? `<div class="r"><span><b>${fmt(s.avg_fps)}</b> fps, 1% low <b>${fmt(s.p1_fps)}</b>${s.cap ? `, capped at ${s.cap}` : ''}${s.fg ? `, FG ${s.fg}x` : ''}</span></div>` : ''}
    <div class="r ink2">${s.cost_p != null ? `${fmtMoney(s.cost_p)} of electricity, ` : ''}${esc(s.profile)}</div>
    ${flags.length ? `<div class="r">${flags.join(', ')}</div>` : ''}`;
}

function ptDay(d, pref, backLabel, p) {
  const date = new Date(d.date + 'T12:00'), thisYear = date.getFullYear() === new Date().getFullYear();
  const title = date.toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', ...(thisYear ? {} : { year: 'numeric' }) });
  const nav = (dir, k) => `<button type="button" class="btn ghost pt-arrow" data-step="${dir}" ${k ? `data-pday="${esc(k)}"` : 'disabled'}
    aria-label="${dir === 'prev' ? 'Previous' : 'Next'} day you played" title="${k ? `${dir === 'prev' ? 'Previous' : 'Next'} day you played: ${ptDate(k, { weekday: 'short', day: 'numeric', month: 'short' })}` : `No ${dir === 'prev' ? 'earlier' : 'later'} days`}">${PT_CHEV[dir]}</button>`;
  const head = `<div class="pt-head"><div class="pt-daynav">${nav('prev', d.prev_day)}<div><h3 class="pt-title">${esc(title)}</h3>
      <div class="small muted">${d.count ? `${fmtTime(d.first_ts)} to ${fmtTime(d.last_ts)}. The list below shows this day.` : 'Nothing played on this day.'}</div></div>${nav('next', d.next_day)}</div>
    <button type="button" class="btn ghost" data-back>Back to ${esc(backLabel.toLowerCase())}</button></div>`;
  if (!d.count) return head;
  const col = ptColours(d.games, pref), [hv, hu] = ptHours(d.hours), c = d.cost;
  const longest = d.sessions.reduce((x, s) => (!x || s.duration_s > x.duration_s ? s : x), null);
  // against a usual day you played in the period picked (once there are a few days to go on)
  const per = (backLabel || '').toLowerCase(), usual = p && p.days_played >= 3 ? p.hours / p.days_played : null;
  const vsDay = usual == null ? '' : Math.abs(d.hours - usual) < Math.max(5 / 60, usual * 0.1) ? `about your usual day (${per})`
    : `${d.hours > usual ? 'more' : 'less'} than your usual ${ptHoursText(usual)} (${per})`;
  const vsSmooth = p && p.score != null && d.score != null && p.days_played >= 3 ? `your usual: ${fmt(p.score)}` : '';
  const figs = `<div class="pt-figs">
    ${ptFig('Played', hv, hu, [d.count > 1 ? `longest session ${fmtDur(longest.duration_s)}` : 'in one session', vsDay].filter(Boolean).map(x => `<span>${x}</span>`).join(''))}
    ${ptFig('Sessions', fmt(d.count), '', d.games.length === 1 ? esc(d.games[0].name) : `${fmt(d.games.length)} games`)}
    ${ptFig('Electricity', c ? fmtMoney(c.pence) : '–', '', c ? `${fmt(c.kwh, 2)} kWh, ${fmt(c.avg_w)} W on average` : 'needs GPU power in the HWiNFO log', TIPS.pcpower)}
    ${ptScoreFig(d.score, d.grade, d.mix, 'Every session this day, warm-ups included, weighted by how long you played it.', vsSmooth)}
  </div>`;
  const games = `<div class="tablewrap"><table class="pt-table"><thead><tr><th>Game</th><th class="n">Played</th><th class="n">Avg fps${info(TIPS.avg)}</th><th class="n">1% low${info(TIPS.p1)}</th><th>Smoothness${info(TIPS.score)}</th><th class="n">Cost</th></tr></thead><tbody>
    ${d.games.map(g => `<tr class="click" data-href="#/game/${encodeURIComponent(g.key)}"><td><span class="game"><i class="sw" style="background:var(${col[g.key]})"></i><span>${esc(g.name)}</span></span></td>
      <td class="n">${ptHoursText(g.hours)}</td><td class="n">${fmt(g.avg_fps)}</td><td class="n">${fmt(g.p1_fps)}</td>
      <td class="nw">${g.score != null ? `<b class="tnum" style="color:${GRADE_C[g.grade]}">${fmt(g.score)}</b> <span class="muted">${esc(g.grade)}</span>` : '–'}</td><td class="n">${g.pence != null ? fmtMoney(g.pence) : '–'}</td></tr>`).join('')}
    </tbody></table></div>`;
  const notes = d.notes.length ? d.notes.map(n => `<a class="pt-note" href="#/session/${encodeURIComponent(n.session_id)}">${ICON[n.level] || ICON.info}
      <span><b>${esc(n.title)}</b><span class="small muted">${esc(n.game)}, ${fmtTime(n.ts)}</span></span></a>`).join('')
      + (d.more_notes ? `<div class="pt-more">and ${fmt(d.more_notes)} more on the session pages</div>` : '')
    : `<div class="pt-note">${ICON.good}<span><b>Nothing to flag</b><span class="small muted">No crashes, warnings or hardware errors this day.</span></span></div>`;
  return head + figs + `<div class="pt-blk"><h3 class="pt-sub">Your day</h3>${ptTimeline(d, col)}</div>
    <div class="pt-blk"><h3 class="pt-sub">How each game ran</h3>${games}</div>
    <div class="pt-blk"><h3 class="pt-sub">Worth a look</h3><div class="pt-notes">${notes}</div></div>`;
}

// ---------------------------------------------------------------- when you play (under the calendar)
function ptWhen(p) {
  const w = p.when;
  if (!w || !p.count) return '';
  const max = Math.max(...w.by_hour);
  if (!(max > 0)) return '';
  const hb = w.habit, spread = hb && hb.hours > 12;
  const pk = h => hb && !spread && ((h - hb.start + 24) % 24) < hb.hours;
  const bars = w.by_hour.map((v, h) => `<i class="${!v ? 'z' : pk(h) ? 'pk' : ''}" style="height:${v ? Math.max(6, v / max * 100).toFixed(1) : 0}%" title="${ptHH(h)} to ${ptHH(h + 1)}: ${v ? ptHoursText(v) : 'nothing'}"></i>`).join('');
  const habit = !hb ? '' : spread ? 'Your play time is spread right through the day.' : `Half your play time is between ${ptHH(hb.start)} and ${ptHH(hb.start + hb.hours)}.`;
  // days of the week, once there are a couple of weeks to go on
  const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'], wd = w.by_weekday || [];
  const wmax = Math.max(0, ...wd), top = wd.indexOf(wmax), weekly = (p.covered_days || 0) >= 14 && wmax > 0;
  const wbars = weekly ? `<div class="wbars" role="img" aria-label="Play time by day of the week">${wd.map((v, i) => `<i class="${!v ? 'z' : i === top ? 'pk' : ''}" style="height:${v ? Math.max(6, v / wmax * 100).toFixed(1) : 0}%" title="${DAYS[i]}s: ${v ? ptHoursText(v) : 'nothing'}"></i>`).join('')}</div>
    <div class="wlab" aria-hidden="true">${DAYS.map(x => `<span>${x.slice(0, 3)}</span>`).join('')}</div>` : '';
  const busiest = weekly ? ` ${DAYS[top]}s are your busiest day.` : '';
  const wk = w.weekend_share != null && (p.covered_days || 0) >= 7 ? ` ${fmt(w.weekend_share)}% of it is at weekends.` : '';
  return `<h3 class="pt-sub">When you play <span class="muted">${esc((PT_LABEL[p.days] || '').toLowerCase())}</span></h3>
    <div class="hbars" role="img" aria-label="Play time by hour of the day. ${esc(habit)}">${bars}</div>
    <div class="hlab" aria-hidden="true"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>
    ${wbars}
    <p class="small ink2">${esc(habit + busiest + wk)}</p>`;
}

// ---------------------------------------------------------------- behaviour
// o.pref: game key -> colour index; o.onDay(day or null) picks a day on the page (calendar, table and this panel)
function initPlaytime(o) {
  const wrap = document.getElementById('pt'), sum = document.getElementById('ptSum'), when = document.getElementById('ptWhen');
  if (!sum) return { show() { }, reveal() { } };
  let days = 30;
  try { const v = localStorage.getItem('gl.ptDays'); if (v !== null && PT_LABEL[+v] !== undefined) days = +v; } catch (e) { }
  const cache = new Map();
  let token = 0, tl = null;
  const get = (q) => {
    if (!cache.has(q)) cache.set(q, api('/api/playtime?' + q).catch(e => { cache.delete(q); throw e; }));
    return cache.get(q);
  };
  // beside the calendar when there's room, under it when there isn't
  const lay = () => {
    const c = wrap.querySelector('.pt-cal');
    c.classList.remove('side');                   // measured at its natural size, so the answer can't feed back on itself
    const stacked = sum.offsetTop > c.offsetTop + 8;
    wrap.classList.toggle('stacked', stacked);
    // stacked, with room to spare beside a short calendar: "When you play" moves up next to it instead of under it
    if (stacked && when.childElementCount && wrap.clientWidth - c.offsetWidth >= 300) c.classList.add('side');
    fit();
  };
  // a session's length goes inside its block on the timeline only if it fits
  const fit = () => sum.querySelectorAll('.tl-b').forEach(b => { const s = b.firstElementChild; b.classList.toggle('tight', !!s && s.scrollWidth > b.clientWidth - 6); });
  new ResizeObserver(() => requestAnimationFrame(lay)).observe(wrap);

  async function show() {
    const my = ++token;
    sum.classList.add('busy'); sum.setAttribute('aria-busy', 'true');
    try {
      const [p, d] = await Promise.all([get('days=' + days), PT.day ? get('day=' + PT.day) : null]);
      if (my !== token || !sum.isConnected) return;
      when.innerHTML = ptWhen(p);
      tl = d ? { sessions: d.sessions, col: ptColours(d.games, o.pref) } : null;
      sum.innerHTML = d ? ptDay(d, o.pref, PT_LABEL[days], p) : ptPeriod(p, o.pref, days);
      sum.classList.remove('busy', 'in'); void sum.offsetWidth; sum.classList.add('in');
      sum.removeAttribute('aria-busy');
      bind(); lay();
      if (o.reveal && wrap.classList.contains('stacked')) {
        o.reveal = false;
        const r = sum.getBoundingClientRect();
        if (r.top > window.innerHeight - 120 || r.top < 0) sum.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
      }
    } catch (e) {
      if (my !== token) return;
      sum.classList.remove('busy'); sum.removeAttribute('aria-busy');
      sum.innerHTML = `<p class="muted">Couldn't add up your play time: ${esc(e.message)}</p>`;
    }
  }

  let prevSeg = null;
  function bind() {
    const segBox = sum.querySelector('.seg');
    if (segBox) {
      const act = segBox.querySelector('[aria-pressed="true"]');
      if (prevSeg && act && !REDUCED_MOTION()) {
        const pill = document.createElement('span'); pill.className = 'seg-pill'; pill.setAttribute('aria-hidden', 'true');
        pill.style.transition = 'none';
        pill.style.width = prevSeg.w + 'px'; pill.style.height = prevSeg.h + 'px';
        pill.style.transform = `translate(${prevSeg.x}px, ${prevSeg.y}px)`;
        segBox.prepend(pill);
        void pill.offsetWidth;
        pill.style.transition = '';
        syncPill(segBox, act, false);
      } else {
        syncPill(segBox, act, true);
      }
    }
    sum.querySelectorAll('[data-days]').forEach(b => b.onclick = () => {
      const sb = sum.querySelector('.seg'), cur = sb && sb.querySelector('[aria-pressed="true"]');
      if (sb && cur) {
        const br = sb.getBoundingClientRect(), cr = cur.getBoundingClientRect();
        prevSeg = { x: cr.left - br.left, y: cr.top - br.top, w: cr.width, h: cr.height };
      }
      days = +b.dataset.days;
      try { localStorage.setItem('gl.ptDays', String(days)); } catch (e) { }
      if (PT.day) o.onDay(null); else show();
    });
    sum.querySelectorAll('[data-pday]').forEach(b => b.onclick = () => step(b.dataset.pday, b.dataset.step));
    const back = sum.querySelector('[data-back]');
    if (back) back.onclick = () => o.onDay(null);
    bindRows(sum);
    const box = sum.querySelector('.tl'), tip = box && box.querySelector('.pt-tip');
    if (!box || !tl) return;
    const put = (b) => {
      const s = tl.sessions[+b.dataset.i]; if (!s) return;
      tip.innerHTML = ptTip(s, tl.col); tip.style.display = 'block';
      const r = b.getBoundingClientRect(), R = box.getBoundingClientRect(), w = tip.offsetWidth;
      const x = Math.min(R.width - w, Math.max(0, r.left - R.left + r.width / 2 - w / 2));
      tip.style.left = x + 'px'; tip.style.top = (r.top - R.top - tip.offsetHeight - 8) + 'px';
    };
    const hide = () => { tip.style.display = 'none'; };
    box.querySelectorAll('.tl-b').forEach(b => {
      b.addEventListener('mouseenter', () => put(b)); b.addEventListener('focus', () => put(b));
      b.addEventListener('mouseleave', hide); b.addEventListener('blur', hide);
    });
  }

  // open a day; when it came from the arrows, keep the keyboard focus on them once the new day is drawn
  function step(k, dir) {
    Promise.resolve(o.onDay(k)).then(() => {
      if (!dir) return;
      const n = sum.querySelector(`[data-step="${dir}"]`);
      (n && !n.disabled ? n : sum.querySelector(`[data-step="${dir === 'prev' ? 'next' : 'prev'}"]`) || sum.querySelector('[data-back]'))?.focus();
    });
  }
  // left and right arrows step through the days you played while one is open
  sum.addEventListener('keydown', e => {
    if (!PT.day || (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') || e.target.closest('input,select,textarea')) return;
    const dir = e.key === 'ArrowLeft' ? 'prev' : 'next', b = sum.querySelector(`[data-step="${dir}"]`);
    if (b && !b.disabled) { e.preventDefault(); step(b.dataset.pday, dir); }
  });
  return { show, reveal: (v) => { o.reveal = v; } };
}
