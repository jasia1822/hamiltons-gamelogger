// GameLogger dashboard - shareable PNG cards drawn on a canvas: a session (1600 x 1120), a comparison or a recap (1200 x 630).
(function () {
  const W = 1200, H = 630;
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const colour = (v) => { const m = /var\((--[\w-]+)\)/.exec(v || ''); return m ? css(m[1]) : (v && v.startsWith('--') ? css(v) : v); };
  // the card is always dark so it reads the same wherever it's posted
  const C = { bg: '#0f1318', ink: '#eef2f6', ink2: '#b3bcc8', ink3: '#7d8794', line: 'rgba(255,255,255,.12)', s1: '#4a9bf0', s2: '#e8743f', s3: '#2fb886', s4: '#e0a325',
    good: '#2fbf71', warning: '#fab219', critical: '#e5534b', pb: '#a371f7' };
  const GRADE = { Excellent: C.good, Good: C.good, Fair: C.warning, Rough: C.critical };
  const SERIES = [C.s1, C.s2, C.s3, C.s4];
  const num = () => css('--font-num') || 'Bahnschrift, "Segoe UI", sans-serif';
  const ui = () => css('--font-ui') || '"Segoe UI", sans-serif';
  const f0 = (v, d = 0) => v == null || !isFinite(v) ? '–' : Number(v).toLocaleString('en-GB', { minimumFractionDigits: d, maximumFractionDigits: d });
  const gpuShort = (n) => (n || '').replace(/\((R|TM)\)/gi, '').replace(/^NVIDIA\s+/i, '').replace(/^GeForce\s+/i, '').replace(/^AMD\s+Radeon\s+/i, 'Radeon ')
    .replace(/^Intel\s+/i, '').replace(/\s+Graphics$/i, '').replace(/\s+/g, ' ').trim();
  // the CPU as HWiNFO names its sensors ("CPU [#0]: AMD Ryzen 7 9800X3D: Enhanced | ..."), shortened to "Ryzen 7 9800X3D"
  const cpuShort = (sm) => {
    for (const v of Object.values(((sm.sensors || {}).matched) || {})) {
      const r = /^CPU \[#\d+\]:\s*([^:|]+?)\s*(?::|\|)/.exec(String(v || ''));
      if (r) return r[1].replace(/\((R|TM)\)/gi, '').replace(/^(AMD|Intel)\s+/i, '').replace(/\s+/g, ' ').trim() || null;
    }
    return null;
  };
  // the RAM fitted, from how much was in use and what share of it that was (Windows sees a little under what's
  // fitted, so it's rounded to the nearest usual size). DDR5 sticks report their own power and older ones don't.
  const ramShort = (sm) => {
    const ms = ((sm.sensors || {}).metrics) || {}, used = (ms.ram_used || {}).avg, load = (ms.ram_load || {}).avg;
    if (!(used > 0 && load > 5)) return null;
    const gb = used / (load / 100) / 1024, SIZES = [4, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256];
    const size = SIZES.reduce((a, z) => Math.abs(z - gb) < Math.abs(a - gb) ? z : a, SIZES[0]);
    if (Math.abs(size - gb) / size > .12) return null;
    return `${size} GB ${(sm.power || {}).ram_w != null ? 'DDR5' : 'RAM'}`;
  };

  function loadImg(src) {
    return new Promise(res => { if (!src) return res(null); const i = new Image(); i.onload = () => res(i); i.onerror = () => res(null); i.src = src; });
  }
  // shrinks the font 2px at a time down to min, then cuts the text with an ellipsis
  function fitText(ctx, text, maxW, size, weight, family, min = 18) {
    let s = size;
    do { ctx.font = `${weight} ${s}px ${family}`; if (ctx.measureText(text).width <= maxW) return s; s -= 2; } while (s > min);
    while (text.length > 4 && ctx.measureText(text + '…').width > maxW) text = text.slice(0, -1);
    return text + '…';
  }
  function drawText(ctx, text, x, y, maxW, size, weight, family, fill, min) {
    text = String(text ?? '');
    const r = fitText(ctx, text, maxW, size, weight, family, min);
    ctx.fillStyle = fill; ctx.fillText(typeof r === 'string' ? r : text, x, y);
  }
  // game art (or a colour from the game's name) behind a dark shade. With band, the art only fills the top
  // band px and fades into the plain card below it.
  function background(ctx, img, seed, band) {
    const w0 = ctx.canvas.width, h0 = ctx.canvas.height, bh = band || h0;
    ctx.fillStyle = C.bg; ctx.fillRect(0, 0, w0, h0);
    if (img) {
      const sc = Math.max(w0 / img.width, bh / img.height), w = img.width * sc, h = img.height * sc;
      ctx.save(); ctx.beginPath(); ctx.rect(0, 0, w0, bh); ctx.clip();
      ctx.globalAlpha = .55; ctx.drawImage(img, w0 - w, (bh - h) / 2, w, h); ctx.globalAlpha = 1;
      ctx.restore();
    } else {
      let hsh = 0; for (const ch of seed || '') hsh = (hsh * 31 + ch.charCodeAt(0)) >>> 0;
      const g = ctx.createRadialGradient(w0 * .8, bh * .2, 10, w0 * .8, bh * .2, w0 * .9);
      g.addColorStop(0, `hsla(${hsh % 360},55%,38%,.55)`); g.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = g; ctx.fillRect(0, 0, w0, h0);
    }
    const shade = ctx.createLinearGradient(0, 0, w0, 0);
    shade.addColorStop(0, 'rgba(12,15,19,.97)'); shade.addColorStop(.55, 'rgba(12,15,19,.86)'); shade.addColorStop(1, 'rgba(12,15,19,.45)');
    ctx.fillStyle = shade; ctx.fillRect(0, 0, w0, h0);
    const fade = ctx.createLinearGradient(0, bh * .55, 0, bh);
    fade.addColorStop(0, 'rgba(12,15,19,0)'); fade.addColorStop(1, band ? 'rgba(12,15,19,1)' : 'rgba(12,15,19,.92)');
    ctx.fillStyle = fade; ctx.fillRect(0, 0, w0, bh);
    if (band && h0 > bh) { ctx.fillStyle = 'rgb(12,15,19)'; ctx.fillRect(0, bh, w0, h0 - bh); }
  }
  function footer(ctx, right) {
    const w0 = ctx.canvas.width, h0 = ctx.canvas.height;
    ctx.strokeStyle = C.line; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(64, h0 - 66.5); ctx.lineTo(w0 - 64, h0 - 66.5); ctx.stroke();
    ctx.textBaseline = 'middle'; ctx.font = `600 20px ${num()}`; ctx.fillStyle = C.ink; ctx.textAlign = 'left'; ctx.fillText('GameLogger', 64, h0 - 36);
    ctx.font = `400 16px ${ui()}`; ctx.fillStyle = C.ink3; ctx.textAlign = 'right'; ctx.fillText(right || '', w0 - 64, h0 - 36); ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
  }
  function ring(ctx, cx, cy, r, score, grade) {
    ctx.lineCap = 'round'; ctx.lineWidth = 12;
    ctx.strokeStyle = 'rgba(255,255,255,.09)'; ctx.beginPath(); ctx.arc(cx, cy, r, Math.PI * .75, Math.PI * 2.25); ctx.stroke();
    if (score != null) {
      ctx.strokeStyle = GRADE[grade] || C.s1; ctx.beginPath(); ctx.arc(cx, cy, r, Math.PI * .75, Math.PI * (.75 + 1.5 * Math.max(0, Math.min(100, score)) / 100)); ctx.stroke();
    }
    ctx.textAlign = 'center'; ctx.textBaseline = 'alphabetic';
    ctx.font = `600 64px ${num()}`; ctx.fillStyle = C.ink; ctx.fillText(f0(score), cx, cy + 16);
    ctx.font = `600 19px ${ui()}`; ctx.fillStyle = GRADE[grade] || C.ink2; ctx.fillText(grade || '', cx, cy + 50);
    ctx.font = `400 15px ${ui()}`; ctx.fillStyle = C.ink3; ctx.fillText('smoothness', cx, cy - 34);
    ctx.textAlign = 'left';
  }
  // ---- frame rate and stutters on one chart ----
  // The blue line is the frame rate second by second, over the part of the session the numbers count. Every
  // stutter hangs a drop from the line at the moment it happened: the longer the drop, the longer that frame
  // took (log scale, 10 to 500 ms). Amber is a hitch, red a frame of 50 ms or more (what the score calls
  // freezes). Stretches the numbers leave out (alt-tab, cutscenes, menus) are greyed and get no drops.
  // The block is X..X+W0 wide and Y..Y+H0 tall: a legend row on top, then the plot, then minutes along the bottom.
  function fpsStutterChart(ctx, s, X, Y, W0, H0) {
    const sm = s.summary || {}, f = sm.frames || {}, fr = ((s.timeseries || {}).frames) || {};
    const T = fr.t || [], F = fr.fps || [], FT = fr.ft_max || [], HC = fr.hitches || [];
    if (T.length < 4 || F.length !== T.length) return false;
    const bs = fr.bucket_s || 1, win = sm.window || {};
    const t0 = win.t0 != null ? win.t0 : T[0], t1 = win.t1 != null ? win.t1 : T[T.length - 1] + bs;
    if (!(t1 > t0)) return false;
    // stretches the numbers leave out, merged where they overlap; each keeps the reason that covers most of it
    const ex = [];
    (f.excluded || []).map(e => ({ a: Math.max(t0, e.t0), b: Math.min(t1, e.t1), why: e.why })).filter(e => e.b > e.a)
      .sort((p, q) => p.a - q.a).forEach(e => {
        const g = ex[ex.length - 1];
        if (g && e.a <= g.b) { g.b = Math.max(g.b, e.b); if (e.b - e.a > g.len) Object.assign(g, { why: e.why, len: e.b - e.a }); }
        else ex.push({ ...e, len: e.b - e.a });
      });
    const inEx = (t) => ex.some(e => t >= e.a && t <= e.b);
    const idx = [];
    for (let i = 0; i < T.length; i++) { const tm = T[i] + bs / 2; if (tm >= t0 && tm <= t1) idx.push(i); }
    const fin = (i) => F[i] != null && isFinite(F[i]);
    let vals = idx.filter(i => fin(i) && !inEx(T[i] + bs / 2)).map(i => F[i]);
    if (vals.length < 4) vals = idx.filter(fin).map(i => F[i]);
    if (vals.length < 4) return false;
    vals.sort((a, b) => a - b);

    // scales: fps from 0 (so the drops have room under the line), minutes of the session along the bottom
    const top = Math.max(10, vals[Math.min(vals.length - 1, Math.floor(vals.length * .995))] * 1.12);
    const step = [5, 10, 15, 20, 25, 30, 40, 50, 60, 100, 120, 150, 200, 250, 300, 500].find(st => top / st <= 4) || 1000;
    const px0 = X + 46, px1 = X + W0, py0 = Y + 34, py1 = Y + H0 - 30;
    const xOf = (t) => px0 + (t - t0) / (t1 - t0) * (px1 - px0);
    const yOf = (v) => py1 - Math.max(0, Math.min(top, v)) / top * (py1 - py0);

    // the stutters: every second with a hitch or a frame of 50 ms or more, at its worst frame; drops a few
    // pixels apart share one (the worst of them), and past 90 only the worst 90 are drawn
    const ev = [];
    idx.forEach(i => {
      const ms = FT[i], tm = T[i] + bs / 2;
      if (ms == null || !isFinite(ms) || inEx(tm) || !((HC[i] || 0) > 0 || ms >= 50)) return;
      ev.push({ x: xOf(tm), ms, v: F[i] });
    });
    const grp = [];
    ev.forEach(e => {
      const g = grp[grp.length - 1];
      if (g && e.x - g.x0 < 7) { if (e.ms > g.ms) Object.assign(g, { x: e.x, ms: e.ms, v: e.v }); }
      else grp.push({ ...e, x0: e.x });
    });
    const drops = (grp.length > 90 ? [...grp].sort((a, b) => b.ms - a.ms).slice(0, 90) : grp).sort((a, b) => a.ms - b.ms);

    // legend row: title and the counts the score uses on the left, the key on the right
    const nH = f.hitches || 0, nBig = f.big_hitches || 0, yH = Y + 16;
    ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
    ctx.font = `600 18px ${ui()}`; ctx.fillStyle = C.ink; ctx.fillText('Frame rate and stutters', X, yH);
    const cx0 = X + ctx.measureText('Frame rate and stutters').width + 14;
    const counts = nH || nBig ? [nH ? `${f0(nH)} ${nH === 1 ? 'stutter' : 'stutters'}` : 'No stutters',
      nBig ? `${f0(nBig)} ${nBig === 1 ? 'frame' : 'frames'} of 50 ms or more` : null].filter(Boolean).join('  ·  ') : 'No stutters at all';
    const anyDrops = drops.length > 0 || nH > 0 || nBig > 0;
    const key = [{ k: 'line', t: 'Frame rate (fps)' }];
    if (anyDrops) key.push({ k: 'drop', c: C.warning, t: 'Stutter' }, { k: 'drop', c: C.critical, t: '50 ms or more' });
    if (ex.length) key.push({ k: 'box', t: 'Not counted' });
    const ICON = { line: 22, drop: 10, box: 14 }, hint = anyDrops ? 'the longer the drop, the longer the freeze' : '';
    ctx.font = `400 15px ${ui()}`;
    const keyW = key.reduce((a, it) => a + ICON[it.k] + 7 + ctx.measureText(it.t).width + 20, 0) - 20;
    const hintW = ctx.measureText(hint).width + 22;
    ctx.font = `400 16px ${ui()}`;
    const showHint = !!hint && cx0 + ctx.measureText(counts).width + 28 + keyW + hintW <= X + W0;
    let lx = X + W0 - keyW - (showHint ? hintW : 0);
    drawText(ctx, counts, cx0, yH, Math.max(40, lx - 28 - cx0), 16, 400, ui(), C.ink3, 12);
    const ym = yH - 5;
    ctx.font = `400 15px ${ui()}`; ctx.textBaseline = 'middle';
    key.forEach(it => {
      if (it.k === 'line') { ctx.strokeStyle = C.s1; ctx.lineWidth = 3; ctx.lineCap = 'round'; ctx.beginPath(); ctx.moveTo(lx + 1, ym); ctx.lineTo(lx + 21, ym); ctx.stroke(); }
      else if (it.k === 'drop') {
        ctx.strokeStyle = it.c; ctx.lineWidth = 2; ctx.lineCap = 'round'; ctx.beginPath(); ctx.moveTo(lx + 5, ym - 9); ctx.lineTo(lx + 5, ym + 2); ctx.stroke();
        ctx.beginPath(); ctx.arc(lx + 5, ym + 4, 4, 0, Math.PI * 2); ctx.fillStyle = it.c; ctx.fill();
      } else {
        ctx.fillStyle = 'rgba(255,255,255,.09)'; ctx.fillRect(lx, ym - 7, 14, 14);
        ctx.strokeStyle = 'rgba(255,255,255,.28)'; ctx.lineWidth = 1.5; ctx.lineCap = 'butt'; ctx.beginPath();
        ctx.moveTo(lx, ym + 2); ctx.lineTo(lx + 9, ym - 7); ctx.moveTo(lx + 5, ym + 7); ctx.lineTo(lx + 14, ym - 2); ctx.stroke();
      }
      lx += ICON[it.k] + 7;
      ctx.fillStyle = C.ink2; ctx.fillText(it.t, lx, ym + 1); lx += ctx.measureText(it.t).width + 20;
    });
    if (showHint) { ctx.fillStyle = C.ink3; ctx.fillText(hint, lx + 2, ym + 1); }

    // fps gridlines, labelled in the gutter on the left
    ctx.font = `400 14px ${num()}`; ctx.fillStyle = C.ink3; ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
    for (let v = 0; v <= top; v += step) {
      const y = Math.round(yOf(v)) + .5;
      ctx.strokeStyle = v ? 'rgba(255,255,255,.07)' : 'rgba(255,255,255,.18)'; ctx.lineWidth = 1; ctx.setLineDash(v ? [3, 5] : []);
      ctx.beginPath(); ctx.moveTo(px0, y); ctx.lineTo(px1, y); ctx.stroke();
      ctx.fillText(f0(v), px0 - 10, y);
    }
    ctx.setLineDash([]);

    ctx.save();
    ctx.beginPath(); ctx.rect(px0, py0 - 4, px1 - px0, py1 - py0 + 4); ctx.clip();
    // the frame rate: soft fill and a line, broken where a second had no frames
    const runs = []; let run = [];
    idx.forEach(i => { const v = F[i]; if (v == null || !isFinite(v)) { if (run.length) runs.push(run); run = []; } else run.push([xOf(T[i] + bs / 2), yOf(v)]); });
    if (run.length) runs.push(run);
    const fill = ctx.createLinearGradient(0, py0, 0, py1); fill.addColorStop(0, 'rgba(74,155,240,.30)'); fill.addColorStop(1, 'rgba(74,155,240,0)');
    runs.forEach(r => { if (r.length < 2) return; ctx.beginPath(); ctx.moveTo(r[0][0], py1); r.forEach(p => ctx.lineTo(p[0], p[1])); ctx.lineTo(r[r.length - 1][0], py1); ctx.closePath(); ctx.fillStyle = fill; ctx.fill(); });
    ctx.strokeStyle = C.s1; ctx.lineWidth = 2.5; ctx.lineJoin = 'round'; ctx.lineCap = 'round';
    runs.forEach(r => { if (r.length < 2) return; ctx.beginPath(); r.forEach((p, k) => k ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])); ctx.stroke(); });
    // stretches left out of the numbers: greyed and hatched, with the reason when there's room for it
    const WHY = { alt_tab: 'Alt-tabbed', cutscene_30: 'Cutscene', cutscene_60: 'Cutscene', menu: 'Menu or loading', paused: 'Paused', manual: 'Left out by you' };
    const yt = py0 - 4, hh = py1 - yt;
    ex.forEach(e => {
      const xa = xOf(e.a), xb = xOf(e.b);
      ctx.fillStyle = 'rgba(12,15,19,.66)'; ctx.fillRect(xa, yt, xb - xa, hh);
      ctx.fillStyle = 'rgba(255,255,255,.035)'; ctx.fillRect(xa, yt, xb - xa, hh);
      ctx.save(); ctx.beginPath(); ctx.rect(xa, yt, xb - xa, hh); ctx.clip();
      ctx.strokeStyle = 'rgba(255,255,255,.07)'; ctx.lineWidth = 1.5; ctx.beginPath();
      for (let k = px0 - hh; k < xb; k += 10) if (k + hh > xa) { ctx.moveTo(k, py1); ctx.lineTo(k + hh, yt); }
      ctx.stroke(); ctx.restore();
      const why = WHY[e.why] || 'Not counted';
      ctx.font = `500 13px ${ui()}`;
      if (ctx.measureText(why).width + 20 <= xb - xa) {
        ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.lineJoin = 'round';
        ctx.strokeStyle = 'rgba(12,15,19,.95)'; ctx.lineWidth = 4; ctx.strokeText(why, (xa + xb) / 2, py0 + 9);
        ctx.fillStyle = C.ink3; ctx.fillText(why, (xa + xb) / 2, py0 + 9);
      }
    });
    // the drops, biggest last so they sit on top
    const frac = (ms) => Math.max(.12, Math.min(1, Math.log(ms / 10) / Math.log(50)));
    drops.forEach(d => {
      const yl = d.v != null && isFinite(d.v) ? yOf(d.v) : py0 + 6;
      const dep = Math.max(8, Math.min(py1 - yl - 7, frac(d.ms) * (py1 - py0) * .9));
      const col = d.ms >= 50 ? C.critical : C.warning, r = d.ms >= 50 ? 5 : 4;
      ctx.strokeStyle = col; ctx.globalAlpha = .9; ctx.lineWidth = 2; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(d.x, yl + 1); ctx.lineTo(d.x, yl + dep - r); ctx.stroke(); ctx.globalAlpha = 1;
      ctx.beginPath(); ctx.arc(d.x, yl + dep, r, 0, Math.PI * 2); ctx.fillStyle = col; ctx.fill();
      ctx.lineWidth = 2; ctx.strokeStyle = 'rgba(12,15,19,.85)'; ctx.stroke();
      d.y = yl + dep;
    });
    ctx.restore();
    // the worst one gets its length in ms, and up to two more freezes of 50 ms or more when their labels fit
    ctx.font = `600 15px ${ui()}`; ctx.textBaseline = 'middle'; ctx.lineJoin = 'round';
    const boxes = [];
    drops.slice(-3).reverse().forEach((d, k) => {
      if (k && d.ms < 50) return;
      const txt = `${f0(d.ms)} ms`, w = ctx.measureText(txt).width, right = d.x + 11 + w < px1;
      const bx = right ? d.x + 11 : d.x - 11 - w, box = [bx - 6, d.y - 11, bx + w + 6, d.y + 11];
      if (boxes.some(b => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) return;
      boxes.push(box);
      ctx.textAlign = right ? 'left' : 'right';
      ctx.strokeStyle = 'rgba(12,15,19,.9)'; ctx.lineWidth = 4; ctx.strokeText(txt, d.x + (right ? 11 : -11), d.y);
      ctx.fillStyle = d.ms >= 50 ? C.critical : C.warning; ctx.fillText(txt, d.x + (right ? 11 : -11), d.y);
    });

    // minutes into the session along the bottom (the same clock as the session page's graphs)
    const span = (t1 - t0) / 60;
    const mstep = [1, 2, 5, 10, 15, 20, 30, 60, 120].find(m => span / m <= 7) || 240;
    ctx.font = `400 14px ${ui()}`; ctx.fillStyle = C.ink3; ctx.textAlign = 'center'; ctx.textBaseline = 'alphabetic';
    ctx.strokeStyle = 'rgba(255,255,255,.18)'; ctx.lineWidth = 1;
    for (let m = Math.ceil(t0 / 60 / mstep) * mstep; m * 60 <= t1; m += mstep) {
      const x = xOf(m * 60); if (x < px0 + 26 || x > px1 - 26) continue;
      ctx.beginPath(); ctx.moveTo(Math.round(x) + .5, py1); ctx.lineTo(Math.round(x) + .5, py1 + 5); ctx.stroke();
      ctx.fillText(m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}`, x, py1 + 23);
    }
    ctx.textAlign = 'left';
    return true;
  }

  // ---- the session card: what the top of the session page says, plus frame rate and stutters ----
  // 1600 x 1120 so the score, the six headline figures, the summary, the setup, the gauges and the chart all stay readable
  const SW = 1600, SH = 1120;
  // the card is for showing other people, so it leaves out "vs your usual" and only marks personal bests
  const PB = { t: 'personal best', c: C.pb };
  // the page's gauge colours (CSS variables such as var(--warning)) as the card's fixed dark-theme ones
  const TONE = { s1: C.s1, s2: C.s2, s3: C.s3, s4: C.s4, good: C.good, warning: C.warning, critical: C.critical, 'ink-3': C.ink3 };
  const tone = (v) => TONE[(/--([\w-]+)/.exec(v || '') || [])[1]] || C.s1;

  // one headline figure: label, big number (or a word) with its unit, and a coloured line under it
  function stat(ctx, x, y, w, o) {
    ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
    drawText(ctx, o.l, x, y, w - 12, 17, 400, ui(), C.ink2, 13);
    if (o.word) drawText(ctx, o.v, x, y + 54, w - 16, 40, 600, num(), C.ink, 22);
    else {
      ctx.font = `600 56px ${num()}`; ctx.fillStyle = C.ink; ctx.fillText(o.v, x, y + 58);
      const vw = ctx.measureText(o.v).width;
      if (o.u) { ctx.font = `500 20px ${num()}`; ctx.fillStyle = C.ink3; ctx.fillText(o.u, x + vw + 7, y + 58); }
    }
    if (o.sub) drawText(ctx, o.sub.t, x, y + 90, w - 12, 16, 500, ui(), o.sub.c || C.ink3, 12);
  }
  // a paragraph wrapped to maxW, at most maxLines (the last one cut with an ellipsis); returns the next baseline
  function wrapText(ctx, text, x, y, maxW, lh, maxLines, font, fill) {
    ctx.font = font; ctx.fillStyle = fill; ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
    const words = String(text || '').split(/\s+/).filter(Boolean);
    let line = '', n = 0;
    for (let i = 0; i < words.length; i++) {
      const test = line ? line + ' ' + words[i] : words[i];
      if (!line || ctx.measureText(test).width <= maxW) { line = test; continue; }
      if (n === maxLines - 1) {
        let rest = line + ' ' + words.slice(i).join(' ');
        while (rest.length > 1 && ctx.measureText(rest + '…').width > maxW) rest = rest.slice(0, -1);
        ctx.fillText(rest.trimEnd() + '…', x, y + n * lh);
        return y + (n + 1) * lh;
      }
      ctx.fillText(line, x, y + n * lh); n++; line = words[i];
    }
    if (line) { ctx.fillText(line, x, y + n * lh); n++; }
    return y + n * lh;
  }
  // the setup chips (4K, Upscaler Quality, FG 2x, the monitor, whole-PC power...), at most maxRows rows
  function chipRow(ctx, items, x, y, maxW, maxRows) {
    const h = 36, padX = 16, gap = 10;
    let cx = x, row = 0, drawn = 0;
    ctx.font = `400 17px ${ui()}`; ctx.textAlign = 'left';
    for (const t of items) {
      let label = String(t), w = ctx.measureText(label).width + padX * 2;
      if (w > maxW) {
        while (label.length > 4 && ctx.measureText(label + '…').width + padX * 2 > maxW) label = label.slice(0, -1);
        label += '…'; w = ctx.measureText(label).width + padX * 2;
      }
      if (cx > x && cx + w > x + maxW) { if (row + 1 >= maxRows) break; row++; cx = x; }
      const top = y + row * (h + gap);
      rrect(ctx, cx, top, w, h, h / 2); ctx.fillStyle = 'rgba(255,255,255,.06)'; ctx.fill();
      ctx.strokeStyle = 'rgba(255,255,255,.14)'; ctx.lineWidth = 1; ctx.stroke();
      ctx.textBaseline = 'middle'; ctx.fillStyle = C.ink2; ctx.fillText(label, cx + padX, top + h / 2 + 1); ctx.textBaseline = 'alphabetic';
      cx += w + gap; drawn++;
    }
    return drawn ? y + (row + 1) * (h + gap) - gap : y;
  }
  // one hardware gauge on a smoked-glass tile: a 270-degree dial with the value, its name and a line under it
  function gaugeCard(ctx, x, y, w, h, g) {
    rrect(ctx, x, y, w, h, 16); ctx.fillStyle = 'rgba(255,255,255,.035)'; ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,.09)'; ctx.lineWidth = 1; ctx.stroke();
    const cx = x + w / 2, cy = y + 78, r = 52;
    const ok = g.value != null && isFinite(g.value), pct = ok ? Math.max(0, Math.min(1, g.value / (g.max || 100))) : 0;
    ctx.lineCap = 'round'; ctx.lineWidth = 10;
    ctx.strokeStyle = 'rgba(255,255,255,.09)'; ctx.beginPath(); ctx.arc(cx, cy, r, Math.PI * .75, Math.PI * 2.25); ctx.stroke();
    if (pct > 0) { ctx.strokeStyle = tone(g.color); ctx.beginPath(); ctx.arc(cx, cy, r, Math.PI * .75, Math.PI * (.75 + 1.5 * pct)); ctx.stroke(); }
    const v = f0(g.value, g.dec || 0), u = ok ? (g.unit || '') : '';
    ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
    ctx.font = `600 34px ${num()}`; const vw = ctx.measureText(v).width;
    ctx.font = `500 15px ${num()}`; const uw = u ? ctx.measureText(u).width + 3 : 0;
    const sx = cx - (vw + uw) / 2;
    ctx.font = `600 34px ${num()}`; ctx.fillStyle = C.ink; ctx.fillText(v, sx, cy + 12);
    if (u) { ctx.font = `500 15px ${num()}`; ctx.fillStyle = C.ink3; ctx.fillText(u, sx + vw + 3, cy + 12); }
    ctx.textAlign = 'center';
    drawText(ctx, g.label, cx, y + h - 46, w - 20, 18, 600, ui(), C.ink, 13);
    drawText(ctx, g.foot || '', cx, y + h - 20, w - 20, 15, 400, ui(), C.ink3, 11);
    ctx.textAlign = 'left';
  }

  async function sessionCard(s) {
    const cv = document.createElement('canvas'); cv.width = SW; cv.height = SH;
    const ctx = cv.getContext('2d'), m = s.m || {}, sm = s.summary || {}, f = sm.frames || {};
    const recs = new Set((sm.records || []).map(r => r.key));
    await document.fonts?.ready;
    const img = await loadImg(heroArt(s.art));
    background(ctx, img, s.game_key, 600);
    ctx.textBaseline = 'alphabetic'; ctx.textAlign = 'left';
    // title and one line of context
    drawText(ctx, s.game_name, 64, 110, SW - 128, 52, 600, num(), C.ink);
    const when = new Date(s.start_ts * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });
    const dur = typeof fmtDur === 'function' ? fmtDur(s.duration_s) : `${Math.round((s.duration_s || 0) / 60)} min`;
    // the PC as one group: "RTX 5090, Ryzen 7 9800X3D, 32 GB DDR5"
    const pc = [gpuShort((s.context || {}).gpu_name), cpuShort(sm), ramShort(sm)].filter(Boolean).join(', ');
    const bits = [when, dur, s.profile, pc,
      recs.size ? (recs.size === 1 ? 'a personal best' : `${recs.size} personal bests`) : null].filter(Boolean);
    drawText(ctx, bits.join('  ·  '), 64, 152, SW - 128, 21, 400, ui(), C.ink2);

    // left: smoothness, then what cost points
    ring(ctx, 176, 300, 84, m.score, m.grade);
    let ly = 424;
    if (recs.has('score')) { ctx.font = `600 16px ${ui()}`; ctx.fillStyle = C.pb; ctx.fillText('Personal best smoothness', 64, ly); ly += 30; }
    const parts = (f.score_parts || []).filter(p => p.penalty >= 0.5);
    ctx.font = `400 16px ${ui()}`; ctx.fillStyle = C.ink3; ctx.fillText(parts.length ? 'What cost points' : 'Nothing cost points', 64, ly);
    parts.slice(0, recs.has('score') ? 3 : 4).forEach((p, i) => {
      const y = ly + 30 + i * 27;
      drawText(ctx, p.text, 64, y, 228, 17, 400, ui(), C.ink, 13);
      ctx.font = `500 17px ${num()}`; ctx.fillStyle = C.ink3; ctx.textAlign = 'right'; ctx.fillText(`−${f0(p.penalty)}`, 340, y); ctx.textAlign = 'left';
    });
    ctx.strokeStyle = C.line; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(368.5, 206); ctx.lineTo(368.5, 528); ctx.stroke();

    // right: the six headline figures, the summary, and the setup chips
    const ct = f.cap_time || {}, capPct = ct.at_cap_pct ?? m.at_cap_pct, capFps = ct.cap_fps ?? m.cap_time_fps;
    const figs = [
      { l: 'Average', v: f0(m.avg_fps), u: 'fps', sub: recs.has('avg_fps') ? PB : null },
      { l: '1% low', v: f0(m.p1_fps), u: 'fps', sub: recs.has('p1_low_fps') ? PB : null },
      { l: '0.1% low', v: f0(m.p01_fps), u: 'fps', sub: null },
      { l: 'Hitches', v: f0(m.hitches_pm, 1), u: '/min', sub: null },
      { l: 'Limited by', v: typeof limiterText === 'function' ? limiterText(m) : (m.limiter || '–'), word: true,
        sub: m.gpu_bound_pct != null ? { t: `GPU busy on ${f0(m.gpu_bound_pct)}% of frames`, c: C.ink3 } : null },
      { l: 'At fps cap', v: capPct != null ? f0(capPct, 1) : '–', u: capPct != null ? '%' : '',
        sub: { t: capPct != null ? `at ${f0(capFps)} fps` : ((f.active_s || 0) < 60 ? 'Too short to check' : 'No fps cap found'), c: C.ink3 } },
    ];
    const rx = 400, rw = SW - 64 - rx, colW = rw / figs.length;
    figs.forEach((o, i) => stat(ctx, rx + i * colW, 228, colW, o));
    const next = wrapText(ctx, sm.headline || '', rx, 374, rw, 30, 3, `400 20px ${ui()}`, C.ink2);
    const chips = typeof metaChipList === 'function' ? metaChipList(f, sm, s) : [];
    if (chips.length) chipRow(ctx, chips, rx, next - 8, rw, 2);

    // the hardware gauges: the same ones as under the score on the session page
    const gs = typeof vitalsData === 'function' ? vitalsData((sm.sensors || {}).metrics || {}, f) : [];
    const gy = 568, gh = 196, gap = 16;
    if (gs.length) {
      const gw = (SW - 128 - gap * (gs.length - 1)) / gs.length;
      gs.forEach((g, i) => gaugeCard(ctx, 64 + i * (gw + gap), gy, gw, gh, g));
    }
    // frame rate and stutters on one chart (taller when there are no gauges)
    const by = gs.length ? gy + gh + 30 : gy;
    fpsStutterChart(ctx, s, 64, by, SW - 128, SH - 82 - by);

    const ctxs = s.context || {};
    footer(ctx, [m.gpu_power ? `GPU ${f0(m.gpu_power)} W${m.gpu_clock_load ? ` at ${f0(m.gpu_clock_load)} MHz` : ''}` : null,
      f.latency ? `${f0(f.latency.render_ms)} ms display latency` : null, ctxs.driver ? `driver ${ctxs.driver}` : null].filter(Boolean).join('  ·  '));
    return cv;
  }

  async function compareCard(items, title) {
    const cv = document.createElement('canvas'); cv.width = W; cv.height = H;
    const ctx = cv.getContext('2d'); await document.fonts?.ready;
    const games = [...new Set(items.map(i => i.game))], sameGame = games.length === 1;
    const img = sameGame ? await loadImg(heroArt(items[0].art)) : null;
    background(ctx, img, items[0].game_key);
    ctx.textBaseline = 'alphabetic';
    drawText(ctx, sameGame ? games[0] : 'Side by side', 64, 104, W - 128, 44, 600, num(), C.ink);
    drawText(ctx, title || `${items.length} sessions compared`, 64, 142, W - 128, 20, 400, ui(), C.ink2);
    const n = items.length, colW = (W - 128) / n, ref = items[0].m || {};
    const rows = [['Smoothness', 'score', 0, true, ''], ['Average', 'avg_fps', 0, true, 'fps'], ['1% low', 'p1_fps', 0, true, 'fps'], ['GPU power', 'gpu_power', 0, false, 'W']];
    items.forEach((it, k) => {
      const x = 64 + k * colW, m = it.m || {};
      ctx.fillStyle = SERIES[k]; ctx.fillRect(x, 186, 28, 4);
      const lab = sameGame ? it.profile : `${it.game}`;
      drawText(ctx, lab, x, 222, colW - 24, 22, 600, ui(), C.ink);
      drawText(ctx, sameGame ? new Date(it.start_ts * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) : it.profile, x, 248, colW - 24, 15, 400, ui(), C.ink3);
      rows.forEach(([name, key, d, hb, unit], r) => {
        const y = 296 + r * 70, v = m[key];
        ctx.font = `400 14px ${ui()}`; ctx.fillStyle = C.ink3; ctx.fillText(name, x, y);
        ctx.font = `600 32px ${num()}`; ctx.fillStyle = key === 'score' ? (GRADE[m.grade] || C.ink) : C.ink; const vs = f0(v, d); ctx.fillText(vs, x, y + 36);
        const w = ctx.measureText(vs).width;
        let uw = 0;
        if (unit) { ctx.font = `500 15px ${num()}`; ctx.fillStyle = C.ink3; ctx.fillText(unit, x + w + 6, y + 36); uw = ctx.measureText(unit).width + 6; }
        if (k && v != null && ref[key]) {
          const dd = (v / ref[key] - 1) * 100, better = hb ? dd > 0 : dd < 0;
          ctx.font = `500 15px ${num()}`; ctx.fillStyle = Math.abs(dd) < 0.5 ? C.ink3 : better ? C.good : C.warning;
          ctx.fillText(Math.abs(dd) < 0.5 ? 'same' : `${dd > 0 ? '+' : ''}${f0(dd, 1)}%`, x + w + uw + 14, y + 36);
        }
      });
    });
    footer(ctx, n > 1 ? 'differences are against the first column' : '');
    return cv;
  }

  function rrect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(x, y, w, h, r);
    else { ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); }
  }
  function cover(ctx, img, x, y, w, h) {          // draw an image cropped to fill the box, like background-size: cover
    const sc = Math.max(w / img.width, h / img.height), sw = w / sc, sh = h / sc;
    ctx.drawImage(img, (img.width - sw) / 2, (img.height - sh) / 2, sw, sh, x, y, w, h);
  }
  // Recap: the period's hours huge, the top three games with their art, then smoothness, streak, play style and records
  async function recapCard(r) {
    const cv = document.createElement('canvas'); cv.width = W; cv.height = H;
    const ctx = cv.getContext('2d'); await document.fonts?.ready;
    const top = r.games[0];
    const [img, ...thumbs] = await Promise.all([top ? loadImg(heroArt(top.art)) : null, ...r.games.map(g => loadImg((g.art || {}).header))]);
    background(ctx, img, top ? top.key : 'recap');
    const spaced = (px) => { if ('letterSpacing' in ctx) ctx.letterSpacing = px; };
    ctx.textBaseline = 'alphabetic';
    // left: the headline
    spaced('3px'); ctx.font = `600 15px ${num()}`; ctx.fillStyle = C.s1; ctx.fillText(r.title.toUpperCase(), 64, 88); spaced('0px');
    drawText(ctx, r.range, 64, 116, 560, 18, 400, ui(), C.ink3);
    ctx.font = `400 22px ${ui()}`; ctx.fillStyle = C.ink2; ctx.fillText('You played', 64, 176);
    const big = f0(r.big.v, r.big.dec);
    let bs = 150; ctx.font = `700 ${bs}px ${num()}`;
    while (ctx.measureText(big).width > 430 && bs > 80) { bs -= 10; ctx.font = `700 ${bs}px ${num()}`; }
    const grad = ctx.createLinearGradient(0, 180, 0, 310); grad.addColorStop(0, '#ffffff'); grad.addColorStop(1, '#c9d6e6');
    ctx.fillStyle = grad; ctx.fillText(big, 58, 312);
    const bw = ctx.measureText(big).width;
    ctx.font = `600 34px ${num()}`; ctx.fillStyle = C.ink2; ctx.fillText(r.big.unit, 58 + bw + 14, 312);
    drawText(ctx, r.line, 64, 356, 560, 21, 400, ui(), C.ink2);
    // right: top games on a smoked-glass panel
    const px = 676, py = 64, pw = W - 64 - px, ph = 330;
    rrect(ctx, px, py, pw, ph, 18); ctx.fillStyle = 'rgba(10,13,17,.66)'; ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,.10)'; ctx.lineWidth = 1; ctx.stroke();
    spaced('2px'); ctx.font = `600 13px ${num()}`; ctx.fillStyle = C.ink3; ctx.fillText('TOP GAMES', px + 24, py + 38); spaced('0px');
    const MEDAL = ['#f5c542', '#c9d3de', '#d58a52'], maxH = Math.max(...r.games.map(g => g.hours), 1e-9);
    r.games.slice(0, 3).forEach((g, i) => {
      const y = py + 60 + i * 86, tx = px + 24;
      ctx.save(); rrect(ctx, tx, y, 118, 55, 9); ctx.clip();
      if (thumbs[i]) cover(ctx, thumbs[i], tx, y, 118, 55);
      else { ctx.fillStyle = 'rgba(255,255,255,.08)'; ctx.fillRect(tx, y, 118, 55); }
      ctx.restore();
      ctx.beginPath(); ctx.arc(tx + 6, y + 6, 13, 0, Math.PI * 2); ctx.fillStyle = MEDAL[i]; ctx.fill();
      ctx.strokeStyle = 'rgba(10,13,17,.9)'; ctx.lineWidth = 3; ctx.stroke();
      ctx.font = `700 14px ${num()}`; ctx.fillStyle = '#1b1406'; ctx.textAlign = 'center'; ctx.fillText(String(i + 1), tx + 6, y + 11); ctx.textAlign = 'left';
      const nx = tx + 136, nw = px + pw - 24 - nx;
      drawText(ctx, g.name, nx, y + 20, nw, 19, 600, ui(), C.ink);
      ctx.fillStyle = 'rgba(255,255,255,.08)'; rrect(ctx, nx, y + 33, nw - 84, 6, 3); ctx.fill();
      ctx.fillStyle = MEDAL[i]; rrect(ctx, nx, y + 33, Math.max(6, (nw - 84) * g.hours / maxH), 6, 3); ctx.fill();
      ctx.font = `600 17px ${num()}`; ctx.fillStyle = C.ink; ctx.textAlign = 'right'; ctx.fillText(g.hrs, px + pw - 24, y + 42); ctx.textAlign = 'left';
      ctx.font = `400 14px ${ui()}`; ctx.fillStyle = C.ink3; ctx.fillText(g.sub, nx, y + 60);
    });
    // bottom: four facts in a row
    const facts = [];
    if (r.score != null) facts.push({ ring: true });
    if (r.streak) facts.push({ l: 'Best streak', v: f0(r.streak), u: r.streak === 1 ? 'day' : 'days in a row' });
    facts.push({ l: 'Play style', v: r.persona, u: '' , text: true });
    facts.push({ l: 'Personal bests', v: f0(r.records || 0), u: r.records === 1 ? 'new record' : 'new records' });
    const fy = 438, fw = (W - 128) / facts.length;
    facts.forEach((f, i) => {
      const x = 64 + i * fw;
      if (i) { ctx.strokeStyle = C.line; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(x - 18.5, fy + 8); ctx.lineTo(x - 18.5, fy + 92); ctx.stroke(); }
      if (f.ring) {
        const cx = x + 44, cy = fy + 50, rr = 38;
        ctx.lineCap = 'round'; ctx.lineWidth = 8;
        ctx.strokeStyle = 'rgba(255,255,255,.09)'; ctx.beginPath(); ctx.arc(cx, cy, rr, Math.PI * .75, Math.PI * 2.25); ctx.stroke();
        ctx.strokeStyle = GRADE[r.grade] || C.s1; ctx.beginPath(); ctx.arc(cx, cy, rr, Math.PI * .75, Math.PI * (.75 + 1.5 * Math.max(0, Math.min(100, r.score)) / 100)); ctx.stroke();
        ctx.textAlign = 'center'; ctx.font = `700 28px ${num()}`; ctx.fillStyle = C.ink; ctx.fillText(f0(r.score), cx, cy + 10); ctx.textAlign = 'left';
        ctx.font = `400 15px ${ui()}`; ctx.fillStyle = C.ink3; ctx.fillText('Smoothness', x + 100, fy + 42);
        ctx.font = `600 26px ${num()}`; ctx.fillStyle = GRADE[r.grade] || C.ink; ctx.fillText(r.grade || '', x + 100, fy + 74);
        return;
      }
      ctx.font = `400 15px ${ui()}`; ctx.fillStyle = C.ink3; ctx.fillText(f.l, x, fy + 30);
      if (f.text) { drawText(ctx, f.v, x, fy + 70, fw - 36, 30, 600, num(), C.ink); return; }
      ctx.font = `700 44px ${num()}`; ctx.fillStyle = C.ink; ctx.fillText(f.v, x, fy + 76);
      const vw = ctx.measureText(f.v).width;
      ctx.font = `500 16px ${ui()}`; ctx.fillStyle = C.ink3; ctx.fillText(f.u, x + vw + 9, fy + 76);
    });
    footer(ctx, r.foot || '');
    return cv;
  }

  function open(cv, name) {
    const url = cv.toDataURL('image/png');
    const canCopy = !!(window.ClipboardItem && navigator.clipboard && navigator.clipboard.write && window.isSecureContext);
    modal(`<h2>Share card</h2><img src="${url}" alt="Share card preview" style="width:100%;border-radius:10px;display:block;margin:12px 0">
      <div class="acts"><button class="btn" data-x>Close</button>${navigator.canShare ? '<button class="btn" data-share>Share</button>' : ''}
      ${canCopy ? '<button class="btn" data-copy>Copy image</button>' : ''}<button class="btn primary" data-dl>Download PNG</button></div>`, (box, close) => {
      box.style.width = cv.width > W ? 'min(1100px, 100%)' : 'min(860px, 100%)';     // the bigger session card gets a bigger preview
      box.querySelector('[data-x]').onclick = close;
      const blob = () => new Promise(r => cv.toBlob(r, 'image/png'));
      box.querySelector('[data-dl]').onclick = () => { const a = document.createElement('a'); a.href = url; a.download = name + '.png'; a.click(); };
      const cp = box.querySelector('[data-copy]');
      if (cp) cp.onclick = async () => { try { await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob() })]); toast('Card copied. Paste it anywhere.'); } catch (e) { toast('Copying isn\'t allowed here. Use Download instead.'); } };
      const sh = box.querySelector('[data-share]');
      if (sh) sh.onclick = async () => {
        const file = new File([await blob()], name + '.png', { type: 'image/png' });
        if (!navigator.canShare({ files: [file] })) { toast('This browser can\'t share images. Use Download instead.'); return; }
        try { await navigator.share({ files: [file], title: name }); } catch (e) { /* cancelled */ }
      };
    });
  }
  const slug = (t) => String(t || 'session').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60);
  window.Share = {
    session: async (s) => open(await sessionCard(s), `${slug(s.game_name)}-${new Date(s.start_ts * 1000).toISOString().slice(0, 10)}`),
    compare: async (items, title) => open(await compareCard(items, title), `compare-${slug(items[0] && items[0].game)}`),
    recap: async (r) => open(await recapCard(r), `gamelogger-${slug(r.title)}-${new Date().toISOString().slice(0, 10)}`),
  };
})();
