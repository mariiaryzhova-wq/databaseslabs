'use strict';
/* Лабораторна робота №1. Клієнтська частина «MainForm».
   ds — аналог ADO.NET DataSet: локальна копія таблиць БД, у якій зберігаються
   зміни (додані / змінені / видалені рядки) до їх запису в БД. */

const META = JSON.parse(document.getElementById('meta-data').textContent);
const ORDER = META.order;            // ['category', 'book', 'book_copy']
const T = META.tables;
const ds = {};                       // ds[table] = {rows: [{v: {...}, st: 'u'|'a'|'m'}], deleted: [pk], pos, dpos}
let nextTempId = -1;                 // тимчасові ключі нових рядків (як AutoIncrementSeed = -1 у DataSet)
let view = 'book';                   // поточне подання
let statusMsg = '';
const root = document.getElementById('view');

const ICONS = {
  first: '<svg viewBox="0 0 16 16"><path fill="currentColor" d="M3 2h2v12H3zM13 2v12L6 8z"/></svg>',
  prev:  '<svg viewBox="0 0 16 16"><path fill="currentColor" d="M12 2v12L4 8z"/></svg>',
  next:  '<svg viewBox="0 0 16 16"><path fill="currentColor" d="M4 2v12l8-6z"/></svg>',
  last:  '<svg viewBox="0 0 16 16"><path fill="currentColor" d="M11 2h2v12h-2zM3 2l7 6-7 6z"/></svg>',
  add:   '<svg viewBox="0 0 16 16"><path fill="currentColor" d="M6 1h4v5h5v4h-5v5H6v-5H1V6h5z"/></svg>',
  del:   '<svg viewBox="0 0 16 16"><path fill="currentColor" d="M3 1.5 8 6.5l5-5L14.5 3 9.5 8l5 5-1.5 1.5-5-5-5 5L1.5 13l5-5-5-5z"/></svg>',
  save:  '<svg viewBox="0 0 16 16"><path fill="currentColor" d="M2 1h10l3 3v11H2zm3 1v4h6V2zm-1 7v5h8V9z"/></svg>',
};

/* ───────────── допоміжні функції ───────────── */
function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === 'class') e.className = v;
    else if (k === 'html') e.innerHTML = v;            // лише для вбудованих SVG-іконок
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (v === true) e.setAttribute(k, '');
    else e.setAttribute(k, v);
  }
  for (const c of kids.flat()) {
    if (c == null || c === false) continue;
    e.append(c.nodeType ? c : document.createTextNode(String(c)));
  }
  return e;
}
const today = () => new Date().toISOString().slice(0, 10);
const pkOf = t => T[t].pk;
const clamp = (i, n) => Math.max(0, Math.min(i, n - 1));

function setStatus(msg) { statusMsg = msg; updateStatus(); }

function dirtyCounts() {
  let added = 0, modified = 0, deleted = 0;
  for (const t of ORDER) {
    added += ds[t].rows.filter(r => r.st === 'a').length;
    modified += ds[t].rows.filter(r => r.st === 'm').length;
    deleted += ds[t].deleted.length;
  }
  return { added, modified, deleted, total: added + modified + deleted };
}

function updateStatus() {
  const d = dirtyCounts();
  const msgEl = document.getElementById('status-msg');
  const cntEl = document.getElementById('status-count');
  msgEl.replaceChildren(statusMsg || 'Готово');
  if (d.total) {
    cntEl.replaceChildren(h('span', { class: 'dirty' },
      `Незбережені зміни: додано ${d.added}, змінено ${d.modified}, видалено ${d.deleted}`));
  } else {
    const n = ORDER.reduce((s, t) => s + ds[t].rows.length, 0);
    cntEl.replaceChildren(`Таблиць: ${ORDER.length} · Записів: ${n} · Усі зміни збережено`);
  }
}

/* ───────────── діалогові вікна ───────────── */
function showDialog({ title, message, buttons, kind }) {
  return new Promise(resolve => {
    const done = v => { overlay.remove(); resolve(v); };
    const btns = buttons || [{ text: 'OK', value: 'ok', primary: true }];
    const box = h('div', { class: 'dialog' + (kind === 'error' ? ' error' : ''), role: 'dialog', 'aria-modal': 'true' },
      h('h3', {}, title), h('p', {}, message),
      h('div', { class: 'btns' }, btns.map(b =>
        h('button', { class: 'btn' + (b.primary ? ' primary' : ''), type: 'button', 'data-value': b.value, onclick: () => done(b.value) }, b.text))));
    const overlay = h('div', { class: 'overlay' }, box);
    overlay.addEventListener('keydown', e => { if (e.key === 'Escape') done(btns[btns.length - 1].value); });
    document.body.append(overlay);
    (box.querySelector('.primary') || box.querySelector('button')).focus();
  });
}
const askYesNo = (title, message) => showDialog({
  title, message, buttons: [{ text: 'Так', value: true, primary: true }, { text: 'Ні', value: false }],
}).then(Boolean);

/* ───────────── робота з DataSet ───────────── */
async function fill(table) {                       // аналог TableAdapter.Fill(dataSet.table)
  const resp = await fetch('/api/' + table);
  const data = await resp.json();
  const prev = ds[table];
  ds[table] = {
    rows: data.rows.map(v => ({ v, st: 'u' })), deleted: [],
    pos: prev ? prev.pos : 0, dpos: prev ? prev.dpos : 0,
  };
}
const fillAll = () => Promise.all(ORDER.map(fill));

function rowsOf(table, filter) { return ds[table].rows.filter(filter || (() => true)); }

function newRow(table, extra) {
  const v = { [pkOf(table)]: nextTempId-- };
  for (const c of T[table].cols) {
    if (c.kind === 'pk') continue;
    if (c.default !== undefined) v[c.name] = c.default;
    else if (c.kind === 'date') v[c.name] = today();
    else if (c.kind === 'fk') { const p = ds[c.ref].rows[0]; v[c.name] = p ? p.v[pkOf(c.ref)] : null; }
    else if (c.kind === 'int') v[c.name] = c.name === 'publication_year' ? new Date().getFullYear() : null;
    else v[c.name] = '';
  }
  return { v: Object.assign(v, extra || {}), st: 'a' };
}

function validateAll() {                           // перевірка обов'язкових полів перед збереженням
  for (const t of ORDER) {
    const rows = ds[t].rows.filter(r => r.st !== 'u');
    for (const r of rows) {
      for (const c of T[t].cols) {
        const x = r.v[c.name];
        if (c.required && c.kind !== 'pk' && (x === null || x === '' || x === undefined || Number.isNaN(x))) {
          const n = ds[t].rows.indexOf(r) + 1;
          return `Таблиця «${T[t].title}», запис ${n}: поле «${c.label}» є обов’язковим.`;
        }
      }
    }
  }
  return null;
}

function collectChanges() {
  const out = {};
  for (const t of ORDER) {
    out[t] = {
      added: ds[t].rows.filter(r => r.st === 'a').map(r => r.v),
      modified: ds[t].rows.filter(r => r.st === 'm').map(r => r.v),
      deleted: ds[t].deleted.slice(),
    };
  }
  return out;
}

/* ───────────── обробники подій меню та форми ───────────── */
async function onSave() {                          // аналог TableAdapter.Update(dataSet) + повідомлення
  const problem = validateAll();
  if (problem) { await showDialog({ title: 'Некоректні дані', message: problem, kind: 'error' }); return false; }
  if (dirtyCounts().total === 0) { setStatus('Немає змін для збереження.'); return true; }
  const keep = Object.fromEntries(ORDER.map(t => {
    const cur = rowsOf(t)[ds[t].pos];
    return [t, cur ? cur.v[pkOf(t)] : null];
  }));
  let data;
  try {
    const resp = await fetch('/api/update', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(collectChanges()),
    });
    data = await resp.json();
  } catch (e) { data = { ok: false, message: 'Не вдалося з’єднатися із сервером.' }; }
  if (!data.ok) {
    await showDialog({ title: 'Помилка збереження', message: data.message, kind: 'error' });
    setStatus('Збереження скасовано СУБД (транзакцію відкочено). Зміни залишились у DataSet.');
    return false;
  }
  await fillAll();
  for (const t of ORDER) {                         // повертаємо позицію курсору на той самий запис
    const key = keep[t] !== null && data.idmap[t][String(keep[t])] !== undefined ? data.idmap[t][String(keep[t])] : keep[t];
    const i = rowsOf(t).findIndex(r => r.v[pkOf(t)] === key);
    ds[t].pos = i >= 0 ? i : clamp(ds[t].pos, rowsOf(t).length);
    ds[t].dpos = clamp(ds[t].dpos, rowsOf(t).length);
  }
  render();
  setStatus('Зміни успішно збережено в базі даних.');
  return true;
}

async function onReject() {                        // аналог DataSet.RejectChanges()
  if (dirtyCounts().total === 0) { setStatus('Незбережених змін немає.'); return; }
  if (!(await askYesNo('Скасування змін', 'Відхилити всі незбережені зміни та перечитати дані з БД?'))) return;
  await fillAll(); render(); setStatus('Незбережені зміни скасовано.');
}

async function onExit() {                          // аналог exitToolStripMenuItem_Click + Form1_FormClosing
  if (dirtyCounts().total > 0) {
    const r = await showDialog({
      title: 'Вихід із програми', message: 'Є незбережені зміни. Зберегти їх перед виходом?',
      buttons: [{ text: 'Так', value: 'yes', primary: true }, { text: 'Ні', value: 'no' }, { text: 'Скасувати', value: 'cancel' }],
    });
    if (r === 'cancel') return;
    if (r === 'yes' && !(await onSave())) return;
  }
  window.removeEventListener('beforeunload', onBeforeUnload);
  root.replaceChildren(h('div', { class: 'exit-screen' },
    h('h2', {}, 'Роботу із застосунком завершено'),
    h('p', {}, 'З’єднання з базою даних закрито. Дані збережено.'),
    h('button', { class: 'btn primary', type: 'button', onclick: () => location.reload() }, 'Запустити знову')));
  setStatus('Вихід виконано.');
}

function onBeforeUnload(e) {                       // аналог Form1_FormClosing
  if (dirtyCounts().total > 0) { e.preventDefault(); e.returnValue = ''; }
}

function onMenuView(name) {                        // аналог roomsToolStripMenuItem_Click тощо
  view = name; render();
  setStatus({ category: 'Таблиця «Категорії»', book: 'Таблиця «Книги»', book_copy: 'Таблиця «Примірники»',
              all: 'Огляд усіх таблиць', master: 'Форма «Книга – примірники»' }[name]);
}

/* ───────────── навігатор (аналог BindingNavigator) ───────────── */
function buildNavigator(b, { onMove, onAdd, onDelete, onSave: save, alone }) {
  const count = () => rowsOf(b.table, b.filter).length;
  const pos = h('input', { class: 'pos', type: 'text', inputmode: 'numeric', 'aria-label': 'Поточна позиція' });
  const of = h('span', { class: 'of' });
  const btn = (icon, title, cls, fn) => h('button', { class: 'nb ' + (cls || ''), type: 'button', title, 'aria-label': title, html: ICONS[icon], onclick: fn });
  const bFirst = btn('first', 'Перший запис', '', () => go(0));
  const bPrev = btn('prev', 'Попередній запис', '', () => go(ds[b.table][b.key] - 1));
  const bNext = btn('next', 'Наступний запис', '', () => go(ds[b.table][b.key] + 1));
  const bLast = btn('last', 'Останній запис', '', () => go(count() - 1));
  function go(i) { ds[b.table][b.key] = clamp(i, count()); onMove(); }
  pos.addEventListener('keydown', e => { if (e.key === 'Enter') go(parseInt(pos.value, 10) - 1); });
  const el = h('div', { class: 'navigator' + (alone ? ' alone' : '') },
    bFirst, bPrev, pos, of, bNext, bLast, h('span', { class: 'sep' }),
    btn('add', 'Додати запис', 'add', onAdd), btn('del', 'Видалити поточний запис', 'del', onDelete),
    save ? btn('save', 'Зберегти зміни', 'save', save) : null);
  el.update = () => {
    const n = count(), p = n ? clamp(ds[b.table][b.key], n) : -1;
    pos.value = n ? p + 1 : 0; of.textContent = `для ${n}`;
    bFirst.disabled = bPrev.disabled = p <= 0;
    bNext.disabled = bLast.disabled = p < 0 || p >= n - 1;
  };
  el.update();
  return el;
}

/* ───────────── редактор клітинки ───────────── */
function parseValue(c, raw) {
  if (c.kind === 'int' || c.kind === 'fk') { const n = parseInt(raw, 10); return Number.isNaN(n) ? null : n; }
  if (c.kind === 'real') { const n = parseFloat(raw); return Number.isNaN(n) ? null : n; }
  return raw;
}

function makeEditor(c, row, onChange, cls) {
  const val = row.v[c.name];
  let el;
  if (c.kind === 'fk') {
    el = h('select', { class: cls },
      ds[c.ref].rows.map(r => h('option', { value: r.v[pkOf(c.ref)] }, r.v[T[c.ref].label_field])));
    el.value = val;
  } else if (c.kind === 'enum') {
    el = h('select', { class: cls }, c.options.map(o => h('option', { value: o }, o)));
    el.value = val;
  } else {
    const type = c.kind === 'int' || c.kind === 'real' ? 'number' : 'text';
    el = h('input', { class: (cls || '') + ' c-' + c.name, type, placeholder: c.kind === 'date' ? 'РРРР-ММ-ДД' : false, maxlength: c.kind === 'date' ? '10' : false, step: c.kind === 'real' ? '0.01' : c.kind === 'int' ? '1' : false, min: c.kind === 'real' || c.kind === 'int' ? '0' : false });
    el.value = val == null ? '' : val;
  }
  el.setAttribute('aria-label', c.label);
  const upd = () => {
    row.v[c.name] = parseValue(c, el.value);
    if (row.st === 'u') row.st = 'm';
    onChange(row);
  };
  el.addEventListener(c.kind === 'fk' || c.kind === 'enum' || c.kind === 'date' ? 'change' : 'input', upd);
  return el;
}

/* ───────────── панель «таблиця + навігатор» (DataGridView + BindingNavigator) ───────────── */
function buildPanel(table, o = {}) {
  const key = o.key || 'pos';
  const b = { table, key, filter: o.filter };
  const cols = T[table].cols.filter(c => !(o.hideCols || []).includes(c.name));
  const rows = rowsOf(table, o.filter);
  const tbody = h('tbody');
  const trs = [];
  rows.forEach((row, i) => {
    const tr = h('tr', { class: 'st-' + row.st });
    tr.append(h('td', { class: 'rh' }));
    for (const c of cols) {
      if (c.kind === 'pk') { tr.append(h('td', { class: 'pkc' }, row.v[c.name] < 0 ? '(нов.)' : row.v[c.name])); continue; }
      tr.append(h('td', {}, makeEditor(c, row, () => { tr.className = tr.className.replace(/st-\w/, 'st-' + row.st); updateStatus(); })));
    }
    tr.addEventListener('focusin', () => select(i, false));
    tr.addEventListener('mousedown', () => select(i, false));
    trs.push(tr); tbody.append(tr);
  });
  const head = h('tr', {}, h('th', { class: 'rh' }), cols.map(c => h('th', {}, c.label)));
  const wrap = h('div', { class: 'grid-wrap', style: `max-height:${o.height || 380}px` },
    h('table', { class: 'grid' }, h('thead', {}, head), tbody));
  if (!rows.length) wrap.append(h('div', { class: 'empty-note' }, 'Немає записів.'));
  let nav = null;

  function select(i, scroll = true) {
    ds[table][key] = i;
    trs.forEach((tr, j) => tr.classList.toggle('current', j === i));
    if (nav) nav.update();
    if (scroll && trs[i]) trs[i].scrollIntoView({ block: 'nearest' });
  }
  const add = () => {
    ds[table].rows.push(newRow(table, o.defaults && o.defaults()));
    ds[table][key] = rowsOf(table, o.filter).length - 1;
    render();
    const f = document.querySelector(`[data-panel="${o.id || table}"] tr.current input:not([readonly]), [data-panel="${o.id || table}"] tr.current select`);
    if (f) f.focus();
  };
  const del = async () => {
    const cur = rowsOf(table, o.filter)[ds[table][key]];
    if (!cur) return;
    if (!(await askYesNo('Видалення запису', `Видалити поточний запис таблиці «${T[table].title}»?`))) return;
    const k = cur.v[pkOf(table)];
    ds[table].rows.splice(ds[table].rows.indexOf(cur), 1);
    if (cur.st !== 'a') ds[table].deleted.push(k);
    ds[table][key] = clamp(ds[table][key], rowsOf(table, o.filter).length);
    render(); setStatus('Запис позначено до видалення. Натисніть «Зберегти», щоб записати зміни в БД.');
  };
  if (o.nav !== false) nav = buildNavigator(b, { onMove: () => select(ds[table][key]), onAdd: add, onDelete: del, onSave, alone: false });
  select(clamp(ds[table][key], rows.length), false);
  const panel = h('section', { class: 'panel', 'data-panel': o.id || table },
    o.caption === null ? null : h('h2', {}, o.caption || T[table].title), wrap, nav);
  panel.addRow = add; panel.delRow = del;
  return panel;
}

/* ───────────── форма «Книга – примірники» (головна/підпорядкована таблиці) ───────────── */
function buildMaster() {
  const books = rowsOf('book');
  const wrap = h('div', {});
  if (!books.length) {
    wrap.append(h('p', { class: 'empty-note' }, 'У таблиці «Книги» немає записів.'),
      h('button', { class: 'btn', type: 'button', onclick: () => { ds.book.rows.push(newRow('book')); ds.book.pos = 0; render(); } }, 'Додати книгу'));
    return wrap;
  }
  ds.book.pos = clamp(ds.book.pos, books.length);
  const cur = books[ds.book.pos];
  const b = { table: 'book', key: 'pos' };
  const nav = buildNavigator(b, {
    onMove: () => { ds.book.dpos = 0; render(); },
    onAdd: () => { ds.book.rows.push(newRow('book')); ds.book.pos = rowsOf('book').length - 1; render(); },
    onDelete: async () => {
      if (!(await askYesNo('Видалення запису', 'Видалити поточну книгу?'))) return;
      ds.book.rows.splice(ds.book.rows.indexOf(cur), 1);
      if (cur.st !== 'a') ds.book.deleted.push(cur.v.book_id);
      ds.book.pos = clamp(ds.book.pos, rowsOf('book').length);
      render(); setStatus('Книгу позначено до видалення. Спершу видаліть її примірники, інакше СУБД відхилить операцію.');
    },
    onSave,
    alone: false,
  });
  const fields = h('div', { class: 'detailform' }, T.book.cols.map(c => {
    const ed = c.kind === 'pk'
      ? h('input', { type: 'text', readonly: true, value: cur.v[c.name] < 0 ? '(новий)' : cur.v[c.name] })
      : makeEditor(c, cur, () => updateStatus());
    return h('div', { class: 'field' }, h('label', {}, c.label), ed);
  }));
  const master = h('section', { class: 'panel', 'data-panel': 'master' },
    h('h2', {}, 'Книга'), nav, fields);
  const detail = buildPanel('book_copy', {
    id: 'detail', key: 'dpos', filter: r => r.v.book_id === cur.v.book_id, hideCols: ['book_id'],
    defaults: () => ({ book_id: cur.v.book_id }), nav: false, caption: null, height: 240,
  });
  const copies = rowsOf('book_copy', r => r.v.book_id === cur.v.book_id).length;
  const sub = h('div', { class: 'sub-head' },
    h('h2', {}, `Примірники книги «${cur.v.title || 'нова книга'}» (${copies})`),
    h('div', { class: 'sub-actions' },
      h('button', { class: 'btn small', type: 'button', onclick: () => detail.addRow() }, 'Додати примірник'),
      h('button', { class: 'btn small', type: 'button', onclick: () => detail.delRow() }, 'Видалити примірник')));
  const confirmBtn = h('button', { class: 'btn primary', type: 'button', onclick: onConfirmChanges }, 'Підтвердити зміни');
  wrap.append(master, sub, detail, h('div', { class: 'actions' }, confirmBtn));
  return wrap;
}

async function onConfirmChanges() {                // аналог button1_Click («Підтвердити зміни»)
  if (await askYesNo('Зміна даних', 'Ви дійсно хочете підтвердити зміни?')) await onSave();
}

/* ───────────── відображення поточного подання ───────────── */
function render() {
  document.querySelectorAll('.menu-list [data-view]').forEach(b => b.classList.toggle('active', b.dataset.view === view));
  root.replaceChildren();
  if (view === 'all') {
    for (const t of ORDER) root.append(buildPanel(t, { height: 150 }));
  } else if (view === 'master') {
    root.append(buildMaster());
  } else {
    root.append(buildPanel(view, { height: 420 }));
  }
  updateStatus();
}

/* ───────────── ініціалізація (аналог Form1_Load) ───────────── */
async function onLoad() {
  document.querySelectorAll('.menu').forEach(m => {
    m.querySelector('.menu-btn').addEventListener('click', e => {
      const was = m.classList.contains('open');
      document.querySelectorAll('.menu').forEach(x => x.classList.remove('open'));
      if (!was) m.classList.add('open');
      e.stopPropagation();
    });
  });
  document.addEventListener('click', () => document.querySelectorAll('.menu').forEach(x => x.classList.remove('open')));
  document.querySelectorAll('.menu-list [data-view]').forEach(b => b.addEventListener('click', () => onMenuView(b.dataset.view)));
  document.querySelector('[data-cmd="save"]').addEventListener('click', onSave);
  document.querySelector('[data-cmd="reject"]').addEventListener('click', onReject);
  document.querySelector('[data-cmd="exit"]').addEventListener('click', onExit);
  document.addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); onSave(); } });
  window.addEventListener('beforeunload', onBeforeUnload);
  await fillAll();
  render();
  setStatus('З’єднання з БД встановлено, дані завантажено.');
}
onLoad();
