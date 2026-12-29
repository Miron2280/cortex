"""Вкладки автономной карты. Данные не подставляются в исполняемый код."""

VIEWS = r"""
function fileButton(path, label) {
  return button(label || path, () => show(1, path))
}
function changes(selected) {
  intro(
    'Изменения · ' + F.length + ' файлов',
    (V.mode === 'worktree' ? 'От HEAD до файлов на диске' : 'Коммит и его первый родитель') +
      ' · ' +
      (V.base || '').slice(0, 10) +
      ' · Неотслеживаемые вне проверки: ' +
      (V.untracked_excluded ?? '—') +
      ' · Пропущено: ' +
      (V.skipped || 0) +
      '. Действуют фильтры, длинные строки сокращены. Для локального использования.',
  )
  if (!F.length) return
  const list = el('div', 'stack list'),
    content = el('div'),
    query = el('input')
  query.placeholder = 'Фильтр по пути'
  query.setAttribute('aria-label', 'Фильтр изменений')
  const select = (f) => {
    content.replaceChildren()
    let title = row(bold(f.path), tag('+' + f.added + '  −' + f.removed))
    if (paths.has(f.path)) title.append(button('На карту', () => visit(paths.get(f.path))))
    content.append(
      box(
        title,
        p(
          f.before +
            ' → ' +
            f.lines +
            ' строк' +
            (f.partial ? ' · Неполный разбор' : '') +
            (f.eol_only ? ' · Только окончания строк' : ''),
        ),
      ),
    )
    let linked = details(
      'Кого проверить · ' + f.impacted.length + (f.limited ? '+' : ''),
      p('Статические ссылки на файл снимка. Не измерение покрытия.'),
      stack(
        ...f.impacted.map((x) =>
          button(
            x.path + ':' + x.line,
            () => {
              if (paths.has(x.path)) visit(paths.get(x.path))
            },
            x.kind + ' · ' + x.symbol,
          ),
        ),
      ),
    )
    content.append(linked)
    let diff = el('pre', 'diff')
    diff.tabIndex = 0
    diff.setAttribute('aria-label', 'Построчное сравнение')
    let position = 0
    function paint() {
      diff.replaceChildren()
      for (let l of f.diff.slice(position, position + 400))
        diff.append(
          el('span', l[0] === '+' ? 'add' : l[0] === '-' ? 'del' : l[0] === '@' ? 'hunk' : '', l || ' '),
        )
      diff.scrollTop = 0
      controls.replaceChildren()
      if (position)
        controls.append(
          button('Назад', () => {
            position -= 400
            paint()
          }),
        )
      controls.append(mut('Строк diff: ' + f.diff.length + ' · с ' + Math.min(position + 1, f.diff.length)))
      if (position + 400 < f.diff.length)
        controls.append(
          button('Дальше', () => {
            position += 400
            paint()
          }),
        )
    }
    let controls = row()
    paint()
    content.append(box(controls, diff))
  }
  let find = () =>
    paginate(
      list,
      F.filter((f) => f.path.toLowerCase().includes(query.value.toLowerCase())),
      (f) =>
        button(
          f.path,
          () => select(f),
          '+' + f.added + '  −' + f.removed + ' · ' + f.findings.length + ' замеч.',
        ),
      40,
    )
  query.oninput = find
  find()
  root.append(el('div', 'grid', stack(query, list), content))
  select(F.find((f) => f.path === selected) || F[0])
}
function quality() {
  const count = F.reduce((s, f) => s + f.findings.length, 0)
  intro(
    'Проверка дельты · ' + count + ' сигналов',
    'Пороги проекта: файл ' +
      D.delta.policy.file_lines +
      ' строк, функция ' +
      D.delta.policy.function_lines +
      ' строк, ветвления ' +
      D.delta.policy.branches +
      '. Сигналы требуют проверки. Не полный аудит.',
  )
  for (let f of F.filter((x) => x.findings.length || x.partial))
    root.append(
      box(
        row(fileButton(f.path), mut(f.partial ? 'Разбор неполный' : '')),
        ...f.findings.map((x) =>
          p(
            'Стр. ' +
              (x.line || '—') +
              ' · ' +
              x.rule +
              ' · ' +
              Object.entries(x)
                .filter(([k]) => !['rule', 'line'].includes(k))
                .map(([k, v]) => k + ': ' + (typeof v === 'object' ? JSON.stringify(v) : v))
                .join(' · '),
          ),
        ),
      ),
    )
  if (!count) root.append(p('В доступной дельте новых замечаний не найдено.'))
}
function memory() {
  intro('История проекта', 'Записи относятся к своему SHA. Решения со старой версией нужно перепроверить.')
  for (let s of D.events.studies)
    root.append(
      details(
        s.task + ' / ' + s.choice + ' · ' + s.sha.slice(0, 10),
        p(s.why),
        ...s.alternatives.map((x) => box(bold(x.name), p(x.benefit), p('Риск: ' + x.risk))),
      ),
    )
  for (let e of D.events.records)
    root.append(
      box(
        h(e.task + ' · ' + e.kind + ' · ' + e.topic),
        mut(e.date + ' · ' + e.sha.slice(0, 10)),
        p(e.note),
        mut(e.ref),
      ),
    )
  if (!D.events.records.length && !D.events.studies.length)
    root.append(box(p('Нет зарегистрированных решений и исследований. История коммитов показана отдельно.')))
  if (D.events.next_offset)
    root.append(p('Часть записей не показана. Продолжение: workbench memory, offset ' + D.events.next_offset))
  root.append(
    h('Коммиты · ' + D.log.length),
    ...D.log.map((x) => box(row(tag(x.sha.slice(0, 10)), mut(x.date), bold(x.subject)))),
  )
}
function coach() {
  intro('Инженерный разбор', 'Основания — текущие изменения и события проекта. Это не рейтинг разработчика.')
  let P = D.practice
  root.append(h('Обратная связь по проекту'))
  if (!P.periods.length)
    root.append(box(p('Нет событий для оценки динамики. История Git не заменяет журнал проверок.')))
  else
    root.append(
      box(
        ...P.periods.map((x) =>
          p(
            x.month +
              ' · замечания ' +
              (x.feedback || 0) +
              ' · отказы ' +
              (x.fail || 0) +
              ' · уточнения ' +
              (x.revise || 0) +
              ' · закрытия ' +
              (x.close || 0),
          ),
        ),
      ),
    )
  for (let s of P.recurring) root.append(p(s.task + ' · ' + s.item + ' · повторных отказов: ' + s.failures))
  for (let s of P.recommendations)
    root.append(
      box(h(s.exercise), p(s.measure), mut(s.signal + ' / ' + s.count + ' · ' + s.examples.join(', '))),
    )
  root.append(h('Где проверить решение · ' + D.advice.length))
  for (let s of D.advice)
    root.append(
      box(
        row(tag(s.rule), fileButton(s.path, s.path + ':' + s.line)),
        bold(s.action),
        p('Альтернатива: ' + s.alternative),
      ),
    )
}
function costs() {
  let o = D.observed
  intro('Работа с контекстом', o.basis)
  root.append(
    box(
      h('Повторная выдача'),
      p(
        'Вместо полного ответа выдано квитанций: ' +
          o.reuse.hits +
          '. Не отправлено знаков: ' +
          o.reuse.avoided_chars +
          '. Это не число токенов.',
      ),
    ),
  )
  if (!o.observed.length) root.append(p('Нет измеренных вызовов модели. Нулевой расход не подтверждён.'))
  for (let s of o.observed)
    root.append(
      box(
        h(s.source + ' · ' + s.measured + ' из ' + s.calls + ' измерено'),
        p(
          'Новые: ' +
            (s.fresh ?? '—') +
            ' · Из кеша: ' +
            (s.cached ?? '—') +
            ' · Запись кеша: ' +
            (s.written ?? '—') +
            ' · Выход: ' +
            (s.output ?? '—'),
        ),
      ),
    )
  for (let s of o.repeated)
    root.append(box(h(s.action + ' · повторов ' + s.repeats), p(s.chars + ' знаков одинаковых ответов')))
}
const tabs = [
  ['Карта', graph],
  ['Изменения', changes],
  ['Качество', quality],
  ['История', memory],
  ['Экспертиза', coach],
  ['Расходы', costs],
]
function show(i, arg) {
  observer?.disconnect()
  ;[...nav.children].forEach((b, k) => b.setAttribute('aria-pressed', String(i === k)))
  tabs[i][1](arg)
  window.scrollTo(0, 0)
}
tabs.forEach(([s], i) => nav.append(button(s, () => show(i))))
show(0)
"""
