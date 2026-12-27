/* Fórmulas del editor de capas: texto ↔ árbol, y el mismo cálculo que `forms/formula.py`.
   El texto nunca se ejecuta: se lee símbolo a símbolo y solo entiende números, [campos],
   paréntesis y las cuatro operaciones. */
(() => {
  const MAX = 1e15;
  const SYMBOLS = { add: '+', sub: '−', mul: '×', div: '÷' };
  const OPERATORS = { '+': 'add', '-': 'sub', '−': 'sub', '*': 'mul', '×': 'mul', '/': 'div', '÷': 'div' };
  const level = (node) => ({ add: 1, sub: 1, mul: 2, div: 2 })[node.op] || 3;

  // names: [{ name, field, property }]
  const parse = (text, names) => {
    const known = new Map(names.map((item) => [item.name.toLocaleLowerCase('es'), item]));
    const tokens = [];
    const pattern = /\s*(?:(\d+(?:[.,]\d+)?)|\[([^\]]*)\]|([-+*/×÷−()]))/y;
    let at = 0;
    const source = text.trimEnd();
    while (at < source.length) {
      pattern.lastIndex = at;
      const match = pattern.exec(source);
      if (!match) throw new Error(`No se entiende «${source.slice(at).trim().slice(0, 20)}». Escribe los campos entre corchetes o usa los botones.`);
      at = pattern.lastIndex;
      if (match[1]) tokens.push({ node: { op: 'value', value: Number(match[1].replace(',', '.')) } });
      else if (match[2] !== undefined) {
        const item = known.get(match[2].trim().toLocaleLowerCase('es'));
        if (!item) throw new Error(`No hay un campo de número llamado «${match[2]}» antes de esta.`);
        tokens.push({ node: { op: 'field', field: item.field, ...(item.property ? { property: item.property } : {}) } });
      } else tokens.push({ symbol: match[3] });
    }
    if (!tokens.length) throw new Error('Escribe la operación.');
    let next = 0;
    const peek = () => tokens[next]?.symbol;
    const join = (op, left, right) => (left.op === op && !left.closed
      ? { op, args: [...left.args, right] } : { op, args: [left, right] });
    const primary = () => {
      const token = tokens[next++];
      if (!token) throw new Error('La operación está incompleta.');
      if (token.node) return token.node;
      if (token.symbol === '(') {
        const inside = sum();
        if (tokens[next++]?.symbol !== ')') throw new Error('Falta cerrar un paréntesis.');
        return inside.args ? { ...inside, closed: true } : inside;
      }
      if (OPERATORS[token.symbol] === 'sub') {
        const value = primary();
        return value.op === 'value' ? { op: 'value', value: -value.value }
          : { op: 'mul', args: [{ op: 'value', value: -1 }, value], closed: true };
      }
      throw new Error('La operación está incompleta.');
    };
    const chain = (operand, allowed) => {
      let left = operand();
      while (allowed.includes(OPERATORS[peek()])) {
        const op = OPERATORS[tokens[next++].symbol];
        left = join(op, left, operand());
      }
      return left;
    };
    const product = () => chain(primary, ['mul', 'div']);
    const sum = () => chain(product, ['add', 'sub']);
    const tree = sum();
    if (next < tokens.length) throw new Error('Falta una operación (+, −, ×, ÷) entre dos valores.');
    const clean = (node) => (node.args ? { op: node.op, args: node.args.map(clean) } : node);
    return clean(tree);
  };

  const format = (node, names) => {
    if (node.op === 'value') return String(node.value).replace('.', ',').replace('-', '−');
    if (node.op === 'field') {
      const item = names.find((n) => n.field === node.field && (n.property || '') === (node.property || ''));
      return `[${item ? item.name : '?'}]`;
    }
    return node.args.map((arg, index) => {
      const text = format(arg, names);
      const wrap = arg.args && (level(arg) < level(node) || (index > 0 && level(arg) === level(node)) || (index === 0 && arg.op === node.op));
      return wrap ? `(${text})` : text;
    }).join(` ${SYMBOLS[node.op]} `);
  };

  const fields = (node) => (node.args ? node.args.flatMap(fields) : node.op === 'field' ? [node] : []);
  const read = (answers, field, property) => (property ? answers[field]?.[property] : answers[field]);
  const evaluate = (node, answers) => {
    if (node.op === 'value') return node.value;
    if (node.op === 'field') {
      const value = read(answers, node.field, node.property);
      return typeof value === 'number' && Math.abs(value) <= MAX ? value : null;
    }
    let result = evaluate(node.args[0], answers);
    for (const arg of node.args.slice(1)) {
      const operand = evaluate(arg, answers);
      if (result === null || operand === null || (node.op === 'div' && operand === 0)) return null;
      if (node.op === 'add') result += operand;
      else if (node.op === 'sub') result -= operand;
      else if (node.op === 'mul') result *= operand;
      else result /= operand;
    }
    return result;
  };
  const calculate = (node, answers, decimals) => {
    const result = evaluate(node, answers);
    if (result === null || !Number.isFinite(result) || Math.abs(result) > MAX) return null;
    const scale = 10 ** decimals;
    const rounded = Math.floor(Math.abs(result) * scale * (1 + 1e-15) + 0.5) / scale;
    return result < 0 && rounded ? -rounded : rounded;
  };

  window.SunoFormula = { parse, format, fields, read, calculate };
})();
