function Knowledge({ data: d }) {
  return h('div', null,
    el('tiles',
      h('div', null,title('Правила и исследования','rules'),line('Действующих правил', num(d.lessons)), line('Из них на другом SHA', num(d.recheck)),
        line('Исследований', num(d.studies)), line('Из них на другом SHA', num(d.older))),
      h('div', null,title('Решения','decisions'),line('Зафиксировано решений', num(d.decisions)), line('Отклонено вариантов', num(d.rejected)))),
    d.recent.length > 0 && el('card',title('Последние записи'),
    d.recent.map((r,i) => h('div', { key:i, className:'cx-reading' }, h('span', null, r.rejected ? 'Отклонён вариант' : 'Решение'),
      h('span', null, time(r.utc)), h('code', null, r.sha ?? '—'), !r.current && 'Другой SHA'))),
    hint('Для каждой темы учтена последняя действующая запись. Здесь показана только сводка.'))
}

function Quality({ data: d }) {
  const q = d.quality
  return h('div', null, el('tiles',
    h('div', null, title('По снимку','parsing'), line('Разобрано файлов', num(d.parsed)),
      line('Из них не полностью', num(d.partial)), line('Групп повторов в коде Python', num(q.groups)),
      line('Функций в этих группах', num(q.copies)), line('Наблюдений долга на этом SHA', num(q.seen))),
    h('div', null, title('Технический долг проекта','debt'),
      line('Открыто', num(q.debt.open ?? 0)), line('Отложено', num(q.debt.deferred ?? 0)),
      line('Устранено', num(q.debt.resolved ?? 0)), line('Последний импорт CI для SHA', q.ci ? label(q.ci) : 'Нет данных'),
      q.utc && hint(time(q.utc)))),
    hint('Только сохранённые результаты. Отсутствие наблюдений не означает, что проверка пройдена.'))
}

function Costs({ data }) {
  const { closed: c, direct: d } = data
  return el('tiles',
    h('div', null, title(`Hermes · интервалов ${c.count}`,'periods'),
      h('div', null, `Вход ${num(c.input_tokens)}, выход ${num(c.output_tokens)}`),
      h('div', null, `Кеш: чтение ${num(c.cache_read_tokens)}, запись ${num(c.cache_write_tokens)}`),
      h('div', null, `Вызовов API: ${num(c.api_call_count)}`),
      data.children?.count>0 && line('Из них у дочерних агентов',num(data.children.api_call_count)),
      data.children?.count>0 && line('Кеш дочерних, в составе общего',num(data.children.cache_read_tokens)),
      data.opened > 0 && h('div', null, `Открыто и не учтено: ${data.opened}`)),
    h('div', null, title(`Прямые вызовы · раундов ${d.count}`,'rounds'),
      h('div', null, `Вход ${num(d.input_total)}, выход ${num(d.output)}`),
      h('div', null, `Из входа в кеше: ${num(d.cached)}`)),
    h('div', null, title('Локальные чтения','local'),
      h('div', null, `Запросов ${num(data.reads)}, знаков ${num(data.chars)}`),
      data.saved!=null && line('Повторно не отправлено, зн.',num(data.saved))),
    data.observed?.length===0 && el('help','Пока нет вызовов с привязкой к этому проекту.'),
    data.clients?.map(r=>h('div',{key:'client-'+r.client},title('Источник · '+r.client),
      line('Режим',r.mode==='native'?'Локальный журнал':r.mode==='receipt'?'Квитанции':'Отключён'),
      r.mode==='native' && hint(r.read?`Сверка: ${new Date(r.read*1000).toLocaleString('ru-RU')} · Пропущено: ${num(r.skipped)}`:'Сверка ещё не выполнена'),
      !data.observed?.some(x=>x.source===r.client)&&hint('Нет показаний для проекта. Это не нулевой расход.'))),
    data.observed?.map(r=>h('div',{key:r.source},title(`Вызовы · ${r.source}`,'measured'),
      line('С показаниями',`${num(r.measured)} из ${num(r.calls)}`),line('Новый вход',num(r.fresh)),
      line('Из кеша',num(r.cached)),line('Запись кеша',num(r.written)),line('Выход',num(r.output)))))
}

function Readings({ rows }) {
  if (!rows.length) return el('card',title('Последние чтения','log'),hint('У проекта пока нет зарегистрированных чтений.'))
  return el('card',title('Последние чтения','log'),hint('Последние обращения к проекту. Размер ответа указан в знаках, не в токенах.'),
    rows.map((r,i) => h('div', { key:i, className:'cx-reading' },
      h('code',null, time(r.utc)),
      h('span', { style:{marginRight:'auto'} }, label(r.action)),
      h('span', null, `${num(r.chars)} зн.`), h('span', null, `${num(r.ms)} мс`))))
}

function Section({ data: d, params, go, ctx }) {
  switch (params.view) {
    case 'links': return h(PrivateSection,{d,ctx,view:params.view},
      h(Connections,{data:d.links,params,key:params.symbol,
      select:(symbol,node) => go('links', symbol ? {symbol, ...(node ? {node} : {})} : {}) }))
    case 'knowledge': return h(PrivateSection,{d,ctx,view:params.view},h(Knowledge, { data:d.knowledge }))
    case 'quality': return h(PrivateSection,{d,ctx,view:params.view},h(Quality, { data:d }))
    case 'costs': return h('div', null, h(Behavior,{d}),h(Costs, {data:d.costs}),
      hint('Токены по отдельным источникам, не денежный счёт. Прочерк — нет полных данных.'))
    case 'reads': return h(Readings, { rows:d.reads })
    default: return h(Changes, {data:d})
  }
}

const hex = data => Array.from(new Uint8Array(data), b => b.toString(16).padStart(2,'0')).join('')
async function fingerprint(value) {
  const bytes = new TextEncoder().encode(value)
  return hex(await crypto.subtle.digest('SHA-256', bytes)).slice(0,32)
}
async function ancestors(cwd, nonce) {
  if (!globalThis.crypto?.subtle || !cwd || !/^(?:[a-z]:[\\/]|\/(?!\/))/i.test(cwd)) return ''
  const path = cwd.replaceAll('\\','/').replace(/\/+$/, '')
  const parts = (/^[a-z]:/i.test(path) ? path.toLowerCase() : path).split('/')
  if (parts.some(p => p === '.' || p === '..')) return ''
  const keys = []
  while (parts.length > 1 && keys.length < 32) {
    keys.push(await fingerprint(`${nonce}:${parts.join('/')}`))
    parts.pop()
  }
  return keys.length ? [nonce,...keys].join('.') : ''
}

// Панель и Python-маршрут обновляются независимо. Не показывать ответ журнала
// как сводку и не выбирать его первый проект от имени пользователя.
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value)
const list = (items, valid) => Array.isArray(items) && items.every(valid)
const named = item => object(item) && typeof item.symbol === 'string'
const dated = item => object(item) && (!item.utc || typeof item.utc === 'string')
function validView(data, view) {
  const section = data[view]
  switch (view) {
    case 'project': return true
    case 'quality': return object(section?.debt) && dated(section)
    case 'knowledge': return list(section?.recent, dated)
    case 'costs': return validHistory(section?.history) && (section?.clients===undefined || list(section.clients,r=>object(r)&&['codex','claude'].includes(r.client)))&&object(section?.closed) && object(section?.direct) &&
      (section.observed===undefined || list(section.observed,r=>object(r)&&['hermes','hermes-child','codex','claude'].includes(r.source)))
    case 'reads': return list(section, dated)
    case 'links':
      if (!object(section)) return false
      if ('choices' in section) return list(section.choices, s => typeof s === 'string')
      if ('candidates' in section) return list(section.candidates, object)
      return list(section.incoming, named) && list(section.outgoing, named)
    default: return false
  }
}
function snapshot(data, request) {
  const invalid = {error:'format'}
  if (!object(data)) return invalid
  if (data.error) return Object.hasOwn(errors,data.error) ? {error:data.error} : invalid
  if (!list(data.projects, name => typeof name === 'string' && name.length > 0)) return invalid
  if (Array.isArray(data.tasks) || Array.isArray(data.ideas)) {
    return request.project ? invalid : {projects:data.projects, project:null, legacy:true}
  }
  if (!data.project) return !request.project && request.view === 'project' ? data : invalid
  if (!data.projects.includes(data.project) || (request.project && data.project !== request.project)) return invalid
  if (!object(data.files) || typeof data.git?.state !== 'string') return invalid
  if (data.git.changes && !object(data.git.changes.kinds)) return invalid
  return validView(data, request.view) ? data : invalid
}
function snapshotParams(request, legacy) {
  if (!legacy || !request.project) return new URLSearchParams(request)
  const { project, view, lookup, node } = request
  const key = lookup ? `:${lookup}${node ? ':'+node : ''}` : ''
  return new URLSearchParams({project, task:`:cx2:${view}${key}`})
}

function Local({ ctx, profile, cwd, nonce }) {
  const [params, set] = useState({ view:'project' })
  const query = useQuery({
    queryKey: [ID, profile, nonce, params], retry:false, gcTime:0,
    refetchOnWindowFocus:false, refetchOnReconnect:false,
    placeholderData: old => old?.project === params.project && params.project ? old : undefined,
    queryFn: async () => {
      const { symbol, legacy, ...request } = params
      if (!request.project) request.roots = await ancestors(cwd, nonce)
      if (symbol) request.lookup = `${nonce}.${await fingerprint(`${nonce}:symbol:${symbol}`)}`
      if (host.state.connectionId.get() !== 'local' || host.state.profile.get() !== profile ||
          host.state.cwd.get() !== cwd) return { error:'local' }
      const url = snapshotParams(request,legacy)
      const data = await ctx.rest(`/snapshot?${url}`, { method:'GET', timeoutMs:6500 })
      return snapshot(data,request)
    }
  })
  const d = query.data
  const error = query.isError ? 'Нет связи с Cortex. Проверьте, включён ли пакет в Hermes.' : errors[d?.error]
  const legacy = params.legacy || d?.legacy
  const go = (view, options) => set({ project:d.project, view, legacy, ...options })
  const [browse, showProjects] = useState(false)
  const choose = project => { showProjects(false); set({project,view:'project',legacy}) }
  const overview = () => showProjects(true)
  const selected = !error && !browse && d?.project
  const projects = !error && d?.projects || []
  const branch = selected && (d.git.detached ? 'Вне ветки' : `Ветка: ${d.git.branch ?? '—'}`)
  return el('frame', h(Rail,{projects,current:selected,choose,overview}),
    h('div',null,h('header',{className:'cx-top'},
      selected ? button('Проекты',overview,{className:'cx-back'}) : h('strong',null,'Проекты'),
      selected && icon('next',14), selected && h('span',{className:'cx-trail'},sections[params.view]),
      !error && projects.length>1 && h('div',{className:'cx-picker'},h(ProjectSelect,{data:browse?{projects}:d,choose})),
      h('span',{className:'cx-time'},query.isFetching ? 'Чтение…' : !error && d &&
        `Сверка ${new Date(query.dataUpdatedAt).toLocaleTimeString('ru-RU')}`),h('span',{className:'cx-badge'},'Локально')),
      el('body',el('title',el('info',h('h1',null,selected || 'Обзор проектов'),
        selected && h('small',null,branch)),
        explain('refresh',button(el('info',icon('reload'),'Обновить'),()=>query.refetch(),{className:'cx-action',disabled:query.isFetching}))),
        error ? h('div',{className:'cx-card',role:'alert'},error,
          d?.error==='query' && button('К проектам',()=>set({view:'project'}))) :
          !d ? h('p',{role:'status'},'Читаю снимок проекта…') :
          !selected ? h(Overview,{data:d,choose}) :
          h('div',null,
            h('nav',{'aria-label':'Разделы проекта',className:'cx-tabs'},
              Object.entries(sections).map(([id,name])=>explain(id,button(name,()=>go(id),{key:id,'aria-pressed':params.view===id})))),
            h(Summary,{data:d}),
            h('section',{'aria-label':sections[params.view],'aria-busy':query.isFetching},
              query.isPlaceholderData ? h('span',{role:'status'},'Читаю раздел…') : h(Section,{data:d,params,go,ctx}))))))
}

function Page({ ctx }) {
  const profile = useValue(host.state.profile)
  const connection = useValue(host.state.connectionId)
  const cwd = useValue(host.state.cwd)
  const nonce = useMemo(() => hex(crypto.getRandomValues(new Uint8Array(8))), [profile,connection,cwd])
  return h('main',{lang:'ru',className:'cortex-shell'},h('style',null,skin),
    connection === 'local' ? h(TooltipProvider,null,h(Local, { key:nonce, ctx, profile, cwd, nonce })) : h('div', { role:'alert' }, errors.local))
}

export default {
  id: ID, name: 'Cortex', defaultEnabled: false,
  register(ctx) {
    const path = '/dev-system'
    ctx.register({ id: 'page', area: ROUTES_AREA, data: { path }, render: () => h(Page, { ctx }) })
    ctx.register({ id: 'nav', area: SIDEBAR_NAV_AREA, data: { path, label: 'Cortex', codicon: 'project' } })
  }
}