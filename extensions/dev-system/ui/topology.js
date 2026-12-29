// Такой же переход по связям работает на узком экране без перетаскивания и масштабирования.
const mapStyle = `
.cortex-shell .cx-network{display:grid;grid-template-columns:minmax(0,1fr) minmax(128px,0.68fr) minmax(0,1fr);align-items:start;gap:28px;margin-top:12px}
.cortex-shell .cx-network>.cx-card{margin:0;padding:14px}
.cortex-shell .cx-node{align-self:start;margin-top:55px;position:relative;text-align:center;padding:16px 10px;background:var(--tint);border:1px solid var(--ac);border-radius:11px}
.cortex-shell .cx-node strong{display:block;color:var(--ac);font-size:16px}
.cortex-shell .cx-node:before,.cortex-shell .cx-node:after{content:'⟶';position:absolute;top:50%;transform:translateY(-50%);color:var(--ac);font-size:20px}
.cortex-shell .cx-node:before{left:-26px}.cortex-shell .cx-node:after{right:-26px}
.cortex-shell .cx-file{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:12px}
.cortex-shell .cx-file input[type=file]{display:none}
.cortex-shell .cx-results{display:grid;gap:5px;margin-top:12px;max-height:215px;overflow:auto;padding:3px}
.cortex-shell .cx-network button,.cortex-shell .cx-results button{justify-content:flex-start;text-align:left;overflow-wrap:anywhere;white-space:normal}
.cortex-shell .cx-network button{display:block;width:100%;margin-bottom:5px}
.cortex-shell .cx-network .cx-question{display:inline-flex;width:24px}
.cortex-shell .cx-network small,.cortex-shell .cx-results small{display:block;color:var(--soft);font-size:12px;font-weight:400}
.cortex-shell .cx-file .cx-active{border-color:var(--ac);color:var(--ac);background:var(--tint)}
.cortex-shell .cx-delta{white-space:pre;overflow:auto;max-height:370px;margin:10px 0 0;font:13px/1.6 Consolas,monospace}
.cortex-shell .cx-delta span{display:block;width:max-content;min-width:100%;padding:0 6px}
.cortex-shell .cx-delta .minus{background:var(--tint);color:var(--ac)}
.cortex-shell .cx-delta .plus{background:color-mix(in srgb,var(--ui-green,Highlight) 12%,transparent)}
@container cortex (max-width:870px){.cortex-shell .cx-network{grid-template-columns:1fr;gap:10px}.cortex-shell .cx-node{grid-row:1;margin-top:0}.cortex-shell .cx-node:before,.cortex-shell .cx-node:after{content:none}}
`
const nodeKind = {file:'Файлы',test:'Тесты',symbol:'Символы',module:'Модули',http:'HTTP',sql:'Таблицы'}
const roleNames={contains:'Содержит',defines:'Определение',call:'Вызов',reference:'Ссылка',jsx:'Компонент',
  provider:'Обработчик',consumer:'Потребитель',read:'Чтение',write:'Запись',reads:'Чтение',writes:'Запись',serves:'Обработчик',client:'Клиент',server:'Сервер'}
const roleLabel=role=>Object.hasOwn(roleNames,role)?roleNames[role]:role
const nodeLabel = n => `${nodeKind[n.kind]}${n.path?' · '+n.path:''}${n.line?':'+n.line:''}`
const nodeText = (s,max) => typeof s==='string' && s.length<=max && !/[\u0000-\u001f\u202a-\u202e\u2066-\u2069]/u.test(s)

// Принимаем только JSON. Текстовые поля рендерятся стандартными узлами React.
async function parseMap(file, project, sha, mapId) {
  if (!file || file.size>32*1024*1024) throw Error('size')
  if (!file.name.toLowerCase().endsWith('.json')) throw Error('format')
  const doc = JSON.parse(await file.text())
  if(doc.schema!=='cortex-map-1')throw Error('format')
  if (doc.name!==project || typeof doc.sha!=='string' || !/^[a-f0-9]{40,64}$/.test(doc.sha) ||
      doc.sha.slice(0,10)!==sha || !mapId || await fingerprint(`atlas:${project}:${doc.sha}`)!==mapId) throw Error('project')
  const {nodes,edges}=doc.atlas
  if (!Array.isArray(nodes)||!nodes.length||nodes.length>150000||!Array.isArray(edges)||edges.length>400000) throw Error('format')
  if (!nodes.every(n=>n && typeof n.kind==='string' && Object.hasOwn(nodeKind,n.kind) && nodeText(n.name,320) &&
      nodeText(n.path,320) && Number.isSafeInteger(n.line) && n.line>=0)) throw Error('node')
  const valid=i=>Number.isSafeInteger(i)&&i>=0&&i<nodes.length
  if (!edges.every(e=>Array.isArray(e)&&e.length===4&&valid(e[0])&&valid(e[1])&&nodeText(e[2],48)&&
      Number.isSafeInteger(e[3])&&e[3]>=0)) throw Error('edge')
  const changes=new Map()
  const files=doc.delta?.files ?? []
  if (!Array.isArray(files)||files.length>1000) throw Error('delta')
  for(const f of files){
    if (!nodeText(f.path,320)||!Array.isArray(f.diff)||!f.diff.every(line=>typeof line==='string'&&line.length<=1200)) throw Error('delta')
    changes.set(f.path,f.diff)
  }
  return {nodes,edges,changes,focus:Math.max(0,nodes.findIndex(n=>n.name===doc.focus)),sha,utc:doc.utc}
}

function Paged({items,open,nodes,amount=6,results=false}) {
  const [offset,setOffset]=useState(0)
  const visible=items.slice(offset,offset+amount)
  if (!items.length) return hint(results?'Ничего не найдено.':'Нет доступных связей.')
  return h('div',null,h('div',{className:results?'cx-results':undefined},visible.map(([i,role,line])=>{
    const n=nodes[i]
    const note=role?`${roleLabel(role)} · ${nodeLabel(n)}${line?' · связь на строке '+line:''}`:nodeLabel(n)
    return button(h('span',null,n.name,h('small',null,note)),()=>open(i),{key:i})
  })),items.length>amount && el('info',
    offset>0 && button('Назад',()=>setOffset(offset-amount)),
    h('small',null,`${offset+1}–${offset+visible.length} из ${items.length}`),
    offset+amount<items.length && button('Дальше',()=>setOffset(offset+amount))))
}

function MapDiff({lines}) {
  const [offset,setOffset]=useState(0)
  if (!lines?.length) return null
  return h('details',{className:'cx-card'},h('summary',null,`Изменения файла · ${lines.length} строк diff`),
    el('info',offset>0 && button('Предыдущие строки',()=>setOffset(offset-250)),
      offset+250<lines.length && button('Следующие строки',()=>setOffset(offset+250))),
    h('pre',{key:offset,className:'cx-delta',tabIndex:0},lines.slice(offset,offset+250).map((line,i)=>
      h('span',{key:i,className:line.startsWith('+')?'plus':line.startsWith('-')?'minus':''},line||' '))))
}

function PrivateMap({map}) {
  const [history,move]=useState([map.focus])
  const [query,update]=useState('')
  const [kind,pick]=useState('')
  const id=history.at(-1),node=map.nodes[id]
  const open=i=>{move(v=>v.at(-1)===i?v:[...v.slice(-49),i]);update('');pick('')}
  const [incoming,outgoing]=useMemo(()=>{
    const a=new Map(),b=new Map()
    for(const [from,to,role,line] of map.edges){
      if(from===id&&!b.has(to))b.set(to,[to,role,line])
      if(to===id&&!a.has(from))a.set(from,[from,role,line])
    }
    return [[...a.values()],[...b.values()]]
  },[map,id])
  const matches=useMemo(()=>{
    const q=query.toLowerCase(),exact=[],other=[]
    if(q||kind)map.nodes.forEach((n,i)=>{
      if(kind&&kind!==n.kind)return
      if(n.name.toLowerCase()===q)exact.push([i])
      else if((n.name+' '+n.path).toLowerCase().includes(q))other.push([i])
    })
    return exact.concat(other)
  },[map,query,kind])
  const side=(name,items)=>el('card',title(`${name} · ${num(items.length)}`),h(Paged,{items,open,nodes:map.nodes}))
  return h('div',null,el('card',el('file',Object.entries(nodeKind).map(([k,name])=>
    button(name,()=>pick(kind===k?'':k),{key:k,'aria-pressed':k===kind,className:k===kind?'cx-active':''}))),
    el('search',h(Input,{value:query,'aria-label':'Поиск узла карты',placeholder:'Имя, путь, маршрут или таблица',maxLength:200,
      onChange:e=>update(e.target.value)})),
    (query||kind)&&h(Paged,{key:query+':'+kind,items:matches,open,nodes:map.nodes,amount:12,results:true})),
    h(Diagram,{key:'graph'+id,map,id,incoming,outgoing,open}),
    h('div',{key:id,className:'cx-network'},side('Входящие',incoming),el('node',h('strong',null,node.name),
      h('small',null,nodeLabel(node)),history.length>1&&button('Вернуться к узлу',()=>move(v=>v.slice(0,-1)))),
      side('Исходящие',outgoing)),h(MapDiff,{key:node.path,lines:map.changes.get(node.path)}))
}

function MapPanel({project,sha,mapId,automatic,children}) {
  const input=useRef(null),turn=useRef(0)
  const [map,setMap]=useState(automatic||null), [warning,warn]=useState('')
  const load=async e=>{
    const file=e.target.files?.[0];e.target.value=''
    if(!file)return
    const ticket=++turn.current
    warn('Загружаю карту…')
    try {
      const model=await parseMap(file,project,sha,mapId)
      if(ticket===turn.current){setMap(model);warn('')}
    } catch (err) {
      if(ticket===turn.current)warn(err.message==='project'?'Не совпадает проект или версия снимка.':
        err.message==='size'?'Максимальный размер карты — 32 МБ.':'Не удалось прочитать карту Cortex. Выберите JSON, а не HTML.')
    }
  }
  return h('div',null,h('style',null,mapStyle),el('file',
    h('input',{ref:input,type:'file',accept:'.json','aria-label':'Файл карты Cortex',onChange:load}),
    !map&&automatic&&button('К карте проекта',()=>{setMap(automatic);warn('')}),
    map?button('Закрыть карту',()=>{turn.current++;setMap(null);warn('')}):
      button('Открыть карту',()=>input.current?.click()),help('Локальная карта','map'),
    map&&h('small',null,`${map===automatic?'Автоматически · '+panelDate(map.utc):'Файл'} · ${map.sha} · ${num(map.nodes.length)} узлов. Повторы объединены. Данные на момент выгрузки.`),
    warning&&h('span',{role:'status'},warning)),map?h(PrivateMap,{map}):children)
}
