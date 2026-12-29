import {
  Button, host, Input, ROUTES_AREA, SIDEBAR_NAV_AREA, Select, SelectContent, SelectItem,
  SelectTrigger, SelectValue, Tip, Tooltip, TooltipContent, TooltipProvider, TooltipTrigger, useQuery, useValue
} from '@hermes/plugin-sdk'
import { createElement as h, useMemo, useRef, useState } from 'react'

const ID = 'dev-system'
const sections = {
  project: 'Изменения', links: 'Связи', knowledge: 'Знания и решения',
  quality: 'Качество', costs: 'Расходы', reads: 'Последние чтения'
}
const text = {
  code: 'Код', docs: 'Документы', test: 'Тесты', other: 'Прочее',
  call: 'Вызов', reference: 'Ссылка', jsx: 'Компонент',
  context: 'Контекст', search: 'Поиск', inspect: 'Диапазон строк', quality: 'Качество',
  impact: 'Связи', resume: 'История', task_status: 'Статус', workbench: 'Рабочая область',
  success: 'Пройден', failed: 'Ошибка', canceled: 'Отменён', running: 'Выполняется',
  pending: 'Ожидает', skipped: 'Пропущен', manual: 'Ждёт запуска'
}
const errors = {
  format: 'Формат снимка не поддерживается. Обновите Cortex и повторите чтение.',
  runtime: 'Не удалось прочитать данные. Проверьте локальное окружение Cortex.',
  database: 'База недоступна. Повторите чтение позже.',
  schema: 'Не удалось прочитать снимок. Сверьте версии базы и Cortex.',
  query: 'Проект или символ недоступен. Выберите проект заново.',
  local: 'Выберите локальное подключение Hermes.'
}
// Стили ограничены собственной областью: ширина окна не учитывает панели Hermes.
const skin = `
.cortex-shell{container:cortex / size;height:100%;width:100%;min-width:0;overflow:auto;--ink:var(--ui-base,CanvasText);--paper:var(--ui-bg-elevated,Canvas);--tone:var(--ui-red,Highlight);--line:color-mix(in srgb,var(--ink) 14%,transparent);--soft:color-mix(in srgb,var(--ink) 73%,transparent);--rail:hsl(from var(--ink) h 0% 3%);--white:hsl(from var(--ink) h 0% 100%);--mark:hsl(from var(--tone) 0 100% 58%);--cta:hsl(from var(--tone) 0 100% 42%);--ac:hsl(from var(--tone) 0 90% 36%);--cx-base:color-mix(in srgb,var(--ink) 6%,var(--paper));--cx-card:var(--paper);--tint:color-mix(in srgb,var(--ac) 8%,var(--cx-card));font:14px/1.48 'Segoe UI Variable Text','Segoe UI',sans-serif;font-variant-numeric:tabular-nums;overflow-wrap:anywhere;color:var(--ink)}
.dark .cortex-shell{--ac:hsl(from var(--tone) 0 98% 78%);--cx-base:color-mix(in srgb,var(--ink) 4%,var(--rail));--cx-card:color-mix(in srgb,var(--ink) 5%,var(--cx-base))}
.cortex-shell *{box-sizing:border-box;min-width:0}
.cortex-shell :is(h1,h2,p){margin:0;color:inherit}
.cortex-shell h1{font-size:clamp(23px,2.6cqw,31px);letter-spacing:-.8px;font-weight:680;line-height:1.2}
.cortex-shell h2{font-size:16px;line-height:1.35;font-weight:630;margin-bottom:12px}
.cortex-shell code{font:13px/1.5 Consolas,monospace}
.cortex-shell strong{font-weight:620}
.cortex-shell button.cx-question{display:inline-flex;vertical-align:middle;border-radius:50%;height:24px;width:24px;min-height:24px;margin-inline-start:6px;padding:0;cursor:help;background:none;color:var(--soft);font-size:13px;font-weight:600;line-height:1}
.cortex-shell .cx-question:is(:focus-visible,[data-state$=open]){color:var(--ac);border-color:currentColor}
.cortex-shell :is(button,input){font:inherit;white-space:normal;overflow-wrap:anywhere;box-shadow:none}
.cortex-shell button{display:inline-flex;align-items:center;justify-content:center;gap:8px;cursor:pointer;height:auto;min-height:34px;padding:6px 12px;border-radius:8px;border:1px solid var(--line);background:var(--cx-card);color:inherit;font-weight:550;max-width:100%}
.cortex-shell button:disabled{opacity:.62;cursor:default}
.cortex-shell button:not(:disabled):hover{background:color-mix(in srgb,var(--ink) 7%,var(--cx-card))}
.cortex-shell :is(button,input):focus-visible{outline:2px solid var(--mark);outline-offset:2px}
.cortex-shell svg{flex:none}
.cortex-shell .cx-action{min-height:39px;background:var(--cta);color:var(--white);border-color:transparent;padding-inline:16px;font-weight:600}
.cortex-shell .cx-action:not(:disabled):hover{background:color-mix(in srgb,var(--cta) 88%,var(--rail))}
.cx-frame{height:100%;grid-template-rows:minmax(0,1fr);display:grid;grid-template-columns:208px minmax(0,1fr);background:var(--cx-base)}
.cx-frame>div:last-child{display:flex;flex-direction:column;min-height:0}.cx-frame .cx-top{flex:none}.cx-frame .cx-body{overflow:auto;min-height:0;width:100%;flex:auto}
.cx-rail{display:flex;flex-direction:column;gap:5px;position:sticky;top:0;height:100cqh;align-self:start;overflow:auto;background:var(--rail);color:var(--white);padding:16px 12px}
.cx-brand{display:flex;align-items:center;gap:12px;font-size:23px;font-weight:700;letter-spacing:-.6px;padding:5px 10px 32px}
.cx-brand svg{color:var(--mark)}
.cx-rail .cx-item{width:100%;text-align:left;justify-content:flex-start;border:0;min-height:42px;padding:9px 13px;gap:12px;font-weight:550;background:transparent;color:color-mix(in srgb,var(--white) 90%,transparent)}
.cx-rail .cx-item:is([aria-current],:not(:disabled):hover){background:color-mix(in srgb,var(--white) 13%,var(--rail));color:var(--white)}
.cx-rail .cx-info{flex-wrap:nowrap}.cx-rail [aria-current] svg{color:var(--mark)}
.cx-rail small{display:block;color:color-mix(in srgb,var(--white) 73%,transparent);font-size:12px;padding:20px 12px 5px}
.cx-foot{margin-top:auto;padding:18px 12px 6px;display:flex;align-items:center;gap:9px;opacity:.76;font-size:13px}
.cx-top,.cx-title,.cx-status,.cx-tabs,.cx-pair,.cx-info{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.cx-top{padding:10px clamp(18px,3cqw,38px);min-height:60px;background:var(--cx-card);border-bottom:1px solid var(--line);font-size:13px}
.cx-top .cx-back{color:var(--ac);border:none;background:none;padding:0;min-height:28px}
.cx-top .cx-picker{display:none}
/* В полноэкранном маршруте верхняя полоса лежит под системными кнопками окна. */
@container cortex (min-width:1001px){.cx-top{padding-inline-end:max(154px,calc(var(--window-controls-right,0px) + 14px))}}
@container cortex (max-width:1000px){.cx-rail .cx-foot{margin-inline-end:max(144px,var(--window-controls-right,0px))}}
@container cortex (max-width:540px){.cx-rail .cx-foot{display:none}}
.cx-time{margin-left:auto;color:var(--soft)}
.cx-badge{border:1px dashed var(--line);border-radius:6px;padding:3px 9px;color:var(--soft);font-size:12px}
.cx-body{padding:clamp(20px,2.5cqw,32px) clamp(18px,3cqw,38px) 36px;max-width:1500px;margin:auto}
.cx-title{justify-content:space-between;margin-bottom:19px}
.cx-title .cx-info{gap:16px}
.cx-info small,.cx-help{font-size:13px;line-height:1.5;color:var(--soft);font-weight:400}
.cx-tabs{border-bottom:1px solid var(--line);gap:0 20px;margin-bottom:20px}
.cx-tabs button{border:0;border-bottom:2px solid transparent;border-radius:0;padding:10px 1px;min-height:40px;color:var(--soft);background:none;font-weight:550}
.cx-tabs button[aria-pressed=true]{border-bottom-color:var(--mark);color:var(--ac)}
.cx-status,.cx-card,.cx-tiles>div,.cx-projects{border:1px solid var(--line);background:var(--cx-card);border-radius:12px;padding:19px 21px}
.cx-status{padding:16px 20px;margin-bottom:18px;gap:12px 24px;justify-content:space-between}
.cx-status .cx-info{font-weight:620;gap:8px}
.cx-status[data-tone=warn] .cx-info{color:var(--ac)}
.cx-status .cx-help{margin-top:4px;max-width:59ch}
.cx-pair{font-size:12px;color:var(--soft);gap:4px 15px}
.cx-pair code{color:var(--ink);display:block}
.cx-tiles,.cx-columns{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,245px),1fr));gap:16px}
.cx-columns{grid-template-columns:minmax(0,1.52fr) minmax(270px,1fr);align-items:start;gap:18px}
.cx-card+.cx-card,.cx-tiles+.cx-card{margin-top:16px}
.cx-line,.cx-reading,.cx-edge{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:4px 14px;padding-block:9px;border-bottom:1px solid var(--line)}
.cx-line:last-child,.cx-reading:last-child,.cx-edge:last-child{border:0;padding-bottom:0}
.cx-line span{color:var(--soft)}
.cx-line strong{margin-left:auto}
.cx-key{display:flex;align-items:center;gap:7px;flex-wrap:wrap;margin:15px 0 5px;font-weight:600}
.cx-stack{display:flex;gap:3px;height:7px;margin:17px 0 9px;border-radius:4px;overflow:hidden;background:var(--line)}
.cx-seg{background:var(--seg,var(--ink))}
.cx-line .cx-seg{height:9px;width:9px;display:inline-block;border-radius:2px;margin-right:8px}
.cx-seg[data-kind=code]{--seg:var(--mark)}.cx-seg[data-kind=docs]{--seg:var(--soft)}.cx-seg[data-kind=other]{--seg:var(--line)}
.cx-help{margin:8px 0 0}.cx-tiles+.cx-help{margin-top:14px}
.cx-reading{padding:13px 0}.cx-reading code{color:var(--soft)}
.cx-search{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:12px}
.cx-search input{height:39px;min-width:0;flex:1 1 190px;background:var(--cx-base);color:var(--ink);border:1px solid var(--line);padding:8px 12px;border-radius:8px}
.cx-edge button{border:0;background:none;color:var(--ac);padding:4px 0;justify-content:flex-start}
.cx-edge span{font-size:12px;color:var(--soft)}
.cx-projects{padding:0;overflow:hidden;margin-top:18px}
.cx-projects button{width:100%;border:0;border-radius:0;border-bottom:1px solid var(--line);justify-content:flex-start;padding:18px 21px;gap:14px;font-size:16px;text-align:left}
.cx-projects .cx-info{flex:1;justify-content:flex-start;flex-wrap:nowrap}.cx-projects button:last-child{border-bottom:none}.cx-projects button svg:last-child{margin-left:auto;color:var(--ac)}
@container cortex (max-width:1000px){.cx-frame{grid-template-columns:1fr;grid-template-rows:auto minmax(0,1fr)}.cx-rail{position:static;height:auto;min-height:52px;display:flex;flex-direction:row;align-items:center;gap:10px;padding:8px 16px}.cx-rail :is(.cx-item,small){display:none}.cx-brand{padding:0;gap:8px;font-size:19px}.cx-brand svg{width:27px}.cx-foot{margin:0 0 0 auto;padding:0}.cx-top .cx-picker{display:inline-flex;max-width:100%}.cx-tabs{gap:0 14px}}
@container cortex (max-width:760px){.cx-columns{grid-template-columns:1fr}.cx-card,.cx-tiles>div,.cx-status{padding:15px}.cx-top{gap:6px;min-height:48px}.cx-time,.cx-badge{display:none}.cx-body{padding:18px 14px}.cx-tabs{gap:0 12px;font-size:13px}.cx-tabs button{min-height:36px;padding:6px 0}.cx-title{margin-bottom:14px}.cx-title .cx-info{gap:7px}}
@container cortex (max-width:420px){.cx-top .cx-trail{display:none}.cx-rail{padding-inline:12px}.cx-pair{gap:5px 12px}.cx-line{font-size:13px}.cx-foot{font-size:12px}.cx-title .cx-action{padding:7px 10px}.cx-tabs button{min-height:40px}}
`

const paths = {
  brand:'M4 7h5c8 0 8 11 15 11h7M4 29h5c8 0 8-11 15-11M4 18h8M26 13l5 5-5 5',
  overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  repo:'M4 18V5a2 2 0 0 1 2-2h14v18H6a2 2 0 0 1 0-4h14M8 3v8l3-2 3 2V3',
  lock:'M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3M12 14v3', next:'m9 6 6 6-6 6',
  reload:'M20 5v6h-6M20 11a8 8 0 1 0-2 6',
  warn:'M12 8v5m0 3v.1M12 3 2 21h20z', ok:'m4 12 5 5L20 6'
}
const icon = (id, size=17) => h('svg', {width:size,height:size,viewBox:id==='brand'?'0 0 36 36':'0 0 24 24',
  'aria-hidden':true,fill:'none',stroke:'currentColor',strokeWidth:id==='brand'?2.4:1.75,strokeLinecap:'round',strokeLinejoin:'round'},
  h('path',{d:paths[id]}), id==='brand' && [7,29].map(cy=>h('circle',{key:cy,cx:5,cy,r:2})))
const label = key => text[key] ?? '—'
const num = n => Number.isSafeInteger(n) && n >= 0 ? n.toLocaleString('ru-RU') : '—'
const el = (cls,...children) => h('div',{className:'cx-'+cls},...children)
const guidance = {
  project:'Сравните файлы на диске с индексом Git, а индекс — со снимком Cortex. Это счётчики, а не построчный diff.',
  links:'Выберите имя функции или введите его и нажмите Enter. Полная карта доступна из локального отчёта.',
  map:'Выберите JSON-карту Cortex этого проекта и снимка. Содержимое останется в окне. При выходе из раздела карта закроется.',
  knowledge:'Проверьте, какие решения и правила сохранены. Метка «Другой SHA» означает, что запись сделана для другой версии кода.',
  quality:'Смотрите, какие файлы разобраны не полностью, где есть повторы и какой результат проверки сохранён.',
  costs:'Здесь показаны токены и локальные чтения проекта. Прочерк означает, что показаний нет, а не нулевой расход.',
  reads:'Проверьте, какие данные Cortex выдавал недавно. Повтор одного типа запроса ещё не означает, что читался тот же код.',
  refresh:'Повторить чтение данных. Кнопка не перестраивает снимок Cortex и не меняет файлы проекта.',
  choose:'Откройте проект и сравните версии. Затем в «Связях» выберите функцию, чтобы узнать, где она используется.',
  version:'HEAD — текущий коммит Git. Снимок — версия, по которой Cortex построил связи. Если они различаются, перед правкой проверьте код в текущей ветке.',
  folder:'Рабочее дерево — файлы на диске. Индекс Git — версии, подготовленные к коммиту. Изменение времени файла не доказывает, что менялся код.',
  delta:'Здесь сравниваются индекс Git и сохранённая версия Cortex. При устаревшем снимке сюда попадут и уже сохранённые в Git изменения.',
  unique:'Один файл может встречаться в обеих группах изменений. В этом итоге он учитывается один раз.',
  inventory:'Показаны только файлы, вошедшие в снимок. Определения — найденные в них функции, классы и другие именованные части кода.',
  search:'Введите только имя с точным регистром, без пути и скобок. Если совпадений несколько, выберите определение по типу файла и строке.',
  incoming:'Эти места используют выбранный символ. Нажмите имя, чтобы проверить, что зависит от него самого.',
  outgoing:'Эти функции и компоненты использует выбранный символ. Нажмите имя, чтобы пройти дальше по цепочке.',
  rules:'Запись на другом SHA относится к иной версии проекта. Перед применением правила проверьте, действует ли оно в текущем коде.',
  decisions:'Здесь считаются сохранённые решения и отдельно отклонённые варианты. Отклонённый вариант не является действующим правилом.',
  parsing:'Если разбор неполный, часть связей может отсутствовать. Группа повторов объединяет одинаковые функции Python, а не файлы.',
  debt:'Статусы долга относятся ко всему проекту. Результат CI показан только для версии снимка. Открытие вкладки не запускает проверку.',
  measured:'Вызовы с привязкой к проекту. Не складывайте с интервалами Hermes. Кеш — часть входа, не отдельный счёт и не количество агентов.',
  periods:'Учтены только завершённые замеры Hermes. Чтение кеша — повторно использованные токены. По этому числу нельзя определить стоимость или число агентов.',
  rounds:'Токены из кеша уже входят во входные токены исполнителя. Не прибавляйте их повторно и не суммируйте этот блок с Hermes.',
  local:'Знаки — длина ответов Cortex, не токены модели. Локальный запрос не обязательно приводит к вызову модели.',
  log:'Показано до десяти последних обращений к проекту. Время указано в UTC, длительность — в миллисекундах. Содержимое запросов скрыто.'
}
const bubble = {side:'bottom',sideOffset:6,style:{maxWidth:'min(21rem, calc(100vw - 24px), var(--radix-tooltip-content-available-width, 21rem))',
  whiteSpace:'normal',overflowWrap:'anywhere',fontSize:13,lineHeight:1.45,padding:'8px 11px'}}
const explain = (id, child) => h(Tip,{...bubble,key:child.key,label:guidance[id],delayDuration:320},child)

// Нажатие закрепляет подсказку: её можно дочитать, убрав указатель со знака вопроса.
function Help({name,topic}) {
  const anchor = useRef(null)
  const leaving = useRef(false)
  const [mode,setMode] = useState('')
  const keep = e => { if (mode==='pin') e.preventDefault() }
  const toggle = e => { e.preventDefault(); setMode(mode==='pin' ? '' : 'pin') }
  // Не отменяем pointerleave: Radix сбрасывает на нём признак предыдущего наведения.
  const leave = () => {
    leaving.current = mode==='pin'
    queueMicrotask(()=>{leaving.current=false})
  }
  const change = open => {
    if (!open && leaving.current) return
    setMode(active => open ? active || 'hover' : '')
  }
  return h(Tooltip,{open:!!mode,onOpenChange:change,delayDuration:200},
    h(TooltipTrigger,{asChild:true,onPointerLeave:leave,onPointerDown:keep,onPointerMove:keep},
      button('?',toggle,{ref:anchor,className:'cx-question','aria-label':`Подсказка: ${name}`,
        onKeyDown:e=>{if (mode && e.key==='Escape') { e.stopPropagation(); setMode('') }}})),
    h(TooltipContent,{...bubble,onPointerDownOutside:e=>{if (anchor.current?.contains(e.target)) e.preventDefault()}},guidance[topic]))
}
const help = (name,topic) => h(Help,{name,topic})
const title = (name,topic) => h('h2',null,h('span',null,name),topic && help(name,topic))
const button = (caption,onClick,attrs={}) => h(Button,{size:'sm',type:'button',variant:'ghost',onClick,...attrs},caption)
const hint = value => el('help',value)
const line = (name,value) => el('line',h('span',null,name),h('strong',null,value))
const time = t => t ? `${t.slice(8,10)}.${t.slice(5,7)}.${t.slice(0,4)} ${t.slice(11)} UTC` : '—'

function Rail({ projects, current, choose, overview }) {
  const item = (name,id) => button(h('span',{className:'cx-info'},icon(id),name),
    id==='overview' ? overview : () => choose(name), {key:id+name,className:'cx-item',
      'aria-current':(id==='overview' ? !current : current===name) ? 'page' : undefined})
  return h('aside',{className:'cx-rail','aria-label':'Навигация Cortex'},el('brand',icon('brand',35),'Cortex'),
    !!projects.length && item('Обзор проектов','overview'),
    !!projects.length && h('small',null,'Проекты'),projects.map(name=>item(name,'repo')),
    el('foot',icon('lock',15),'Только чтение'))
}

function Overview({data, choose}) {
  if (!data.projects.length) return hint('Нет доступных проектов. Зарегистрируйте локальный проект.')
  return h('section',{'aria-label':'Доступные проекты'},
    data.legacy ? hint('Выберите проект. До перезапуска Hermes используется совместимый режим.') :
      hint('Выберите проект, чтобы сверить версию кода и посмотреть связи.'),
    el('projects',data.projects.map(name=>explain('choose',button(h('span',{className:'cx-info'},icon('repo',20),name,icon('next')),
      ()=>choose(name),{key:name,'aria-label':`Открыть ${name}`})))))
}

function ProjectSelect({ data: d, choose }) {
  if (!d?.projects?.length) return null
  if (d.projects.length === 1 && d.project) return h('strong', null, d.project)
  return h(Select, { value: d.project ?? '', onValueChange: choose },
    h(SelectTrigger, { 'aria-label': 'Проект', style: { maxWidth: '100%', width: 'auto', overflow: 'hidden' } },
      h(SelectValue, { placeholder: 'Выберите проект' })),
    h(SelectContent, null, d.projects.map(p => h(SelectItem, { key: p, value: p }, p))))
}

function Summary({ data:d }) {
  const g = d.git
  const status = {
    different_head:'HEAD отличается от снимка', dirty:'Есть локальные расхождения',
    matches:'HEAD совпадает, расхождений по метаданным нет',
    unknown:'HEAD совпадает, изменения не проверены', unavailable:'Не удалось сверить Git'
  }
  const matched = g.state === 'matches'
  return h('section',{'aria-label':'Версия проекта',className:'cx-status','data-tone':matched?'ok':'warn'},
    h('div',null,el('info',icon(matched?'ok':'warn'),h('strong',null,status[g.state] ?? 'Статус неизвестен'),help('HEAD и снимок','version')),
      g.state==='different_head' && hint('Связи и состав относятся к снимку, а не к текущему коду.'),
      g.state==='dirty' && hint('Локальные правки не включены в снимок.')),
    el('pair',h('div',null,'HEAD',h('code',null,g.head ?? '—')),icon('next',14),
      h('div',null,'Снимок',h('code',null,d.sha ?? '—'))))
}

function Inventory({data:d}) {
  return el('card',title('Состав снимка','inventory'),line('Код',num(d.files.code)),line('Документы',num(d.files.docs)),
    line('Тесты',num(d.files.test)),el('key',`Определения ${num(d.definitions)}`))
}

function Breakdown({changes:d}) {
  const kinds = ['code','test','docs','other']
  return el('card',title(`Уникальных файлов: ${num(d.total)}`,'unique'),
    d.total>0 && el('stack',kinds.filter(k=>d.kinds[k]>0).map(k=>h('span',{key:k,className:'cx-seg',
      'aria-hidden':true,'data-kind':k, style:{flexGrow:d.kinds[k]}}))),
    kinds.map(k=>h('div',{key:k,className:'cx-line'},h('span',null,
      h('i',{className:'cx-seg','data-kind':k}),label(k)),h('strong',null,num(d.kinds[k])))))
}

function Changes({ data }) {
  const d = data.git.changes
  return el('columns', d ? h('div',null,
    el('card',title('Рабочее дерево и индекс Git','folder'),line('Изменились по размеру или времени',num(d.modified)),
      line('Отсутствуют на диске',num(d.missing)),line('Вне индекса Git',num(d.outside))),
    el('card',title('Индекс Git и снимок Cortex','delta'),line('Изменены или удалены',num(d.delta)),
      line('Есть только в Git',num(d.added))),
    hint('Сверка по метаданным, не полный git status. Новые файлы учитываются только в известных каталогах, без правил игнорирования.')) :
    el('card',hint('Данные рабочего дерева недоступны. Проверьте локальный репозиторий и обновите экран.')),
    h('div',null,d && h(Breakdown,{changes:d}),h(Inventory,{data})))
}
