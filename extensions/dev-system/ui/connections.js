function Connections({ data: d, params, select }) {
  const [name, setName] = useState(params.symbol ?? '')
  const [invalid, setInvalid] = useState(false)
  const follow = symbol => button(symbol, () => select(symbol), { key:symbol, variant:'secondary' })
  const search = event => {
    event.preventDefault()
    if (!/^[\p{L}_][\p{L}\p{N}_]{0,46}$/u.test(name) ||
        /token|passwd|password|secret|credential|private|api_?key|bearer|authorization|(?:^|_)(?:sk_|gh[pousr]_|glpat_|github_pat_|xox[baprs]_|AKIA|eyJ)|[a-z0-9]{28}/i.test(name)) {
      setInvalid(true)
      return
    }
    setInvalid(false)
    select(name)
  }
  const side = (name, key) => el('card',title(name,key),
    !d[key].length && hint('Нет доступных связей.'),
    d[key].map((x,i) => h('div', { key:i, className:'cx-edge' }, follow(x.symbol),
      h('span', null, `${label(x.relation)}, строка ${num(x.line)}`))),
    d[key+'_limited'] && hint('Показана только часть связей.'))
  return h('div', null,
    el('card',title('Поиск символа','search'),h('form', { className:'cx-search', onSubmit: search },
      h(Input, { value: name, 'aria-label': 'Имя символа', placeholder: 'Точное имя символа', maxLength: 47,
        onChange: e => { setName(e.target.value); setInvalid(false) } }),
      button('Найти', undefined, { type:'submit',className:'cx-action' }),
      params.symbol && button('К выбору', () => select(''), { variant: 'ghost' })),
    invalid && h('div', { role:'alert' }, 'Введите только идентификатор без пути и секретных данных.'),
    hint('Связи по коду снимка, не журнал вызовов. Чувствительные имена скрыты.')),
    d.choices ? (d.choices.length ? el('card',title('С чего начать'),el('info',d.choices.map(follow))) : hint('В снимке нет связанных определений.')) :
      d.candidates ? (!d.candidates.length ? hint('Определение не найдено. Проверьте имя и регистр.') :
        el('card','Уточните определение:', d.candidates.map((x,i) =>
          button(`${label(x.kind)} №${i+1}, строка ${num(x.line)}`, () => select(params.symbol, x.id), {key:x.id})),
        d.more && hint('Показаны первые восемь определений.'))) :
      el('network',side('Кто ссылается', 'incoming'),el('node', h('strong', null, params.symbol),
        h('span', null, `${label(d.kind)}, строка ${num(d.line)}`), d.partial && 'Разбор неполный'),
      side('На что ссылается', 'outgoing')))
}
