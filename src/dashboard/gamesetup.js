// GameLogger dashboard - game page setup cards: per-game Afterburner profile, SCSKiller shader status, mod watch.

const folderLabel = (f) => (f === '.' || f === '' ? 'Game folder (top level)' : f);
const shortWhen = (ts) => ts ? `${fmtDay(ts)} (${fmtAgo(ts)})` : '–';
function isoTs(s) { const t = Date.parse(s || ''); return isFinite(t) ? t / 1000 : null; }
let _scsTimer = null;

async function loadGameSetup(key) {
  if (_scsTimer) { clearTimeout(_scsTimer); _scsTimer = null; }
  if (_dlssTimer) { clearTimeout(_dlssTimer); _dlssTimer = null; }
  const el = document.getElementById('gSetup');
  if (!el) return;
  let d;
  try { d = await api('/api/game/extras?key=' + encodeURIComponent(key)); }
  catch (e) { el.innerHTML = ''; return; }
  if (FEAT_READY) await FEAT_READY;
  if (!document.body.contains(el)) return;
  // three stacks on a wide screen (when it starts / its files / mods and the driver), one flowing grid when narrow (pages2.css .gs).
  // A card whose program isn't on this PC (Settings, This PC) is left out, and so is a stack left empty. Where only an app is
  // missing, a greyed "set it up" card with its Install or Open button takes the card's place.
  const need = (id, title) => featState(id) === 'install' ? featNeedCard(id, title) : '';
  const cols = [
    [feat('afterburner') ? abCard(d.ab || {}, (G.gpick || {})[key]) : need('ab_switching', 'MSI Afterburner profile'),
      feat('rtss') ? fpsCapCard(d.fpscap || {}) : need('fps_cap', 'FPS cap')],
    [feat('scskiller') ? scsCard(d.scskiller || {}) : need('scskiller', 'Shader cache'),
      feat('rhi') ? dlssCard(d.dlss || {}) : need('dlss_update', 'DLSS files')],
    [feat('nvidia') && nvProfileCard(d.nvprofile || {}), modCard(d.modwatch || {}), hdrModCard(d.hdrmod || {})],
  ].map(c => c.filter(Boolean)).filter(c => c.length);
  if (cols.length === 1 && cols[0].length > 1) { const h = Math.ceil(cols[0].length / 2); cols.splice(0, 1, cols[0].slice(0, h), cols[0].slice(h)); }
  el.innerHTML = `<div class="gs-grid" style="--gs-n:${cols.length}">${cols.map(c => `<div class="gs-col">${c.join('')}</div>`).join('')}</div>`;
  bindGameSetup(el, key, d);
}

// ---------------------------------------------------------------- Per-game FPS cap (RTSS: off by default; the TV and monitor targets from Settings, or a custom one)
// A target of 0 in Settings is automatic: a few fps under the refresh rate of the screen the game is on (fpscap.auto_fps)
function fpsCapCard(f) {
  const tvFps = f.tv_fps || f.auto_fps || 120;
  const monFps = f.monitor_fps || f.auto_fps || 120;
  const allAuto = !!(f.tv_auto && f.monitor_auto);
  const capTxt = (v, auto) => auto ? 'auto' : `${v} fps`;
  const mode = f.mode === 'custom' ? 'custom' : 'auto';
  const cfps = f.custom_fps || 120;
  const statusPill = f.on
    ? badge('good', mode === 'custom' ? `On · ${cfps} fps` : allAuto ? 'On · auto' : `On · ${tvFps} TV / ${monFps} Mon`)
    : badge('info', 'Off');
  const head = `<div class="sec-h"><h2>FPS cap</h2><span class="muted" style="display:inline-flex;align-items:center;gap:8px">${statusPill}<span>via RTSS</span></span></div>`;
  if (f.error) return `<div class="card" id="fpsCapCard">${head}<p class="muted">${esc(f.error)}</p></div>`;
  const rtssNow = !f.rtss_running
    ? 'RTSS isn\'t running (start RivaTuner Statistics Server to use live FPS caps).'
    : (f.current_limit ? `RTSS global limit now: <b class="tnum">${f.current_limit} fps</b>` : 'RTSS global limit now: <b>Unlimited</b>');
  return `<div class="card" id="fpsCapCard">${head}
    <div style="display:flex;align-items:center;gap:10px;margin-bottom:10px">
      <label class="switch"><input type="checkbox" id="fcOn" ${f.on ? 'checked' : ''}><span></span></label>
      <span>Apply an FPS cap automatically when this game starts</span>
    </div>
    <div style="display:grid;grid-template-columns:1fr auto;gap:8px;align-items:end;margin-bottom:10px">
      <label class="small ink2" style="display:grid;gap:4px">Cap mode
        <select id="fcMode">
          <option value="auto" ${mode === 'auto' ? 'selected' : ''}>${allAuto ? 'Auto: just under the screen\'s refresh rate' : `Auto by screen (TV ${capTxt(tvFps, f.tv_auto)} · monitor ${capTxt(monFps, f.monitor_auto)})`}</option>
          <option value="custom" ${mode === 'custom' ? 'selected' : ''}>Custom FPS limit</option>
        </select>
      </label>
      <label class="small ink2" id="fcCustomWrap" style="display:${mode === 'custom' ? 'grid' : 'none'};gap:4px">Custom FPS
        <input type="number" id="fcCustom" value="${cfps}" min="30" max="360" step="1" style="width:96px">
      </label>
    </div>
    <p class="small ink2" style="margin:0 0 8px">Defaults to off for every game. When switched on, GameLogger sets RTSS on launch and puts your previous RTSS limit back when you quit. ${allAuto ? `Auto works out the cap from the screen the game is on (${fmt(tvFps)} fps on your main screen). Set fixed TV and monitor caps` : 'Change the TV and monitor caps'} in <a href="#/settings/overlay">Settings</a>.</p>
    <p class="small" style="margin:0 0 10px">${rtssNow}</p>
    <div class="toolbar" style="gap:8px;flex-wrap:wrap">
      <button class="btn ghost" id="fcApplyTv" ${f.rtss_available ? '' : 'disabled'}>${allAuto ? `Test ${tvFps} (this screen)` : `Test ${tvFps} (TV)`}</button>
      ${allAuto ? '' : `<button class="btn ghost" id="fcApplyMon" ${f.rtss_available ? '' : 'disabled'}>Test ${monFps} (Monitor)</button>`}
      ${mode === 'custom' ? `<button class="btn ghost" id="fcApplyCust" ${f.rtss_available ? '' : 'disabled'}>Test ${cfps} (Custom)</button>` : ''}
      <button class="btn ghost" id="fcRestore" ${f.rtss_available ? '' : 'disabled'}>Restore RTSS</button>
    </div>
  </div>`;
}

// ---------------------------------------------------------------- NVIDIA Driver Profile (NVAPI DRS / Profile Inspector)
function nvProfileCard(nv) {
  const head = `<div class="sec-h"><h2>NVIDIA driver profile</h2><span class="muted">read-only · NVAPI / Profile Inspector</span></div>`;
  if (!nv || !nv.available) return `<div class="card" id="nvProfCard">${head}<p class="muted">${esc((nv && nv.error) || 'NVIDIA driver profile unavailable.')}</p></div>`;
  const items = nv.items || [];
  const customCount = items.filter(x => x.custom || x.scope === 'game').length;
  const rows = items.map(it => {
    const scopeTag = it.scope === 'game' ? '<span class="chip" style="padding:1px 6px;font-size:10.5px">Game</span>' : '<span class="muted small">Global</span>';
    return `<div>${esc(it.label)}</div><div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap"><b class="tnum">${esc(it.text)}</b>${scopeTag}</div>`;
  }).join('');
  return `<div class="card" id="nvProfCard">${head}
    <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px">
      ${badge(nv.has_game_profile ? 'good' : 'info', nv.has_game_profile ? 'Game profile matched' : 'Using global profile')}
      <span class="small ink2">${esc(nv.profile_name || 'Global')}${nv.exe ? ` · <span class="tnum">${esc(nv.exe)}</span>` : ''}</span>
      ${customCount ? `<span class="small muted">· ${customCount} active override${customCount === 1 ? '' : 's'}</span>` : ''}
    </div>
    ${rows ? `<div class="kv small">${rows}</div>` : '<p class="small muted">All tracked driver flags are at driver defaults.</p>'}
  </div>`;
}

// ---------------------------------------------------------------- RenoDX / Luma HDR Mod Config Reader
function hdrModCard(h) {
  const head = `<div class="sec-h"><h2>HDR mod (RenoDX / Luma)</h2><span class="muted">read-only · from ReShade.ini</span></div>`;
  if (h.error) return `<div class="card" id="hdrModCard">${head}<p class="muted">${esc(h.error)}</p></div>`;
  if (!h.known) return `<div class="card" id="hdrModCard">${head}<p class="muted">Play the game once so GameLogger knows its install folder.</p></div>`;
  if (!h.found) return `<div class="card" id="hdrModCard">${head}<p class="small ink2" style="margin:0">No RenoDX or Luma HDR addon found in this game folder.</p></div>`;
  const rows = [];
  if (h.primary) rows.push(['Active HDR mod', `<b>${esc(h.primary)}</b>`]);
  if (h.peak_nits != null) rows.push(['Configured peak', `<b class="tnum">${fmt(h.peak_nits)} nits</b>`]);
  if (h.paper_white_nits != null) rows.push(['Game / paper white', `<span class="tnum">${fmt(h.paper_white_nits)} nits</span>`]);
  if (h.ui_nits != null) rows.push(['UI brightness', `<span class="tnum">${fmt(h.ui_nits)} nits</span>`]);
  if (h.renodx && h.renodx.tonemap_type) rows.push(['Tone mapper', esc(h.renodx.tonemap_type)]);
  if (h.last_measured && h.last_measured.p999 != null) {
    const m = h.last_measured;
    let cmp = '';
    if (h.peak_nits != null) {
      const diff = Math.round(m.p999 - h.peak_nits);
      cmp = Math.abs(diff) <= 80 ? ' <span class="delta better">(matches target)</span>' : ` <span class="delta">${diff > 0 ? '+' : ''}${diff} nits vs mod</span>`;
    }
    rows.push(['Last measured output', `<b class="tnum">${fmt(m.p999)} nits</b> (avg ${fmt(m.avg)} nits)${cmp}`]);
  }
  const addons = (h.addons || []).map(a => `<span class="chip" style="${a.disabled ? 'opacity:.5;text-decoration:line-through' : ''}">${esc(a.file)}</span>`).join('');
  return `<div class="card" id="hdrModCard">${head}
    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px">
      ${h.primary ? badge('good', h.primary) : ''}
      ${h.reshade_ini ? `<span class="small muted tnum">${esc(h.reshade_ini)}</span>` : ''}
    </div>
    ${rows.length ? `<div class="kv small">${rows.map(([k, v]) => `<div>${k}</div><div>${v}</div>`).join('')}</div>` : ''}
    ${addons ? `<div class="chips" style="margin-top:10px">${addons}</div>` : ''}
  </div>`;
}

// ---------------------------------------------------------------- DLSS files (newest from RHI's cache)
let _dlssTimer = null;
function dlssCard(s) {
  const head = `<div class="sec-h"><h2>DLSS files ${info(TIPS.dlssrhi)}</h2><span class="muted">newest from RHI · Streamline left alone</span></div>`;
  if (s.error) return `<div class="card" id="dlssCard">${head}<p class="muted">${esc(s.error)}</p></div>`;
  if (s.installed === false) return `<div class="card" id="dlssCard">${head}<p class="muted">RHI isn't installed on this PC, so there's no DLSS cache to copy from.</p></div>`;
  if (!s.known) return `<div class="card" id="dlssCard">${head}<p class="muted">Play the game once with GameLogger running so it knows where it's installed.</p></div>`;
  const files = s.files || [];
  const last = s.last;
  const lastHtml = !s.busy && last ? `<p class="small" style="margin:0 0 10px;${last.ok ? '' : 'color:var(--critical)'}">${esc(last.message)} <span class="muted">(${esc(fmtAgo(last.at))})</span></p>` : '';
  if (!files.length) return `<div class="card" id="dlssCard">${head}${lastHtml}
    <p class="small ink2" style="margin:0 0 10px">No DLSS Super Resolution, Ray Reconstruction or Frame Generation files found in this game.</p>
    <div class="toolbar"><button class="btn ghost" data-dl="rescan">Look again</button></div></div>`;
  const multi = {};
  files.forEach(f => { multi[f.kind] = (multi[f.kind] || 0) + 1; });
  const rows = files.map(f => {
    const v = f.version || '?';
    const st = f.old ? `<span class="delta worse">${esc(v)} → ${esc(f.latest)}</span>` : `${esc(v)} <span class="muted">(newest)</span>`;
    const where = multi[f.kind] > 1 ? `<div class="small muted" style="word-break:break-all">${esc(f.rel)}</div>` : '';
    const bk = !f.backup ? '' : f.backup_empty
      ? `<div class="small muted">added by RHI, not in the game originally (Restore removes it)</div>`
      : `<div class="small muted">original kept: ${esc(f.backup_version || 'yes')}</div>`;
    return `<div>${esc(f.label)}</div><div class="tnum">${st}${where}${bk}</div>`;
  }).join('');
  let b;
  if (s.busy) b = badge('info', 'Updating…');
  else if (s.any_old) b = badge('warning', 'Newer DLSS available');
  else b = badge('good', 'Up to date');
  const busy = !!s.busy || s.running;
  const tip = s.running ? 'Close the game first' : s.busy ? 'Updating…' : s.any_old ? 'Copy the newest DLSS files from RHI into this game' : 'Already on the newest versions';
  return `<div class="card" id="dlssCard">${head}
    <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px">${b}
      ${s.busy ? `<span class="small ink2">${esc(s.busy)}</span>` : ''}</div>
    ${lastHtml}
    <div class="kv small">${rows}</div>
    ${s.anti_cheat ? `<p class="small" style="margin:10px 0 0;padding:8px 10px;border-left:3px solid var(--warning);background:var(--panel-2)"><b>This game uses ${esc(s.anti_cheat)}.</b> The DLSS files are NVIDIA's own signed files, so a newer version is normally accepted, but anti-cheat can flag changed game files when you play online. If you play this game online, leave it as it is or check first that updating DLSS is allowed. Restore originals puts the game's own files back.</p>` : ''}
    <div class="toolbar" style="margin-top:12px;gap:8px;align-items:center;flex-wrap:wrap">
      <button class="btn ${s.any_old ? 'primary' : 'ghost'}" data-dl="update" ${busy || !s.any_old ? 'disabled' : ''} title="${esc(tip)}">Update DLSS</button>
      ${s.any_backup ? `<button class="btn ghost" data-dl="restore" ${busy ? 'disabled' : ''} title="Put back the game's own DLSS files (the same backups RHI's Restore uses)">Restore originals</button>` : ''}
      ${s.source === 'scan' ? '<button class="btn ghost" data-dl="rescan" title="Search the game folder for DLSS files again">Look again</button>' : ''}
      <span class="small muted">${esc([s.running && !s.busy ? 'Close the game to update' : '', s.source === 'rhi' ? 'Files as RHI found them' : 'Found by searching the game folder'].filter(Boolean).join(' · '))}</span></div>
  </div>`;
}

function replaceDlssCard(card, key, s) {
  if (!card || !document.body.contains(card)) return;
  const tmp = document.createElement('div');
  tmp.innerHTML = dlssCard(s || {});
  const next = tmp.firstElementChild;
  if (!next) return;
  card.replaceWith(next);
  bindDlssCard(next, key, s || {});
}

function bindDlssCard(card, key, s) {
  if (_dlssTimer) { clearTimeout(_dlssTimer); _dlssTimer = null; }
  if (!card) return;                         // card not shown on this PC (no RTX card, or RHI not set up)
  if (!card) return;
  card.querySelectorAll('[data-dl]').forEach(btn => btn.onclick = async () => {
    const act = btn.dataset.dl;
    if (act === 'update') {
      const list = (s.files || []).filter(f => f.old).map(f => `${f.label} ${f.version || '?'} → ${f.latest}`).join(', ');
      if (!await confirmBox('Update DLSS in this game?', `${list}. The game's current files are kept as .original, so RHI's Restore DLSS/SL (or Restore originals here) puts them back.`, 'Update')) return;
    }
    if (act === 'restore' && !await confirmBox('Put back the original DLSS files?', 'The .original backups go back in place of the current DLSS files.', 'Restore')) return;
    btn.disabled = true;
    if (act === 'rescan') toast('Searching the game folder…', 8000);
    try {
      const r = await post('/api/dlss', { key, action: act });
      if (act === 'restore') toast(((r.dlss || {}).last || {}).message || 'Restored', 5000);
      replaceDlssCard(card, key, r.dlss);
    } catch (e) {
      toast(e.message, 6000);
      try { replaceDlssCard(card, key, await api('/api/dlss/status?key=' + encodeURIComponent(key))); } catch (_) { btn.disabled = false; }
    }
  });
  if (s.busy) {
    _dlssTimer = setTimeout(async () => {
      _dlssTimer = null;
      if (!document.body.contains(card)) return;
      try {
        const ns = await api('/api/dlss/status?key=' + encodeURIComponent(key));
        if (!document.body.contains(card)) return;
        if (!ns.busy && ns.last) toast(ns.last.message, ns.last.ok ? 5000 : 8000);
        replaceDlssCard(card, key, ns);
      } catch (_) { if (document.body.contains(card)) bindDlssCard(card, key, s); }
    }, 1200);
  }
}

// ---------------------------------------------------------------- Afterburner profile per game
function abCard(a, gp) {
  if (a.error) return `<div class="card"><div class="sec-h"><h2>Afterburner profile</h2></div><p class="muted">${esc(a.error)}</p></div>`;
  const lk = a.lock;
  const slotName = (s) => { const x = (a.slots || []).find(q => q.slot === s); return `Profile ${s}${x && x.label ? ` · ${x.label}` : ''}`; };
  // what this game's sessions say (pages.js gamePick): the profile that has held up here, or that none has
  const pm = gp && gp.pick && /^profile (\d)$/i.exec(gp.pick), ps = pm ? Number(pm[1]) : null;
  const hint = !gp ? '' : gp.tone === 'warn' ? `<p class="small gs-hint warn">Every profile you've used here has crashed in it: a gentler one may hold.</p>`
    : ps && (a.slots || []).some(s => s.slot === ps && s.saved)
      ? (a.slot === ps ? `<p class="small gs-hint ok">That's also the profile that has run this game best so far.</p>`
        : `<p class="small gs-hint">Best here so far: <b>${esc(slotName(ps))}</b> (see Overclock profiles below).</p>`) : '';
  const now = !a.running ? 'MSI Afterburner isn\'t running' : a.current ? `Applied now: <b>${esc(slotName(a.current))}</b>` : 'Applied now: settings not saved in any slot';
  const em = a.emergency || {};
  return `<div class="card" id="abCard"><div class="sec-h"><h2>Afterburner profile ${info(TIPS.abauto)}</h2><span class="muted">for this game only</span></div>
    ${lk ? `<div class="card" style="border-color:var(--critical);margin-bottom:12px;padding:12px 14px">
      <div style="margin-bottom:6px">${badge('critical', 'Connector emergency')}</div>
      <p class="small" style="margin:0 0 8px">${esc(fmtWhen(lk.ts))}${lk.game ? ` in ${esc(lk.game)}` : ''}: ${esc(lk.pin || 'a pin')} carried ${fmt(lk.limit, 1)} A or more for ${fmt(lk.held_s)} s
        (peak ${fmt(lk.amps, 2)} A). ${lk.switched ? `Afterburner was switched to Profile ${lk.slot}.` : `Switching to Profile ${lk.slot} failed: ${esc(lk.error || 'unknown error')}.`}
        Automatic profile switching is paused until you clear this.</p>
      <button class="btn danger" id="abUnlock" style="padding:4px 10px;font-size:12.5px">I've checked the cable: clear and resume</button></div>` : ''}
    <div style="display:flex;align-items:center;gap:10px;margin-bottom:10px">
      <label class="switch"><input type="checkbox" id="abOn" ${a.on ? 'checked' : ''}><span></span></label>
      <span>Switch automatically when this game starts</span></div>
    <label class="small ink2" style="display:grid;gap:4px;margin-bottom:10px">Profile to use
      <select id="abSlot"><option value="">Choose a profile…</option>${(a.slots || []).map(s => `<option value="${s.slot}" ${a.slot === s.slot ? 'selected' : ''} ${s.saved ? '' : 'disabled'}>${esc(slotName(s.slot))}${s.saved ? '' : ' (empty)'}</option>`).join('')}</select></label>${hint}
    <p class="small ink2" style="margin:0 0 8px">When the game starts, GameLogger applies the profile you pick. When you quit, it puts back the profile you were on, unless you changed it yourself during the game. Off unless you turn it on.</p>
    <p class="small" style="margin:0 0 10px">${now}</p>
    <div class="toolbar" style="gap:8px"><button class="btn ghost" id="abApply" ${a.slot && a.running && !a.playing ? '' : 'disabled'} title="Apply the chosen profile now">Apply now</button></div>
    ${feat('pins') ? `<p class="small muted" style="margin:10px 0 0">Connector backup ${info(TIPS.connemergency)}: ${em.conn_emergency ? `any pin at ${fmt(em.conn_emergency_a, 1)} A or more for ${fmt(em.conn_emergency_s)} s switches to Profile ${esc(em.conn_emergency_slot)} (if the WireView's own shutdown hasn't already acted).` : 'off.'}</p>` : ''}
  </div>`;
}

// ---------------------------------------------------------------- SCSKiller
function scsCard(s) {
  const head = `<div class="sec-h"><h2>Shader cache ${info(TIPS.scskiller)}</h2><span class="muted">from SCSKiller</span></div>`;
  if (s.error) return `<div class="card">${head}<p class="muted">${esc(s.error)}</p></div>`;
  if (s.installed === false) return `<div class="card">${head}<p class="muted">SCSKiller isn't installed on this PC.</p></div>`;
  if (!s.found) return `<div class="card">${head}<p class="muted">SCSKiller doesn't list this game.</p></div>`;
  const warmedTs = isoTs(s.warmed_at);
  const ls = s.last_session;
  const rows = [];
  if (warmedTs) rows.push(['Last compiled', `${esc(shortWhen(warmedTs))}${s.warmed_driver ? `, driver ${esc(s.warmed_driver)}` : ''}`]);
  if (s.driver_now) rows.push(['Driver now', `${esc(s.driver_now)}${s.driver_changed ? ' <span class="delta worse">(changed)</span>' : ''}`]);
  if (s.shaders) rows.push(['Shaders', fmt(s.shaders)]);
  if (s.warm_s) rows.push(['A compile takes', s.warm_s < 90 ? `${fmt(s.warm_s)} s` : `${fmt(s.warm_s / 60, s.warm_s < 600 ? 1 : 0)} min`]);
  if (s.cache_bytes) rows.push(['Cache on disk', fmtBytes(s.cache_bytes)]);
  if (ls && ls.requests) rows.push(['Last session', `${fmt(ls.hits / ls.requests * 100, 1)}% from the cache, ${fmt(ls.compiles)} compiled while playing${ls.compiles ? ` (worst ${fmt(ls.worst_ms, 1)} ms)` : ''}`]);
  if (s.anticheat && s.anticheat !== 'None') rows.push(['Anti-cheat', esc(s.anticheat)]);
  const lvl = s.compiling ? 'info' : (s.level === 'muted' ? 'info' : s.level);
  const badgeText = s.compiling ? (s.compile_stopping ? 'Stopping compile…' : 'Compiling now') : s.title;
  const last = s.compile_last;
  let btnHtml = '';
  if (s.compiling) {
    btnHtml = s.compile_ours
      ? `<button class="btn ghost" id="scsStop" ${s.compile_stopping ? 'disabled' : ''}>${s.compile_stopping ? 'Stopping…' : 'Stop compile'}</button>`
      : '';
  } else if (s.can_compile) {
    const busy = s.playing || !!s.compile_other;
    const tip = s.playing ? 'Close the game before compiling its shaders'
      : s.compile_other ? `Already compiling ${s.compile_other.name}` : 'Start compiling shaders in SCSKiller';
    btnHtml = `<button class="btn ${s.needs_rebuild ? 'primary' : 'ghost'}" id="scsCompile" ${busy ? 'disabled' : ''} title="${esc(tip)}">Compile now</button>`;
  } else {
    btnHtml = `<button class="btn ghost" id="scsOpen">Open SCSKiller</button>`;
  }
  const footParts = [];
  if (s.compiling && !s.compile_ours) footParts.push('Running in SCSKiller');
  else if (!s.compiling && s.playing && s.can_compile) footParts.push('Close the game to compile');
  else if (!s.compiling && s.compile_other) footParts.push(`Compiling ${s.compile_other.name}`);
  else {
    if (s.running === false && !s.compiling) footParts.push('SCSKiller isn\'t running: this is from its last check');
    if (s.as_of) footParts.push(`updated ${fmtAgo(s.as_of)}`);
  }
  return `<div class="card" id="scsCard">${head}
    <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:6px">${badge(lvl, badgeText)}
      ${s.compiling && s.compile_elapsed_s != null ? `<span class="small muted tnum">${esc(fmtClock(s.compile_elapsed_s))}</span>` : ''}
      ${s.needs_rebuild && !s.compiling ? '<span class="small ink2">compile before you play</span>' : ''}</div>
    ${s.compiling ? `<p class="small ink2" style="margin:0 0 10px">${esc(s.compile_progress || 'Compiling shaders in SCSKiller…')}</p>` : ''}
    ${!s.compiling && last && last.ok === false ? `<p class="small" style="margin:0 0 10px;color:var(--critical)">Compile failed: ${esc(last.message || 'unknown error')}</p>` : ''}
    ${!s.compiling && last && last.stopped ? `<p class="small ink2" style="margin:0 0 10px">${esc(last.message)}</p>` : ''}
    ${s.reason && !s.compiling ? `<p class="small ink2" style="margin:0 0 10px">${esc(s.reason.charAt(0).toUpperCase() + s.reason.slice(1))}.</p>` : ''}
    ${rows.length ? `<div class="kv small">${rows.map(([k, v]) => `<div>${k}</div><div>${v}</div>`).join('')}</div>` : ''}
    <div class="toolbar" style="margin-top:12px;gap:8px;align-items:center">${btnHtml}
      <span class="small muted">${esc(footParts.join(' · '))}</span></div>
  </div>`;
}

// ---------------------------------------------------------------- mod watch
function fileList(title, list, n, cls) {
  if (!n) return '';
  const shown = list.slice(0, 6), more = list.slice(6);
  const li = (r) => `<li class="small tnum" style="word-break:break-all">${esc(r)}</li>`;
  return `<div style="margin-top:8px"><div class="small" style="font-weight:600${cls ? ';color:var(--critical)' : ''}">${esc(title)} (${fmt(n)})</div>
    <ul style="margin:4px 0 0 18px;padding:0">${shown.map(li).join('')}</ul>
    ${more.length || n > list.length ? `<details class="eff-more"><summary>${fmt(n - shown.length)} more</summary><ul style="margin:4px 0 0 18px;padding:0">${more.map(li).join('')}</ul></details>` : ''}</div>`;
}

function modCard(m) {
  const head = `<div class="sec-h"><h2>Mod watch ${info(TIPS.modwatch)}</h2><span class="muted">read-only: nothing in the game folder is touched</span></div>`;
  if (m.error) return `<div class="card">${head}<p class="muted">${esc(m.error)}</p></div>`;
  if (!m.known) return `<div class="card">${head}<p class="muted">Play the game once with GameLogger running so it knows where it's installed.</p></div>`;
  if (!m.on) {
    const sugg = m.folders || m.suggested || [];
    return `<div class="card" id="modCard">${head}
      <p class="small ink2" style="margin:0 0 8px">Warns you when an update (or anything else) removes, replaces or adds files in these folders, or changes the game's version, so you know before you launch into broken mods. The files as they are now become “as you left them”.</p>
      ${sugg.length ? `<div class="chips" style="margin-bottom:10px">${sugg.map(f => `<span class="chip">${esc(folderLabel(f))}</span>`).join('')}</div>` : '<p class="small muted">No mod folders found yet. You can add folders after turning it on.</p>'}
      <div class="toolbar"><button class="btn primary" data-mw="on">Watch ${sugg.length ? 'these folders' : 'this game'}</button></div></div>`;
  }
  const r = m.last || {};
  let status;
  if (r.error) status = badge('warning', r.error);
  else if (r.ok) status = badge('good', 'Mods as you left them');
  else status = badge('warning', 'Something changed');
  const ver = r.version_changed
    ? `<p class="small" style="margin:8px 0 0"><b>Game updated:</b> ${esc(m.version)} → ${esc(m.version_now || '?')}. Mods often need updating after this.</p>` : '';
  return `<div class="card" id="modCard">${head}
    <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">${status}<span class="small muted">${r.at ? `checked ${esc(fmtAgo(r.at))}` : ''}</span></div>
    ${ver}
    ${fileList('Missing', r.missing || [], r.n_missing, 'critical-ink')}
    ${fileList('Replaced', r.changed || [], r.n_changed)}
    ${fileList('New', r.added || [], r.n_added)}
    <div class="kv small" style="margin-top:12px">
      <div>Game version</div><div>${esc(m.version || '–')}</div>
      <div>As you left it</div><div>${esc(shortWhen(m.baseline_at))}, ${fmt(m.baseline_files)} files</div>
      <div>Folders</div><div><div class="chips">${(m.folders || []).map(f => `<span class="chip">${esc(folderLabel(f))}</span>`).join('') || '<span class="muted">none</span>'}</div></div></div>
    <div class="toolbar" style="margin-top:12px;gap:8px;flex-wrap:wrap">
      <button class="btn" data-mw="check">Check now</button>
      ${!r.ok && !r.error ? '<button class="btn primary" data-mw="accept">This is how it should be</button>' : ''}
      <button class="btn ghost" data-mw="folders">Edit folders</button>
      <button class="btn ghost" data-mw="off">Stop watching</button></div>
  </div>`;
}

// ---------------------------------------------------------------- actions
function bindGameSetup(el, key, d) {
  const again = () => loadGameSetup(key);
  const on = el.querySelector('#abOn'), sel = el.querySelector('#abSlot');
  const saveAb = async () => {
    const slot = sel.value ? +sel.value : null;
    if (on.checked && !slot) { on.checked = false; toast('Pick a profile first'); sel.focus(); return; }
    try {
      await post('/api/abauto', { key, on: on.checked, slot });
      toast(on.checked ? `Profile ${slot} will be applied when this game starts` : (slot ? 'Automatic switching off for this game' : 'Saved'));
    } catch (e) { toast(e.message); }
    again();
  };
  if (on) on.onchange = saveAb;
  if (sel) sel.onchange = saveAb;
  const ap = el.querySelector('#abApply');
  if (ap) ap.onclick = async () => {
    const slot = sel && sel.value ? +sel.value : null;
    if (!slot) return toast('Pick a profile first');
    ap.disabled = true; toast(`Applying Profile ${slot}…`, 6000);
    try { await post('/api/abauto/apply', { slot }); toast(`Profile ${slot} applied`); }
    catch (e) { toast(e.message, 5000); }
    again();
  };
  const ul = el.querySelector('#abUnlock');
  if (ul) ul.onclick = async () => {
    if (!await confirmBox('Clear the connector emergency?', 'Automatic profile switching starts working again. The profile applied right now stays as it is.', 'Clear')) return;
    try { await post('/api/abauto/unlock', {}); toast('Cleared'); } catch (e) { toast(e.message); }
    again();
  };
  // Per-game FPS cap bindings
  const fcOn = el.querySelector('#fcOn'), fcMode = el.querySelector('#fcMode'), fcCustom = el.querySelector('#fcCustom'), fcWrap = el.querySelector('#fcCustomWrap');
  const saveFc = async () => {
    const mode = fcMode ? fcMode.value : 'auto';
    if (fcWrap) fcWrap.style.display = mode === 'custom' ? 'grid' : 'none';
    const cfps = Math.max(30, Math.min(360, Number(fcCustom ? fcCustom.value : 120) || 120));
    try {
      await post('/api/fpscap', { key, on: !!(fcOn && fcOn.checked), mode, custom_fps: cfps });
      const f = d.fpscap || {};
      const tvS = f.tv_fps ? `${f.tv_fps} TV` : 'Auto TV';
      const monS = f.monitor_fps ? `${f.monitor_fps} monitor` : 'Auto monitor';
      toast(fcOn && fcOn.checked
        ? (mode === 'custom' ? `Custom ${cfps} fps cap enabled for this game` : f.tv_auto && f.monitor_auto ? 'Auto FPS cap enabled (just under the refresh rate)'
          : `Auto FPS cap enabled (${f.tv_auto ? 'auto' : f.tv_fps} TV / ${f.monitor_auto ? 'auto' : f.monitor_fps} monitor)`)
        : 'FPS cap off for this game');
    } catch (e) { toast(e.message, 5000); }
    again();
  };
  if (fcOn) fcOn.onchange = saveFc;
  if (fcMode) fcMode.onchange = saveFc;
  if (fcCustom) fcCustom.onchange = saveFc;
  const fcap = d.fpscap || {};
  const fcApplyTv = el.querySelector('#fcApplyTv');
  if (fcApplyTv) fcApplyTv.onclick = async () => {
    try { const r = await post('/api/fpscap', { action: 'apply', fps: fcap.tv_fps || fcap.auto_fps || 120 }); toast(`RTSS limit set to ${r.fps} fps`); again(); }
    catch (e) { toast(e.message, 5000); }
  };
  const fcApplyMon = el.querySelector('#fcApplyMon');
  if (fcApplyMon) fcApplyMon.onclick = async () => {
    try { const r = await post('/api/fpscap', { action: 'apply', fps: fcap.monitor_fps || fcap.auto_fps || 120 }); toast(`RTSS limit set to ${r.fps} fps`); again(); }
    catch (e) { toast(e.message, 5000); }
  };
  const fcApplyCust = el.querySelector('#fcApplyCust');
  if (fcApplyCust) fcApplyCust.onclick = async () => {
    const cf = Math.max(30, Math.min(360, Number(fcCustom ? fcCustom.value : fcap.custom_fps) || 120));
    try { const r = await post('/api/fpscap', { action: 'apply', fps: cf }); toast(`RTSS limit set to ${r.fps} fps`); again(); }
    catch (e) { toast(e.message, 5000); }
  };
  const fcRes = el.querySelector('#fcRestore');
  if (fcRes) fcRes.onclick = async () => {
    try { const r = await post('/api/fpscap', { action: 'restore' }); toast(r.restored ? `RTSS restored (${r.limit || 'Unlimited'})` : 'Nothing to restore'); again(); }
    catch (e) { toast(e.message, 5000); }
  };
  bindScsCard(el.querySelector('#scsCard'), key, d.scskiller || {});
  bindDlssCard(el.querySelector('#dlssCard'), key, d.dlss || {});
  el.querySelectorAll('[data-mw]').forEach(b => b.onclick = async () => {
    const act = b.dataset.mw;
    if (act === 'folders') return editModFolders(key, d.modwatch || {}, again);
    if (act === 'accept' && !await confirmBox('Is this how it should be now?', 'The files and game version as they are now become “as you left them”. Use this after you\'ve updated or changed mods on purpose.', 'Yes, accept')) return;
    if (act === 'off' && !await confirmBox('Stop watching this game?', 'GameLogger stops checking its mod folders. Nothing in the game folder changes.', 'Stop watching')) return;
    b.disabled = true;
    if (act === 'on' || act === 'check' || act === 'accept') toast(act === 'check' ? 'Checking…' : 'Reading the mod folders…', 8000);
    try {
      const r = await post('/api/modwatch', { key, action: act });
      const L = (r.modwatch || {}).last || {};
      toast(act === 'check' ? (L.ok ? 'Mods as you left them' : 'Something changed: see the list') : act === 'off' ? 'Stopped watching' : 'Watching');
    } catch (e) { toast(e.message, 5000); }
    again();
  });
}

function replaceScsCard(card, key, s) {
  if (!card || !document.body.contains(card)) return;
  const tmp = document.createElement('div');
  tmp.innerHTML = scsCard(s || {});
  const next = tmp.firstElementChild;
  if (!next) return;
  card.replaceWith(next);
  bindScsCard(next, key, s || {});
}

function bindScsCard(card, key, s) {
  if (_scsTimer) { clearTimeout(_scsTimer); _scsTimer = null; }
  if (!card) return;                         // card not shown on this PC
  if (!card) return;
  const sc = card.querySelector('#scsCompile');
  if (sc) sc.onclick = async () => {
    sc.disabled = true;
    toast('Starting shader compile in SCSKiller…', 6000);
    try {
      const r = await post('/api/scskiller/compile', { key });
      toast(r.already ? 'Already compiling in SCSKiller' : `Compiling ${r.name || 'shaders'} in SCSKiller…`);
      if (r.scskiller) replaceScsCard(card, key, r.scskiller);
    } catch (e) {
      toast(e.message, 6000);
      try { replaceScsCard(card, key, await api('/api/scskiller/status?key=' + encodeURIComponent(key))); }
      catch (_) { sc.disabled = false; }
    }
  };
  const st = card.querySelector('#scsStop');
  if (st) st.onclick = async () => {
    st.disabled = true;
    toast('Stopping compile and saving progress…', 6000);
    try {
      const r = await post('/api/scskiller/stop', { key, id: s.id });
      if (r.scskiller) replaceScsCard(card, key, r.scskiller);
    } catch (e) {
      toast(e.message, 5000);
      try { replaceScsCard(card, key, await api('/api/scskiller/status?key=' + encodeURIComponent(key))); }
      catch (_) { st.disabled = false; }
    }
  };
  const so = card.querySelector('#scsOpen');
  if (so) so.onclick = async () => {
    try {
      const L = (await api('/api/launchers')).launchers || [];
      const x = L.find(l => /scskiller/i.test(l.name));
      if (!x) return toast('Add SCSKiller to "launchers" in Settings first');
      await post('/api/launch', { i: x.i }); toast('Opening SCSKiller…');
    } catch (e) { toast(e.message); }
  };
  if (s.compiling || s.compile_other) {
    const wasCompiling = !!s.compiling;
    _scsTimer = setTimeout(async () => {
      _scsTimer = null;
      if (!document.body.contains(card)) return;
      try {
        const ns = await api('/api/scskiller/status?key=' + encodeURIComponent(key));
        if (!document.body.contains(card)) return;
        if (wasCompiling && !ns.compiling) {
          const L = ns.compile_last;
          if (L && L.ok === false) toast('Shader compile failed', 6000);
          else if (L && L.stopped) toast('Shader compile stopped — progress saved', 5000);
          else toast('Shaders compiled', 5000);
        }
        replaceScsCard(card, key, ns);
      } catch (_) {
        if (document.body.contains(card)) bindScsCard(card, key, s);
      }
    }, 2500);
  }
}

function editModFolders(key, m, done) {
  modal(`<h2>Watched folders</h2>
    <p class="small ink2" style="margin:0">One per line, relative to the game folder (<span class="tnum">${esc(m.root || '')}</span>). Use <b>.</b> for the game folder's own files. Saving makes the files as they are now the new “as you left them”.</p>
    <textarea id="mwF" rows="7" style="font-family:var(--mono, monospace)">${esc((m.folders || []).join('\n'))}</textarea>
    <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn primary" data-ok>Save</button></div>`, (box, close) => {
    box.querySelector('[data-x]').onclick = close;
    box.querySelector('[data-ok]').onclick = async () => {
      const folders = box.querySelector('#mwF').value.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
      if (!folders.length) return toast('Add at least one folder');
      try { await post('/api/modwatch', { key, action: 'folders', folders }); close(); toast('Folders saved'); done(); }
      catch (e) { toast(e.message, 5000); }
    };
  });
}
