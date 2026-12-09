// GameLogger dashboard - Alarms: every alarm GameLogger or a Stability test has sounded, newest first (data/alarms*.jsonl).
const ALARM_KIND = {
  pin: ['critical', '12V pin current'], balance: ['serious', '12V pin balance'], temp: ['serious', 'Connector temperature'],
  whea: ['critical', 'WHEA hardware error'], custom: ['warning', 'Your sensor limit'], stability: ['critical', 'Stability test failed'],
};
const alarmKind = (a) => ALARM_KIND[a.kind] || ['warning', a.kind || 'Alarm'];
function alarmText(a) {
  if (a.msg) return a.msg;
  if (a.kind === 'balance') return `${a.where} averaged ${fmt(a.value, 1)}% ${a.side || 'off'} the average pin for ${a.for_s || '?'} s (limit ${a.limit}%)`;
  return `${a.where || ''} at ${fmt(a.value, a.unit === 'A' ? 2 : 1)} ${a.unit || ''} (limit ${a.limit} ${a.unit || ''})`;
}
function alarmLink(a) {
  if (a.source === 'stability' || a.kind === 'stability') return '#/sweep/stability';
  return a.session ? '#/session/' + encodeURIComponent(a.session) : '';
}
// the same alarm sounding again and again (same kind, sensor and game, each within 4 h of the last) is one row
function alarmGroups(list) {
  const out = [];
  for (const a of list) {
    const key = [a.kind, a.rule || '', a.where || '', a.session || a.game || ''].join('|'), g = out[out.length - 1];
    if (g && g.key === key && g.items[g.items.length - 1].ts - a.ts < 4 * 3600) g.items.push(a);
    else out.push({ key, items: [a] });
  }
  return out;
}
// the last 30 days, one cell a day, coloured by that day's most serious alarm
function alarmStrip(A) {
  const days = 30, rank = { warning: 1, serious: 2, critical: 3 }, dayKey = ts => { const x = new Date(ts * 1000); x.setHours(0, 0, 0, 0); return x.getTime(); };
  const cells = Array.from({ length: days }, (_, i) => { const x = new Date(); x.setHours(0, 0, 0, 0); x.setDate(x.getDate() - (days - 1 - i)); return { key: x.getTime(), n: 0, lvl: 0, kinds: new Set() }; });
  const at = new Map(cells.map(c => [c.key, c]));
  A.forEach(a => { const c = at.get(dayKey(a.ts)); if (!c) return; const [lvl, name] = alarmKind(a); c.n++; c.lvl = Math.max(c.lvl, rank[lvl] || 1); c.kinds.add(name); });
  const quiet = cells.filter(c => !c.n).length;
  return `<div class="sec card al-strip"><div class="sec-h"><h2>Last 30 days</h2><span class="muted small">${quiet === days ? 'Not a single alarm' : `${quiet} of ${days} days without an alarm`}</span></div>
    <div class="al-days">${cells.map(c => { const when = fmtDay(c.key / 1000);
      return `<i class="l${c.lvl}" title="${esc(`${when}: ${c.n ? `${c.n} alarm${c.n === 1 ? '' : 's'} (${[...c.kinds].join(', ')})` : 'no alarms'}`)}">${c.n > 1 ? c.n : ''}</i>`; }).join('')}</div>
    <div class="al-axis"><span>${esc(fmtDay(cells[0].key / 1000))}</span><span class="al-key"><i class="l3"></i>Critical<i class="l2"></i>Serious<i class="l1"></i>Warning</span><span>Today</span></div></div>`;
}
PAGES.alarms = async function (arg) {
  const d = await api('/api/alarms');
  const A = d.alarms || [];
  const filter = arg && ALARM_KIND[arg] ? arg : 'all';
  const counts = {}; A.forEach(a => counts[a.kind] = (counts[a.kind] || 0) + 1);
  const shown = filter === 'all' ? A : A.filter(a => a.kind === filter);
  const day = 86400, now = Date.now() / 1000;
  const last24 = A.filter(a => now - a.ts < day).length, last7 = A.filter(a => now - a.ts < 7 * day).length;
  const tabs = [['all', `All (${A.length})`], ...Object.keys(ALARM_KIND).filter(k => counts[k]).map(k => [k, `${ALARM_KIND[k][1]} (${counts[k]})`])];
  const groups = alarmGroups(shown);
  const row = (a, cls = '', attrs = '') => { const [lvl, name] = alarmKind(a), href = alarmLink(a), c = [href ? 'click' : '', cls].filter(Boolean).join(' ');
    return `<tr${c ? ` class="${c}"` : ''}${href ? ` data-href="${href}"` : ''}${attrs}><td style="white-space:nowrap">${fmtWhen(a.ts)}${a.t != null ? `<div class="muted small">${fmtMin(a.t / 60)} in</div>` : ''}</td>
      <td style="white-space:nowrap">${badge(lvl, name)}</td><td>${esc(alarmText(a))}</td>
      <td>${esc(a.game || a.where && a.kind === 'stability' && a.where || (a.source === 'stability' ? 'Stability test' : 'Not recording'))}</td></tr>`; };
  const groupRow = (g, gi) => {
    const a = g.items[0], n = g.items.length;
    if (n === 1) return row(a);
    const [lvl, name] = alarmKind(a), href = alarmLink(a), old = g.items[n - 1];
    const vals = g.items.map(x => x.value).filter(v => typeof v === 'number'), peak = !vals.length ? null : a.op === '<' ? Math.min(...vals) : Math.max(...vals);
    const sameDay = new Date(old.ts * 1000).toDateString() === new Date(a.ts * 1000).toDateString();
    return `<tr class="al-g${href ? ' click' : ''}"${href ? ` data-href="${href}"` : ''}><td style="white-space:nowrap">${fmtWhen(a.ts)}<div class="muted small">from ${esc(sameDay ? fmtTime(old.ts) : fmtWhen(old.ts))}</div></td>
      <td style="white-space:nowrap">${badge(lvl, name)} <span class="al-n">×${n}</span></td>
      <td>${esc(alarmText(a))}${peak != null ? `<div class="muted small">Worst reading ${fmt(peak, a.unit === 'A' ? 2 : 1)} ${esc(a.unit || '')} over ${n} alarms</div>` : ''}
        <button type="button" class="btn ghost al-more" data-g="${gi}" aria-expanded="false">Show all ${n}</button></td>
      <td>${esc(a.game || (a.source === 'stability' ? 'Stability test' : 'Not recording'))}</td></tr>
      ${g.items.map(x => row(x, 'al-sub hide', ` data-sub="${gi}"`)).join('')}`;
  };
  // what can sound here: the connector and Stability test alarms only on a PC that has them (Settings, This PC)
  const pinsOn = feat('pins'), testsOn = feat('clocksweep');
  const kinds = [...(pinsOn ? ['12V pin current and balance', 'connector temperature'] : []), 'WHEA errors', 'your own sensor limits', ...(testsOn ? ['failed Stability tests'] : [])];
  const tipTxt = `Real-time safety alerts triggered while your PC is running: ${pinsOn ? 'overloaded 12V GPU power pins, hot power connector, ' : ''}Windows hardware errors (WHEA)${testsOn ? ', custom sensor limits or failed Stability tests' : ' or custom sensor limits'}.`;
  $app.innerHTML = `<div class="topline"><div><h1>Alarms ${info(tipTxt)}</h1><p class="sub">Every alarm GameLogger has sounded: ${kinds.slice(0, -1).join(', ')} and ${kinds[kinds.length - 1]}. Click a row to open the session${testsOn ? ' or test' : ''}.</p></div>
      ${d.local ? `<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><button class="btn" id="alarmTest">Test alarm sound</button><button class="btn ghost" id="alarmTestWhea">Test WHEA sound</button>${info(TIPS.whea)}</div>` : ''}</div>
    <div class="tiles" style="grid-template-columns:repeat(3,minmax(0,1fr))">${tile('Last 24 hours', fmt(last24))}${tile('Last 7 days', fmt(last7))}${tile('Most recent', A.length ? fmtWhen(A[0].ts) : '–', '', A.length ? esc(`${fmtAgo(A[0].ts)}, ${alarmKind(A[0])[1].replace(/^[A-Z](?=[a-z])/, c => c.toLowerCase())}`) : 'Not one, ever')}</div>
    ${A.length ? alarmStrip(A) : ''}
    <div class="sec card"><div class="sec-h"><h2>Alarm log ${info('Configure alert thresholds and add your own sensor limits in Settings → Alerts.')}</h2>
      ${tabs.length > 2 ? `<div class="seg-tabs" role="group" aria-label="Filter alarms">${tabs.map(([k, t]) => `<a class="btn ghost ${k === filter ? 'on' : ''}" href="#/alarms${k === 'all' ? '' : '/' + k}">${esc(t)}</a>`).join('')}</div>` : `<span class="muted">newest first</span>`}</div>
      ${shown.length ? `<div class="tablewrap"><table><thead><tr><th>When</th><th>What</th><th>Details</th><th>Game / test</th></tr></thead><tbody>
        ${groups.map(groupRow).join('')}
      </tbody></table></div>` : `<div class="empty">${emptyIco('alarms')}<h2>No alarms${filter === 'all' ? ' yet' : ' of this kind'}</h2><p class="muted">When an alarm sounds it is listed here with the reading, the limit and the game you were playing.</p></div>`}</div>`;
  bindRows();
  $app.querySelectorAll('.al-more').forEach(b => b.addEventListener('click', () => {
    const open = b.getAttribute('aria-expanded') !== 'true', n = b.textContent.replace(/\D+/g, '');
    $app.querySelectorAll(`tr[data-sub="${b.dataset.g}"]`).forEach(tr => tr.classList.toggle('hide', !open));
    b.closest('tr').classList.toggle('open', open);
    b.setAttribute('aria-expanded', open); b.textContent = open ? 'Hide them' : `Show all ${b.closest('tr').querySelector('.al-n').textContent.slice(1) || n}`;
  }));
  const t = (kind) => async () => { try { const r = await post('/api/alarms/test', { kind }); toast(`Playing the alarm for ${r.seconds} s`); } catch (e) { toast(e.message, 5000); } };
  document.getElementById('alarmTest')?.addEventListener('click', t('connector'));
  document.getElementById('alarmTestWhea')?.addEventListener('click', t('whea'));
};
