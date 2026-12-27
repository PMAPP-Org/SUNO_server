/* Página "Mapa y capas": panel de capas ↔ mapa. */
(() => {
  'use strict';

  const readJson = (id) => JSON.parse(document.getElementById(id)?.textContent || 'null');

  // --- Mapa y panel de capas ---------------------------------------------------
  const page = document.querySelector('[data-map-page]');
  const config = readJson('map-layers');
  if (page && config && window.SunoMap) {
    const MAX_ITEMS = 200;
    const find = (selector, root = page) => root.querySelector(selector);
    const all = (selector, root = page) => [...root.querySelectorAll(selector)];
    const styles = getComputedStyle(document.documentElement);
    const colors = ['--chart-red', '--chart-petrol', '--chart-amber', '--suno-green', '--suno-topo-major', '--chart-graphite']
      .map((name) => styles.getPropertyValue(name).trim());
    const dates = new Intl.DateTimeFormat('es-CO', { dateStyle: 'medium', timeStyle: 'short' });
    const number = new Intl.NumberFormat('es-CO');
    const fold = (text) => String(text).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
    const icons = page.dataset.icons;
    const setIcon = (button, name) => button.querySelector('use').setAttribute('href', `${icons}#${name}`);

    const browser = find('[data-panel="layers"]');
    const importer = find('[data-panel="import"]');
    const detail = find('[data-panel="detail"]');
    const narrow = window.matchMedia('(max-width: 760px)');

    // --- Datos: todo entra con `textContent`, viene de archivos y de campo ---
    const describe = (layer, properties) => {
      if (layer.kind !== 'form') {
        return Object.entries(properties || {})
          .filter(([, value]) => value !== null && value !== '')
          .slice(0, 40)
          .map(([key, value]) => [key, typeof value === 'object' ? JSON.stringify(value) : String(value)]);
      }
      return [...properties.values, ['Registrado por', properties.author], ['Fecha', dates.format(new Date(properties.captured_at))]];
    };
    const titleOf = (layer, feature, index) => {
      const properties = feature.properties || {};
      if (layer.kind === 'form') {
        if (properties.title) return properties.title;
        const first = properties.values.find(([, text]) => text && text !== 'Adjunta');
        return first ? first[1] : dates.format(new Date(properties.captured_at));
      }
      const key = Object.keys(properties).find((name) => ['nombre', 'name', 'codigo', 'id'].includes(fold(name)) && properties[name]);
      return key ? String(properties[key]) : `Elemento ${index + 1}`;
    };

    const map = window.SunoMap.create(find('[data-gis-map]'), {
      label: 'Mapa de capas y registros',
      controls: false,
      onSelect: (hit) => {
        detail.hidden = !hit;
        if (!hit) return;
        if (importer) importer.hidden = true;
        syncButtons();
        const layer = layers.get(hit.id);
        const item = layer.items.find((entry) => entry.feature === hit.feature);
        detail.style.setProperty('--layer-color', layer.color);
        find('[data-feature-title]').textContent = item.title;
        find('[data-feature-layer]').textContent = layer.name;
        const rows = describe(layer, hit.feature.properties).map(([key, value]) => {
          const row = document.createElement('div');
          const term = document.createElement('dt');
          const text = document.createElement('dd');
          term.textContent = key;
          text.textContent = value;
          row.append(term, text);
          return row;
        });
        find('[data-feature-values]').replaceChildren(...rows);
        find('[data-feature-empty]').hidden = rows.length > 0;
      },
      onMove: ({ metersPerPixel }) => {
        const top = metersPerPixel * 110;
        const power = 10 ** Math.floor(Math.log10(top));
        const meters = [5, 2, 1].map((step) => step * power).find((value) => value <= top);
        const scale = find('[data-map-scale]');
        scale.style.width = `${Math.round(meters / metersPerPixel)}px`;
        scale.textContent = meters >= 1000 ? `${number.format(meters / 1000)} km` : `${meters} m`;
      },
    });

    // --- Capas ----------------------------------------------------------------
    const layers = new Map(config.map((layer) => [layer.id, {
      ...layer, color: colors[layer.color], row: find(`[data-layer="${layer.id}"]`), items: null, on: false, loading: null,
    }]));
    let query = '';

    const load = (layer) => {
      if (layer.items) return Promise.resolve();
      if (!layer.loading) {
        const status = find('[data-layer-status]', layer.row);
        status.textContent = 'Cargando…';
        layer.loading = fetch(layer.url, { credentials: 'same-origin' })
          .then((response) => { if (!response.ok) throw new Error(String(response.status)); return response.json(); })
          .then((data) => {
            const features = data.features.filter((feature) => feature.geometry);
            layer.items = features.map((feature, index) => {
              const title = titleOf(layer, feature, index);
              return { feature, title, search: fold([title, ...describe(layer, feature.properties).flat()].join(' ')) };
            });
            map.setLayer(layer.id, { color: layer.color, features, visible: layer.on });
            find('[data-layer-count]', layer.row).textContent = number.format(features.length);
            status.textContent = data.truncated ? 'Solo los 5.000 registros más recientes.'
              : features.length ? '' : 'Aún no hay nada marcado.';
            applySearch(layer);
          })
          .catch(() => {
            status.textContent = 'No se pudo cargar. Vuelve a mostrarla para reintentar.';
            setOn(layer, false);
          })
          .finally(() => { layer.loading = null; });
      }
      return layer.loading;
    };

    const syncEyes = () => {
      const eye = (button, on, what) => {
        setIcon(button, on ? 'eye' : 'eye-off');
        button.setAttribute('aria-pressed', String(on));
        button.title = `${on ? 'Ocultar' : 'Mostrar'} ${what}`;
      };
      layers.forEach((layer) => {
        layer.row.classList.toggle('is-off', !layer.on);
        eye(find('[data-layer-toggle]', layer.row), layer.on, `«${layer.name}»`);
      });
      all('[data-group-toggle]').forEach((button) => {
        eye(button, groupLayers(button).some((layer) => layer.on), 'todas las de este grupo');
      });
      const every = find('[data-all-toggle]');
      if (every) eye(every, [...layers.values()].some((layer) => layer.on), 'todas las capas');
    };
    const groupLayers = (button) => all('[data-layer]', button.closest('[data-group]')).map((row) => layers.get(row.dataset.layer));
    function setOn(layer, on) {
      layer.on = on;
      map.setVisible(layer.id, on);
      syncEyes();
      return on ? load(layer) : Promise.resolve();
    }
    const toggleMany = (many) => {
      const on = !many.some((layer) => layer.on);
      return Promise.all(many.map((layer) => setOn(layer, on)));
    };

    // Los elementos de una capa, bajo su nombre; cada uno lleva a su lugar.
    const renderItems = (layer) => {
      const list = find('[data-layer-items]', layer.row);
      if (list.hidden || !layer.items) return;
      const rows = layer.found.slice(0, MAX_ITEMS).map((item) => {
        const row = document.createElement('li');
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = item.title;
        button.addEventListener('click', async () => {
          if (!layer.on) await setOn(layer, true);
          if (narrow.matches) browser.hidden = true;
          syncButtons();
          map.focus(layer.id, item.feature);
        });
        row.appendChild(button);
        return row;
      });
      if (layer.found.length > MAX_ITEMS) {
        const more = document.createElement('li');
        more.className = 'layer-more';
        more.textContent = `Y ${number.format(layer.found.length - MAX_ITEMS)} más. Usa el buscador.`;
        rows.push(more);
      }
      list.replaceChildren(...rows);
    };
    const open = (layer, on) => {
      find('[data-layer-items]', layer.row).hidden = !on;
      find('[data-layer-open]', layer.row).setAttribute('aria-expanded', String(on));
      renderItems(layer);
    };
    // El buscador filtra la lista y también el mapa.
    function applySearch(layer) {
      const byName = !query || fold(layer.name).includes(query);
      layer.found = byName ? layer.items || [] : (layer.items || []).filter((item) => item.search.includes(query));
      map.filter(layer.id, byName ? null : new Set(layer.found.map((item) => item.feature)));
      layer.row.hidden = !byName && !layer.found.length;
      if (query) open(layer, !byName);
      else renderItems(layer);
    }
    find('[data-layer-search]')?.addEventListener('input', (event) => {
      const next = fold(event.target.value.trim());
      if (next === query) return;
      if (!next) layers.forEach((layer) => open(layer, false));
      query = next;
      detail.hidden = true;
      map.clearSelection();
      layers.forEach(applySearch);
      all('[data-group]').forEach((group) => {
        if (query) group.open = true;
        group.hidden = all('[data-layer]', group).every((row) => row.hidden);
      });
      find('[data-search-empty]').hidden = [...layers.values()].some((layer) => !layer.row.hidden);
    });

    layers.forEach((layer) => {
      layer.found = [];
      layer.row.style.setProperty('--layer-color', layer.color);
      find('[data-layer-toggle]', layer.row).addEventListener('click', () => setOn(layer, !layer.on));
      find('[data-layer-fit]', layer.row).addEventListener('click', async () => { await setOn(layer, true); map.fit([layer.id]); });
      find('[data-layer-open]', layer.row).addEventListener('click', async () => {
        const next = find('[data-layer-items]', layer.row).hidden;
        if (next && !layer.items) await load(layer);
        open(layer, next);
      });
    });
    all('[data-group-toggle]').forEach((button) => button.addEventListener('click', (event) => {
      event.preventDefault(); // Está dentro del <summary>: no pliega el grupo.
      toggleMany(groupLayers(button));
    }));
    find('[data-all-toggle]')?.addEventListener('click', () => toggleMany([...layers.values()]));
    const fitVisible = () => map.fit([...layers.values()].filter((layer) => layer.on).map((layer) => layer.id));

    // --- Botones y paneles ------------------------------------------------------
    function syncButtons() {
      find('[data-open="layers"]').setAttribute('aria-pressed', String(!browser.hidden));
      find('[data-open="import"]')?.setAttribute('aria-pressed', String(!importer.hidden));
      map.setPadding(browser.hidden ? {} : narrow.matches ? { bottom: browser.offsetHeight } : { left: browser.offsetWidth });
    }
    const show = (panel, on) => {
      panel.hidden = !on;
      if (on && panel === importer) { detail.hidden = true; map.clearSelection(); }
      if (on && narrow.matches && panel !== browser) browser.hidden = true;
      syncButtons();
    };
    all('[data-open]').forEach((button) => button.addEventListener('click', () => {
      const panel = button.dataset.open === 'layers' ? browser : importer;
      show(panel, panel.hidden);
      if (!panel.hidden && !narrow.matches) panel.querySelector('input:not([type="hidden"])')?.focus();
    }));
    all('[data-close]').forEach((button) => button.addEventListener('click', () => {
      show(button.closest('[data-panel]'), false);
      map.clearSelection();
    }));
    all('[data-map-zoom]').forEach((button) => button.addEventListener('click', () => map.zoomBy(Number(button.dataset.mapZoom))));
    find('[data-map-fit]').addEventListener('click', fitVisible);
    find('[data-map-dim]').addEventListener('click', (event) => {
      event.currentTarget.setAttribute('aria-pressed', String(page.classList.toggle('is-dim')));
    });
    find('[data-map-full]').addEventListener('click', () => {
      if (document.fullscreenElement) document.exitFullscreen(); else page.requestFullscreen();
    });

    // Soltar un archivo sobre el mapa lo deja listo en el panel de carga.
    const file = importer && find('input[type="file"]', importer);
    if (file) {
      page.addEventListener('dragover', (event) => { event.preventDefault(); page.classList.add('is-dropping'); });
      page.addEventListener('dragleave', (event) => { if (!page.contains(event.relatedTarget)) page.classList.remove('is-dropping'); });
      page.addEventListener('drop', (event) => {
        event.preventDefault();
        page.classList.remove('is-dropping');
        if (!event.dataTransfer.files.length) return;
        file.files = event.dataTransfer.files;
        show(importer, true);
      });
    }
    all('form[data-confirm]').forEach((form) => {
      form.addEventListener('submit', (event) => { if (!window.confirm(form.dataset.confirm)) event.preventDefault(); });
    });

    if (narrow.matches) browser.hidden = true;
    syncButtons();
    Promise.all([...layers.values()].filter((layer) => layer.row.dataset.start === 'on').map((layer) => setOn(layer, true))).then(fitVisible);
    syncEyes();
  }
})();
