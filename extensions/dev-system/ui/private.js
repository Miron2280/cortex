// Доступ только к локальным данным этого расширения, без URL и передачи путей серверу.
const localDefault = () => host.state.connectionId.get()==='local' && host.state.profile.get()==='default'

async function readPanel(files,d,kind) {
  const match=/^([a-f0-9]{24}):([1-9][0-9]?):([1-9][0-9]?)$/.exec(d.generation)
  if(!match||!localDefault()||!files?.readText||files.dataFolder!=='data')throw Error('unavailable')
  const n=Number(match[kind==='map'?2:3])
  if(n>38)throw Error('size')
  const slot=await fingerprint('panel:'+d.project)
  let parts=[],bytes=0
  for(let i=0;i<n;i++){
    if(!localDefault())throw Error('profile')
    const result=await files.readText(files.dataFolder,`${slot}-${match[1]}-${kind}-${i}.json`)
    if(!result.ok||typeof result.text!=='string')throw Error('missing')
    bytes+=new TextEncoder().encode(result.text).length
    if(bytes>32*1024*1024)throw Error('size')
    parts.push(result.text)
  }
  if(!localDefault())throw Error('profile')
  const text=parts.join('')
  if(kind==='map')return parseMap({size:bytes,name:'map.json',text:async()=>text},d.project,d.sha,d.map_id)
  const note=JSON.parse(text)
  if(note.schema!=='cortex-notes-1'||note.name!==d.project||typeof note.sha!=='string'||
    note.sha.slice(0,10)!==d.sha||await fingerprint(`atlas:${d.project}:${note.sha}`)!==d.map_id||
    !Array.isArray(note.events?.records)||!Array.isArray(note.events?.studies)||!Array.isArray(note.advice)||
    !Array.isArray(note.practice?.recommendations))throw Error('format')
  return note
}

const panelDate=v=>typeof v==='string'?new Date(v).toLocaleString('ru-RU'):'—'
const textOf=s=>typeof s==='string'?s.slice(0,1400):''
const kindOf={decision:'Решение',rejected:'Отклонено',lesson:'Урок',answer:'Ответ',retire:'Снято'}
const reasonOf={large_file_growth:'Рост модуля',function_lines:'Размер функции',function_branches:'Сложность',
  check_consumers:'Проверить потребителей',same_python_ast:'Совпадение кода',author_comment:'Комментарий об авторе',
  identifier_language:'Язык идентификатора',local_comment_drift:'Язык комментария'}
function Journal({data}) {
  const [query,update]=useState(''), [limit,more]=useState(12)
  const rows=[...data.events.records,...data.events.studies].filter(Boolean).sort((a,b)=>textOf(b.date).localeCompare(textOf(a.date)))
  const shown=rows.filter(r=>[r.task,r.note,r.choice,r.why].some(x=>textOf(x).toLowerCase().includes(query.toLowerCase())))
  return el('card', title('История решений'),hint('Локальные записи · '+panelDate(data.utc)),
    el('search',h(Input,{placeholder:'Задача, решение или причина','aria-label':'Поиск решения',value:query,
      onChange:e=>{update(e.target.value);more(12)}})),
    !shown.length&&hint(rows.length?'Ничего не найдено.':'Записей пока нет. Действия в чате сюда не импортируются.'),
    shown.slice(0,limit).map((r,i)=>h('details',{key:i+query,className:'cx-record'},
      h('summary',null,textOf(r.task),' · ',textOf(r.choice)||textOf(kindOf[r.kind])||'Запись',
        r.recheck?' · Другой SHA':''),
      hint(`${textOf(r.date)} · ${textOf(r.sha).slice(0,10)}`),
      h('p',null,textOf(r.note)||textOf(r.why)),
      Array.isArray(r.alternatives)&&r.alternatives.map((a,j)=>a&&h('div',{key:j},h('strong',null,textOf(a.name)),
        h('p',null,textOf(a.benefit)),hint('Риск: '+textOf(a.risk)))),
      textOf(r.ref)&&h('code',null,textOf(r.ref)))),
    shown.length>limit&&button('Ещё записи',()=>more(limit+12)),
    data.events.next_offset&&hint('Показана последняя часть журнала. Полная история доступна через workbench memory.'))
}

function Coaching({data}) {
  const [q,set]=useState(''),[limit,more]=useState(8)
  const rows=data.advice.filter(x=>x&&textOf(x.path).toLowerCase().includes(q.toLowerCase()))
  return h('div',null,el('card',title('Рекомендации по изменениям'),
    hint(`${panelDate(data.utc)} · Изменено файлов: ${num(data.changed)} · Сигналов: ${num(data.findings)} · Пропущено: ${num(data.skipped)}`),
    hint('Снимок на момент сверки. Это повод для проверки, а не список доказанных дефектов.'),
    el('search',h(Input,{placeholder:'Фильтр по пути',value:q,'aria-label':'Фильтр рекомендаций',onChange:e=>{set(e.target.value);more(8)}})),
    !rows.length&&hint('Для этого отбора адресных рекомендаций нет.'),
    rows.slice(0,limit).map((r,i)=>h('details',{className:'cx-record',key:q+i},
      h('summary',null,textOf(reasonOf[r.rule])||textOf(r.rule),' · ',textOf(r.path),':',num(r.line)),
      h('p',null,textOf(r.action)),hint('Альтернатива: '+textOf(r.alternative)))),
    rows.length>limit&&button('Ещё рекомендации',()=>more(limit+8))),
    el('card',title('Практика по журналу проекта'),
      !data.practice.recommendations.length&&hint('Для выводов пока недостаточно событий.'),
      data.practice.recommendations.map((r,i)=>r&&h('div',{key:i,className:'cx-record'},
        h('strong',null,textOf(r.exercise)),hint(`${textOf(r.measure)} Событий: ${num(r.count)}.`))),
      hint('Оценка относится к процессу, а не к человеку.')))
}

function PrivateSection({d,ctx,view,children}) {
  const kind=view==='links'?'map':'notes'
  const ready=!!d.generation && localDefault() && d.git?.head===d.sha && !!ctx.files
  const query=useQuery({queryKey:[ID,'private',d.project,d.map_id,d.generation,kind],
    enabled:ready,retry:false,gcTime:0,staleTime:Infinity,queryFn:()=>readPanel(ctx.files,d,kind)})
  const details=ready&&localDefault()?query.data:null
  const notice=query.isError?hint('Локальная копия недоступна. Повторите сверку проекта.'):
    ready&&query.isFetching?hint('Открываю локальную копию…'):null
  if(kind==='map')return h('div',null,notice,h(MapPanel,{project:d.project,sha:d.sha,mapId:d.map_id,automatic:details,
    key:d.project+':'+d.map_id+':'+d.generation+':'+Boolean(details)},children))
  return h('div',null,h('style',null,`.cortex-shell .cx-record{padding:12px 0;border-top:1px solid var(--border);overflow-wrap:anywhere;white-space:normal}.cortex-shell .cx-record summary{cursor:pointer;font-weight:600}.cortex-shell .cx-record p{margin:6px 0}`),
    notice,details&&view==='knowledge'&&h(Proposals,{data:details}),details&&h(view==='knowledge'?Journal:Coaching,{data:details}),children)
}
