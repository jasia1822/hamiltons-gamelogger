// GameLogger dashboard - HDR & SDR Screenshots gallery, Before/After Comparisons tab & interactive zoom/slider viewer.

const Screenshots = (() => {
  const TONE_LABELS = {
    hable: 'Hable (default)',
    aces: 'ACES (filmic)',
    uncharted2: 'Uncharted 2',
    reinhard: 'Reinhard (luminance)',
    'reinhard-rgb': 'Reinhard (RGB)',
    linear: 'Linear (clip)',
  };
  const COLOR_LABELS = {
    clip: 'Clip (default)',
    desaturate: 'Desaturate',
    darken: 'Darken',
  };
  const PRESETS = [
    { name: 'Default', tone_map: 'hable', exposure: 0.0, color_map: 'clip' },
    { name: 'Brighter +0.5', tone_map: 'hable', exposure: 0.5, color_map: 'clip' },
    { name: 'Brighter +1.0', tone_map: 'hable', exposure: 1.0, color_map: 'desaturate' },
    { name: 'Filmic ACES', tone_map: 'aces', exposure: 0.0, color_map: 'desaturate' },
    { name: 'Vivid Reinhard', tone_map: 'reinhard', exposure: 0.2, color_map: 'desaturate' },
  ];

  const thumbUrl = (s) => `/screenshots/${encodeURIComponent(s.id)}/thumb.jpg?v=${s.sdr_ver || 1}`;
  const sdrUrl = (s, dl = false) => `/screenshots/${encodeURIComponent(s.id)}/sdr.jpg?v=${s.sdr_ver || 1}${dl ? '&download=1' : ''}`;
  const hdrUrl = (s) => `/screenshots/${encodeURIComponent(s.id)}/hdr.png`;
  const splitUrl = (c, split = 0.5, labels = true, dl = false, left = 0, right = 1) =>
    `/api/comparisons/split.jpg?id=${encodeURIComponent(c.id)}&split=${Number(split).toFixed(4)}&labels=${labels ? 1 : 0}&left=${left}&right=${right}${dl ? '&download=1' : ''}`;

  function fmtHotkey(hk) {
    if (!hk) return '';
    const u = String(hk).toUpperCase();
    if (u === 'PAUSE' || u === 'PAUSEBREAK' || u === 'BREAK') return 'Pause / Break';
    if (u === 'SCROLLLOCK') return 'Scroll Lock';
    if (u === 'PRINTSCREEN' || u === 'PRTSC') return 'Print Screen';
    return hk;
  }

  function fmtDeltaTime(a, b) {
    const dt = Math.abs((b || 0) - (a || 0));
    if (dt < 60) return `${Math.round(dt)} s apart`;
    if (dt < 3600) return `${Math.round(dt / 60)} min apart`;
    return `${(dt / 3600).toFixed(1)} h apart`;
  }

  async function copySdr(shot, local) {
    if (local !== false) {
      try {
        await post('/api/screenshots/copy', { id: shot.id });
        toast('Copied SDR image — paste into Discord with Ctrl+V', 3500);
        return;
      } catch (e) {
        // Fallback to browser clipboard below
      }
    }
    try {
      const resp = await fetch(sdrUrl(shot), { cache: 'no-store' });
      const blob = await resp.blob();
      const fname = `${String(shot.game_name || 'screenshot').replace(/[^A-Za-z0-9]+/g, '-').toLowerCase()}-sdr.jpg`;
      if (navigator.canShare && navigator.share) {
        const file = new File([blob], fname, { type: 'image/jpeg' });
        if (navigator.canShare({ files: [file] })) {
          await navigator.share({ files: [file], title: shot.game_name || 'Screenshot' });
          return;
        }
      }
      if (navigator.clipboard && window.ClipboardItem) {
        const bmp = await createImageBitmap(blob);
        const cv = document.createElement('canvas');
        cv.width = bmp.width; cv.height = bmp.height;
        cv.getContext('2d').drawImage(bmp, 0, 0);
        const pngBlob = await new Promise(res => cv.toBlob(res, 'image/png'));
        await navigator.clipboard.write([new ClipboardItem({ 'image/png': pngBlob })]);
        toast('Copied SDR image to clipboard', 3500);
        return;
      }
    } catch (e) {
      if (e && e.name === 'AbortError') return;
    }
    const a = document.createElement('a');
    a.href = sdrUrl(shot, true);
    a.download = '';
    document.body.append(a);
    a.click();
    a.remove();
    toast('Downloading SDR image for sharing', 3000);
  }

  async function copySplit(cmp, split, labels, local, left = 0, right = 1) {
    if (local !== false) {
      try {
        await post('/api/comparisons/copy-split', { id: cmp.id, split, labels, left, right });
        toast('Copied split comparison — paste into Discord with Ctrl+V', 3500);
        return;
      } catch (e) {
        // fallback below
      }
    }
    const a = document.createElement('a');
    a.href = splitUrl(cmp, split, labels, true, left, right);
    a.download = '';
    document.body.append(a);
    a.click();
    a.remove();
    toast('Downloading split comparison image', 3000);
  }

  async function captureNow(opts = {}) {
    const delay_s = opts.delay_s || 0;
    const btn = opts.btn;
    const prevTxt = btn ? btn.textContent : '';
    if (btn) btn.disabled = true;
    try {
      if (delay_s > 0 && btn) {
        for (let s = Math.ceil(delay_s); s > 0; s--) {
          btn.textContent = `Capturing in ${s}…`;
          await new Promise(r => setTimeout(r, 1000));
        }
        btn.textContent = 'Capturing…';
      } else if (btn) {
        btn.textContent = 'Capturing…';
      }
      const r = await post('/api/screenshots/capture', { delay_s: 0, source: opts.source || 'dashboard' });
      const sh = r.shot;
      toast(`${sh.hdr ? 'HDR screenshot' : 'Screenshot'} saved (${sh.game_name})`, 3500);
      return sh;
    } catch (e) {
      toast(e.message || 'Screenshot failed', 5000);
      return null;
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = prevTxt; }
    }
  }

  async function captureCompareNow(opts = {}) {
    const delay_s = opts.delay_s || 0;
    const btn = opts.btn;
    const prevTxt = btn ? btn.textContent : '';
    if (btn) btn.disabled = true;
    try {
      if (delay_s > 0 && btn) {
        for (let s = Math.ceil(delay_s); s > 0; s--) {
          btn.textContent = `Capturing in ${s}…`;
          await new Promise(r => setTimeout(r, 1000));
        }
        btn.textContent = 'Capturing…';
      } else if (btn) {
        btn.textContent = 'Capturing…';
      }
      const r = await post('/api/comparisons/capture', { delay_s: 0, source: opts.source || 'dashboard' });
      if (r.stage === 'before') {
        toast(`Shot A saved (${r.shot.game_name}) — change your setting and capture Shot B`, 5000);
      } else if (r.stage === 'paired') {
        toast(`Comparison linked (${r.comparison.game_name})`, 4000);
      }
      return r;
    } catch (e) {
      toast(e.message || 'Comparison capture failed', 5000);
      return null;
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = prevTxt; }
    }
  }

  function cardHtml(s, idx, local) {
    const pills = [];
    if (s.fps != null) pills.push(`${fmt(s.fps)} fps`);
    if (s.hdr && s.hdr_peak_nits != null) pills.push(`${fmt(s.hdr_peak_nits)} nits`);
    if (s.width && s.height) pills.push(`${s.width}×${s.height}`);
    return `
      <article class="shot-card" data-shot-idx="${idx}" data-shot-id="${esc(s.id)}">
        <div class="shot-thumb" role="button" tabindex="0" aria-label="View ${esc(s.game_name)} screenshot">
          <img src="${esc(thumbUrl(s))}" alt="${esc(s.game_name)}" loading="lazy">
          <span class="shot-badge ${s.hdr ? 'hdr' : 'sdr'}">${s.hdr ? 'HDR' : 'SDR'}</span>
          <button type="button" class="btn shot-quick-copy" data-copy-id="${esc(s.id)}" title="${local !== false ? 'Copy SDR image for Discord (Ctrl+V)' : 'Share or save SDR image'}">
            <svg viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
            <span>${local !== false ? 'Copy SDR' : 'Share SDR'}</span>
          </button>
        </div>
        <div class="shot-body">
          <div class="shot-title">${esc(s.game_name || 'Desktop')}</div>
          <div class="shot-meta"><span>${fmtWhen(s.ts)}</span>${pills.length ? ` · <span class="tnum">${esc(pills.join(' · '))}</span>` : ''}</div>
          ${s.note ? `<div class="shot-note">${esc(s.note)}</div>` : ''}
        </div>
      </article>`;
  }

  function compareCardHtml(c, idx) {
    const b = c.before || {};
    const a = c.after || {};
    const bLbl = c.before_label || 'Before';
    const aLbl = c.after_label || 'After';
    const title = c.title || c.game_name || 'Desktop';
    const subGame = c.title ? `${c.game_name || 'Desktop'} · ` : '';
    const deltas = [];
    if (b.fps != null && a.fps != null) {
      const df = a.fps - b.fps;
      const cls = Math.abs(df) < 1 ? '' : (df > 0 ? 'pos' : 'neg');
      deltas.push(`<span class="cmp-delta ${cls}">${fmt(b.fps)} → ${fmt(a.fps)} fps${Math.abs(df) >= 1 ? ` (${df > 0 ? '+' : ''}${fmt(df)})` : ''}</span>`);
    }
    if (b.hdr && a.hdr && b.hdr_peak_nits != null && a.hdr_peak_nits != null) {
      const dn = Math.round(a.hdr_peak_nits - b.hdr_peak_nits);
      if (Math.abs(dn) >= 15) {
        deltas.push(`<span class="cmp-delta">${fmt(b.hdr_peak_nits)} → ${fmt(a.hdr_peak_nits)} nits</span>`);
      }
    }
    const res = (a.width && a.height) ? `${a.width}×${a.height}` : ((b.width && b.height) ? `${b.width}×${b.height}` : '');
    const nShots = (c.shots || []).length;
    return `
      <article class="shot-card cmp-card" data-cmp-idx="${idx}" data-cmp-id="${esc(c.id)}">
        <div class="cmp-thumb" role="button" tabindex="0" aria-label="Compare ${esc(title)}: ${esc(bLbl)} vs ${esc(aLbl)}">
          <img class="cmp-img-after" src="${esc(thumbUrl(a))}" alt="${esc(aLbl)}" loading="lazy" draggable="false">
          <img class="cmp-img-before" src="${esc(thumbUrl(b))}" alt="${esc(bLbl)}" loading="lazy" draggable="false" style="clip-path:inset(0 50% 0 0)">
          <div class="cmp-card-line" style="left:50%">
            <span class="cmp-card-knob" aria-hidden="true">◂▸</span>
          </div>
          <span class="cmp-tag left">${esc(bLbl)}</span>
          <span class="cmp-tag right">${esc(aLbl)}</span>
          <span class="shot-badge ${c.hdr ? 'hdr' : 'sdr'} cmp-hdr-badge">${c.hdr ? 'HDR' : 'SDR'}</span>
          ${nShots > 2 ? `<span class="shot-badge sdr cmp-multi-badge">${nShots}-way</span>` : ''}
        </div>
        <div class="shot-body">
          <div class="shot-title">${esc(title)}</div>
          <div class="shot-meta"><span>${esc(subGame)}${fmtWhen(c.ts)}</span>${res ? ` · <span class="tnum">${esc(res)}</span>` : ''}</div>
          ${deltas.length ? `<div class="cmp-deltas">${deltas.join('')}</div>` : ''}
          ${c.note ? `<div class="shot-note">${esc(c.note)}</div>` : ''}
        </div>
      </article>`;
  }

  // ---------------------------------------------------------------- single-shot lightbox
  function openLightbox(list, startIdx, opts = {}) {
    if (!list || !list.length) return;
    let idx = Math.max(0, Math.min(list.length - 1, startIdx || 0));
    const local = opts.local !== undefined ? opts.local : (G.status.local !== false);
    const onChanged = opts.onChanged || (() => {});
    let viewMode = 'hdr';
    let toneOpen = false;
    let pollTimer = null;
    let zoom = null;             // { idx, fx, fy } while zoomed in: the point of the picture at the middle of the view
    let zctl = null;             // the zoom controls for the picture on screen now

    const modal = document.createElement('div');
    modal.className = 'modal shot-modal';
    const untrap = typeof trapModalFocus === 'function' ? trapModalFocus(modal) : () => {};

    const close = () => {
      if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
      document.removeEventListener('keydown', onKey);
      untrap();
      modal.remove();
    };
    modal._close = close;

    const isTopModal = () => {
      const ms = document.querySelectorAll('.modal:not(.closing)');
      return !ms.length || ms[ms.length - 1] === modal;
    };

    const onKey = (e) => {
      if (!isTopModal()) return;
      if (e.target && e.target.closest('input,textarea,select')) return;
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === 'Escape') { e.preventDefault(); if (zctl && zctl.zoomed()) zctl.fit(); else close(); }
      else if (e.key.toLowerCase() === 'z' && zctl) { e.preventDefault(); zctl.toggle(); }
      else if (e.key === 'ArrowLeft' && idx > 0) { idx--; render(); }
      else if (e.key === 'ArrowRight' && idx < list.length - 1) { idx++; render(); }
      else if (e.key.toLowerCase() === 'h') {
        const s = list[idx];
        if (s && s.hdr && s.has_hdr_png) { viewMode = viewMode === 'hdr' ? 'sdr' : 'hdr'; render(); }
      }
    };
    document.addEventListener('keydown', onKey);

    const scheduleHdrPoll = (s, tries = 0) => {
      if (tries >= 20 || !s.hdr || s.has_hdr_png || !s.hdr_png_pending) return;
      pollTimer = setTimeout(async () => {
        if (!modal.isConnected || list[idx] !== s) return;
        try {
          const fresh = await api('/api/screenshot?id=' + encodeURIComponent(s.id));
          if (fresh && fresh.id === s.id) {
            Object.assign(s, fresh);
            if (s.has_hdr_png && modal.isConnected) { viewMode = 'hdr'; render(); return; }
          }
        } catch (e) { }
        scheduleHdrPoll(s, tries + 1);
      }, 1200);
    };

    // click the picture for actual pixels, anchored where you clicked; drag to look around; click again (or Esc) to fit.
    // Switching HDR/SDR keeps the same spot in view, so the two can be compared up close.
    const bindZoom = () => {
      const img = modal.querySelector('#lbImg'), stage = modal.querySelector('.shot-lb-stage');
      zctl = null;
      if (!img || !stage) return;
      if (zoom && zoom.idx !== idx) zoom = null;
      let k = 1, tx = 0, ty = 0, down = null;
      const geo = () => ({ ox: img.offsetLeft, oy: img.offsetTop, w: img.offsetWidth, h: img.offsetHeight, SW: stage.clientWidth, SH: stage.clientHeight });
      const clamp = (g) => {
        const W = g.w * k, H = g.h * k;
        tx = W <= g.SW ? (g.SW - W) / 2 - g.ox : Math.min(-g.ox, Math.max(g.SW - W - g.ox, tx));
        ty = H <= g.SH ? (g.SH - H) / 2 - g.oy : Math.min(-g.oy, Math.max(g.SH - H - g.oy, ty));
      };
      const put = () => { img.style.transform = k === 1 ? '' : `translate(${tx.toFixed(1)}px, ${ty.toFixed(1)}px) scale(${k.toFixed(4)})`; };
      const remember = (g) => { zoom = { idx, fx: (g.SW / 2 - g.ox - tx) / (k * g.w), fy: (g.SH / 2 - g.oy - ty) / (k * g.h) }; };
      // fx/fy: a point of the picture (0 to 1); cx/cy: where in the stage it should land
      const zoomTo = (fx, fy, cx, cy) => {
        const g = geo();
        if (!img.naturalWidth || !g.w) return;
        k = Math.max(2, img.naturalWidth / (window.devicePixelRatio || 1) / g.w);
        tx = cx - g.ox - k * fx * g.w; ty = cy - g.oy - k * fy * g.h;
        clamp(g); put(); remember(g);
        stage.classList.add('zoomed');
        const hint = stage.querySelector('.shot-zoom-hint');
        if (hint) hint.textContent = `${k * (window.devicePixelRatio || 1) / (img.naturalWidth / g.w) > 1.02 ? `${fmt(k, 1)}×` : 'Actual pixels'} · drag to look around · click to fit`;
      };
      const fit = () => {
        k = 1; tx = ty = 0; put(); zoom = null; stage.classList.remove('zoomed');
        const hint = stage.querySelector('.shot-zoom-hint'); if (hint) hint.textContent = 'Click for actual pixels';
      };
      const at = (e) => { const r = stage.getBoundingClientRect(); return [e.clientX - r.left - stage.clientLeft, e.clientY - r.top - stage.clientTop]; };
      img.addEventListener('dragstart', e => e.preventDefault());
      img.addEventListener('pointerdown', e => {
        if (e.button !== 0 || !img.naturalWidth) return;
        down = { x: e.clientX, y: e.clientY, tx, ty, moved: false };
        try { img.setPointerCapture(e.pointerId); } catch (err) { }
        e.preventDefault();
      });
      img.addEventListener('pointermove', e => {
        if (!down) return;
        const dx = e.clientX - down.x, dy = e.clientY - down.y;
        if (!down.moved && Math.hypot(dx, dy) < 4) return;
        down.moved = true;
        if (k === 1) return;
        stage.classList.add('panning');
        tx = down.tx + dx; ty = down.ty + dy;
        const g = geo(); clamp(g); put(); remember(g);
      });
      const up = (e, cancel) => {
        if (!down) return;
        const d = down; down = null; stage.classList.remove('panning');
        if (cancel || d.moved) return;
        if (k !== 1) { fit(); return; }
        const g = geo(), [cx, cy] = at(e);
        zoomTo((cx - g.ox) / g.w, (cy - g.oy) / g.h, cx, cy);
      };
      img.addEventListener('pointerup', e => up(e, false));
      img.addEventListener('pointercancel', e => up(e, true));
      zctl = {
        zoomed: () => k !== 1,
        fit,
        toggle: () => { if (k !== 1) fit(); else { const g = geo(); zoomTo(.5, .5, g.SW / 2, g.SH / 2); } },
      };
      // back to the spot you were looking at (after HDR/SDR was switched)
      if (zoom) {
        const z = zoom, go = () => {
          img.style.visibility = '';
          if (!img.isConnected || !img.naturalWidth) return;
          stage.classList.add('snap');                    // straight there, no zoom animation, so a quick A/B swap stays put
          const g = geo(); zoomTo(z.fx, z.fy, g.SW / 2, g.SH / 2);
          void img.offsetWidth; stage.classList.remove('snap');
        };
        if (img.complete && img.naturalWidth) go();
        else { img.style.visibility = 'hidden'; img.addEventListener('load', go, { once: true }); img.addEventListener('error', go, { once: true }); }
      }
    };

    const render = () => {
      if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
      const s = list[idx];
      if (!s) { close(); return; }
      const canHdr = Boolean(s.hdr && s.has_hdr_png);
      if (!canHdr) viewMode = 'sdr';
      const showingHdr = canHdr && viewMode === 'hdr';
      const imgSrc = showingHdr ? hdrUrl(s) : sdrUrl(s);

      scheduleHdrPoll(s, 0);

      const infoBits = [];
      if (s.width && s.height) infoBits.push(`${s.width}×${s.height}`);
      if (s.display) infoBits.push(s.display);
      if (s.fps != null) infoBits.push(`${fmt(s.fps)} fps`);
      if (s.hdr && s.hdr_peak_nits != null) infoBits.push(`Peak ${fmt(s.hdr_peak_nits)} nits`);
      if (s.hdr && s.hdr_avg_nits != null) infoBits.push(`Avg ${fmt(s.hdr_avg_nits)} nits`);

      modal.innerHTML = `
        <div class="shot-lb" role="dialog" aria-modal="true" aria-label="${esc(s.game_name)} screenshot">
          <div class="shot-lb-top">
            <div class="shot-lb-head">
              <b>${esc(s.game_name || 'Desktop')}</b>
              <span class="muted small">${fmtWhen(s.ts)}</span>
              ${infoBits.length ? `<span class="muted small tnum">· ${esc(infoBits.join(' · '))}</span>` : ''}
            </div>
            <div class="toolbar">
              ${s.hdr ? `
                <div class="seg-tabs" role="group" aria-label="Image view mode">
                  <button type="button" class="btn ghost ${showingHdr ? 'on' : ''}" id="lbModeHdr" ${canHdr ? '' : 'disabled'} title="${canHdr ? 'View true HDR directly on your OLED monitor/TV (shortcut: H)' : 'Preparing HDR view…'}">${canHdr ? 'HDR view' : 'HDR preparing…'}</button>
                  <button type="button" class="btn ghost ${!showingHdr ? 'on' : ''}" id="lbModeSdr" title="Preview the SDR image that Discord and friends will see (shortcut: H)">SDR (Discord)</button>
                </div>` : '<span class="chip">SDR capture</span>'}
              <button type="button" class="btn ghost" id="lbClose" aria-label="Close">✕</button>
            </div>
          </div>

          <div class="shot-lb-stage">
            ${idx > 0 ? '<button type="button" class="shot-nav prev" id="lbPrev" aria-label="Previous screenshot">‹</button>' : ''}
            <img src="${esc(imgSrc)}" alt="${esc(s.game_name)}" id="lbImg" class="${showingHdr ? 'is-hdr' : 'is-sdr'}">
            <div class="shot-zoom-hint" aria-hidden="true">Click for actual pixels</div>
            ${idx < list.length - 1 ? '<button type="button" class="shot-nav next" id="lbNext" aria-label="Next screenshot">›</button>' : ''}
            <div class="shot-lb-pill ${showingHdr ? 'hdr' : 'sdr'}">
              ${showingHdr ? 'Viewing true HDR · Share buttons always send SDR' : (s.hdr ? `SDR via hdrfix (${esc(TONE_LABELS[s.tone_map] || s.tone_map)}${s.exposure ? `, ${s.exposure > 0 ? '+' : ''}${fmt(s.exposure, 1)} EV` : ''})` : 'Standard SDR screenshot')}
            </div>
          </div>

          <div class="shot-lb-bar">
            <div class="toolbar">
              <button type="button" class="btn primary" id="lbCopy">
                <svg viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
                ${local ? 'Copy SDR for Discord' : 'Share SDR'}
              </button>
              <a class="btn" href="${esc(sdrUrl(s, true))}" download>Download SDR</a>
              ${local && s.has_jxr ? '<button type="button" class="btn" id="lbTone">' + (toneOpen ? 'Hide SDR tuner' : 'Tune SDR look') + '</button>' : ''}
              ${local && (s.has_jxr || s.has_hdr_png) ? '<button type="button" class="btn ghost" id="lbOpenHdr" title="Open the raw HDR file in Windows Photos">Open HDR (.jxr)</button>' : ''}
              ${s.session_id ? `<a class="btn ghost" id="lbSess" href="#/session/${encodeURIComponent(s.session_id)}">Open session</a>` : ''}
            </div>
            <div class="toolbar">
              ${local ? '<button type="button" class="btn ghost" id="lbFolder">Folder</button>' : ''}
              ${local ? '<button type="button" class="btn ghost danger" id="lbDel">Delete</button>' : ''}
            </div>
          </div>

          ${local && s.has_jxr && toneOpen ? `
            <div class="shot-tuner">
              <div class="shot-tuner-presets">
                <span class="small ink2">Quick looks:</span>
                ${PRESETS.map((p, pi) => `<button type="button" class="btn ghost" data-preset="${pi}">${esc(p.name)}</button>`).join('')}
              </div>
              <div class="shot-tuner-grid">
                <label class="small"><span>Tone-mapping</span>
                  <select id="tnMap">${Object.entries(TONE_LABELS).map(([k, lbl]) => `<option value="${k}" ${s.tone_map === k ? 'selected' : ''}>${esc(lbl)}</option>`).join('')}</select>
                </label>
                <label class="small"><span>Exposure: <b id="tnExpVal" class="tnum">${(s.exposure || 0) >= 0 ? '+' : ''}${fmt(s.exposure || 0, 1)}</b> stops</span>
                  <input type="range" id="tnExp" min="-2.5" max="2.5" step="0.1" value="${s.exposure || 0}">
                </label>
                <label class="small"><span>Colour mapping</span>
                  <select id="tnColor">${Object.entries(COLOR_LABELS).map(([k, lbl]) => `<option value="${k}" ${(s.color_map || 'clip') === k ? 'selected' : ''}>${esc(lbl)}</option>`).join('')}</select>
                </label>
                <div style="align-self:end"><button type="button" class="btn primary" id="tnApply">Apply to SDR</button></div>
              </div>
            </div>` : ''}

          <div class="shot-lb-note">
            <input type="text" id="lbNote" value="${esc(s.note || '')}" placeholder="${local ? 'Add a note (e.g. DLSS preset, HDR mod, location)…' : 'No note'}" ${local ? '' : 'readonly'}>
            ${local ? '<button type="button" class="btn ghost" id="lbSaveNote">Save note</button>' : ''}
          </div>
        </div>`;

      modal.querySelector('#lbClose').onclick = close;
      const prevB = modal.querySelector('#lbPrev'); if (prevB) prevB.onclick = () => { idx--; render(); };
      const nextB = modal.querySelector('#lbNext'); if (nextB) nextB.onclick = () => { idx++; render(); };
      const mHdr = modal.querySelector('#lbModeHdr'); if (mHdr) mHdr.onclick = () => { viewMode = 'hdr'; render(); };
      const mSdr = modal.querySelector('#lbModeSdr'); if (mSdr) mSdr.onclick = () => { viewMode = 'sdr'; render(); };
      modal.querySelector('#lbCopy').onclick = () => copySdr(s, local);
      const sessL = modal.querySelector('#lbSess'); if (sessL) sessL.onclick = () => close();

      const openH = modal.querySelector('#lbOpenHdr');
      if (openH) openH.onclick = async () => {
        try { await post('/api/screenshots/open-hdr', { id: s.id }); toast('Opening HDR file…'); }
        catch (e) { toast(e.message, 4000); }
      };
      const foldB = modal.querySelector('#lbFolder');
      if (foldB) foldB.onclick = () => post('/api/screenshots/open-folder', { id: s.id }).catch(e => toast(e.message, 4000));

      const toneB = modal.querySelector('#lbTone');
      if (toneB) toneB.onclick = () => { toneOpen = !toneOpen; if (toneOpen) viewMode = 'sdr'; render(); };

      if (toneOpen) {
        const expInp = modal.querySelector('#tnExp');
        const expVal = modal.querySelector('#tnExpVal');
        if (expInp) expInp.oninput = () => { const v = Number(expInp.value); expVal.textContent = (v >= 0 ? '+' : '') + fmt(v, 1); };
        const applyTone = async (payload, btn) => {
          if (btn) btn.disabled = true;
          try {
            const r = await post('/api/screenshots/reconvert', { id: s.id, ...payload });
            Object.assign(s, r.shot);
            viewMode = 'sdr';
            toast('SDR updated with hdrfix');
            onChanged();
            render();
          } catch (e) { toast(e.message, 5000); if (btn) btn.disabled = false; }
        };
        const appB = modal.querySelector('#tnApply');
        if (appB) appB.onclick = () => applyTone({
          tone_map: modal.querySelector('#tnMap').value,
          exposure: Number(modal.querySelector('#tnExp').value),
          color_map: modal.querySelector('#tnColor').value,
        }, appB);
        modal.querySelectorAll('[data-preset]').forEach(b => b.onclick = () => {
          const p = PRESETS[+b.dataset.preset];
          applyTone({ tone_map: p.tone_map, exposure: p.exposure, color_map: p.color_map }, b);
        });
      }

      const saveNoteB = modal.querySelector('#lbSaveNote');
      if (saveNoteB) saveNoteB.onclick = async () => {
        try {
          const r = await post('/api/screenshots/update', { id: s.id, note: modal.querySelector('#lbNote').value });
          Object.assign(s, r.shot);
          toast('Note saved');
          onChanged();
        } catch (e) { toast(e.message, 4000); }
      };

      const delB = modal.querySelector('#lbDel');
      if (delB) delB.onclick = async () => {
        if (!await confirmBox('Delete this screenshot?', 'It will be sent to the Windows Recycle Bin.', 'Delete', true)) return;
        try {
          await post('/api/screenshots/delete', { id: s.id });
          list.splice(idx, 1);
          toast('Screenshot moved to Recycle Bin');
          onChanged();
          zoom = null;
          if (!list.length) close();
          else { idx = Math.min(idx, list.length - 1); render(); }
        } catch (e) { toast(e.message, 5000); }
      };
      bindZoom();
    };

    modal.addEventListener('click', (e) => { if (e.target === modal) close(); });
    document.body.append(modal);
    render();
  }

  // ---------------------------------------------------------------- full-stage interactive comparison viewer
  function openCompareViewer(list, startIdx, opts = {}) {
    if (!list || !list.length) return;
    let idx = Math.max(0, Math.min(list.length - 1, startIdx || 0));
    const local = opts.local !== undefined ? opts.local : (G.status.local !== false);
    const onChanged = opts.onChanged || (() => {});

    let colorMode = 'hdr';       // 'hdr' | 'sdr'
    let viewMode = 'slider';     // 'slider' | 'side' | 'grid' | 'flip' | 'diff'
    let leftIdx = 0;             // active left shot index (0..N-1) for 2-4 way
    let rightIdx = 1;            // active right shot index (0..N-1) for 2-4 way
    let flipIdx = 0;             // active shot index in Flip mode
    let split = 0.5;             // 0..1 viewport fraction
    let scale = 1.0;             // >= 1.0 relative to Fit
    let tx = 0, ty = 0;          // image top-left inside stage (px)
    let baseW = 0, baseH = 0, stageW = 0, stageH = 0, fitScale = 1;
    let natW = 1920, natH = 1080;
    let crispPixels = false;
    let showLabels = true;
    let flipShowingB = false;
    let spaceHeld = false;
    let diffGain = 4;
    let editOpen = false;
    let pollTimer = null;
    let diffDataUrl = null;
    let diffCacheKey = '';
    let diffStatusText = '';
    let diffSeq = 0;

    const modal = document.createElement('div');
    modal.className = 'modal cmp-modal';
    const untrap = typeof trapModalFocus === 'function' ? trapModalFocus(modal) : () => {};

    const getShots = (c) => (c && Array.isArray(c.shots) && c.shots.length >= 2) ? c.shots : [c.before, c.after];
    const getLabels = (c, n) => {
      if (c && Array.isArray(c.labels) && c.labels.length === n) return c.labels;
      return [c.before_label || 'Before', c.after_label || 'After', 'Shot C', 'Shot D'].slice(0, n);
    };

    const isTopModal = () => {
      const ms = document.querySelectorAll('.modal:not(.closing)');
      return !ms.length || ms[ms.length - 1] === modal;
    };

    const currentImgSplit = () => {
      const curW = baseW * scale;
      return curW > 0 ? clamp((split * stageW - tx) / curW, 0, 1) : split;
    };

    let resizeObs = null;
    const close = () => {
      if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
      if (resizeObs) { resizeObs.disconnect(); resizeObs = null; }
      if (document.fullscreenElement === modal) document.exitFullscreen().catch(() => {});
      document.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('keyup', onKeyUp);
      untrap();
      modal.remove();
    };
    modal._close = close;

    const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

    function computeFit(stageEl) {
      if (!stageEl) return;
      const r = stageEl.getBoundingClientRect();
      stageW = Math.max(1, r.width);
      stageH = Math.max(1, r.height);
      const curC = list[idx];
      const nSh = curC ? getShots(curC).length : 2;
      let availW = stageW, availH = stageH;
      if (viewMode === 'side') {
        availW = Math.max(1, (stageW - 2) / 2);
      } else if (viewMode === 'grid') {
        const cols = nSh === 3 ? 3 : 2;
        const rows = nSh === 4 ? 2 : 1;
        availW = Math.max(1, (stageW - (cols - 1) * 2) / cols);
        availH = Math.max(1, (stageH - (rows - 1) * 2) / rows);
      }
      fitScale = Math.min(availW / natW, availH / natH);
      baseW = natW * fitScale;
      baseH = natH * fitScale;
    }

    function _vpSize() {
      const curC = list[idx];
      const nSh = curC ? getShots(curC).length : 2;
      if (viewMode === 'side') return [Math.max(1, (stageW - 2) / 2), stageH];
      if (viewMode === 'grid') {
        const cols = nSh === 3 ? 3 : 2;
        const rows = nSh === 4 ? 2 : 1;
        return [Math.max(1, (stageW - (cols - 1) * 2) / cols), Math.max(1, (stageH - (rows - 1) * 2) / rows)];
      }
      return [stageW, stageH];
    }

    function clampPan() {
      const [vpW, vpH] = _vpSize();
      const curW = baseW * scale;
      const curH = baseH * scale;
      if (curW <= vpW + 0.5) tx = (vpW - curW) / 2;
      else tx = clamp(tx, vpW - curW, 0);
      if (curH <= vpH + 0.5) ty = (vpH - curH) / 2;
      else ty = clamp(ty, vpH - curH, 0);
    }

    function setZoom(newScale, anchorX = null, anchorY = null) {
      const [vpW, vpH] = _vpSize();
      const maxS = Math.max(8, 8 / Math.max(0.05, fitScale));
      const clamped = clamp(newScale, 1.0, maxS);
      const oldW = baseW * scale;
      const oldH = baseH * scale;
      const ax = anchorX == null ? vpW / 2 : anchorX;
      const ay = anchorY == null ? vpH / 2 : anchorY;
      const ix = oldW > 0 ? (ax - tx) / oldW : 0.5;
      const iy = oldH > 0 ? (ay - ty) / oldH : 0.5;
      scale = clamped;
      const newW = baseW * scale;
      const newH = baseH * scale;
      tx = ax - ix * newW;
      ty = ay - iy * newH;
      clampPan();
      applyTransform();
    }

    function setNativeZoom(mult, anchorX = null, anchorY = null) {
      if (fitScale <= 0) return;
      setZoom(Math.max(1.0, mult / fitScale), anchorX, anchorY);
    }

    function resetView() {
      scale = 1.0;
      clampPan();
      applyTransform();
    }

    function applyTransform() {
      const stage = modal.querySelector('#cmpStage');
      if (!stage) return;
      const curW = baseW * scale;
      const curH = baseH * scale;
      const crisp = crispPixels || (scale * fitScale >= 2.0);
      stage.classList.toggle('is-zoomed', scale > 1.01);
      stage.classList.toggle('crisp', crisp);

      if (viewMode === 'slider' || viewMode === 'flip' || viewMode === 'diff') {
        const wrap = stage.querySelector('.cmp-world');
        if (wrap) {
          wrap.style.width = `${baseW}px`;
          wrap.style.height = `${baseH}px`;
          wrap.style.transform = `translate3d(${tx}px, ${ty}px, 0) scale(${scale})`;
        }
        const imgBefore = stage.querySelector('#cmpImgBefore');
        const imgAfter = stage.querySelector('#cmpImgAfter');
        const divider = stage.querySelector('#cmpDivider');
        if (viewMode === 'slider') {
          const showingBOnly = spaceHeld;
          const imgFrac = showingBOnly ? 0 : currentImgSplit();
          if (imgBefore) imgBefore.style.clipPath = `inset(0 ${((1 - imgFrac) * 100).toFixed(4)}% 0 0)`;
          if (imgAfter) imgAfter.style.opacity = '1';
          if (divider) {
            divider.style.left = `${(split * 100).toFixed(3)}%`;
            divider.style.opacity = showingBOnly ? '0.2' : '1';
            divider.setAttribute('aria-valuenow', String(Math.round(split * 100)));
          }
          const bTag = stage.querySelector('.cmp-corner.left');
          const aTag = stage.querySelector('.cmp-corner.right');
          if (bTag) bTag.classList.toggle('active', !showingBOnly);
          if (aTag) aTag.classList.toggle('active', showingBOnly);
        } else if (viewMode === 'flip') {
          const showB = flipShowingB;
          if (imgBefore) {
            imgBefore.style.clipPath = 'none';
            imgBefore.style.opacity = showB ? '0' : '1';
          }
          if (imgAfter) imgAfter.style.opacity = showB ? '1' : '0';
          const bTag = stage.querySelector('.cmp-corner.left');
          const aTag = stage.querySelector('.cmp-corner.right');
          if (bTag) bTag.classList.toggle('active', !showB);
          if (aTag) aTag.classList.toggle('active', showB);
        }
      } else if (viewMode === 'side' || viewMode === 'grid') {
        stage.querySelectorAll('.cmp-side-world').forEach(w => {
          w.style.width = `${baseW}px`;
          w.style.height = `${baseH}px`;
          w.style.transform = `translate3d(${tx}px, ${ty}px, 0) scale(${scale})`;
        });
      }

      // Keep Save Split JPG link aligned to the exact visible image split
      const curC = list[idx];
      const dl = modal.querySelector('#cmpDlSplit');
      if (dl && curC) dl.href = splitUrl(curC, currentImgSplit(), showLabels, true, leftIdx, rightIdx);

      // Update zoom & split readouts
      const zOut = modal.querySelector('#cmpZoomVal');
      const nativePct = Math.round(scale * fitScale * 100);
      if (zOut) zOut.textContent = scale <= 1.005 ? `Fit (${nativePct}%)` : `${nativePct}%`;
      const spOut = modal.querySelector('#cmpSplitVal');
      if (spOut) spOut.textContent = `${Math.round(split * 100)}%`;

      // Highlight active zoom preset button
      modal.querySelectorAll('[data-zoom-preset]').forEach(btn => {
        const z = btn.dataset.zoomPreset;
        const on = z === 'fit' ? scale <= 1.005 : (Math.abs(scale * fitScale - Number(z)) < 0.04 && scale > 1.005);
        btn.classList.toggle('on', on);
      });
    }

    async function renderDiffCanvas(c, shA, shB) {
      const seq = ++diffSeq;
      const shotA = shA || c.before, shotB = shB || c.after;
      const key = `${c.id}|${shotA.id}:${shotA.sdr_ver}|${shotB.id}:${shotB.sdr_ver}|${diffGain}`;
      const canvas = modal.querySelector('#cmpDiffCanvas');
      if (!canvas) return;
      const statusEl = modal.querySelector('#cmpDiffStatus');
      if (diffCacheKey === key && diffDataUrl) {
        if (statusEl && diffStatusText) statusEl.textContent = diffStatusText;
        const im = new Image();
        im.onload = () => {
          if (seq !== diffSeq || !canvas.isConnected) return;
          canvas.width = im.width; canvas.height = im.height;
          canvas.getContext('2d').drawImage(im, 0, 0);
        };
        im.src = diffDataUrl;
        return;
      }
      if (statusEl) statusEl.textContent = 'Computing pixel diff…';
      try {
        const loadIm = (url) => new Promise((res, rej) => {
          const im = new Image();
          im.onload = () => res(im);
          im.onerror = rej;
          im.src = url;
        });
        const [imA, imB] = await Promise.all([loadIm(sdrUrl(shotA)), loadIm(sdrUrl(shotB))]);
        if (seq !== diffSeq || !canvas.isConnected) return;
        const maxSide = 2560;
        const k = Math.min(1, maxSide / Math.max(imA.naturalWidth || 1, imA.naturalHeight || 1));
        const w = Math.max(1, Math.round((imA.naturalWidth || 1920) * k));
        const h = Math.max(1, Math.round((imA.naturalHeight || 1080) * k));
        const ca = document.createElement('canvas'); ca.width = w; ca.height = h;
        const cb = document.createElement('canvas'); cb.width = w; cb.height = h;
        ca.getContext('2d').drawImage(imA, 0, 0, w, h);
        cb.getContext('2d').drawImage(imB, 0, 0, w, h);
        const da = ca.getContext('2d').getImageData(0, 0, w, h).data;
        const db = cb.getContext('2d').getImageData(0, 0, w, h).data;
        canvas.width = w; canvas.height = h;
        const ctx = canvas.getContext('2d');
        const out = ctx.createImageData(w, h);
        const od = out.data;
        const g = diffGain;
        let changed = 0;
        const total = w * h;
        for (let i = 0; i < da.length; i += 4) {
          const dr = Math.abs(da[i] - db[i]);
          const dg = Math.abs(da[i + 1] - db[i + 1]);
          const dbv = Math.abs(da[i + 2] - db[i + 2]);
          const m = Math.max(dr, dg, dbv);
          if (m > 2) changed++;
          const v = Math.min(255, m * g);
          // Magma/electric palette: dark navy -> cyan -> amber -> white
          if (v < 4) {
            od[i] = 8; od[i + 1] = 10; od[i + 2] = 16;
          } else if (v < 96) {
            const t = v / 96;
            od[i] = Math.round(12 + t * 22);
            od[i + 1] = Math.round(28 + t * 175);
            od[i + 2] = Math.round(70 + t * 180);
          } else if (v < 192) {
            const t = (v - 96) / 96;
            od[i] = Math.round(34 + t * 221);
            od[i + 1] = Math.round(203 - t * 25);
            od[i + 2] = Math.round(250 - t * 210);
          } else {
            const t = (v - 192) / 63;
            od[i] = 255;
            od[i + 1] = Math.round(178 + t * 77);
            od[i + 2] = Math.round(40 + t * 215);
          }
          od[i + 3] = 255;
        }
        ctx.putImageData(out, 0, 0);
        const pct = ((changed / total) * 100).toFixed(1);
        diffCacheKey = key;
        diffDataUrl = canvas.toDataURL('image/png');
        diffStatusText = `${pct}% of pixels differ · ${diffGain}× boost`;
        if (statusEl) statusEl.textContent = diffStatusText;
      } catch (e) {
        if (statusEl && seq === diffSeq) statusEl.textContent = 'Could not compute diff map';
      }
    }

    const onKeyDown = (e) => {
      if (!isTopModal()) return;
      if (e.target && e.target.closest('input,textarea,select')) return;
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === 'Escape') {
        if (document.fullscreenElement === modal) return;
        e.preventDefault(); close();
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        split = clamp(split - (e.shiftKey ? 0.1 : 0.02), 0, 1);
        applyTransform();
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        split = clamp(split + (e.shiftKey ? 0.1 : 0.02), 0, 1);
        applyTransform();
      } else if (e.key === '5') {
        split = 0.5; applyTransform();
      } else if (e.key === '0') {
        resetView();
      } else if (e.key === '1') {
        setNativeZoom(1);
      } else if (e.key === '2') {
        setNativeZoom(2);
      } else if (e.key === '4') {
        setNativeZoom(4);
      } else if (e.key === '+' || e.key === '=') {
        e.preventDefault(); setZoom(scale * 1.35);
      } else if (e.key === '-' || e.key === '_') {
        e.preventDefault(); setZoom(scale / 1.35);
      } else if (e.key === ' ') {
        e.preventDefault();
        if (!spaceHeld) {
          spaceHeld = true;
          if (viewMode === 'flip') flipShowingB = !flipShowingB;
          applyTransform();
        }
      } else if (e.key.toLowerCase() === 'h') {
        const c = list[idx];
        const shs = c ? getShots(c) : [];
        const sL = shs[leftIdx] || (c && c.before), sR = shs[rightIdx] || (c && c.after);
        if (sL && sR && sL.hdr && sR.hdr && sL.has_hdr_png && sR.has_hdr_png) {
          colorMode = colorMode === 'hdr' ? 'sdr' : 'hdr';
          render();
        }
      } else if (e.key.toLowerCase() === 'l') {
        showLabels = !showLabels;
        modal.querySelector('#cmpStage')?.classList.toggle('hide-labels', !showLabels);
        modal.querySelector('#cmpLabelsBtn')?.classList.toggle('on', showLabels);
      } else if (e.key.toLowerCase() === 'x' && local) {
        modal.querySelector('#cmpSwap')?.click();
      } else if (e.key.toLowerCase() === 'f') {
        e.preventDefault();
        if (document.fullscreenElement === modal) document.exitFullscreen().catch(() => {});
        else modal.requestFullscreen?.().catch(() => {});
      } else if (e.key === '[' && idx > 0) {
        idx--; scale = 1.0; render();
      } else if (e.key === ']' && idx < list.length - 1) {
        idx++; scale = 1.0; render();
      }
    };

    const onKeyUp = (e) => {
      if (e.key === ' ' && spaceHeld) {
        spaceHeld = false;
        applyTransform();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('keyup', onKeyUp);

    const render = () => {
      if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
      if (resizeObs) { resizeObs.disconnect(); resizeObs = null; }
      const c = list[idx];
      if (!c) { close(); return; }
      const allShots = getShots(c);
      const allLabels = getLabels(c, allShots.length);
      const isMulti = allShots.length > 2;
      if (!isMulti && viewMode === 'grid') viewMode = 'slider';
      leftIdx = clamp(leftIdx, 0, allShots.length - 1);
      rightIdx = clamp(rightIdx, 0, allShots.length - 1);
      if (leftIdx === rightIdx) rightIdx = (leftIdx + 1) % allShots.length;
      const b = allShots[leftIdx];
      const a = allShots[rightIdx];
      natW = a.width || b.width || 1920;
      natH = a.height || b.height || 1080;

      const bothHdrCapable = Boolean(b.hdr && a.hdr);
      const bothHdrReady = Boolean(b.hdr && b.has_hdr_png && a.hdr && a.has_hdr_png);
      if (!bothHdrReady) colorMode = 'sdr';
      const showingHdr = bothHdrReady && colorMode === 'hdr';
      const srcFor = (sh) => (showingHdr && sh.hdr && sh.has_hdr_png) ? hdrUrl(sh) : sdrUrl(sh);
      const srcA = srcFor(b);
      const srcB = srcFor(a);
      const bLbl = allLabels[leftIdx] || 'Before';
      const aLbl = allLabels[rightIdx] || 'After';
      const letters = ['A', 'B', 'C', 'D'];

      // Auto-poll if either shot's HDR PNG is still encoding in the background
      const pollCmpHdr = (tries = 0) => {
        if (tries >= 20 || !bothHdrCapable || (b.has_hdr_png && a.has_hdr_png) || !(b.hdr_png_pending || a.hdr_png_pending)) return;
        pollTimer = setTimeout(async () => {
          if (!modal.isConnected || list[idx] !== c) return;
          try {
            const [fb, fa] = await Promise.all([
              api('/api/screenshot?id=' + encodeURIComponent(b.id)),
              api('/api/screenshot?id=' + encodeURIComponent(a.id)),
            ]);
            if (fb && fb.id === b.id) Object.assign(b, fb);
            if (fa && fa.id === a.id) Object.assign(a, fa);
            if (b.has_hdr_png && a.has_hdr_png && modal.isConnected) {
              colorMode = 'hdr';
              render();
              return;
            }
          } catch (e) { }
          pollCmpHdr(tries + 1);
        }, 1200);
      };
      pollCmpHdr(0);

      // Telemetry diff chips
      const statsHtml = [];
      if (b.fps != null || a.fps != null) {
        const df = (b.fps != null && a.fps != null) ? (a.fps - b.fps) : null;
        const dCls = df == null || Math.abs(df) < 1 ? '' : (df > 0 ? 'pos' : 'neg');
        statsHtml.push(`<div class="cmp-stat"><span>FPS</span><b class="tnum">${b.fps != null ? fmt(b.fps) : '—'} → ${a.fps != null ? fmt(a.fps) : '—'}${df != null && Math.abs(df) >= 1 ? ` <em class="${dCls}">(${df > 0 ? '+' : ''}${fmt(df)})</em>` : ''}</b></div>`);
      }
      if (b.hdr_peak_nits != null || a.hdr_peak_nits != null) {
        const dn = (b.hdr_peak_nits != null && a.hdr_peak_nits != null) ? Math.round(a.hdr_peak_nits - b.hdr_peak_nits) : null;
        statsHtml.push(`<div class="cmp-stat"><span>HDR Peak</span><b class="tnum">${b.hdr_peak_nits != null ? fmt(b.hdr_peak_nits) : '—'} → ${a.hdr_peak_nits != null ? fmt(a.hdr_peak_nits) : '—'} nits${dn != null && Math.abs(dn) >= 10 ? ` <em>(${dn > 0 ? '+' : ''}${dn})</em>` : ''}</b></div>`);
      }
      if (b.hdr_avg_nits != null || a.hdr_avg_nits != null) {
        statsHtml.push(`<div class="cmp-stat"><span>HDR Avg</span><b class="tnum">${b.hdr_avg_nits != null ? fmt(b.hdr_avg_nits) : '—'} → ${a.hdr_avg_nits != null ? fmt(a.hdr_avg_nits) : '—'} nits</b></div>`);
      }
      if (b.profile || a.profile) {
        const same = b.profile === a.profile;
        statsHtml.push(`<div class="cmp-stat"><span>Profile</span><b>${esc(same ? (a.profile || b.profile) : `${b.profile || '—'} → ${a.profile || '—'}`)}</b></div>`);
      }
      statsHtml.push(`<div class="cmp-stat"><span>Resolution</span><b class="tnum">${natW}×${natH}</b></div>`);
      statsHtml.push(`<div class="cmp-stat"><span>Timing</span><b class="tnum">${esc(fmtDeltaTime(b.ts, a.ts))}</b></div>`);

      const cornerBInfo = [b.fps != null ? `${fmt(b.fps)} fps` : '', b.hdr && b.hdr_peak_nits != null ? `${fmt(b.hdr_peak_nits)} nits` : ''].filter(Boolean).join(' · ');
      const cornerAInfo = [a.fps != null ? `${fmt(a.fps)} fps` : '', a.hdr && a.hdr_peak_nits != null ? `${fmt(a.hdr_peak_nits)} nits` : ''].filter(Boolean).join(' · ');

      let stageBody = '';
      if (viewMode === 'slider') {
        stageBody = `
          <div class="cmp-world">
            <img id="cmpImgAfter" class="cmp-layer" src="${esc(srcB)}" alt="${esc(aLbl)}" draggable="false">
            <img id="cmpImgBefore" class="cmp-layer" src="${esc(srcA)}" alt="${esc(bLbl)}" draggable="false">
          </div>
          <div class="cmp-divider" id="cmpDivider" role="slider" aria-label="Comparison slider" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(split * 100)}" tabindex="0">
            <div class="cmp-divider-line"></div>
            <div class="cmp-handle" title="Drag left or right to compare (← / → arrows)">
              <svg viewBox="0 0 24 24"><path d="M9 7l-5 5 5 5M15 7l5 5-5 5"/></svg>
            </div>
          </div>
          <div class="cmp-corner left active"><span class="cmp-letter">${letters[leftIdx]}</span><b>${esc(bLbl)}</b>${cornerBInfo ? `<small class="tnum">${esc(cornerBInfo)}</small>` : ''}</div>
          <div class="cmp-corner right"><span class="cmp-letter">${letters[rightIdx]}</span><b>${esc(aLbl)}</b>${cornerAInfo ? `<small class="tnum">${esc(cornerAInfo)}</small>` : ''}</div>`;
      } else if (viewMode === 'side') {
        stageBody = `
          <div class="cmp-side-grid">
            <div class="cmp-side-pane" data-pane="a">
              <div class="cmp-side-world"><img src="${esc(srcA)}" alt="${esc(bLbl)}" draggable="false"></div>
              <div class="cmp-crosshair hide" id="cmpCrossA"></div>
              <div class="cmp-corner left active"><span class="cmp-letter">${letters[leftIdx]}</span><b>${esc(bLbl)}</b>${cornerBInfo ? `<small class="tnum">${esc(cornerBInfo)}</small>` : ''}</div>
            </div>
            <div class="cmp-side-pane" data-pane="b">
              <div class="cmp-side-world"><img src="${esc(srcB)}" alt="${esc(aLbl)}" draggable="false"></div>
              <div class="cmp-crosshair hide" id="cmpCrossB"></div>
              <div class="cmp-corner right active"><span class="cmp-letter">${letters[rightIdx]}</span><b>${esc(aLbl)}</b>${cornerAInfo ? `<small class="tnum">${esc(cornerAInfo)}</small>` : ''}</div>
            </div>
          </div>`;
      } else if (viewMode === 'grid' && isMulti) {
        const gcls = allShots.length === 3 ? 'cols-3' : 'cols-2';
        stageBody = `
          <div class="cmp-multi-grid ${gcls}">
            ${allShots.map((sh, si) => {
              const ci = [sh.fps != null ? `${fmt(sh.fps)} fps` : '', sh.hdr && sh.hdr_peak_nits != null ? `${fmt(sh.hdr_peak_nits)} nits` : ''].filter(Boolean).join(' · ');
              return `<div class="cmp-side-pane" data-pane="${si}">
                <div class="cmp-side-world"><img src="${esc(srcFor(sh))}" alt="${esc(allLabels[si])}" draggable="false"></div>
                <div class="cmp-crosshair hide" data-cross="${si}"></div>
                <div class="cmp-corner left active"><span class="cmp-letter">${letters[si]}</span><b>${esc(allLabels[si])}</b>${ci ? `<small class="tnum">${esc(ci)}</small>` : ''}</div>
              </div>`;
            }).join('')}
          </div>`;
      } else if (viewMode === 'flip') {
        stageBody = `
          <div class="cmp-world">
            <img id="cmpImgAfter" class="cmp-layer" src="${esc(srcB)}" alt="${esc(aLbl)}" draggable="false">
            <img id="cmpImgBefore" class="cmp-layer" src="${esc(srcA)}" alt="${esc(bLbl)}" draggable="false">
          </div>
          <div class="cmp-corner left"><span class="cmp-letter">${letters[leftIdx]}</span><b>${esc(bLbl)}</b>${cornerBInfo ? `<small class="tnum">${esc(cornerBInfo)}</small>` : ''}</div>
          <div class="cmp-corner right"><span class="cmp-letter">${letters[rightIdx]}</span><b>${esc(aLbl)}</b>${cornerAInfo ? `<small class="tnum">${esc(cornerAInfo)}</small>` : ''}</div>`;
      } else if (viewMode === 'diff') {
        stageBody = `
          <div class="cmp-world">
            <canvas id="cmpDiffCanvas" class="cmp-layer"></canvas>
          </div>
          <div class="cmp-diff-bar">
            <span id="cmpDiffStatus" class="small tnum">Computing pixel diff…</span>
            <div class="seg-tabs">
              ${[1, 4, 10].map(g => `<button type="button" class="btn ghost ${diffGain === g ? 'on' : ''}" data-diff-gain="${g}">${g}×</button>`).join('')}
            </div>
          </div>`;
      }

      modal.innerHTML = `
        <div class="cmp-viewer" role="dialog" aria-modal="true" aria-label="Screenshot comparison">
          <header class="cmp-top">
            <div class="cmp-top-left">
              <div class="cmp-title-wrap">
                <b>${esc(c.title || c.game_name || 'Desktop')}</b>
                <span class="muted small">${c.title ? `${esc(c.game_name)} · ` : ''}${fmtWhen(c.ts)}</span>
              </div>
              ${list.length > 1 ? `
                <div class="cmp-pager">
                  <button type="button" class="btn ghost" id="cmpPrev" ${idx <= 0 ? 'disabled' : ''} title="Previous comparison ([)">‹</button>
                  <span class="small muted tnum">${idx + 1} / ${list.length}</span>
                  <button type="button" class="btn ghost" id="cmpNext" ${idx >= list.length - 1 ? 'disabled' : ''} title="Next comparison (])">›</button>
                </div>` : ''}
            </div>

            <div class="cmp-top-mid">
              <div class="seg-tabs" role="group" aria-label="Comparison mode">
                <button type="button" class="btn ghost ${viewMode === 'slider' ? 'on' : ''}" data-vmode="slider" title="Split-screen drag slider">Slider</button>
                <button type="button" class="btn ghost ${viewMode === 'side' ? 'on' : ''}" data-vmode="side" title="Synchronized side-by-side zoom with mirrored crosshair">Side by side</button>
                ${isMulti ? `<button type="button" class="btn ghost ${viewMode === 'grid' ? 'on' : ''}" data-vmode="grid" title="Synchronized ${allShots.length}-way grid with mirrored crosshair">${allShots.length}-way grid</button>` : ''}
                <button type="button" class="btn ghost ${viewMode === 'flip' ? 'on' : ''}" data-vmode="flip" title="Click or press Space to flash between A and B">A / B Flip</button>
                <button type="button" class="btn ghost ${viewMode === 'diff' ? 'on' : ''}" data-vmode="diff" title="Highlight exact pixels that changed">Diff map</button>
              </div>
              ${isMulti && viewMode !== 'grid' ? `
                <div class="cmp-ab-pickers">
                  <select id="cmpPickL" aria-label="Left shot" title="Choose left shot">${allShots.map((_, si) => `<option value="${si}" ${si === leftIdx ? 'selected' : ''}>${letters[si]} · ${esc(allLabels[si])}</option>`).join('')}</select>
                  <span class="muted small">vs</span>
                  <select id="cmpPickR" aria-label="Right shot" title="Choose right shot">${allShots.map((_, si) => `<option value="${si}" ${si === rightIdx ? 'selected' : ''}>${letters[si]} · ${esc(allLabels[si])}</option>`).join('')}</select>
                </div>` : ''}
            </div>

            <div class="cmp-top-right">
              ${bothHdrCapable ? `
                <div class="seg-tabs" role="group" aria-label="HDR or SDR">
                  <button type="button" class="btn ghost ${showingHdr ? 'on' : ''}" id="cmpModeHdr" ${bothHdrReady ? '' : 'disabled'} title="${bothHdrReady ? 'Compare in true HDR on your OLED (shortcut: H)' : 'Preparing HDR view…'}">${bothHdrReady ? 'HDR' : 'HDR…'}</button>
                  <button type="button" class="btn ghost ${!showingHdr ? 'on' : ''}" id="cmpModeSdr" title="Compare SDR copies (shortcut: H)">SDR</button>
                </div>` : '<span class="chip">SDR</span>'}
              ${local ? '<button type="button" class="btn ghost" id="cmpSwap" title="Swap Left and Right (shortcut: X)">Swap A↔B</button>' : ''}
              <button type="button" class="btn ghost ${showLabels ? 'on' : ''}" id="cmpLabelsBtn" title="Show or hide A/B labels (shortcut: L)">Labels</button>
              <button type="button" class="btn ghost" id="cmpFs" title="Toggle fullscreen (shortcut: F)">⛶</button>
              <button type="button" class="btn ghost" id="cmpClose" aria-label="Close">✕</button>
            </div>
          </header>

          <div class="cmp-stage ${showLabels ? '' : 'hide-labels'} mode-${viewMode}" id="cmpStage">
            ${stageBody}
            <div class="cmp-hint-pill" id="cmpHintPill">
              ${viewMode === 'slider'
                ? 'Scroll to zoom · Drag handle to slide · Drag image when zoomed to pan · Hold Space to flash Right'
                : (viewMode === 'side' || viewMode === 'grid'
                  ? `Scroll to zoom all ${viewMode === 'grid' ? allShots.length + ' panes' : 'panes'} together · Drag any pane to pan · Hover for mirrored pixel crosshair`
                  : (viewMode === 'flip'
                    ? `Click image or press Space to flip ${letters[leftIdx]} / ${letters[rightIdx]} · Scroll to zoom · Drag to pan`
                    : 'Bright areas show pixel differences · Scroll to zoom · Drag to pan'))}
            </div>
          </div>

          <div class="cmp-controls">
            <div class="cmp-zoom-bar">
              <div class="seg-tabs" role="group" aria-label="Zoom presets">
                <button type="button" class="btn ghost" data-zoom-preset="fit" title="Fit to screen (0)">Fit</button>
                <button type="button" class="btn ghost" data-zoom-preset="1" title="1:1 native pixels (1)">100%</button>
                <button type="button" class="btn ghost" data-zoom-preset="2" title="200% zoom (2)">200%</button>
                <button type="button" class="btn ghost" data-zoom-preset="4" title="400% zoom (4)">400%</button>
              </div>
              <div class="cmp-zoom-step">
                <button type="button" class="btn ghost" id="cmpZoomOut" title="Zoom out (-)">−</button>
                <span class="tnum small cmp-zoom-val" id="cmpZoomVal">Fit</span>
                <button type="button" class="btn ghost" id="cmpZoomIn" title="Zoom in (+)">+</button>
              </div>
              <button type="button" class="btn ghost ${crispPixels ? 'on' : ''}" id="cmpCrisp" title="Sharp nearest-neighbour pixels for inspecting aliasing / DLSS">Crisp pixels</button>
              ${viewMode === 'slider' ? `
                <div class="cmp-split-quick">
                  <span class="muted small">Split</span>
                  <button type="button" class="btn ghost small" data-split="0">0%</button>
                  <button type="button" class="btn ghost small" data-split="0.5" title="Center (5)">50%</button>
                  <button type="button" class="btn ghost small" data-split="1">100%</button>
                  <span class="tnum small muted" id="cmpSplitVal">${Math.round(split * 100)}%</span>
                </div>` : ''}
            </div>

            <div class="toolbar">
              <button type="button" class="btn primary" id="cmpCopySplit" title="${local ? 'Copy current split view as SDR for Discord (Ctrl+V)' : 'Download split view'}">
                <svg viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
                ${local ? 'Copy split for Discord' : 'Download split'}
              </button>
              <a class="btn" id="cmpDlSplit" href="${esc(splitUrl(c, split, showLabels, true, leftIdx, rightIdx))}" download>Save split JPG</a>
              ${local ? `<button type="button" class="btn ${editOpen ? 'on' : ''}" id="cmpEditToggle">${editOpen ? 'Hide labels' : 'Edit labels'}</button>` : ''}
              <button type="button" class="btn ghost" id="cmpInspectA" title="Open Shot ${letters[leftIdx]} in single-shot viewer (re-tone SDR, open HDR)">Shot ${letters[leftIdx]}</button>
              <button type="button" class="btn ghost" id="cmpInspectB" title="Open Shot ${letters[rightIdx]} in single-shot viewer (re-tone SDR, open HDR)">Shot ${letters[rightIdx]}</button>
              ${local ? '<button type="button" class="btn ghost danger" id="cmpDel">Delete</button>' : ''}
            </div>
          </div>

          ${local && editOpen ? `
            <div class="cmp-edit-bar">
              <label class="small"><span>Title</span><input type="text" id="cmpEdTitle" value="${esc(c.title || '')}" placeholder="${esc(c.game_name || 'e.g. DLSS Preset K vs M')}"></label>
              ${allShots.map((_, si) => `<label class="small"><span>${letters[si]} label${allShots.length > 2 ? ` <button type="button" class="linkbtn small" data-rm-shot="${si}" style="color:var(--critical);margin-left:4px">remove</button>` : ''}</span><input type="text" data-ed-lbl="${si}" value="${esc(allLabels[si])}" placeholder="Shot ${letters[si]}"></label>`).join('')}
              <label class="small cmp-ed-note"><span>Note</span><input type="text" id="cmpEdNote" value="${esc(c.note || '')}" placeholder="What changed? (e.g. RT Overdrive, DLSS 310.x, HDR mod)"></label>
              <div class="toolbar" style="align-self:end">
                ${allShots.length < 4 ? '<button type="button" class="btn" id="cmpAddShot" title="Add a 3rd or 4th screenshot to this comparison">+ Add shot</button>' : ''}
                <button type="button" class="btn primary" id="cmpEdSave">Save</button>
              </div>
            </div>` : ''}

          <div class="cmp-stats-strip">${statsHtml.join('')}</div>
        </div>`;

      // Bind stage interactions
      const stage = modal.querySelector('#cmpStage');
      const recalc = () => { computeFit(stage); clampPan(); applyTransform(); };
      resizeObs = new ResizeObserver(recalc);
      resizeObs.observe(stage);

      // Update natural dimensions once images load (in case meta lacked them)
      stage.querySelectorAll('img').forEach(im => {
        im.addEventListener('load', () => {
          if (im.naturalWidth && im.naturalHeight) {
            natW = im.naturalWidth; natH = im.naturalHeight;
            recalc();
          }
        }, { once: true });
      });
      requestAnimationFrame(recalc);

      if (viewMode === 'diff') renderDiffCanvas(c, b, a);

      // Wheel zoom anchored to pointer
      stage.addEventListener('wheel', (e) => {
        e.preventDefault();
        const r = stage.getBoundingClientRect();
        let mx = e.clientX - r.left;
        let my = e.clientY - r.top;
        if (viewMode === 'side') {
          const half = r.width / 2;
          if (mx > half) mx -= half;
        } else if (viewMode === 'grid') {
          const cols = allShots.length === 3 ? 3 : 2;
          const rows = allShots.length === 4 ? 2 : 1;
          mx = mx % (r.width / cols);
          my = my % (r.height / rows);
        }
        const factor = e.deltaY < 0 ? 1.22 : (1 / 1.22);
        setZoom(scale * factor, mx, my);
      }, { passive: false });

      // Double-click toggles Fit <-> 200% native at cursor
      stage.addEventListener('dblclick', (e) => {
        if (e.target.closest('.cmp-divider, .cmp-diff-bar')) return;
        const r = stage.getBoundingClientRect();
        let mx = e.clientX - r.left;
        let my = e.clientY - r.top;
        if (viewMode === 'side' && mx > r.width / 2) mx -= r.width / 2;
        else if (viewMode === 'grid') {
          const cols = allShots.length === 3 ? 3 : 2;
          const rows = allShots.length === 4 ? 2 : 1;
          mx = mx % (r.width / cols);
          my = my % (r.height / rows);
        }
        if (scale > 1.05) resetView();
        else setNativeZoom(2, mx, my);
      });

      // Pointer drag: slider handle vs pan vs flip click
      let dragMode = null; // 'slider' | 'pan' | 'flip-click'
      let startX = 0, startY = 0, startTx = 0, startTy = 0, moved = false;

      const updateSplitFromClientX = (clientX) => {
        const r = stage.getBoundingClientRect();
        split = clamp((clientX - r.left) / Math.max(1, r.width), 0, 1);
        applyTransform();
      };

      stage.addEventListener('pointerdown', (e) => {
        if (e.button !== 0 && e.button !== 1) return;
        if (e.target.closest('.cmp-diff-bar')) return;
        e.preventDefault();
        startX = e.clientX; startY = e.clientY;
        startTx = tx; startTy = ty; moved = false;

        const onDivider = Boolean(e.target.closest('.cmp-divider'));
        if (viewMode === 'slider' && e.button === 0 && (onDivider || (scale <= 1.01 && !e.shiftKey))) {
          dragMode = 'slider';
          stage.classList.add('dragging-slider');
          updateSplitFromClientX(e.clientX);
        } else if (viewMode === 'flip' && scale <= 1.01 && e.button === 0) {
          dragMode = 'flip-click';
        } else {
          dragMode = 'pan';
          stage.classList.add('dragging-pan');
        }
        stage.setPointerCapture?.(e.pointerId);
      });

      stage.addEventListener('pointermove', (e) => {
        // Side-by-side & multi-way grid mirrored crosshair (works even during pointer-captured panning)
        if (viewMode === 'side' || viewMode === 'grid') {
          const sr = stage.getBoundingClientRect();
          const cols = viewMode === 'side' ? 2 : (allShots.length === 3 ? 3 : 2);
          const rows = viewMode === 'grid' && allShots.length === 4 ? 2 : 1;
          const pw = sr.width / cols, ph = sr.height / rows;
          const rx = e.clientX - sr.left, ry = e.clientY - sr.top;
          if (rx >= 0 && rx <= sr.width && ry >= 0 && ry <= sr.height) {
            const px = rx % pw, py = ry % ph;
            stage.querySelectorAll('.cmp-crosshair').forEach(ch => {
              ch.style.left = `${px}px`; ch.style.top = `${py}px`;
              ch.classList.remove('hide');
            });
          }
        }
        if (!dragMode) return;
        if (Math.hypot(e.clientX - startX, e.clientY - startY) > 3) moved = true;
        if (dragMode === 'slider') {
          updateSplitFromClientX(e.clientX);
        } else if (dragMode === 'pan') {
          tx = startTx + (e.clientX - startX);
          ty = startTy + (e.clientY - startY);
          clampPan();
          applyTransform();
        }
      });

      const endDrag = (e) => {
        if (!dragMode) return;
        if (viewMode === 'flip' && !moved && (dragMode === 'flip-click' || dragMode === 'pan')) {
          flipShowingB = !flipShowingB;
          applyTransform();
        }
        dragMode = null;
        stage.classList.remove('dragging-slider', 'dragging-pan');
        if (e.pointerId != null) stage.releasePointerCapture?.(e.pointerId);
      };
      stage.addEventListener('pointerup', endDrag);
      stage.addEventListener('pointercancel', endDrag);
      stage.addEventListener('pointerleave', () => {
        stage.querySelectorAll('.cmp-crosshair').forEach(ch => ch.classList.add('hide'));
      });

      // Top & bottom buttons
      modal.querySelector('#cmpClose').onclick = close;
      modal.querySelector('#cmpFs').onclick = () => {
        if (document.fullscreenElement === modal) document.exitFullscreen().catch(() => {});
        else modal.requestFullscreen?.().catch(() => {});
      };
      const prevB = modal.querySelector('#cmpPrev'); if (prevB) prevB.onclick = () => { idx--; scale = 1.0; render(); };
      const nextB = modal.querySelector('#cmpNext'); if (nextB) nextB.onclick = () => { idx++; scale = 1.0; render(); };

      modal.querySelectorAll('[data-vmode]').forEach(btn => btn.onclick = () => {
        viewMode = btn.dataset.vmode;
        scale = 1.0;
        render();
      });
      modal.querySelectorAll('[data-diff-gain]').forEach(btn => btn.onclick = () => {
        diffGain = Number(btn.dataset.diffGain);
        render();
      });
      const hdrB = modal.querySelector('#cmpModeHdr'); if (hdrB) hdrB.onclick = () => { colorMode = 'hdr'; render(); };
      const sdrB = modal.querySelector('#cmpModeSdr'); if (sdrB) sdrB.onclick = () => { colorMode = 'sdr'; render(); };
      modal.querySelector('#cmpLabelsBtn').onclick = () => {
        showLabels = !showLabels;
        stage.classList.toggle('hide-labels', !showLabels);
        modal.querySelector('#cmpLabelsBtn').classList.toggle('on', showLabels);
        const dl = modal.querySelector('#cmpDlSplit');
        if (dl) dl.href = splitUrl(c, currentImgSplit(), showLabels, true, leftIdx, rightIdx);
      };

      const swapB = modal.querySelector('#cmpSwap');
      if (swapB) swapB.onclick = async () => {
        if (isMulti) {
          const tmp = leftIdx; leftIdx = rightIdx; rightIdx = tmp;
          diffCacheKey = '';
          render();
          toast(`Swapped ${letters[leftIdx]} ↔ ${letters[rightIdx]}`);
          return;
        }
        try {
          const r = await post('/api/comparisons/update', { id: c.id, swap: true });
          Object.assign(c, r.comparison);
          diffCacheKey = '';
          onChanged();
          render();
          toast('Swapped Left and Right');
        } catch (e) { toast(e.message, 4000); }
      };

      modal.querySelectorAll('[data-zoom-preset]').forEach(btn => btn.onclick = () => {
        const z = btn.dataset.zoomPreset;
        if (z === 'fit') resetView();
        else setNativeZoom(Number(z));
      });
      modal.querySelector('#cmpZoomOut').onclick = () => setZoom(scale / 1.35);
      modal.querySelector('#cmpZoomIn').onclick = () => setZoom(scale * 1.35);
      modal.querySelector('#cmpCrisp').onclick = (e) => {
        crispPixels = !crispPixels;
        e.currentTarget.classList.toggle('on', crispPixels);
        applyTransform();
      };
      modal.querySelectorAll('[data-split]').forEach(btn => btn.onclick = () => {
        split = Number(btn.dataset.split);
        applyTransform();
      });

      modal.querySelector('#cmpCopySplit').onclick = () => copySplit(c, currentImgSplit(), showLabels, local, leftIdx, rightIdx);
      modal.querySelector('#cmpInspectA').onclick = () => openLightbox([b], 0, { local, onChanged: () => { onChanged(); render(); } });
      modal.querySelector('#cmpInspectB').onclick = () => openLightbox([a], 0, { local, onChanged: () => { onChanged(); render(); } });

      const pickL = modal.querySelector('#cmpPickL');
      const pickR = modal.querySelector('#cmpPickR');
      if (pickL) pickL.onchange = () => { leftIdx = +pickL.value; diffCacheKey = ''; render(); };
      if (pickR) pickR.onchange = () => { rightIdx = +pickR.value; diffCacheKey = ''; render(); };

      const editToggle = modal.querySelector('#cmpEditToggle');
      if (editToggle) editToggle.onclick = () => { editOpen = !editOpen; render(); };

      const saveEd = modal.querySelector('#cmpEdSave');
      if (saveEd) saveEd.onclick = async () => {
        try {
          const lbls = [...modal.querySelectorAll('[data-ed-lbl]')].map(inp => inp.value);
          const r = await post('/api/comparisons/update', {
            id: c.id,
            title: modal.querySelector('#cmpEdTitle').value,
            labels: lbls,
            note: modal.querySelector('#cmpEdNote').value,
          });
          Object.assign(c, r.comparison);
          toast('Comparison updated');
          onChanged();
          render();
        } catch (e) { toast(e.message, 4000); }
      };

      const addShotBtn = modal.querySelector('#cmpAddShot');
      if (addShotBtn) addShotBtn.onclick = () => openSingleShotPicker(allShots.map(x => x.id), async (pickedId, pickedLbl) => {
        try {
          const r = await post('/api/comparisons/update', { id: c.id, add_shot_id: pickedId, add_label: pickedLbl });
          Object.assign(c, r.comparison);
          toast(`Added shot (${r.comparison.shots.length}-way comparison)`);
          onChanged();
          render();
        } catch (e) { toast(e.message, 4000); }
      });

      modal.querySelectorAll('[data-rm-shot]').forEach(btn => btn.onclick = async () => {
        try {
          const r = await post('/api/comparisons/update', { id: c.id, remove_index: +btn.dataset.rmShot });
          Object.assign(c, r.comparison);
          leftIdx = 0; rightIdx = 1;
          toast('Shot removed from comparison');
          onChanged();
          render();
        } catch (e) { toast(e.message, 4000); }
      });

      const delB = modal.querySelector('#cmpDel');
      if (delB) delB.onclick = async () => {
        if (!await confirmBox('Delete this comparison?', 'Comparison-only captures will be moved to the Windows Recycle Bin. Any normal gallery screenshots stay safe.', 'Delete', true)) return;
        try {
          await post('/api/comparisons/delete', { id: c.id, delete_shots: true });
          list.splice(idx, 1);
          toast('Comparison deleted');
          onChanged();
          if (!list.length) close();
          else { idx = Math.min(idx, list.length - 1); scale = 1.0; render(); }
        } catch (e) { toast(e.message, 5000); }
      };
    };

    modal.addEventListener('click', (e) => { if (e.target === modal) close(); });
    document.body.append(modal);
    render();
  }

  // ---------------------------------------------------------------- single-shot picker (to add a 3rd/4th shot to a comparison)
  async function openSingleShotPicker(excludeIds, onPicked) {
    let shots = [];
    try {
      const d = await api('/api/screenshots?limit=300&include_compare=1');
      shots = (d.screenshots || []).filter(s => !excludeIds.includes(s.id));
    } catch (e) { toast(e.message || 'Could not load screenshots', 4000); return; }
    if (!shots.length) { toast('No other screenshots available to add.', 4000); return; }
    let q = '', lbl = `Shot ${String.fromCharCode(65 + excludeIds.length)}`;
    const modal = document.createElement('div');
    modal.className = 'modal shot-modal';
    const untrap = typeof trapModalFocus === 'function' ? trapModalFocus(modal) : () => {};
    const close = () => { document.removeEventListener('keydown', onKey); untrap(); modal.remove(); };
    modal._close = close;
    const onKey = (e) => {
      const ms = document.querySelectorAll('.modal:not(.closing)');
      if (ms.length && ms[ms.length - 1] !== modal) return;
      if (e.key === 'Escape') { e.preventDefault(); close(); }
    };
    document.addEventListener('keydown', onKey);
    const render = () => {
      const term = q.trim().toLowerCase();
      const filtered = shots.filter(s => !term || (s.game_name || '').toLowerCase().includes(term) || (s.note || '').toLowerCase().includes(term));
      modal.innerHTML = `
        <div class="shot-lb cmp-picker-box" role="dialog" aria-modal="true" aria-label="Add screenshot to comparison">
          <div class="shot-lb-top">
            <div class="shot-lb-head"><b>Add screenshot to comparison</b><span class="muted small">Up to 4 shots per comparison</span></div>
            <button type="button" class="btn ghost" id="spClose" aria-label="Close">✕</button>
          </div>
          <div class="cmp-picker-inputs" style="grid-template-columns:1fr 1fr">
            <input type="text" id="spLbl" value="${esc(lbl)}" placeholder="Label (e.g. DLSS Preset M)">
            <input type="search" id="spSearch" value="${esc(q)}" placeholder="Filter screenshots…">
          </div>
          <div class="cmp-picker-grid">
            ${filtered.map(s => `
              <button type="button" class="cmp-pick-item" data-sid="${esc(s.id)}">
                <img src="${esc(thumbUrl(s))}" alt="${esc(s.game_name)}" loading="lazy">
                <span class="cmp-pick-cap">${esc(s.game_name)} · ${fmtWhen(s.ts)}</span>
              </button>`).join('')}
          </div>
        </div>`;
      modal.querySelector('#spClose').onclick = close;
      modal.querySelector('#spLbl').oninput = (e) => { lbl = e.target.value; };
      modal.querySelector('#spSearch').oninput = (e) => {
        q = e.target.value; const pos = e.target.selectionStart; render();
        const inp = modal.querySelector('#spSearch'); if (inp) { inp.focus(); inp.setSelectionRange(pos, pos); }
      };
      modal.querySelectorAll('.cmp-pick-item').forEach(btn => btn.onclick = () => {
        const sid = btn.dataset.sid; close(); onPicked(sid, lbl);
      });
    };
    modal.addEventListener('click', (e) => { if (e.target === modal) close(); });
    document.body.append(modal);
    render();
  }

  // ---------------------------------------------------------------- manual pair picker modal (2-way default, optional 3-4 way!)
  async function openPairPicker(onCreated) {
    let shots = [];
    try {
      const d = await api('/api/screenshots?limit=300&include_compare=1');
      shots = d.screenshots || [];
    } catch (e) {
      toast(e.message || 'Could not load screenshots', 4000);
      return;
    }
    if (shots.length < 2) {
      toast('Take at least two screenshots first to pair them.', 4000);
      return;
    }
    let picks = [], q = '', pkTitle = '', pkLbls = ['Before', 'After', 'Shot C', 'Shot D'];
    const letters = ['A', 'B', 'C', 'D'];
    const modal = document.createElement('div');
    modal.className = 'modal shot-modal';
    const untrap = typeof trapModalFocus === 'function' ? trapModalFocus(modal) : () => {};
    const close = () => { document.removeEventListener('keydown', onKey); untrap(); modal.remove(); };
    modal._close = close;
    const onKey = (e) => {
      const ms = document.querySelectorAll('.modal:not(.closing)');
      if (ms.length && ms[ms.length - 1] !== modal) return;
      if (e.key === 'Escape') { e.preventDefault(); close(); }
    };
    document.addEventListener('keydown', onKey);

    const render = () => {
      const term = q.trim().toLowerCase();
      const filtered = shots.filter(s => !term || (s.game_name || '').toLowerCase().includes(term) || (s.note || '').toLowerCase().includes(term));
      const nLbls = Math.max(2, picks.length);
      modal.innerHTML = `
        <div class="shot-lb cmp-picker-box" role="dialog" aria-modal="true" aria-label="Pair screenshots">
          <div class="shot-lb-top">
            <div class="shot-lb-head"><b>Pair screenshots</b><span class="muted small">Pick 2 screenshots (or optionally 3–4 for multi-way)</span></div>
            <button type="button" class="btn ghost" id="pkClose" aria-label="Close">✕</button>
          </div>
          <div class="cmp-picker-inputs" style="grid-template-columns:1.3fr repeat(${nLbls}, .75fr) 1fr">
            <input type="text" id="pkTitle" value="${esc(pkTitle)}" placeholder="Title (optional, e.g. DLSS Preset K vs M)">
            ${Array.from({ length: nLbls }, (_, i) => `<input type="text" data-pk-lbl="${i}" value="${esc(pkLbls[i])}" placeholder="${letters[i]} label">`).join('')}
            <input type="search" id="pkSearch" value="${esc(q)}" placeholder="Filter screenshots…">
          </div>
          <div class="cmp-picker-grid">
            ${filtered.map(s => {
              const pi = picks.indexOf(s.id);
              const cls = pi === 0 ? 'pick-a' : pi === 1 ? 'pick-b' : pi === 2 ? 'pick-c' : pi === 3 ? 'pick-d' : '';
              return `
                <button type="button" class="cmp-pick-item ${cls}" data-sid="${esc(s.id)}">
                  <img src="${esc(thumbUrl(s))}" alt="${esc(s.game_name)}" loading="lazy">
                  ${pi >= 0 ? `<span class="cmp-pick-badge ${['a','b','c','d'][pi]}">${letters[pi]} · ${esc(pkLbls[pi] || letters[pi])}</span>` : ''}
                  <span class="cmp-pick-cap">${esc(s.game_name)} · ${fmtWhen(s.ts)}</span>
                </button>`;
            }).join('')}
          </div>
          <div class="shot-lb-bar">
            <span class="small ink2">${picks.length === 0 ? 'Step 1: pick the Before screenshot (A)' : (picks.length === 1 ? 'Step 2: pick the After screenshot (B)' : `${picks.length} selected — ready to create (or click up to ${4 - picks.length} more for multi-way)`)}</span>
            <div class="toolbar">
              <button type="button" class="btn ghost" id="pkReset" ${!picks.length ? 'disabled' : ''}>Reset selection</button>
              <button type="button" class="btn primary" id="pkCreate" ${picks.length >= 2 ? '' : 'disabled'}>Create ${picks.length > 2 ? `${picks.length}-way ` : ''}comparison</button>
            </div>
          </div>
        </div>`;

      modal.querySelector('#pkClose').onclick = close;
      modal.querySelector('#pkTitle').oninput = (e) => { pkTitle = e.target.value; };
      modal.querySelectorAll('[data-pk-lbl]').forEach(inp => inp.oninput = (e) => { pkLbls[+inp.dataset.pkLbl] = e.target.value; });
      modal.querySelector('#pkSearch').oninput = (e) => {
        q = e.target.value;
        const pos = e.target.selectionStart;
        render();
        const inp = modal.querySelector('#pkSearch');
        if (inp) { inp.focus(); inp.setSelectionRange(pos, pos); }
      };
      modal.querySelector('#pkReset').onclick = () => { picks = []; render(); };
      modal.querySelectorAll('.cmp-pick-item').forEach(btn => btn.onclick = () => {
        const sid = btn.dataset.sid;
        const i = picks.indexOf(sid);
        if (i >= 0) picks.splice(i, 1);
        else if (picks.length < 4) picks.push(sid);
        else picks[3] = sid;
        render();
      });
      modal.querySelector('#pkCreate').onclick = async () => {
        const btn = modal.querySelector('#pkCreate');
        btn.disabled = true;
        try {
          const r = await post('/api/comparisons/create', {
            shot_ids: picks,
            labels: pkLbls.slice(0, picks.length),
            title: pkTitle,
          });
          toast(`${picks.length > 2 ? `${picks.length}-way comparison` : 'Comparison'} created`);
          close();
          if (onCreated) onCreated(r.comparison);
        } catch (e) {
          toast(e.message || 'Could not create comparison', 4000);
          btn.disabled = false;
        }
      };
    };
    modal.addEventListener('click', (e) => { if (e.target === modal) close(); });
    document.body.append(modal);
    render();
  }

  return {
    openLightbox, openCompareViewer, openPairPicker, cardHtml, compareCardHtml,
    copySdr, copySplit, captureNow, captureCompareNow, fmtHotkey, TONE_LABELS, COLOR_LABELS,
  };
})();

PAGES.screenshots = async function (arg) {
  const d = await api('/api/screenshots?limit=500');
  let shots = d.screenshots || [];
  let comparisons = d.comparisons || [];
  let pending = d.compare_pending || null;

  // Support #/screenshots, #/screenshots/comparisons, #/screenshots/compare/<id>, or #/screenshots/<gameKey>
  let activeTab = 'shots';
  let gameFilter = '';
  let autoOpenCmpId = null;
  if (arg === 'comparisons') {
    activeTab = 'comparisons';
  } else if (arg && arg.startsWith('compare/')) {
    activeTab = 'comparisons';
    autoOpenCmpId = arg.slice(8);
  } else if (arg) {
    gameFilter = arg;
  }

  let hdrOnly = false;
  let query = '';
  let cmpGameFilter = '';
  let cmpQuery = '';

  const hk = Screenshots.fmtHotkey(d.hotkey || 'Ctrl+Alt+Shift+S');
  const chk = Screenshots.fmtHotkey(d.compare_hotkey || 'Ctrl+Alt+Shift+C');

  $app.innerHTML = `
    <div class="topline">
      <div>
        <h1>Screenshots</h1>
        <p class="sub" id="shSub"></p>
      </div>
      <div class="toolbar" id="shTopActs"></div>
    </div>

    <div class="sh-tabs-row">
      <div class="sh-tabs" role="tablist" aria-label="Screenshot sections">
        <button type="button" class="sh-tab ${activeTab === 'shots' ? 'active' : ''}" role="tab" aria-selected="${activeTab === 'shots'}" data-tab="shots">
          <svg viewBox="0 0 24 24"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>
          <span>Screenshots</span>
          <span class="sh-tab-count tnum">${fmt(d.total || 0)}</span>
        </button>
        <button type="button" class="sh-tab ${activeTab === 'comparisons' ? 'active' : ''}" role="tab" aria-selected="${activeTab === 'comparisons'}" data-tab="comparisons">
          <svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M12 2v20M8 10l-2 2 2 2M16 10l2 2-2 2"/></svg>
          <span>Comparisons</span>
          <span class="sh-tab-count tnum">${fmt(d.comparisons_total || comparisons.length)}</span>
          ${pending ? '<span class="sh-pending-dot" title="Shot A captured — waiting for Shot B"></span>' : ''}
        </button>
      </div>
      <div class="sh-hk-hint small muted">
        <span><kbd class="kbd">${esc(hk || 'Off')}</kbd> screenshot</span>
        <span>·</span>
        <span><kbd class="kbd">${esc(chk || 'Off')}</kbd> ×2 compare</span>
      </div>
    </div>

    <div id="shPendingHost"></div>
    ${d.hotkey_error ? `<div class="card" style="margin-bottom:14px">${badge('warning', 'Screenshot hotkey unavailable')} <span class="ink2 small">${esc(d.hotkey_error)} — change it in <a href="#/settings">Settings</a>.</span></div>` : ''}
    ${d.compare_hotkey_error ? `<div class="card" style="margin-bottom:14px">${badge('warning', 'Comparison hotkey unavailable')} <span class="ink2 small">${esc(d.compare_hotkey_error)} — change it in <a href="#/settings">Settings</a>.</span></div>` : ''}
    ${!d.hdrfix_ok ? `<div class="card" style="margin-bottom:14px">${badge('warning', 'hdrfix.exe missing')} <span class="ink2 small">Put hdrfix.exe in GameLogger's tools folder for custom HDR-to-SDR tone-mapping.</span></div>` : ''}

    <div id="shPanel"></div>`;

  const renderPendingBanner = () => {
    const host = document.getElementById('shPendingHost');
    if (!host) return;
    if (!pending || !pending.shot) {
      host.innerHTML = '';
      return;
    }
    const sh = pending.shot;
    host.innerHTML = `
      <div class="cmp-pending-banner">
        <img class="cmp-pending-thumb" src="/screenshots/${encodeURIComponent(sh.id)}/thumb.jpg?v=${sh.sdr_ver || 1}" alt="">
        <div class="cmp-pending-body">
          <div class="cmp-pending-title"><span class="sh-pending-dot"></span><b>Comparison Shot A captured</b> <span class="muted small">· ${esc(sh.game_name)} · ${fmtWhen(sh.ts)}</span></div>
          <p class="small ink2" style="margin:2px 0 0">Change your game setting and press <kbd class="kbd">${esc(chk || 'Ctrl + Alt + Shift + C')}</kbd> again to capture Shot B and link them.</p>
        </div>
        <div class="toolbar">
          ${d.local ? '<button type="button" class="btn primary" id="cmpPendCap3" title="Waits 3 seconds so you can switch back to your game">Capture Shot B (3 s)</button>' : '<button type="button" class="btn primary" id="cmpPendCap0">Capture Shot B</button>'}
          <button type="button" class="btn ghost" id="cmpPendCancel">Cancel</button>
        </div>
      </div>`;
    const b3 = host.querySelector('#cmpPendCap3');
    if (b3) b3.onclick = async (e) => {
      const r = await Screenshots.captureCompareNow({ btn: e.currentTarget, delay_s: 3, source: 'dashboard' });
      if (r) go('#/screenshots/comparisons');
    };
    const b0 = host.querySelector('#cmpPendCap0');
    if (b0) b0.onclick = async (e) => {
      const r = await Screenshots.captureCompareNow({ btn: e.currentTarget, delay_s: 0, source: 'phone' });
      if (r) go('#/screenshots/comparisons');
    };
    const bc = host.querySelector('#cmpPendCancel');
    if (bc) bc.onclick = async () => {
      try {
        await post('/api/comparisons/cancel', { delete_shot: true });
        toast('Cancelled pending comparison');
        route(true);
      } catch (e) { toast(e.message, 4000); }
    };
  };

  const renderTab = () => {
    const sub = document.getElementById('shSub');
    const acts = document.getElementById('shTopActs');
    const panel = document.getElementById('shPanel');

    document.querySelectorAll('.sh-tab').forEach(b => {
      const on = b.dataset.tab === activeTab;
      b.classList.toggle('active', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });

    if (activeTab === 'shots') {
      sub.innerHTML = `${d.total ? `${fmt(d.total)} saved (${fmt(d.hdr_count)} HDR) · ` : ''}Press <kbd class="kbd">${esc(hk || 'Scroll Lock')}</kbd> in-game to capture in full HDR — view in HDR here, copy as SDR for Discord.`;
      acts.innerHTML = `
        <button class="btn primary" id="shSnap">Take screenshot</button>
        ${d.local ? '<button class="btn" id="shSnap3" title="Waits 3 seconds so you can switch back to your game">3 s timer</button>' : ''}
        ${d.local ? '<button class="btn ghost" id="shFolder">Open folder</button>' : ''}`;
      panel.innerHTML = `
        <div class="toolbar" style="margin-bottom:16px">
          <select id="shGame" aria-label="Filter by game">
            <option value="">All games (${fmt(d.total)})</option>
            ${(d.games || []).map(g => `<option value="${esc(g.key)}" ${g.key === gameFilter ? 'selected' : ''}>${esc(g.name)} (${g.count})</option>`).join('')}
          </select>
          <label class="checkline small" style="margin:0 6px"><input type="checkbox" id="shHdrOnly" ${hdrOnly ? 'checked' : ''}><span>HDR only</span></label>
          <input type="search" id="shSearch" value="${esc(query)}" placeholder="Search game or note" style="min-width:220px">
        </div>
        <div id="shGrid"></div>`;

      const grid = document.getElementById('shGrid');
      const drawShots = () => {
        const q = query.trim().toLowerCase();
        const filtered = shots.filter(s =>
          (!gameFilter || s.game_key === gameFilter) &&
          (!hdrOnly || s.hdr) &&
          (!q || (s.game_name || '').toLowerCase().includes(q) || (s.note || '').toLowerCase().includes(q))
        );
        if (!filtered.length) {
          grid.innerHTML = `<div class="card empty">${emptyIco('screenshots')}<h2>${shots.length ? 'No matching screenshots' : 'No screenshots yet'}</h2>
            <p>${shots.length ? 'Try clearing the filter above.' : `Press ${esc(hk)} while playing any HDR or SDR game, or click Take screenshot above (and on the Live page from your phone).`}</p></div>`;
          return;
        }
        grid.innerHTML = `<div class="shot-grid">${filtered.map((s, i) => Screenshots.cardHtml(s, i, d.local)).join('')}</div>`;
        grid.querySelectorAll('.shot-card').forEach(card => {
          const i = +card.dataset.shotIdx;
          const open = () => Screenshots.openLightbox(filtered, i, { local: d.local, onChanged: () => route(true) });
          card.querySelector('.shot-thumb').onclick = (e) => {
            if (e.target.closest('.shot-quick-copy')) return;
            open();
          };
          card.querySelector('.shot-thumb').onkeydown = (e) => {
            if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); }
          };
          const cp = card.querySelector('.shot-quick-copy');
          if (cp) cp.onclick = (e) => { e.stopPropagation(); Screenshots.copySdr(filtered[i], d.local); };
        });
      };

      document.getElementById('shGame').onchange = (e) => { gameFilter = e.target.value; drawShots(); };
      document.getElementById('shHdrOnly').onchange = (e) => { hdrOnly = e.target.checked; drawShots(); };
      document.getElementById('shSearch').oninput = (e) => { query = e.target.value; drawShots(); };
      document.getElementById('shSnap').onclick = async (e) => {
        const sh = await Screenshots.captureNow({ btn: e.currentTarget, delay_s: 0, source: d.local ? 'dashboard' : 'phone' });
        if (sh) route(true);
      };
      const snap3 = document.getElementById('shSnap3');
      if (snap3) snap3.onclick = async (e) => {
        const sh = await Screenshots.captureNow({ btn: e.currentTarget, delay_s: 3, source: 'dashboard' });
        if (sh) route(true);
      };
      const foldB = document.getElementById('shFolder');
      if (foldB) foldB.onclick = () => post('/api/screenshots/open-folder', {}).catch(e => toast(e.message, 4000));
      drawShots();
      return;
    }

    // --- Comparisons tab ---
    sub.innerHTML = `Press <kbd class="kbd">${esc(chk || 'Ctrl + Alt + Shift + C')}</kbd> once for <b>Before</b>, change a setting, and press it again for <b>After</b> — hover any card to scrub, or click to zoom and compare.`;
    acts.innerHTML = `
      <button class="btn primary" id="cmpTakeNow">${pending ? 'Capture Shot B' : 'Start comparison'}</button>
      ${d.local ? `<button class="btn" id="cmpTake3" title="Waits 3 seconds so you can switch back to your game">${pending ? 'Shot B (3 s)' : '3 s timer'}</button>` : ''}
      ${d.local ? '<button class="btn ghost" id="cmpPairBtn">Pair existing shots</button>' : ''}`;
    panel.innerHTML = `
      <div class="toolbar" style="margin-bottom:16px">
        <select id="cmpGame" aria-label="Filter comparisons by game">
          <option value="">All games (${fmt(comparisons.length)})</option>
          ${(d.comparison_games || []).map(g => `<option value="${esc(g.key)}" ${g.key === cmpGameFilter ? 'selected' : ''}>${esc(g.name)} (${g.count})</option>`).join('')}
        </select>
        <input type="search" id="cmpSearch" value="${esc(cmpQuery)}" placeholder="Search title, game, labels or note" style="min-width:240px">
      </div>
      <div id="cmpGrid"></div>`;

    const grid = document.getElementById('cmpGrid');
    const drawCmps = () => {
      const q = cmpQuery.trim().toLowerCase();
      const filtered = comparisons.filter(c =>
        (!cmpGameFilter || c.game_key === cmpGameFilter) &&
        (!q || (c.game_name || '').toLowerCase().includes(q)
          || (c.title || '').toLowerCase().includes(q)
          || (c.before_label || '').toLowerCase().includes(q)
          || (c.after_label || '').toLowerCase().includes(q)
          || (c.note || '').toLowerCase().includes(q))
      );
      if (!filtered.length) {
        grid.innerHTML = `
          <div class="card empty">
            ${emptyIco('screenshots')}
            <h2>${comparisons.length ? 'No matching comparisons' : 'No comparisons yet'}</h2>
            <p>${comparisons.length
              ? 'Try clearing your filter above.'
              : `Press <b>${esc(chk || 'Ctrl + Alt + Shift + C')}</b> in-game to grab a <b>Before</b> shot, change a graphics or DLSS setting, then press <b>${esc(chk || 'Ctrl + Alt + Shift + C')}</b> again for <b>After</b>. They'll link here automatically for zoomed slider comparisons.`}</p>
            ${!comparisons.length && d.local && shots.length >= 2 ? '<p style="margin-top:12px"><button type="button" class="btn" id="cmpEmptyPair">Or pair two existing screenshots</button></p>' : ''}
          </div>`;
        const ep = grid.querySelector('#cmpEmptyPair');
        if (ep) ep.onclick = () => Screenshots.openPairPicker((created) => {
          if (created) go('#/screenshots/compare/' + encodeURIComponent(created.id));
          else route(true);
        });
        return;
      }
      grid.innerHTML = `<div class="shot-grid cmp-grid">${filtered.map((c, i) => Screenshots.compareCardHtml(c, i)).join('')}</div>`;
      grid.querySelectorAll('.cmp-card').forEach(card => {
        const i = +card.dataset.cmpIdx;
        const thumb = card.querySelector('.cmp-thumb');
        const imgB = card.querySelector('.cmp-img-before');
        const line = card.querySelector('.cmp-card-line');
        const open = () => Screenshots.openCompareViewer(filtered, i, { local: d.local, onChanged: () => route(true) });

        // Live hover scrub right on the gallery card!
        thumb.addEventListener('pointermove', (e) => {
          if (e.pointerType === 'touch') return;
          const r = thumb.getBoundingClientRect();
          const p = Math.max(0.02, Math.min(0.98, (e.clientX - r.left) / Math.max(1, r.width)));
          imgB.style.transition = 'none';
          line.style.transition = 'none';
          imgB.style.clipPath = `inset(0 ${((1 - p) * 100).toFixed(2)}% 0 0)`;
          line.style.left = `${(p * 100).toFixed(2)}%`;
        });
        thumb.addEventListener('pointerleave', () => {
          imgB.style.transition = 'clip-path .28s cubic-bezier(.2,.8,.2,1)';
          line.style.transition = 'left .28s cubic-bezier(.2,.8,.2,1)';
          imgB.style.clipPath = 'inset(0 50% 0 0)';
          line.style.left = '50%';
        });
        thumb.onclick = open;
        thumb.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } };
      });
    };

    document.getElementById('cmpGame').onchange = (e) => { cmpGameFilter = e.target.value; drawCmps(); };
    document.getElementById('cmpSearch').oninput = (e) => { cmpQuery = e.target.value; drawCmps(); };
    document.getElementById('cmpTakeNow').onclick = async (e) => {
      const r = await Screenshots.captureCompareNow({ btn: e.currentTarget, delay_s: 0, source: d.local ? 'dashboard' : 'phone' });
      if (r) route(true);
    };
    const t3 = document.getElementById('cmpTake3');
    if (t3) t3.onclick = async (e) => {
      const r = await Screenshots.captureCompareNow({ btn: e.currentTarget, delay_s: 3, source: 'dashboard' });
      if (r) route(true);
    };
    const pairB = document.getElementById('cmpPairBtn');
    if (pairB) pairB.onclick = () => Screenshots.openPairPicker((created) => {
      if (created) go('#/screenshots/compare/' + encodeURIComponent(created.id));
      else route(true);
    });
    drawCmps();
  };

  document.querySelectorAll('.sh-tab').forEach(btn => {
    btn.onclick = () => {
      const next = btn.dataset.tab;
      if (next === activeTab) return;
      activeTab = next;
      // Keep URL hash cleanly synced without jarring full page re-entry
      const wantHash = next === 'comparisons' ? '#/screenshots/comparisons' : '#/screenshots';
      if (location.hash !== wantHash) history.replaceState(null, '', wantHash);
      renderTab();
    };
  });

  renderPendingBanner();
  renderTab();

  // If navigated directly to #/screenshots/compare/<id>, open that comparison straight away
  if (autoOpenCmpId) {
    history.replaceState(null, '', '#/screenshots/comparisons');
    const idx = comparisons.findIndex(c => c.id === autoOpenCmpId);
    if (idx >= 0) {
      Screenshots.openCompareViewer(comparisons, idx, {
        local: d.local,
        onChanged: () => route(true),
      });
    }
  }
};
