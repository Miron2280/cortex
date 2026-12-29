"""Автономный просмотр. Файл приватный, отдельный от пакета для передачи и HTTP API."""
from datetime import datetime,timezone
import json
from pathlib import Path
from cortex.visualization.atlas import build
from cortex.quality.change_review import scan,history
from cortex.agents.continuity import economy
from cortex.workflow.mentoring import advice,practice,history as memory
from cortex.index.store import project,git
from cortex.workflow.tasks import require


def collect(db,name,expected_sha,mode,focus) -> dict:
    p=project(db,name)
    require(p['sha']==expected_sha==git(p['root'],'rev-parse','--verify','HEAD'),'Устаревший SHA')
    graph=build(db,p)
    notes=memory(db,p,limit=250)
    lessons=practice(db,p)
    log=history(p,count=60)
    delta=scan(db,p,mode)
    guidance=advice(delta['files'])
    require(git(p['root'],'rev-parse','--verify','HEAD')==expected_sha,'HEAD изменился')
    return dict(name=name,focus=focus,sha=p['sha'],utc=datetime.now(timezone.utc).isoformat(timespec='minutes'),
                delta=delta,atlas=graph,events=notes,practice=lessons,log=log,observed=economy(db,p),advice=guidance)


def publish(db,name,output,expected_sha,mode='commit',focus=''):
    from cortex.visualization.atlas import permitted
    require(not focus or permitted(focus),'Проверьте имя узла')
    out=Path(output).absolute()
    suffix=out.suffix.lower()
    require(suffix in ('.html','.json') and out.parent.is_dir() and not out.exists(),'Требуется новый HTML или JSON')
    require(not str(out).startswith(('\\','//')) and out.parent.resolve()==out.parent,'Нужен локальный путь')
    for (root,) in db.execute('SELECT root FROM projects'):
        require(not out.is_relative_to(Path(root).absolute()),'Выберите каталог вне репозитория')
    with db:
        db.execute('BEGIN')
        data=collect(db,name,expected_sha,mode,focus)
    d=data['delta']
    if suffix=='.json':
        payload={k:data[k] for k in ('name','sha','focus','atlas','utc')}
        payload.update(schema='cortex-map-1',delta={'files':[dict(path=f['path'],diff=f['diff']) for f in d['files']]})
    else:
        payload=data
    from cortex.visualization.atlas_template import PAGE
    require(PAGE.count('@@PAYLOAD@@')==1,'Шаблон повреждён')
    encoded=json.dumps(payload,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<','\\u003c')
    require(len(encoded)<=64000000,'Слишком большой файл')
    if suffix=='.json':
        require(len(encoded.encode())<=32*1024*1024,'Карта превышает лимит Desktop')
    with out.open('x',encoding='utf-8',newline='\n') as stream:
        stream.write(encoded if suffix=='.json' else PAGE.replace('@@PAYLOAD@@',encoded))
    return dict(path=str(out),sha=data['sha'],counts=data['atlas']['counts'],edges=len(data['atlas']['edges']),
                issues=data['atlas']['issues'],files=len(d['files']),findings=sum(len(f['findings']) for f in d['files']),
                checks=len(data['advice']),version=d['version'])
