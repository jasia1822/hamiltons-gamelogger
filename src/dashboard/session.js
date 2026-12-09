// GameLogger dashboard - one session: score, findings, telemetry lanes with readout, selection stats, runs, distribution.

const SENSOR_GROUPS = [
  ['GPU', ['gpu_clock', 'gpu_eff_clock', 'gpu_mem_clock', 'gpu_voltage', 'gpu_power', 'gpu_power_pct', 'gpu_load', 'gpu_temp', 'gpu_hotspot', 'gpu_mem_temp', 'gpu_vram', 'gpu_fan',
    'gpu_pcie_speed', 'lim_power', 'lim_rel_volt', 'lim_max_volt', 'lim_thermal', 'lim_util']],
  ['CPU', ['cpu_eff_clock', 'cpu_clock', 'cpu_core_max', 'cpu_vcore', 'cpu_power', 'cpu_ppt_pct', 'cpu_usage', 'cpu_max_thread', 'cpu_temp', 'cpu_ccd_temp', 'cpu_throttle']],
  ['Memory', ['ram_used', 'ram_load', 'commit']],
  ['Power delivery', ['gpu_16pin_v', 'gpu_pcie_v', 'conn_pin_max', 'conn_pin_spread', 'conn_pin_balance', 'conn_temp', 'conn_power']],
];
const SENSOR_TIPS = {
  gpu_clock: 'GPU core clock speed (the same clock MSI Afterburner shows). Higher MHz means more performance if power and temperatures allow.',
  gpu_eff_clock: 'Effective clock averaged over idle gaps too, so it naturally reads 30 to 60 MHz below the regular clock MSI Afterburner shows.',
  gpu_mem_clock: 'Video memory (VRAM) clock speed. Faster VRAM boosts memory bandwidth, though pushing an overclock too high can trigger silent error correction that slows FPS.',
  gpu_voltage: 'Core voltage powering the graphics chip (in volts). Lower voltage at the same MHz (undervolting) runs cooler and uses less power.',
  gpu_power: 'Total electrical power drawn by the graphics card in watts.',
  gpu_power_pct: 'Share of the graphics card\'s maximum power limit being used (100% = hitting its power ceiling).',
  gpu_load: 'How busy the graphics chip was (%). Near 95–100% is normal when uncapped.',
  gpu_temp: 'Main graphics chip temperature. Under ~75 °C is cool; above ~83 °C the card slows down to protect itself.',
  gpu_hotspot: 'The single warmest temperature spot anywhere inside the GPU chip (normally 10–15 °C above the main GPU temp). Under ~90 °C is healthy.',
  gpu_mem_temp: 'Video memory (GDDR6X/GDDR7) junction temperature. Runs warmer than the core and throttles around 105 °C.',
  gpu_vram: 'How much of your graphics card\'s video memory (VRAM) the game used. Running completely out of VRAM causes heavy stutters.',
  gpu_fan: 'Speed of the graphics card\'s cooling fans.',
  gpu_pcie_speed: 'Motherboard slot link speed: 32 GT/s is PCIe Gen 5, 16 GT/s is Gen 4. It drops at idle to save power, so only the "While busy" figure matters.',
  lim_power: 'Share of time the GPU couldn\'t boost higher because it reached its watt (power) limit.',
  lim_rel_volt: 'Share of time the GPU reached its reliability voltage ceiling (the top of its V/F curve).',
  lim_max_volt: 'Share of time the GPU hit its maximum operating voltage limit.',
  lim_thermal: 'Share of time the GPU had to slow down because it hit its temperature limit. Ideally 0%.',
  lim_util: 'Share of time the GPU wasn\'t boosting higher simply because it wasn\'t fully loaded (e.g. held by an FPS cap or the CPU).',
  cpu_eff_clock: 'Real average speed of your CPU cores, counting brief sleep states between frames.',
  cpu_clock: 'Reported CPU core clock speed before accounting for brief sleep states.',
  cpu_core_max: 'Speed of your fastest single CPU core. Shows whether your processor is hitting its full boost speed (or PBO boost override) in games.',
  cpu_vcore: 'Voltage supplying the CPU cores. Lower voltage at the same clock speed means lower heat and power.',
  cpu_power: 'Electrical power used by the whole CPU package in watts.',
  cpu_ppt_pct: 'Share of the CPU\'s power limit (PPT) being used.',
  cpu_usage: 'Overall CPU usage across all cores combined. Games often bottleneck on 1–2 threads even when total usage looks modest.',
  cpu_max_thread: 'Usage of the single busiest CPU thread. If this nears 95–100%, the CPU may be limiting your FPS even if total CPU usage is low.',
  cpu_temp: 'Processor temperature. Modern CPUs safely run up to 85–95 °C under heavy load.',
  cpu_ccd_temp: 'Temperature of the CPU\'s core chiplet (CCD) on AMD Ryzen processors.',
  cpu_throttle: 'Share of time the CPU slowed itself down to prevent overheating. Ideally 0%.',
  ram_used: 'Amount of system memory (RAM) used while playing.',
  ram_load: 'Percentage of your total installed RAM in use.',
  commit: 'Total virtual memory reserved by Windows and your apps (RAM + page file).',
  gpu_16pin_v: 'Voltage arriving at the GPU\'s 16-pin power input (normally right around 12.0 V). Big drops below ~11.6 V can point to a loose cable or strained PSU.',
  gpu_pcie_v: '12V power supplied through the motherboard PCIe slot itself.',
  conn_pin_max: 'Highest electrical current on any single 12V-2x6 power pin (peak covers the whole session). The connector is rated 9.2 A per pin.',
  conn_pin_spread: 'Gap in amps between the busiest and quietest power pin each second. "While busy" counts only when real current is flowing (average pin over 3 A).',
  conn_pin_balance: 'How far the busiest pin sits above the average pin while gaming. A healthy, evenly seated cable stays within a few percent.',
  conn_temp: 'Temperature of the GPU power connector (via a WireView sensor). Helps warn early if a plug is running hot.',
  conn_power: 'Total power passing through the 12V GPU power connector.',
};

PAGES.session = async function (id) {
  const s = await api('/api/session?id=' + encodeURIComponent(id));
  const m = s.m, b = s.baseline || {}, sm = s.summary || {}, f = sm.frames || {}, sens = (sm.sensors || {}).metrics || {};
  const ctx = s.context || {}, ev = sm.events || {}, ts = s.timeseries || {}, fr = ts.frames, se = ts.sensors;
  const profs = [...new Set([...(s.profiles || []), s.profile])];
  const recs = new Set((sm.records || []).map(r => r.key));
  const art = s.art.header;
  const parts = f.score_parts || [];
  const segs = sm.segments || [];
  const vp = sm.vs_prev;
  const ct = f.cap_time || {};
  const capPct = ct.at_cap_pct ?? m.at_cap_pct;
  const capFps = ct.cap_fps ?? m.cap_time_fps;

  const bart = heroArt(s.art) || art;
  const navI = { prev: '<svg viewBox="0 0 24 24"><path d="M14.5 6l-6 6 6 6"/></svg>', next: '<svg viewBox="0 0 24 24"><path d="M9.5 6l6 6-6 6"/></svg>' };
  $app.innerHTML = `
    <div class="gbanner s-banner" style="--glow:${GRADE_C[m.grade] || 'var(--accent)'}">
      <div class="gbanner-art" data-vt-art="${esc(s.game_key)}" style="${bart ? `background-image:url('${esc(bart)}')` : `background:${phBg(s.game_key)}`}"></div>
      <div class="gbanner-in"><a class="crumb" href="#/game/${encodeURIComponent(s.game_key)}">${esc(s.game_name)}</a>
        <div class="s-nav">${s.prev_id ? `<a class="btn ghost" href="#/session/${encodeURIComponent(s.prev_id)}" title="Previous session of this game">${navI.prev}Previous</a>` : ''}${s.next_id ? `<a class="btn ghost" href="#/session/${encodeURIComponent(s.next_id)}" title="Next session of this game">Next${navI.next}</a>` : ''}</div>
        <div class="gbanner-row"><div><div class="eyebrow">Session · ${fmtWhen(s.start_ts)} · ${fmtDur(s.duration_s)}</div>
          <h1 class="gbanner-title">${esc(s.game_name)}</h1>
          <div class="chips" style="margin-top:12px">${profileLink(s.profile, s.profile_source)}${s.excluded ? '<span class="chip">Left out of averages</span>' : ''}${recs.size ? `<span class="chip s-pbchip">${recs.size === 1 ? 'A personal best' : recs.size + ' personal bests'}</span>` : ''}</div></div>
          <div class="toolbar">${s.prev_id ? `<a class="btn" href="#/compare/${encodeURIComponent(s.id)},${encodeURIComponent(s.prev_id)}">Compare with previous</a>` : ''}<button class="btn primary" id="sAsk" title="Open this session in the Claude app, ready to ask about it">Ask Claude</button>${f.avg_fps ? '<button class="btn" id="sShare">Share card</button>' : ''}<button class="btn" id="sFolder">Open folder</button></div></div></div></div>

    ${f.avg_fps ? `<div class="card glow s-score" style="display:grid;grid-template-columns:minmax(250px,320px) 1fr;gap:28px;align-items:start;--glow:${GRADE_C[m.grade] || 'transparent'}">
      <div style="display:grid;gap:12px;justify-items:start">
        <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap">
          ${ringGauge({ value: m.score, max: 100, size: 'lg', color: GRADE_C[m.grade] || 'var(--s1)', sub: m.grade || '', subColor: GRADE_C[m.grade] || '', label: 'Smoothness', tip: TIPS.score, roll: true })}
          ${recs.has('score') ? `<span class="delta pb">personal best</span>` : ''}
        </div>
        ${parts.filter(p => p.penalty >= 0.5).length ? `<div class="small" style="width:100%"><div class="ink2" style="margin-bottom:4px">What cost points</div>${parts.filter(p => p.penalty >= 0.5).map(p => `<div style="display:flex;justify-content:space-between;gap:10px"><span>${esc(p.text)}</span><span class="tnum muted">−${fmt(p.penalty, 0)}</span></div>`).join('')}</div>` : '<div class="small ink2">Nothing cost points.</div>'}
      </div>
      <div style="display:grid;gap:18px">
        <div class="figs" style="display:flex;gap:18px 28px;flex-wrap:wrap">
          ${[['Average', m.avg_fps, b.avg_fps, 'avg_fps', TIPS.avg], ['1% low', m.p1_fps, b.p1_fps, 'p1_low_fps', TIPS.p1], ['0.1% low', m.p01_fps, b.p01_fps, null, TIPS.p01]].map(([l, v, bv, rk, tip]) => `
            <div><div class="small ink2" style="margin-bottom:6px">${l} ${info(tip)}</div><div class="big ${rk && recs.has(rk) ? 'delta pb' : ''}" ${v != null ? `data-roll="${v}" data-dec="0"` : ''}>${fmt(v)}<small>fps</small></div>
            <div class="small">${rk && recs.has(rk) ? '<span class="delta pb">personal best</span>' : deltaText(v, bv)}</div></div>`).join('')}
          <div><div class="small ink2" style="margin-bottom:6px">Hitches ${info(TIPS.hitch)}</div><div class="big" ${m.hitches_pm != null ? `data-roll="${m.hitches_pm}" data-dec="1"` : ''}>${fmt(m.hitches_pm, 1)}<small>/min</small></div><div class="small">${deltaText(m.hitches_pm, b.hitches_pm, false)}</div></div>
          <div><div class="small ink2" style="margin-bottom:6px">Limited by ${info(TIPS.limiter)}</div><div class="big" style="font-size:30px;line-height:46px">${esc(limiterText(m))}</div>
            <div class="small ink2">${m.gpu_bound_pct != null ? `GPU busy on ${fmt(m.gpu_bound_pct)}% of frames` : ''}</div></div>
          <div><div class="small ink2" style="margin-bottom:6px">At fps cap ${info(TIPS.cap)}</div><div class="big" ${capPct != null ? `data-roll="${capPct}" data-dec="1"` : ''}>${capPct != null ? `${fmt(capPct, 1)}<small>%</small>` : '–'}</div>
            <div class="small ink2">${capPct != null ? `at ${fmt(capFps)} fps` : ((f.active_s || 0) < 60 ? 'Too short to check' : 'No fps cap found')}</div></div>
        </div>
        <p class="ink2" style="max-width:76ch;font-size:15px">${esc(sm.headline || '')}</p>
        ${metaChips(f, sm, s)}
      </div></div>` : `<div class="card s-score"><p>${esc(sm.headline || 'No frame data for this session.')}</p></div>`}

    ${vitalsStrip(sens, f)}

    <div class="sec split">
      <div class="card"><div class="sec-h"><h2>Findings</h2></div>
        ${(s.insights || []).map(i => `<div class="finding">${ICON[i.level] || ICON.info}<div class="t">${esc(i.title)}</div><div class="side">${esc(LEVEL[i.level])}</div>${i.detail ? `<div class="dd">${esc(i.detail)}</div>` : ''}</div>`).join('') || '<p class="muted">Nothing worth flagging.</p>'}
        ${(sm.notes || []).map(n => `<div class="finding">${ICON.info}<div class="t" style="font-weight:400">${esc(n)}</div></div>`).join('')}</div>
      <div style="display:grid;gap:16px;align-content:start">
        <div class="card"><div class="sec-h"><h2>Since last time</h2>${vp ? `<a class="muted small" href="#/session/${encodeURIComponent(vp.id)}">${fmtDay(vp.start_ts)}</a>` : ''}</div>
          ${vp ? `<div class="chips" style="margin-bottom:10px">${[['Average', vp.avg_fps], ['1% low', vp.p1_low_fps]].map(([l, v]) => v == null ? '' : `<span class="chip">${l} <span class="delta ${v > 1 ? 'better' : v < -1 ? 'worse' : ''}">${signed(v, 1)}</span></span>`).join('')}
            ${vp.score != null ? `<span class="chip">Smoothness <span class="delta ${vp.score > 1 ? 'better' : vp.score < -1 ? 'worse' : ''}">${signed(vp.score, 0, '')}</span></span>` : ''}</div>` : ''}
          ${(sm.changes || []).length ? `<div class="kv">${sm.changes.map(c => `<div>${esc(c.what)}</div><div>${chgVal(c)}</div>`).join('')}</div>`
            : `<p class="muted">${vp ? 'Same driver, game version, upscaler files, power limit and profile as the previous session.' : 'First session of this game.'}</p>`}</div>
        <div class="card edit"><h2>This session</h2>
          <label class="small ink2" style="display:grid;gap:4px"><span>Overclock profile ${info(TIPS.profile)}</span><select id="eProfile">${profs.map(p => `<option ${p === s.profile ? 'selected' : ''}>${esc(p)}</option>`).join('')}</select></label>
          ${sm.profile_auto ? `<p class="small ink2">Re-tagged automatically: the hardware matched “${esc(sm.profile_auto.to)}” (${esc(sm.profile_auto.why)}).</p>` : ''}
          ${abNote(sm.afterburner)}
          <textarea id="eNotes" placeholder="Notes: DLSS preset, mods, settings, where you were in the game">${esc(s.notes || '')}</textarea>
          <label class="checkline small"><input type="checkbox" id="eExcl" ${s.excluded ? 'checked' : ''}><span>Leave out of averages (menus, testing, benchmarks you don't want counted) ${info('Keeps the session saved so you can still inspect it, but stops it affecting your typical averages, personal bests, or Overclock lab numbers.')}</span></label>
          ${sm.warmup ? `<label class="checkline small"><input type="checkbox" id="eWarm" ${sm.warmup_counted ? 'checked' : ''}><span>Count it anyway. It's the first session after the ${esc(sm.warmup.what.toLowerCase())} changed (${esc(sm.warmup.from)} to ${esc(sm.warmup.to)}), so it's left out of averages and the Overclock lab while shader caches rebuild.</span></label>` : ''}
          ${(s.manual_exclusions || []).length ? `<div class="excl-list"><div class="small ink2">Excluded stretches</div><div class="chips" style="margin-top:6px">${s.manual_exclusions.map((ex, i) => `<span class="chip">${fmtClock(ex.t0)}–${fmtClock(ex.t1)}${G.status.local === false ? '' : ` <button class="chip-x" data-rm-excl="${i}" title="Include this stretch again" aria-label="Restore ${fmtClock(ex.t0)} to ${fmtClock(ex.t1)}">×</button>`}</span>`).join('')}</div></div>` : ''}
          <div class="toolbar"><button class="btn primary" id="eSave">Save</button>${G.status.local === false ? '' : '<button class="btn danger" id="eDel">Delete session</button>'}</div>
        </div>
      </div>
    </div>

    ${segs.length ? `<div class="sec card"><div class="sec-h"><h2>Benchmark runs ${info(TIPS.benchrun)}</h2><span class="muted">tick runs to compare them, including runs from other sessions</span></div>
      <div class="tablewrap"><table><thead><tr><th></th><th>Run</th><th class="n">Length</th><th>Smoothness${info(TIPS.score)}</th><th class="n">Avg fps${info(TIPS.avg)}</th><th class="n">1% low${info(TIPS.p1)}</th><th class="n">0.1% low${info(TIPS.p01)}</th><th class="n">Hitches/min${info(TIPS.hitch)}</th><th class="n">GPU clock${info(TIPS.clocks)}</th><th class="n">GPU W${info(TIPS.gpupower)}</th><th></th></tr></thead><tbody>
      ${segs.map(sg => { const x = sg.frames || {}, se_ = sg.sensors || {}; const key = `${s.id}#${sg.index}`;
        return `<tr><td><input type="checkbox" data-cmp="${esc(key)}" ${G.compare.has(key) ? 'checked' : ''} aria-label="Select run for comparison"></td><td>${esc(sg.name)}${sg.manual ? ' <span class="muted small">(saved)</span>' : ''}</td><td class="n">${fmtClock(sg.length_s)}</td>
          <td>${scoreCell({ score: x.score, grade: x.grade })}</td><td class="n">${fmt(x.avg_fps)}</td><td class="n">${fmt(x.p1_low_fps)}</td><td class="n">${fmt(x.p01_low_fps)}</td><td class="n">${fmt(x.hitches_per_min, 1)}</td>
          <td class="n">${fmt((se_.gpu_clock || se_.gpu_eff_clock || {}).avg)}</td><td class="n">${fmt((se_.gpu_power || {}).avg)}</td>
          <td class="toolbar" style="justify-content:flex-end"><button class="btn ghost" data-run="${sg.index}">Show on charts</button>${sg.manual && G.status.local !== false ? `<button class="btn ghost" data-rm-run="${sg.index}" title="Remove saved run">Remove</button>` : ''}</td></tr>`; }).join('')}
      </tbody></table></div></div>` : ''}

    <div class="sec card flush"><div class="sec-h" style="padding:16px 18px 0"><h2>Telemetry ${info('Time-synced graphs of your whole session. Hover to inspect every sensor at that exact second, or drag across a stretch to zoom in, save a benchmark run, or exclude menus.')}</h2>
        <div class="toolbar"><span class="muted small">Drag to select · Ctrl+scroll to zoom · Shift+drag to pan · ←/→ to step</span><button class="btn ghost" id="tCustom" title="Reorder, hide or add graphs of any HWiNFO sensor">Customise graphs</button><button class="btn ghost" id="tPan" disabled title="Drag across charts to pan while zoomed">Pan</button><button class="btn" id="tZoom" disabled>Zoom in</button><button class="btn" id="tBack" disabled title="Step back one zoom level (Backspace)">Step out</button><button class="btn" id="tReset" disabled>Show whole session</button></div></div>
      <div class="telemetry"><div class="lanes" id="lanes"></div><div class="readout"><div class="sticky" id="readout"></div></div></div></div>

    <div class="sec grid g2">
      <div class="card"><div class="sec-h"><h2>Frame-time spread ${info(TIPS.fthist)}</h2><span class="muted">% of counted frames in each band (ms)</span></div><div id="hist"></div>
        <div class="kv small" style="margin-top:10px">${capRows(f)}${fr && fr.percentiles ? Object.entries(fr.percentiles).map(([p, v]) => `<div>${p}th percentile</div><div class="tnum">${fmt(v, 2)} ms (${fmt(1000 / v)} fps)</div>`).join('') : ''}${rhythmRows(f)}</div></div>
      <div class="card"><div class="sec-h"><h2>Voltage and clock ${info(TIPS.vfcurve)}</h2><span class="muted">every sample while the GPU was busy: the V/F curve it actually ran</span></div><div id="vf"></div>
        ${(sm.sensors || {}).vf_residency ? `<div class="small ink2" style="margin:16px 0 6px">Time at each voltage point ${info(TIPS.vfres)}</div><div id="vfres"></div>` : ''}</div>
    </div>
    ${stutterCard(f)}
    ${(s.screenshots || []).length ? `<div class="sec card"><div class="sec-h"><h2>Screenshots</h2><a class="muted small" href="#/screenshots/${encodeURIComponent(s.game_key)}">All ${esc(s.game_name)} screenshots</a></div>
      <div class="shot-grid compact" id="sShots">${s.screenshots.map((sh, i) => Screenshots.cardHtml(sh, i, G.status.local !== false)).join('')}</div></div>` : ''}
    ${hdrCard(sm)}
    ${s.pc_power || sm.kernel ? `<div class="sec${s.pc_power && sm.kernel ? ' grid g2' : ''}" style="align-items:start">${s.pc_power ? powerCard(s) : ''}${sm.kernel ? driverCard(sm) : ''}</div>` : ''}
    ${pinCard(sm.sensors || {}, sens)}
    ${(s.game_settings || sm.hogs) ? `<div class="sec grid g2">${settingsCard(s, sm)}${hogsCard(sm)}</div>` : ''}
    <div class="sec grid g2">
      ${cpuCard(f, sens, sm)}
      <div class="card"><h2>Setup ${info('Hardware, driver, display, and rendering details captured automatically for this session.')}</h2><div class="kv" style="margin-top:12px">${setupRows(s, f, ctx, sm)}</div></div>
    </div>
    <div class="sec card"><div class="sec-h"><h2>Sensors ${info('Full hardware readings recorded by HWiNFO during this session.')}</h2><span class="muted">${sm.sensors ? `${sm.sensors.samples} samples, every ${fmt(sm.sensors.sample_interval_s, 1)} s` : ''}</span></div>${sensorTable(sens)}</div>
    ${(ev.events || []).length ? `<div class="sec card"><h2>Windows event log ${info('Crash, graphics driver reset, and hardware error (WHEA) entries logged by Windows during this session.')}</h2><div class="tablewrap" style="margin-top:10px"><table><thead><tr><th>Time</th><th>Type</th><th>Detail</th></tr></thead><tbody>
      ${ev.events.map(e => `<tr><td>${esc((e.time || '').replace('T', ' ').slice(0, 19))}</td><td>${e.kind === 'whea' ? badge('serious', 'WHEA') : badge('critical', CRASH[e.kind] || e.kind)}</td><td style="white-space:normal">${esc(e.message)}</td></tr>`).join('')}</tbody></table></div></div>` : ''}`;

  bindRows(); compareBar();
  if (window.FX) FX.tintFrom(bart, s.game_key);
  // milestones this session earned: medal chips in the banner, fetched once the page is up so they never hold it back
  if (typeof mxBadge === 'function') api('/api/milestones').then(md => {
    const mine = (md.earned || []).filter(e => e.session_id === s.id), box = document.querySelector('.s-banner .chips');
    if (!mine.length || !box || !box.isConnected || G.page !== 'session') return;
    box.insertAdjacentHTML('beforeend', mine.slice(0, 4).map(e => `<a class="chip s-mschip" href="#/milestones" title="Earned in this session: open the trophy cabinet">${mxBadge(e)}${esc(e.title)}</a>`).join(''));
  }).catch(() => { });
  // a fresh personal best gets one burst of confetti, the first time it's opened on this device (never mid-game)
  if (recs.size && window.FX && FX.rich() && !document.documentElement.classList.contains('gaming') && Date.now() / 1000 - s.start_ts < 14 * 86400) {
    const k = 'gl-pb-seen:' + s.id;
    let seen = true; try { seen = !!localStorage.getItem(k); if (!seen) localStorage.setItem(k, '1'); } catch (e) { }
    if (!seen) setTimeout(() => {
      const el = document.querySelector('.s-score .delta.pb') || document.querySelector('.s-pbchip');
      if (!el || !el.isConnected || G.page !== 'session') return;
      const r = el.getBoundingClientRect();
      FX.confetti(r.left + r.width / 2, r.top + r.height / 2, { n: 120 });
    }, 700);
  }
  document.getElementById('sFolder').onclick = () => post('/api/open-folder', { session: s.id });
  const shareBtn = document.getElementById('sShare'); if (shareBtn) shareBtn.onclick = () => Share.session(s);
  document.getElementById('sAsk').onclick = () => askClaude(s);
  document.getElementById('eSave').onclick = async () => {
    const w = document.getElementById('eWarm');
    await post('/api/session', { id: s.id, profile: document.getElementById('eProfile').value, notes: document.getElementById('eNotes').value, excluded: document.getElementById('eExcl').checked, ...(w ? { count_warmup: w.checked } : {}) });
    toast('Saved'); route(true);
  };
  const delBtn = document.getElementById('eDel');
  if (delBtn) delBtn.onclick = () => deleteSession(s, () => go(s.prev_id || s.next_id ? '#/game/' + encodeURIComponent(s.game_key) : '#/sessions'));
  const shotBox = document.getElementById('sShots');
  if (shotBox && (s.screenshots || []).length) {
    shotBox.querySelectorAll('.shot-card').forEach(card => {
      const i = +card.dataset.shotIdx;
      const open = () => Screenshots.openLightbox(s.screenshots, i, { local: G.status.local !== false, onChanged: () => route(true) });
      card.querySelector('.shot-thumb').onclick = (e) => { if (!e.target.closest('.shot-quick-copy')) open(); };
      card.querySelector('.shot-thumb').onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } };
      const cp = card.querySelector('.shot-quick-copy');
      if (cp) cp.onclick = (e) => { e.stopPropagation(); Screenshots.copySdr(s.screenshots[i], G.status.local !== false); };
    });
  }

  // ---------------- telemetry lanes
  const lanes = document.getElementById('lanes');
  const L = [];
  // one time axis for every lane, so frames and sensors line up under the crosshair
  const ends = [0, s.duration_s / 60];
  if (fr && fr.t.length) ends.push(fr.t[0] / 60, fr.t[fr.t.length - 1] / 60);
  if (se && se.t.length) ends.push(se.t[0] / 60, se.t[se.t.length - 1] / 60);
  const span = [Math.min(...ends), Math.max(...ends)];
  const lane = (title, unit, opts) => {
    const box = document.createElement('div'); box.className = 'lane';
    box.innerHTML = `<div class="lane-h"><span>${esc(title)}</span><span class="muted">${esc(unit)}</span></div><div></div>`;
    lanes.append(box);
    const c = Charts.line(box.lastElementChild, { group: 'tl', brush: true, unit, fmtX: fmtMin, fmtHover: v => fmtClock(v * 60), legend: opts.series.length > 1, tip: false, domain: span, padLeft: 50, ...opts });
    c.title = title; L.push(c); return c;
  };
  const toMin = (arr) => arr.map(t => t / 60);
  const bands = [];
  const quiet = b => b.color === '--panel-3' ? { ...b, label: null } : b;   // name the grey stretches once, on the frame-time lane
  const win = sm.window, trimmed = win && (win.t0 > 0.5 || win.t1 < win.duration - 0.5);
  if (trimmed) {     // the first and last part (menus, loading, quitting) isn't in the numbers: shown shaded
    if (win.t0 > 0.5) bands.push({ x0: -60, x1: win.t0 / 60, color: '--panel-3', alpha: .55, label: 'Not counted' });
    if (win.t1 < win.duration - 0.5) bands.push({ x0: win.t1 / 60, x1: win.duration / 60 + 60, color: '--panel-3', alpha: .55, label: 'Not counted' });
  }
  const WHY = { alt_tab: 'Not the active window', cutscene_30: 'Cutscene (30 fps lock)', cutscene_60: 'Cutscene (60 fps lock)', menu: 'Menu or loading', paused: 'Paused or map screen (GPU nearly idle)', manual: 'Excluded by you' };
  (f.excluded || []).forEach(e => bands.push({ x0: e.t0 / 60, x1: e.t1 / 60, color: '--panel-3', alpha: .55, label: WHY[e.why] || 'Not counted' }));
  segs.forEach(sg => bands.push({ x0: sg.t0 / 60, x1: sg.t1 / 60, color: '--accent', alpha: .12, label: sg.name }));
  (fr && fr.stalls || []).forEach(st => bands.push({ x0: st[0] / 60, x1: (st[0] + st[1]) / 60, color: '--panel-3', alpha: .9 }));
  const has = k => se && se[k] && se[k].some(v => v != null);
  // horizontal reference & alert threshold lines (monitor Hz, frame-time targets, 9.2 A rating, custom alerts)
  const acfg = s.alerts_cfg || {};
  const customAlerts = acfg.custom_alerts || [];
  const alertHlines = (pred) => customAlerts.filter(pred).map(r => ({
    y: r.value, color: '--warning', dash: [4, 3], includeIfNear: true,
    label: `Alert ${r.op === '<' ? '<' : '>'} ${fmt(r.value, r.unit === 'V' ? 3 : r.unit === 'A' ? 2 : r.unit === '°C' ? 1 : 0)}${r.unit ? ' ' + r.unit : ''}`,
  }));
  const dispHz = sm.display && sm.display.hz ? Number(sm.display.hz) : null;
  const ftHlines = [
    { y: 8.33, label: '8.33 ms (120 fps)', color: '--ink-3', alpha: .55 },
    { y: 16.67, label: '16.67 ms (60 fps)', color: '--ink-3', alpha: .65 },
    { y: 50, label: '50 ms (freeze)', color: '--warning', alpha: .7 },
  ];
  if (dispHz && dispHz >= 30 && dispHz <= 600) {
    const budget = 1000 / dispHz;
    if (Math.abs(budget - 8.33) > 0.35 && Math.abs(budget - 16.67) > 0.5) {
      ftHlines.unshift({ y: budget, label: `${fmt(budget, 2)} ms (${fmt(dispHz)} Hz)`, color: '--accent', alpha: .7 });
    }
  }
  const fpsHlines = [];
  if (dispHz && dispHz >= 30) fpsHlines.push({ y: dispHz, label: `${fmt(dispHz)} Hz monitor`, color: '--accent', alpha: .75, includeIfNear: true });
  if (f.cap_fps && (!dispHz || Math.abs(f.cap_fps - dispHz) > dispHz * 0.03)) {
    fpsHlines.push({ y: f.cap_fps, label: `${fmt(f.cap_fps)} fps cap`, color: '--good-ink', alpha: .7, includeIfNear: true });
  }
  const pinHlines = [{ y: 9.2, label: '9.2 A rating', color: '--warning', alpha: .85, includeIfNear: true }];
  if (acfg.connector_alerts && acfg.pin_alert_a) {
    pinHlines.push({ y: Number(acfg.pin_alert_a), label: `Alert ${fmt(acfg.pin_alert_a, 1)} A`, color: '--critical', alpha: .85, dash: [3, 3], includeIfNear: true });
  }
  // every graph is a definition with an id, so you can reorder, hide and add your own (Customise graphs)
  const defs = [];
  const def = (id, name, build) => defs.push({ id, name, build });
  const tb = bands.filter(b => b.color === '--panel-3' && b.label).map(quiet);
  const sx = se ? toMin(se.t) : null;
  const lim = [];
  if (se && has('lim_power')) {
    let st = null;
    se.lim_power.forEach((v, i) => { if (v != null && v >= 0.5) { if (st == null) st = i; } else if (st != null) { lim.push({ x0: sx[st], x1: sx[i], color: '--warning', alpha: .1 }); st = null; } });
    if (st != null) lim.push({ x0: sx[st], x1: sx[sx.length - 1], color: '--warning', alpha: .1 });
  }
  // live alerts (connector, WHEA, your own limits) as markers on the first graph
  const alertLines = [...(sm.conn_alerts || []), ...(sm.alerts || [])].filter(a => a.t != null).map(a => ({ x: a.t / 60, color: a.kind === 'whea' ? '--critical' : '--warning',
    label: a.kind === 'whea' ? 'WHEA error' : a.kind === 'custom' ? `${a.sensor} ${fmt(a.value)}${a.unit ? ' ' + a.unit : ''}` : a.kind === 'balance' ? `${a.where} ${a.side === 'below' ? '−' : '+'}${fmt(a.value, 1)}% vs avg pin` : `${a.where} ${fmt(a.value, 1)} ${a.unit}` }));
  if (sm.crash_vf && sm.crash_vf.t != null) alertLines.push({ x: sm.crash_vf.t / 60, color: '--critical', label: CRASH_VF[sm.crash_vf.kind] || 'Crash' });
  if (fr) {
    const x = toMin(fr.t);
    const comp = (fr.composed || []).map(r => ({ x0: r[0] / 60, x1: r[1] / 60, color: '--warning', alpha: .12 }));
    def('frametime', 'Frame time', () => ['Frame time' + (comp.length ? ' (amber: Windows composited the frames)' : ''), 'ms', { x, height: 150, yZero: true, yCap: 100, fmtY: v => fmt(v, 1), bands: [...bands, ...comp], series: [
      { name: 'Typical', color: '--s1', values: fr.ft_med }, { name: 'Worst', color: '--s2', values: fr.ft_max, width: 1, alpha: .8 }],
      points: (fr.spikes || []).map(p => ({ x: p[0] / 60, y: p[1], color: '--s2' })), vlines: alertLines, hlines: ftHlines }]);
    def('fps', 'Frame rate', () => ['Frame rate', 'fps', { x, height: 120, fmtY: v => fmt(v), bands: bands.map(quiet), series: [{ name: 'FPS', color: '--s1', values: fr.fps, fill: true }], hlines: fpsHlines }]);
  }
  if (se) {
    const x = sx;
    const limStrip = limitStrip(se);
    if (limStrip) def('limits', 'What held the GPU clock back', () => ['What held the GPU clock back', '', { x, height: 30, padLeft: 50, strip: limStrip, bands: [], series: [], legend: true }]);
    const clk = has('gpu_clock') ? 'gpu_clock' : 'gpu_eff_clock';      // the clock MSI Afterburner shows
    if (has(clk)) def('gpu_clock', 'GPU clock', () => ['GPU clock', 'MHz', { x, height: 110, fmtY: v => fmt(v), bands: [...bands.filter(b => b.label).map(quiet), ...lim], series: [{ name: 'GPU clock', color: '--s1', values: se[clk] }],
      hlines: alertHlines(r => r.unit === 'MHz' && /gpu.*clock/i.test(r.name) && !/mem/i.test(r.name)) }]);
    // GPU usage: HWiNFO's GPU load, plus how much of each frame's time the GPU was busy (PresentMon, per frame)
    const busy = fr && fr.gpu_busy_pct ? resampleTo(fr.t, fr.gpu_busy_pct, se.t, (fr.bucket_s || 1) * 1.5) : null;
    const gu = [has('gpu_load') ? { name: 'GPU load (HWiNFO)', color: '--s1', values: se.gpu_load } : null,
      busy && busy.some(v => v != null) ? { name: 'GPU busy in each frame (PresentMon)', color: '--s2', values: busy, width: 1.2 } : null].filter(Boolean);
    if (gu.length) def('gpu_usage', 'GPU usage', () => ['GPU usage', '%', { x, height: 110, yMin: 0, yMax: 100, fmtY: v => fmt(v), bands: [...tb, ...lim], series: gu,
      hlines: alertHlines(r => r.unit === '%' && /gpu.*(load|util|usage)/i.test(r.name)) }]);
    if (has('gpu_voltage')) def('gpu_voltage', 'GPU voltage', () => ['GPU voltage', 'V', { x, height: 90, fmtY: v => fmt(v, 3), bands: tb, series: [{ name: 'GPU voltage', color: '--s1', values: se.gpu_voltage }],
      hlines: alertHlines(r => r.unit === 'V' && /gpu.*volt/i.test(r.name)) }]);
    if (has('gpu_power')) def('gpu_power', 'GPU power', () => ['GPU power' + (lim.length ? ' (shaded: at the power limit)' : ''), 'W', { x, height: 110, fmtY: v => fmt(v), bands: [...tb, ...lim], series: [{ name: 'GPU power', color: '--s1', values: se.gpu_power }],
      hlines: alertHlines(r => r.unit === 'W' && /(gpu power|total board power)/i.test(r.name)) }]);
    const wall = pcWall(se, s.pc_model);
    if (wall) def('pc_power', 'Whole PC from the wall', () => [`Whole PC from the wall (estimate${s.pc_power ? `, ${fmtRate(s.pc_power.play.pence_per_hour)} an hour while playing` : ''})`, 'W', { x, height: 100, fmtY: v => fmt(v), bands: tb,
      series: [{ name: 'Whole PC', color: '--s3', values: wall, fill: true, fillAlpha: .08 }] }]);
    const temps = [['GPU core', 'gpu_temp', '--s1'], ['GPU memory', 'gpu_mem_temp', '--s2'], ['CPU', 'cpu_temp', '--s3']].filter(t => has(t[1]));
    const tempAlertHlines = (() => {
      const m = customAlerts.filter(r => r.unit === '°C' && /(gpu temp|gpu memory junction|cpu \(tctl|cpu package|cpu die)/i.test(r.name));
      if (!m.length) return [];
      const gpu = m.filter(r => /gpu temp/i.test(r.name));
      const pool = gpu.length ? gpu : m;
      const pick = pool.find(r => r.id === 'gpu_temp_crit') || [...pool].sort((a, b) => Number(b.value) - Number(a.value))[0];
      const tag = /gpu memory/i.test(pick.name) ? 'VRAM alert' : /cpu/i.test(pick.name) ? 'CPU alert' : 'GPU alert';
      return [{ y: pick.value, color: '--warning', dash: [4, 3], includeIfNear: true, label: `${tag} ${pick.op === '<' ? '<' : '>'} ${fmt(pick.value, 1)} °C` }];
    })();
    if (temps.length) def('temps', 'Temperatures', () => ['Temperatures', '°C', { x, height: 130, fmtY: v => fmt(v, 1), bands: tb, series: temps.map(t => ({ name: t[0], color: t[2], values: se[t[1]] })),
      hlines: tempAlertHlines }]);
    const loads = [['CPU total', 'cpu_usage', '--s1'], ['Busiest CPU thread', 'cpu_max_thread', '--s2']].filter(t => has(t[1]));
    if (loads.length) def('cpu_load', 'CPU load', () => ['CPU load', '%', { x, height: 110, yMin: 0, yMax: 100, fmtY: v => fmt(v), bands: tb, series: loads.map(t => ({ name: t[0], color: t[2], values: se[t[1]] })),
      hlines: alertHlines(r => r.unit === '%' && /(total cpu usage|max cpu.*usage)/i.test(r.name)) }]);
    const cpu = [['Average core', 'cpu_eff_clock', '--s1'], ['Fastest core', 'cpu_core_max', '--s2']].filter(t => has(t[1]));
    if (cpu.length) def('cpu_clock', 'CPU clock', () => ['CPU clock', 'MHz', { x, height: 100, fmtY: v => fmt(v), yZero: true, bands: tb, series: cpu.map(t => ({ name: t[0], color: t[2], values: se[t[1]] })),
      hlines: alertHlines(r => r.unit === 'MHz' && /core.*clock/i.test(r.name) && !/gpu/i.test(r.name)) }]);
    if (has('disk_read')) def('disk', 'Disk reads', () => ['Disk reads (all drives)', 'MB/s', { x, height: 80, fmtY: v => fmt(v), yZero: true, bands: tb, series: [{ name: 'Disk reads', color: '--s1', values: se.disk_read }] }]);
  }
  const kt = ts.kernel;
  if (kt && kt.t && kt.t.length) def('driver', 'Driver interruptions', () => ['Driver interruptions (DPC + interrupt time)', '%', { x: toMin(kt.t), height: 90, yZero: true, fmtY: v => fmt(v, v < 10 ? 1 : 0), bands: tb,
    series: [{ name: 'Busiest core', color: '--s2', values: kt.core, width: 1.2 }, { name: 'Whole CPU', color: '--s1', values: kt.total }] }]);
  const ht = ts.hdr;
  if (ht && ht.t && ht.t.length) def('hdr', 'HDR brightness', () => ['HDR brightness (real Windows output)', 'nits', { x: toMin(ht.t), height: 120, yZero: true, fmtY: v => fmt(v), bands: tb,
    series: [
      ...(ht.abs_peak ? [{ name: 'Single-pixel peak', color: '--s3', values: ht.abs_peak, width: 1.5 }] : []),
      { name: 'Top 0.1% highlight', color: '--s2', values: ht.peak, width: 1.3 },
      { name: 'Scene average', color: '--s1', values: ht.avg },
    ],
    hlines: (sm.hdr && sm.hdr.target_nits) ? [{ y: sm.hdr.target_nits, color: '--good-ink', dash: [4, 3], includeIfNear: true, label: `Target ${fmt(sm.hdr.target_nits)} nits` }] : [] }]);
  if (se && has('conn_pin_max')) def('pin', 'Highest 12V pin current', () => ['Highest 12V pin current', 'A', { x: sx, height: 90, fmtY: v => fmt(v, 2), yZero: true, bands: tb, series: [{ name: 'Highest pin', color: '--s1', values: se.conn_pin_max }],
    hlines: [...pinHlines, ...alertHlines(r => r.unit === 'A' && /pin/i.test(r.name))] }]);
  const layout = s.graph_layout || {};
  (layout.custom || []).forEach(c => def('c:' + c.id, c.title, null, c));
  defs.forEach(d => { if (!d.build) d.custom = (layout.custom || []).find(c => 'c:' + c.id === d.id); });
  const order = layout.order || [];
  const pos = id => { const i = order.indexOf(id); return i < 0 ? 1000 + defs.findIndex(d => d.id === id) : i; };
  const shown = defs.filter(d => !(layout.hidden || []).includes(d.id)).sort((a, b) => pos(a.id) - pos(b.id));
  const pending = [];
  shown.forEach(d => {
    if (d.build) { const r = d.build(); if (r) lane(r[0], r[1], r[2]); return; }
    const box = document.createElement('div'); box.className = 'lane';
    box.innerHTML = `<div class="lane-h"><span>${esc(d.name)}</span><span class="muted">${esc(d.custom.unit || '')}</span></div><div class="muted small" style="padding:8px 0 10px 50px">Loading from the HWiNFO log</div>`;
    lanes.append(box); pending.push([d, box]);
  });
  const axis = () => L.forEach((c, i) => { c.o.xAxis = c === L[L.length - 1]; c.draw(); });
  if (!L.length && !pending.length) lanes.innerHTML = '<p class="muted" style="padding:20px 0">No time-series data for this session.</p>';
  // last lane shows the time axis, the others don't
  axis();
  pending.forEach(async ([d, box]) => {
    try {
      const r = await api(`/api/session/sensor?id=${encodeURIComponent(s.id)}&refs=${encodeURIComponent(JSON.stringify(d.custom.sensors))}`);
      if (!box.isConnected || !lanes.isConnected) return;
      const series = r.series.filter(x => x.found).map((x, i) => ({ name: x.name.replace(/\s*\[[^\]]*\]\s*$/, ''), color: SERIES_C[i % SERIES_C.length], values: x.values }));
      if (!series.length) { box.lastElementChild.textContent = 'These sensors aren\'t in this session\'s HWiNFO log.'; return; }
      const unit = d.custom.unit || (r.series.find(x => x.found) || {}).unit || '';
      const dec = unit === 'V' ? 3 : unit === 'A' ? 2 : unit === '°C' || unit === '%' ? 1 : 0;
      const sensorNames = new Set((d.custom.sensors || []).map(x => (x.name || '').trim()));
      const customHlines = alertHlines(a => sensorNames.has((a.name || '').trim()));
      if (acfg.connector_alerts && unit === '°C' && [...sensorNames].some(n => /^(temperature in|temperature out|ext\s*\d+)\s*\[/i.test(n))) {
        customHlines.push({ y: Number(acfg.conn_temp_alert_c), label: `Alert ${fmt(acfg.conn_temp_alert_c, 0)} °C`, color: '--critical', dash: [3, 3], includeIfNear: true });
      }
      if (unit === 'A' && [...sensorNames].some(n => /pin/i.test(n))) customHlines.push(...pinHlines);
      const c = Charts.line(box.lastElementChild, { group: 'tl', brush: true, unit, fmtX: fmtMin, fmtHover: v => fmtClock(v * 60), legend: series.length > 1, tip: false, domain: span, padLeft: 50,
        x: toMin(r.t), height: 100, fmtY: v => fmt(v, dec), bands: tb, series, hlines: customHlines });
      c.title = d.name;
      const idx = [...lanes.children].indexOf(box);   // keep L in screen order, for the time axis
      const after = L.findIndex(o => [...lanes.children].indexOf(o.host.closest('.lane')) > idx);
      after < 0 ? L.push(c) : L.splice(after, 0, c);
      axis();
    } catch (e) { box.lastElementChild.textContent = e.message || 'Couldn\'t read the HWiNFO log.'; }
  });
  const orderedDefs = [...defs].sort((a, b) => pos(a.id) - pos(b.id));
  document.getElementById('tCustom').onclick = () => customiseGraphs(s, orderedDefs.map(d => ({ id: d.id, name: d.name, custom: !!d.custom })));

  const readout = document.getElementById('readout');
  const grp = Charts.group('tl');
  Charts.bindKeys('tl', lanes);
  let selStats = null, sel = null;
  const idle = () => {
    readout.innerHTML = `<div class="rt">${fmtMin(s.duration_s / 60)}</div><div class="small ink2">Hover the charts or press ←/→ to read every channel. Drag across a chart to inspect, save, ask Claude about, or exclude a stretch.</div>${trimmed ? `<div class="small ink2" style="margin-top:8px">The shaded start and end (${fmtClock(win.t0)} and ${fmtClock(win.duration - win.t1)}) aren't in this session's numbers: that's menus, loading and quitting. Change it in Settings.</div>` : ''}${(f.excluded || []).length ? `<div class="small ink2" style="margin-top:8px">Also left out, ${fmtClock(f.excluded_s)} that wasn't gameplay: ${[...new Set(f.excluded.map(e => (WHY[e.why] || '').toLowerCase()))].join(', ')}.</div>` : ''}${selHtml()}`;
    bindSel();
  };
  const selHtml = () => {
    if (!sel) return '';
    const t0s = sel[0] * 60, t1s = sel[1] * 60, lenS = Math.max(0, t1s - t0s);
    const x = selStats && selStats.frames, se_ = (selStats && selStats.sensors) || {};
    const isLocal = G.status.local !== false;
    return `<div class="sel-card"><div class="small ink2">Selected ${fmtClock(t0s)} to ${fmtClock(t1s)} (${fmtClock(lenS)})</div>
      ${selStats ? (x ? `<div class="row"><span>Smoothness</span><b>${fmt(x.score)}</b></div><div class="row"><span>Average</span><b>${fmt(x.avg_fps)} fps</b></div>
      <div class="row"><span>1% low</span><b>${fmt(x.p1_low_fps)} fps</b></div><div class="row"><span>0.1% low</span><b>${fmt(x.p01_low_fps)} fps</b></div>
      <div class="row"><span>Hitches</span><b>${fmt(x.hitches_per_min, 1)}/min</b></div>` : '<div class="small muted">Per-frame data isn\'t available for this stretch.</div>') +
      (se_.gpu_clock || se_.gpu_eff_clock ? `<div class="row"><span>GPU clock</span><b>${fmt((se_.gpu_clock || se_.gpu_eff_clock).avg)} MHz</b></div>` : '') +
      (se_.gpu_power ? `<div class="row"><span>GPU power</span><b>${fmt(se_.gpu_power.avg)} W</b></div>` : '') +
      (se_.gpu_temp ? `<div class="row"><span>GPU peak</span><b>${fmt(se_.gpu_temp.max)} °C</b></div>` : '') : '<div class="small muted">Working it out</div>'}
      <div class="sel-acts">
        <button class="btn" data-zoomsel>Zoom in</button>
        <button class="btn primary" data-asksel title="Open this exact stretch in Claude with a high-resolution timeline">Ask Claude</button>
        ${isLocal ? '<button class="btn" data-savesel title="Save this stretch as a benchmark run you can compare later">Save as run</button>' : ''}
        ${isLocal && s.has_frames ? '<button class="btn" data-exclsel title="Leave this stretch out of the session\'s averages and recalculate">Exclude stretch</button>' : ''}
        <button class="btn ghost" data-clearsel>Clear</button>
      </div></div>`;
  };
  const bindSel = () => {
    const z = readout.querySelector('[data-zoomsel]'), c = readout.querySelector('[data-clearsel]');
    const ask = readout.querySelector('[data-asksel]'), sv = readout.querySelector('[data-savesel]'), ex = readout.querySelector('[data-exclsel]');
    if (z) z.onclick = () => zoomTo(sel);
    if (c) c.onclick = () => { grp.sel = null; sel = null; L.forEach(x => x.overlay()); idle(); syncButtons(); };
    if (ask) ask.onclick = () => sel && askClaude(s, [sel[0] * 60, sel[1] * 60]);
    if (sv) sv.onclick = () => {
      if (!sel) return;
      const t0 = sel[0] * 60, t1 = sel[1] * 60;
      const defName = `Run ${segs.length + 1} (${fmtClock(t0)}–${fmtClock(t1)})`;
      modal(`<h2>Save stretch as benchmark run</h2>
        <p class="ink2 small">Saves ${fmtClock(t0)} to ${fmtClock(t1)} (${fmtClock(t1 - t0)}) so it appears in the Benchmark runs table and can be compared frame-by-frame with other runs or sessions.</p>
        <label class="small ink2" style="display:grid;gap:4px">Run name<input type="text" id="srName" value="${esc(defName)}" maxlength="60"></label>
        <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn primary" id="srSave">Save run</button></div>`, (box, close) => {
        const inp = box.querySelector('#srName');
        box.querySelector('[data-x]').onclick = close;
        const goSave = async () => {
          const btn = box.querySelector('#srSave'); btn.disabled = true; btn.textContent = 'Saving...';
          try {
            await post('/api/session/segment', { id: s.id, action: 'add', t0, t1, name: inp.value.trim() || defName });
            close(); toast('Benchmark run saved'); route(true);
          } catch (e) { btn.disabled = false; btn.textContent = 'Save run'; toast(e.message, 5000); }
        };
        box.querySelector('#srSave').onclick = goSave;
        inp.addEventListener('keydown', e => { if (e.key === 'Enter') goSave(); });
        inp.select();
      });
    };
    if (ex) ex.onclick = async () => {
      if (!sel) return;
      const t0 = sel[0] * 60, t1 = sel[1] * 60;
      const ok = await confirmBox('Exclude this stretch?',
        `Leave ${fmtClock(t0)} to ${fmtClock(t1)} (${fmtClock(t1 - t0)}) out of this session's FPS, lows and smoothness, and recalculate now? You can restore it anytime from the "This session" card.`,
        'Exclude & recalculate');
      if (!ok) return;
      toast('Recalculating session...', 6000);
      try {
        await post('/api/session/exclude', { id: s.id, action: 'add', t0, t1 });
        toast('Stretch excluded'); route(true);
      } catch (e) { toast(e.message, 5000); }
    };
  };
  const zoomTo = (d) => { if (L.length) L[0].zoom(d); syncButtons(); };
  const syncButtons = () => {
    const panBtn = document.getElementById('tPan'), backBtn = document.getElementById('tBack');
    document.getElementById('tZoom').disabled = !sel;
    document.getElementById('tReset').disabled = !grp.domain;
    if (backBtn) backBtn.disabled = !grp.zoomStack.length && !grp.domain;
    if (panBtn) { panBtn.disabled = !grp.domain; panBtn.classList.toggle('on', !!(grp.domain && grp.panMode)); }
  };
  grp.onCursor = (xv) => {
    if (xv == null) return idle();
    const rows = L.map(c => ({ title: c.title, vals: c.valuesAt(xv) }));
    readout.innerHTML = `<div class="rt">${fmtClock(xv * 60)}</div>` + rows.map(r => `<div><div class="small muted">${esc(r.title)}</div>${r.vals.map(v => `<div class="row"><span><i style="background:${v.color}"></i>${esc(v.name)}</span><b>${v.value == null ? '–' : (v.fmt ? v.fmt(v.value) : v.value)} <small class="muted">${esc(v.unit || '')}</small></b></div>`).join('')}</div>`).join('');
  };
  grp.onSelect = async (range) => {
    sel = range; selStats = null; syncButtons(); idle();
    if (!range) return;
    try { selStats = await api(`/api/session/range?id=${encodeURIComponent(s.id)}&t0=${range[0] * 60}&t1=${range[1] * 60}`); } catch (e) { selStats = {}; }
    if (sel === range) idle();
  };
  grp.onZoom = () => syncButtons();
  document.getElementById('tZoom').onclick = () => sel && zoomTo(sel);
  document.getElementById('tBack').onclick = () => { if (L.length) L[0].zoomBack(); syncButtons(); };
  document.getElementById('tReset').onclick = () => zoomTo(null);
  document.getElementById('tPan').onclick = () => { if (!grp.domain) return; grp.panMode = !grp.panMode; syncButtons(); };
  $app.querySelectorAll('[data-run]').forEach(btn => btn.onclick = () => {
    const sg = segs[+btn.dataset.run]; const r = [sg.t0 / 60, sg.t1 / 60];
    grp.sel = r; L.forEach(c => c.overlay()); grp.onSelect(r);
    document.getElementById('lanes').scrollIntoView({ behavior: 'smooth', block: 'start' });
    setTimeout(() => Charts.flash('tl'), 240);
  });
  $app.querySelectorAll('[data-rm-run]').forEach(btn => btn.onclick = async () => {
    const idx = +btn.dataset.rmRun, sg = segs[idx];
    if (!await confirmBox('Remove saved run?', `Remove "${sg ? sg.name : 'this run'}" from this session?`, 'Remove', true)) return;
    try { await post('/api/session/segment', { id: s.id, action: 'remove', index: idx }); toast('Run removed'); route(true); } catch (e) { toast(e.message, 5000); }
  });
  $app.querySelectorAll('[data-rm-excl]').forEach(btn => btn.onclick = async () => {
    const idx = +btn.dataset.rmExcl;
    toast('Recalculating session...', 6000);
    try { await post('/api/session/exclude', { id: s.id, action: 'remove', index: idx }); toast('Stretch restored'); route(true); } catch (e) { toast(e.message, 5000); }
  });
  idle();

  // ---------------- distribution, V/F, cores
  if (fr && fr.hist) {
    const H = fr.hist.filter(h => h.lo < 100);
    Charts.bars(document.getElementById('hist'), { labels: H.map(h => `${h.lo}-${h.hi}`), values: H.map(h => h.pct), fmt: v => fmt(v, v < 1 ? 1 : 0) + '%', height: 210, yCap: 100, labelMin: 2,
      tipLabel: i => `${H[i].lo}-${H[i].hi} ms (${fmt(1000 / H[i].hi)} to ${H[i].lo ? fmt(1000 / H[i].lo) : 'max'} fps)` });
  } else document.getElementById('hist').innerHTML = '<p class="muted">No frame data.</p>';
  const vf = ts.vf;
  const cvf = sm.crash_vf;
  if (vf && vf.v && vf.v.length) Charts.scatter(document.getElementById('vf'), { series: [{ name: 'Samples', color: '--s1', points: vf.v.map((v, i) => [v, vf.clk[i]]) },
    ...(cvf && cvf.v ? [{ name: 'Crash', color: '--critical', marker: true, points: [[cvf.v, cvf.clk, `${CRASH_VF[cvf.kind] || 'Crash'} at ${fmtClock(cvf.t)}`]] }] : [])], height: 250,
    fmtX: v => fmt(v, 3), fmtY: v => fmt(v), unitX: 'V', unitY: 'MHz', xTitle: 'GPU core voltage (V)' });
  else document.getElementById('vf').innerHTML = '<p class="muted">Needs GPU voltage and clock sensors in the HWiNFO log.</p>';
  const st = f.stutter;
  if (st && document.getElementById('stBars')) {
    const tot = Math.max(1, st.events), B = [['CPU side', st.cpu], ['GPU side', st.gpu], ['Waiting', st.wait], ['Unclear', st.unclear]].filter(b => st.classified || b[0] === 'Unclear');
    Charts.bars(document.getElementById('stBars'), { labels: B.map(b => b[0]), values: B.map(b => b[1] / tot * 100), fmt: v => fmt(v) + '%', height: 170, yCap: 100,
      tipLabel: i => `${B[i][0]}: ${B[i][1]} of ${st.events} stutter moments` });
  }
  const vr = (sm.sensors || {}).vf_residency;
  if (vr && document.getElementById('vfres')) Charts.bars(document.getElementById('vfres'), { labels: vr.map(p => fmt(p.v, 3)), labelStep: 'auto', values: vr.map(p => p.pct), fmt: v => fmt(v, v < 10 ? 1 : 0) + '%', height: 160, yCap: 100, labelMin: 4,
    tipLabel: i => `${fmt(vr[i].v, 3)} V: ${fmt(vr[i].clk)} MHz typical (${fmt(vr[i].clk_min)} to ${fmt(vr[i].clk_max)})` });
  $app.querySelectorAll('[data-hitch]').forEach(row => row.onclick = () => {
    const t = +row.dataset.hitch, r = [Math.max(0, t - 6) / 60, (t + 6) / 60];
    zoomTo(r);
    setTimeout(() => { grp.sel = r; L.forEach(c => c.overlay()); grp.onSelect(r); Charts.flash('tl'); }, 260);
    document.getElementById('lanes').scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  const pins = (sm.sensors || {}).conn_pins;
  if (pins && pins.length && document.getElementById('pins')) Charts.bars(document.getElementById('pins'), { labels: pins.map(p => p.label), height: 190, unit: 'A', fmt: v => fmt(v, 2),
    hlines: pinHlines,
    series: [{ name: 'Peak', color: '--s1', values: pins.map(p => p.max) }, { name: 'Average', color: '--s2', values: pins.map(p => p.avg) }] });
  const cores = (sm.sensors || {}).cpu_cores;
  if (cores && cores.length) {
    const effAvg = (sens.cpu_eff_clock || {}).avg;
    const coreHlines = effAvg != null && isFinite(effAvg) && effAvg > 100
      ? [{ y: effAvg, label: `All-core avg ${fmt(effAvg)} MHz`, color: '--ink-3', alpha: .65, dash: [4, 4] }] : [];
    Charts.bars(document.getElementById('cores'), { labels: cores.map(c => `Core ${c.core}`), height: 205, unit: 'MHz', fmt: v => fmt(v),
      hlines: coreHlines,
      series: [{ name: 'Peak', color: '--s1', values: cores.map(c => c.peak) }, { name: 'Average', color: '--s2', values: cores.map(c => c.avg) }] });
  } else document.getElementById('cores').innerHTML = '<p class="muted">No per-core clocks in the HWiNFO log.</p>';
};

// the hardware gauges at the top of a session (temps, load, 12V pin) as plain data: the page draws them as
// ring gauges below, and the share card (share.js) draws the same ones on its canvas
function vitalsData(sens, f) {
  const g = (k, field = 'load_avg') => {
    const x = sens[k]; if (!x) return null;
    return x[field] != null ? x[field] : x.avg;
  };
  const items = [];
  if (sens.gpu_load) {
    const v = g('gpu_load', 'avg');
    items.push({ value: v, max: 100, unit: '%', dec: 0, color: 'var(--s1)', label: 'GPU load', tip: TIPS.gpuload,
      foot: f && f.gpu_busy_ratio != null ? `${fmt(f.gpu_busy_ratio)}% busy/frame` : `peak ${fmt(sens.gpu_load.max)}%` });
  }
  if (sens.gpu_temp) {
    const v = g('gpu_temp');
    items.push({ value: v, max: 95, unit: '°C', dec: 0, color: gaugeColor('gpu_temp', sens.gpu_temp.max), label: 'GPU temp', tip: TIPS.gputemp,
      foot: `peak ${fmt(sens.gpu_temp.max, 0)} °C` });
  }
  if (sens.gpu_mem_temp) {
    const v = g('gpu_mem_temp');
    items.push({ value: v, max: 110, unit: '°C', dec: 0, color: gaugeColor('gpu_mem_temp', sens.gpu_mem_temp.max), label: 'GPU memory', tip: TIPS.vramtemp,
      foot: `peak ${fmt(sens.gpu_mem_temp.max, 0)} °C` });
  }
  if (sens.cpu_temp) {
    const v = g('cpu_temp', 'avg');
    items.push({ value: v, max: 100, unit: '°C', dec: 0, color: gaugeColor('cpu_temp', sens.cpu_temp.max), label: 'CPU temp', tip: TIPS.cputemp,
      foot: `peak ${fmt(sens.cpu_temp.max, 0)} °C` });
  }
  if (sens.cpu_max_thread || sens.cpu_usage) {
    const thr = sens.cpu_max_thread, u = sens.cpu_usage;
    const v = thr ? thr.avg : u.avg;
    items.push({ value: v, max: 100, unit: '%', dec: 0, color: gaugeColor('cpu_load', v), label: thr ? 'Top CPU thread' : 'CPU load', tip: thr ? TIPS.topthread : TIPS.cpuload,
      foot: thr && u ? `total ${fmt(u.avg, 0)}% · peak ${fmt(thr.max, 0)}%` : `peak ${fmt((thr || u).max, 0)}%` });
  }
  if (sens.conn_pin_max && sens.conn_pin_max.max != null) {
    const pk = sens.conn_pin_max.max;
    items.push({ value: pk, max: 10, unit: 'A', dec: 2, color: gaugeColor('pin', pk), label: 'Peak 12V pin', tip: TIPS.pinmax,
      foot: pk > 9.2 ? 'over 9.2 A rating' : 'rated 9.2 A' });
  }
  return items;
}
// compact row of circular hardware gauges at the top of a session
function vitalsStrip(sens, f) {
  const items = vitalsData(sens, f);
  if (!items.length) return '';
  return `<div class="sec vitals">${items.map(x => `<div class="vital-card">${ringGauge({ ...x, size: 'sm', roll: true })}</div>`).join('')}</div>`;
}

// CPU overview + per-core breakdown (paired beside Setup so the card is dense, balanced and useful for tuning)
function cpuCard(f, sens, sm) {
  const cores = (sm.sensors || {}).cpu_cores || [];
  const boost = sens.cpu_core_max, clk = sens.cpu_clock, eff = sens.cpu_eff_clock;
  const temp = sens.cpu_temp, ccd = sens.cpu_ccd_temp, pwr = sens.cpu_power, vcore = sens.cpu_vcore;
  const usage = sens.cpu_usage, thr = sens.cpu_max_thread, throt = sens.cpu_throttle;
  const ram = sens.ram_used, ramL = sens.ram_load;

  const kpis = [];
  if (boost || clk) {
    const top = boost ? (boost.p99 ?? boost.max) : clk.max;
    const sub = clk && clk.avg ? `avg core ${fmt(clk.avg)} MHz` : (eff && eff.avg ? `avg eff ${fmt(eff.avg)} MHz` : '');
    kpis.push({ l: 'Boost clock', v: fmt(top), u: 'MHz', s: sub, tip: TIPS.cpuboost });
  }
  if (thr || usage) {
    const v = thr ? thr.avg : usage.avg;
    const sub = thr && usage ? `peak ${fmt(thr.max)}% · total ${fmt(usage.avg)}%` : (thr ? `peak ${fmt(thr.max)}%` : `peak ${fmt(usage.max)}%`);
    kpis.push({ l: thr ? 'Busiest thread' : 'CPU usage', v: fmt(v, 0), u: '%', s: sub, tip: thr ? TIPS.topthread : TIPS.cpuload });
  }
  if (temp) {
    const sub = ccd && ccd.max != null ? `peak ${fmt(temp.max, 1)} °C · CCD ${fmt(ccd.max, 1)} °C` : `peak ${fmt(temp.max, 1)} °C`;
    kpis.push({ l: 'Temperature', v: fmt(temp.avg, 1), u: '°C', s: sub, tip: TIPS.cputemp });
  }
  if (pwr) {
    const sub = `peak ${fmt(pwr.max, 1)} W` + (vcore && vcore.avg ? ` · ${fmt(vcore.avg, 3)} V` : '');
    kpis.push({ l: 'Package power', v: fmt(pwr.avg, 1), u: 'W', s: sub, tip: 'Total electrical power used by the whole CPU chip (cores, cache, and memory controller).' });
  }

  const rows = [];
  if (f && f.cpu_busy_ms != null && f.gpu_busy_ms != null) {
    const ratio = f.gpu_busy_ms / Math.max(0.05, f.cpu_busy_ms);
    const note = f.limiter === 'cpu' ? 'CPU-limited' : f.limiter === 'fps_cap' ? (ratio >= 1.5 ? 'plenty of CPU headroom' : 'held by frame cap')
      : ratio >= 1.4 ? 'plenty of CPU headroom' : ratio <= 0.85 ? 'CPU doing the heavy work' : 'close to GPU pace';
    rows.push(['Frame work', `CPU busy ${fmt(f.cpu_busy_ms, 2)} ms vs GPU ${fmt(f.gpu_busy_ms, 2)} ms (${note})`, false, TIPS.cpubusy]);
  }
  if (cores.length) {
    const byAvg = [...cores].sort((a, b) => (b.avg || 0) - (a.avg || 0));
    const top = byAvg[0];
    if (top && top.avg >= 150) {
      const active = cores.filter(c => (c.avg || 0) >= top.avg * 0.45).length;
      const spread = active <= 2 ? 'heavily single-thread' : active <= Math.ceil(cores.length / 2) ? 'moderate multi-thread' : 'well spread across cores';
      rows.push(['Core scaling', `${active} of ${cores.length} cores active (${spread}) · busiest Core ${top.core} at ${fmt(top.avg)} MHz avg`, false, 'How many CPU cores the game actually kept busy. Some games rely heavily on 1–2 cores; others spread work across all cores.']);
    }
  }
  if (vcore && vcore.avg != null) {
    rows.push(['Core voltage', `${fmt(vcore.avg, 3)} V avg (${fmt(vcore.min, 3)} to ${fmt(vcore.max, 3)} V)`, false, 'Voltage powering the CPU cores (Vcore). Lower voltage at the same clock speed means cooler temps and less power.']);
  }
  if (throt && throt.pct != null) {
    rows.push(['Thermal throttling', throt.pct > 0 ? badge(throt.pct >= 5 ? 'serious' : 'warning', `${fmt(throt.pct, 1)}% of the time`) : badge('good', 'None'), true, TIPS.cputhrottle]);
  }
  if (ram && ram.max != null) {
    const gb = ram.max / 1024;
    rows.push(['System RAM', `${fmt(gb, 1)} GB peak` + (ramL && ramL.max != null ? ` (${fmt(ramL.max, 0)}% of RAM)` : '')]);
  }

  const headNote = cores.length
    ? `${cores.length} cores${throt && throt.pct > 0 ? ` · throttled ${fmt(throt.pct, 1)}%` : (eff && eff.avg ? ` · ${fmt(eff.avg)} MHz eff avg` : '')}`
    : 'processor summary';

  return `<div class="card cpu-card">
    <div class="sec-h" style="margin-bottom:0"><h2>CPU</h2><span class="muted">${esc(headNote)}</span></div>
    ${kpis.length ? `<div class="cpu-kpis">${kpis.map(k => `<div class="k"><div class="l">${esc(k.l)}${k.tip ? ' ' + info(k.tip) : ''}</div><div class="v">${esc(k.v)}<small>${esc(k.u)}</small></div>${k.s ? `<div class="s">${esc(k.s)}</div>` : ''}</div>`).join('')}</div>` : ''}
    ${rows.length ? `<div class="kv small">${rows.map(r => `<div>${esc(r[0])}${r[3] ? ' ' + info(r[3]) : ''}</div><div class="tnum">${r[2] ? r[1] : esc(r[1])}</div>`).join('')}</div>` : ''}
    <div class="cpu-chart-wrap">
      <div class="sec-h" style="margin-bottom:6px"><span class="small ink2" style="font-weight:600">Per-core effective clock ${info('Real average speed of each individual CPU core, counting brief sleep moments. Cores doing the main game work show taller bars.')}</span><span class="muted small">peak and average, MHz</span></div>
      <div id="cores"></div>
    </div>
  </div>`;
}

// MSI Afterburner profile read while playing (abprofile.py): [[seconds in, slot or null], ...]
// "Since last time": a mod list that changed reads better as what came and went than as two long lists
function chgVal(c) {
  if (c.what === 'Mods spotted') {
    const L = v => v === 'none' ? [] : String(v || '').split(/,\s*(?![^()]*\))/).map(x => x.trim()).filter(Boolean);
    const a = L(c.from), b = L(c.to), add = b.filter(x => !a.includes(x)), gone = a.filter(x => !b.includes(x));
    if (add.length || gone.length) return `<span class="chg-set" title="${esc(`Before: ${c.from}. Now: ${c.to}.`)}">${add.length ? `<b>+ ${add.map(esc).join(', ')}</b>` : ''}${add.length && gone.length ? '<br>' : ''}${gone.length ? `<span class="muted">− ${gone.map(esc).join(', ')}</span>` : ''}</span>`;
  }
  if (c.what === 'Overclock profile' && c.to) return `<span class="muted">${esc(c.from)}</span> to <a class="sub-link" href="#/lab/profiles/${encodeURIComponent(c.to)}" title="Open it in the Overclock lab">${esc(c.to)}</a>`;
  return `<span class="muted">${esc(c.from)}</span> to <b>${esc(c.to)}</b>`;
}
function abNote(ab) {
  const L = ab && ab.log; if (!L || !L.length) return '';
  const nm = x => x ? `Profile ${x}` : 'settings not saved in any profile';
  if (L.length === 1) return `<p class="small ink2">MSI Afterburner: ${L[0][1] ? `<b>${nm(L[0][1])}</b> for the whole session` : 'the applied settings weren’t saved in any profile slot, so the profile above is the one you picked'}.</p>`;
  return `<p class="small ink2">MSI Afterburner: ${L.map((x, i) => `${i ? `${fmtClock(x[0])} ` : ''}<b>${nm(x[1])}</b>`).join(' → ')}. Tagged with the one that ran longest.</p>`;
}

// time spent holding the fps cap (frames._cap_time on the server)
function capRows(f) {
  const c = f && f.cap_time;
  if (!c) return f && f.frames ? `<div>Time at fps cap</div><div class="muted">${(f.active_s || 0) < 60 ? 'Too short to check' : 'No fps cap found'}</div>` : '';
  const tip = `Share of the counted play time, in 1-second steps, that ran at ${fmt(c.cap_fps)} fps (or within 1.5% of it). With frame generation this is the output rate you saw.`;
  const rows = [[`Time at fps cap ${info(tip)}`, `<b class="tnum">${fmt(c.at_cap_pct, 1)}%</b> at ${fmt(c.cap_fps)} fps`]];
  if (c.below_cap_gpu_pct != null) rows.push([`Below cap, GPU maxed ${info('Time under the cap with the GPU over 95% busy: the part a lower render resolution or a DLSS step could win back. The rest of the time under the cap is CPU, loading or cutscenes.')}`,
    `<span class="tnum">${fmt(c.below_cap_gpu_pct, 1)}%</span> of the time`]);
  return rows.map(([k, x]) => `<div>${k}</div><div>${x}</div>`).join('');
}

// were the hitches in step with HWiNFO's polling, or with any other timer? (frames.rhythm on the server)
function rhythmRows(fr) {
  const rh = fr && fr.rhythm; if (!rh) return '';
  const pl = rh.poll, bt = rh.scan, rows = [];
  let v;
  if (!pl) v = rh.events < 12 ? `Too few stutter moments to check (${rh.events})` : '';
  else if (pl.beat) v = `${badge('warning', 'Linked')} hitches kept time with HWiNFO's ${fmt(pl.period, 1)} s polling`;
  else if (pl.p < 0.05) v = `Possibly linked (${pl.events} stutter moments checked), worth watching`;
  else if (pl.events >= 20) v = `${badge('good', 'Not linked')} ${pl.events} stutter moments checked`;
  else v = `No sign of a link (${pl.events} stutter moments, a small sample)`;
  if (v) rows.push([`Hitches vs sensor polling ${info(TIPS.rhythm)}`, v]);
  if (bt && bt.beat && !(pl && pl.beat && Math.abs(bt.period / pl.period - 1) < 0.03)) rows.push([`Steady hitch beat ${info('Stutters repeated on a regular timer — often caused by a background monitoring tool, RGB software, or polling interval.')}`, `about every ${fmt(bt.period, 1)} s`]);
  return rows.map(([k, x]) => `<div>${k}</div><div>${x}</div>`).join('');
}

// each 12V-2x6 pin on its own (WireView and cards that report per-pin current)
function pinCard(se, sens) {
  const P = se.conn_pins;
  if (!P || P.length < 2) return '';
  const top = P.reduce((a, p) => p.max > a.max ? p : a, P[0]);
  const avgs = P.map(p => p.avg), sp = sens.conn_pin_spread || {}, ct = sens.conn_temp, cp = sens.conn_power;
  const bal = sens.conn_pin_balance, over = (sens.conn_pin_max || {}).over_rating_s || 0;
  const lvl = top.max >= 9.8 ? badge('critical', 'well over the rating') : top.max > 9.2 ? badge('warning', `over 9.2 A for ${fmt(over)} s`) : badge('good', 'within the rating');
  const balLvl = !bal ? '' : bal.avg >= 12 ? badge('warning', 'uneven') : badge('good', 'even');
  const faults = se.conn_faults || [];
  const rows = [
    [`Highest peak ${info(TIPS.pinmax)}`, `${esc(top.label)}, ${fmt(top.max, 2)} A ${lvl}`],
    ['Average per pin', `${fmt(Math.min(...avgs), 2)} to ${fmt(Math.max(...avgs), 2)} A`],
    bal && bal.avg != null ? [`Busiest pin vs average pin ${info(TIPS.pinbalance)}`, `+${fmt(bal.avg, 1)}% on average, +${fmt(bal.p95, 1)}% on the worst 5% of seconds ${balLvl}`] : null,
    sp.avg != null ? [`Gap, busiest to quietest ${info(TIPS.pinspread)}`, `${fmt(sp.load_avg != null ? sp.load_avg : sp.avg, 2)} A on average${sp.load_avg != null ? ' while gaming' : ''}, ${fmt(sp.max, 2)} A at the worst moment`] : null,
    ct && ct.max != null ? [`Connector temperature ${info(TIPS.wireview)}`, `${fmt(ct.max)} °C at most`] : null,
    cp && cp.avg != null ? ['Connector power', `${fmt(cp.avg)} W average, ${fmt(cp.max)} W peak`] : null,
    [`WireView alarms ${info('Built-in hardware fault alerts reported by a Thermal Grizzly WireView power monitor.')}`, faults.length ? esc(faults.join(', ')) : 'none'],
  ].filter(Boolean);
  return `<div class="sec card"><div class="sec-h"><h2>12V-2x6 connector ${info(TIPS.conn12v)}</h2><span class="muted">current on each pin: averages over the counted part, peaks over the whole session. Rated 9.2 A per pin</span></div>
    <div class="grid g2" style="align-items:center"><div id="pins"></div>
      <div class="kv">${rows.map(([k, v]) => `<div>${k}</div><div class="tnum">${v}</div>`).join('')}</div></div></div>`;
}

// 'NVIDIA driver', 'AMD driver'... as the server names it (context.driver_label)
function driverLabel(ctx) {
  const n = String((ctx || {}).gpu_name || '');
  const m = (ctx || {}).gpu_make || (/nvidia|geforce|\brtx\b|\bgtx\b/i.test(n) ? 'nvidia' : /radeon|\bamd\b/i.test(n) ? 'amd' : /intel|\barc\b/i.test(n) ? 'intel' : '');
  return { nvidia: 'NVIDIA driver', amd: 'AMD driver', intel: 'Intel driver' }[m] || 'Graphics driver';
}
function setupRows(s, f, ctx, sm) {
  const fp = sm.fingerprint || {};
  const rows = [
    ['GPU', ctx.gpu_name], [driverLabel(ctx), ctx.driver], ['Power limit', ctx.power_limit_w ? `${fmt(ctx.power_limit_w)} W (default ${fmt(ctx.power_default_w)} W)` : null, TIPS.powerlimit],
    ['PCIe link', ctx.pcie_width_now ? `Gen ${fmt(ctx.pcie_gen_now)} x${fmt(ctx.pcie_width_now)} while playing` : (ctx.pcie_width_max ? `up to Gen ${fmt(ctx.pcie_gen_max)} x${fmt(ctx.pcie_width_max)}` : null), TIPS.pcie],
    ['Resizable BAR', ctx.rebar == null ? null : (ctx.rebar ? 'On' : 'Off'), TIPS.rebar], ['VBIOS', ctx.vbios, TIPS.vbios], ['Game version', ctx.game_exe_version],
    ...Object.entries(ctx.upscaler_dlls || {}), ['Mods spotted', (ctx.mods_detected || []).join(', ') || null],
    ['Measured memory clock', fp.mem_clock ? `${fmt(fp.mem_clock)} MHz` : null, TIPS.vramoc], ['Highest GPU voltage', fp.v_max ? `${fmt(fp.v_max, 3)} V at ${fmt(fp.clk_at_vmax)} MHz` : null, TIPS.gpuvolt],
    ['Fastest CPU core', fp.cpu_boost ? `${fmt(fp.cpu_boost)} MHz` : null, TIPS.cpuboost],
    ['Monitor', sm.display ? `${sm.display.name || ''} ${sm.display.width ? `${sm.display.width}x${sm.display.height}` : ''} at ${fmt(sm.display.hz)} Hz`.trim() : null],
    ['HDR calibration', sm.hdr && sm.hdr.status !== 'sdr' && sm.hdr.abs_peak_nits != null ? `${fmt(sm.hdr.abs_peak_nits)} nits pixel peak · ${fmt(sm.hdr.peak_max_nits)} nits (0.1% area) vs ${fmt(sm.hdr.target_nits)} target — ${sm.hdr.slider_action || sm.hdr.verdict}` : null, TIPS.hdr],
    ['Present mode', f.present ? Object.entries(f.present.shares).map(([k, v]) => `${k} ${fmt(v, v < 1 ? 1 : 0)}%`).join(', ') : f.present_mode, TIPS.presentmode], ['API', f.present_runtime, 'Graphics API the game uses (DirectX 12, DirectX 11, or Vulkan).'],
    ['Display latency', f.latency ? `${fmt(f.latency.render_ms)} ms typical, ${fmt(f.latency.render_p95_ms)} ms at the 95th percentile${f.latency.display_wait_ms != null ? `, of which ${fmt(f.latency.display_wait_ms, 1)} ms waiting to be shown` : ''}` : null, 'Time from the start of rendering a frame until it is displayed on screen. Lower feels snappier.'], ['Tearing allowed', f.tearing == null ? null : (f.tearing ? 'Yes (VRR or V-Sync off)' : 'No'), 'Whether the game can update the screen mid-refresh (normal with G-SYNC/FreeSync or V-Sync off for lower input lag).'],
    ['System latency', f.pc_latency_avg_ms || f.pc_latency_ms ? `${fmt(f.pc_latency_avg_ms || f.pc_latency_ms, 1)} ms average (measured from Reflex markers, like NVIDIA's overlay)` : null, TIPS.latency],
    ['Input to photon', inputText(f), TIPS.input], ['Click to photon', f.click_latency_ms ? `${fmt(f.click_latency_ms, 1)} ms (${fmt((f.input || {}).clicks)} clicks)` : null, 'Average time from a mouse click until the game\'s response appears on screen.'],
    ['Frames on screen', f.displayed_fps ? `${fmt(f.displayed_fps)} fps` : null], ['Game process', f.process],
  ];
  return rows.filter(r => r[1] != null && r[1] !== '').map(r => `<div>${esc(r[0])}${r[2] ? ' ' + info(r[2]) : ''}</div><div>${esc(r[1])}</div>`).join('');
}

function sensorTable(sens) {
  const dd = (u) => u === 'V' ? 3 : (u === 'A' ? 2 : (u === '°C' || u === '%' ? 1 : 0));
  const out = SENSOR_GROUPS.map(([g, keys]) => {
    const ks = keys.filter(k => sens[k]); if (!ks.length) return '';
    return `<tr><td colspan="5" style="padding-top:16px"><b class="ink2" style="font-family:var(--font-num)">${g}</b></td></tr>` + ks.map(k => {
      const x = sens[k], tip = SENSOR_TIPS[k] ? ' ' + info(SENSOR_TIPS[k]) : '';
      if (x.pct != null) return `<tr><td>${esc(x.label)}${tip}</td><td class="n" colspan="4">${fmt(x.pct, 1)}% of the time</td></tr>`;
      return `<tr><td>${esc(x.label)}${tip}</td><td class="n">${fmt(x.avg, dd(x.unit))} <span class="muted">${esc(x.unit)}</span></td><td class="n">${x.load_avg != null ? fmt(x.load_avg, dd(x.unit)) : '–'}</td><td class="n">${fmt(x.min, dd(x.unit))}</td><td class="n">${fmt(x.max, dd(x.unit))}</td></tr>`;
    }).join('');
  }).join('');
  if (!out) return '<p class="muted">No HWiNFO data for this session.</p>';
  return `<div class="tablewrap"><table><thead><tr><th>Sensor</th><th class="n">Average</th><th class="n">While busy${info('Average reading only while the GPU was actively working — ignoring idle or menu dips so it reflects real gaming load.')}</th><th class="n">Min</th><th class="n">Max</th></tr></thead><tbody>${out}</tbody></table></div>`;
}

// one line of context under the headline: frame generation, latency, the monitor, warm-up, time left out.
// Plain text, so the share card (share.js) can draw the same chips; metaChips escapes them for the page.
function metaChipList(f, sm, s = {}) {
  const c = [];
  ((sm.setup || {}).label || []).filter(x => x !== 'No FG' && x !== 'SDR').forEach(x => c.push(String(x)));
  if (s.pc_power) c.push(`Whole PC about ${fmt(s.pc_power.play.wall_w)} W, ${fmtRate(s.pc_power.play.pence_per_hour)} an hour`);
  const cp = s.cap_power;
  if (cp) {
    c.push(`Held the ${cp.cap} fps cap on ${fmt(cp.gpu_power)} W${cp.gpu_busy_pct ? `, GPU busy ${fmt(cp.gpu_busy_pct)}% of each frame` : ''}`);
    if (cp.best_profile && cp.best_profile !== s.profile && cp.best_w && cp.gpu_power - cp.best_w >= 10)
      c.push(`${cp.best_profile} usually holds it on ${fmt(cp.best_w)} W`);
  }
  const fg = f.frame_gen;
  if (fg) c.push(`${fmt(fg.render_fps)} fps rendered before frame generation`);
  if (f.pc_latency_avg_ms || f.pc_latency_ms) c.push(`System latency ${fmt(f.pc_latency_avg_ms || f.pc_latency_ms)} ms`);
  const d = sm.display;
  if (d && d.hz && !((sm.setup || {}).items || {}).display) c.push(`${d.name && !/generic/i.test(d.name) ? d.name : 'Monitor'} at ${fmt(d.hz)} Hz`);
  if (sm.hdr && sm.hdr.status && sm.hdr.status !== 'sdr' && sm.hdr.abs_peak_nits != null) {
    c.push(`HDR ${fmt(sm.hdr.abs_peak_nits)} peak · ${fmt(sm.hdr.peak_max_nits)} (0.1%) — ${sm.hdr.slider_action || sm.hdr.verdict || ''}`);
  }
  if (sm.warmup) c.push(sm.warmup_counted ? 'First session after an update (counted)' : 'First session after an update, not in averages');
  if (f.excluded_s) c.push(`${fmtClock(f.excluded_s)} that wasn't gameplay left out`);
  return c;
}
function metaChips(f, sm, s = {}) {
  const c = metaChipList(f, sm, s);
  return c.length ? `<div class="chips">${c.map(x => `<span class="chip">${esc(x)}</span>`).join('')}</div>` : '';
}

const CAUSE = { cpu: 'CPU side', gpu: 'GPU side', wait: 'Waiting', unclear: 'Unclear' };
const CAUSE_TEXT = {
  streaming: 'Most stutter moments came while the game was reading from disk: it was loading the world in as you moved. That\'s the game engine, not your hardware or overclock.',
  cpu: 'Most stutter started on the CPU side: the game thread took the extra time. Typical of shader compilation or loading, and it often fades the second time through an area.',
  gpu: 'Most stutter was the GPU taking longer on certain frames: heavier effects, ray tracing or memory being shuffled.',
  wait: 'In most stutter moments the CPU was waiting rather than working: usually the driver, Windows or another program getting in the way.',
  mixed: 'No single cause stands out: the stutter moments were a mix.',
  driver: 'Most stutter moments lined up with a CPU core being tied up by drivers (network, audio, USB or storage, usually). LatencyMon, a free tool, shows which driver it is.',
};

// what was behind the stutter (gameplay.stutter_causes on the server)
function stutterCard(f) {
  const st = f.stutter;
  if (!st || st.events < 3) return '';
  const sh = st.shares || {};
  const also = [st.with_disk ? `${fmt(sh.disk)}% came with disk reads over ${fmt(st.disk_threshold)} MB/s` : null,
    st.with_vram ? `${fmt(sh.vram)}% came as VRAM use jumped` : null,
    st.with_driver ? `${fmt(sh.driver)}% came with a burst of driver activity` : null].filter(Boolean);
  const rows = (st.worst || []).map(w => `<tr class="click" data-hitch="${w.t}" title="Show on the charts"><td class="tnum">${fmtClock(w.t)}</td><td class="n">${fmt(w.ms, 1)} ms</td>
    <td class="n muted">${fmt(w.normal_ms, 1)} ms</td><td>${esc(CAUSE[w.kind] || w.kind)}</td><td>${w.disk ? badge('info', 'disk reads') : ''} ${w.vram ? badge('info', 'VRAM jump') : ''} ${w.driver ? badge('warning', 'driver burst') : ''}</td></tr>`).join('');
  return `<div class="sec card"><div class="sec-h"><h2>What was behind the stutter</h2><span class="muted">${st.events} stutter moments in the counted part ${info(TIPS.causes)}</span></div>
    <div class="grid g2" style="align-items:start"><div>${st.classified ? '<div id="stBars"></div>' : '<p class="muted">PresentMon didn\'t report CPU and GPU busy times for this game, so only the sensor links are shown.</p>'}
      ${also.length ? `<div class="chips" style="margin-top:10px">${also.map(a => `<span class="chip">${a}</span>`).join('')}</div>` : ''}
      <p class="ink2" style="margin-top:12px;max-width:62ch">${esc(CAUSE_TEXT[st.main] || '')}</p></div>
      <div><div class="small ink2" style="margin-bottom:6px">The worst moments (click one to see it on the charts)</div>
        <div class="tablewrap"><table><thead><tr><th>When</th><th class="n">Frame</th><th class="n">Normal</th><th>Where</th><th>Also</th></tr></thead><tbody>${rows}</tbody></table></div></div></div></div>`;
}

// the game's own graphics settings files (gamesettings on the server)
function settingsCard(s, sm) {
  const files = s.game_settings || [];
  const ch = sm.settings_changes || [];
  if (!files.length && !ch.length) return '<div></div>';
  const pretty = k => { let x = k.replace(/^\/+/, '').split(/[./]/).pop() || k; x = x.replace(/^(sg|r|b|f|i|n|m_)(?=[A-Z])/, ''); return x.replace(/_+/g, ' '); };
  const chg = ch.filter(c => !c.cat || c.cat === 'graphics' || c.cat === 'display');
  const changed = chg.length ? `<div class="small ink2" style="margin-bottom:6px">Changed since <a href="#/session/${encodeURIComponent(sm.settings_vs)}">the previous session</a></div>
    <div class="tablewrap"><table><thead><tr><th>Setting</th><th>Before</th><th>Now</th></tr></thead><tbody>${chg.map(c => `<tr><td title="${esc(c.file)}: ${esc(c.key)}">${esc(c.name || pretty(c.key))}${c.cat === 'display' ? ' <span class="chip" title="Changes how it looks, not how fast it runs">look only</span>' : ''}</td><td class="muted">${esc(c.from_txt || c.from)}</td><td><b>${esc(c.to_txt || c.to)}</b></td></tr>`).join('')}</tbody></table></div>`
    : `<p class="muted">${sm.settings_vs ? 'Same settings as the previous session.' : 'The first session with these settings on record, so there\'s nothing to compare yet.'}</p>`;
  const all = files.map(fl => `<details class="sets"><summary>${esc(fl.name)} <span class="muted">(${Object.keys(fl.values).length} settings)</span></summary>
    <div class="kv small">${Object.entries(fl.values).slice(0, 400).map(([k, v]) => `<div title="${esc(k)}">${esc(pretty(k))}</div><div>${esc(v)}</div>`).join('')}</div>
    <div class="small muted" style="margin-top:6px">${esc(fl.path)}</div></details>`).join('');
  return `<div class="card"><div class="sec-h"><h2>Graphics settings</h2><span class="muted">read from the game's own files after you quit</span></div>${changed}${all ? `<div style="margin-top:12px">${all}</div>` : ''}</div>`;
}

// other programs' CPU use while you played (hogs on the server)
function hogsCard(sm) {
  const H = sm.hogs || [];
  if (!H.length) return '<div></div>';
  return `<div class="card"><div class="sec-h"><h2>Background apps</h2><span class="muted">CPU they used while you played, as a share of the whole CPU</span></div>
    <div class="tablewrap"><table><thead><tr><th>Program</th><th>What it is</th><th class="n">CPU</th></tr></thead><tbody>
    ${H.map(h => `<tr class="${h.ours ? 'muted' : ''}"><td>${esc(h.name)}</td><td style="white-space:normal">${esc(h.what || '')}</td><td class="n">${fmt(h.pct, h.pct < 10 ? 1 : 0)}%</td></tr>`).join('')}
    </tbody></table></div></div>`;
}

// "Ask Claude": the session as text (brief.py on the server), dropped into a new chat in the Claude app.
// claude://claude.ai/new?q=... opens the desktop app on the PC and the mobile app on a phone, with the text in the
// message box ready to send. It's copied to the clipboard as well, in case the app doesn't fill it in.
function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text).then(() => true, () => legacyCopy(text));
  return Promise.resolve(legacyCopy(text));
}
function legacyCopy(text) {     // works over plain http on the home network too, where navigator.clipboard isn't allowed
  const ta = document.createElement('textarea'); ta.value = text; ta.setAttribute('readonly', ''); ta.style.position = 'fixed'; ta.style.opacity = '0';
  document.body.append(ta); ta.select(); let ok = false; try { ok = document.execCommand('copy'); } catch (e) { ok = false; } ta.remove(); return ok;
}
async function askClaude(s, stretch = null) {
  const id = encodeURIComponent(s.id);
  const qs = stretch ? `&t0=${encodeURIComponent(stretch[0].toFixed(1))}&t1=${encodeURIComponent(stretch[1].toFixed(1))}` : '';
  const body = stretch ? { id: s.id, t0: +stretch[0].toFixed(1), t1: +stretch[1].toFixed(1) } : { id: s.id };
  const label = stretch ? `stretch ${fmtClock(stretch[0])}–${fmtClock(stretch[1])}` : null;
  return askClaudeAbout({
    title: label ? `Ask Claude about ${label}` : 'Ask Claude about this session',
    what: label ? `the ${label} stretch written out with a fine-grained timeline` : 'this session written out',
    logs: 'the session\'s full logs',
    brief: `/api/session/brief?id=${id}${qs}`, exportUrl: '/api/session/export', exportBody: body,
    zip: `/api/session/logs.zip?id=${id}${qs}`,
  });
}
// several sessions side by side (Compare page and the compare bar)
function askClaudeCompare(ids) {
  const q = ids.map(encodeURIComponent).join(',');
  return askClaudeAbout({ title: `Ask Claude to compare ${ids.length === 2 ? 'these two sessions' : `these ${ids.length} sessions`}`,
    what: `${ids.length === 2 ? 'both sessions' : 'the sessions'} written out side by side (the first one is the reference)`, logs: 'each one\'s full logs',
    brief: `/api/compare/brief?ids=${q}`, exportUrl: '/api/compare/export', exportBody: { ids }, zip: `/api/compare/logs.zip?ids=${q}` });
}
async function askClaudeAbout(o) {
  let d;
  try { d = await api(o.brief); } catch (e) { toast(e.message || 'Couldn\'t put that into words. Try again in a moment.'); return; }
  const onPC = d.can_attach, logs = d.has_logs;
  let text = d.text;
  if (logs && !onPC) { try { text = (await api(o.brief + '&attached=zip')).text; } catch (e) { /* keep the plain one */ } }
  const app = 'claude://claude.ai/new?q=' + encodeURIComponent(text);
  const intro = !logs ? 'Some of the raw logs have been tidied away (Settings, Keep per-frame data for), so Claude gets the written summary only.'
    : onPC ? `Opens a new chat in the Claude app. The message box has ${o.what}, and ${o.logs} are attached: HWiNFO's CSV with every sensor at every poll, and PresentMon's CSV with every frame. Claude will ask you to allow the folder first.`
    : 'On your phone, links can\'t attach files. Download the logs first, then open Claude: the write-up is in the message box, and you attach the zip with the + button.';
  modal(`<h2>${esc(o.title)}</h2><p class="ink2">${intro}</p>
    <details class="sets"><summary>What the message says <span class="muted">(${(text.length / 1000).toFixed(1)}k characters)</span></summary>
      <textarea readonly style="width:100%;height:220px;font:12px/1.45 ui-monospace,Consolas,monospace;margin-top:8px;resize:vertical">${esc(text)}</textarea></details>
    <div class="acts"><button class="btn" data-x>Close</button><button class="btn" data-copy>Copy text</button>
      ${logs && onPC ? `<a class="btn" href="${esc(app)}" data-plain>Summary only</a><button class="btn primary" data-full>Open in Claude with the full logs</button>` : ''}
      ${logs && !onPC ? `<a class="btn" href="${esc(o.zip)}" download data-zip>1. Download the logs</a><a class="btn primary" href="${esc(app)}" data-plain>2. Open in Claude</a>` : ''}
      ${!logs ? `<a class="btn primary" href="${esc(app)}" data-plain>Open in Claude</a>` : ''}</div>
    <div class="small muted" data-note></div>
    <div class="field" style="margin-top:12px"><div><div class="lbl">No Claude app?</div><div class="hint">Opens claude.ai in your browser with the write-up copied: paste it into the message box with Ctrl+V.</div></div>
      <a class="btn" href="https://claude.ai/new" target="_blank" rel="noopener" data-web>Open claude.ai</a></div>`, (box, close) => {
    box.style.width = 'min(760px, 100%)';
    const note = box.querySelector('[data-note]');
    box.querySelector('[data-x]').onclick = close;
    box.querySelector('[data-copy]').onclick = async () => toast(await copyText(text) ? 'Copied. Paste it into any chat.' : 'Couldn\'t copy here: open "What the message says" and copy it yourself.');
    box.querySelector('[data-web]').onclick = () => { copyText(text); toast('The write-up is copied. Paste it into the message box with Ctrl+V.', 7000); };
    const plain = box.querySelector('[data-plain]');
    if (plain) plain.onclick = () => { copyText(text); toast('Opening Claude. The text is copied too, in case the box comes up empty.', 6000); };
    const zip = box.querySelector('[data-zip]');
    if (zip) zip.onclick = () => { note.textContent = 'Downloading. Logs for long sessions take a few seconds to pack.'; };
    const full = box.querySelector('[data-full]');
    if (full) full.onclick = async () => {
      full.disabled = true; full.textContent = 'Getting the logs ready...';
      const t0 = Date.now();
      try {
        const r = await post(o.exportUrl, o.exportBody);
        copyText(r.text);
        const mb = r.files.reduce((a, f) => a + f.bytes, 0) / 1048576;
        const csvs = r.files.filter(f => f.name.endsWith('.csv')).length;
        note.textContent = `Attached ${csvs} log file${csvs === 1 ? '' : 's'} plus the summary (${mb.toFixed(mb < 10 ? 1 : 0)} MB)${r.presentmon === 'rebuilt' ? '. PresentMon\'s own CSV wasn\'t kept for this session, so its frames are rebuilt from GameLogger\'s per-frame data.' : '.'} If Claude opens without them, they're in ${r.folder}.`;
        // the browser only lets a page open another app shortly after a click, so a slow export gets its own button
        const go = document.createElement('a'); go.className = 'btn primary'; go.href = r.link; go.textContent = 'Open in Claude';
        go.onclick = () => toast('Opening Claude. Allow the folder when it asks.', 6000);
        full.replaceWith(go);
        if (Date.now() - t0 < 4000) { go.textContent = 'Open in Claude again'; go.className = 'btn'; launch(r.link); }
        else note.textContent = 'Logs ready. ' + note.textContent;
      } catch (e) { full.disabled = false; full.textContent = 'Open in Claude with the full logs'; toast(e.message || 'Couldn\'t get the logs ready.', 6000); }
    };
  });
}

// open a claude:// link without navigating this page (a hidden frame), so the dashboard stays usable
function launch(url) {
  const f = document.createElement('iframe'); f.style.display = 'none'; f.src = url; document.body.append(f);
  setTimeout(() => f.remove(), 3000);
}

// put a series sampled at times srcT onto times dstT (nearest sample, if one is close enough)
const CRASH_VF = { game_crash: 'Game crashed', gpu_driver_reset: 'Driver reset', system_crash: 'PC crashed', crash_reporter: 'Crash reporter' };
const PART_C = { 'Graphics card': '--s1', Processor: '--s2', 'Processor power delivery': '--s2', RAM: '--s3', 'Motherboard and chipset': '--s4',
  Drives: '--pb', 'Case and radiator fans': '--accent', 'Liquid cooler pump': '--accent', 'AIO pump': '--accent', 'USB devices and lighting': '--serious', 'Power supply losses': '--ink-3' };

// whole PC from the wall: what was measured, what's estimated, and what it cost (power.py on the server)
function powerCard(s) {
  const pc = s.pc_power;
  if (!pc) return '<div></div>';
  const p = pc.play, tot = p.wall_w || 1;
  const bar = p.parts.map(x => `<span title="${esc(x.name)}: ${fmt(x.w)} W" style="width:${x.w / tot * 100}%;background:var(${PART_C[x.name] || '--ink-3'});opacity:${x.how === 'measured' ? 1 : .55}"></span>`).join('');
  const rows = p.parts.map(x => `<i style="background:var(${PART_C[x.name] || '--ink-3'});opacity:${x.how === 'measured' ? 1 : .55}"></i><span>${esc(x.name)} <span class="small muted">${esc(x.detail)}</span></span>
    <span class="small ${x.how === 'measured' ? '' : 'muted'}">${x.how}</span><b class="tnum">${fmt(x.w)} W</b>`).join('');
  const big = (v, after = '') => { const [n, u] = rateParts(v); return `${n}<small>${esc(u + after)}</small>`; };
  return `<div class="card"><div class="sec-h"><h2>Power and running cost</h2><span class="muted">${fmtRate(p.price)} per kWh ${info(TIPS.pcpower)}</span></div>
    <div class="figs" style="display:flex;gap:30px;flex-wrap:wrap;margin-bottom:14px">
      <div><div class="small ink2">Whole PC while playing</div><div class="big">${fmt(p.wall_w)}<small>W</small></div></div>
      <div><div class="small ink2">Running cost</div><div class="big">${big(p.pence_per_hour, ' an hour')}</div></div>
      <div><div class="small ink2">This session</div><div class="big">${big(pc.pence)}</div><div class="small muted">${fmt(pc.kwh, 2)} kWh over ${fmtDur(pc.hours * 3600)}</div></div></div>
    <div class="costbar" aria-hidden="true">${bar}</div>
    <div class="costrows" style="margin-top:12px">${rows}</div>
    <p class="small muted" style="margin-top:10px">${fmt(p.measured_share)}% of it is measured by HWiNFO; the rest is estimated from Settings (Power and running cost). Monitors and speakers aren't included.</p></div>`;
}

// HDR brightness analysis (hdr.py on the server)
function hdrCard(sm) {
  const h = sm.hdr;
  if (!h) return '';
  if (h.status === 'sdr') {
    return `<div class="sec card"><div class="sec-h"><h2>HDR brightness ${info(TIPS.hdr)}</h2>${badge('info', 'SDR')}</div>
      <p class="small ink2" style="margin:6px 0 0">${esc(h.advice || 'Windows HDR was not active during this session.')}</p></div>`;
  }
  const lvl = h.status === 'good' ? 'good' : (h.status === 'high' || h.status === 'low') ? 'warning' : 'info';
  const act = h.slider_action || h.verdict || 'HDR';
  const blackTxt = h.black_floor === 'raised'
    ? `<span style="color:var(--warning);font-weight:600">Raised</span> (~${fmt(h.black_nits, 2)} nits in dark scenes — check black level or RenoDX/Luma)`
    : `True black (~${fmt(h.black_nits, 2)} nits in dark scenes${h.dark_zero_pct != null ? `, ${fmt(h.dark_zero_pct, 0)}% at 0 nits` : ''})`;
  const gamutTxt = (h.wide_gamut_pct || 0) >= 1.0 ? `Wide colour used (${fmt(h.wide_gamut_pct, 1)}% of pixels beyond sRGB)` : 'Mostly Rec.709 / sRGB';
  return `<div class="sec card"><div class="sec-h"><h2>HDR brightness ${info(TIPS.hdr)}</h2>${badge(lvl, act)}</div>
    <div style="display:flex;gap:24px;flex-wrap:wrap;margin:10px 0 12px;padding:12px 14px;border-radius:8px;background:rgba(255,255,255,.03);border:1px solid var(--line)">
      <div><div class="small ink2">Single-pixel peak</div><div class="tnum" style="font-size:24px;font-weight:700;line-height:1.2">${fmt(h.abs_peak_nits)}<small style="font-size:13px;font-weight:400;margin-left:3px">nits</small></div><div class="small muted">Hard ceiling</div></div>
      <div><div class="small ink2">Top 0.1% highlight</div><div class="tnum" style="font-size:24px;font-weight:700;line-height:1.2">${fmt(h.peak_max_nits)}<small style="font-size:13px;font-weight:400;margin-left:3px">nits</small></div><div class="small muted">Typical bright scenes: ${fmt(h.peak_nits)} nits</div></div>
      <div><div class="small ink2">Display target</div><div class="tnum" style="font-size:24px;font-weight:700;line-height:1.2">${fmt(h.target_nits)}<small style="font-size:13px;font-weight:400;margin-left:3px">nits</small></div><div class="small muted">${esc(h.display_name || 'Display')}</div></div>
      <div style="flex:1;min-width:220px;align-self:center"><div class="small ink2" style="margin-bottom:4px">Slider recommendation</div><div style="font-weight:600;margin-bottom:2px">${esc(act)}</div><div class="small ink2">${esc(h.advice || '')}</div></div>
    </div>
    <div class="kv">
      ${h.p99_med_nits != null ? `<div>Bright areas (top 1%)</div><div class="tnum">${fmt(h.p99_med_nits)} nits typical (up to ${fmt(h.p99_max_nits)} nits)</div>` : ''}
      <div>Whole-screen average (FALL)</div><div class="tnum">${fmt(h.avg_nits)} nits typical${h.avg_max_nits != null ? ` (up to ${fmt(h.avg_max_nits)} nits in bright scenes)` : ` (median ${fmt(h.med_nits)} nits)`}</div>
      <div>Dark scenes (black floor)</div><div>${blackTxt}</div>
      <div>Wide colour gamut</div><div>${gamutTxt}</div>
      ${h.win_max_nits ? `<div>Windows HDR ceiling</div><div class="tnum">${fmt(h.win_max_nits)} nits · ${h.hdr_samples} samples</div>` : ''}
    </div></div>`;
}

// drivers holding up a CPU core (kernel.py on the server)
function driverCard(sm) {
  const k = sm.kernel;
  if (!k) return '<div></div>';
  const rows = (k.worst || []).map(w => `<tr class="click" data-hitch="${w.t}" title="Show on the charts"><td class="tnum">${fmtClock(w.t)}</td><td class="n">${fmt(w.pct)}%</td><td class="n">${w.core}</td></tr>`).join('');
  return `<div class="card"><div class="sec-h"><h2>Driver interruptions</h2><span class="muted">time CPU cores spent in drivers (DPCs and interrupts) ${info(TIPS.dpc)}</span></div>
    <div class="kv"><div>Whole CPU, on average</div><div class="tnum">${fmt(k.dpc_pct + k.isr_pct, 2)}%</div>
      <div>Busiest core, on average</div><div class="tnum">${fmt(k.core_avg, 1)}%</div>
      <div>Busiest core, worst moments</div><div class="tnum">${fmt(k.core_p99)}% (99th percentile), peak ${fmt(k.core_max)}%</div>
      <div>Bursts over ${fmt(k.threshold)}%</div><div class="tnum">${k.bursts} (${fmt(k.bursts_per_min, 2)} a minute)${k.burst_core != null ? `, ${fmt(k.burst_core_share)}% of them on core ${k.burst_core}` : ''}</div></div>
    ${rows ? `<div class="small ink2" style="margin:12px 0 6px">Biggest bursts (click one to see it on the charts)</div><div class="tablewrap"><table><thead><tr><th>When</th><th class="n">Busiest core</th><th class="n">Core</th></tr></thead><tbody>${rows}</tbody></table></div>`
      : '<p class="small muted" style="margin-top:10px">No bursts big enough to cause a stutter.</p>'}</div>`;
}

const SERIES_C = ['--s1', '--s2', '--s3', '--s4', '--pb', '--accent', '--serious', '--good-ink'];
const LIMIT_STATES = [
  { code: 'power', name: 'Power limit', color: '--s4' },
  { code: 'thermal', name: 'Temperature limit', color: '--critical' },
  { code: 'voltage', name: 'Voltage limit (top of the curve)', color: '--pb' },
  { code: 'util', name: 'Not fully busy', color: '--s1', alpha: .45 },
  { code: 'none', name: 'Nothing holding it back', color: '--spark', alpha: .35 },
];

// one state per sample, from HWiNFO's GPU performance-limit flags (first match wins, in this order)
function limitStrip(se) {
  const k = ['lim_power', 'lim_thermal', 'lim_rel_volt', 'lim_max_volt', 'lim_util'];
  if (!k.some(n => se[n] && se[n].some(v => v != null))) return null;
  const at = (n, i) => (se[n] && se[n][i] != null ? se[n][i] : 0);
  const any = i => k.some(n => se[n] && se[n][i] != null);
  const values = se.t.map((_, i) => !any(i) ? null : at('lim_power', i) >= .5 ? 'power' : at('lim_thermal', i) >= .5 ? 'thermal'
    : Math.max(at('lim_rel_volt', i), at('lim_max_volt', i)) >= .5 ? 'voltage' : at('lim_util', i) >= .5 ? 'util' : 'none');
  return { name: 'Holding the clock back', values, states: LIMIT_STATES };
}

// whole PC from the wall, second by second: GPU + CPU (with its power stages) + the estimated rest, then the PSU
function pcWall(se, md) {
  if (!md || !se.gpu_power || !se.gpu_power.some(v => v != null)) return null;
  const xs = md.curve.map(p => p[0]), ys = md.curve.map(p => p[1]);
  const eff = x => { if (x <= xs[0]) return ys[0]; for (let i = 1; i < xs.length; i++) if (x <= xs[i]) return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - xs[i - 1]) / (xs[i] - xs[i - 1]); return ys[ys.length - 1]; };
  return se.gpu_power.map((g, i) => {
    if (g == null) return null;
    const c = se.cpu_power && se.cpu_power[i] != null ? se.cpu_power[i] / md.vrm_eff : md.cpu_default_w;
    const dc = g + c + md.const_w;
    return Math.round(dc / eff(Math.min(1.2, dc / md.psu_watts)));
  });
}

// "Pin 1 Current", "Pin 2 Current" -> "Pin 1, Pin 2 Current": the words they share at the end are said once
function autoTitle(names) {
  if (names.length < 2) return names[0] || 'Sensors';
  const W = names.map(n => n.split(' '));
  let k = 0;
  while (k < Math.min(...W.map(w => w.length)) - 1 && W.every(w => w[w.length - 1 - k] === W[0][W[0].length - 1 - k])) k++;
  return k ? `${W.map(w => w.slice(0, w.length - k).join(' ')).join(', ')} ${W[0].slice(W[0].length - k).join(' ')}` : names.join(', ');
}

// reorder, hide, add and remove graphs; saved to config.json (graph_layout), so it applies to every session
async function customiseGraphs(s, list) {
  const cur = JSON.parse(JSON.stringify(s.graph_layout || {}));
  const listIds = list.map(d => d.id);
  const extraOrder = (cur.order || []).filter(id => !listIds.includes(id));
  cur.order = [...listIds]; cur.hidden = cur.hidden || []; cur.custom = cur.custom || [];
  let cat = null;
  modal(`<h2>Customise graphs</h2><p class="ink2 small">Applies to every session. Graphs of your own come from each session's HWiNFO log, so they work on any session that still has its log.</p>
    <div id="gcList" class="gclist"></div>
    <div class="sub-h"><b>Add a graph</b></div>
    <input id="gcFind" type="search" placeholder="Search sensors: VRAM, hot spot, fan, core 3, +12V" autocomplete="off">
    <div id="gcRes" class="gcres"><p class="muted small">Loading the sensors in this session's HWiNFO log</p></div>
    <div class="toolbar"><input type="text" id="gcTitle" placeholder="Graph name (optional)" style="flex:1"><button class="btn" id="gcAdd" disabled>Add graph</button></div>
    <div class="acts"><button class="btn ghost" id="gcReset">Reset to default</button><button class="btn" data-x>Cancel</button><button class="btn primary" id="gcSave">Save</button></div>`, (box, close) => {
    box.style.width = 'min(640px, 100%)';
    const picked = [];
    const names = Object.fromEntries(list.map(d => [d.id, d.name]));
    cur.custom.forEach(c => { names['c:' + c.id] = c.title; });
    const drawList = () => {
      box.querySelector('#gcList').innerHTML = cur.order.map((id, i) => `<div class="gcrow"><label class="checkline"><input type="checkbox" data-show="${esc(id)}" ${cur.hidden.includes(id) ? '' : 'checked'}><span>${esc(names[id] || id)}</span></label>
        <span class="toolbar"><button class="btn ghost" data-up="${i}" ${i ? '' : 'disabled'} aria-label="Move up">Up</button><button class="btn ghost" data-dn="${i}" ${i < cur.order.length - 1 ? '' : 'disabled'} aria-label="Move down">Down</button>${id.startsWith('c:') ? `<button class="btn ghost" data-rm="${esc(id)}">Remove</button>` : ''}</span></div>`).join('');
      box.querySelectorAll('[data-show]').forEach(c => c.onchange = () => { const id = c.dataset.show; cur.hidden = cur.hidden.filter(x => x !== id); if (!c.checked) cur.hidden.push(id); });
      box.querySelectorAll('[data-up]').forEach(b => b.onclick = () => { const i = +b.dataset.up; [cur.order[i - 1], cur.order[i]] = [cur.order[i], cur.order[i - 1]]; drawList(); });
      box.querySelectorAll('[data-dn]').forEach(b => b.onclick = () => { const i = +b.dataset.dn; [cur.order[i + 1], cur.order[i]] = [cur.order[i], cur.order[i + 1]]; drawList(); });
      box.querySelectorAll('[data-rm]').forEach(b => b.onclick = () => { const id = b.dataset.rm; cur.order = cur.order.filter(x => x !== id); cur.custom = cur.custom.filter(c => 'c:' + c.id !== id); drawList(); });
    };
    const drawRes = () => {
      const q = box.querySelector('#gcFind').value.trim().toLowerCase();
      const res = box.querySelector('#gcRes');
      if (!cat) return;
      if (!cat.length) { res.innerHTML = '<p class="muted small">This session has no HWiNFO log left to read sensors from. Open a recent session to add graphs.</p>'; return; }
      const words = q.split(/\s+/).filter(Boolean);
      const hits = cat.filter(c => words.every(w => (c.name + ' ' + c.group).toLowerCase().includes(w))).slice(0, 60);
      const unit = picked.length ? picked[0].unit : null;
      res.innerHTML = hits.length ? hits.map(c => { const on = picked.some(p => p.i === c.i), off = unit != null && !on && c.unit !== unit;
        return `<label class="checkline gchit ${off ? 'muted' : ''}" title="${off ? 'One graph shows one unit: pick sensors in ' + esc(unit || 'the same unit') : esc(c.group)}"><input type="checkbox" data-i="${c.i}" ${on ? 'checked' : ''} ${off ? 'disabled' : ''}>
          <span><b>${esc(c.name.replace(/\s*\[[^\]]*\]\s*$/, ''))}</b> <span class="muted">${esc(c.unit)}, ${fmt(c.min, 2)} to ${fmt(c.max, 2)}</span><br><span class="small muted">${esc(c.group)}</span></span></label>`; }).join('')
        : '<p class="muted small">No sensor matches that.</p>';
      res.querySelectorAll('[data-i]').forEach(cb => cb.onchange = () => {
        const c = cat.find(x => x.i === +cb.dataset.i);
        if (cb.checked && picked.length < 8) picked.push(c); else { const j = picked.findIndex(p => p.i === c.i); if (j >= 0) picked.splice(j, 1); }
        box.querySelector('#gcAdd').disabled = !picked.length; drawRes();
      });
    };
    drawList();
    box.querySelector('#gcFind').oninput = drawRes;
    api('/api/session/sensors?id=' + encodeURIComponent(s.id)).then(r => { cat = r.sensors || []; drawRes(); }).catch(() => { cat = []; drawRes(); });
    box.querySelector('#gcAdd').onclick = () => {
      const id = 'g' + Date.now().toString(36);
      const title = (box.querySelector('#gcTitle').value.trim() || autoTitle(picked.map(p => p.name.replace(/\s*\[[^\]]*\]\s*$/, '')))).slice(0, 80);
      cur.custom.push({ id, title, unit: picked[0].unit, sensors: picked.map(p => ({ name: p.name, group: p.group, occ: p.occ })) });
      cur.order.push('c:' + id); names['c:' + id] = title;
      picked.length = 0; box.querySelector('#gcTitle').value = ''; box.querySelector('#gcAdd').disabled = true; drawList(); drawRes();
      toast('Added. Save to keep it.');
    };
    box.querySelector('[data-x]').onclick = close;
    box.querySelector('#gcReset').onclick = async () => { await post('/api/settings', { graph_layout: { order: [], hidden: [], custom: cur.custom } }); close(); toast('Back to the default order (your own graphs are kept at the end)', 5000); route(true); };
    box.querySelector('#gcSave').onclick = async () => {
      const saveLayout = { ...cur, order: [...cur.order, ...extraOrder.filter(id => !cur.order.includes(id))] };
      try { await post('/api/settings', { graph_layout: saveLayout }); close(); toast('Saved'); route(true); } catch (e) { toast(e.message, 5000); }
    };
  });
}

function resampleTo(srcT, srcV, dstT, maxGap) {
  if (!srcT || !srcT.length) return null;
  let j = 0;
  return dstT.map(t => {
    while (j < srcT.length - 1 && Math.abs(srcT[j + 1] - t) <= Math.abs(srcT[j] - t)) j++;
    return Math.abs(srcT[j] - t) <= maxGap ? srcV[j] : null;
  });
}

// PresentMon's input-to-photon only means something with mouse and keyboard (gameplay.input_to_photon on the server)
function inputText(f) {
  const i = f.input;
  if (f.input_latency_ms) return `${fmt(f.input_latency_ms, 1)} ms typical${i && i.input_p95_ms ? `, ${fmt(i.input_p95_ms, 1)} ms at the 95th percentile` : ''} (mouse and keyboard, a best case)`;
  if (i && i.note === 'controller') return 'Not measured: PresentMon only sees mouse and keyboard, and there was almost none while you played (a controller?)';
  if (i && i.inputs) return `Not enough mouse or keyboard input to measure (${fmt(i.frames_with_input_pct, 1)}% of frames)`;
  return null;
}
