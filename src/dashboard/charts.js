// GameLogger chart kit: telemetry lanes (synced crosshair, drag-select, zoom), bars, scatter, sparkline.
// Canvas, no dependencies. Labels are inserted with textContent only.
(function () {
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const col = (c) => {
    if (!c) return c;
    if (c.startsWith('--')) return css(c);
    const m = /^var\((--[\w-]+)\)$/.exec(c); return m ? css(m[1]) : c;
  };
  const alphaCol = (c, a) => {
    const s = (col(c) || '').trim();
    if (!s) return `rgba(128,128,128,${a})`;
    if (s.startsWith('#')) {
      const h = s.length === 4 ? s.slice(1).split('').map(x => x + x).join('') : s.slice(1, 7);
      const n = parseInt(h, 16);
      if (isFinite(n)) return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
    }
    const m = /^rgba?\(([^)]+)\)/.exec(s);
    if (m) { const p = m[1].split(/[,\s/]+/).filter(Boolean); if (p.length >= 3) return `rgba(${p[0]},${p[1]},${p[2]},${a})`; }
    return s;
  };
  const FONT = '11px Bahnschrift, "DIN Alternate", "Segoe UI", system-ui, sans-serif';
  const FONT_SM = '9.5px Bahnschrift, "DIN Alternate", "Segoe UI", system-ui, sans-serif';
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  function niceStep(span, count) {
    const raw = span / Math.max(1, count), mag = Math.pow(10, Math.floor(Math.log10(raw))), n = raw / mag;
    return (n < 1.5 ? 1 : n < 3 ? 2 : n < 7 ? 5 : 10) * mag;
  }
  function ticks(min, max, count = 4) {
    if (!isFinite(min) || !isFinite(max)) return { lo: 0, hi: 1, list: [0, 1], step: 1 };
    if (min === max) { const d = Math.abs(min) * 0.1 || 1; min -= d; max += d; }
    const step = niceStep(max - min, count), lo = Math.floor(min / step) * step, hi = Math.ceil(max / step) * step, list = [];
    for (let v = lo; v <= hi + step / 2; v += step) list.push(+v.toFixed(10));
    return { lo, hi, list, step };
  }
  function fmtTick(v, step) {
    const a = Math.abs(v);
    if (a >= 10000) return (v / 1000).toFixed(step >= 1000 ? 0 : 1) + 'K';
    const dec = step < 1 ? Math.min(3, Math.ceil(-Math.log10(step) - 1e-9)) : 0;
    return v.toLocaleString('en-GB', { minimumFractionDigits: dec, maximumFractionDigits: dec });
  }
  function canvas(cv, w, h) {
    const dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); cv.style.width = w + 'px'; cv.style.height = h + 'px';
    const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.font = FONT; return ctx;
  }
  function tipRow(tip, color, value, name, shape) {
    const r = el('div', 'r'), k = el('span', shape || 'key'); k.style.background = color;
    r.append(k, el('b', null, value)); if (name) r.append(el('span', 'n', name)); tip.append(r);
  }
  function placeTip(tip, host, x, y) {
    tip.style.display = 'block';
    const hw = host.clientWidth, tw = tip.offsetWidth;
    let left = x + 14; if (left + tw > hw) left = x - tw - 14; if (left < 0) left = 0;
    tip.style.left = left + 'px'; tip.style.top = Math.max(0, y - 12) + 'px';
  }
  function rrect(ctx, x, y, w, h, r) {
    ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }
  function bisect(xs, xv) {
    let lo = 0, hi = xs.length - 1;
    if (hi < 0) return -1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; xs[m] < xv ? lo = m : hi = m; }
    return Math.abs(xs[lo] - xv) <= Math.abs(xs[hi] - xv) ? lo : hi;
  }

  function drawHlines(ctx, hlines, Y, P, w, h, lo, hi) {
    if (!hlines || !hlines.length) return;
    const usedY = [];
    ctx.save();
    ctx.beginPath(); ctx.rect(P.l, P.t - 2, w - P.l - P.r, h - P.t - P.b + 4); ctx.clip();
    hlines.forEach(hl => {
      if (hl.y == null || !isFinite(hl.y) || hl.y < lo || hl.y > hi) return;
      const py = Math.round(Y(hl.y)) + .5;
      const c = col(hl.color || '--ink-3');
      ctx.save();
      ctx.strokeStyle = alphaCol(c, hl.alpha ?? 0.75);
      ctx.lineWidth = hl.width || 1.15;
      ctx.setLineDash(hl.dash || [5, 4]);
      ctx.beginPath(); ctx.moveTo(P.l, py); ctx.lineTo(w - P.r, py); ctx.stroke();
      ctx.restore();
      if (hl.label) {
        ctx.font = FONT_SM;
        const tw = ctx.measureText(hl.label).width;
        const bx = w - P.r - tw - 10;
        let ly = py - 8;
        if (ly < P.t + 7) ly = py + 8;
        for (let k = 0; k < 6 && usedY.some(u => Math.abs(u - ly) < 13); k++) {
          ly = ly > py ? ly + 13 : ly - 13;
        }
        ly = Math.max(P.t + 7, Math.min(h - P.b - 7, ly));
        usedY.push(ly);
        ctx.fillStyle = col('--panel'); ctx.globalAlpha = 0.88;
        rrect(ctx, bx, ly - 6.5, tw + 8, 13, 3.5); ctx.fill(); ctx.globalAlpha = 1;
        ctx.strokeStyle = alphaCol(c, 0.45); ctx.lineWidth = 1;
        rrect(ctx, bx, ly - 6.5, tw + 8, 13, 3.5); ctx.stroke();
        ctx.fillStyle = c; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
        ctx.fillText(hl.label, bx + 4, ly + 0.5);
        ctx.font = FONT;
      }
    });
    ctx.restore();
  }

  // the dashboard's own Motion setting (Settings > Appearance) counts as well as Windows' 'show animations' switch
  const reducedMotion = () => /^(off|reduced)$/.test(document.documentElement.dataset.motion || '') || (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  const easeOut3 = (t) => 1 - Math.pow(1 - Math.max(0, Math.min(1, t)), 3);

  // ---------------------------------------------------------------- groups (shared crosshair / zoom / selection)
  const groups = {};
  function group(name) {
    if (!groups[name]) groups[name] = { charts: [], domain: null, zoomStack: [], panMode: false, _wheelTs: 0, _zoomRaf: null, _flash: 0, _flashRaf: null, sel: null, onCursor: null, onSelect: null, onZoom: null };
    return groups[name];
  }
  function groupCharts(g) { return g.charts.filter(c => c.host.isConnected); }
  function flashGroup(name) {
    const g = groups[name];
    if (!g || reducedMotion()) return;
    if (g._flashRaf) cancelAnimationFrame(g._flashRaf);
    const t0 = performance.now(), dur = 760;
    const step = (now) => {
      const p = (now - t0) / dur;
      if (p >= 1) { g._flash = 0; g._flashRaf = null; groupCharts(g).forEach(c => c.overlay()); return; }
      g._flash = Math.sin(p * Math.PI * 2.5) * (1 - p);
      if (g._flash < 0) g._flash = 0;
      groupCharts(g).forEach(c => c.overlay());
      g._flashRaf = requestAnimationFrame(step);
    };
    g._flashRaf = requestAnimationFrame(step);
  }

  // ---------------------------------------------------------------- line / telemetry lane
  class Line {
    constructor(host, o) {
      this.host = host; this.o = o; host.classList.add('chart'); host.textContent = '';
      if (o.strip) o.series = [];          // a strip: one row of coloured blocks, one state per sample
      const keys = o.strip ? o.strip.states.filter(st => st.legend !== false && o.strip.values.includes(st.code)) : o.series.filter(s => s.legend !== false);
      if ((o.strip ? keys.length : keys.length > 1) && o.legend !== false) {
        const lg = el('div', 'legend');
        keys.forEach(s => { const sp = el('span'), k = el('span', 'key'); k.style.background = col(s.color); sp.append(k, document.createTextNode(s.name)); lg.append(sp); });
        host.append(lg);
      }
      this.wrap = el('div'); this.wrap.style.position = 'relative';
      this.cv = el('canvas'); this.ov = el('canvas', 'ov'); this.tip = el('div', 'tip');
      this.wrap.append(this.cv, this.ov); host.append(this.wrap, this.tip);
      this.hover = null; this.drag = null; this.pan = null; this._panRaf = null;
      this._animDone = o.animate === false || !!o.strip || reducedMotion();
      this._animP = this._animDone ? 1 : 0;
      this._animRaf = null;
      if (o.group) { this.g = group(o.group); this.g.charts.push(this); }
      this.cv.addEventListener('pointermove', e => this.move(e));
      this.cv.addEventListener('pointerleave', e => { if (!this.drag && !this.pan && e.pointerType !== 'touch') this.cursor(null); });
      this.cv.addEventListener('pointerdown', e => {
        if (e.pointerType !== 'mouse' && this.X) this.cursor(this.snap(this.pxToX(e)));   // a tap reads the values there
        this.down(e);
      });
      this.cv.addEventListener('wheel', e => this.wheel(e), { passive: false });
      this._up = e => this.up(e);
      window.addEventListener('pointerup', this._up);
      this.cv.addEventListener('dblclick', e => { if (this.g && this.g.domain) e.shiftKey ? this.zoomBack() : this.zoom(null); });
      this.cv.addEventListener('click', e => {
        if (!this.o.onClick || !this.X) return;
        const xv = this.snap(this.pxToX(e));
        this.o.onClick(this.o.xLabels ? xv : bisect(this.o.x, xv));
      });
      this.ro = new ResizeObserver(() => requestAnimationFrame(() => this.draw())); this.ro.observe(host);
    }
    get xs() { return this.o.x; }
    fullDomain() {
      const o = this.o;
      if (o.xLabels) return [0, Math.max(1, o.x.length - 1)];
      if (o.domain) return o.domain;
      return [o.xMin ?? o.x[0], o.xMax ?? o.x[o.x.length - 1]];
    }
    domainX() {
      const o = this.o;
      if (o.xLabels) return [0, Math.max(1, o.x.length - 1)];
      const d = (this.g && this.g.domain) || o.domain;
      if (d) return d;
      return [o.xMin ?? o.x[0], o.xMax ?? o.x[o.x.length - 1]];
    }
    domainY(x0, x1) {
      const o = this.o; let mn = Infinity, mx = -Infinity;
      o.series.forEach(s => s.values.forEach((v, i) => {
        if (v == null || !isFinite(v)) return;
        const xv = o.xLabels ? i : o.x[i]; if (xv < x0 || xv > x1) return;
        if (v < mn) mn = v; if (v > mx) mx = v;
      }));
      (o.points || []).forEach(p => { if (p.x >= x0 && p.x <= x1 && o.clipPoints !== true) { mx = Math.max(mx, p.y); } });
      if (!isFinite(mn)) { mn = 0; mx = 1; }
      (o.hlines || []).forEach(hl => {
        if (hl.y == null || !isFinite(hl.y)) return;
        if (hl.includeInScale || (hl.includeIfNear && hl.y <= Math.max(mx, 1) * 1.35 && hl.y >= mn * 0.6)) {
          mx = Math.max(mx, hl.y);
          if (!o.yZero && o.yMin == null) mn = Math.min(mn, hl.y);
        }
      });
      if (o.yZero) mn = Math.min(0, mn);
      if (o.yMin != null) mn = o.yMin;
      if (o.yMax != null) mx = Math.max(o.yMax, mx);
      const pad = (mx - mn) * 0.07;
      if (!o.yZero && o.yMin == null) mn -= pad;
      if (o.yMax == null) mx += pad;
      if (o.yCap != null) mx = Math.min(mx, o.yCap);
      return ticks(mn, mx, (o.height || 160) > 190 ? 5 : 3);
    }
    draw() {
      const o = this.o, w = this.host.clientWidth, h = o.height || 160;
      if (!w || !o.x.length) return;
      if (!this._animDone && !this._animRaf) {
        const t0 = performance.now(), dur = 420;
        const step = (now) => {
          if (!this.host.isConnected) { this._animRaf = null; return; }
          const p = (now - t0) / dur;
          if (p >= 1) { this._animP = 1; this._animDone = true; this._animRaf = null; this._render(w, h); return; }
          this._animP = easeOut3(p);
          this._render(this.host.clientWidth || w, h);
          this._animRaf = requestAnimationFrame(step);
        };
        this._animP = 0.02;
        this._render(w, h);
        this._animRaf = requestAnimationFrame(step);
        return;
      }
      this._render(w, h);
    }
    _render(w, h) {
      const o = this.o;
      if (!w || !o.x.length) return;
      const ctx = canvas(this.cv, w, h); canvas(this.ov, w, h);
      const [x0, x1] = this.domainX(); this.d = [x0, x1];
      const T = this.T = this.domainY(x0, x1);
      const lw = Math.max(26, ...T.list.map(v => ctx.measureText(fmtTick(v, T.step)).width)) + 10;
      const P = this.P = { l: o.padLeft || lw, r: 8, t: 6, b: o.xAxis === false ? 6 : 20 };
      const inset = o.xLabels ? 14 : 0;
      this.X = v => P.l + inset + (w - P.l - P.r - 2 * inset) * ((v - x0) / ((x1 - x0) || 1));
      this.Xinv = px => x0 + (px - P.l - inset) / ((w - P.l - P.r - 2 * inset) || 1) * (x1 - x0);
      this.Y = v => P.t + (h - P.t - P.b) * (1 - (v - T.lo) / ((T.hi - T.lo) || 1));
      // bands (benchmark runs, loading stalls)
      (o.bands || []).forEach(b => {
        const a = Math.max(P.l, this.X(b.x0)), z = Math.min(w - P.r, this.X(b.x1)); if (z <= a) return;
        ctx.fillStyle = col(b.color || '--panel-3'); ctx.globalAlpha = b.alpha ?? 0.6; ctx.fillRect(a, P.t, z - a, h - P.t - P.b); ctx.globalAlpha = 1;
        if (b.label && z - a > 34) { ctx.fillStyle = col('--ink-2'); ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillText(b.label, a + 4, P.t + 2); }
      });
      // grid + y ticks
      ctx.strokeStyle = col('--grid'); ctx.lineWidth = 1; ctx.fillStyle = col('--ink-3'); ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
      if (!o.strip) {
        ctx.save(); ctx.setLineDash([2, 3]);
        T.list.forEach(v => { const y = Math.round(this.Y(v)) + .5; ctx.beginPath(); ctx.moveTo(P.l, y); ctx.lineTo(w - P.r, y); ctx.stroke(); });
        ctx.restore();
        T.list.forEach(v => { const y = Math.round(this.Y(v)) + .5; ctx.fillText(fmtTick(v, T.step), P.l - 6, y); });
      }
      if (o.strip) {                 // one block per sample, its width up to the next sample, coloured by its state
        const S = o.strip, byCode = {};
        S.states.forEach(st => { byCode[st.code] = st; });
        ctx.save(); ctx.beginPath(); ctx.rect(P.l, 0, w - P.l - P.r, h); ctx.clip();
        const gap = o.x.length > 1 ? (o.x[o.x.length - 1] - o.x[0]) / (o.x.length - 1) : 1;
        for (let i = 0; i < o.x.length; i++) {
          const st = byCode[S.values[i]]; if (!st || !st.color) continue;
          const a = this.X(o.x[i]), z = this.X(i + 1 < o.x.length ? Math.min(o.x[i + 1], o.x[i] + 3 * gap) : o.x[i] + gap);
          if (z < P.l || a > w - P.r) continue;
          ctx.fillStyle = col(st.color); ctx.globalAlpha = st.alpha ?? .85;
          ctx.fillRect(a, P.t + 1, Math.max(1, z - a + .5), h - P.t - P.b - 2);
        }
        ctx.globalAlpha = 1; ctx.restore();
      }
      // x ticks
      if (o.xAxis !== false) {
        ctx.textAlign = 'center'; ctx.textBaseline = 'top'; const maxL = Math.max(2, Math.floor((w - P.l) / 86));
        const put = (t, X) => { const tw = ctx.measureText(t).width; ctx.fillText(t, Math.min(w - P.r - tw / 2, Math.max(P.l + tw / 2, X)), h - P.b + 5); };
        if (o.xLabels) { const every = Math.ceil(o.x.length / maxL); for (let i = 0; i < o.x.length; i += every) put(o.xLabels[i], this.X(i)); }
        else { const XT = ticks(x0, x1, maxL); XT.list.forEach(v => { if (v >= x0 && v <= x1) put(o.fmtX ? o.fmtX(v) : fmtTick(v, XT.step), this.X(v)); }); }
      }
      ctx.strokeStyle = col('--axis'); ctx.beginPath(); ctx.moveTo(P.l, h - P.b + .5); ctx.lineTo(w - P.r, h - P.b + .5); ctx.stroke();
      // vertical markers (e.g. driver changes)
      ctx.save(); ctx.beginPath(); ctx.rect(P.l, 0, (w - P.l - P.r) * (this._animP ?? 1), h); ctx.clip();
      const rows = [];   // right edge of the last label on each text row, so labels never overlap
      (o.vlines || []).forEach(m => {
        const X = Math.round(this.X(m.x)) + .5; ctx.strokeStyle = col(m.color || '--ink-3'); ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(X, P.t); ctx.lineTo(X, h - P.b); ctx.stroke();
        if (m.label) {
          const txt = m.short || m.label;          // a short form on the chart; the whole label is in the tooltip
          const tw = ctx.measureText(txt).width; let r = 0;
          const bx = X + 6 + tw > w - P.r ? X - 6 - tw : X + 2;    // near the right edge the label sits left of its line
          while (rows[r] != null && rows[r] > bx) r++;
          if (r >= (o.vlineRows || 4)) {           // no room left for its text: a dot marks it (hover for the details)
            ctx.beginPath(); ctx.arc(X, P.t + 3, 2.6, 0, 7); ctx.fillStyle = col(m.color || '--ink-2'); ctx.fill();
            return;
          }
          rows[r] = bx + tw + 8;
          ctx.fillStyle = col('--panel'); ctx.globalAlpha = .85; ctx.fillRect(bx, P.t + r * 13, tw + 4, 12); ctx.globalAlpha = 1;
          ctx.fillStyle = col('--ink-2'); ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillText(txt, bx + 2, P.t + 1 + r * 13);
        }
      });
      // series
      const xi = i => o.xLabels ? this.X(i) : this.X(o.x[i]);
      o.series.forEach(s => {
        const c = col(s.color);
        if (s.fill) {
          ctx.beginPath(); let started = false, lastX = 0, minY = h - P.b;
          s.values.forEach((v, i) => { if (v == null || !isFinite(v)) return; const X = xi(i), Y = this.Y(Math.min(v, T.hi)); if (Y < minY) minY = Y; if (!started) { ctx.moveTo(X, this.Y(Math.max(T.lo, 0))); started = true; } ctx.lineTo(X, Y); lastX = X; });
          if (started) {
            const baseY = this.Y(Math.max(T.lo, 0));
            ctx.lineTo(lastX, baseY); ctx.closePath();
            const g = ctx.createLinearGradient(0, Math.min(minY, baseY - 1), 0, baseY);
            const aTop = Math.min(.32, (s.fillAlpha ?? 0.14) * 1.75);
            g.addColorStop(0, alphaCol(c, aTop));
            g.addColorStop(1, alphaCol(c, 0.01));
            ctx.fillStyle = g; ctx.fill();
          }
        }
        ctx.strokeStyle = c; ctx.lineWidth = s.width || 1.75; ctx.lineJoin = 'round'; ctx.lineCap = 'round';
        ctx.globalAlpha = s.alpha ?? 1; ctx.beginPath(); let pen = false;
        s.values.forEach((v, i) => { if (v == null || !isFinite(v)) { pen = false; return; } const X = xi(i), Y = this.Y(Math.min(v, T.hi)); pen ? ctx.lineTo(X, Y) : ctx.moveTo(X, Y); pen = true; });
        if (s.glow) {             // neon halo: two wide translucent strokes under the line (no blur filter, so it stays cheap)
          const lw = s.width || 1.75;
          ctx.save(); ctx.strokeStyle = alphaCol(c, 0.09); ctx.lineWidth = lw + 7; ctx.stroke();
          ctx.strokeStyle = alphaCol(c, 0.16); ctx.lineWidth = lw + 3; ctx.stroke(); ctx.restore();
        }
        ctx.stroke(); ctx.globalAlpha = 1;
        if (o.markers && s.markers !== false && s.values.length <= 120) {
          ctx.globalAlpha = s.markerAlpha ?? 1;
          s.values.forEach((v, i) => {
            if (v == null) return; ctx.beginPath(); ctx.arc(xi(i), this.Y(v), 3.4, 0, 7); ctx.fillStyle = c; ctx.fill(); ctx.lineWidth = 2; ctx.strokeStyle = col('--panel'); ctx.stroke();
          });
          ctx.globalAlpha = 1;
        }
      });
      (o.points || []).forEach(p => { // spike markers
        if (p.x < x0 || p.x > x1) return; const Y = this.Y(Math.min(p.y, T.hi));
        ctx.beginPath(); ctx.arc(this.X(p.x), Y, 3, 0, 7); ctx.fillStyle = col(p.color || '--s2'); ctx.fill();
      });
      ctx.restore();
      if (!o.strip && o.hlines) drawHlines(ctx, o.hlines, this.Y, P, w, h, T.lo, T.hi);
      this.overlay();
    }
    valuesAt(xv) {
      const o = this.o; if (!o.x.length) return [];
      const i = o.xLabels ? Math.round(xv) : bisect(o.x, xv);
      // a lane whose data doesn't reach this moment (sensors start later than frames, say) shows nothing there
      const far = !o.xLabels && o.x.length > 1 && Math.abs(o.x[i] - xv) > 3 * (o.x[o.x.length - 1] - o.x[0]) / (o.x.length - 1);
      if (o.strip) {
        const st = far ? null : o.strip.states.find(x => x.code === o.strip.values[i]);
        return [{ name: o.strip.name || 'State', color: st ? col(st.color || '--ink-3') : col('--ink-3'), value: st ? st.name : null, unit: '', fmt: v => v, i, text: true }];
      }
      return o.series.filter(s => s.tip !== false).map(s => ({ name: s.name, color: col(s.color), value: far ? null : s.values[i], unit: o.unit, fmt: o.fmtY, i }));
    }
    overlay() {
      const o = this.o, w = this.host.clientWidth, h = o.height || 160; if (!this.P) return;
      const ctx = this.ov.getContext('2d'); const dpr = window.devicePixelRatio || 1; ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
      const P = this.P;
      const sel = this.g && this.g.sel;
      if (sel) {
        const a = Math.max(P.l, this.X(Math.min(sel[0], sel[1]))), z = Math.min(w - P.r, this.X(Math.max(sel[0], sel[1])));
        const fl = (this.g && this.g._flash) || 0;
        ctx.fillStyle = col('--accent'); ctx.globalAlpha = 0.14 + fl * 0.24; ctx.fillRect(a, P.t, z - a, h - P.t - P.b);
        ctx.globalAlpha = Math.min(1, 0.9 + fl * 0.1);
        const bw = fl > 0.05 ? 2 : 1;
        ctx.fillRect(a, P.t, bw, h - P.t - P.b); ctx.fillRect(z - bw, P.t, bw, h - P.t - P.b);
        if (fl > 0.05) { ctx.fillRect(a, P.t, z - a, 2); ctx.fillRect(a, h - P.b - 2, z - a, 2); }
        ctx.globalAlpha = 1;
      }
      if (o.liveBeacon && o.series.length && o.x.length > 1) {
        const s0 = o.series[0], vals = s0.values;
        for (let i = vals.length - 1; i >= 0; i--) {
          if (vals[i] != null && isFinite(vals[i])) {
            const bx = this.X(o.x[i]), by = this.Y(Math.min(vals[i], this.T.hi));
            if (bx >= P.l && bx <= w - P.r) {
              const c = col(s0.color || '--s1');
              ctx.beginPath(); ctx.arc(bx, by, 7.5, 0, 7); ctx.fillStyle = alphaCol(c, 0.24); ctx.fill();
              ctx.beginPath(); ctx.arc(bx, by, 3.6, 0, 7); ctx.fillStyle = c; ctx.fill();
              ctx.lineWidth = 1.8; ctx.strokeStyle = col('--panel'); ctx.stroke();
            }
            break;
          }
        }
      }
      if (this.hover == null) return;
      const xv = this.hover, X = this.X(xv);
      if (X < P.l || X > w - P.r) return;
      ctx.save(); ctx.setLineDash([3, 3]); ctx.strokeStyle = alphaCol('--ink-2', 0.5); ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(Math.round(X) + .5, P.t); ctx.lineTo(Math.round(X) + .5, h - P.b); ctx.stroke(); ctx.restore();
      this.valuesAt(xv).forEach(r => {
        if (r.value == null || !isFinite(r.value)) return;
        const Y = this.Y(Math.min(r.value, this.T.hi));
        ctx.beginPath(); ctx.arc(X, Y, 7, 0, 7); ctx.fillStyle = alphaCol(r.color, 0.22); ctx.fill();
        ctx.beginPath(); ctx.arc(X, Y, 3.6, 0, 7); ctx.fillStyle = r.color; ctx.fill(); ctx.lineWidth = 2; ctx.strokeStyle = col('--panel'); ctx.stroke();
      });
      // MSI Afterburner style: the value under the crosshair written on the graph itself, on every synced lane
      if (o.valueLabels ?? !!(this.g && this.g.onCursor)) this.valueLabels(ctx, xv, X, w, h);
    }
    valueLabels(ctx, xv, X, w, h) {
      const o = this.o, P = this.P, T = this.T;
      const unit = o.unit && o.unit.length <= 5 ? ' ' + o.unit : '';
      const items = o.strip ? this.valuesAt(xv).filter(r => r.value != null).map(r => ({ text: r.value, color: r.color, y: (P.t + h - P.b) / 2 }))
        : this.valuesAt(xv).filter(r => r.value != null && isFinite(r.value)).slice(0, 6).map(r => ({
        text: (o.fmtY ? o.fmtY(r.value) : String(r.value)) + unit, color: r.color,
        y: Math.max(P.t + 9, Math.min(h - P.b - 9, this.Y(Math.min(r.value, T.hi)))) }));
      ctx.font = '600 12px Bahnschrift, "DIN Alternate", "Segoe UI", system-ui, sans-serif';
      ctx.textBaseline = 'middle'; ctx.textAlign = 'left';
      if (items.length) {
        items.sort((a, b) => a.y - b.y);                     // keep the labels of several lines from overlapping
        for (let i = 1; i < items.length; i++) if (items[i].y - items[i - 1].y < 18) items[i].y = items[i - 1].y + 18;
        const over = items[items.length - 1].y - (h - P.b - 9);
        if (over > 0) items.forEach(it => { it.y = Math.max(P.t + 9, it.y - over); });
        const bw = Math.max(...items.map(it => ctx.measureText(it.text).width)) + 14;
        const left = X + 10 + bw > w - P.r ? X - 10 - bw : X + 10;
        items.forEach(it => {
          ctx.fillStyle = col('--panel'); ctx.globalAlpha = .94; rrect(ctx, left, it.y - 9, bw, 18, 5); ctx.fill(); ctx.globalAlpha = 1;
          ctx.strokeStyle = it.color; ctx.lineWidth = 1.5; rrect(ctx, left, it.y - 9, bw, 18, 5); ctx.stroke();
          ctx.fillStyle = col('--ink'); ctx.fillText(it.text, left + 7, it.y + .5);
        });
      }
      const fx = o.fmtHover || o.fmtX;
      if (this.hoverSelf && fx) {                           // the time, under the pointer, on the lane you're on
        const t = fx(xv); ctx.font = FONT;
        const tw = ctx.measureText(t).width + 12, tx = Math.min(w - P.r - tw, Math.max(P.l, X - tw / 2)), ty = h - P.b - 17;
        ctx.fillStyle = col('--ink'); ctx.globalAlpha = .85; rrect(ctx, tx, ty, tw, 15, 4); ctx.fill(); ctx.globalAlpha = 1;
        ctx.fillStyle = col('--panel'); ctx.textAlign = 'center'; ctx.fillText(t, tx + tw / 2, ty + 8);
      }
      ctx.font = FONT;
    }
    showTip(xv) {
      const o = this.o, tip = this.tip; tip.textContent = '';
      if (xv == null || o.tip === false) { tip.style.display = 'none'; return; }
      const vals = this.valuesAt(xv), i = vals.length ? vals[0].i : 0;
      tip.append(el('div', 'h', o.tipLabels ? o.tipLabels[i] : o.xLabels ? o.xLabels[i] : (o.fmtX ? o.fmtX(o.x[i]) : String(o.x[i]))));
      vals.forEach(r => tipRow(tip, r.color, r.value == null ? '–' : (o.fmtY ? o.fmtY(r.value) : r.value) + (o.unit ? ' ' + o.unit : ''), vals.length > 1 ? r.name : null));
      if (o.xLabels) (o.vlines || []).forEach(m => {          // what changed at this point (driver, game version, DLSS...)
        if (!m.label || Math.round(m.x) !== i) return;
        const r = el('div', 'vl'); r.append(el('i'), el('span', null, m.label)); tip.append(r);
      });
      const v0 = vals.find(v => v.value != null);
      placeTip(tip, this.host, this.X(xv), this.wrap.offsetTop + (v0 ? this.Y(Math.min(v0.value, this.T.hi)) : 20));
    }
    pxToX(e) { const r = this.cv.getBoundingClientRect(); return this.Xinv(e.clientX - r.left); }
    snap(xv) { const o = this.o; if (o.xLabels) return Math.max(0, Math.min(o.x.length - 1, Math.round(xv))); const i = bisect(o.x, xv); return o.x[i]; }
    move(e) {
      if (!this.X) return;
      if (this.pan) {
        const w = this.host.clientWidth, plotW = Math.max(1, w - this.P.l - this.P.r);
        const [d0, d1] = this.pan.d, span = d1 - d0;
        const dx = (e.clientX - this.pan.px) / plotW * span;
        const [fx0, fx1] = this.fullDomain();
        let nx0 = d0 - dx, nx1 = d1 - dx;
        if (nx0 < fx0) { nx0 = fx0; nx1 = Math.min(fx1, fx0 + span); }
        if (nx1 > fx1) { nx1 = fx1; nx0 = Math.max(fx0, fx1 - span); }
        this.g.domain = [nx0, nx1];
        this.pan.moved = Math.max(this.pan.moved || 0, Math.abs(e.clientX - this.pan.px));
        if (!this._panRaf) {
          this._panRaf = requestAnimationFrame(() => { this._panRaf = null; groupCharts(this.g).forEach(c => c.draw()); });
        }
        return;
      }
      let xv = this.pxToX(e);
      if (this.drag) { this.g.sel = [this.drag.x, xv]; groupCharts(this.g).forEach(c => c.overlay()); return; }
      xv = this.snap(xv);
      const canPan = this.g && this.g.domain && !this.o.xLabels && (e.shiftKey || this.g.panMode);
      this.cv.style.cursor = canPan ? 'grab' : (this.o.onClick ? 'pointer' : (this.o.brush ? 'col-resize' : 'crosshair'));
      this.cursor(xv);
    }
    cursor(xv) {
      const charts = this.g ? groupCharts(this.g) : [this];
      charts.forEach(c => { c.hover = xv; c.hoverSelf = c === this; c.overlay(); c.showTip(c === this && !(this.g && this.g.onCursor) ? xv : null); });
      if (this.g && this.g.onCursor) this.g.onCursor(xv);
    }
    down(e) {
      if (!this.g) return;
      const wantsPan = this.g.domain && !this.o.xLabels && (e.button === 1 || (e.button === 0 && (e.shiftKey || this.g.panMode)));
      if (wantsPan) {
        e.preventDefault();
        if (this.g._zoomRaf) { cancelAnimationFrame(this.g._zoomRaf); this.g._zoomRaf = null; }
        this.pan = { px: e.clientX, d: [...this.g.domain], moved: 0 };
        this.cv.style.cursor = 'grabbing';
        return;
      }
      if (!this.o.brush || e.button !== 0) return;
      this.drag = { x: this.pxToX(e), px: e.clientX };
    }
    up(e) {
      if (!this.host.isConnected) {      // the page moved on: let go of the window listener and the observer
        window.removeEventListener('pointerup', this._up); this.ro.disconnect(); this.drag = null; this.pan = null; return;
      }
      if (this.pan) {
        const p = this.pan; this.pan = null;
        this.cv.style.cursor = (this.g && this.g.domain && this.g.panMode) ? 'grab' : 'col-resize';
        if (p.moved >= 4 && this.g) {
          this.g.zoomStack.push(p.d);
          if (this.g.zoomStack.length > 30) this.g.zoomStack.shift();
          if (this.g.onZoom) this.g.onZoom(this.g.domain);
        }
        return;
      }
      if (!this.drag) return;
      const d = this.drag; this.drag = null;
      if (Math.abs(e.clientX - d.px) < 6) {
        this.g.sel = null; groupCharts(this.g).forEach(c => c.overlay());
        if (this.g.onSelect) this.g.onSelect(null);
        return;
      }
      const a = Math.min(d.x, this.pxToX(e)), b = Math.max(d.x, this.pxToX(e));
      const [x0, x1] = this.d, lo = Math.max(a, x0), hi = Math.min(b, x1);
      this.g.sel = hi > lo ? [lo, hi] : null;
      groupCharts(this.g).forEach(c => c.overlay());
      if (this.g.onSelect) this.g.onSelect(this.g.sel);
    }
    wheel(e) {
      if (!(this.o.brush || this.o.zoomable) || !this.g || this.o.xLabels || !this.X) return;
      if (!(e.ctrlKey || e.altKey || this.g.wheelZoom)) return;
      e.preventDefault();
      const [x0, x1] = this.domainX();
      const ax = Math.max(x0, Math.min(x1, this.pxToX(e)));
      const factor = e.deltaY > 0 ? 1.25 : 0.8;
      this.zoomBy(factor, ax, true);
    }
    zoomBy(factor, anchor, fromWheel = false) {
      if (!this.g || this.o.xLabels) return;
      const [fx0, fx1] = this.fullDomain(), fspan = fx1 - fx0;
      if (fspan <= 0) return;
      const [x0, x1] = this.domainX(), span = x1 - x0;
      const ax = anchor != null ? Math.max(x0, Math.min(x1, anchor)) : (x0 + x1) / 2;
      const ns = span * factor;
      if (ns >= fspan * 0.99) { this.zoom(null); return; }
      const minSpan = Math.min(fspan, Math.max(fspan * 0.002, this.o.minSpan ?? 0.05));
      const clamped = Math.max(minSpan, ns);
      const frac = span > 0 ? (ax - x0) / span : 0.5;
      let nx0 = ax - frac * clamped, nx1 = nx0 + clamped;
      if (nx0 < fx0) { nx0 = fx0; nx1 = Math.min(fx1, fx0 + clamped); }
      if (nx1 > fx1) { nx1 = fx1; nx0 = Math.max(fx0, fx1 - clamped); }
      const now = Date.now();
      const coalesce = fromWheel && (now - (this.g._wheelTs || 0) < 650);
      if (fromWheel) this.g._wheelTs = now;
      this.zoom([nx0, nx1], { coalesce });
    }
    _tweenDomain(fromD, toD, finalNull) {
      const g = this.g;
      if (!g) return;
      if (g._zoomRaf) { cancelAnimationFrame(g._zoomRaf); g._zoomRaf = null; }
      if (reducedMotion() || !fromD || !toD || (Math.abs(fromD[0] - toD[0]) < 1e-6 && Math.abs(fromD[1] - toD[1]) < 1e-6)) {
        g.domain = finalNull ? null : toD;
        groupCharts(g).forEach(c => { c._animDone = true; c._animP = 1; c.draw(); });
        if (g.onZoom) g.onZoom(g.domain);
        return;
      }
      const t0 = performance.now(), dur = 240;
      const step = (now) => {
        const p = (now - t0) / dur;
        if (p >= 1) {
          g._zoomRaf = null;
          g.domain = finalNull ? null : toD;
          groupCharts(g).forEach(c => { c._animDone = true; c._animP = 1; c.draw(); });
          if (g.onZoom) g.onZoom(g.domain);
          return;
        }
        const e = easeOut3(p);
        g.domain = [fromD[0] + (toD[0] - fromD[0]) * e, fromD[1] + (toD[1] - fromD[1]) * e];
        groupCharts(g).forEach(c => { c._animDone = true; c._animP = 1; c.draw(); });
        g._zoomRaf = requestAnimationFrame(step);
      };
      g._zoomRaf = requestAnimationFrame(step);
    }
    zoom(domain, opts = {}) {
      if (!this.g) return;
      const fromD = this.domainX();
      const full = this.fullDomain();
      if (domain == null) {
        this.g.zoomStack = [];
        this.g.panMode = false;
      } else if (!opts.fromHistory && !opts.coalesce) {
        this.g.zoomStack.push(this.g.domain ? [...this.g.domain] : null);
        if (this.g.zoomStack.length > 30) this.g.zoomStack.shift();
      }
      this.g.sel = null;
      if (this.g.onSelect) this.g.onSelect(null);
      if (opts.coalesce || opts.instant) {
        if (this.g._zoomRaf) { cancelAnimationFrame(this.g._zoomRaf); this.g._zoomRaf = null; }
        this.g.domain = domain;
        groupCharts(this.g).forEach(c => { c._animDone = true; c._animP = 1; c.draw(); });
        if (this.g.onZoom) this.g.onZoom(this.g.domain);
      } else {
        this._tweenDomain(fromD, domain == null ? full : domain, domain == null);
      }
    }
    zoomBack() {
      if (!this.g) return;
      if (!this.g.zoomStack.length) { if (this.g.domain) this.zoom(null); return; }
      const fromD = this.domainX();
      const prev = this.g.zoomStack.pop();
      if (prev == null) this.g.panMode = false;
      this.g.sel = null;
      if (this.g.onSelect) this.g.onSelect(null);
      this._tweenDomain(fromD, prev == null ? this.fullDomain() : prev, prev == null);
    }
  }

  // ---------------------------------------------------------------- bars
  class Bars {
    constructor(host, o) {
      this.host = host; this.o = o; host.classList.add('chart'); host.textContent = '';
      if (o.series && o.series.length > 1) {
        const lg = el('div', 'legend');
        o.series.forEach(s => { const sp = el('span'), k = el('span', 'keyrect'); k.style.background = col(s.color); sp.append(k, document.createTextNode(s.name)); lg.append(sp); });
        host.append(lg);
      }
      this.wrap = el('div'); this.wrap.style.position = 'relative';
      this.cv = el('canvas'); this.tip = el('div', 'tip'); this.wrap.append(this.cv); host.append(this.wrap, this.tip);
      this.hover = null;
      this._animDone = o.animate === false || reducedMotion();
      this._animP = this._animDone ? 1 : 0;
      this._animRaf = null;
      this.cv.addEventListener('pointermove', e => this.move(e));
      this.cv.addEventListener('pointerleave', () => { this.hover = null; this.tip.style.display = 'none'; this.draw(); });
      this.cv.addEventListener('click', () => { if (this.hover != null && o.onClick) o.onClick(this.hover); });
      this.ro = new ResizeObserver(() => { if (!host.isConnected) { this.ro.disconnect(); return; } requestAnimationFrame(() => this.draw()); });
      this.ro.observe(host);
    }
    series() { return this.o.series || [{ name: '', color: this.o.color || '--s1', values: this.o.values }]; }
    draw() {
      const o = this.o, w = this.host.clientWidth, h = o.height || 190; if (!w) return;
      if (!this._animDone && !this._animRaf) {
        const t0 = performance.now(), dur = 440;
        const step = (now) => {
          if (!this.host.isConnected) { this._animRaf = null; return; }
          const p = (now - t0) / dur;
          if (p >= 1) { this._animP = 1; this._animDone = true; this._animRaf = null; this._render(this.host.clientWidth || w, h); return; }
          this._animP = p;
          this._render(this.host.clientWidth || w, h);
          this._animRaf = requestAnimationFrame(step);
        };
        this._animP = 0.01;
        this._render(w, h);
        this._animRaf = requestAnimationFrame(step);
        return;
      }
      this._render(w, h);
    }
    _render(w, h) {
      const o = this.o;
      const ctx = canvas(this.cv, w, h), S = this.series();
      const all = S.flatMap(s => s.values.map(v => v == null ? 0 : v));
      let mn = Math.min(0, ...all), mx = Math.max(0, ...all);
      (o.hlines || []).forEach(hl => {
        if (hl.y == null || !isFinite(hl.y)) return;
        if (hl.includeInScale || (hl.includeIfNear && hl.y <= Math.max(mx, 1) * 1.45)) mx = Math.max(mx, hl.y);
      });
      const span = (mx - mn) || 1;
      let yLo = mn - (mn < 0 ? span * 0.14 : 0), yHi = mx + span * 0.14;
      if (o.yCap != null && mx <= o.yCap) yHi = Math.min(o.yCap, yHi);
      const T = ticks(yLo, yHi, 4);
      if (o.yCap != null && T.hi > o.yCap && mx <= o.yCap) {
        T.hi = o.yCap;
        T.list = T.list.filter(v => v <= o.yCap + 1e-9);
        if (!T.list.includes(o.yCap)) T.list.push(o.yCap);
      }
      const lw = Math.max(24, ...T.list.map(v => ctx.measureText(fmtTick(v, T.step)).width)) + 10;
      const P = { l: lw, r: 6, t: 18, b: o.labels ? 30 : 8 };
      const Y = v => P.t + (h - P.t - P.b) * (1 - (v - T.lo) / ((T.hi - T.lo) || 1));
      ctx.strokeStyle = col('--grid'); ctx.fillStyle = col('--ink-3'); ctx.textAlign = 'right'; ctx.textBaseline = 'middle'; ctx.lineWidth = 1;
      ctx.save(); ctx.setLineDash([2, 3]);
      T.list.forEach(v => { const y = Math.round(Y(v)) + .5; ctx.beginPath(); ctx.moveTo(P.l, y); ctx.lineTo(w - P.r, y); ctx.stroke(); });
      ctx.restore();
      T.list.forEach(v => { const y = Math.round(Y(v)) + .5; ctx.fillText(fmtTick(v, T.step), P.l - 6, y); });
      const n = S[0].values.length, band = (w - P.l - P.r) / n, k = S.length;
      // numeric category labels (voltages): show every few instead of truncating them all
      let every = 1, labelFont = FONT;
      if (o.labels && o.labelStep === 'auto') {
        const lw2 = Math.max(...o.labels.map(l => ctx.measureText(String(l)).width)) + 8;
        every = Math.max(1, Math.ceil(lw2 / band));
      } else if (o.labels) {
        const longest = Math.max(...o.labels.map(l => ctx.measureText(String(l ?? '')).width));
        if (longest > band - 4) {
          ctx.font = FONT_SM;
          const smLongest = Math.max(...o.labels.map(l => ctx.measureText(String(l ?? '')).width));
          if (smLongest <= band - 2 || smLongest < longest) labelFont = FONT_SM;
          ctx.font = FONT;
        }
      }
      const bw = Math.max(2, Math.min(24, (band * 0.72) / k - 2));
      this.geo = { P, band, n };
      const y0 = Y(0);
      for (let i = 0; i < n; i++) {
        const cx = P.l + band * (i + .5);
        if (this.hover === i) {
          ctx.fillStyle = alphaCol('--ink', 0.045);
          rrect(ctx, P.l + band * i + 2, P.t, Math.max(2, band - 4), h - P.t - P.b, 4);
          ctx.fill();
        }
        const barStagger = this._animDone ? 1 : easeOut3((this._animP - (i / Math.max(1, n)) * 0.25) / 0.75);
        S.forEach((s, j) => {
          const raw = s.values[i]; if (raw == null) return; const v = raw * barStagger;
          const x = cx - (k * (bw + 2) - 2) / 2 + j * (bw + 2), y = Y(v), top = Math.min(y, y0), hh = Math.max(1, Math.abs(y0 - y));
          const c = col((o.colors && o.colors[i]) || s.color);
          const grad = ctx.createLinearGradient(0, top, 0, top + hh);
          grad.addColorStop(0, alphaCol(c, this.hover === i ? 1 : 0.96));
          grad.addColorStop(1, alphaCol(c, this.hover === i ? 0.85 : 0.72));
          ctx.fillStyle = grad;
          const r = Math.min(4, hh, bw / 2); ctx.beginPath();
          if (v >= 0) { ctx.moveTo(x, y0); ctx.lineTo(x, top + r); ctx.quadraticCurveTo(x, top, x + r, top); ctx.lineTo(x + bw - r, top); ctx.quadraticCurveTo(x + bw, top, x + bw, top + r); ctx.lineTo(x + bw, y0); }
          else { const bot = top + hh; ctx.moveTo(x, y0); ctx.lineTo(x, bot - r); ctx.quadraticCurveTo(x, bot, x + r, bot); ctx.lineTo(x + bw - r, bot); ctx.quadraticCurveTo(x + bw, bot, x + bw, bot - r); ctx.lineTo(x + bw, y0); }
          ctx.closePath(); ctx.fill();
          if (hh > 4 && bw >= 6) {
            ctx.fillStyle = 'rgba(255,255,255,0.16)';
            ctx.fillRect(x + r * 0.5, v >= 0 ? top : top + hh - 1.5, Math.max(0, bw - r), 1.5);
          }
          if (k === 1 && o.fmt && band > 30 && (o.labelMin == null || Math.abs(raw) >= o.labelMin) && barStagger > 0.7) {
            ctx.fillStyle = this.hover === i ? col('--ink') : col('--ink-2'); ctx.textAlign = 'center'; ctx.textBaseline = raw >= 0 ? 'bottom' : 'top';
            ctx.globalAlpha = Math.min(1, (barStagger - 0.7) / 0.3);
            ctx.fillText(o.fmt(raw), cx, raw >= 0 ? top - 4 : top + hh + 4);
            ctx.globalAlpha = 1;
          }
        });
        if (o.labels) {
          ctx.font = labelFont;
          ctx.fillStyle = this.hover === i ? col('--ink') : col('--ink-3'); ctx.textAlign = 'center'; ctx.textBaseline = 'top';
          let lab = String(o.labels[i] ?? ''); const maxW = band * every + 1;
          if (every > 1) { if (i % every === 0) ctx.fillText(lab, cx, h - P.b + 8); }
          else {
            while (lab.length > 3 && ctx.measureText(lab).width > maxW) lab = lab.slice(0, -2) + '…';
            if (maxW > 12) ctx.fillText(lab, cx, h - P.b + 8);
          }
          ctx.font = FONT;
        }
      }
      ctx.strokeStyle = col('--axis'); ctx.beginPath(); ctx.moveTo(P.l, Math.round(y0) + .5); ctx.lineTo(w - P.r, Math.round(y0) + .5); ctx.stroke();
      if (o.hlines) drawHlines(ctx, o.hlines, Y, P, w, h, T.lo, T.hi);
      if (this.hover != null) {
        const i = this.hover, tip = this.tip; tip.textContent = '';
        tip.append(el('div', 'h', o.tipLabel ? o.tipLabel(i) : String(o.labels ? o.labels[i] : i)));
        S.forEach(s => tipRow(tip, col((o.colors && o.colors[i]) || s.color), s.values[i] == null ? '–' : (o.fmt ? o.fmt(s.values[i]) : s.values[i]) + (o.unit ? ' ' + o.unit : ''), k > 1 ? s.name : null, 'keyrect'));
        placeTip(tip, this.host, P.l + band * (i + .5), this.wrap.offsetTop + Y(Math.max(0, ...S.map(s => s.values[i] || 0))));
      }
    }
    move(e) {
      if (!this.geo) return; const r = this.cv.getBoundingClientRect(); const i = Math.floor((e.clientX - r.left - this.geo.P.l) / this.geo.band);
      const ni = i >= 0 && i < this.geo.n ? i : null; this.cv.style.cursor = this.o.onClick && ni != null ? 'pointer' : 'default';
      if (ni !== this.hover) { this.hover = ni; if (ni == null) this.tip.style.display = 'none'; this.draw(); }
    }
  }

  // ---------------------------------------------------------------- scatter
  class Scatter {
    constructor(host, o) {
      this.host = host; this.o = o; host.classList.add('chart'); host.textContent = '';
      if (o.series.length > 1) {
        const lg = el('div', 'legend');
        o.series.forEach(s => { const sp = el('span'), k = el('span', 'keydot'); k.style.background = col(s.color); sp.append(k, document.createTextNode(s.name)); lg.append(sp); });
        host.append(lg);
      }
      this.wrap = el('div'); this.wrap.style.position = 'relative';
      this.cv = el('canvas'); this.tip = el('div', 'tip'); this.wrap.append(this.cv); host.append(this.wrap, this.tip);
      this.cv.addEventListener('pointermove', e => this.move(e));
      this.cv.addEventListener('pointerleave', () => { this.tip.style.display = 'none'; this.hl = null; this.draw(); });
      new ResizeObserver(() => requestAnimationFrame(() => this.draw())).observe(host);
    }
    draw() {
      const o = this.o, w = this.host.clientWidth, h = o.height || 260; if (!w) return;
      const ctx = canvas(this.cv, w, h);
      const pts = o.series.flatMap(s => s.points); if (!pts.length) return;
      const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
      const XT = ticks(Math.min(...xs), Math.max(...xs), Math.max(3, Math.floor(w / 110))), YT = ticks(Math.min(...ys), Math.max(...ys), 4);
      const lw = Math.max(28, ...YT.list.map(v => ctx.measureText(fmtTick(v, YT.step)).width)) + 10;
      const P = this.P = { l: lw, r: 10, t: 8, b: 34 };
      this.X = v => P.l + (w - P.l - P.r) * (v - XT.lo) / ((XT.hi - XT.lo) || 1);
      this.Y = v => P.t + (h - P.t - P.b) * (1 - (v - YT.lo) / ((YT.hi - YT.lo) || 1));
      ctx.strokeStyle = col('--grid'); ctx.fillStyle = col('--ink-3'); ctx.lineWidth = 1;
      ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
      ctx.save(); ctx.setLineDash([2, 3]);
      YT.list.forEach(v => { const y = Math.round(this.Y(v)) + .5; ctx.beginPath(); ctx.moveTo(P.l, y); ctx.lineTo(w - P.r, y); ctx.stroke(); });
      ctx.restore();
      YT.list.forEach(v => { const y = Math.round(this.Y(v)) + .5; ctx.fillText(fmtTick(v, YT.step), P.l - 6, y); });
      ctx.textAlign = 'center'; ctx.textBaseline = 'top';
      XT.list.forEach(v => { const X = this.X(v); if (X < P.l - 1 || X > w - P.r + 1) return; const t = o.fmtX ? o.fmtX(v) : fmtTick(v, XT.step), tw = ctx.measureText(t).width;
        ctx.fillText(t, Math.min(w - P.r - tw / 2, Math.max(P.l + tw / 2, X)), h - P.b + 5); });
      if (o.xTitle) { ctx.fillStyle = col('--ink-3'); ctx.fillText(o.xTitle, P.l + (w - P.l - P.r) / 2, h - 13); }
      o.series.forEach(s => {
        if (s.marker) {              // crashes and the like: a ringed cross on top of the cloud
          s.points.forEach(p => {
            const X = this.X(p[0]), Y = this.Y(p[1]);
            ctx.beginPath(); ctx.arc(X, Y, 7, 0, 7); ctx.fillStyle = col('--panel'); ctx.globalAlpha = .92; ctx.fill(); ctx.globalAlpha = 1;
            ctx.lineWidth = 2; ctx.strokeStyle = col(s.color); ctx.stroke();
            ctx.beginPath(); ctx.moveTo(X - 3.5, Y - 3.5); ctx.lineTo(X + 3.5, Y + 3.5); ctx.moveTo(X + 3.5, Y - 3.5); ctx.lineTo(X - 3.5, Y + 3.5); ctx.stroke();
          });
          return;
        }
        ctx.fillStyle = col(s.color); ctx.globalAlpha = o.alpha ?? .45;
        s.points.forEach(p => { ctx.beginPath(); ctx.arc(this.X(p[0]), this.Y(p[1]), 2.7, 0, 7); ctx.fill(); });
        ctx.globalAlpha = 1;
      });
      if (this.hl) {
        const [p, s] = this.hl, hx = this.X(p[0]), hy = this.Y(p[1]);
        ctx.save(); ctx.setLineDash([2, 3]); ctx.strokeStyle = alphaCol('--ink-2', 0.35); ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(P.l, Math.round(hy) + .5); ctx.lineTo(w - P.r, Math.round(hy) + .5);
        ctx.moveTo(Math.round(hx) + .5, P.t); ctx.lineTo(Math.round(hx) + .5, h - P.b); ctx.stroke(); ctx.restore();
        ctx.beginPath(); ctx.arc(hx, hy, 8.5, 0, 7); ctx.fillStyle = alphaCol(s.color, 0.22); ctx.fill();
        ctx.beginPath(); ctx.arc(hx, hy, 4.8, 0, 7); ctx.fillStyle = col(s.color); ctx.fill(); ctx.lineWidth = 2; ctx.strokeStyle = col('--panel'); ctx.stroke();
      }
    }
    move(e) {
      if (!this.P) return; const r = this.cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      let best = null, bd = 24 * 24;
      this.o.series.forEach(s => s.points.forEach(p => { const dx = this.X(p[0]) - mx, dy = this.Y(p[1]) - my, d = (dx * dx + dy * dy) * (s.marker ? 0.25 : 1); if (d < bd) { bd = d; best = [p, s]; } }));
      this.hl = best; this.draw();
      const tip = this.tip; tip.textContent = '';
      if (!best) { tip.style.display = 'none'; return; }
      const [p, s] = best, o = this.o;
      if (s.marker && p[2]) tip.append(el('div', 'h', p[2]));
      else if (this.o.series.length > 1) tip.append(el('div', 'h', s.name));
      tipRow(tip, col(s.color), (o.fmtY ? o.fmtY(p[1]) : p[1]) + (o.unitY ? ' ' + o.unitY : ''), null, 'keydot');
      tipRow(tip, 'transparent', (o.fmtX ? o.fmtX(p[0]) : p[0]) + (o.unitX ? ' ' + o.unitX : ''));
      placeTip(tip, this.host, this.X(p[0]), this.wrap.offsetTop + this.Y(p[1]));
    }
  }

  function spark(cv, values, opts = {}) {
    const w = cv.clientWidth || 220, h = cv.clientHeight || 30, ctx = canvas(cv, w, h);
    const v = values.filter(x => x != null && isFinite(x));
    const accent = col(opts.accent || '--accent');
    if (v.length === 1) {
      const mid = Math.round(h / 2) + .5;
      ctx.save(); ctx.setLineDash([3, 4]); ctx.strokeStyle = alphaCol('--spark', 0.45); ctx.lineWidth = 1.2;
      ctx.beginPath(); ctx.moveTo(6, mid); ctx.lineTo(w - 6, mid); ctx.stroke(); ctx.restore();
      ctx.beginPath(); ctx.arc(w - 6, mid, 6, 0, 7); ctx.fillStyle = alphaCol(accent, 0.22); ctx.fill();
      ctx.beginPath(); ctx.arc(w - 6, mid, 3.2, 0, 7); ctx.fillStyle = accent; ctx.fill();
      return;
    }
    if (v.length < 2) return;
    const mn = Math.min(...v), mx = Math.max(...v), pad = (mx - mn) * 0.2 || 1;
    const X = i => 5 + (w - 11) * i / (v.length - 1), Y = x => h - 4 - (h - 9) * (x - mn + pad) / (mx - mn + 2 * pad);
    const g = ctx.createLinearGradient(0, 2, 0, h);
    g.addColorStop(0, alphaCol(accent, 0.2));
    g.addColorStop(1, alphaCol(accent, 0.0));
    ctx.beginPath(); ctx.moveTo(X(0), h);
    v.forEach((x, i) => ctx.lineTo(X(i), Y(x)));
    ctx.lineTo(X(v.length - 1), h); ctx.closePath();
    ctx.fillStyle = g; ctx.fill();
    ctx.strokeStyle = col(opts.color || '--spark'); ctx.lineWidth = 1.65; ctx.lineJoin = 'round'; ctx.lineCap = 'round'; ctx.beginPath();
    v.forEach((x, i) => i ? ctx.lineTo(X(i), Y(x)) : ctx.moveTo(X(i), Y(x))); ctx.stroke();
    const lx = X(v.length - 1), ly = Y(v[v.length - 1]);
    ctx.beginPath(); ctx.arc(lx, ly, 6.2, 0, 7); ctx.fillStyle = alphaCol(accent, 0.25); ctx.fill();
    ctx.beginPath(); ctx.arc(lx, ly, 3.2, 0, 7); ctx.fillStyle = accent; ctx.fill();
  }

  // keyboard navigation for a synced telemetry group: ←/→ step crosshair (Shift = 10x), Home/End, +/- zoom, Backspace step-out, Esc clear
  function bindKeys(groupName, container) {
    const onKey = (e) => {
      if (!container || !container.isConnected) { document.removeEventListener('keydown', onKey); return; }
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (document.querySelector('.modal, .palette')) return;
      const tag = (e.target && e.target.tagName) || '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (e.target && e.target.isContentEditable)) return;
      const g = groups[groupName]; if (!g) return;
      const charts = groupCharts(g).filter(c => c.o.x && c.o.x.length);
      if (!charts.length) return;
      const pri = charts[0];
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        e.preventDefault();
        const xs = pri.o.x, [x0, x1] = pri.domainX();
        const step = e.shiftKey ? 10 : 1;
        let idx;
        if (pri.hover == null) {
          idx = bisect(xs, e.key === 'ArrowRight' ? x0 : x1);
        } else {
          idx = bisect(xs, pri.hover) + (e.key === 'ArrowRight' ? step : -step);
        }
        idx = Math.max(0, Math.min(xs.length - 1, idx));
        const nx = xs[idx];
        if (g.domain && (nx < g.domain[0] || nx > g.domain[1])) {
          const [fx0, fx1] = pri.fullDomain(), span = g.domain[1] - g.domain[0];
          let d0 = nx < g.domain[0] ? nx - span * 0.1 : nx - span * 0.9;
          let d1 = d0 + span;
          if (d0 < fx0) { d0 = fx0; d1 = Math.min(fx1, fx0 + span); }
          if (d1 > fx1) { d1 = fx1; d0 = Math.max(fx0, fx1 - span); }
          g.domain = [d0, d1];
          charts.forEach(c => c.draw());
          if (g.onZoom) g.onZoom(g.domain);
        }
        pri.cursor(nx);
      } else if (e.key === 'Home' || e.key === 'End') {
        if (pri.hover == null && !g.domain) return;
        e.preventDefault();
        const [x0, x1] = pri.domainX();
        pri.cursor(pri.snap(e.key === 'Home' ? x0 : x1));
      } else if (e.key === '+' || e.key === '=') {
        e.preventDefault();
        pri.zoomBy(0.75, pri.hover);
      } else if (e.key === '-' || e.key === '_') {
        if (!g.domain) return;
        e.preventDefault();
        pri.zoomBy(1.33, pri.hover);
      } else if (e.key === 'Backspace') {
        if (!g.domain && !g.zoomStack.length) return;
        e.preventDefault();
        pri.zoomBack();
      } else if (e.key === 'Escape') {
        if (g.sel) {
          g.sel = null; charts.forEach(c => c.overlay());
          if (g.onSelect) g.onSelect(null);
        } else if (pri.hover != null) {
          pri.cursor(null);
        }
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }

  window.Charts = {
    line: (h, o) => new Line(h, o), bars: (h, o) => new Bars(h, o), scatter: (h, o) => new Scatter(h, o), spark,
    group, bindKeys, flash: flashGroup, reset: () => { for (const k in groups) { if (groups[k]._zoomRaf) cancelAnimationFrame(groups[k]._zoomRaf); if (groups[k]._flashRaf) cancelAnimationFrame(groups[k]._flashRaf); delete groups[k]; } }, col, ticks,
  };
})();
