// История проекта в локальной панели. Агрегаты не смешиваются с ручными замерами.
const modesRu={observe:'Наблюдение',guide:'Подсказки',guard:'Ограничения',off:'Выключено'}
const reasonsRu={repeat:'Повтор в ходе',previous:'Повтор из прошлого хода',shared:'Уже читал коллега',
  override:'Повтор разрешён для восстановления',workers:'Лимит исполнителей',budget:'Бюджет исчерпан',
  forecast:'Не хватает на помощника по оценке'}
const clientsRu={'hermes-child':'Помощник',hermes:'Hermes',claude:'Claude',codex:'Codex'}
const controlStyle=`
.cortex-shell .cx-bars{display:grid;gap:12px;margin:16px 0}
.cortex-shell .cx-counts{display:flex;justify-content:space-between;align-items:baseline;gap:8px;flex-wrap:wrap}
.cortex-shell .cx-bar{display:flex;height:8px;gap:1px;border-radius:4px;overflow:hidden;background:var(--line);margin:5px 0}
.cortex-shell .cx-bar i{background:var(--ac)}.cortex-shell .cx-bar i+i{background:var(--soft)}
.cortex-shell .cx-spend{margin:8px 0;display:block;padding:10px 0;border-top:1px solid var(--line)}
.cortex-shell .cx-spend summary{cursor:pointer;font-weight:600}
.cortex-shell .cx-spend code{white-space:pre-wrap;display:block;user-select:all;overflow-wrap:anywhere;line-height:1.75}
.cortex-shell .cx-spend p{padding:10px 0}`
function validHistory(x){
  if(x===undefined)return true
  return object(x)&&Object.hasOwn(modesRu,x.mode)&&list(x.days,r=>object(r)&&typeof r.day==='string'&&Object.hasOwn(clientsRu,r.source))&&
    ['modes','agents','actions'].every(k=>list(x[k],r=>object(r)&&Object.hasOwn(modesRu,r.mode)))
}
function Timeline({rows}){
  const [filter,pick]=useState(''),[long,toggle]=useState(false)
  const shown=rows.filter(x=>!filter||x.source===filter)
  const peak=Math.max(1,...shown.map(x=>x.fresh+x.output+x.cached+x.written))
  return el('card',title('Расход по дням · 30 дней'),
    hint('UTC · Красный — свежий вход и выход. Серый — чтение и запись кэша. Это токены, не цена.'),
    el('info',['',...new Set(rows.map(r=>r.source))].map(k=>button(k?clientsRu[k]:'Все',()=>pick(k),{key:k,'aria-pressed':filter===k}))),
    !shown.length&&hint('За этот период нет зарегистрированных запросов.'),
    el('bars',shown.slice(0,long?120:7).map(r=>{
      const used=r.fresh+r.output,cache=r.cached+r.written,ok=r.measured===r.calls
      return h('div',{key:r.day+r.source},el('counts',h('strong',null,r.day.slice(8)+'.'+r.day.slice(5,7)+' · '+clientsRu[r.source]),
        h('span',null,ok?`${num(used)} + ${num(cache)}`:`Неполные данные: ${num(r.measured)} из ${num(r.calls)}`)),
        ok&&el('bar',h('i',{style:{width:used*100/peak+'%'}}),h('i',{style:{width:cache*100/peak+'%'}})),
        ok&&hint(`Вход ${num(r.fresh)} · выход ${num(r.output)} · из кэша ${num(r.cached)} · запись ${num(r.written)}`))})),
    shown.length>7&&button(long?'Свернуть дни':'Весь период',()=>toggle(!long)))
}
function Policy({d,history:x}){
  const [mode,choose]=useState('guide'),[cap,setCap]=useState(String(x.cap||30000)),[workers,setWorkers]=useState(String(x.mode==='off'?1:x.workers))
  const valid=/^\d+$/.test(cap)&&+cap>=100&&+cap<=10000000&&/^(?:[0-9]|10)$/.test(workers)&&/^[\w.-]+$/.test(d.project)
  return el('card',title('Контроль агентов'),line('Режим',modesRu[x.mode]),
    x.mode!=='off'&&line(x.scoped?'На задачу':'На беседу',`${num(x.cap)} токенов · помощников: ${num(x.workers)}`),
    x.latest&&line('Последний бюджет · использовано',`${num(x.latest.used)} из ${num(x.cap)}${x.latest.calls!==x.latest.measured?' · неполные данные':''}`),
    hint('Лимит учитывает свежий вход и выход, в том числе у помощников. Он ограничивает новые делегации, но не останавливает модель.'),
    h('details',{className:'cx-spend'},h('summary',null,'Настроить через CLI'),
      h('p',null,'Наблюдение только измеряет. Подсказки дают маршрут. Ограничения дополнительно отклоняют лишнее делегирование и один точный повтор чтения.'),
      el('info',Object.keys(modesRu).map(k=>button(modesRu[k],()=>choose(k),{key:k,'aria-pressed':mode===k}))),
      el('info',h('label',null,'Токены',h(Input,{type:'number',min:100,max:10000000,value:cap,onChange:e=>setCap(e.target.value)})),
        h('label',null,'Помощники',h(Input,{type:'number',min:0,max:10,value:workers,onChange:e=>setWorkers(e.target.value)}))),
      hint('Запустите из Cortex в PowerShell. Команда начнёт новый бюджет с ближайшего хода. Для общего бюджета добавьте --task ID.'),
      valid?h('code',null,`.\\.venv\\Scripts\\python.exe dev.py --project ${d.project} policy ${mode} <SHA>${mode==='off'?'':` --cap ${+cap} --workers ${+workers}`}`):hint('Проверьте значения: 100–10 000 000 токенов и 0–10 помощников.'),
      hint('Замените <SHA> полным SHA выбранного проекта. Нужен включённый follow. Сама панель ничего не записывает.')))
}
function Behavior({d}){
  const x=d.costs.history
  if(!x)return null
  return h('div',null,h('style',null,controlStyle),h(Policy,{d,history:x,key:d.project+x.mode}),
    h(Timeline,{rows:x.days,key:d.project}),el('card',title('Сравнение режимов'),
      hint('Средний свежий вход и выход за ход с полными показаниями. Разные задачи несопоставимы без контрольного прогона.'),
      !x.modes.length&&hint('Нет измеренных ходов. Включите наблюдение для базовой линии.'),
      x.modes.map(r=>h('div',{key:r.mode,className:'cx-spend'},line(modesRu[r.mode],num(r.average)),
        hint(`Полных ходов ${num(r.complete)} из ${num(r.turns)} · вызовов модели ${num(r.calls)} · учтено из кэша ${num(r.cached)}`)))),
    el('card',title('Причины лишних действий'),
      !x.actions.some(a=>a.reason)&&hint('Нет выявленных повторов или превышений.'),
      x.actions.filter(a=>a.reason||a.failed||a.pending).map(a=>h('div',{key:a.mode+a.reason,className:'cx-spend'},
        line(`${modesRu[a.mode]} · ${reasonsRu[a.reason]||'Остальные действия'}`,num(a.calls)),
        hint(`Отклонено ${num(a.stopped)} · ошибок ${num(a.failed)} · нет результата ${num(a.pending)}`))),
      hint('Совпадение чтений у разных агентов может быть независимой проверкой, а не потерей.')),
    x.agents.length>0&&el('card',title('Последние исполнители'),x.agents.map((r,i)=>h('details',{key:i,className:'cx-spend'},
      h('summary',null,`${r.role==='child'?'Помощник':'Основной'} · ${r.stamp} UTC · ${modesRu[r.mode]}`),
      line('Вход и выход',r.measured===r.calls?num(r.used):'Неполные данные'),
      hint(`Модель: ${num(r.calls)} · инструменты: ${num(r.tools)} · совпадения: ${num(r.repeats)} · остановлено: ${num(r.stopped)}`)))))
}
function Proposals({data}){
  const list=data.proposals?.items
  if(!Array.isArray(list))return null
  return el('card',title('На проверку'),
    hint(list.length?'Предложения не попадают в подсказки без подтверждения. Сверьте задачу и SHA, затем выберите команду.':'Пока нет предложений из проверенных задач.'),
    list.slice(0,40).map((p,i)=>h('details',{key:i,className:'cx-record'},h('summary',null,textOf(p.task),' · ',
      p.kind==='repair'?'Ошибка и исправление':'Решение',p.recheck?' · Нужна перепроверка':''),
      h('p',null,textOf(p.note)),hint(`Источник ${textOf(p.ref)} · ${textOf(p.sha).slice(0,10)} → ${textOf(p.checked).slice(0,10)}`),
      (p.recheck?['skip']:['keep','skip']).map(v=>h('p',{key:v},v==='keep'?'Принять: ':'Отклонить: ',
        h('code',null,`lesson-review ${textOf(p.task)} ${textOf(p.topic)} ${num(p.version).replace(/\s/g,'')} ${textOf(data.sha)} ${v}`))))))
}
