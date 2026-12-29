"""Память журнала. Между задачами переносим только явно записанные уроки проекта."""
import re

from cortex.index.store import PRIVATE, clean


def safe(text):
    # Проверять до усечения: старый журнал и ссылки могли попасть в БД до фильтрации.
    return clean(text)==text and not re.search(
        r'(?i)\b(?:token|auth|credential|sessionid|пароль|токен)\s*[:=]|https?://\S+\?\S+=',text)


def recheck(project,sha):
    return sha!=project['sha'] or 'overlay' in project.keys()


def lessons(db,project,words,targets=()):
    if not words and not targets:
        return []
    rows=db.execute("""SELECT task,kind,note,sha,created,version FROM events
        WHERE project=? AND (kind LIKE 'task/lesson/%' OR kind LIKE 'task/retire/%')
        ORDER BY task,version DESC""",(project['name'],))
    ranked=[]
    seen=set()
    for row in rows:
        _,op,topic=row['kind'].split('/')
        key=(row['task'],topic)
        if key in seen:
            continue
        seen.add(key)
        if op=='retire' or not all(map(safe,(*key,row['note']))):
            continue
        note,_,ref=row['note'].rpartition('\nref: ')
        if not note or not ref or PRIVATE.search(ref):
            continue
        text=' '.join((topic,note,ref)).casefold()
        if targets:
            score=sum(bool(re.search(r'(?<![\w$])'+re.escape(t.casefold())+r'(?![\w$])',text))
                      for t in targets)
        else:
            terms=re.findall(r'[^\W_]+',text)
            score=sum(any(term.startswith(w) for term in terms) for w in words if len(w)>=3)
        if not score:
            continue
        item=dict(topic=topic,task=row['task'],version=row['version'],source=ref,
                  recorded=row['created'],sha=row['sha'],recheck=recheck(project,row['sha']),
                  excerpt=note[:240],truncated=len(note)>240)
        ranked.append((score,row['created'],item))
    return [x[2] for x in sorted(ranked,key=lambda x:x[:2],reverse=True)[:2]]


def related(db,p,task,terms):
    if not terms:
        return []
    from cortex.visualization.atlas import permitted
    return [x for x in lessons(db,p,[],terms) if not x['recheck'] and x['task']!=task and
            permitted(x['task']) and re.fullmatch(r'[\w.-]{1,80}',x['task'])]


def recall(db,p,board):
    """Актуальная формулировка F/Q и решения независимо от первой страницы resume."""
    rows=db.execute("""SELECT kind,note,sha,version FROM events WHERE project=? AND task=?
        AND (kind IN ('decision','rejected','task/decision/','task/rejected/')
        OR kind LIKE 'task/feedback/%' OR kind LIKE 'task/revise/F%' OR kind LIKE 'task/answer/%')
        ORDER BY version DESC""",(p['name'],board.task))
    decisions=[]
    feedback=[]
    seen=set()
    for row in rows:
        kind=row['kind']
        key=''
        if kind.startswith('task/'):
            _,kind,key=kind.split('/')
        if key and key in seen:
            continue
        seen.add(key)
        if not safe(row['note']):
            continue
        item=dict(task=board.task,version=row['version'],sha=row['sha'],
                  recheck=recheck(p,row['sha']),excerpt=row['note'][:180])
        if len(row['note'])>180:
            item['truncated']=True
        if kind in ('feedback','revise'):
            feedback.append(dict(item,id=key,state=board.state(board.items[key])))
        else:
            if kind=='answer':
                question=board.items[key]
                if 'result' not in question or not safe(question['text']):
                    continue
                item.update(id=key,question=question['text'][:100])
            decisions.append(dict(item,kind=kind))
    # Открытое замечание важнее более свежего, но уже проверенного.
    feedback.sort(key=lambda i:i['state']=='passed')
    return dict(prior_feedback=feedback[:2],prior_decisions=decisions[:2])
