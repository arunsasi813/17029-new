/* The charts more than one screen uses: the balance of OF from month to month, a small line, a ring, and figures that count up. dash_ui.js
   has the others. Everything is drawn once and in half a second; without effects, or when Windows asks for less motion, it is there at once.
   appearance.py adds this file before dash_ui.js. */
(function () {
  'use strict';
  const { node, count, month } = window.ui, NS = 'http://www.w3.org/2000/svg', root = document.documentElement;
  const draw = (tag, props, ...kids) => { const x = document.createElementNS(NS, tag); for (const k in props) if (props[k] != null) x.setAttribute(k, props[k]); x.append(...kids.filter(Boolean)); return x; };
  const svg = d => draw('svg', { viewBox: '0 0 24 24', class: 'module-icon', 'aria-hidden': 'true' }, draw('path', { d }));
  const still = () => root.dataset.effects === 'off' || matchMedia('(prefers-reduced-motion:reduce)').matches;
  const short = n => { const a = Math.abs(n), [d, u] = a >= 1e9 ? [1e9, 'B'] : a >= 1e6 ? [1e6, 'M'] : a >= 1e4 ? [1e3, 'K'] : [1, '']; return (n / d).toLocaleString('en-GB', { maximumFractionDigits: Math.abs(n / d) < 10 && u ? 2 : 1 }) + u; };

  /* Round values for an axis: dict(ticks, bottom, range). whole: only whole numbers. free: zero does not have to be on it. */
  function scale(values, whole = false, free = false, most = 4) {
    let high = Math.max(...values, free ? -Infinity : 0), low = Math.min(...values, free ? Infinity : 0); if (!Number.isFinite(high)) high = low = 0;
    if (free && high === low) { high += Math.abs(high) * 0.05 || 1; low -= Math.abs(low) * 0.05 || 1; }
    const span = high - low || 1, unit = 10 ** Math.floor(Math.log10(span / 3)), step = Math.max(whole ? 1 : 0, [1, 2, whole ? 2 : 2.5, 5, 10, 20, whole ? 20 : 25, 50, 100].map(x => x * unit).find(x => x * most >= span) || 100 * unit);
    const first = Math.floor(low / step), last = Math.max(first + 1, Math.ceil(high / step)), ticks = Array.from({ length: last - first + 1 }, (_, i) => (first + i) * step);
    return { ticks, bottom: ticks[0], range: ticks[ticks.length - 1] - ticks[0] };
  }

  /* The way of a value, without axes. */
  function spark(values, wide = 120, high = 30) {
    if (values.length < 2) return node('span', { class: 'spark' });
    const top = Math.max(...values), low = Math.min(...values), span = top - low || 1, at = values.map((v, i) => [3 + i / (values.length - 1) * (wide - 6), 4 + (top - v) / span * (high - 8)]), [x, y] = at[at.length - 1];
    const line = 'M' + at.map(p => p.map(n => n.toFixed(1)).join(' ')).join('L');
    return draw('svg', { class: 'spark', viewBox: `0 0 ${wide} ${high}`, preserveAspectRatio: 'none', 'aria-hidden': 'true' }, draw('path', { class: 'spark-ground', d: `${line}L${x.toFixed(1)} ${high}L3 ${high}Z` }), draw('path', { class: 'spark-line', d: line, 'vector-effect': 'non-scaling-stroke' }), draw('path', { class: 'spark-end', d: `M${x.toFixed(1)} ${y.toFixed(1)}h.01`, 'vector-effect': 'non-scaling-stroke' }));
  }

  /* A part of a whole as a ring, with text in it. */
  function ring(part, text) {
    const r = 20, around = 2 * Math.PI * r, done = Math.max(0, Math.min(1, part));
    return node('span', { class: 'ring', 'aria-hidden': 'true' }, draw('svg', { viewBox: '0 0 48 48' }, draw('circle', { cx: 24, cy: 24, r }), done ? draw('circle', { class: 'ring-done', cx: 24, cy: 24, r, 'stroke-dasharray': `${(done * around).toFixed(1)} ${around.toFixed(1)}`, style: `--around:${around.toFixed(1)}` }) : null), node('b', { text }));
  }

  /* The balance in OF at the end of each month as a line, and below it how much it moved. total: as movement.table() gives it.
     small: without the captions. click: what a month does, called with its part of total.
     name: what it shows. about: gives the lines [name, text] that are said about a month, for a balance that is not one of OF. */
  function moveChart(total, { small = false, click = null, name = 'Balance in OF by month', about = null } = {}) {
    const box = node('div', { class: 'move-chart' + (small ? ' small' : ''), role: 'group', 'aria-label': name }), tip = node('div', { class: 'month-tip', hidden: true });
    const shown = () => {
      const w = box.clientWidth, h = box.clientHeight; if (w < 80 || h < 80 || !total.length) return;
      const left = 52, right = small ? 14 : 20, names = 20, head = small ? 0 : 20, room = h - names - head * 2 - 14, up = Math.round(room * 0.6), down = room - up, step = (w - left - right) / total.length, mid = i => left + step * (i + 0.5);
      const all = total.map(x => Number(x.closing)), far = Math.max(...all.map(Math.abs)), near = Math.max(...all) - Math.min(...all) < far * 0.35;  // near: from zero every month would look the same
      const a = scale(all, false, near, h > 260 ? 4 : 2), b = scale(total.map(x => Number(x.moved)), false, false, h > 260 ? 3 : 1), ground = near ? null : head + (1 + a.bottom / a.range) * up;
      const yA = v => head + (1 - (v - a.bottom) / a.range) * up, topB = head * 2 + up + 14, yB = v => topB + (1 - (v - b.bottom) / b.range) * down, at = total.map((x, i) => [mid(i), yA(Number(x.closing))]);
      const line = 'M' + at.map(p => p.map(n => n.toFixed(1)).join(' ')).join('L'), wide = Math.min(26, step * 0.56), every = Math.ceil(total.length / Math.max(1, Math.floor((w - left - right) / 52)));
      const axis = (s, y) => s.ticks.flatMap(v => [draw('line', { x1: left, x2: w - right, y1: y(v).toFixed(1), y2: y(v).toFixed(1), class: v ? null : 'zero' }), draw('text', { x: left - 8, y: (y(v) + 3.6).toFixed(1), 'text-anchor': 'end' }, short(v))]);
      const bars = total.map((x, i) => { const v = Number(x.moved), y0 = yB(0), y1 = yB(v), r = Math.min(4, Math.abs(y1 - y0)), l = mid(i) - wide / 2, e = mid(i) + wide / 2, s = v < 0 ? -1 : 1; return v ? draw('path', { class: 'move-bar' + (x.loaded ? ' open' : ''), style: `--from:${y0.toFixed(1)}px`, d: `M${l.toFixed(1)} ${y0.toFixed(1)}V${(y1 + s * r).toFixed(1)}Q${l.toFixed(1)} ${y1.toFixed(1)} ${(l + r).toFixed(1)} ${y1.toFixed(1)}H${(e - r).toFixed(1)}Q${e.toFixed(1)} ${y1.toFixed(1)} ${e.toFixed(1)} ${(y1 + s * r).toFixed(1)}V${y0.toFixed(1)}Z` }) : null; });
      const end = at[at.length - 1], picture = draw('svg', { width: w, height: h, viewBox: `0 0 ${w} ${h}`, 'aria-hidden': 'true' },
        ...(small ? [] : [draw('text', { class: 'caption', x: 0, y: 11 }, 'Balance at the end of the month, AED'), draw('text', { class: 'caption', x: 0, y: topB - 10 }, 'Movement in the month, AED')]),
        ...axis(a, yA), ...axis(b, yB), ground == null ? null : draw('path', { class: 'move-ground', d: `${line}L${end[0].toFixed(1)} ${ground.toFixed(1)}L${at[0][0].toFixed(1)} ${ground.toFixed(1)}Z` }), draw('path', { class: 'move-line', d: line, pathLength: 1 }),
        ...at.map(([x, y], i) => draw('circle', { cx: x.toFixed(1), cy: y.toFixed(1), r: total.length > 18 ? 2.6 : 3.6, class: total[i].loaded ? 'open' : null })), ...bars,
        ...total.map((x, i) => (total.length - 1 - i) % every ? null : draw('text', { x: mid(i).toFixed(1), y: h - 4, 'text-anchor': 'middle' }, new Date(x.month + '-15').toLocaleDateString('en-GB', { month: 'short', year: '2-digit' }))),
        small ? null : draw('text', { class: 'value', x: Math.min(end[0], w - right - 4).toFixed(1), y: (end[1] - 12 < head + 12 ? end[1] + 20 : end[1] - 12).toFixed(1), 'text-anchor': total.length > 1 ? 'end' : 'middle' }, amount(total[total.length - 1].closing)));
      const hits = total.map((x, i) => {
        const words = `${month(x.month)}: moved ${amount(x.moved)}, balance ${amount(x.closing)}`, hit = node(click ? 'button' : 'span', { ...(click ? { type: 'button', onclick: () => click(x) } : { tabindex: '0', role: 'img' }), class: 'move-hit', 'aria-label': words, style: `left:${(left + step * i).toFixed(1)}px;width:${step.toFixed(1)}px` });
        const tell = () => {
          const row = (name, v) => node('div', {}, node('span', { text: name }), node('b', { text: v }));
          if (about) tip.replaceChildren(node('strong', { text: month(x.month) }), ...about(x).map(r => row(...r))); else tip.replaceChildren(node('strong', { text: month(x.month) }), row('Before', amount(x.opening)), Number(x.joined) ? row('Openings added', amount(x.joined)) : '', row('Movement', amount(x.moved)), row('Balance', amount(x.closing)), node('small', { text: x.loaded ? `Balance loaded, not released${x.loaded < x.n ? ` for ${count(x.loaded)} of ${count(x.n)}` : ''}` : x.of > 1 ? `${count(x.n)} of ${count(x.of)} subnominals released` : 'Released' }));
          tip.hidden = false; const l = mid(i), tw = tip.offsetWidth; tip.style.left = (l + 14 + tw > w ? Math.max(0, l - tw - 14) : l + 14) + 'px'; tip.style.top = Math.max(0, Math.min(h - tip.offsetHeight, at[i][1] - tip.offsetHeight / 2)) + 'px';
        }, shut = () => { tip.hidden = true; };
        hit.addEventListener('pointerenter', tell); hit.addEventListener('focus', tell); hit.addEventListener('pointerleave', shut); hit.addEventListener('blur', shut); return hit;
      });
      const held = [...box.querySelectorAll('.move-hit')].indexOf(document.activeElement); box.replaceChildren(picture, ...hits, tip); tip.hidden = true; if (held >= 0) hits[held]?.focus();
    };
    let size = ''; new ResizeObserver(() => { const now = `${box.clientWidth}x${box.clientHeight}`; if (now !== size) { box.classList.toggle('drawn', !!size); size = now; shown(); } }).observe(box);
    return box;
  }

  /* Figures count up to what they are, the first time they are shown. What is read out or copied is right from the start. */
  const seen = new Set();
  function countUp(box) {
    if (still()) return;
    for (const b of box.querySelectorAll('.tile b,.stat b')) {
      const text = b.textContent; if (seen.has(text) || !/^-?[\d,]+(\.\d\d)?$/.test(text)) continue; seen.add(text); if (seen.size > 400) seen.clear();
      const end = Number(text.replace(/,/g, '')), cents = text.includes('.') ? 2 : 0, start = performance.now(), took = 520; b.setAttribute('aria-label', text);
      const go = now => { const t = Math.min(1, (now - start) / took), v = end * (1 - (1 - t) ** 3); b.textContent = t < 1 && b.isConnected ? v.toLocaleString('en-GB', { minimumFractionDigits: cents, maximumFractionDigits: cents }) : text; if (t < 1 && b.isConnected) requestAnimationFrame(go); };
      requestAnimationFrame(go);
    }
  }
  window.charts = { svg, moveChart, spark, ring, scale, short, countUp };
})();
