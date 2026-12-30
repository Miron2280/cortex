"""Навигация автономной карты. Данные не подставляются в исполняемый код."""

GRAPH = r"""
'use strict'
const D = JSON.parse(document.getElementById('model').textContent),
  A = D.atlas,
  F = D.delta.files,
  V = D.delta.version
const root = document.querySelector('main'),
  nav = document.querySelector('nav')
document.getElementById('repo').textContent = D.name + ' / ' + D.sha.slice(0, 10)
document.getElementById('stamp').textContent = 'Локальный снимок · ' + D.utc
function el(tag, cls, ...kids) {
  let a = document.createElement(tag)
  if (cls) a.className = cls
  for (let x of kids) if (x != null) a.append(x)
  return a
}
const box = (...a) => el('div', 'panel', ...a),
  h = (x) => el('h2', '', x),
  p = (x) => el('p', '', x),
  mut = (x) => el('small', '', x),
  bold = (x) => el('b', '', x),
  tag = (x) => el('span', 'tag', x),
  row = (...a) => el('div', 'row', ...a),
  stack = (...a) => el('div', 'stack', ...a),
  details = (name, ...a) => el('details', '', el('summary', '', name), ...a)
function button(name, run, sub) {
  let b = el('button', '', name, sub ? mut(sub) : null)
  b.onclick = run
  return b
}
function intro(title, info) {
  root.replaceChildren(el('h1', '', title), p(info))
}
const names = {
    file: 'Файлы',
    test: 'Тесты',
    symbol: 'Символы',
    module: 'Модули',
    http: 'HTTP',
    sql: 'Таблицы',
    concept: 'Бизнес-понятия',
    business_status: 'Статусы понятий',
  },
  type = (n) => names[n.kind] || n.kind
const states = new Map()
function addBusiness(layer) {
  if (!layer) return 'Только коммит.'
  let conflicts = 0, regressions = 0
  for (const n of layer.nodes) {
    A.nodes.push(n)
    A.counts[n.kind] = (A.counts[n.kind] || 0) + 1
    if (n.kind === 'business_status') states.set(n.status, n.name)
    else if (n.status === 'CONFLICT') conflicts++
    else if (n.status === 'REGRESSION') regressions++
  }
  // Предупреждение не должно теряться на последней странице исходящих связей.
  A.edges.unshift(...layer.edges)
  let note = 'Код из коммита, бизнес-понятия из локального реестра.'
  if (conflicts) note += ' Конфликты: ' + conflicts + '.'
  if (regressions) note += ' Регрессии: ' + regressions + '.'
  if (layer.limited) note += ' Часть понятий или источников не показана.'
  return note
}
const basis = addBusiness(A.business)
const locationOf = (n) => n.path + (n.line ? ':' + n.line : '')
function info(n) {
  if (n.kind === 'concept') return [type(n), n.scope, states.get(n.status)].filter(Boolean).join(' · ')
  if (n.kind === 'business_status') return type(n) + ' · ' + n.status
  return type(n) + (n.path ? ' · ' + locationOf(n) : '')
}
function impact(n) {
  if (n.kind !== 'concept') return null
  const variants = 'Вариантов: ' + (n.variations ?? '—') + ' · '
  if (!n.compared) return p(variants + (n.compared === 0 ? 'Нет сопоставленных строк' : 'Нет данных о сравнении'))
  return p(variants + 'Сравнено строк: ' + n.compared + ' · Расхождений: ' + (n.different ?? '—') +
    ' · Переходов через порог: ' + (n.flips ?? '—'))
}
const ins = A.nodes.map(() => []),
  outs = A.nodes.map(() => [])
const text = A.nodes.map((n) =>
  (n.status ? [n.name, n.scope, n.status, states.get(n.status)].join(' ') : n.name + ' ' + n.path).toLowerCase(),
)
for (let [s, t, r, l] of A.edges) {
  if (A.nodes[t].kind === 'concept') {
    const alias = r.slice('source:'.length)
    text[t] += ' ' + (alias + ' ' + A.nodes[s].path).toLowerCase()
    r = 'Источник: ' + alias
  } else if (A.nodes[t].kind === 'business_status') r = 'Статус'
  outs[s].push([t, r, l])
  ins[t].push([s, r, l])
}
let current = A.nodes.findIndex((n) => n.name === D.focus)
if (current < 0)
  current = Math.max(
    0,
    A.nodes.findIndex((n) => n.kind === 'module'),
  )
function compact(list) {
  let groups = new Map()
  for (let [i, role, line] of list) {
    let key = i + '|' + role
    if (!groups.has(key)) groups.set(key, [i, role, []])
    if (line) groups.get(key)[2].push(line)
  }
  return [...groups.values()].map(([i, k, ls]) => [
    i,
    k,
    ls.slice(0, 4).join(', ') + (ls.length > 4 ? ' … ' + ls.length + ' мест' : ''),
  ])
}
for (let v of [ins, outs]) v.forEach((xs, i) => (v[i] = compact(xs)))
let back = [],
  observer = null
const paths = new Map(A.nodes.map((n, i) => [n.kind === 'file' || n.kind === 'test' ? n.path : null, i]))
function visit(i) {
  if (i !== current) {
    back.push(current)
    current = i
  }
  show(0)
}
function wire(area) {
  let svg = area.querySelector('svg'),
    cx = area.querySelector('.center')
  if (!svg || !cx) return
  let draw = () => {
    svg.replaceChildren()
    let origin = area.getBoundingClientRect(),
      to = cx.getBoundingClientRect()
    for (let x of area.querySelectorAll('button[data-side]')) {
      let pos = x.getBoundingClientRect(),
        left = x.dataset.side === 'in'
      let path = document.createElementNS(svg.namespaceURI, 'path')
      let a = (left ? pos.right : to.right) - origin.left,
        b = (left ? to.left : pos.left) - origin.left,
        y = left ? pos : to,
        z = left ? to : pos,
        u = y.top - origin.top + y.height / 2,
        v = z.top - origin.top + z.height / 2,
        m = (a + b) / 2
      path.setAttribute('d', `M${a} ${u} C${m} ${u},${m} ${v},${b} ${v} m-4 -3 l4 3 -4 3`)
      path.setAttribute('fill', 'none')
      path.setAttribute('stroke', 'var(--muted)')
      svg.append(path)
    }
  }
  observer?.disconnect()
  observer = new ResizeObserver(draw)
  observer.observe(area)
  draw()
}
function paginate(target, items, make, step) {
  let offset = 0
  function draw() {
    target.replaceChildren()
    if (!items.length) target.append(p('Нет совпадений'))
    for (let i of items.slice(offset, offset + step)) target.append(make(i))
    if (items.length > step) {
      let controls = row()
      if (offset)
        controls.append(
          button('Назад', () => {
            offset -= step
            draw()
          }),
        )
      if (offset + step < items.length)
        controls.append(
          button('Дальше', () => {
            offset += step
            draw()
          }),
        )
      target.append(controls)
    }
    target.scrollTop = 0
    if (target.closest('.map')) wire(target.closest('.map'))
  }
  draw()
}
function graph() {
  intro(
    'Карта проекта',
    A.nodes.length.toLocaleString('ru') +
      ' узлов · ' +
      A.edges.length.toLocaleString('ru') +
      ' связей. Повторы сгруппированы. ' + basis +
      ' Направление: источник → адресат. Каталог не обязательно соответствует отдельному сервису.',
  )
  if (!A.nodes.length) return
  let n = A.nodes[current],
    query = el('input'),
    filter = el('select'),
    list = el('div', 'stack list'),
    summary = p(''),
    left = stack(),
    right = stack()
  query.placeholder = A.counts.concept ? 'Имя, путь, маршрут, таблица, понятие или статус' : 'Имя, путь, маршрут или таблица'
  query.setAttribute('aria-label', 'Поиск узла')
  filter.setAttribute('aria-label', 'Тип узла')
  filter.add(new Option('Все типы', ''))
  for (let [k, v] of Object.entries(names))
    if (A.counts[k]) filter.add(new Option(v + ' · ' + A.counts[k], k))
  function find() {
    let q = query.value.toLowerCase(),
      out = []
    text.forEach((s, i) => {
      if ((!filter.value || A.nodes[i].kind === filter.value) && s.includes(q)) out.push(i)
    })
    if (q && out.length > 1)
      out.sort(
        (i, j) => Number(A.nodes[j].name.toLowerCase() === q) - Number(A.nodes[i].name.toLowerCase() === q),
      )
    summary.textContent = 'Найдено: ' + out.length
    paginate(list, out, (i) => button(A.nodes[i].name, () => visit(i), info(A.nodes[i])), 25)
  }
  query.oninput = filter.onchange = find
  find()
  function neighbor(side, [i, r, l]) {
    let b = button(A.nodes[i].name, () => visit(i), r + (l ? ' · стр. ' + l : '') + ' · ' + info(A.nodes[i]))
    b.dataset.side = side
    return b
  }
  paginate(left, ins[current], (e) => neighbor('in', e), 6)
  paginate(right, outs[current], (e) => neighbor('out', e), 6)
  let center = el('div', 'center', bold(n.name), mut(info(n)))
  let map = el(
    'div',
    'map',
    stack(h('Входящие · ' + ins[current].length), left),
    center,
    stack(h('Исходящие · ' + outs[current].length), right),
  )
  map.prepend(document.createElementNS('http://www.w3.org/2000/svg', 'svg'))
  let actions = row(tag(n.name), mut(locationOf(n)))
  if (back.length)
    actions.prepend(
      button('← Вернуться', () => {
        current = back.pop()
        show(0)
      }),
    )
  if (F.some((f) => f.path === n.path)) actions.append(button('К правке', () => show(1, n.path)))
  root.append(
    row(query, filter),
    el(
      'div',
      'grid',
      stack(summary, list),
      stack(
        box(actions, map, impact(n)),
        details(
          'Покрытие и ограничения карты',
          p('Уровень анализа по файлам. Фрагментарный разбор не доказывает отсутствие зависимостей.'),
          A.business ? p('Разные варианты расчёта могут давать одинаковый результат. Расхождения и переходы через порог относятся только к сопоставленным строкам.') : null,
          ...(A.coverage?.languages ?? []).map(({ language, level, files, partial }) =>
            row(bold(language), tag(['текст', 'структура', 'синтаксис', 'семантика', 'предметные связи'][level] ?? 'факты'),
              mut('файлов: ' + files + ' · с ограничениями: ' + partial)),
          ),
          A.coverage?.next_offset ? p('Ещё языки: workbench depth с offset ' + A.coverage.next_offset) : null,
          p('Пропущено при индексации: ' + (A.coverage?.skipped ?? 'нет данных')),
          p(
            'Неразрешённые и неоднозначные ссылки не выданы за подтверждённые. Пустая ветка не доказывает отсутствие зависимостей.',
          ),
          ...Object.entries(A.issues).map(([k, v]) => p(k + ' · ' + v)),
        ),
      ),
    ),
  )
  wire(map)
}
"""
