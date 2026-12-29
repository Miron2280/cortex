"""Предложения извлекаются из подтверждённых действий, не из личной переписки."""
import re
from cortex.workflow.knowledge import safe,lessons
from cortex.visualization.atlas import permitted
from cortex.workflow.tasks import task_update,require,load
from cortex.index.brief import workspace


def candidates(db,p,task='',limit=40) -> dict:
    require(isinstance(task,str) and (not task or permitted(task)) and type(limit) is int and 1<=limit<=100,'Проверьте параметры')
    rows=db.execute("""SELECT task,kind,version,note,sha,created FROM events WHERE project=? AND (?='' OR task=?)
      AND (kind='task/decision/' OR kind LIKE 'task/fail/%') ORDER BY rowid DESC LIMIT 300""",
      (p['name'],task,task)).fetchall()
    states={}
    items=[]
    for r in rows:
        name=r['task']
        if not permitted(name) or not re.fullmatch(r'[\w.-]{1,80}',name) or not safe(r['note']):
            continue
        if name not in states:
            states[name]=state(db,p,name)
        item=suggest(r,p,*states[name])
        if item:
            items.append(item)
        if len(items)>=limit:
            break
    return dict(items=items,limited=len(items)==limit or len(rows)==300)


def state(db,p,name):
    board=load(db,p,name)
    ignored={r[0].split('/')[-1] for r in db.execute("""SELECT kind FROM events WHERE project=? AND task=?
             AND (kind LIKE 'task/lesson/%' OR kind LIKE 'task/retire/%')""",(p['name'],name))}
    return board,ignored


def suggest(row,p,board,ignored):
    topic='event-'+str(row['version'])
    if topic in ignored:
        return None
    proof=None
    _,op,key=row['kind'].split('/')
    if op=='fail':
        proof=board.items.get(key,{}).get('result')
        if not proof or proof['op']!='pass' or proof['version']<=row['version'] or not safe(proof['note']):
            return None
    elif not board.closed and not any(i.get('result',{}).get('op')=='pass' and
             i['result']['version']>row['version'] for i in board.items.values()):
        return None
    item=proposal(row,proof,topic,p)
    if item:
        item['version']=board.version
        item['recheck'] = bool(item['recheck'] or board.summary()['pending'])
    return item


def proposal(row,proof,topic,p) -> dict | None:
    text=row['note'].partition('\nref: ')[0]
    if proof:
        solution=proof['note'].partition('\nref: ')[0]
        text='Ошибка: '+text[:115]+' Проверка: '+solution[:165]
    if not text or not permitted(text[:300]):
        return None
    # Решение и проверка могут относиться к разным коммитам. Сохраняем обе версии.
    checked=proof['sha'] if proof else row['sha']
    return dict(task=row['task'],topic=topic,kind='repair' if proof else 'decision',
                sha=row['sha'],checked=checked,recheck=checked!=p['sha'],note=text[:300],
                ref=row['task']+':'+str(row['version'])+(':'+str(proof['version']) if proof else ''))


def review(db,p,task,topic,version,expected_sha,verdict):
    require(verdict in ('keep','skip'),'Выберите keep или skip')
    require(expected_sha==p['sha'] and workspace(p)['state']=='matches','Нужна актуальная чистая версия')
    board=load(db,p,task)
    require(version==board.version,'Переоткройте запись')
    item=next((x for x in candidates(db,p,task,100)['items'] if x['topic']==topic),None)
    require(item and (verdict=='skip' or not item['recheck']),'Предложение изменилось или требует новой проверки')
    assert item is not None
    if verdict=='keep':
        change=dict(op='lesson',id=topic,note=item['note'],ref=item['ref']+'@'+expected_sha)
    else:
        change=dict(op='retire',id=topic,note='Отклонено при просмотре предложения')
    return task_update(db,p,task,version,expected_sha,[change])


def connections(db,p,task):
    require(permitted(task),'Проверьте задачу')
    records=db.execute('SELECT DISTINCT sha FROM events WHERE project=? AND task=? ORDER BY rowid DESC LIMIT 24',
                       (p['name'],task)).fetchall()
    board=load(db,p,task)
    terms=re.findall(r'[^\W_]{4,}',board.goal.casefold())[:12]
    known=lessons(db,p,terms)
    return dict(task=task,version=board.version,commits=[x[0] for x in records],
                related=[x for x in known if x['task']!=task and not x['recheck']],
                suggestions=candidates(db,p,task))
