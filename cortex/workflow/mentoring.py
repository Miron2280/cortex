"""Рекомендации основаны на наблюдениях локального проекта, а не на оценке автора."""
from collections import Counter, defaultdict
import json
from cortex.visualization.atlas import permitted
from cortex.index.store import clean
from cortex.workflow.tasks import require


def history(db,p,task='',offset=0,limit=20) -> dict:
    require(isinstance(task,str) and (not task or permitted(task)) and type(offset) is int
            and 0<=offset and type(limit) is int and 1<=limit<=500,'Проверьте параметры истории')
    rows=db.execute("""SELECT task,kind,note,sha,version,created FROM events WHERE project=?
        AND (?='' OR task=?) AND (kind LIKE 'task/decision/%' OR kind LIKE 'task/rejected/%'
        OR kind LIKE 'task/lesson/%' OR kind LIKE 'task/retire/%' OR kind LIKE 'task/answer/%'
        OR kind IN ('decision','rejected')) ORDER BY rowid DESC LIMIT ? OFFSET ?""",
        (p['name'],task,task,limit+1,offset)).fetchall()
    events=[]
    for r in rows[:limit]:
        if not permitted(r['task']):
            continue
        parts=r['kind'].split('/')
        kind=parts[1] if len(parts)>1 else parts[0]
        text,_,ref=r['note'].partition('\nref: ')
        events.append(dict(task=r['task'],kind=kind,version=r['version'],date=r['created'],
                        topic=parts[-1] if len(parts)>2 and permitted(parts[-1]) else '',
                        note=clean(text)[:600],ref=ref if permitted(ref) else '',
                        sha=r['sha'],recheck=r['sha']!=p['sha']))
    studies=[]
    for r in db.execute("""SELECT task,rev,body,sha,created FROM studies WHERE project=? AND (?='' OR task=?)
                          ORDER BY rowid DESC LIMIT ? OFFSET ?""",(p['name'],task,task,limit+1,offset)):
        if not permitted(r['task']):
            continue
        try:
            record=json.loads(r['body'])
            options=[dict(name=clean(x['name']),risk=clean(x['risk']),benefit=clean(x['benefit']))
                     for x in record['options']]
            studies.append(dict(task=r['task'],revision=r['rev'],sha=r['sha'],date=r['created'],
                                choice=clean(record['choice']),why=clean(record['why']),alternatives=options,
                                recheck=r['sha']!=p['sha']))
        except (ValueError,TypeError,KeyError):
            continue
    more=len(rows)>limit or len(studies)>limit
    return dict(records=events,studies=studies[:limit],next_offset=offset+limit if more else None)


def practice(db,p,task='') -> dict:
    require(isinstance(task,str) and (not task or permitted(task)),'Неверный ID')
    periods=defaultdict(Counter)
    repeat=Counter()
    examples=defaultdict(set)
    for r in db.execute("""SELECT task,kind,strftime('%Y-%m',created) month,version FROM events
            WHERE project=? AND (?='' OR task=?) AND kind LIKE 'task/%' ORDER BY rowid""",(p['name'],task,task)):
        k,_,subject=r['kind'][5:].partition('/')
        month=r['month'] or '—'
        if k not in ('create','fail','feedback','revise','amend_source','pass','lesson','answer','close'):
            continue
        periods[month][k]+=1
        if k=='fail':
            repeat[r['task'],subject]+=1
        if k in ('feedback','revise','amend_source','fail') and permitted(r['task']):
            examples[k].add(r['task'])
    totals=Counter()
    for month_counts in periods.values():
        totals.update(month_counts)
    actions=[]
    def add(trigger,exercise,measure):
        if totals[trigger]:
            actions.append(dict(signal=trigger,count=totals[trigger],examples=sorted(examples[trigger])[:5],
                                exercise=exercise,measure=measure))
    add('feedback','До правки запишите один пример «до → после» и граничный случай.','Сравните число возвратов на завершённую задачу.')
    add('fail','Сначала воспроизведите отказ и оставьте регрессионный тест.','Проверьте, повторялся ли отказ по тому же пункту.')
    add('revise','Для каждого требования выпишите исключения и критерий приёмки.','Сравните число правок требований после начала работы.')
    add('amend_source','Сверьте исходную постановку с матрицей требований до назначения.','Посчитайте исправленные исходные пункты.')
    recurring=[dict(task=t,item=k,failures=n) for (t,k),n in repeat.most_common()
               if n>1 and permitted(t) and permitted(k)]
    return dict(periods=[dict(month=k,**periods[k]) for k in sorted(periods)[-12:]],
                totals=dict(totals),recurring=recurring[:20],recommendations=actions,
                basis='Журнал проекта, не оценка автора. События не равны дефектам. Месяцы UTC.')


def advice(files):
    suggestions=[]
    for f in files:
        seen=set()
        for x in f['findings']:
            rule=x['rule']
            if rule in seen:
                continue
            seen.add(rule)
            if rule=='same_python_ast':
                what='Сопоставить контракты и выделить общую реализацию.'
                other='При разных гарантиях оставить независимые функции и описать различие тестом.'
            elif rule in ('function_lines','function_branches','large_file_growth'):
                what='Отделить решение от ввода-вывода и протестировать крайние ветви.'
                other='Для единого инварианта оставить алгоритм вместе, вынести адаптеры.'
            elif rule=='author_comment':
                what='Заменить ссылку на автора или согласование технической причиной.'
                other='Перенести ход обсуждения в историю решений, в коде оставить только инвариант.'
            else:
                what='Сверить новые имена и комментарии с правилами модуля.'
                other='Не переименовывать публичный контракт без совместимого перехода.'
            suggestions.append(dict(path=f['path'],line=x.get('line',1),rule=rule,action=what,alternative=other))
        if f['kind']=='code' and f['impacted'] and not any(x['kind']=='test' for x in f['impacted']):
            suggestions.append(dict(path=f['path'],line=1,rule='check_consumers',
              action='Есть потребители без прямой ссылки из теста в выборке. Проверить контракт на границе.',
              alternative='Подтвердить сценарий существующим интеграционным тестом. Это не доказательство отсутствия тестов.'))
    return suggestions
