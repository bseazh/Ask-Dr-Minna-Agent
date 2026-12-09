/* Architecture-diagram helper.
 * Boxes are ordinary positioned elements with an id. Arrows connect box sides with
 * orthogonal polylines drawn in one SVG overlay; sequence charts are generated from
 * a participant list and a step list. Static pages only: no behaviour after layout. */
(function () {
  const NS = 'http://www.w3.org/2000/svg';
  const DIR = { right: [1, 0], left: [-1, 0], top: [0, -1], bottom: [0, 1] };
  let svg;
  let canvas;

  function rel(id) {
    const el = document.getElementById(id);
    if (!el) throw new Error('missing #' + id);
    const r = el.getBoundingClientRect();
    const c = canvas.getBoundingClientRect();
    return { x: r.left - c.left, y: r.top - c.top, w: r.width, h: r.height };
  }

  function port(spec) {
    const r = rel(spec.id);
    const t = spec.t == null ? 0.5 : spec.t;
    switch (spec.side || 'right') {
      case 'top': return [r.x + r.w * t, r.y];
      case 'bottom': return [r.x + r.w * t, r.y + r.h];
      case 'left': return [r.x, r.y + r.h * t];
      default: return [r.x + r.w, r.y + r.h * t];
    }
  }

  function node(name, attrs, parent) {
    const n = document.createElementNS(NS, name);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    (parent || svg).appendChild(n);
    return n;
  }

  function route(p0, d0, via, p1) {
    const raw = via && via.length ? [p0].concat(via, [p1]) : [p0, p1];
    const out = [raw[0]];
    for (let i = 1; i < raw.length; i++) {
      const a = out[out.length - 1];
      const b = raw[i];
      if (a[0] !== b[0] && a[1] !== b[1]) {
        const prev = out.length > 1 ? out[out.length - 2] : null;
        const horizontal = prev ? prev[1] === a[1] : d0[1] === 0;
        out.push(horizontal ? [b[0], a[1]] : [a[0], b[1]]);
      }
      out.push(b);
    }
    return out.filter((p, i) => i === 0 || p[0] !== out[i - 1][0] || p[1] !== out[i - 1][1]);
  }

  function text(x, y, str, cls, anchor, g) {
    const t = node('text', { x: x, y: y, class: cls, 'text-anchor': anchor || 'middle' }, g);
    t.textContent = str;
    return t;
  }

  function head(g, tone) {
    node('path', { d: 'M0 0 L10 5 L0 10 z', fill: 'var(--' + tone + ')' }, g);
  }

  function drawPolyline(pts, tone, dash, arrowEnd) {
    const g = node('g', { class: 'wire' });
    let last = pts[pts.length - 1];
    if (arrowEnd) {
      const prev = pts[pts.length - 2];
      const dx = last[0] - prev[0];
      const dy = last[1] - prev[1];
      const len = Math.hypot(dx, dy) || 1;
      last = [last[0] - (dx / len) * 9, last[1] - (dy / len) * 9];
    }
    const drawn = pts.slice(0, -1).concat([last]);
    const d = drawn.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
    const path = node('path', { d: d, class: 'wire-line ' + tone + (dash ? ' dash' : '') }, g);
    if (arrowEnd) {
      // Marker colours cannot follow a CSS variable reliably across engines, so the
      // head is a short named colour per tone.
      const colors = { ink: '#3b4650', accent: '#b5542d', muted: '#7b8590' };
      const c = colors[tone] || colors.ink;
      const a = drawn[drawn.length - 2];
      const ux = (last[0] - a[0]);
      const uy = (last[1] - a[1]);
      const ul = Math.hypot(ux, uy) || 1;
      const ex = last[0] + (ux / ul) * 9;
      const ey = last[1] + (uy / ul) * 9;
      const px = -uy / ul;
      const py = ux / ul;
      node('path', {
        d: 'M' + ex + ' ' + ey + ' L' + (last[0] + px * 5.5) + ' ' + (last[1] + py * 5.5) +
          ' L' + (last[0] - px * 5.5) + ' ' + (last[1] - py * 5.5) + ' z',
        fill: c,
      }, g);
    }
    return g;
  }

  function longestMid(pts) {
    let best = 0;
    let bestLen = -1;
    for (let i = 1; i < pts.length; i++) {
      const len = Math.abs(pts[i][0] - pts[i - 1][0]) + Math.abs(pts[i][1] - pts[i - 1][1]);
      if (len > bestLen) { bestLen = len; best = i; }
    }
    return [(pts[best][0] + pts[best - 1][0]) / 2, (pts[best][1] + pts[best - 1][1]) / 2];
  }

  function labels(g, at, lines, subs, anchor, shift) {
    const a = anchor || 'middle';
    const l = [].concat(lines || []);
    const s = [].concat(subs || []);
    const dy = shift || 0;
    const gap = l.length && s.length ? 4 : 0;
    const top = at[1] + dy - (s.length * 19 + gap);
    l.forEach((str, k) => text(at[0] + (a === 'start' ? 8 : 0), top - ((l.length - 1 - k) * 21) + 5, str, 'wire-label', a, g));
    s.forEach((str, k) => text(at[0] + (a === 'start' ? 8 : 0), top + 17 + k * 19, str, 'wire-sub', a, g));
  }

  /* Sequence labels: caption lines sit above the arrow, detail lines below it. */
  function seqLabels(g, x, yy, label, sub, anchor) {
    const a = anchor || 'middle';
    const dx = a === 'start' ? 8 : 0;
    const l = [].concat(label || []);
    const s = [].concat(sub || []);
    l.forEach((str, k) => text(x + dx, yy - 10 - (l.length - 1 - k) * 22, str, 'wire-label', a, g));
    s.forEach((str, k) => text(x + dx, yy + 25 + k * 20, str, 'wire-sub', a, g));
  }

  /* arrow({id, side, t}, {id, side, t}, { via: [[x,y],...], label, sub, tone, dash, at, anchor, shift, dot, noHead }) */
  function arrow(a, b, opt) {
    opt = opt || {};
    const tone = opt.tone || 'ink';
    const p0 = port(a);
    const p1 = port(b);
    const pts = route(p0, DIR[a.side || 'right'], opt.via, p1);
    const g = drawPolyline(pts, tone, opt.dash, !opt.noHead);
    if (opt.dot) node('circle', { cx: p0[0], cy: p0[1], r: 4, fill: 'var(--' + tone + ')' }, g);
    if (opt.label || opt.sub) {
      const at = opt.at || longestMid(pts);
      labels(g, at, opt.label, opt.sub, opt.anchor, opt.shift);
    }
    return g;
  }

  /* sequence(rootId, { participants, steps, colW, left, top, headH })
   * step: { from, to, label, sub, dash, tone, h } | { band } | { at, note, w, h } */
  function sequence(rootId, cfg) {
    const root = document.getElementById(rootId);
    const colW = cfg.colW;
    const left = cfg.left;
    const W = left * 2 + colW * cfg.participants.length;
    const cx = (i) => left + colW * i + colW / 2;
    let y = cfg.top;
    const heads = document.createElement('div');
    cfg.participants.forEach((p, i) => {
      const d = document.createElement('div');
      d.className = 'seq-head ' + (p.kind || '');
      d.style.left = (cx(i) - colW / 2 + 8) + 'px';
      d.style.top = y + 'px';
      d.style.width = (colW - 16) + 'px';
      d.innerHTML = '<div class="seq-name">' + p.name + '</div>' + (p.sub ? '<div class="seq-sub">' + p.sub + '</div>' : '');
      heads.appendChild(d);
    });
    root.appendChild(heads);
    y += (cfg.headH || 58) + 22;
    const lifeTop = y - 14;
    const wires = node('g', { class: 'seq-wires' });
    cfg.steps.forEach((s) => {
      let h = s.h || 0;
      if (!s.band && s.note == null) {
        const n = [].concat(s.label || []).length;
        const m = [].concat(s.sub || []).length;
        h = Math.max(h, 22 * n + 34 + 20 * Math.max(0, m - 1) + 26, 58);
      }
      h = Math.max(h, s.band ? 44 : 52);
      const yy = y + (s.band ? h / 2 : 14) + (s.band ? 0 : (h - 14) / 2);
      if (s.band) {
        const b = document.createElement('div');
        b.className = 'seq-band';
        b.style.left = left + 'px';
        b.style.top = (y + 4) + 'px';
        b.style.width = (W - left * 2) + 'px';
        b.textContent = s.band;
        root.appendChild(b);
        y += h;
        return;
      }
      if (s.note != null) {
        const w = s.w || colW - 12;
        const d = document.createElement('div');
        d.className = 'seq-note';
        d.style.left = (cx(s.at) - w / 2) + 'px';
        d.style.top = (y + 4) + 'px';
        d.style.width = w + 'px';
        d.innerHTML = s.note;
        root.appendChild(d);
        y += h;
        return;
      }
      const x1 = cx(s.from);
      const x2 = cx(s.to);
      const tone = s.tone || 'ink';
      let mx = (x1 + x2) / 2;
      let anchor = 'middle';
      const g = node('g', { class: 'wire' }, wires);
      if (s.from === s.to) {
        const off = s.loop || 54;
        const topY = yy - 11;
        drawPolyline([[x1, topY], [x1 + off, topY], [x1 + off, yy + 11], [x1 + 2, yy + 11]], tone, s.dash, true);
        node('circle', { cx: x1, cy: topY, r: 4, fill: 'var(--' + tone + ')' }, g);
        mx = x1 + off + 8;
        anchor = 'start';
      } else {
        const a = x2 > x1 ? [x1 + 3, x2 - 2] : [x1 - 3, x2 + 2];
        drawPolyline([[a[0], yy], [a[1], yy]], tone, s.dash, true);
        node('circle', { cx: a[0], cy: yy, r: 4, fill: 'var(--' + tone + ')' }, g);
      }
      if (s.label || s.sub) seqLabels(g, mx, yy, s.label, s.sub, anchor);
      y += h;
    });
    node('path', { d: 'M' + left + ' ' + (lifeTop - 6) + ' L' + (W - left) + ' ' + (lifeTop - 6), class: 'seq-rule' }, wires);
    cfg.participants.forEach((p, i) => {
      node('path', { d: 'M' + cx(i) + ' ' + lifeTop + ' L' + cx(i) + ' ' + (y - 8), class: 'lifeline ' + (p.kind || '') }, wires);
    });
    svg.appendChild(wires);
    return { width: W, bottom: y };
  }

  function fit() {
    const w = canvas.scrollWidth;
    const h = canvas.scrollHeight;
    svg.setAttribute('width', w);
    svg.setAttribute('height', h);
    svg.setAttribute('viewBox', '0 0 ' + w + ' ' + h);
  }

  window.Diagram = {
    init() {
      canvas = document.getElementById('canvas');
      svg = document.getElementById('wires');
    },
    arrow,
    sequence,
    fit,
  };
})();
