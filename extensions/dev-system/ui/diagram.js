// Один уровень связей вокруг выбранного узла. Полный список остаётся доступен под схемой.
const canvasStyle=`
.cortex-shell .cx-canvas{position:relative;overflow:auto;max-height:420px;overscroll-behavior:contain;border:1px solid var(--line);border-radius:8px;cursor:grab;background:radial-gradient(var(--line) 1px, transparent 1px) 0 0/14px 14px}
.cortex-shell .cx-canvas:active{cursor:grabbing}
.cortex-shell .cx-canvas svg{display:block;max-width:none;user-select:none}
.cortex-shell .cx-canvas .cx-target{cursor:pointer;outline:none}
.cortex-shell .cx-canvas .cx-target:is(:hover,:focus-visible) rect{stroke:var(--ac);stroke-width:3}
.cortex-shell .cx-canvas text{fill:var(--ink);font:500 13px 'Segoe UI',sans-serif}
.cortex-shell .cx-canvas text.cx-subtle{fill:var(--soft);font-size:11px}
.cortex-shell .cx-canvas-tools{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:12px}`
function moduleOwners(map){
  const owners=new Map()
  for(const [a,b,type]of map.edges)if(type==='contains'&&map.nodes[a].kind==='module')owners.set(b,a)
  for(const [a,b,type]of map.edges)if(type==='defines'&&owners.has(a))owners.set(b,owners.get(a))
  return owners
}
function diagramSide(nodes,items,owners,group){
  const groups=new Map()
  for(const [i,role]of items){
    const key=group?(owners.get(i)??i):i
    if(!groups.has(key))groups.set(key,{i:key,label:nodes[key].name,role:roleLabel(role),count:0})
    groups.get(key).count++
  }
  return [...groups.values()]
}
function Diagram({map,id,incoming,outgoing,open}){
  const [zoom,set]=useState(100),[group,toggle]=useState(false),drag=useRef(null),view=useRef(null)
  const owners=useMemo(()=>moduleOwners(map),[map])
  const sides=useMemo(()=>[incoming,outgoing].map(items=>diagramSide(map.nodes,items,owners,group)),[map,incoming,outgoing,owners,group])
  const height=Math.max(200,68*Math.min(10,Math.max(...sides.map(x=>x.length)))+52),mid=height/2+12
  const focus=map.nodes[id]
  function box(x,y,n,center=false){
    const activate=()=>open(n.i)
    const desc=center?'Текущий узел':n.count>1?`${n.count} связей · модуль`:n.role
    const attr=center?{}:{className:'cx-target',tabIndex:0,role:'button','aria-label':'Перейти: '+n.label,
      onClick:activate,onKeyDown:e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();activate()}}}
    return h('g',{key:x+':'+n.i,transform:`translate(${x} ${y})`,...attr},
      h('title',null,n.label+' · '+desc),h('rect',{x:-96,y:-25,width:192,height:50,rx:9,
        stroke:center?'var(--ac)':'var(--soft)',fill:center?'var(--tint)':'var(--paper)'}),
      h('text',{textAnchor:'middle',y:-2},n.label.length>22?n.label.slice(0,20)+'…':n.label),
      h('text',{textAnchor:'middle',className:'cx-subtle',y:15},desc.slice(0,26)))
  }
  const boxes=[],links=[]
  sides.forEach((side,k)=>{
    const items=side.slice(0,10)
    items.forEach((n,j)=>{
      const y=mid+(j-(items.length-1)/2)*68
      const x1=k?476:208,x2=k?552:284,y1=k?mid:y,y2=k?y:mid
      links.push(h('path',{key:k+':'+j,d:`M${x1} ${y1} C${x1+39} ${y1},${x2-39} ${y2},${x2} ${y2} m-6 -4 l6 4 -6 4`,
        fill:'none',stroke:'var(--soft)',strokeWidth:1.5}))
      boxes.push(box(k?648:112,y,n))
    })
  })
  function reset(){set(100);toggle(false);view.current?.scrollTo(0,0)}
  const pan=e=>{
    if(e.button!==0||e.pointerType!=='mouse'||e.target.closest('.cx-target'))return
    const el=e.currentTarget;el.setPointerCapture(e.pointerId)
    drag.current={x:e.clientX+el.scrollLeft,y:e.clientY+el.scrollTop}
  }
  return el('card',h('style',null,canvasStyle),title('Схема связей'),
    el('canvas-tools',button('Меньше',()=>set(z=>Math.max(50,z-25)),{disabled:zoom<=50}),
      h('span',{'aria-live':'polite'},zoom+'%'),button('Больше',()=>set(z=>Math.min(200,z+25)),{disabled:zoom>=200}),
      button(group?'По узлам':'По модулям',()=>toggle(!group),{'aria-pressed':group}),button('Сбросить вид',reset)),
    h('div',{ref:view,className:'cx-canvas',tabIndex:0,role:'region','aria-label':'Панорама зависимостей',
      onPointerDown:pan,onPointerMove:e=>{if(drag.current)e.currentTarget.scrollTo(drag.current.x-e.clientX,drag.current.y-e.clientY)},
      onLostPointerCapture:()=>{drag.current=null}},
      h('svg',{width:760*zoom/100,height:height*zoom/100,viewBox:`0 0 760 ${height}`},
        h('text',{x:16,y:22},'Входящие: '+sides[0].length),h('text',{x:552,y:22},'Исходящие: '+sides[1].length),
        links,boxes,box(380,mid,{i:id,label:focus.name},true))),
    hint('Перемещайте схему мышью или стрелками. Нажмите на узел для перехода. До 10 узлов с каждой стороны, все связи — в списках ниже.'))
}
