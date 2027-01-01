// Gantt del cronograma: SVG propio, sin librerías. Lee #gantt-data
// ({cut, rows, links}) y dibuja una fila por tarea con su barra programada,
// la línea base debajo, los hitos como rombos, las dependencias (FC, CC, FF, CF)
// y la fecha de corte. Rojo = ruta crítica (dato del Project).
// Dos paneles en un solo desplazamiento (ADR-0064): a la izquierda los nombres en
// HTML (fijos al mover a la derecha), a la derecha el diagrama con la regla de
// fechas fija arriba. Abre centrado en la fecha de corte.
(() => {
  const host = document.querySelector('[data-gantt]');
  const source = document.querySelector('#gantt-data');
  const names = host && host.querySelector('[data-gantt-names]');
  const chart = host && host.querySelector('[data-gantt-chart]');
  if (!host || !source || !names || !chart) return;
  const data = JSON.parse(source.textContent || '{}');
  const rows = data.rows || [];
  if (!rows.length) return;
  const scaleSelect = document.querySelector('[data-gantt-scale]');
  const cutButton = document.querySelector('[data-gantt-cut]');
  const grip = host.querySelector('[data-gantt-grip]');
  const NS = 'http://www.w3.org/2000/svg';
  const DAY = 86400000;
  // Alto de fila y de la regla: el mismo en los nombres (CSS) y en el diagrama.
  const ROW = 44;
  const HEAD = 34;
  // En pantallas angostas la columna de nombres se reduce para que se vean barras.
  const NARROW = host.clientWidth < 640;
  const MIN_NAMES = NARROW ? 140 : 220;
  const STEP = 20;
  let namesWidth = NARROW ? 180 : 360;
  let cutX = null;

  const toTime = (iso) => (iso ? Date.parse(iso + 'T00:00:00Z') : null);
  const el = (tag, attrs, text) => {
    const node = document.createElementNS(NS, tag);
    Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
    if (text) node.textContent = text;
    return node;
  };

  // Columna de nombres: una fila por tarea, sangrada por nivel, en hasta 2 líneas.
  rows.forEach((r) => {
    const name = `${r.wbs} ${r.name}`;
    const row = document.createElement('div');
    row.className = `pj-gantt-row${r.summary ? ' summary' : ''}${r.critical ? ' critical' : ''}`;
    row.style.paddingLeft = `${12 + (Math.max(1, r.level || 1) - 1) * 14}px`;
    row.title = name;
    const text = document.createElement('span');
    text.textContent = name;
    row.appendChild(text);
    names.appendChild(row);
  });

  const maxNames = () => Math.max(MIN_NAMES, Math.round(window.innerWidth * 0.6));
  function setNamesWidth(width) {
    namesWidth = Math.round(Math.min(Math.max(MIN_NAMES, width), maxNames()));
    host.style.setProperty('--gantt-names', `${namesWidth}px`);
    if (grip) {
      grip.setAttribute('aria-valuenow', String(namesWidth));
      grip.setAttribute('aria-valuemin', String(MIN_NAMES));
      grip.setAttribute('aria-valuemax', String(maxNames()));
    }
  }

  function goToCut() {
    if (cutX === null) return;
    host.scrollLeft = Math.max(0, cutX - (host.clientWidth - names.offsetWidth) / 2);
  }

  function draw() {
    chart.textContent = '';
    const pxPerDay = Number(scaleSelect ? scaleSelect.value : 18);
    const times = rows.flatMap((r) => [r.start, r.finish, r.bstart, r.bfinish].map(toTime)).filter((t) => t !== null);
    const cut = toTime(data.cut);
    if (cut !== null) times.push(cut);
    const min = times.reduce((a, b) => (b < a ? b : a), Infinity) - 2 * DAY;
    const max = times.reduce((a, b) => (b > a ? b : a), -Infinity) + 3 * DAY;
    const x = (t) => ((t - min) / DAY) * pxPerDay;
    const width = x(max) + 20;
    const height = rows.length * ROW;

    // Regla de fechas: SVG aparte, fijo arriba al bajar.
    const head = document.createElement('div');
    head.className = 'pj-gantt-head';
    const ruler = el('svg', { width, height: HEAD, 'aria-hidden': 'true' });
    head.appendChild(ruler);
    const svg = el('svg', { width, height, viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': 'Diagrama de Gantt' });

    rows.forEach((r, i) => {
      svg.appendChild(el('line', { x1: 0, x2: width, y1: (i + 1) * ROW - 0.5, y2: (i + 1) * ROW - 0.5, class: 'row' }));
    });

    // Una marca por lunes (o por día 1 en escala mensual).
    const monthly = pxPerDay < 12;
    for (let t = min; t <= max; t += DAY) {
      const d = new Date(t);
      if ((monthly && d.getUTCDate() === 1) || (!monthly && d.getUTCDay() === 1)) {
        svg.appendChild(el('line', { x1: x(t), x2: x(t), y1: 0, y2: height, class: 'grid' }));
        ruler.appendChild(el('line', { x1: x(t), x2: x(t), y1: HEAD - 8, y2: HEAD, class: 'grid' }));
        const label = monthly ? d.toISOString().slice(0, 7) : d.toISOString().slice(5, 10);
        ruler.appendChild(el('text', { x: x(t) + 3, y: HEAD - 12 }, label));
      }
    }

    const index = new Map(rows.map((r, i) => [r.id, i]));
    rows.forEach((r, i) => {
      const y = i * ROW;
      const name = `${r.wbs} ${r.name}`;
      const bs = toTime(r.bstart);
      const bf = toTime(r.bfinish);
      if (bs !== null && bf !== null && !r.milestone) {
        svg.appendChild(el('rect', { x: x(bs), y: y + 27, width: Math.max(2, x(bf + DAY) - x(bs)), height: 4, class: 'baseline' }));
      }
      const s = toTime(r.start);
      const f = toTime(r.finish);
      if (s === null || f === null) return;
      const cls = `${r.summary ? 'summary' : ''} ${r.critical ? 'critical' : ''}`;
      if (r.milestone) {
        const cx = x(f);
        const diamond = el('path', { d: `M${cx} ${y + 13} l7 7 l-7 7 l-7 -7 z`, class: `milestone ${cls}` });
        diamond.appendChild(el('title', {}, `${name}\n${r.finish}`));
        svg.appendChild(diamond);
      } else {
        const bar = el('rect', { x: x(s), y: y + (r.summary ? 17 : 14), width: Math.max(2, x(f + DAY) - x(s)), height: r.summary ? 6 : 11, class: `bar ${cls}` });
        bar.appendChild(el('title', {}, `${name}\n${r.start} → ${r.finish}${r.bfinish ? `\nLínea base: ${r.bstart} → ${r.bfinish}` : ''}`));
        svg.appendChild(bar);
      }
    });

    (data.links || []).forEach((link) => {
      const a = index.get(link.from);
      const b = index.get(link.to);
      if (a === undefined || b === undefined) return;
      const from = rows[a];
      const to = rows[b];
      const kind = ['FS', 'SS', 'FF', 'SF'].includes(link.type) ? link.type : 'FS';
      const fromStart = kind === 'SS' || kind === 'SF';
      const toFinish = kind === 'FF' || kind === 'SF';
      const fromIso = fromStart ? from.start : from.finish;
      const toIso = toFinish ? to.finish : to.start;
      if (!fromIso || !toIso) return;
      // Fin de tarea = fin del último día; comienzo = inicio del primer día.
      const x1 = x(toTime(fromIso) + (fromStart ? 0 : DAY));
      const y1 = a * ROW + 20;
      const x2 = x(toTime(toIso) + (toFinish ? DAY : 0));
      const y2 = b * ROW + 20;
      const mid = toFinish ? Math.max(x1 + 6, x2 + 6) : fromStart ? Math.min(x1 - 6, x2 - 6) : Math.max(x1 + 6, x2 - 6);
      svg.appendChild(el('path', { d: `M${x1} ${y1} H${mid} V${y2} H${x2}`, class: 'link' }));
    });

    cutX = null;
    if (cut !== null) {
      cutX = x(cut + DAY);
      svg.appendChild(el('line', { x1: cutX, x2: cutX, y1: 0, y2: height, class: 'cut' }));
      ruler.appendChild(el('line', { x1: cutX, x2: cutX, y1: HEAD - 8, y2: HEAD, class: 'cut' }));
    }
    chart.appendChild(head);
    chart.appendChild(svg);
    goToCut();
  }

  // Agarradera junto a «Tarea»: arrastrar ensancha la columna de nombres;
  // con el teclado, las flechas la cambian de 20 en 20 px.
  if (grip) {
    grip.addEventListener('pointerdown', (event) => {
      event.preventDefault();
      grip.setPointerCapture(event.pointerId);
      const x0 = event.clientX;
      const w0 = namesWidth;
      const move = (ev) => setNamesWidth(w0 + ev.clientX - x0);
      const stop = () => {
        grip.removeEventListener('pointermove', move);
        grip.removeEventListener('pointerup', stop);
        grip.removeEventListener('pointercancel', stop);
      };
      grip.addEventListener('pointermove', move);
      grip.addEventListener('pointerup', stop);
      grip.addEventListener('pointercancel', stop);
    });
    grip.addEventListener('keydown', (event) => {
      const delta = { ArrowLeft: -STEP, ArrowRight: STEP }[event.key];
      if (delta === undefined) return;
      event.preventDefault();
      setNamesWidth(namesWidth + delta);
    });
  }

  setNamesWidth(namesWidth);
  scaleSelect?.addEventListener('change', draw);
  cutButton?.addEventListener('click', goToCut);
  draw();
})();
