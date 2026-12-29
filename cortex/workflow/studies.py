"""Версионированное сравнение решений. Ссылки не загружаются автоматически."""
import json
from cortex.workflow import research
from urllib.parse import urlsplit
from cortex.workflow.tasks import load,require
from cortex.index.store import clean,project
from cortex.quality.debt import require_sha

SCHEMA=research.SCHEMA+"""
CREATE TABLE IF NOT EXISTS studies(project TEXT, task TEXT, rev INTEGER, sha TEXT, body TEXT,
 created TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(project,task,rev));
CREATE TABLE IF NOT EXISTS contracts(src TEXT, src_path TEXT, dst TEXT, dst_path TEXT,
 relation TEXT,src_sha TEXT,dst_sha TEXT,PRIMARY KEY(src,src_path,dst,dst_path,relation));
"""


def text(value,limit=400):
    require(isinstance(value,str) and 1<=len(value.strip())<=limit and clean(value)==value,
            'Заполните поле без секретов, не более '+str(limit)+' символов')
    return value.strip()


def source(db,p,ref):
    require(text(ref,350)==ref and not any(ord(c)<32 for c in ref) and chr(92) not in ref,
            'Некорректная ссылка')
    url=urlsplit(ref)
    if url.scheme:
        require(url.scheme=='https' and url.hostname and not url.username and not url.password
                and not url.query and '@' not in url.netloc and not any(c.isspace() for c in ref) and url.port!=0,'Нужна публичная HTTPS-ссылка без параметров')
    else:
        require(db.execute('SELECT 1 FROM files WHERE project=? AND path=?',
                           (p['name'],ref.split('#')[0])).fetchone(),'Путь не найден в снимке')


def study(db,p,task,revision=0) -> dict:
    row=db.execute('SELECT * FROM studies WHERE project=? AND task=? AND (?=0 OR rev=?) '
                   'ORDER BY rev DESC LIMIT 1',(p['name'],task,revision,revision)).fetchone()
    if not row:
        return dict(found=False,revision=0)
    report=json.loads(row['body'])
    registry,reasons=research.assess(db,p,row,report)
    return dict(found=True,revision=row['rev'],basis_sha=row['sha'],recheck=bool(reasons),
                recorded=row['created'],report=report,source_check='references only',
                registry=registry,reasons=reasons)


def save(db,p,task,revision,expected_sha,report,subjects=None,checks=None,valid_until='',task_version=None):
    require_sha(p,expected_sha)
    board=load(db,p,task)
    require(board.mode,'Нет управляемой задачи')
    require(task_version is None or task_version==board.version,'Изменена задача')
    require(isinstance(valid_until,str),'Нужна строка срока')
    require(study(db,p,task)['revision']==revision,'Версия исследования изменилась')
    fields={'problem','options','choice','why','test','rollback','revisit','visuals'}
    require(isinstance(report,dict) and set(report)==fields,'Нужны поля '+', '.join(sorted(fields)))
    for key in fields-{'options','visuals'}:
        text(report[key])
    options=report['options']
    require(isinstance(options,list) and 2<=len(options)<=5,'Нужны 2–5 альтернатив, первая — текущее решение')
    names=set()
    for item in options:
        require(isinstance(item,dict) and set(item)=={'name','benefit','risk','operations','source'},
                'Для варианта: name, benefit, risk, operations, source')
        for key in item:
            text(item[key],300)
        name=item['name'].strip().casefold()
        require(name not in names,'Повтор варианта')
        names.add(name)
        source(db,p,item['source'])
    require(report['choice'].strip().casefold() in names,'Выбор должен быть среди сравниваемых вариантов')
    require(isinstance(report['visuals'],list) and len(report['visuals'])<=6,'visuals: массив до 6 ссылок')
    for ref in report['visuals']:
        source(db,p,ref)
    research.register(db,p,task,revision+1,report,[] if subjects is None else subjects,
                      [] if checks is None else checks,valid_until)
    db.execute('INSERT INTO studies(project,task,rev,sha,body) VALUES(?,?,?,?,?)',
               (p['name'],task,revision+1,p['sha'],json.dumps(report,ensure_ascii=False)))
    return dict(task=task,revision=revision+1,choice=report['choice'])


def link(db,p,path,other,target,relation,expected_sha,target_sha,remove=False):
    q=project(db,other)
    require_sha(p,expected_sha)
    require_sha(q,target_sha)
    require(other!=p['name'] and relation in ('http','event','data','package'),'Недопустимый контракт')
    args=(p['name'],path,other,target,relation)
    require(isinstance(remove,bool),'remove должен быть логическим')
    if remove:
        n=db.execute('DELETE FROM contracts WHERE src=? AND src_path=? AND dst=? AND dst_path=? AND relation=?',args).rowcount
        return dict(removed=n)
    for repo,file in ((p,path),(q,target)):
        require(db.execute('SELECT 1 FROM files WHERE project=? AND path=?',(repo['name'],file)).fetchone(),
                'Обе стороны должны быть в зарегистрированных снимках')
    db.execute('INSERT OR REPLACE INTO contracts VALUES(?,?,?,?,?,?,?)',(*args,expected_sha,target_sha))
    return dict(saved=True)


def links(db,p,path='',offset=0) -> dict:
    require(offset>=0,'Неверное смещение')
    rows=db.execute("""SELECT c.*,a.sha actual_src,b.sha actual_dst FROM contracts c
        JOIN projects a ON a.name=c.src JOIN projects b ON b.name=c.dst
        WHERE (src=? AND (?='' OR src_path=?)) OR (dst=? AND (?='' OR dst_path=?))
        ORDER BY src,src_path,dst,dst_path,relation LIMIT 11 OFFSET ?""",
        (p['name'],path,path,p['name'],path,path,offset)).fetchall()
    return dict(edges=[dict(src=r['src'],src_path=r['src_path'],dst=r['dst'],dst_path=r['dst_path'],
                 relation=r['relation'],recheck=r['src_sha']!=r['actual_src'] or r['dst_sha']!=r['actual_dst'])
                 for r in rows[:10]],more=len(rows)>10)
