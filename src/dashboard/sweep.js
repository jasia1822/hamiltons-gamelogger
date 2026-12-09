// GameLogger dashboard - Clock sweep: run 3DMark again and again while stepping one GPU setting, and chart it.

const SW_KIND = {
  core: { name: 'Core curve', hint: 'Shifts your whole Profile curve up by the step each time (or only from a voltage upward).' },
  vram: { name: 'VRAM', hint: 'Steps the memory offset. Above +3000 only applies if your Afterburner allows it.' },
  xbar: { name: 'XBAR', hint: 'Steps the XBAR offset in mVolt+ automatically (mVolt+ restarts between steps, then Afterburner). Your mVolt+ settings are backed up and put back at the end.' },
  sys: { name: 'SYS', hint: 'Steps the SYS clock offset in mVolt+ the same way as XBAR.' },
  manual: { name: 'Manual', hint: 'For settings the sweep can\'t change itself: it pauses each step so you can set the value in mVolt+, then press Continue.' },
};
const SW_METRICS = [
  ['score', 'Score', '', 0, '--accent'],
  ['avg_eff_mhz', 'Core MHz', ' MHz', 0, '--s1'],
  ['tdm_xbar_mhz', 'XBAR MHz', ' MHz', 0, '--pb'],
  ['avg_power_w', 'Power W', ' W', 0, '--s4'],
  ['max_hotspot_c', 'Hotspot °C', ' °C', 1, '--s2'],
];
const CAL_PRESETS = ['Steel Nomad', 'Port Royal', 'Speed Way', 'Time Spy', 'Time Spy Extreme', 'Speed Way Stress Test', 'Port Royal Stress Test', 'Steel Nomad Stress Test'];
const MEDAL = ['#f5c542', '#c0c6cf', '#cd7f32'];
const MEAS = [['tdm_core_mhz', 'Core', 'MHz', 0], ['tdm_xbar_mhz', 'XBAR', 'MHz', 0], ['tdm_mem_mhz', 'VRAM', 'MHz', 0], ['avg_core_v', '', 'V', 3],
  ['avg_power_w', '', 'W', 0], ['max_hotspot_c', 'hotspot', '°C', 1], ['max_pin_a', 'max pin', 'A', 2]];

let swTimer = null, swSel = null, swKind = 'core', swMetric = 'score', swCalName = null, swLastData = null, swLastBusy = null, swShowTok = 0, swLastChartKey = '';
let swMode = (() => { try { const m = localStorage.getItem('glSweepMode'); return ['sweep', 'stab', 'best', 'setup'].includes(m) ? m : 'sweep'; } catch (e) { return 'sweep'; } })();

function swSyncPills(root, instant = false) {
  if (typeof syncPill !== 'function' || !root) return;
  root.querySelectorAll('.seg-tabs').forEach(box => syncPill(box, box.querySelector('.on'), instant));
}

function swEta(sec) {
  if (sec == null || sec <= 0) return '';
  const m = Math.max(1, Math.round(sec / 60));
  if (m < 60) return `~${m} min left`;
  const h = Math.floor(m / 60), r = m % 60;
  return r ? `~${h}h ${r}m left` : `~${h}h left`;
}

function swAlpha(c, a) {
  const s = (Charts.col(c) || '').trim();
  if (!s) return `rgba(128,128,128,${a})`;
  if (s.startsWith('#')) {
    const h = s.length === 4 ? s.slice(1).split('').map(x => x + x).join('') : s.slice(1, 7);
    const n = parseInt(h, 16);
    if (isFinite(n)) return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  }
  const m = /^rgba?\(([^)]+)\)/.exec(s);
  if (m) { const p = m[1].split(/[,\s/]+/).filter(Boolean); if (p.length >= 3) return `rgba(${p[0]},${p[1]},${p[2]},${a})`; }
  return s;
}
function swRrect(ctx, x, y, w, h, r) {
  ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}

function swMountChart(wrap, d, detailEl) {
  if (!wrap) return;
  if (wrap._swCleanup) { wrap._swCleanup(); wrap._swCleanup = null; }
  const steps = d.sweep.steps, S = d.stats;
  const [, mLabel, mUnit, mDec, mColorVar] = SW_METRICS.find(m => m[0] === swMetric) || SW_METRICS[0];
  const isScore = swMetric === 'score';
  const vals = isScore
    ? steps.flatMap(s => s.runs.map(r => r.score).filter(v => v))
    : S.map(s => s[swMetric]).filter(v => v != null);
  if (!vals.length) {
    wrap.className = '';
    wrap.innerHTML = `<p class="muted" style="padding:18px 0">No ${esc(mLabel.toLowerCase())} readings yet.</p>`;
    return;
  }

  const FONT = '11px Bahnschrift, "DIN Alternate", "Segoe UI", system-ui, sans-serif';
  const FONT_SM = '9.5px Bahnschrift, "DIN Alternate", "Segoe UI", system-ui, sans-serif';
  const FONT_BD = '600 11.5px Bahnschrift, "DIN Alternate", "Segoe UI", system-ui, sans-serif';
  const H = 268;
  const base = d.base_i != null ? S[d.base_i] : null, nz = d.noise || 0;
  let mn = Math.min(...vals), mx = Math.max(...vals);
  if (isScore && base && base.mean) {
    mn = Math.min(mn, base.mean - (nz > 0 ? 2 * nz : 0));
    mx = Math.max(mx, base.mean + (nz > 0 ? 2 * nz : 0));
  }
  const pad = Math.max(isScore ? 18 : 4, (mx - mn) * 0.14);
  const T = Charts.ticks(mn - pad, mx + pad, 4);

  wrap.className = 'chart';
  wrap.textContent = '';
  const stage = document.createElement('div');
  stage.style.position = 'relative';
  const cv = document.createElement('canvas');
  const ov = document.createElement('canvas');
  ov.className = 'ov';
  const tip = document.createElement('div');
  tip.className = 'tip';
  stage.append(cv, ov);
  wrap.append(stage, tip);

  const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const chartKey = `${d.sweep.id || swSel}::${swMetric}`;
  let animP = (reduced || swLastChartKey === chartKey) ? 1 : 0;
  swLastChartKey = chartKey;
  let animRaf = null, hoverIdx = null, fromTable = false;
  let W = 0, P = null, X = null, Y = null;

  const seriesColor = () => Charts.col(mColorVar || '--accent');
  const stepColor = (i) => i === d.best_i ? Charts.col('--good') : (isScore && S[i].failed) ? Charts.col('--critical') : seriesColor();
  const stepVal = (i) => isScore ? S[i].mean : S[i][swMetric];
  const setupCanvas = (el, w, h) => {
    const dpr = window.devicePixelRatio || 1;
    el.width = Math.round(w * dpr); el.height = Math.round(h * dpr);
    el.style.width = w + 'px'; el.style.height = h + 'px';
    const ctx = el.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return ctx;
  };

  const renderBase = () => {
    const w = wrap.clientWidth;
    if (!w) return;
    W = w;
    const ctx = setupCanvas(cv, w, H);
    setupCanvas(ov, w, H);
    ctx.font = FONT;
    const lw = Math.max(42, ...T.list.map(v => ctx.measureText(fmt(v, mDec)).width)) + 14;
    P = { l: lw, r: 22, t: 18, b: 34 };
    const n = steps.length;
    X = i => P.l + (w - P.l - P.r) * (i + 0.5) / Math.max(1, n);
    Y = v => P.t + (H - P.t - P.b) * (1 - (v - T.lo) / ((T.hi - T.lo) || 1));

    // Horizontal dashed grid + clean Y ticks
    ctx.strokeStyle = Charts.col('--grid'); ctx.lineWidth = 1;
    ctx.save(); ctx.setLineDash([2, 3]);
    T.list.forEach(v => {
      const y = Math.round(Y(v)) + 0.5;
      ctx.beginPath(); ctx.moveTo(P.l, y); ctx.lineTo(w - P.r, y); ctx.stroke();
    });
    ctx.restore();
    ctx.fillStyle = Charts.col('--ink-3'); ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
    T.list.forEach(v => { ctx.fillText(fmt(v, mDec), P.l - 8, Math.round(Y(v)) + 0.5); });

    // X-axis baseline
    ctx.strokeStyle = Charts.col('--axis'); ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(P.l, H - P.b + 0.5); ctx.lineTo(w - P.r, H - P.b + 0.5); ctx.stroke();

    // Start baseline & noise band (Score tab)
    if (isScore && base && base.mean) {
      const s1 = Charts.col('--s1');
      if (nz > 0) {
        const yTop = Math.max(P.t, Y(base.mean + 2 * nz)), yBot = Math.min(H - P.b, Y(base.mean - 2 * nz));
        ctx.fillStyle = swAlpha(s1, 0.09);
        ctx.fillRect(P.l, yTop, w - P.l - P.r, Math.max(1, yBot - yTop));
      }
      const by = Math.round(Y(base.mean)) + 0.5;
      ctx.save(); ctx.setLineDash([5, 4]); ctx.strokeStyle = swAlpha(s1, 0.72); ctx.lineWidth = 1.15;
      ctx.beginPath(); ctx.moveTo(P.l, by); ctx.lineTo(w - P.r, by); ctx.stroke(); ctx.restore();
      const bandTxt = nz > 0 ? `start ${fmt(base.mean)} · ±noise` : `start ${fmt(base.mean)}`;
      ctx.font = FONT_SM;
      const tw = ctx.measureText(bandTxt).width;
      const bx = P.l + 6;
      let ly = Y(base.mean + (nz > 0 ? 2 * nz : 0)) - 10;
      if (ly < P.t + 8) ly = by + 11;
      ly = Math.max(P.t + 8, Math.min(H - P.b - 9, ly));
      ctx.fillStyle = Charts.col('--panel'); ctx.globalAlpha = 0.9;
      swRrect(ctx, bx, ly - 7, tw + 10, 14, 4); ctx.fill(); ctx.globalAlpha = 1;
      ctx.strokeStyle = swAlpha(s1, 0.45); ctx.lineWidth = 1;
      swRrect(ctx, bx, ly - 7, tw + 10, 14, 4); ctx.stroke();
      ctx.fillStyle = s1; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
      ctx.fillText(bandTxt, bx + 5, ly + 0.5);
      ctx.font = FONT;
    }

    // Animated clip reveal for curve & markers
    const cMain = seriesColor();
    const pts = S.map((s, i) => {
      const v = stepVal(i);
      return v != null ? { i, x: X(i), y: Y(v), v } : null;
    }).filter(Boolean);

    ctx.save();
    ctx.beginPath(); ctx.rect(P.l - 12, 0, (w - P.l - P.r + 24) * animP, H - P.b + 4); ctx.clip();
    if (pts.length >= 2) {
      const baseY = H - P.b;
      const minY = Math.min(...pts.map(p => p.y));
      ctx.beginPath(); ctx.moveTo(pts[0].x, baseY);
      pts.forEach(p => ctx.lineTo(p.x, p.y));
      ctx.lineTo(pts[pts.length - 1].x, baseY); ctx.closePath();
      const g = ctx.createLinearGradient(0, Math.min(minY, baseY - 1), 0, baseY);
      g.addColorStop(0, swAlpha(cMain, 0.24));
      g.addColorStop(1, swAlpha(cMain, 0.01));
      ctx.fillStyle = g; ctx.fill();

      ctx.strokeStyle = cMain; ctx.lineWidth = 2.25; ctx.lineJoin = 'round'; ctx.lineCap = 'round';
      ctx.beginPath();
      pts.forEach((p, idx) => idx ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y));
      ctx.stroke();
    }

    steps.forEach((st, i) => {
      const s = S[i], v = stepVal(i), cx = X(i), col = stepColor(i);
      if (isScore) {
        st.runs.forEach(r => {
          if (!r.score) return;
          ctx.beginPath(); ctx.arc(cx + 10, Y(r.score), 2.6, 0, 7);
          ctx.fillStyle = swAlpha('--ink-3', 0.65); ctx.fill();
        });
      }
      if (v != null) {
        if (isScore && s.min != null && s.max != null && s.max > s.min) {
          const y1 = Y(s.min), y2 = Y(s.max);
          ctx.strokeStyle = swAlpha(col, 0.78); ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.moveTo(cx, y1); ctx.lineTo(cx, y2);
          ctx.moveTo(cx - 3.5, y1); ctx.lineTo(cx + 3.5, y1);
          ctx.moveTo(cx - 3.5, y2); ctx.lineTo(cx + 3.5, y2);
          ctx.stroke();
        }
        const r = i === d.best_i ? 5.2 : 4.4;
        if (i === d.best_i) {
          ctx.beginPath(); ctx.arc(cx, Y(v), 9, 0, 7);
          ctx.fillStyle = swAlpha(col, 0.18); ctx.fill();
        }
        ctx.beginPath(); ctx.arc(cx, Y(v), r, 0, 7);
        ctx.fillStyle = col; ctx.fill();
        ctx.lineWidth = 2; ctx.strokeStyle = Charts.col('--panel'); ctx.stroke();
      } else if (isScore && s.failed) {
        const crit = Charts.col('--critical');
        ctx.font = FONT_SM;
        const fw = ctx.measureText('FAIL').width + 10;
        ctx.fillStyle = swAlpha(crit, 0.16); swRrect(ctx, cx - fw / 2, P.t + 2, fw, 16, 4); ctx.fill();
        ctx.strokeStyle = swAlpha(crit, 0.55); ctx.lineWidth = 1; swRrect(ctx, cx - fw / 2, P.t + 2, fw, 16, 4); ctx.stroke();
        ctx.fillStyle = crit; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.fillText('FAIL', cx, P.t + 10.5);
        ctx.font = FONT;
      }
    });
    ctx.restore();

    // X-axis step labels
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    const maxL = Math.max(2, Math.floor((w - P.l - P.r) / 76));
    const every = Math.max(1, Math.ceil(n / maxL));
    steps.forEach((st, i) => {
      if (i % every !== 0 && i !== d.best_i && i !== n - 1) return;
      ctx.font = i === d.best_i ? FONT_BD : FONT;
      ctx.fillStyle = i === d.best_i ? Charts.col('--good-ink') : Charts.col('--ink-2');
      const tw = ctx.measureText(st.label).width;
      const lx = Math.min(w - P.r - tw / 2, Math.max(P.l + tw / 2, X(i)));
      ctx.fillText(st.label, lx, H - P.b + 10);
    });
    ctx.font = FONT;
    renderOverlay();
  };

  const syncTableHighlight = (idx) => {
    if (!detailEl) return;
    detailEl.querySelectorAll('tr[data-sw-step]').forEach(tr => {
      tr.classList.toggle('sw-step-hi', idx != null && Number(tr.dataset.swStep) === idx);
    });
  };

  const renderTooltip = (idx) => {
    tip.textContent = '';
    if (idx == null || fromTable || !P) { tip.style.display = 'none'; return; }
    const st = steps[idx], s = S[idx], v = stepVal(idx), col = stepColor(idx);
    const hdr = document.createElement('div'); hdr.className = 'h';
    const ttl = document.createElement('span'); ttl.textContent = st.label; hdr.append(ttl);
    if (idx === d.best_i) {
      const tg = document.createElement('span'); tg.className = 'tag good'; tg.textContent = 'Best'; hdr.append(tg);
    } else if (s.failed && v == null) {
      const tg = document.createElement('span'); tg.className = 'tag bad'; tg.textContent = 'Failed'; hdr.append(tg);
    }
    tip.append(hdr);

    const addRow = (dotCol, valTxt, nameTxt, metaTxt, metaCls) => {
      const r = document.createElement('div'); r.className = 'r';
      if (dotCol) { const k = document.createElement('span'); k.className = 'keydot'; k.style.background = dotCol; r.append(k); }
      const b = document.createElement('b'); b.textContent = valTxt; r.append(b);
      if (nameTxt) { const n = document.createElement('span'); n.className = 'n'; n.textContent = nameTxt; r.append(n); }
      if (metaTxt) { const m = document.createElement('span'); m.className = 'm ' + (metaCls || ''); m.textContent = metaTxt; r.append(m); }
      tip.append(r);
    };

    if (v != null) {
      const dv = isScore && s.mean && base && base.mean && idx !== d.base_i ? (s.mean / base.mean - 1) * 100 : null;
      const dvTxt = dv != null ? `${signed(dv, 2)} vs start` : (idx === d.base_i && isScore ? 'baseline' : '');
      const dvCls = dv != null ? (dv > 0 ? 'delta better' : dv < 0 ? 'delta worse' : '') : '';
      addRow(col, `${fmt(v, mDec)}${mUnit}`, mLabel, dvTxt, dvCls);
      if (isScore && st.runs && st.runs.length) {
        const runsTxt = st.runs.map(r => r.failed ? 'fail' : fmt(r.score)).join(' · ');
        const sub = document.createElement('div'); sub.className = 'sub tnum';
        sub.textContent = st.runs.length > 1 ? `Runs: ${runsTxt}` : `1 run · ${runsTxt}`;
        tip.append(sub);
      }
    } else {
      addRow(Charts.col('--critical'), s.failed ? 'Failed' : 'No data', st.aborted || '');
    }

    const extras = [
      ['score', 'Score', '', 0, s.mean, '--accent'],
      ['avg_eff_mhz', 'Core', ' MHz', 0, s.avg_eff_mhz, '--s1'],
      ['tdm_xbar_mhz', 'XBAR', ' MHz', 0, s.tdm_xbar_mhz, '--pb'],
      ['avg_power_w', 'Power', ' W', 0, s.avg_power_w, '--s4'],
      ['max_hotspot_c', 'Hotspot', ' °C', 1, s.max_hotspot_c, '--s2'],
    ].filter(([k, , , , val]) => k !== swMetric && val != null);

    if (extras.length) {
      const sep = document.createElement('div'); sep.className = 'sep'; tip.append(sep);
      extras.slice(0, 4).forEach(([, lbl, unit, dec, val, cVar]) => {
        addRow(Charts.col(cVar), `${fmt(val, dec)}${unit}`, lbl);
      });
    }

    tip.style.display = 'block';
    const px = X(idx), py = v != null ? Y(v) : P.t + 26;
    const hw = wrap.clientWidth, tw = tip.offsetWidth, th = tip.offsetHeight;
    let left = px + 16;
    if (left + tw > hw - 4) left = px - tw - 16;
    if (left < 4) left = 4;
    const top = Math.max(4, Math.min(H - th - 4, py - th * 0.4));
    tip.style.left = left + 'px';
    tip.style.top = top + 'px';
  };

  const renderOverlay = () => {
    if (!P || !W) return;
    const ctx = ov.getContext('2d');
    const dpr = window.devicePixelRatio || 1;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    if (hoverIdx == null) return;

    const i = hoverIdx, st = steps[i], s = S[i], v = stepVal(i), cx = X(i), col = stepColor(i);
    // Vertical crosshair
    ctx.save(); ctx.setLineDash([3, 3]); ctx.strokeStyle = swAlpha('--ink-2', 0.48); ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(Math.round(cx) + 0.5, P.t); ctx.lineTo(Math.round(cx) + 0.5, H - P.b); ctx.stroke();
    ctx.restore();

    if (v != null) {
      const cy = Y(v);
      // Horizontal guide to Y-axis
      ctx.save(); ctx.setLineDash([2, 3]); ctx.strokeStyle = swAlpha('--ink-2', 0.30); ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(P.l, Math.round(cy) + 0.5); ctx.lineTo(cx, Math.round(cy) + 0.5); ctx.stroke();
      ctx.restore();

      // Highlight individual runs for this step on Score tab
      if (isScore && st.runs && st.runs.length > 1) {
        st.runs.forEach(r => {
          if (!r.score) return;
          ctx.beginPath(); ctx.arc(cx + 10, Y(r.score), 3.1, 0, 7);
          ctx.fillStyle = Charts.col('--ink-2'); ctx.fill();
        });
      }

      // Glowing outer halo + crisp active dot
      ctx.beginPath(); ctx.arc(cx, cy, 11, 0, 7); ctx.fillStyle = swAlpha(col, 0.24); ctx.fill();
      ctx.beginPath(); ctx.arc(cx, cy, 5.8, 0, 7); ctx.fillStyle = col; ctx.fill();
      ctx.lineWidth = 2.2; ctx.strokeStyle = Charts.col('--panel'); ctx.stroke();

      // Y-axis live readout pill
      const valTxt = fmt(v, mDec);
      ctx.font = FONT_BD;
      const vw = ctx.measureText(valTxt).width + 12;
      const vx = Math.max(2, P.l - vw - 4), vy = Math.max(P.t, Math.min(H - P.b - 18, cy - 9));
      ctx.fillStyle = Charts.col('--panel'); ctx.globalAlpha = 0.96;
      swRrect(ctx, vx, vy, vw, 18, 4.5); ctx.fill(); ctx.globalAlpha = 1;
      ctx.strokeStyle = col; ctx.lineWidth = 1.4;
      swRrect(ctx, vx, vy, vw, 18, 4.5); ctx.stroke();
      ctx.fillStyle = Charts.col('--ink'); ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText(valTxt, vx + vw / 2, vy + 9.5);
    }

    // X-axis active step badge
    ctx.font = FONT_BD;
    const lw = ctx.measureText(st.label).width + 14;
    const lx = Math.min(W - P.r - lw, Math.max(P.l, cx - lw / 2)), ly = H - P.b + 6;
    ctx.fillStyle = Charts.col('--ink'); ctx.globalAlpha = 0.9;
    swRrect(ctx, lx, ly, lw, 19, 4.5); ctx.fill(); ctx.globalAlpha = 1;
    ctx.fillStyle = Charts.col('--panel'); ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(st.label, lx + lw / 2, ly + 10);
    ctx.font = FONT;
  };

  const setHover = (idx, viaTable = false) => {
    if (hoverIdx === idx && fromTable === viaTable) return;
    hoverIdx = idx; fromTable = viaTable;
    renderOverlay();
    renderTooltip(idx);
    syncTableHighlight(idx);
  };

  cv.style.cursor = 'crosshair';
  cv.addEventListener('pointermove', (e) => {
    if (!X) return;
    const r = cv.getBoundingClientRect(), mx = e.clientX - r.left;
    let best = 0, bd = Infinity;
    for (let i = 0; i < steps.length; i++) {
      const dist = Math.abs(X(i) - mx);
      if (dist < bd) { bd = dist; best = i; }
    }
    setHover(best, false);
  });
  cv.addEventListener('pointerleave', (e) => { if (e.pointerType !== 'touch') setHover(null, false); });
  cv.addEventListener('pointerdown', (e) => {
    if (e.pointerType === 'touch' && X) {
      const r = cv.getBoundingClientRect(), mx = e.clientX - r.left;
      let best = 0, bd = Infinity;
      for (let i = 0; i < steps.length; i++) {
        const dist = Math.abs(X(i) - mx);
        if (dist < bd) { bd = dist; best = i; }
      }
      setHover(best, false);
    }
  });

  // Table row -> chart hover sync
  const tableRows = detailEl ? [...detailEl.querySelectorAll('tr[data-sw-step]')] : [];
  const rowListeners = tableRows.map(tr => {
    const idx = Number(tr.dataset.swStep);
    const onEnter = () => setHover(idx, true);
    const onLeave = () => { if (hoverIdx === idx && fromTable) setHover(null, false); };
    tr.addEventListener('pointerenter', onEnter);
    tr.addEventListener('pointerleave', onLeave);
    return [tr, onEnter, onLeave];
  });

  const draw = () => {
    if (!wrap.isConnected) return;
    if (animP < 1 && !animRaf) {
      const t0 = performance.now(), dur = 380;
      const tick = (now) => {
        if (!wrap.isConnected) { animRaf = null; return; }
        const p = (now - t0) / dur;
        if (p >= 1) { animP = 1; animRaf = null; renderBase(); return; }
        animP = 1 - Math.pow(1 - p, 3);
        renderBase();
        animRaf = requestAnimationFrame(tick);
      };
      animP = 0.02;
      renderBase();
      animRaf = requestAnimationFrame(tick);
      return;
    }
    renderBase();
  };

  const ro = new ResizeObserver(() => requestAnimationFrame(draw));
  ro.observe(wrap);
  draw();

  wrap._swCleanup = () => {
    ro.disconnect();
    if (animRaf) cancelAnimationFrame(animRaf);
    rowListeners.forEach(([tr, onEnter, onLeave]) => {
      tr.removeEventListener('pointerenter', onEnter);
      tr.removeEventListener('pointerleave', onLeave);
    });
  };
}

function swDetailHTML(d) {
  const steps = d.sweep.steps, S = d.stats, base = d.base_i != null ? S[d.base_i] : null, best = d.best_i != null ? S[d.best_i] : null;
  const gain = best && base && base.mean > 0 ? (best.mean / base.mean - 1) * 100 : null;
  const vcol = d.cls === 'good' ? 'var(--good)' : d.cls === 'bad' ? 'var(--critical)' : 'var(--warning)';
  const icon = d.cls === 'good' ? ICON.good : d.cls === 'bad' ? ICON.critical : ICON.info;
  const canApply = d.best_i != null && ['core', 'vram', 'xbar', 'sys'].includes(d.sweep.kind);
  const canExtend = ['core', 'vram', 'xbar', 'sys'].includes(d.sweep.kind) && steps.length > 0;
  const applied = d.sweep.applied;
  const isAppliedBest = applied && applied.step === d.best_i;
  const busy = swLastData && swLastData.running;
  const isLocal = !swLastData || swLastData.local;
  const noiseHtml = d.noise != null && d.noise > 0
    ? `<span class="small muted">±${fmt(d.noise)} pts</span>`
    : `<span class="small muted">${d.sweep.runs_per_step || 1} run/step</span>`;

  return `
    <div class="sw-verdict" style="--vcol:${vcol}">
      <div class="sw-verdict-main">${icon}<div>
        <b>${esc(d.verdict)}</b>
        ${d.sweep.stopped && d.sweep.stopped !== 'Finished all steps.' ? `<div class="small ink2" style="margin-top:2px">${esc(d.sweep.stopped)}</div>` : ''}
      </div></div>
      <div class="toolbar">
        ${applied ? badge('good', `Applied ${applied.label}`) : ''}
        ${canApply && !isAppliedBest ? `<button class="btn primary" id="swApplyBtn" ${(busy || !isLocal) ? 'disabled' : ''}>Apply ${esc(steps[d.best_i].label)}</button>` : ''}
        ${canExtend ? `<button class="btn" id="swExtendBtn" ${(busy || !isLocal) ? 'disabled' : ''}>Continue sweep</button>` : ''}
        <a class="btn ghost" href="/api/sweep/report?id=${encodeURIComponent(d.sweep.id || swSel)}" target="_blank">Full report</a>
      </div>
    </div>
    <div class="kpis sw-kpis" style="margin-bottom:16px">
      <div class="k" style="--kc:var(--ink-3)"><div class="l">Starting score</div><div class="v tnum">${fmt(base && base.mean)}</div></div>
      <div class="k ${gain > 0 ? 'win' : ''}" style="--kc:var(--good)"><div class="l">Best score</div><div class="v tnum">${fmt(best && best.mean)}</div></div>
      <div class="k" style="--kc:var(--accent)"><div class="l">Best setting</div><div class="v">${esc(d.best_i != null ? steps[d.best_i].label : '-')}</div></div>
      <div class="k" style="--kc:${gain > 0 ? 'var(--good)' : 'var(--warning)'}"><div class="l">Gain · noise ${infoTip(TIPS.sweepnoise)}</div><div class="v tnum"><span class="delta ${gain > 0 ? 'better' : ''}">${signed(gain, 2)}</span> ${noiseHtml}</div></div>
    </div>
    <div class="sw-chart-box">
      <div class="sec-h" style="margin-bottom:8px">
        <span class="small ink2">Sweep curve ${infoTip('Shows how each step scored. The green dot marks the best setting, and the shaded band around the start line shows normal run-to-run variation (noise).')}</span>
        <div class="seg-tabs sm" id="swChartTabs">${SW_METRICS.map(([k, lbl]) => `<button class="btn ghost ${swMetric === k ? 'on' : ''}" data-swm="${k}">${esc(lbl)}</button>`).join('')}</div>
      </div>
      <div id="swChartWrap"></div>
    </div>
    <div class="tablewrap" style="margin-top:14px"><table><thead><tr><th>Setting</th><th class="n">Avg score</th><th class="n">vs start</th><th>Runs</th><th class="n">Core MHz${infoTip(TIPS.effclock)}</th><th class="n">XBAR MHz${infoTip(TIPS.xbar)}</th><th class="n">VRAM MHz${infoTip(TIPS.vramoc)}</th><th class="n">Core V${infoTip(TIPS.gpuvolt)}</th><th class="n">GPU W${infoTip(TIPS.gpupower)}</th><th class="n">Hotspot °C${infoTip(TIPS.hotspot)}</th><th class="n">Max pin A${infoTip(TIPS.pinmax)}</th><th>Notes</th></tr></thead><tbody>
      ${steps.map((st, i) => { const s = S[i], dv = s.mean && base && base.mean > 0 ? (s.mean / base.mean - 1) * 100 : null;
        return `<tr data-sw-step="${i}" style="${i === d.best_i ? 'background:color-mix(in srgb,var(--good) 10%,transparent)' : ''}"><td class="nw"><b>${esc(st.label)}</b></td><td class="n">${fmt(s.mean)}</td>
          <td class="n ${dv > 0 ? 'better' : dv < 0 ? 'worse' : ''}">${signed(dv, 2)}</td><td class="small tnum">${st.runs.map(r => r.failed ? '<span style="color:var(--critical)">fail</span>' : fmt(r.score)).join(', ')}</td>
          <td class="n">${fmt(s.avg_eff_mhz)}</td><td class="n">${fmt(s.tdm_xbar_mhz)}</td><td class="n">${fmt(s.tdm_mem_mhz)}</td><td class="n">${fmt(s.avg_core_v, 3)}</td>
          <td class="n">${fmt(s.avg_power_w)}</td><td class="n">${fmt(s.max_hotspot_c, 1)}</td><td class="n">${fmt(s.max_pin_a, 2)}</td>
          <td class="small ink2">${esc(st.aborted ? 'stopped: ' + st.aborted : st.note || '')}</td></tr>`; }).join('')}
    </tbody></table></div>
    <p class="small muted" style="margin-top:10px">Core MHz, Core V and GPU W are HWiNFO averages while the GPU was busy. XBAR and VRAM MHz come from 3DMark's own monitoring.</p>`;
}

function swPlan() {
  const v = id => (document.getElementById(id) || {}).value;
  const runs = +v('swRuns') || 3;
  let labels = [];
  if (swKind === 'core') { const a = +v('swStart'), s = +v('swStep'), c = Math.min(50, Math.max(0, +v('swCount') || 0)); for (let k = 0; k < c; k++) labels.push(signed(a + s * k, 0, ' MHz')); }
  else if (swKind === 'vram') { const a = +v('swStart'), s = +v('swStep'), c = Math.min(50, Math.max(0, +v('swCount') || 0)); for (let k = 0; k < c; k++) labels.push('+' + (a + s * k) + ' MHz'); }
  else if (swKind === 'xbar' || swKind === 'sys') { const a = +v('swStart'), s = +v('swStep'), c = Math.min(50, Math.max(0, +v('swCount') || 0)); for (let k = 0; k < c; k++) labels.push((swKind === 'xbar' ? 'XBAR ' : 'SYS ') + signed(a + s * k, 0, '')); }
  else labels = String(v('swValues') || '').split(',').map(x => x.trim()).filter(Boolean).map(x => `${v('swWhat') || 'XBAR'} ${x}`);
  const mins = Math.round(labels.length * runs * 3.5);
  const el = document.getElementById('swPlan');
  if (el) {
    el.innerHTML = labels.length
      ? `<span class="muted">${labels.length} × ${runs} run${runs > 1 ? 's' : ''} (~${mins} min):</span>` +
        labels.map(l => `<span class="sw-step-pill">${esc(l)}</span>`).join('<span class="muted">→</span>')
      : '<span class="muted">Add some values to see the step plan.</span>';
  }
  return labels;
}

function swForm(info) {
  const num = (id, label, val, hint, min, max, step = 1, tip = '') => `<div class="st-num-cell"><div class="lbl">${label}${tip ? infoTip(tip) : ''}</div>
    <input type="number" id="${id}" value="${val}" min="${min}" max="${max}" step="${step}">
    ${hint ? `<div class="hint">${hint}</div>` : ''}</div>`;
  let f = '';
  if (swKind === 'core') f = num('swStart', 'Start offset (MHz)', 0, '0 = your current curve', -300, 300, 1, TIPS.offset)
    + num('swStep', 'Step (MHz)', 15, '~15 MHz steps', 5, 100, 1, 'How much to raise the GPU core clock each round. NVIDIA GPUs step in ~15 MHz increments.')
    + num('swCount', 'Steps', 6, 'Including start', 2, 20, 1, 'Total number of clock levels to test, including the starting baseline.')
    + num('swFrom', 'From voltage (mV)', 0, '0 = full curve', 0, 1200, 5, TIPS.frommv);
  else if (swKind === 'vram') f = num('swStart', 'Start offset (MHz)', info.vram ?? 3000, 'Currently +' + (info.vram ?? '?'), 0, 4000, 50, TIPS.vramoc)
    + num('swStep', 'Step (MHz)', 250, '', 50, 1000, 50, 'How much to increase video memory speed each round.') + num('swCount', 'Steps', 5, '', 2, 12, 1, 'Total number of memory speeds to test.');
  else if (swKind === 'xbar' || swKind === 'sys') { const cur = (swKind === 'xbar' ? info.xbar : info.sys) || {};
    f = num('swStart', 'Start offset (MHz)', 0, `Now: ${cur.enabled ? signed(cur.offset_mhz, 0, ' MHz') : 'off'}`, -600, 600, 5, swKind === 'xbar' ? TIPS.xbar : TIPS.sysclk)
    + num('swStep', 'Step (MHz)', swKind === 'xbar' ? 75 : 50, '', 5, 300, 5, 'How much to increase the offset each round.') + num('swCount', 'Steps', 5, '', 2, 12, 1, 'Total number of levels to test.'); }
  else f = `<div class="st-num-cell"><div class="lbl">Setting name ${infoTip('Label for the custom setting you\'re testing manually (just for your notes and chart).')}</div><input type="text" id="swWhat" value="XBAR" maxlength="40"></div>
    <div class="st-num-cell"><div class="lbl">Values, comma-separated ${infoTip('The list of values you want to test one by one. Clock Sweep pauses before each value so you can apply it yourself.')}</div><input type="text" id="swValues" value="0, 150, 300"><div class="hint">In order to test</div></div>`;
  return `<div class="st-num-grid">${f}${num('swRuns', 'Runs per step', info.runs_per_step || 3, '3 smooths out noise', 1, 10, 1, 'How many times 3DMark runs at each step. Averaging 3 runs cancels out normal score wobble so you can tell real gains from luck.')}</div>`
    + `<div class="st-opt-row" style="margin-top:8px;border-bottom:0"><div><div class="lbl">Turn off G-SYNC and V-Sync during the sweep ${infoTip(TIPS.gsyncoff)}</div><div class="hint">Switched off at the start and put back afterwards</div></div>
      <label class="switch"><input type="checkbox" id="swSyncOff" checked><span></span></label></div>`;
}

function swVitalsHTML(live, cool, lim) {
  const v = live || {};
  const tile = (label, val, unit, dec, limit) => {
    const cls = (val != null && limit) ? (val >= limit ? 'crit' : val >= limit * 0.9 ? 'warn' : '') : '';
    return `<div class="vtile ${cls}"><div class="l">${label}</div><div class="v">${val != null ? fmt(val, dec) : '–'}${val != null && unit ? `<small>${unit}</small>` : ''}</div></div>`;
  };
  const coolBar = cool
    ? `<div class="small ink2" style="margin-bottom:8px">Cooling down: ${cool.temp != null ? `GPU at <b>${fmt(cool.temp, 0)} °C</b> (target ${cool.target_c} °C)` : 'waiting'} · ${cool.elapsed}s${cool.min_s ? ` (min ${cool.min_s}s)` : ''}</div>`
    : '';
  const hasAny = Object.keys(v).length > 0;
  if (!hasAny && !coolBar) return '';
  return coolBar + (hasAny ? `<div class="sw-vitals">
    ${v.gpu_clock_mhz != null ? tile('Clock', v.gpu_clock_mhz, ' MHz', 0) : ''}
    ${v.gpu_volt != null ? tile('Voltage', v.gpu_volt, ' V', 3) : ''}
    ${tile('GPU core', v.gpu_temp, '°C', 1)}
    ${tile('Hotspot', v.hotspot, '°C', 1, lim.hotspot_c)}
    ${tile('VRAM', v.mem_junction, '°C', 1, lim.mem_junction_c)}
    ${tile('GPU power', v.gpu_power, 'W', 0)}
    ${tile('Max pin', v.pin_max, 'A', 2, lim.pin_a)}
    ${tile('Connector', v.conn_temp, '°C', 1, lim.connector_c)}
  </div>` : '');
}

function swCalDialog(d, initName) {
  const cals = (d && d.calibrations) || {};
  const names = Object.keys(cals);
  const busy = !!(d && d.running);
  const nextPreset = CAL_PRESETS.find(p => !cals[p]) || 'Port Royal';
  const defName = initName === '' ? nextPreset : (initName || swCalName || (d && d.default_cal) || nextPreset);
  modal(`<h2>3DMark benchmarks</h2>
    <p class="small ink2" style="margin:0">Train a click sequence for each 3DMark test you want to run. Training opens 3DMark and records your clicks until you press <b>F9</b>.</p>
    ${names.length ? `<div style="display:grid;gap:6px;margin-top:8px">${names.map(n => {
      const c = cals[n];
      return `<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 10px;border-radius:8px;background:var(--panel-2);border:1px solid var(--line)">
        <div><b>3DMark ${esc(n)}</b>${n === (d && d.default_cal) ? ' <span class="chip">Default</span>' : ''}<div class="small muted">${(c.steps || []).length} click(s) · saved ${esc(c.saved || '')}</div></div>
        <button class="btn ghost danger" data-del-cal="${esc(n)}" ${busy ? 'disabled' : ''}>Delete</button>
      </div>`;
    }).join('')}</div>` : '<p class="small muted">No 3DMark benchmarks trained yet.</p>'}
    <div style="margin-top:10px">
      <div class="small ink2" style="margin-bottom:6px">Pick or type the benchmark to train:</div>
      <div class="chips" style="margin-bottom:8px">${CAL_PRESETS.map(p => `<button class="btn" style="padding:4px 9px;font-size:12px" data-cal-preset="${esc(p)}">${esc(p)}</button>`).join('')}</div>
      <input type="text" id="calName" value="${esc(defName)}" maxlength="40" placeholder="Benchmark name (e.g. Port Royal)" style="width:100%">
    </div>
    <div class="acts"><button class="btn" data-x>Close</button><button class="btn primary" id="calGo" ${busy ? 'disabled' : ''}>Start training</button></div>`, (box, close) => {
    box.querySelector('[data-x]').onclick = close;
    box.querySelectorAll('[data-cal-preset]').forEach(b => b.onclick = () => { box.querySelector('#calName').value = b.dataset.calPreset; });
    box.querySelectorAll('[data-del-cal]').forEach(b => b.onclick = async () => {
      if (!await confirmBox(`Delete “${b.dataset.delCal}”?`, 'You can recalibrate it anytime later.', 'Delete', true)) return;
      try {
        await post('/api/sweep/cal/delete', { name: b.dataset.delCal });
        if (swCalName === b.dataset.delCal) swCalName = null;
        close();
        toast('Calibration deleted');
        PAGES.sweep();
      } catch (e) { toast(e.message, 5000); }
    });
    box.querySelector('#calGo').onclick = async () => {
      const name = (box.querySelector('#calName').value || '').trim() || 'Steel Nomad';
      close();
      if (!await confirmBox(`Calibrate “${name}”?`, '3DMark opens. Click your way to the benchmark as normal (for example ' + name + ', then Run): every click on 3DMark is recorded. Press F9 right after clicking Run, or Esc to cancel.', 'Start')) return;
      try { await post('/api/sweep/start', { kind: 'calibrate', cal_name: name }); swRefresh(); }
      catch (e) { toast(e.message, 6000); }
    };
  });
}

// Pick the Afterburner slot a result is saved into. Never replaces one of the user's profiles unless they tick it.
// opts: {title, intro, value?, valueLabel?, unit?, onSave(slot, overwrite, value)}
function abSavePicker(opts) {
  const info = (swLastData && swLastData.info) || {};
  const saved = info.saved_slots || [];
  const first = [1, 2, 3, 4, 5].find(n => !saved.includes(n)) || 1;
  const sel = [1, 2, 3, 4, 5].map(n => `<option value="${n}" ${n === first ? 'selected' : ''}>Profile ${n}${saved.includes(n) ? ' (holds one of your profiles)' : ' (empty)'}</option>`).join('');
  const val = opts.value != null ? `<label style="display:grid;gap:4px;font-size:13px"><span class="ink2">${esc(opts.valueLabel || 'Value')}</span>
      <input type="number" id="abpVal" value="${opts.value}" step="5" style="width:120px"> <span class="small muted">${esc(opts.unit || '')}</span></label>` : '';
  modal(`<h2>${esc(opts.title)}</h2><p class="small ink2" style="margin:0 0 10px">${esc(opts.intro)}</p>
    <div style="display:grid;gap:10px">${val}
      <label style="display:grid;gap:4px;font-size:13px"><span class="ink2">Save into</span><select id="abpSlot">${sel}</select></label>
      <label id="abpOverRow" class="small" style="display:none;gap:6px;align-items:center"><input type="checkbox" id="abpOver"> Replace that profile (it's in the backup if you change your mind)</label>
    </div>
    <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn primary" id="abpOk">Save and apply</button></div>`, (box, close) => {
    const slotEl = box.querySelector('#abpSlot'), row = box.querySelector('#abpOverRow'), over = box.querySelector('#abpOver');
    const sync = () => { const taken = saved.includes(+slotEl.value); row.style.display = taken ? 'flex' : 'none'; if (!taken) over.checked = false; };
    slotEl.onchange = sync; sync();
    box.querySelector('[data-x]').onclick = close;
    box.querySelector('#abpOk').onclick = async () => {
      const slot = +slotEl.value;
      if (saved.includes(slot) && !over.checked) { toast(`Profile ${slot} holds one of your profiles. Tick Replace, or pick an empty slot.`, 6000); return; }
      const v = box.querySelector('#abpVal');
      try { await opts.onSave(slot, over.checked, v ? parseFloat(v.value) : undefined); close(); }
      catch (e) { toast(e.message, 6000); }
    };
  });
}

function swSettingsDialog(info) {
  const lim = info.limits || {};
  const row = (id, label, val, min, max, step = 1, tip = '') => `<label style="display:flex;justify-content:space-between;align-items:center;gap:12px;font-size:13px">
    <span class="ink2">${label}${tip ? ' ' + infoTip(tip) : ''}</span><input type="number" id="${id}" value="${val}" min="${min}" max="${max}" step="${step}" style="width:96px"></label>`;
  const saved = info.saved_slots || [];
  const lendOpts = [`<option value="0" ${info.lend_slot ? '' : 'selected'}>An empty slot (recommended)</option>`]
    .concat([1, 2, 3, 4, 5].map(n => `<option value="${n}" ${info.lend_slot === n ? 'selected' : ''}>Profile ${n}${saved.includes(n) ? ' (holds one of your profiles)' : ' (empty)'}</option>`)).join('');
  const hasPins = lim.pin_a != null && info.has_pins === true;     // only cards/cables HWiNFO shows per-pin current for
  modal(`<h2>Sweep settings</h2>
    <div style="display:grid;gap:14px">
      <div style="display:grid;gap:8px"><div class="sw-kv-lbl">Afterburner</div>
        <p class="small ink2" style="margin:0">Tests start from what you have applied in Afterburner and put exactly that back afterwards. They run in a profile slot you haven't used, so your own profiles are never changed. Your power limit is never changed.</p>
        <label style="display:flex;justify-content:space-between;align-items:center;gap:12px;font-size:13px"><span class="ink2">Slot to test in ${infoTip(TIPS.scratchslot)}</span><select id="setLend">${lendOpts}</select></label>
        ${row('setRuns', 'Default runs per step', info.runs_per_step ?? 3, 1, 10, 1, 'How many 3DMark runs to average per step by default. 3 runs keeps score noise low.')}
      </div>
      <div style="display:grid;gap:8px"><div class="sw-kv-lbl">Cooldown &amp; auto-stop ${infoTip(TIPS.sweepcool)}</div>
        ${row('setCoolMin', 'Minimum cooldown (s)', info.cooldown ?? 45, 5, 300)}
        ${row('setCoolC', 'Target GPU temp (°C)', info.cooldown_target_c ?? 45, 25, 75)}
        ${row('setCoolMax', 'Maximum cooldown wait (s)', info.cooldown_max_s ?? 180, 30, 600)}
        ${row('setDropPct', 'Count as drop if below best by (%)', info.stop_when_drop_pct ?? 1.0, 0.1, 20, 0.1, TIPS.sweepdrop)}
        ${row('setDrops', 'Stop after drops in a row', info.stop_after_drops ?? 2, 1, 5, 1, TIPS.sweepdrop)}
      </div>
      <div style="display:grid;gap:8px"><div class="sw-kv-lbl">Safety stops ${infoTip('If any temperature or power pin crosses these thresholds during a sweep or stability test, testing stops immediately and restores your normal profile.')}</div>
        ${row('setGpu', 'Max GPU temperature (°C)', lim.gpu_c ?? 88, 60, 95, 1)}
        ${lim.hotspot_c != null ? row('setHot', 'Max GPU hotspot (°C)', lim.hotspot_c, 60, 115, 1, TIPS.hotspot) : ''}
        ${lim.mem_junction_c != null ? row('setMem', 'Max VRAM junction (°C)', lim.mem_junction_c, 60, 115, 1, TIPS.vramtemp) : ''}
        ${hasPins ? row('setPin', 'Max 12V pin current (A)', lim.pin_a ?? 9.5, 5, 15, 0.1, TIPS.pinmax) : ''}
        ${hasPins ? row('setConn', 'Max connector temperature (°C)', lim.connector_c ?? 67, 35, 100, 1, TIPS.wireview) : ''}
      </div>
    </div>
    <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn primary" id="setSave">Save settings</button></div>`, (box, close) => {
    const num = id => { const el = box.querySelector('#' + id); return el ? parseFloat(el.value) : undefined; };
    box.querySelector('[data-x]').onclick = close;
    box.querySelector('#setSave').onclick = async () => {
      try {
        const limits = { gpu_c: num('setGpu'), hotspot_c: num('setHot'), mem_junction_c: num('setMem'),
          pin_a: num('setPin'), connector_c: num('setConn') };
        Object.keys(limits).forEach(k => { if (limits[k] === undefined) delete limits[k]; });
        await post('/api/sweep/settings', {
          lend_slot: +box.querySelector('#setLend').value || 0, runs_per_step: num('setRuns'),
          cooldown_min_s: num('setCoolMin'), cooldown_target_c: num('setCoolC'), cooldown_max_s: num('setCoolMax'),
          stop_when_drop_pct: num('setDropPct'), stop_after_drops: num('setDrops'),
          limits,
        });
        close();
        toast('Sweep settings saved');
        PAGES.sweep();
      } catch (e) { toast(e.message, 6000); }
    };
  });
}

function swExtendDialog(d, info) {
  const sw = d.sweep, steps = sw.steps || [];
  if (!steps.length) return;
  const vals = steps.map(s => Number(s.value)).filter(v => isFinite(v));
  const last = vals.length ? vals[vals.length - 1] : 0;
  const defStep = vals.length >= 2 ? (vals[vals.length - 1] - vals[vals.length - 2]) : (sw.kind === 'core' ? 15 : sw.kind === 'vram' ? 250 : 75);
  const startVal = last + defStep;
  modal(`<h2>Continue sweep</h2>
    <p class="small ink2" style="margin:0">Adds new steps onto <b>${esc(sw.title)}</b> (last step was <b>${esc(steps[steps.length - 1].label)}</b>).</p>
    <div style="display:grid;gap:10px;margin-top:10px">
      <label class="small ink2" style="display:flex;justify-content:space-between;align-items:center">Next start value<input type="number" id="exStart" value="${startVal}" style="width:110px"></label>
      <label class="small ink2" style="display:flex;justify-content:space-between;align-items:center">Step size<input type="number" id="exStep" value="${defStep}" style="width:110px"></label>
      <label class="small ink2" style="display:flex;justify-content:space-between;align-items:center">Extra steps<input type="number" id="exCount" value="3" min="1" max="15" style="width:110px"></label>
      <label class="small ink2" style="display:flex;justify-content:space-between;align-items:center">Runs per step<input type="number" id="exRuns" value="${sw.runs_per_step || info.runs_per_step || 3}" min="1" max="10" style="width:110px"></label>
    </div>
    <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn primary" id="exGo">Continue sweep</button></div>`, (box, close) => {
    box.querySelector('[data-x]').onclick = close;
    box.querySelector('#exGo').onclick = async () => {
      const calName = (sw.benchmark && sw.benchmark !== '3DMark') ? sw.benchmark : (swCalName || sw.benchmark);
      const job = {
        kind: sw.kind,
        start: +box.querySelector('#exStart').value,
        step: +box.querySelector('#exStep').value,
        count: +box.querySelector('#exCount').value,
        from_mv: +((sw.job || {}).from_mv || 0),
        runs_per_step: +box.querySelector('#exRuns').value,
        cal_name: calName,
        extend_id: sw.id,
      };
      close();
      try { await post('/api/sweep/start', job); toast('Continuing sweep'); swRefresh(); }
      catch (e) { toast(e.message, 6000); }
    };
  });
}

async function swRefresh() {
  if (G.page !== 'sweep') { clearInterval(swTimer); swTimer = null; return; }
  let d; try { d = await api('/api/sweep'); } catch (e) { return; }
  swLastData = d;
  const live = document.getElementById('swLive'); if (!live) return;
  const st = d.status || {}, busy = d.running;
  document.querySelectorAll('[data-needs-idle]').forEach(b => b.disabled = busy || !d.local);
  const startBtn = document.getElementById('swGo'); if (startBtn) startBtn.disabled = busy || !d.calibrated || !d.local;

  const cals = d.calibrations || {}, calNames = Object.keys(cals);
  if (!swCalName || !cals[swCalName]) swCalName = d.default_cal || calNames[0] || null;
  const calSel = document.getElementById('swCalPick');
  if (calSel) {
    const curSig = calNames.join('|') + '::' + swCalName;
    if (calSel.dataset.sig !== curSig) {
      calSel.dataset.sig = curSig;
      calSel.innerHTML = calNames.length
        ? calNames.map(n => `<option value="${esc(n)}" ${n === swCalName ? 'selected' : ''}>${esc(n)} (${(cals[n].steps || []).length} clicks)</option>`).join('')
        : '<option value="">Not calibrated yet</option>';
    }
    calSel.disabled = busy || !calNames.length;
  }
  const setupBadge = document.getElementById('swSetupBadge');
  if (setupBadge) {
    let need = calNames.length ? 0 : 1;
    if (typeof stData === 'object' && stData && Array.isArray(stData.games)) need += stData.games.filter(g => !g.ready).length;
    setupBadge.innerHTML = need ? `<span class="st-setup-dot">${need}</span>` : '';
    swSyncPills(document.getElementById('swModes')?.parentElement, true);
  }
  document.getElementById('swRestore').classList.toggle('hide', !d.pending_restore || busy);

  const banner = document.getElementById('swSyncBanner');
  if (banner) {
    if (d.bench_mode && !busy) {
      banner.innerHTML = `<div class="sw-banner"><div class="sw-btxt">${ICON.warning}<div>
        <b>G-SYNC and V-Sync are still turned off</b>
        <span>Normal games may tear or run uncapped until you switch them back on.</span>
      </div></div><button class="btn primary" id="swSyncBannerBtn" ${!d.local ? 'disabled' : ''}>Turn G-SYNC / V-Sync back on</button></div>`;
      banner.querySelector('#swSyncBannerBtn').onclick = () => document.getElementById('swSync').click();
    } else banner.innerHTML = '';
  }

  const sb = document.getElementById('swSync');
  if (sb) { sb.dataset.bench = d.bench_mode ? '1' : ''; sb.classList.toggle('primary', !!d.bench_mode);
    sb.innerHTML = d.bench_mode ? 'G-SYNC: Off · Turn on' : 'G-SYNC: On'; }

  const stabJob = st.kind === 'stability' || st.kind === 'teach' || st.kind === 'dryrun' || st.kind === 'stab_apply';
  if (stabJob && (busy || (st.state && st.updated && Date.now() / 1000 - st.updated < 1800 && st.state !== 'idle'))) {
    stRenderLive(live, st, d, busy);
  } else if (busy || (st.state && st.updated && Date.now() / 1000 - st.updated < 600 && st.state !== 'idle')) {
    if (typeof stStopClock === 'function') stStopClock();
    const rawPct = st.steps ? Math.round(((Math.max(1, st.step || 1) - 1) * (st.runs || 1) + Math.max(0, (st.run || 1) - 1)) / (st.steps * (st.runs || 1)) * 100) : 0;
    const pct = Math.max(0, Math.min(100, rawPct));
    const scores = (st.partial || []).map(p => `<span class="chip">${esc(p.label)}: ${p.scores.map(s => s == null ? 'fail' : fmt(s)).join(', ')}</span>`).join('');
    const phaseCls = st.phase === 'cooling' ? 'cool' : st.state === 'waiting' ? 'wait' : '';
    const phaseTxt = st.state === 'waiting' ? 'Waiting' : (st.phase || (busy ? 'Running' : st.state));
    const eta = busy ? swEta(st.eta_s) : '';
    live.innerHTML = `<div class="card sw-live ${busy ? 'glow' : ''}">
      <div class="sw-live-head">
        <div class="sw-live-title">${busy ? '<span class="dot rec"></span>' : ''}<h2>${busy ? (st.state === 'waiting' ? 'Waiting for you' : 'Sweep running') : st.state === 'failed' ? 'Sweep failed' : 'Last job'}</h2>
          <span class="sw-phase ${phaseCls}">${esc(phaseTxt)}</span></div>
        <div class="chips">${st.title ? `<span class="muted small">${esc(st.title)}</span>` : ''}${eta ? `<span class="chip">${esc(eta)}</span>` : ''}</div>
      </div>
      ${st.prompt ? `<div class="card" style="border-left:3px solid var(--warning);margin-bottom:12px"><b>${esc(st.prompt)}</b>
        ${st.state === 'waiting' ? '<div class="toolbar" style="margin-top:10px"><button class="btn primary" id="swCont">Continue</button></div>' : ''}</div>` : ''}
      ${busy && st.steps ? `<div class="small ink2" style="margin-bottom:6px">Step ${st.step || 0} of ${st.steps}${st.step ? ` (<b>${esc((st.labels || [])[st.step - 1] || '')}</b>)` : ''} · run ${st.run || 0} of ${st.runs}</div>
        <div class="meter" style="margin-bottom:10px"><i style="width:${pct}%;background:var(--accent)"></i></div>` : ''}
      ${busy ? swVitalsHTML(st.live, st.cool, (d.info || {}).limits || {}) : ''}
      ${!busy && st.verdict ? `<p style="margin:0 0 10px"><b>${esc(st.verdict)}</b></p>` : ''}
      ${scores ? `<div class="chips" style="margin-bottom:10px">${scores}</div>` : ''}
      <pre class="sw-log" id="swLog">${esc((st.log || []).slice(-40).join('\n'))}</pre>
      ${busy ? `<div class="toolbar" style="margin-top:12px"><button class="btn danger" id="swStop">Stop and restore</button><span class="small muted">Stops the current run and puts back exactly what you had applied in Afterburner.</span></div>` : ''}
    </div>`;
    const lg = document.getElementById('swLog'); if (lg) lg.scrollTop = lg.scrollHeight;
    const c = document.getElementById('swCont'); if (c) c.onclick = async () => { c.disabled = true; await post('/api/sweep/continue'); swRefresh(); };
    const s = document.getElementById('swStop'); if (s) s.onclick = async () => { if (await confirmBox('Stop the sweep?', 'The current run is closed and Afterburner goes back to exactly what you had applied.', 'Stop', true)) { await post('/api/sweep/stop'); toast('Stopping…'); } };
  } else {
    if (typeof stStopClock === 'function') stStopClock();
    live.innerHTML = '';
  }

  if (busy) {
    const ph = st.phase || 'running';
    document.title = `● ${st.kind === 'stability' ? 'Stability' : 'Sweep'} (${ph}) - GameLogger`;
  } else {
    const tMap = { stab: 'Stability test', sweep: 'Clock sweep', best: 'Best scores', setup: 'Setup & limits' };
    document.title = (tMap[swMode] || 'Clock sweep') + ' - GameLogger';
  }

  if (swMode === 'stab' || swMode === 'setup') { swLastBusy = !!busy; stTick(d); return; }
  if (swMode === 'best') { swLastBusy = !!busy; return; }
  const hist = document.getElementById('swHist'); if (!hist) return;
  const finishedJob = swLastBusy === true && !busy;
  swLastBusy = !!busy;
  if (busy && st.id && d.history.some(x => x.id === st.id) && swSel !== st.id) { swSel = st.id; hist.dataset.sig = ''; }
  const sig = JSON.stringify(d.history.map(x => [x.id, x.verdict, x.applied && x.applied.label, x.steps])) + '::' + swSel + '::' + (busy ? 1 : 0);
  if (hist.dataset.sig !== sig) {
    if (hist.dataset.sig) swBest();
    hist.dataset.sig = sig;
    hist.innerHTML = d.history.length ? `<div class="tablewrap"><table><thead><tr><th>Sweep</th><th>Benchmark</th><th>When</th><th class="n">Steps</th><th class="n">Gain</th><th>Verdict</th><th></th></tr></thead><tbody>
      ${d.history.map(x => `<tr class="sw-hist-row ${x.id === swSel ? 'sel' : ''}" data-sw="${esc(x.id)}" style="cursor:pointer">
        <td class="nw"><b>${esc(x.title)}</b>${x.applied ? ` <span class="chip" style="color:var(--good-ink);border-color:color-mix(in srgb,var(--good) 40%,var(--line))">Applied</span>` : ''}</td>
        <td class="nw small muted">${esc(x.benchmark || '3DMark')}</td>
        <td class="nw small">${esc(x.started)}</td>
        <td class="n small tnum">${x.steps || '-'}</td>
        <td class="n ${x.gain > 0 && x.cls === 'good' ? 'better' : ''}">${signed(x.gain, 2)}</td>
        <td class="small ink2 st-verdict-cell">${esc(x.verdict)}</td>
        <td class="n"><button class="btn ghost danger" style="padding:2px 8px;font-size:12px" data-del-sw="${esc(x.id)}" data-sw-title="${esc(x.title)}" ${busy && st.id === x.id ? 'disabled' : ''}>Delete</button></td>
      </tr>`).join('')}</tbody></table></div>`
      : '<p class="muted">No sweeps yet. Calibrate 3DMark, then start one above.</p>';
    hist.querySelectorAll('[data-sw]').forEach(r => r.onclick = (ev) => {
      if (ev.target.closest('[data-del-sw]')) return;
      swSel = r.dataset.sw; swShow(); swRefresh();
    });
    hist.querySelectorAll('[data-del-sw]').forEach(b => b.onclick = async (ev) => {
      ev.stopPropagation();
      const id = b.dataset.delSw;
      if (!await confirmBox(`Delete “${b.dataset.swTitle}”?`, 'Removes this sweep folder and its report permanently (your 3DMark result files in Documents are kept).', 'Delete', true)) return;
      try {
        await post('/api/sweep/delete', { id });
        if (swSel === id) { swSel = null; document.getElementById('swDetail').innerHTML = '<p class="muted">Pick a sweep below.</p>'; }
        toast('Sweep deleted');
        swRefresh();
        swBest();
      } catch (e) { toast(e.message, 5000); }
    });
    if (!swSel && d.history.length) { swSel = d.history[0].id; swShow(); }
    else if (busy || finishedJob || (d.history[0] && d.history[0].id === st.id)) swShow();
  } else if (busy && swSel === st.id) swShow();
}

async function swShow() {
  const el = document.getElementById('swDetail'); if (!el || !swSel) return;
  const tok = ++swShowTok, wantId = swSel;
  try {
    const d = await api('/api/sweep/detail?id=' + encodeURIComponent(wantId));
    if (tok !== swShowTok || G.page !== 'sweep' || swSel !== wantId) return;
    el.innerHTML = swDetailHTML(d);
    swSyncPills(el, true);
    const mountChart = () => swMountChart(document.getElementById('swChartWrap'), d, el);
    mountChart();
    el.querySelectorAll('[data-swm]').forEach(b => b.onclick = () => {
      swMetric = b.dataset.swm;
      el.querySelectorAll('[data-swm]').forEach(x => x.classList.toggle('on', x === b));
      swSyncPills(el);
      mountChart();
    });
    const appBtn = document.getElementById('swApplyBtn');
    if (appBtn) appBtn.onclick = async () => {
      const winner = d.sweep.steps[d.best_i];
      if (d.sweep.kind === 'xbar' || d.sweep.kind === 'sys') {
        if (!await confirmBox(`Apply ${winner.label}?`, `Saves ${winner.label} into mVolt+'s startup profile (taking a backup first) and restarts it.`, 'Apply')) return;
        try { await post('/api/sweep/start', { kind: 'apply', sweep_id: d.sweep.id, step_index: d.best_i }); toast(`Applying ${winner.label}…`); swRefresh(); }
        catch (e) { toast(e.message, 6000); }
        return;
      }
      abSavePicker({ title: `Save ${winner.label}`, intro: `Saves ${winner.label} into an Afterburner profile slot you choose and applies it. Your Afterburner profiles are backed up first.`,
        onSave: async (slot, overwrite) => {
          await post('/api/sweep/start', { kind: 'apply', sweep_id: d.sweep.id, step_index: d.best_i, target_slot: slot, overwrite });
          toast(`Saving ${winner.label} to Profile ${slot}…`); swRefresh();
        } });
    };
    const extBtn = document.getElementById('swExtendBtn');
    if (extBtn) extBtn.onclick = () => swExtendDialog(d, (swLastData && swLastData.info) || {});
  } catch (e) {
    if (tok !== swShowTok || G.page !== 'sweep') return;
    el.innerHTML = `<p class="muted">${esc(e.message)}</p>`;
  }
}

let swBoard = null;
function swBestHTML(boards) {
  if (!boards.length) return '<p class="muted">No benchmark results yet. Finish a sweep or run 3DMark and your top scores show up here.</p>';
  if (!swBoard || !boards.some(b => b.key === swBoard)) swBoard = boards[0].key;
  const b = boards.find(x => x.key === swBoard);
  const tabs = boards.length > 1
    ? `<div class="seg-tabs" id="swBoardTabs" style="margin-bottom:14px">${boards.map(x => `<button class="btn ghost ${x.key === swBoard ? 'on' : ''}" data-board="${esc(x.key)}">${esc(x.name)} <span class="small muted">${x.runs}</span></button>`).join('')}</div>`
    : '';
  const top = b.top[0] ? b.top[0].score : null;
  const isLocal = !swLastData || swLastData.local;
  return tabs + `<div class="sw-podium">${b.top.map((e, i) => `
    <div class="card sw-medal" style="--mcol:${MEDAL[i]}">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
        <span class="sw-rank">#${i + 1}</span><span class="small muted">${esc(e.when || '')}</span></div>
      <div>
        <div class="sw-score">${fmt(e.score)}<small>${esc(b.unit)}</small></div>
        <div class="small ${i ? 'worse' : 'better'}" style="margin-top:4px">${i ? `${signed((e.score / top - 1) * 100, 2)} vs #1` : 'Personal best'}</div>
      </div>
      <div class="small ink2">${esc(e.source)}${e.sweep_id ? ` · <a href="#" data-open-sweep="${esc(e.sweep_id)}">see sweep</a>` : ''}</div>
      <div><div class="sw-kv-lbl" style="margin-bottom:5px">Settings</div><div class="chips">${Object.entries(e.config || {}).map(([k, v]) => `<span class="chip"><b>${esc(k)}</b>&nbsp;${esc(v)}</span>`).join('')}</div></div>
      <div class="small muted">Measured: ${MEAS.filter(([k]) => e.measured && e.measured[k] != null).map(([k, l, u, d]) => `${l ? l + ' ' : ''}${fmt(e.measured[k], d)} ${u}`).join(' · ') || '-'}</div>
      <div class="sw-note">
        <span class="sw-note-txt" title="${esc(e.note || '')}">${e.note ? esc(e.note) : '<span class="muted">No note</span>'}</span>
        ${isLocal && e.file ? `<button class="btn ghost" style="padding:2px 8px;font-size:12px" data-note-file="${esc(e.file)}" data-note-val="${esc(e.note || '')}">${e.note ? 'Edit note' : 'Add note'}</button>` : ''}
      </div>
    </div>`).join('')}</div>`;
}

async function swBest() {
  const el = document.getElementById('swBest'); if (!el) return;
  try { const d = await api('/api/sweep/best'); el.innerHTML = swBestHTML(d.boards); swSyncPills(el, true); }
  catch (e) { el.innerHTML = `<p class="muted">${esc(e.message)}</p>`; return; }
  el.querySelectorAll('[data-board]').forEach(x => x.onclick = () => { swBoard = x.dataset.board; swBest(); });
  el.querySelectorAll('[data-open-sweep]').forEach(x => x.onclick = (ev) => {
    ev.preventDefault();
    swSel = x.dataset.openSweep;
    swMode = 'sweep';
    try { localStorage.setItem('glSweepMode', swMode); history.replaceState(null, '', '#/sweep'); } catch (e) { /* ignore */ }
    PAGES.sweep('sweep');
  });
  el.querySelectorAll('[data-note-file]').forEach(b => b.onclick = () => {
    const file = b.dataset.noteFile, cur = b.dataset.noteVal || '';
    modal(`<h2>Run note</h2>
      <p class="small ink2" style="margin:0">Note what you ran on (useful for manual 3DMark runs).</p>
      <input type="text" id="swNoteIn" value="${esc(cur)}" maxlength="160" placeholder="e.g. XBAR +350, 1.00 V curve, fans 100%" style="width:100%;margin-top:10px">
      <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn primary" id="swNoteOk">Save</button></div>`, (box, close) => {
      box.querySelector('[data-x]').onclick = close;
      box.querySelector('#swNoteOk').onclick = async () => {
        try { await post('/api/sweep/note', { file, note: box.querySelector('#swNoteIn').value }); close(); toast('Note saved'); swBest(); }
        catch (e) { toast(e.message, 5000); }
      };
    });
  });
}

PAGES.sweep = async function (arg) {
  clearInterval(swTimer); swTimer = null;
  if (FEAT_READY) await FEAT_READY;
  if (featState('find_limit') === 'hidden') {           // no NVIDIA card (AMD edition): nothing here can run
    $app.innerHTML = `<div class="card empty"><h2>Clock sweep needs an NVIDIA card</h2><p>Clock sweep and the stability tests change clocks through MSI Afterburner's NVIDIA curve, so they aren't available with this graphics card. Everything else in GameLogger works as normal. AMD cards are tuned in AMD Software: Adrenalin Edition, and the Overclock lab compares the profiles you play on.</p></div>`;
    return;
  }
  if (['xbar', 'sys'].includes(swKind) && !featShown('xbar_sys')) swKind = 'core';
  if (typeof stStopClock === 'function') stStopClock();
  const argMap = { stability: 'stab', sweep: 'sweep', best: 'best', setup: 'setup' };
  if (argMap[arg]) { swMode = argMap[arg]; try { localStorage.setItem('glSweepMode', swMode); } catch (e) { /* private mode */ } }
  const d = await api('/api/sweep');
  if (G.page !== 'sweep') return;
  swLastData = d;
  const info = d.info || {}, lim = info.limits || {};
  if (!d.installed) { $app.innerHTML = `<div class="card empty"><h2>Clock sweep isn't installed</h2><p>Its files are missing from GameLogger's ClockSweep folder. Run Hamiltons GameLogger Setup again to repair it.</p></div>`; return; }
  const curvePts = info.curve ? Object.entries(info.curve).filter(([, m]) => m).map(([v, m]) => `<span>${(v / 1000).toFixed(2)} V · ${fmt(m)} MHz</span>`).join('') : '<span class="muted">No curve saved</span>';
  const titles = {
    sweep: ['Clock sweep', 'Step one GPU setting in 3DMark to see where performance stops improving.'],
    stab: ['Stability test', 'Stress-test your overclock with real games and benchmarks, stopping on any crash.'],
    best: ['Best scores', 'Your top 3DMark scores and the settings they ran on.'],
    setup: ['Setup & limits', 'Teach games, calibrate 3DMark, edit safety stops, and set up phone alerts.'],
  };
  const [pgTitle, pgSub] = titles[swMode] || titles.sweep;
  const head = `
    <div class="topline"><div><h1>${pgTitle}</h1><p class="sub">${pgSub}</p>
        <div class="seg-tabs" id="swModes" style="margin-top:10px">
          <button class="btn ghost ${swMode === 'sweep' ? 'on' : ''}" data-mode="sweep">Clock sweep</button>
          <button class="btn ghost ${swMode === 'stab' ? 'on' : ''}" data-mode="stab">Stability test</button>
          <button class="btn ghost ${swMode === 'best' ? 'on' : ''}" data-mode="best">Best scores</button>
          <button class="btn ghost ${swMode === 'setup' ? 'on' : ''}" data-mode="setup">Setup<span id="swSetupBadge"></span></button>
        </div></div>
      <div class="toolbar"><button class="btn" id="swSync" data-needs-idle title="NVIDIA Control Panel: V-Sync, G-SYNC (full screen and windowed) and the driver frame limiter">G-SYNC: On</button>${infoTip(TIPS.gsyncoff)}<button class="btn hide" id="swRestore">Restore Afterburner</button><button class="btn ghost" id="swRestoreAll" data-needs-idle title="Puts back the Afterburner profile files from the newest backup GameLogger took">Put my Afterburner profiles back</button></div></div>
    <div id="swSyncBanner"></div>
    <div id="swLive"></div>`;
  const bindCommon = () => {
    swSyncPills($app, true);
    document.querySelectorAll('#swModes [data-mode]').forEach(b => b.onclick = () => {
      if (b.dataset.mode === swMode) return;
      swMode = b.dataset.mode; try { localStorage.setItem('glSweepMode', swMode); } catch (e) { /* private mode */ }
      const hashMap = { sweep: '#/sweep', stab: '#/sweep/stability', best: '#/sweep/best', setup: '#/sweep/setup' };
      try { history.replaceState(null, '', hashMap[swMode] || '#/sweep'); } catch (e) { /* ignore */ }
      PAGES.sweep();
    });
    const cb = document.getElementById('swCalBtn'); if (cb) cb.onclick = () => swCalDialog(swLastData || d);
    document.getElementById('swSync').onclick = async (e) => {
      const b = e.currentTarget, toBench = !b.dataset.bench; b.disabled = true;
      try { const r = await post('/api/sweep/sync', { bench: toBench }); toast(r.msg || 'Done', 5000); }
      catch (err) { toast(err.message, 7000); }
      finally { b.disabled = false; swRefresh(); }
    };
    document.getElementById('swRestore').onclick = async () => { try { await post('/api/sweep/start', { kind: 'restore' }); toast('Restoring Afterburner…'); swRefresh(); } catch (e) { toast(e.message, 6000); } };
    document.getElementById('swRestoreAll').onclick = async () => {
      if (!await confirmBox('Put your Afterburner profiles back?', 'GameLogger backs up all of Afterburner\'s profile files before it changes anything. This closes Afterburner, puts back the newest backup, and starts it again. Your current files are backed up first too.', 'Put them back')) return;
      try { await post('/api/sweep/start', { kind: 'restore_backup' }); toast('Putting your Afterburner profiles back…'); swRefresh(); } catch (e) { toast(e.message, 6000); }
    };
  };
  if (swMode === 'stab') {
    $app.innerHTML = head + stLayoutHTML();
    bindCommon();
    stLastBusy = !!d.running;
    await swRefresh();
    if (G.page !== 'sweep') return;
    stLoad();
    clearInterval(swTimer); swTimer = setInterval(swRefresh, 2500);
    return;
  }
  if (swMode === 'best') {
    $app.innerHTML = head + `<div class="card"><div class="sec-h"><h2>Best scores</h2><span class="muted">Top 3 per benchmark</span></div><div id="swBest"><p class="muted">Loading…</p></div></div>`;
    bindCommon();
    await swRefresh();
    if (G.page !== 'sweep') return;
    swBest();
    clearInterval(swTimer); swTimer = setInterval(swRefresh, 2500);
    return;
  }
  if (swMode === 'setup') {
    $app.innerHTML = head + `
      <div class="grid g2" style="align-items:start">
        <div class="card"><div class="sec-h"><h2>Games &amp; 3DMark ${infoTip('Before Stability Test can run a game or 3DMark unattended, teach it once so it knows which buttons to click to launch the benchmark or load your save.')}</h2><span class="muted">Prepare what you want to test</span></div><div id="stGames"><p class="muted">Loading…</p></div></div>
        <div style="display:grid;gap:16px;align-content:start">
          <div class="card">
            <div class="sec-h"><h2>Profile &amp; safety limits</h2><div class="toolbar"><span class="muted">${info.profile ? `Applied now: Profile ${info.profile}` : (info.running ? 'Applied now: not a saved profile' : 'Afterburner isn\'t running')}</span><button class="btn ghost" id="swSetBtn" data-needs-idle style="padding:4px 9px;font-size:12.5px">Edit settings</button></div></div>
            <div class="sw-kv">
              <div><div class="sw-kv-lbl">Core V/F curve ${infoTip(TIPS.vfcurve)}</div><div class="sw-curve">${curvePts}</div></div>
              <div style="display:flex;gap:18px;flex-wrap:wrap">
                <div><div class="sw-kv-lbl">VRAM ${infoTip(TIPS.vramoc)}</div><div class="tnum">+${fmt(info.vram)} MHz</div></div>
                <div><div class="sw-kv-lbl">mVolt+ XBAR ${infoTip(TIPS.xbar)}</div><div class="tnum">${info.xbar && info.xbar.enabled ? signed(info.xbar.offset_mhz, 0, ' MHz') : 'off'}</div></div>
                <div><div class="sw-kv-lbl">mVolt+ SYS ${infoTip(TIPS.sysclk)}</div><div class="tnum">${info.sys && info.sys.enabled ? signed(info.sys.offset_mhz, 0, ' MHz') : 'off'}</div></div>
                <div><div class="sw-kv-lbl">Power limit ${infoTip(TIPS.powerlimit)}</div><div class="tnum">Yours, never changed</div></div>
              </div>
              <div><div class="sw-kv-lbl">Safety stops ${infoTip('If any sensor passes these limits during a sweep or stability test, testing stops immediately and restores your normal profile.')}</div><div class="sw-limits">
                ${lim.gpu_c != null ? `<span>GPU ≤ ${lim.gpu_c} °C</span>` : ''}
                ${lim.hotspot_c != null ? `<span>Hotspot ≤ ${lim.hotspot_c} °C</span>` : ''}
                ${lim.mem_junction_c != null ? `<span>VRAM ≤ ${lim.mem_junction_c} °C</span>` : ''}
                ${info.has_pins ? `<span>Pin ≤ ${lim.pin_a ?? '?'} A</span><span>Connector ≤ ${lim.connector_c ?? '?'} °C</span>` : ''}
              </div></div>
              <div class="small muted">Tests run in ${info.work_slot ? `empty Profile ${info.work_slot}` : 'an empty profile slot (none free: pick one to lend in Edit settings)'} ${infoTip(TIPS.scratchslot)}. Your profiles are backed up first, and what you had applied is put back afterwards, even after a crash.</div>
            </div>
          </div>
          <div class="card"><div class="sec-h"><h2>Phone alerts ${infoTip(TIPS.ntfy)}</h2><span class="muted">When a test fails or finishes</span></div><div id="stPush"></div></div>
        </div>
      </div>`;
    bindCommon();
    document.getElementById('swSetBtn').onclick = () => swSettingsDialog(info);
    stLastBusy = !!d.running;
    await swRefresh();
    if (G.page !== 'sweep') return;
    stLoad();
    clearInterval(swTimer); swTimer = setInterval(swRefresh, 2500);
    return;
  }

  $app.innerHTML = head + `
    <div class="sw-strip">
      <div class="sw-strip-items">
        <span class="chip"><b>${info.profile ? `Profile ${info.profile}` : (info.running ? 'Not a saved profile' : 'Afterburner closed')}</b>&nbsp;VRAM +${fmt(info.vram)}</span>
        ${info.xbar ? `<span class="chip"><b>XBAR</b>&nbsp;${info.xbar.enabled ? signed(info.xbar.offset_mhz, 0, '') : 'off'}</span>` : ''}
        <span class="chip"><b>Power</b>&nbsp;never changed</span>
        <span class="chip"><b>Limits</b>&nbsp;GPU ${lim.gpu_c ?? '?'}°${lim.hotspot_c != null ? ` · Hot ${lim.hotspot_c}°` : ''}${lim.mem_junction_c != null ? ` · VRAM ${lim.mem_junction_c}°` : ''}${info.has_pins ? ` · Pin ${lim.pin_a ?? '?'}A` : ''}</span>
        ${!d.tdmark ? '<span class="chip" title="Install 3DMark from Steam: the free 3DMark Demo is enough for Find my limit">3DMark&nbsp;<b>not installed</b></span>'
          : d.tdmark.edition === 'free' ? '<span class="chip" title="The free 3DMark Demo runs the benchmark but doesn\'t save scores, so it can only tell whether a run crashed. Find my limit (Stability test) works with it; scored sweeps need 3DMark Advanced.">3DMark&nbsp;<b>free edition</b>&nbsp;· crash checks only</span>'
          : '<span class="chip" title="3DMark Advanced saves every score, so sweeps can compare clocks by score as well as by crashes.">3DMark&nbsp;<b>Advanced</b>&nbsp;· scores saved</span>'}
        ${d.rtss_cap ? `<span class="chip" title="RivaTuner (RTSS) caps games at this frame rate. A sweep turns the cap off while 3DMark runs, so scores aren't held down, and puts it back afterwards."><b>RivaTuner cap</b>&nbsp;${fmt(d.rtss_cap)} fps · off during sweeps</span>` : ''}
      </div>
      <div class="toolbar">
        <button class="btn ghost" id="swCalBtn" data-needs-idle style="padding:4px 9px;font-size:12.5px">Calibrations</button>
        <button class="btn ghost" id="swSetBtn" data-needs-idle style="padding:4px 9px;font-size:12.5px">Edit limits</button>
      </div>
    </div>
    ${featState('find_limit') === 'install' ? featNeedCard('find_limit', 'Clock sweep needs MSI Afterburner') : ''}
    ${featState('score_sweep') === 'install' && featState('find_limit') !== 'install' ? `<div class="card" style="border-left:3px solid var(--accent)">
      <p class="small ink2" style="margin:0 0 8px"><b>Scored sweeps need 3DMark Advanced</b> (the paid Steam version, often on sale), because the free version can't save its scores. To find how far your core clock goes with the free 3DMark or one of your games, use <a href="#/sweep/stability">Stability test</a>, <b>Find my limit</b>: it only needs to know whether a run crashed.</p>
      ${featInfo('score_sweep') && featInfo('score_sweep').action ? `<button class="btn" data-feat-act="score_sweep">${esc(featInfo('score_sweep').action.label)}</button>` : ''}</div>` : ''}
    <div class="card">
      <div class="sec-h"><h2>New sweep ${infoTip(TIPS.sweep)}</h2><div class="toolbar"><span class="small muted">3DMark ${infoTip(TIPS.cal3dmark)}</span><select id="swCalPick" style="max-width:185px"></select><button class="btn" id="swCalAdd" data-needs-idle title="Add or manage benchmark calibrations">+</button></div></div>
      <div class="st-blk" style="margin-top:4px">
        <div class="st-blk-h"><span class="st-blk-title"><span class="st-blk-n">1</span>What to sweep ${infoTip('Choose which part of your GPU to test: Core curve (main chip speed), VRAM (video memory speed), or advanced mVolt+ clocks (XBAR / SYS). Most people start with Core curve or VRAM.')}</span><span class="small muted" id="swHint">${esc(SW_KIND[swKind].hint)}</span></div>
        <div class="seg-tabs" id="swKinds">${Object.entries(SW_KIND).filter(([k]) => !['xbar', 'sys'].includes(k) || featShown('xbar_sys')).map(([k, v]) => `<button class="btn ghost ${k === swKind ? 'on' : ''}" data-k="${k}">${esc(v.name)}</button>`).join('')}</div>
      </div>
      <div class="st-blk">
        <div class="st-blk-h"><span class="st-blk-title"><span class="st-blk-n">2</span>Sweep range &amp; options</span></div>
        <div id="swFields">${swForm(info)}</div>
      </div>
      <div class="sw-plan" id="swPlan"></div>
      <div class="toolbar"><button class="btn primary" id="swGo" disabled>Start sweep</button>${d.local ? '' : '<span class="small muted">Start sweeps from the PC. You can stop or continue one from your phone.</span>'}</div>
    </div>
    <div class="sec card"><div class="sec-h"><h2>Results</h2><span class="muted">Pick a sweep below</span></div><div id="swDetail"><p class="muted">No sweep picked.</p></div></div>
    <div class="sec card"><div class="sec-h"><h2>All sweeps</h2></div><div id="swHist"></div></div>`;

  bindCommon();
  const bindForm = () => { document.querySelectorAll('#swFields input').forEach(i => i.oninput = swPlan); swPlan(); };
  document.querySelectorAll('#swKinds [data-k]').forEach(b => b.onclick = async () => {
    if (['xbar', 'sys'].includes(b.dataset.k) && localStorage.getItem('glMvoltOk') !== '1') {
      // mVolt+ sweeps change clocks Afterburner can't: one clear warning, once
      if (!await confirmBox('Advanced: XBAR and SYS clocks', 'These sweeps change settings through mVolt+ that graphics cards normally keep locked. Wrong settings can crash games or black-screen your PC, and pushing extra power can overheat the 12V connector. Your mVolt+ settings are backed up and put back afterwards. Only carry on if you understand the risk.', 'I understand')) return;
      try { localStorage.setItem('glMvoltOk', '1'); } catch (e) { /* private mode */ }
    }
    swKind = b.dataset.k;
    document.querySelectorAll('#swKinds [data-k]').forEach(x => x.classList.toggle('on', x === b));
    swSyncPills(document.getElementById('swKinds').parentElement);
    document.getElementById('swHint').textContent = SW_KIND[swKind].hint;
    document.getElementById('swFields').innerHTML = swForm(info); bindForm();
  });
  bindForm();

  document.getElementById('swCalPick').onchange = (e) => { swCalName = e.target.value; };
  document.getElementById('swCalAdd').onclick = () => swCalDialog(swLastData || d);
  document.getElementById('swSetBtn').onclick = () => swSettingsDialog(info);

  document.getElementById('swGo').onclick = async () => {
    const v = id => (document.getElementById(id) || {}).value;
    const job = { kind: swKind, runs_per_step: +v('swRuns'), sync_off: !!(document.getElementById('swSyncOff') || {}).checked, cal_name: swCalName };
    if (swKind === 'manual') Object.assign(job, { what: v('swWhat'), values: String(v('swValues')).split(',').map(x => x.trim()).filter(Boolean) });
    else Object.assign(job, { start: +v('swStart'), step: +v('swStep'), count: +v('swCount'), from_mv: +(v('swFrom') || 0) });
    const labels = swPlan();
    if (!await confirmBox('Start this sweep?', `${labels.join(' → ')}. Afterburner restarts between steps and 3DMark opens by itself, so leave the PC alone until it finishes.`, 'Start')) return;
    try { await post('/api/sweep/start', job); toast('Sweep started'); swRefresh(); } catch (e) { toast(e.message, 6000); }
  };
  await swRefresh();
  if (G.page !== 'sweep') return;
  clearInterval(swTimer); swTimer = setInterval(swRefresh, 2500);
};
