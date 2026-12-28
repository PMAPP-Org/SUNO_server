/* Editor de capas. `questions` es la única fuente de verdad: cada cambio la modifica y se
   vuelven a pintar el árbol, el panel del campo elegido y la vista previa. */
(() => {
  const form = document.querySelector('[data-form-editor]');
  const data = document.querySelector('#form-editor-data');
  if (!form || !data) return;
  const editor = JSON.parse(data.textContent);
  const { parse, format, fields: formulaFields, read, calculate } = window.SunoFormula;
  const list = form.querySelector('[data-questions]');
  const tree = form.querySelector('[data-tree]');
  const addField = form.querySelector('[data-add]');
  const preview = form.querySelector('[data-preview]');
  const problem = form.querySelector('[data-form-problem]');

  const SOURCES = {
    project: { label: 'Proyecto', parents: [] },
    budget_chapter: { label: 'Capítulo del presupuesto', parents: ['project'] },
    budget_item: { label: 'Ítem del presupuesto', parents: ['budget_chapter', 'project'] },
    task: { label: 'Tarea del cronograma', parents: ['project'] },
  };
  const PROPERTIES = { code: 'Código', name: 'Nombre', unit: 'Unidad', quantity: 'Cantidad del presupuesto', unit_price: 'Precio unitario' };
  const OF_SOURCE = { budget_item: ['code', 'name', 'unit', 'quantity', 'unit_price'] };
  const NUMERIC = ['number', 'integer', 'calculated'];
  const COPYABLE = ['text', 'qr', 'date', 'datetime', ...NUMERIC];
  const isChoice = (type) => type === 'single_choice' || type === 'multi_choice';
  const isDerived = (type) => type === 'reference' || type === 'calculated';
  const properties = (question) => OF_SOURCE[question.source] || ['code', 'name'];

  let counter = 0;
  const newId = () => { do counter += 1; while (questions.some((q) => q.id === `nueva-${counter}`)); return `nueva-${counter}`; };
  let questions = [];
  questions = editor.fields.map((field) => ({ ...field, options: field.options || [] }));
  questions.forEach((question) => { question.id = question.id || newId(); });

  const h = (tag, props = {}, ...children) => {
    const node = document.createElement(tag);
    Object.entries(props).forEach(([key, value]) => {
      if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
      else if (key in node && key !== 'list') node[key] = value;
      else node.setAttribute(key, value);
    });
    node.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
    return node;
  };
  // El campo abierto en el panel; con `picking`, el panel muestra los tipos para agregar.
  let selected = questions[0]?.id ?? null;
  let picking = !questions.length;

  const ICONS = { text: 'Aa', number: '1,5', integer: '123', boolean: '✓', date: '31', datetime: '31', single_choice: '◉', multi_choice: '☑', photo: '▣', lookup: '≡', reference: '↳', calculated: 'ƒx' };
  const icon = (type) => h('span', { className: `type-icon${type === 'lookup' ? ' is-project' : isDerived(type) ? ' is-automatic' : ''}`, 'aria-hidden': 'true' }, ICONS[type] || '•');
  const typeName = (question) => (question.type === 'lookup' ? SOURCES[question.source].label : editor.types[question.type] || question.type_label);
  const labelOf = (question) => question.label.trim() || 'Campo sin nombre';
  const field = (text, control, hint) => h('label', { className: 'map-field' }, text, control, hint && h('small', {}, hint));
  const select = (value, options, onchange, name) => {
    const node = h('select', { onchange: () => onchange(node.value), 'data-focus': name });
    options.forEach(([key, text]) => node.add(new Option(text, key)));
    if (!options.some(([key]) => key === value)) { node.add(new Option('Elige…', ''), 0); value = ''; }
    node.value = value;
    return node;
  };

  // --- Referencias entre campos -----------------------------------------------
  const before = (question) => questions.slice(0, questions.indexOf(question));
  // Con qué nombre se llama a cada valor en una fórmula; los repetidos se numeran.
  const names = (question, numeric) => {
    const used = new Set();
    const result = [];
    const add = (text, id, property) => {
      const base = text.replace(/[[\]]/g, ' ').trim();
      let name = base;
      for (let n = 2; used.has(name.toLocaleLowerCase('es')); n += 1) name = `${base} (${n})`;
      used.add(name.toLocaleLowerCase('es'));
      result.push({ name, field: id, property });
    };
    before(question).forEach((other) => {
      if (other.type === 'lookup') {
        properties(other).filter((p) => !numeric || p === 'quantity' || p === 'unit_price')
          .forEach((p) => add(`${labelOf(other)}: ${PROPERTIES[p]}`, other.id, p));
      } else if ((numeric ? NUMERIC : COPYABLE).includes(other.type)) add(labelOf(other), other.id);
    });
    return result;
  };
  const parentsFor = (question) => before(question).filter((q) => q.type === 'lookup' && (SOURCES[question.source]?.parents || []).includes(q.source));
  const conditionSources = (question) => before(question).filter((q) => !['repeat', 'location', 'line', 'polygon'].includes(q.type));

  /** Qué le falta a un campo, o '' si está listo. */
  const problemOf = (question) => {
    const earlier = before(question).map((q) => q.id);
    if (!question.label.trim()) return 'Escribe el nombre del campo.';
    if (isChoice(question.type)) {
      const texts = question.options.map((o) => o.trim()).filter(Boolean);
      if (!texts.length) return 'Escribe al menos una opción.';
      if (new Set(texts).size !== texts.length) return 'Hay opciones repetidas.';
    }
    if (question.type === 'lookup' && SOURCES[question.source].parents.length && !parentsFor(question).some((q) => q.id === question.parent)) {
      return `Necesita antes una lista de ${SOURCES[question.source].parents.map((p) => `«${SOURCES[p].label}»`).join(' o ')}.`;
    }
    if (question.type === 'reference' && !names(question).some((n) => n.field === question.from && (n.property || '') === (question.property || ''))) return 'Elige qué dato mostrar, de un campo anterior.';
    if (question.type === 'calculated') {
      if (question.formulaError) return question.formulaError;
      if (!question.formula) return 'Escribe la operación.';
      const usable = names(question, true);
      if (formulaFields(question.formula).some((n) => !usable.some((u) => u.field === n.field && (u.property || '') === (n.property || '')))) return 'Usa un campo que quitaste o que quedó más abajo.';
    }
    if (question.condition) {
      const { field: source, op, value } = question.condition;
      if (!earlier.includes(source)) return 'Su condición usa un campo que quitaste o que quedó más abajo.';
      if (!op.startsWith('is_') && (value === '' || value === null || value === undefined)) return 'Completa la condición.';
    }
    return '';
  };

  // --- Agregar -------------------------------------------------------------------
  const make = (type, extra = {}) => ({ id: newId(), key: '', type, label: '', required: false, options: isChoice(type) ? ['', ''] : [], ...(type === 'calculated' ? { decimals: 2, format: 'number' } : {}), ...extra });
  const append = (type, extra) => { const question = make(type, extra); questions.push(question); return question; };
  /** Agrega una lista y, antes, las que necesita para llenarse. */
  const appendLookup = (source) => {
    const wanted = SOURCES[source].parents[0];
    const found = [...questions].reverse().find((q) => q.type === 'lookup' && SOURCES[source].parents.includes(q.source));
    const parent = wanted ? found || appendLookup(wanted) : null;
    return append('lookup', { source, label: SOURCES[source].label, required: true, ...(parent ? { parent: parent.id } : {}) });
  };
  const appendCost = () => {
    const item = appendLookup('budget_item');
    append('reference', { label: 'Unidad', from: item.id, property: 'unit' });
    append('reference', { label: 'Precio unitario', from: item.id, property: 'unit_price' });
    const quantity = append('number', { label: 'Cantidad', required: true });
    return append('calculated', {
      label: 'Costo total', format: 'money',
      formula: { op: 'mul', args: [{ op: 'field', field: quantity.id }, { op: 'field', field: item.id, property: 'unit_price' }] },
    });
  };
  const TYPE_HELP = {
    text: 'Se escribe libremente', number: 'Con decimales', integer: 'Sin decimales', boolean: 'Una de dos respuestas', date: 'Se elige en el calendario',
    single_choice: 'Se elige una de tus opciones', multi_choice: 'Se eligen varias de tus opciones', photo: 'Se toma con la cámara',
  };
  const SOURCE_HELP = {
    project: 'Los que ve cada persona', budget_chapter: 'Leídos del presupuesto vigente',
    budget_item: 'Con su unidad, cantidad y precio', task: 'Las que tiene a cargo cada persona',
  };
  const typeButton = (type, text, help, action) => h('button', {
    type: 'button', className: 'type-option',
    onclick: () => { render(action()); revealPanel(); },
  }, icon(type), h('span', {}, h('b', {}, text), h('small', {}, help)));
  const group = (title, note, buttons) => h('section', {}, h('h3', {}, title), h('p', { className: 'question-note' }, note), h('div', { className: 'type-options' }, buttons));
  const picker = () => h('div', { className: 'type-picker' },
    h('header', { className: 'panel-head' },
      h('h2', { tabIndex: -1, 'data-focus': 'picker' }, '¿Qué tipo de campo quieres agregar?'),
      questions.length > 0 && h('button', { type: 'button', className: 'editor-button', onclick: () => { picking = false; render(); } }, 'Volver')),
    group('Para responder', 'La persona lo llena en el celular.', Object.entries(editor.types)
      .filter(([type]) => type !== 'lookup' && !isDerived(type)).map(([type, text]) => typeButton(type, text, TYPE_HELP[type] || '', () => append(type)))),
    group('Datos del proyecto', 'La persona elige de una lista. Si hace falta otra lista antes, se agrega sola.', Object.entries(SOURCES)
      .map(([source, { label }]) => typeButton('lookup', label, SOURCE_HELP[source], () => appendLookup(source)))),
    group('Automáticos', 'Se llenan solos a partir de otros campos.', [
      typeButton('reference', 'Dato de otro campo', 'Copia una respuesta anterior', () => append('reference')),
      typeButton('calculated', 'Cálculo', 'Suma, resta, multiplica o divide', () => append('calculated')),
      typeButton('calculated', 'Costo de un ítem (lista completa)', 'Agrega de una vez del proyecto al costo total', appendCost),
    ]));

  // --- Árbol de campos --------------------------------------------------------------
  /** De qué campos depende uno. El primero es el que puede quedar como su rama. */
  const uses = (question) => [...new Set([
    question.type === 'lookup' ? question.parent : null,
    question.type === 'reference' ? question.from : null,
    question.condition?.field,
    ...(question.formula ? formulaFields(question.formula).map((n) => n.field) : []),
  ])].filter((id) => questions.some((q) => q.id === id));
  /** Un campo cuelga del que necesita solo si va justo en su rama: el árbol no cambia el orden. */
  const branches = () => {
    let path = [];
    return questions.map((question) => {
      const main = question.type === 'calculated' && !question.condition ? null : uses(question)[0];
      const at = path.indexOf(main);
      path = [...path.slice(0, at + 1), question.id];
      return { depth: at + 1, under: at < 0 ? null : main };
    });
  };
  const endOf = (index, rows = branches()) => { let end = index + 1; while (end < rows.length && rows[end].depth > rows[index].depth) end += 1; return end; };
  /** Dónde quedaría un campo, con su rama, al subirlo o bajarlo; null si no se puede. */
  const stepTarget = (index, down) => {
    const rows = branches();
    if (down) { const end = endOf(index, rows); return end < rows.length ? endOf(end, rows) : null; }
    let at = index - 1;
    while (at >= 0 && rows[at].depth > rows[index].depth) at -= 1;
    return at < 0 || rows[at].depth < rows[index].depth ? null : at;
  };
  /** Hace un cambio de orden y señala los campos que dejó incompletos. */
  const rearrange = (change) => {
    const fine = questions.filter((q) => !problemOf(q));
    change();
    fine.forEach((q) => { if (questions.includes(q) && problemOf(q)) q.touched = true; });
  };
  const moveBranch = (index, to) => {
    const end = endOf(index);
    if (to >= index && to <= end) return false;
    rearrange(() => {
      const moved = questions.splice(index, end - index);
      questions.splice(to > index ? to - moved.length : to, 0, ...moved);
    });
    return true;
  };
  const revealPanel = () => { if (window.matchMedia('(max-width: 760px)').matches) list.scrollIntoView({ block: 'start' }); };
  const leave = () => { const open = !picking && questions.find((q) => q.id === selected); if (open) open.touched = true; };
  const choose = (question) => {
    if (selected !== question.id) leave();
    selected = question.id;
    picking = false;
  };
  addField.addEventListener('click', () => {
    leave();
    picking = true;
    render();
    list.querySelector('[data-focus=picker]').focus({ preventScroll: true });
    revealPanel();
  });

  let dragged = null;
  const clearDrop = () => tree.querySelectorAll('.is-before, .is-after').forEach((row) => row.classList.remove('is-before', 'is-after'));
  const treeRow = (question, index, { depth, under }) => {
    const wrong = question.touched && problemOf(question);
    const others = uses(question).filter((id) => id !== under).map((id) => labelOf(questions.find((q) => q.id === id)));
    const current = !picking && question.id === selected;
    const row = h('li', { draggable: true, className: 'tree-row', 'data-tree-id': question.id },
      h('button', {
        type: 'button', className: `tree-field${current ? ' is-current' : ''}`, 'data-focus': `tree-${question.id}`, 'aria-current': current ? 'true' : 'false',
        onclick: () => { choose(question); render(); revealPanel(); },
      }, icon(question.type), h('span', {},
        h('b', {}, labelOf(question), question.required && h('i', { title: 'Obligatorio' }, ' *')),
        h('small', { className: wrong ? 'is-error' : '' }, wrong ? 'Falta algo' : (question.type === 'lookup' && typeName(question) === labelOf(question) ? 'Lista del proyecto' : typeName(question)) + (others.length ? ` · usa ${others.join(', ')}` : '')))));
    row.style.setProperty('--depth', Math.min(depth, 4));
    const isAfter = (event) => { const box = row.getBoundingClientRect(); return event.clientY > box.top + box.height / 2; };
    row.addEventListener('dragstart', (event) => { dragged = question.id; event.dataTransfer.setData('text/plain', question.id); event.dataTransfer.effectAllowed = 'move'; row.classList.add('is-dragging'); });
    row.addEventListener('dragend', () => { dragged = null; row.classList.remove('is-dragging'); clearDrop(); });
    row.addEventListener('dragover', (event) => {
      if (!dragged) return;
      event.preventDefault();
      clearDrop();
      row.classList.add(isAfter(event) ? 'is-after' : 'is-before');
    });
    row.addEventListener('drop', (event) => {
      if (!dragged) return;
      event.preventDefault();
      const from = questions.findIndex((q) => q.id === dragged);
      dragged = null;
      clearDrop();
      if (from >= 0 && moveBranch(from, index + (isAfter(event) ? 1 : 0))) { choose(questions.find((q) => q.id === event.dataTransfer.getData('text/plain'))); render(); }
    });
    return row;
  };
  const paintTree = () => {
    const rows = branches();
    repaint(tree, questions.map((question, index) => treeRow(question, index, rows[index])));
    addField.classList.toggle('is-current', picking);
  };
  /** Deja a la vista la fila elegida sin mover el resto de la página. */
  const revealRow = () => {
    const row = tree.querySelector('.is-current')?.getBoundingClientRect();
    const box = tree.getBoundingClientRect();
    if (row && row.top < box.top) tree.scrollTop -= box.top - row.top;
    else if (row && row.bottom > box.bottom) tree.scrollTop += row.bottom - box.bottom;
  };

  // --- Tarjeta de cada campo ----------------------------------------------------
  const numberInput = (question, key, name) => h('input', {
    type: 'number', step: question.type === 'integer' ? '1' : 'any', value: question[key] ?? '', 'data-focus': name,
    oninput: (event) => { question[key] = event.target.value === '' ? null : event.target.valueAsNumber; changed(); },
  });

  const optionsBox = (question) => h('div', { className: 'option-list' },
    question.options.map((option, index) => h('div', {},
      h('input', {
        value: option, maxLength: 256, placeholder: `Opción ${index + 1}`, 'aria-label': `Opción ${index + 1}`, 'data-focus': `option-${index}`,
        oninput: (event) => { question.options[index] = event.target.value; changed(); },
        onchange: () => renderSoon(),
        onkeydown: (event) => {
          if (event.key !== 'Enter') return;
          event.preventDefault();
          question.options.splice(index + 1, 0, '');
          render(question, `option-${index + 1}`);
        },
        // Pegar una columna de Excel crea una opción por fila.
        onpaste: (event) => {
          const lines = event.clipboardData.getData('text').split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
          if (lines.length < 2) return;
          event.preventDefault();
          question.options.splice(index, option ? 0 : 1, ...lines);
          render();
        },
      }),
      h('button', { type: 'button', 'aria-label': `Quitar opción ${index + 1}`, onclick: () => { question.options.splice(index, 1); render(); } }, '×'))),
    h('button', { type: 'button', className: 'editor-button', onclick: () => { question.options.push(''); render(question, `option-${question.options.length - 1}`); } }, 'Agregar opción'));

  const formulaBox = (question) => {
    const usable = names(question, true);
    const text = question.formulaText ?? (question.formula ? format(question.formula, usable) : '');
    const input = h('input', { value: text, 'data-focus': 'formula', 'data-formula': '', placeholder: 'Ejemplo: [Cantidad] × [Precio]', autocomplete: 'off', spellcheck: false, oninput: () => readFormula() });
    const readFormula = () => {
      question.formulaText = input.value;
      try { question.formula = parse(input.value, names(question, true)); question.formulaError = ''; } catch (error) { question.formula = null; question.formulaError = error.message; }
      changed();
    };
    const insert = (piece) => {
      const start = input.selectionStart ?? input.value.length;
      const left = input.value.slice(0, start);
      const right = input.value.slice(input.selectionEnd ?? start);
      const added = `${left && !/[\s(]$/.test(left) ? ' ' : ''}${piece}`;
      input.value = left + added + right;
      input.focus();
      input.setSelectionRange(left.length + added.length, left.length + added.length);
      readFormula();
    };
    const button = (name, piece) => h('button', { type: 'button', onmousedown: (e) => e.preventDefault(), onclick: () => insert(piece) }, name);
    return [
      field('Operación', input),
      h('div', { className: 'editor-chips' }, usable.map(({ name }) => button(name, `[${name}]`)), ['+', '−', '×', '÷', '(', ')'].map((s) => button(s, s))),
      !usable.length && h('p', { className: 'question-note' }, 'Agrega antes un campo de número o un ítem del presupuesto para poder usarlos aquí.'),
      h('div', { className: 'question-row' },
        field('Mostrar como', select(question.format, [['number', 'Número'], ['money', 'Dinero ($)']], (value) => { question.format = value; changed(); }, 'format')),
        field('Decimales', select(String(question.decimals), ['0', '1', '2', '3', '4', '5', '6'].map((n) => [n, n]), (value) => { question.decimals = Number(value); changed(); }, 'decimals'))),
    ];
  };

  const conditionBox = (question) => {
    if (question.condition_locked) return h('p', { className: 'question-note' }, 'Tiene una condición compuesta hecha fuera de este editor. Se conserva.');
    const sources = conditionSources(question);
    const { condition } = question;
    if (!sources.length && !condition) return h('p', { className: 'question-note' }, 'Para mostrarlo solo en algunos casos, ponlo después del campo del que depende.');
    const source = sources.find((q) => q.id === condition?.field);
    const operators = [['is_not_empty', 'tiene respuesta'], ['is_empty', 'está vacío']];
    if (source && !['multi_choice', 'photo', 'signature', 'lookup', 'reference'].includes(source.type)) operators.unshift(['eq', 'es'], ['ne', 'no es']);
    if (source && [...NUMERIC, 'date', 'datetime'].includes(source.type)) operators.push(['gt', 'es mayor que'], ['gte', 'es al menos'], ['lt', 'es menor que'], ['lte', 'es como máximo']);
    const start = (id) => {
      question.condition = id ? { field: id, op: 'is_not_empty' } : null;
      render(question, 'condition');
    };
    const setValue = (value) => { condition.value = value; changed(); };
    const valueControl = () => {
      if (source.type === 'boolean') return select(condition.value === undefined ? '' : String(condition.value), [['true', 'Sí'], ['false', 'No']], (v) => setValue(v === 'true'), 'value');
      if (source.type === 'single_choice') return select(condition.value ?? '', source.options.map((o) => o.trim()).filter(Boolean).map((o) => [o, o]), setValue, 'value');
      const numeric = NUMERIC.includes(source.type);
      return h('input', {
        type: numeric ? 'number' : source.type === 'date' ? 'date' : 'text', step: 'any', value: condition.value ?? '', 'data-focus': 'value',
        oninput: (event) => setValue(numeric ? (event.target.value === '' ? null : event.target.valueAsNumber) : event.target.value),
      });
    };
    return h('div', { className: 'question-row' },
      field('Mostrar solo si', select(condition?.field ?? '', [['', 'Siempre se muestra'], ...sources.map((q) => [q.id, labelOf(q)])], start, 'condition')),
      source && field('Condición', select(condition.op, operators, (op) => {
        condition.op = op;
        if (op.startsWith('is_')) delete condition.value;
        render(question, 'operator');
      }, 'operator')),
      source && !condition.op.startsWith('is_') && field('Valor', valueControl()));
  };

  const body = (question) => {
    if (isChoice(question.type)) return [optionsBox(question)];
    if (question.type === 'lookup') {
      const parents = parentsFor(question);
      const { parents: needed } = SOURCES[question.source];
      return [
        needed.length > 0 && field('Según lo elegido en', select(question.parent ?? '', parents.map((q) => [q.id, labelOf(q)]), (value) => { question.parent = value; render(); }, 'parent')),
        h('p', { className: 'question-note' }, {
          project: 'Muestra los proyectos que ve cada persona. Si solo ve uno, queda elegido.',
          budget_chapter: 'Muestra los capítulos del presupuesto vigente de ese proyecto.',
          budget_item: 'Muestra los ítems del presupuesto vigente y trae su unidad, cantidad y precio.',
          task: 'Muestra las tareas del cronograma que la persona tiene a su cargo.',
        }[question.source]),
        h('div', { className: 'lookup-data', 'data-lookup': question.id }),
      ];
    }
    if (question.type === 'reference') {
      const usable = names(question);
      const key = (n) => `${n.field}|${n.property || ''}`;
      return [field('Qué dato mostrar', select(key({ field: question.from, property: question.property }), usable.map((n) => [key(n), n.name]), (value) => {
        const chosen = usable.find((n) => key(n) === value);
        question.from = chosen?.field;
        question.property = chosen?.property ?? null;
        if (chosen && !question.label.trim()) question.label = chosen.name;
        render();
      }, 'from'), 'Se llena solo y no se puede cambiar en el celular.')];
    }
    return question.type === 'calculated' ? formulaBox(question) : [];
  };

  const card = (question, index) => {
    const [up, down] = [stepTarget(index, false), stepTarget(index, true)];
    const move = (to, name) => { moveBranch(index, to); render(question, name); };
    const tool = (text, props, sign) => h('button', { type: 'button', title: text, 'aria-label': text, ...props }, sign || text);
    const type = question.key || question.type === 'lookup'
      ? h('span', { className: 'question-type', title: question.key ? 'El tipo de un campo publicado no cambia. Agrega otro campo.' : '' }, icon(question.type), typeName(question))
      : field('Tipo de campo', select(question.type, Object.entries(editor.types).filter(([value]) => value !== 'lookup'), (value) => {
        const { id, label, required, condition, help, options } = question;
        questions[index] = { ...make(value), id, label, required: required && !isDerived(value), condition, help, ...(isChoice(value) && options.length ? { options } : {}) };
        render(questions[index], 'type');
      }, 'type'));
    const more = h('details', { className: 'question-more', open: question.open || false, ontoggle: (event) => { question.open = event.target.open; } },
      h('summary', {}, 'Más opciones'),
      h('div', {},
        field('Ayuda para quien lo llena', h('input', { value: question.help || '', maxLength: 256, 'data-focus': 'help', oninput: (event) => { question.help = event.target.value; changed(); } })),
        (question.type === 'number' || question.type === 'integer') && h('div', { className: 'question-row' }, field('Mínimo', numberInput(question, 'min', 'min')), field('Máximo', numberInput(question, 'max', 'max'))),
        conditionBox(question)));
    return h('div', { className: 'question', 'data-id': question.id },
      h('header', { className: 'panel-head' },
        h('h2', {}, `Campo ${index + 1} de ${questions.length}`),
        h('div', { className: 'question-tools' },
          tool('Subir', { 'data-focus': 'up', disabled: up === null, onclick: () => move(up, 'up') }, '↑'),
          tool('Bajar', { 'data-focus': 'down', disabled: down === null, onclick: () => move(down, 'down') }, '↓'),
          (question.key ? editor.types[question.type] : true) && tool('Duplicar', {
            onclick: () => {
              const copy = { ...structuredClone(question), id: newId(), key: '', label: `${question.label} (copia)`.slice(0, 256), condition_locked: false };
              questions.splice(endOf(index), 0, copy);
              render(copy);
            },
          }),
          tool('Quitar', { onclick: () => { rearrange(() => questions.splice(index, 1)); selected = (questions[index] || questions[index - 1])?.id ?? null; render(); } }))),
      h('p', { className: 'question-note is-error', 'data-problem': '', hidden: true }),
      h('div', { className: 'question-main' },
        field('Nombre del campo', h('input', { value: question.label, maxLength: 256, 'data-focus': 'label', oninput: (event) => { question.label = event.target.value; changed(); }, onchange: () => renderSoon() })),
        type),
      body(question),
      !isDerived(question.type) && h('label', { className: 'question-check' }, h('input', { type: 'checkbox', checked: question.required, onchange: (event) => { question.required = event.target.checked; changed(); } }), 'Obligatorio'),
      more);
  };

  // --- Vista previa ----------------------------------------------------------------
  const answers = {};
  const catalog = { projects: null, tasks: [], budgets: {}, error: false };
  const load = async (url, done) => {
    try {
      const response = await fetch(url, { headers: { Accept: 'application/json' } });
      if (!response.ok) throw new Error(String(response.status));
      done(await response.json());
    } catch { catalog.error = true; }
    paintPreview();
  };
  const loading = new Set();
  const once = (key, url, done) => { if (!loading.has(key)) { loading.add(key); load(url, done); } };

  const loadProjects = () => once('projects', editor.data_url, (body) => { catalog.projects = body.projects; catalog.tasks = body.tasks; });
  const budgetOf = (projectId) => {
    once(projectId, `${editor.data_url}?project=${encodeURIComponent(projectId)}`, (body) => { catalog.budgets[projectId] = body; });
    return catalog.budgets[projectId];
  };
  const elements = (question) => {
    loadProjects();
    if (!catalog.projects) return [];
    if (question.source === 'project') return catalog.projects.map(({ id, code, name }) => ({ id, code, name }));
    const parent = questions.find((q) => q.id === question.parent);
    const chosen = parent && answers[parent.id];
    if (!chosen) return [];
    const projectId = parent.source === 'project' ? chosen.id : answers[parent.parent]?.id;
    if (!projectId) return [];
    if (question.source === 'task') return catalog.tasks.filter((t) => t.project_id === projectId).map(({ id, code, name }) => ({ id, code, name }));
    const budget = budgetOf(projectId);
    if (!budget) return [];
    if (question.source === 'budget_chapter') return budget.chapters.map((c) => ({ id: c.item_id, code: c.code, name: c.description }));
    const inside = new Set([chosen.id]);
    if (parent.source === 'budget_chapter') {
      for (let size = 0; size !== inside.size;) { size = inside.size; budget.chapters.forEach((c) => { if (inside.has(c.parent_id)) inside.add(c.item_id); }); }
    }
    return budget.items.filter((i) => parent.source === 'project' || inside.has(i.chapter_id)).map((i) => ({
      id: i.item_id, code: i.code, name: i.description, unit: i.unit, quantity: i.quantity, ...(i.unit_price === null ? {} : { unit_price: i.unit_price }),
    }));
  };

  /** El campo «Proyecto» del que sale esta lista. */
  const projectOf = (question) => {
    let found = question;
    while (found && found.source !== 'project') found = questions.find((q) => q.id === found.parent);
    return found;
  };
  const suggested = new Set();
  /** De entrada se muestran los datos de un proyecto que sí tenga presupuesto. */
  const suggestProject = (question) => {
    if (!catalog.projects || answers[question.id] || suggested.has(question.id)) return;
    suggested.add(question.id);
    const chosen = catalog.projects.find((p) => p.has_budget) || catalog.projects[0];
    if (chosen) answers[question.id] = { id: chosen.id, code: chosen.code, name: chosen.name };
  };

  const money = (value) => `$ ${value.toLocaleString('es-CO', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const line = (row, detail) => h('li', {}, h('span', {}, `${row.code} ${row.description ?? row.name}`.trim()), detail && h('small', {}, detail));
  /** Los datos leídos del proyecto, dentro de la tarjeta de cada lista. */
  const lookupData = (question) => {
    const note = (text) => h('p', { className: 'question-note' }, text);
    if (catalog.error) return [h('p', { className: 'question-note is-error' }, 'No se pudieron leer los datos del proyecto. Recarga la página.')];
    loadProjects();
    if (!catalog.projects) return [note('Leyendo los datos…')];
    if (!catalog.projects.length) return [note('Tu cuenta todavía no ve ningún proyecto.')];
    const root = projectOf(question);
    if (!root) return [];
    suggestProject(root);
    const chosen = answers[root.id];
    const picker = field('Ver los datos de', select(chosen?.id ?? '', catalog.projects.map((p) => [p.id, `${p.code} ${p.name}`.trim() + (p.has_budget ? '' : ' (sin presupuesto vigente)')]), (id) => {
      const { code, name } = catalog.projects.find((p) => p.id === id);
      answers[root.id] = { id, code, name };
      paintPreview();
    }, 'lookup-project'), 'Es solo para revisar: en el celular se elige al llenar.');
    if (question.source === 'project' || !chosen) return [picker];
    if (question.source === 'task') {
      const tasks = catalog.tasks.filter((t) => t.project_id === chosen.id);
      return [picker, tasks.length ? h('ul', { className: 'lookup-list' }, tasks.map((t) => line(t))) : note('No tienes tareas a tu cargo en este proyecto. Cada persona verá las suyas.')];
    }
    const budget = budgetOf(chosen.id);
    if (!budget) return [picker, note('Leyendo el presupuesto…')];
    if (!budget.chapters.length && !budget.items.length) return [picker, note('Este proyecto no tiene un presupuesto vigente. Cárgalo y confírmalo en Proyectos, y aquí aparecerán sus capítulos e ítems.')];
    const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;
    const summary = note(`Leído del presupuesto vigente: ${count(budget.chapters.length, 'capítulo', 'capítulos')} y ${count(budget.items.length, 'ítem', 'ítems')}.`);
    const itemsOf = (id) => budget.items.filter((i) => (i.chapter_id ?? null) === id);
    const rows = (items) => items.map((i) => line(i, [i.unit, i.unit_price === null ? '' : money(i.unit_price)].filter(Boolean).join(' · ')));
    const content = question.source === 'budget_chapter'
      ? budget.chapters.map((c) => line(c, count(itemsOf(c.item_id).length, 'ítem', 'ítems')))
      : [...rows(itemsOf(null)), ...budget.chapters.flatMap((c) => [h('li', { className: 'is-chapter' }, `${c.code} ${c.description}`.trim()), ...rows(itemsOf(c.item_id))])];
    return [picker, summary, h('ul', { className: 'lookup-list', tabIndex: 0, 'aria-label': 'Datos leídos del presupuesto' }, content)];
  };
  const paintLookups = () => list.querySelectorAll('[data-lookup]').forEach((box) => {
    const question = questions.find((q) => q.id === box.dataset.lookup);
    const top = box.querySelector('.lookup-list')?.scrollTop ?? 0;
    repaint(box, lookupData(question));
    const next = box.querySelector('.lookup-list');
    if (next) next.scrollTop = top;
  });

  const isBlank = (value) => value === undefined || value === null || value === '' || (Array.isArray(value) && !value.length);
  const isVisible = (question) => {
    const { condition } = question;
    if (!condition || problemOf(question)) return true;
    const value = answers[condition.field];
    const same = typeof value === typeof condition.value && value === condition.value;
    const ordered = typeof value === typeof condition.value && !isBlank(value);
    switch (condition.op) {
      case 'is_empty': return isBlank(value);
      case 'is_not_empty': return !isBlank(value);
      case 'eq': return same;
      case 'ne': return !same;
      case 'gt': return ordered && value > condition.value;
      case 'gte': return ordered && value >= condition.value;
      case 'lt': return ordered && value < condition.value;
      default: return ordered && value <= condition.value;
    }
  };
  const show = (value, question) => {
    if (isBlank(value)) return '—';
    if (typeof value !== 'number') return String(value);
    if (question.type !== 'calculated') return value.toLocaleString('es-CO', { maximumFractionDigits: 6 });
    const text = Math.abs(value).toLocaleString('es-CO', { minimumFractionDigits: question.decimals, maximumFractionDigits: question.decimals });
    return `${value < 0 ? '-' : ''}${question.format === 'money' ? '$ ' : ''}${text}`;
  };

  const control = (question) => {
    const { id, type } = question;
    const set = (value) => { if (isBlank(value)) delete answers[id]; else answers[id] = value; paintPreview(); };
    if (type === 'lookup') {
      const found = elements(question);
      if (answers[id] && !found.some((e) => e.id === answers[id].id)) delete answers[id];
      if (question.source === 'project') suggestProject(question);
      const node = h('select', { onchange: () => set(found.find((e) => e.id === node.value)), 'data-focus': id });
      const parent = questions.find((q) => q.id === question.parent);
      const empty = catalog.error ? 'No se pudieron cargar los datos'
        : parent && !answers[parent.id] ? `Elige antes: ${labelOf(parent)}`
          : found.length ? 'Elige…' : 'Sin datos';
      node.add(new Option(empty, ''));
      found.forEach((e) => node.add(new Option(`${e.code} ${e.name}`.trim(), e.id)));
      node.value = answers[id]?.id ?? '';
      return node;
    }
    if (type === 'reference' || type === 'calculated') {
      const value = problemOf(question) ? null
        : type === 'reference' ? read(answers, question.from, question.property)
          : calculate(question.formula, answers, question.decimals);
      if (isBlank(value)) delete answers[id]; else answers[id] = value;
      return h('output', { className: type === 'calculated' ? 'is-total' : '' }, show(value, question));
    }
    if (type === 'number' || type === 'integer') {
      return h('input', { type: 'number', step: type === 'integer' ? '1' : 'any', value: answers[id] ?? '', 'data-focus': id, oninput: (e) => set(e.target.value === '' ? null : e.target.valueAsNumber) });
    }
    if (type === 'text' || type === 'date') return h('input', { type, value: answers[id] ?? '', 'data-focus': id, oninput: (e) => set(e.target.value) });
    if (type === 'boolean' || type === 'single_choice') {
      const options = type === 'boolean' ? [[true, 'Sí'], [false, 'No']] : question.options.map((o) => o.trim()).filter(Boolean).map((o) => [o, o]);
      return h('div', {}, options.map(([value, text]) => h('label', {}, h('input', { type: 'radio', name: `vista-${id}`, checked: answers[id] === value, 'data-focus': `${id}-${text}`, onchange: () => set(value) }), text)));
    }
    if (type === 'multi_choice') {
      const chosen = answers[id] || [];
      return h('div', {}, question.options.map((o) => o.trim()).filter(Boolean).map((o) => h('label', {}, h('input', { type: 'checkbox', checked: chosen.includes(o), 'data-focus': `${id}-${o}`, onchange: (e) => set(e.target.checked ? [...chosen, o] : chosen.filter((c) => c !== o)) }), o)));
    }
    return h('div', { className: 'phone-stub' }, type === 'photo' ? 'Tomar foto' : question.type_label || editor.types[type]);
  };

  /** Repinta `root` sin que se pierda el foco ni el cursor. */
  const repaint = (root, nodes) => {
    const active = root.contains(document.activeElement) ? document.activeElement : null;
    const name = active?.dataset.focus;
    const row = root === list ? active?.closest('[data-id]')?.dataset.id : null;
    let selection = null;
    try { selection = [active.selectionStart, active.selectionEnd]; } catch { /* sin cursor */ }
    // Un número a medio escribir («2.») se perdería al repintar: se conserva el control.
    const { scrollTop } = root;
    root.replaceChildren(...nodes);
    root.scrollTop = scrollTop;
    if (!name) return;
    const scope = row ? root.querySelector(`[data-id="${CSS.escape(row)}"]`) : root;
    const target = scope?.querySelector(`[data-focus="${CSS.escape(name)}"]`);
    if (!target) return;
    if (active.type === 'number' && target.type === 'number') { target.replaceWith(active); active.focus(); return; }
    target.focus();
    try { if (selection?.[0] !== null) target.setSelectionRange(...selection); } catch { /* sin cursor */ }
  };

  const paintPreview = () => {
    const title = form.elements.name.value.trim() || 'Nombre de la capa';
    const geometry = form.elements.geometry;
    const drawn = geometry.value && geometry.selectedOptions[0].text.toLowerCase();
    const nodes = [h('h3', {}, title), drawn && h('div', { className: 'phone-field' }, h('div', { className: 'phone-stub' }, `Marcar ${drawn} en el mapa`))].filter(Boolean);
    questions.forEach((question) => {
      if (!isVisible(question)) { delete answers[question.id]; return; }
      nodes.push(h('div', {
        className: `phone-field${!picking && question.id === selected ? ' is-current' : ''}`, 'data-phone': question.id,
        // Sin repintar la vista previa: se cerraría el menú que se acaba de abrir.
        onclick: () => {
          if (!picking && selected === question.id) return;
          choose(question);
          paintPanel();
          paintLookups();
          preview.querySelectorAll('[data-phone]').forEach((node) => node.classList.toggle('is-current', node.dataset.phone === selected));
        },
      }, h('b', {}, labelOf(question) + (question.required ? ' *' : '')), control(question), question.help && h('small', {}, question.help)));
    });
    if (!questions.length) nodes.push(h('p', { className: 'question-note' }, 'Agrega campos y aparecerán aquí.'));
    repaint(preview, nodes);
    paintLookups();
  };

  // --- Cambios ---------------------------------------------------------------------
  const showProblems = () => {
    list.querySelectorAll('[data-id]').forEach((row) => {
      const question = questions.find((q) => q.id === row.dataset.id);
      const text = question.touched ? problemOf(question) : '';
      const note = row.querySelector('[data-problem]');
      note.textContent = text;
      note.hidden = !text;
    });
    problem.textContent = '';
  };
  const changed = () => {
    const row = document.activeElement?.closest('[data-id]');
    const question = questions.find((q) => q.id === row?.dataset.id);
    if (question) question.touched = true;
    showProblems();
    paintTree();
    paintPreview();
  };
  const paintPanel = () => {
    const index = questions.findIndex((q) => q.id === selected);
    repaint(list, [picking ? picker() : card(questions[index], index)]);
    paintTree();
    revealRow();
    showProblems();
  };
  const render = (focusOn, name = 'label') => {
    // El texto de una fórmula correcta se rehace: así sigue a los campos que cambian de nombre.
    questions.forEach((q) => { if (q.type === 'calculated' && q.formula && !q.formulaError) delete q.formulaText; });
    if (focusOn) choose(focusOn);
    if (!questions.some((q) => q.id === selected)) selected = questions[0]?.id ?? null;
    if (!questions.length) picking = true;
    paintPanel();
    if (focusOn) list.querySelector(`[data-id="${CSS.escape(focusOn.id)}"] [data-focus="${name}"]`)?.focus({ preventScroll: true });
    paintPreview();
  };

  // Al cambiar un texto hay que rehacer los menús que lo nombran, pero no entre que se
  // pulsa un botón y se suelta: el clic se perdería. Tampoco con un menú abierto.
  let pressed = false;
  let stale = false;
  const flush = () => {
    if (!stale || pressed || (document.activeElement?.tagName === 'SELECT' && list.contains(document.activeElement))) return;
    stale = false;
    render();
  };
  const renderSoon = () => { stale = true; setTimeout(flush); };
  document.addEventListener('pointerdown', () => { pressed = true; }, true);
  document.addEventListener('pointerup', () => { pressed = false; setTimeout(flush); }, true);
  document.addEventListener('pointercancel', () => { pressed = false; }, true);

  form.elements.name.addEventListener('input', paintPreview);
  form.elements.geometry.addEventListener('change', paintPreview);
  form.addEventListener('submit', (event) => {
    const wrong = questions.filter((question) => problemOf(question));
    if (wrong.length) {
      event.preventDefault();
      wrong.forEach((question) => { question.touched = true; });
      render(wrong[0]);
      problem.textContent = wrong.length === 1 ? `Falta algo en «${labelOf(wrong[0])}».` : `Hay ${wrong.length} campos por completar.`;
      list.scrollIntoView({ block: 'start' });
      return;
    }
    // Un formulario que ya se llena en campo y ahora usa listas o cálculos deja de abrirse
    // en la app móvil: se pide confirmarlo una vez, y el servidor lo exige.
    const mobileBreaks = editor.warn_mobile && questions.some((question) => question.type === 'lookup' || isDerived(question.type));
    if (mobileBreaks && !window.confirm(`${editor.mobile_warning}\n\n¿Publicar de todos modos?`)) {
      event.preventDefault();
      return;
    }
    form.elements.confirm_mobile_incompatible.value = mobileBreaks ? '1' : '';
    form.elements.fields.value = JSON.stringify(questions.map(({ open, touched, type_label: _label, formulaText, formulaError, ...question }) => ({
      ...question, options: isChoice(question.type) ? question.options : [],
    })));
  });
  render();
})();
