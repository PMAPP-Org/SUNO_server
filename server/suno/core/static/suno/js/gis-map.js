/* Mapa web de SUNO: teselas de OpenStreetMap y entidades GeoJSON encima.
 *
 * Sin librerías externas, como el resto de la plataforma. Las teselas son
 * imágenes; las entidades se dibujan en un <canvas>, que aguanta capas de
 * miles de polígonos. Solo se piden las teselas visibles: la política de
 * OpenStreetMap no permite descargas masivas. Los puntos que se amontonan se
 * juntan en un círculo con su número, que se abre al tocarlo o al acercar.
 *
 *   const map = SunoMap.create(elemento, { label, onSelect });
 *   map.setLayer('id', { color, features, visible });
 *   map.fit(['id']);
 */
(() => {
  'use strict';

  const TILE = 256;
  const MIN_ZOOM = 3;
  const MAX_ZOOM = 19;
  // Hasta este zoom se agrupan los puntos a menos de CLUSTER píxeles.
  const CLUSTER_ZOOM = 16;
  const CLUSTER = 38;
  const TILE_URL = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
  const START = { lon: -74.2973, lat: 4.5709, zoom: 5 };
  const MAX_LAT = 85.0511;

  // Coordenadas "mundo": 0..1 en los dos ejes (Web Mercator), sin zoom.
  const worldX = (lon) => (lon + 180) / 360;
  const worldY = (lat) => {
    const sin = Math.sin((Math.max(-MAX_LAT, Math.min(MAX_LAT, lat)) * Math.PI) / 180);
    return 0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI);
  };
  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

  const emptyBox = () => [Infinity, Infinity, -Infinity, -Infinity];
  const growBox = (box, x, y) => {
    if (x < box[0]) box[0] = x;
    if (y < box[1]) box[1] = y;
    if (x > box[2]) box[2] = x;
    if (y > box[3]) box[3] = y;
  };

  const project = (positions, box) => {
    const path = new Float64Array(positions.length * 2);
    positions.forEach((position, index) => {
      const x = worldX(position[0]);
      const y = worldY(position[1]);
      path[index * 2] = x;
      path[index * 2 + 1] = y;
      growBox(box, x, y);
    });
    return path;
  };

  // Una entidad lista para dibujar: puntos, líneas y polígonos (cada uno, sus anillos).
  const prepare = (feature) => {
    const { type, coordinates } = feature.geometry || {};
    const shape = { feature, points: [], lines: [], polygons: [], box: emptyBox() };
    const box = shape.box;
    if (type === 'Point') shape.points = [project([coordinates], box)];
    else if (type === 'MultiPoint') shape.points = coordinates.map((p) => project([p], box));
    else if (type === 'LineString') shape.lines = [project(coordinates, box)];
    else if (type === 'MultiLineString') shape.lines = coordinates.map((l) => project(l, box));
    else if (type === 'Polygon') shape.polygons = [coordinates.map((r) => project(r, box))];
    else if (type === 'MultiPolygon') shape.polygons = coordinates.map((p) => p.map((r) => project(r, box)));
    else return null;
    return shape;
  };

  const insideRings = (rings, x, y) => {
    let inside = false;
    rings.forEach((ring) => {
      for (let i = 0, j = ring.length - 2; i < ring.length; j = i, i += 2) {
        if ((ring[i + 1] > y) !== (ring[j + 1] > y)
          && x < ((ring[j] - ring[i]) * (y - ring[i + 1])) / (ring[j + 1] - ring[i + 1]) + ring[i]) inside = !inside;
      }
    });
    return inside;
  };

  const distanceToLine = (path, x, y) => {
    let best = Infinity;
    for (let i = 0; i + 3 < path.length; i += 2) {
      const dx = path[i + 2] - path[i];
      const dy = path[i + 3] - path[i + 1];
      const length = dx * dx + dy * dy;
      const t = length ? clamp(((x - path[i]) * dx + (y - path[i + 1]) * dy) / length, 0, 1) : 0;
      best = Math.min(best, Math.hypot(x - path[i] - t * dx, y - path[i + 1] - t * dy));
    }
    return best;
  };

  const create = (container, { label = 'Mapa', onSelect = () => {}, onMove = () => {}, controls: ownControls = true } = {}) => {
    const layers = new Map();
    const tiles = new Map();
    let center = { x: worldX(START.lon), y: worldY(START.lat) };
    let zoom = START.zoom;
    let selected = null;
    let frame = 0;

    const tileLayer = document.createElement('div');
    tileLayer.className = 'gis-tiles';
    tileLayer.setAttribute('aria-hidden', 'true');
    const canvas = document.createElement('canvas');
    canvas.className = 'gis-canvas';
    canvas.tabIndex = 0;
    canvas.setAttribute('role', 'application');
    canvas.setAttribute('aria-label', `${label}. Flechas para mover, más y menos para acercar o alejar.`);
    const pen = canvas.getContext('2d');

    const controls = document.createElement('div');
    controls.className = 'gis-controls';
    [['+', 'Acercar', 1], ['−', 'Alejar', -1]].forEach(([text, title, step]) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = text;
      button.title = title;
      button.setAttribute('aria-label', title);
      button.addEventListener('click', () => zoomBy(step));
      controls.appendChild(button);
    });
    const credit = document.createElement('a');
    credit.className = 'gis-credit';
    credit.href = 'https://www.openstreetmap.org/copyright';
    credit.target = '_blank';
    credit.rel = 'noopener noreferrer';
    credit.textContent = '© Colaboradores de OpenStreetMap';
    container.append(tileLayer, canvas, ...(ownControls ? [controls] : []), credit);

    const size = () => ({ width: container.clientWidth, height: container.clientHeight });
    const scale = () => TILE * 2 ** zoom;
    const toWorld = (px, py) => {
      const { width, height } = size();
      return { x: center.x + (px - width / 2) / scale(), y: center.y + (py - height / 2) / scale() };
    };

    const drawTiles = (width, height) => {
      const count = 2 ** zoom;
      const left = center.x * scale() - width / 2;
      const top = center.y * scale() - height / 2;
      const wanted = new Set();
      for (let ty = Math.max(0, Math.floor(top / TILE)); ty <= Math.min(count - 1, Math.floor((top + height) / TILE)); ty += 1) {
        for (let tx = Math.floor(left / TILE); tx <= Math.floor((left + width) / TILE); tx += 1) {
          const key = `${zoom}/${tx}/${ty}`;
          wanted.add(key);
          let image = tiles.get(key);
          if (!image) {
            image = document.createElement('img');
            image.alt = '';
            image.width = TILE;
            image.height = TILE;
            image.draggable = false;
            image.referrerPolicy = 'strict-origin-when-cross-origin';
            image.addEventListener('error', () => { image.style.visibility = 'hidden'; });
            image.src = TILE_URL.replace('{z}', zoom).replace('{x}', ((tx % count) + count) % count).replace('{y}', ty);
            tiles.set(key, image);
            tileLayer.appendChild(image);
          }
          image.style.transform = `translate(${Math.round(tx * TILE - left)}px, ${Math.round(ty * TILE - top)}px)`;
        }
      }
      tiles.forEach((image, key) => {
        if (!wanted.has(key)) { image.remove(); tiles.delete(key); }
      });
    };

    const shown = (layer, shape) => !layer.only || layer.only.has(shape.feature);
    const isPoint = (shape) => shape.points.length === 1 && !shape.lines.length && !shape.polygons.length;
    // Los puntos de una capa, juntando los cercanos. Se recalcula al cambiar el zoom.
    const clustersOf = (layer) => {
      if (layer.clusters?.zoom === zoom) return layer.clusters.items;
      const items = [];
      const cells = new Map();
      const reach = CLUSTER / scale();
      layer.shapes.forEach((shape) => {
        if (!isPoint(shape) || !shown(layer, shape)) return;
        const [x, y] = shape.points[0];
        const cx = Math.floor(x / reach);
        const cy = Math.floor(y / reach);
        let group = null;
        if (zoom <= CLUSTER_ZOOM) {
          for (let i = cx - 1; i <= cx + 1 && !group; i += 1) {
            for (let j = cy - 1; j <= cy + 1 && !group; j += 1) {
              group = cells.get(`${i}/${j}`)?.find((g) => Math.hypot(g.x - x, g.y - y) <= reach) || null;
            }
          }
        }
        if (group) { group.shapes.push(shape); return; }
        group = { x, y, shapes: [shape] };
        items.push(group);
        const key = `${cx}/${cy}`;
        if (cells.has(key)) cells.get(key).push(group); else cells.set(key, [group]);
      });
      layer.clusters = { zoom, items };
      return items;
    };
    const drawDot = (x, y, radius) => {
      pen.beginPath();
      pen.arc(x, y, radius, 0, Math.PI * 2);
      pen.fill();
      pen.strokeStyle = '#fff';
      pen.lineWidth = 2;
      pen.stroke();
    };

    const drawShapes = (width, height) => {
      const ratio = window.devicePixelRatio || 1;
      if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
        canvas.width = Math.round(width * ratio);
        canvas.height = Math.round(height * ratio);
      }
      pen.setTransform(ratio, 0, 0, ratio, 0, 0);
      pen.clearRect(0, 0, width, height);
      pen.lineJoin = 'round';
      const k = scale();
      const dx = width / 2 - center.x * k;
      const dy = height / 2 - center.y * k;
      const margin = 14 / k;
      const low = toWorld(0, 0);
      const high = toWorld(width, height);
      const trace = (path) => {
        for (let i = 0; i < path.length; i += 2) {
          const x = path[i] * k + dx;
          const y = path[i + 1] * k + dy;
          if (i) pen.lineTo(x, y); else pen.moveTo(x, y);
        }
      };
      layers.forEach((layer) => {
        if (!layer.visible) return;
        layer.shapes.forEach((shape) => {
          const [x0, y0, x1, y1] = shape.box;
          if (!shown(layer, shape) || x1 < low.x - margin || x0 > high.x + margin || y1 < low.y - margin || y0 > high.y + margin) return;
          const active = selected?.shape === shape;
          pen.strokeStyle = layer.color;
          pen.fillStyle = layer.color;
          pen.lineWidth = active ? 5 : 2.5;
          shape.polygons.forEach((rings) => {
            pen.beginPath();
            rings.forEach((ring) => { trace(ring); pen.closePath(); });
            pen.globalAlpha = active ? 0.4 : 0.2;
            pen.fill('evenodd');
            pen.globalAlpha = 1;
            pen.stroke();
          });
          shape.lines.forEach((line) => { pen.beginPath(); trace(line); pen.stroke(); });
          if (!isPoint(shape)) shape.points.forEach((point) => drawDot(point[0] * k + dx, point[1] * k + dy, active ? 9 : 6));
        });
      });
      // Los puntos van al final, encima de las líneas y áreas de todas las capas.
      layers.forEach((layer) => {
        if (!layer.visible) return;
        pen.fillStyle = layer.color;
        clustersOf(layer).forEach(({ x, y, shapes }) => {
          if (x < low.x - margin || x > high.x + margin || y < low.y - margin || y > high.y + margin) return;
          const count = shapes.length;
          const px = x * k + dx;
          const py = y * k + dy;
          if (count === 1) { drawDot(px, py, selected?.shape === shapes[0] ? 10 : 7); return; }
          drawDot(px, py, count < 10 ? 14 : count < 100 ? 17 : 21);
          pen.fillStyle = '#fff';
          pen.font = '600 12px "Segoe UI", Inter, sans-serif';
          pen.textAlign = 'center';
          pen.textBaseline = 'middle';
          pen.fillText(count, px, py + 0.5);
          pen.fillStyle = layer.color;
        });
      });
    };

    const render = () => {
      frame = 0;
      const { width, height } = size();
      if (!width || !height) return;
      drawTiles(width, height);
      drawShapes(width, height);
      // Metros por píxel en el centro, para la escala.
      const lat = Math.atan(Math.sinh(Math.PI * (1 - 2 * center.y)));
      onMove({ zoom, metersPerPixel: (40075016.686 * Math.cos(lat)) / scale() });
    };
    const refresh = () => { if (!frame) frame = window.requestAnimationFrame(render); };

    const moveTo = (x, y) => {
      center = { x: ((x % 1) + 1) % 1, y: clamp(y, 0, 1) };
      refresh();
    };
    // Acercar o alejar dejando quieto el punto (px, py) de la pantalla.
    function zoomBy(step, px = size().width / 2, py = size().height / 2) {
      const next = clamp(zoom + step, MIN_ZOOM, MAX_ZOOM);
      if (next === zoom) return;
      const anchor = toWorld(px, py);
      zoom = next;
      const { width, height } = size();
      moveTo(anchor.x - (px - width / 2) / scale(), anchor.y - (py - height / 2) / scale());
    }

    const pick = (px, py) => {
      const { x, y } = toWorld(px, py);
      const reach = 11 / scale();
      const order = [...layers.entries()].reverse().filter(([, layer]) => layer.visible);
      const near = (shape) => x >= shape.box[0] - reach && x <= shape.box[2] + reach && y >= shape.box[1] - reach && y <= shape.box[3] + reach;
      // Primero lo más difícil de acertar: puntos, luego líneas, luego áreas.
      for (const [id, layer] of order) {
        const group = clustersOf(layer).find((g) => Math.hypot(g.x - x, g.y - y) <= (g.shapes.length > 1 ? 17 : 11) / scale());
        if (group?.shapes.length === 1) return { id, shape: group.shapes[0], feature: group.shapes[0].feature };
        if (group) return { id, group };
      }
      const tests = [
        (shape) => !isPoint(shape) && shape.points.some((p) => Math.hypot(p[0] - x, p[1] - y) <= reach),
        (shape) => shape.lines.some((line) => distanceToLine(line, x, y) <= reach),
        (shape) => shape.polygons.some((rings) => insideRings(rings, x, y)),
      ];
      for (const test of tests) {
        for (const [id, layer] of order) {
          for (let i = layer.shapes.length - 1; i >= 0; i -= 1) {
            const shape = layer.shapes[i];
            if (shown(layer, shape) && near(shape) && test(shape)) return { id, shape, feature: shape.feature };
          }
        }
      }
      return null;
    };

    // Espacio que tapan los paneles: lo encuadrado queda en la parte visible.
    let padding = { left: 0, right: 0, bottom: 0 };
    const fitBox = (box, maxZoom = 17, minZoom = MIN_ZOOM) => {
      const { width, height } = size();
      const free = { width: width - padding.left - padding.right - 90, height: height - padding.bottom - 90 };
      zoom = MIN_ZOOM;
      while (zoom < maxZoom
        && (zoom < minZoom
          || ((box[2] - box[0]) * scale() * 2 <= free.width && (box[3] - box[1]) * scale() * 2 <= free.height))) zoom += 1;
      moveTo(
        (box[0] + box[2]) / 2 + (padding.right - padding.left) / 2 / scale(),
        (box[1] + box[3]) / 2 + padding.bottom / 2 / scale(),
      );
    };

    // --- Puntero: arrastrar, pellizcar y tocar ------------------------------
    const pointers = new Map();
    let moved = false;
    let pinch = 0;
    const local = (event) => {
      const rect = canvas.getBoundingClientRect();
      return { x: event.clientX - rect.left, y: event.clientY - rect.top };
    };
    const spread = () => {
      const [a, b] = [...pointers.values()];
      return { distance: Math.hypot(a.x - b.x, a.y - b.y), x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
    };
    canvas.addEventListener('pointerdown', (event) => {
      if (event.button > 0) return;
      canvas.setPointerCapture(event.pointerId);
      if (!pointers.size) moved = false;
      pointers.set(event.pointerId, { ...local(event), startX: event.clientX, startY: event.clientY });
      if (pointers.size === 2) { pinch = spread().distance; moved = true; }
    });
    canvas.addEventListener('pointermove', (event) => {
      const last = pointers.get(event.pointerId);
      if (!last) return;
      const now = local(event);
      if (Math.hypot(event.clientX - last.startX, event.clientY - last.startY) > 5) moved = true;
      if (moved) {
        const share = pointers.size;
        moveTo(center.x - (now.x - last.x) / share / scale(), center.y - (now.y - last.y) / share / scale());
        last.x = now.x;
        last.y = now.y;
      }
      if (pointers.size === 2) {
        const { distance, x, y } = spread();
        if (distance > pinch * 1.6) { zoomBy(1, x, y); pinch = distance; }
        else if (distance < pinch / 1.6) { zoomBy(-1, x, y); pinch = distance; }
      }
    });
    const release = (event) => {
      if (!pointers.delete(event.pointerId) || event.type === 'pointercancel' || moved || pointers.size) return;
      const at = local(event);
      const hit = pick(at.x, at.y);
      if (hit?.group) {
        const box = emptyBox();
        hit.group.shapes.forEach((shape) => growBox(box, shape.box[0], shape.box[1]));
        fitBox(box, Math.min(MAX_ZOOM, Math.max(zoom + 1, CLUSTER_ZOOM + 1)), zoom + 1);
        return;
      }
      selected = hit;
      onSelect(selected);
      refresh();
    };
    canvas.addEventListener('pointerup', release);
    canvas.addEventListener('pointercancel', release);

    let wheel = 0;
    canvas.addEventListener('wheel', (event) => {
      event.preventDefault();
      wheel += event.deltaMode ? event.deltaY * 40 : event.deltaY;
      if (Math.abs(wheel) < 60) return;
      const at = local(event);
      zoomBy(wheel < 0 ? 1 : -1, at.x, at.y);
      wheel = 0;
    }, { passive: false });

    canvas.addEventListener('keydown', (event) => {
      const step = 80 / scale();
      const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
      if (moves[event.key]) moveTo(center.x + moves[event.key][0], center.y + moves[event.key][1]);
      else if (event.key === '+' || event.key === '=') zoomBy(1);
      else if (event.key === '-') zoomBy(-1);
      else return;
      event.preventDefault();
    });

    new ResizeObserver(refresh).observe(container);
    refresh();

    return {
      setLayer(id, { color, features, visible = true }) {
        const shapes = [];
        features.forEach((feature) => {
          const shape = prepare(feature);
          if (shape) shapes.push(shape);
        });
        layers.set(id, { color, shapes, visible });
        refresh();
      },
      hasLayer: (id) => layers.has(id),
      setVisible(id, visible) {
        const layer = layers.get(id);
        if (layer) layer.visible = visible;
        if (!visible && selected?.id === id) { selected = null; onSelect(null); }
        refresh();
      },
      zoomBy: (step) => zoomBy(step),
      setPadding(next) { padding = { left: 0, right: 0, bottom: 0, ...next }; },
      /** Deja a la vista solo `features` (un Set), o todas con `null`. */
      filter(id, features) {
        const layer = layers.get(id);
        if (!layer) return;
        layer.only = features;
        layer.clusters = null;
        refresh();
      },
      /** Acerca y resalta una entidad, como si se hubiera tocado. */
      focus(id, feature) {
        const shape = layers.get(id)?.shapes.find((s) => s.feature === feature);
        if (!shape) return;
        selected = { id, shape, feature };
        fitBox(shape.box, CLUSTER_ZOOM + 1);
        onSelect(selected);
      },
      clearSelection() { selected = null; refresh(); },
      /** Encuadra las capas indicadas. `false` si no tienen nada que mostrar. */
      fit(ids) {
        const box = emptyBox();
        ids.forEach((id) => layers.get(id)?.shapes.forEach((shape) => {
          growBox(box, shape.box[0], shape.box[1]);
          growBox(box, shape.box[2], shape.box[3]);
        }));
        const { width, height } = size();
        if (box[0] === Infinity || !width || !height) return false;
        fitBox(box);
        return true;
      },
    };
  };

  window.SunoMap = { create };
})();
