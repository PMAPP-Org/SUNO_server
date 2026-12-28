(() => {
  const passwordButton = document.querySelector('[data-password-toggle]');
  if (passwordButton) {
    const input = passwordButton.closest('.password-field')?.querySelector('input');
    passwordButton.addEventListener('click', () => {
      if (!input) return;
      const revealing = input.type === 'password';
      input.type = revealing ? 'text' : 'password';
      passwordButton.setAttribute('aria-pressed', String(revealing));
      passwordButton.setAttribute('aria-label', revealing ? 'Ocultar contraseña' : 'Mostrar contraseña');
      const label = passwordButton.querySelector('span');
      if (label) label.textContent = revealing ? 'Ocultar' : 'Mostrar';
    });
  }

  const loginForm = document.querySelector('[data-login-form]');
  loginForm?.addEventListener('submit', () => {
    const submit = loginForm.querySelector('[type="submit"]');
    if (!submit) return;
    submit.disabled = true;
    submit.textContent = submit.dataset.loadingLabel || 'Ingresando…';
    submit.setAttribute('aria-busy', 'true');
  });

  // Filtros que se aplican al cambiar (sin pulsar Aplicar); el botón queda como respaldo.
  document.querySelectorAll('form[data-autosubmit]').forEach((form) => {
    form.addEventListener('change', () => form.requestSubmit());
  });

  // En el teléfono las pestañas van en una fila que se desplaza: la actual queda a la vista.
  document.querySelectorAll('nav > a[aria-current]').forEach((tab) => {
    const nav = tab.parentElement;
    if (nav.scrollWidth > nav.clientWidth) nav.scrollLeft = tab.offsetLeft - nav.offsetLeft - 16;
  });

  const sidebarToggle = document.querySelector('[data-sidebar-toggle]');
  const sidebar = document.querySelector('#workspace-sidebar');
  const closeSidebar = () => {
    sidebar?.classList.remove('open');
    sidebarToggle?.setAttribute('aria-expanded', 'false');
  };
  sidebarToggle?.addEventListener('click', () => {
    const opened = sidebar?.classList.toggle('open') || false;
    sidebarToggle.setAttribute('aria-expanded', String(opened));
  });
  sidebar?.querySelectorAll('a').forEach((link) => link.addEventListener('click', closeSidebar));
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeSidebar();
  });

  const search = document.querySelector('[data-platform-search]');
  const searchableRows = [...document.querySelectorAll('[data-searchable]')];
  const searchEmpty = document.querySelector('[data-search-empty]');
  search?.addEventListener('input', () => {
    const query = search.value.trim().toLocaleLowerCase('es');
    let visible = 0;
    searchableRows.forEach((row) => {
      const match = !query || row.dataset.searchable.toLocaleLowerCase('es').includes(query);
      row.hidden = !match;
      if (match) visible += 1;
    });
    if (searchEmpty) searchEmpty.hidden = !query || visible > 0 || searchableRows.length === 0;
  });

  const mapData = document.querySelector('#platform-map-data');
  const mapElement = document.querySelector('[data-platform-map]');
  if (mapData && mapElement && window.SunoMap) {
    const points = JSON.parse(mapData.textContent || '[]');
    const panel = document.querySelector('[data-record-panel]');
    const formatter = new Intl.DateTimeFormat('es-CO', { dateStyle: 'medium', timeStyle: 'short' });
    const map = window.SunoMap.create(mapElement, {
      label: mapElement.dataset.mapLabel || 'Mapa de registros recientes',
      onSelect: (hit) => {
        if (!panel) return;
        panel.hidden = !hit;
        if (!hit) return;
        const point = hit.feature.properties;
        panel.querySelector('[data-record-title]').textContent = point.title;
        panel.querySelector('[data-record-author]').textContent = point.author;
        panel.querySelector('[data-record-date]').textContent = formatter.format(new Date(point.captured_at));
        panel.querySelector('[data-record-coordinates]').textContent = `${Number(point.lat).toFixed(5)}, ${Number(point.lon).toFixed(5)}`;
      },
    });
    map.setLayer('records', {
      color: getComputedStyle(document.documentElement).getPropertyValue('--suno-red').trim(),
      features: points.map((point) => ({
        type: 'Feature',
        properties: point,
        geometry: { type: 'Point', coordinates: [Number(point.lon), Number(point.lat)] },
      })),
    });
    map.fit(['records']);
    panel?.querySelector('[data-record-close]')?.addEventListener('click', () => { panel.hidden = true; map.clearSelection(); });
  }
})();
