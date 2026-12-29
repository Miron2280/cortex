"""Проверяемая передача работы и разбор повторов. Не создаёт заданий и приёмок."""
from collections import Counter, deque
import re

from cortex.index.brief import workspace
from cortex.index.graph import impact
from cortex.workflow.studies import study
from cortex.workflow.tasks import load, require, task_status
from cortex.index.store import clean
from cortex.agents.usage import usage


def resolve_link(db,p,link,remaining,gaps):
    target=link.get('symbol') or link.get('owner')
    if not target or not re.fullmatch(r'[\w$]{1,120}',target):
        gaps.add('unresolved_owner')
        return None
    if remaining<=0:
        gaps.add('node_limit')
        return None
    try:
        found=impact(db,p,target,link['path']).get('definitions',[])
    except ValueError:
        gaps.add('missing_definition')
        return None
    if len(found)!=1:
        gaps.add('ambiguous_owner')
        return None
    return found[0]


def expand_node(db,p,row,level,index,keys,limit,frontier,edges,gaps,tests):
    for direction in ('incoming','outgoing'):
        if row.get(direction+'_more'):
            gaps.add('edge_limit')
        for link in row.get(direction,[]):
            if link.get('kind')=='test':
                tests.add((link['path'],link['line']))
            definition=resolve_link(db,p,link,limit-len(keys),gaps)
            if definition is None:
                continue
            target=definition['symbol']
            key=(link['path'],target,definition['start'])
            if key not in keys:
                keys[key]=len(keys)
                frontier.append((definition,level+1))
            a,b=(index,keys[key]) if direction=='outgoing' else (keys[key],index)
            edges.add((a,b,link['line'],link['relation']))


def neighborhood(db,p,symbol,path='',depth=2,limit=20):
    require(type(depth) is int and 1<=depth<=3 and type(limit) is int and 2<=limit<=50,
            'Глубина 1–3, размер 2–50')
    first=impact(db,p,symbol,path)
    if len(first.get('definitions',[]))!=1:
        return {'candidates':first.get('candidates',first.get('definitions',[])),
                'ambiguous':True,'next':'Уточните путь или определение'}
    root=first['definitions'][0]
    frontier=deque([(root,0)])
    nodes=[]
    keys={(root['path'],symbol,root['start']):0}
    edges=set()
    gaps=set()
    tests=set()
    while frontier:
        row,level=frontier.popleft()
        index=keys[row['path'],row['symbol'],row['start']]
        if row.get('partial'):
            gaps.add('partial_parse')
        nodes.append(dict(id=index,path=row['path'],symbol=row['symbol'],line=row['start'],depth=level))
        if level>=depth:
            continue
        expand_node(db,p,row,level,index,keys,limit,frontier,edges,gaps,tests)
    if not tests:
        gaps.add('no_test_reference_in_window')
    return dict(nodes=nodes,edges=[dict(src=a,dst=b,line=l,relation=r) for a,b,l,r in sorted(edges)],
                tests=[dict(path=k,line=l) for k,l in sorted(tests)],gaps=sorted(gaps),
                depth=depth,basis='indexed syntax candidates, not execution or test coverage')


def continuity(db,p,task,expected_sha='',version=None):
    board=load(db,p,task)
    require(board.mode,'Нет оформленной работы')
    require((not expected_sha or expected_sha==p['sha']) and
            (version is None or type(version) is int and version==board.version),'Версия или SHA изменились')
    state=workspace(p)
    current: dict=task_status(db,p,task)
    questions=[k for k in current['pending'] if board.items[k]['kind'] in ('question','blocker')]
    report=study(db,p,task)
    data=usage(db,p,task)
    result=dict(task=task,version=board.version,goal=clean(board.goal)[:250],workspace=state['state'],
                next=current['next'],job=current['job'],release_missing=current['missing'],
                pending=dict(list(current['pending'].items())[:12]),pending_count=len(current['pending']),
                question=dict(id=questions[0],text=clean(board.items[questions[0]]['text'])[:250]) if questions else None,
                decisions=[dict(kind=x['kind'],note=clean(x['note'])[:200],version=x['version'],
                                recheck=x['sha']!=p['sha']) for x in board.decisions[-3:]],
                research={k:report[k] for k in ('found','revision','recheck','reasons') if k in report},
                repeats=data['exact_repeats'][:3])
    if state['state']!='matches' or workspace(p)!=state:
        result.update(blocked='verify_worktree',next='check_version')
    return result


def retrospective(db,p,task):
    board=load(db,p,task)
    require(board.mode,'Нет оформленной работы')
    events=Counter()
    failures=Counter()
    lessons={}
    for r in db.execute('SELECT kind,sha,note,version FROM events WHERE project=? AND task=? '
                        'AND kind LIKE ? ORDER BY version',(p['name'],task,'task/%')):
        _,kind,key=r['kind'].split('/',2)
        events[kind]+=1
        if kind=='fail':
            failures[key]+=1
        if kind=='lesson':
            lessons[key]=dict(subject=key,version=r['version'],recheck=r['sha']!=p['sha'],
                              excerpt=clean(r['note'])[:160])
        elif kind=='retire':
            lessons.pop(key,None)
    counters=usage(db,p,task)
    prompts=[]
    if events['feedback'] or failures:
        prompts.append('Какой пример приёмки поймал бы возврат до изменения кода?')
    if events['revise'] or events['amend_source']:
        prompts.append('Какое уточнение изменило границу задачи?')
    if counters['exact_repeats']:
        prompts.append('Какой результат можно повторно использовать на том же SHA?')
    if events['decision'] and not lessons:
        prompts.append('Какое решение можно обосновать и сохранить как проектное правило?')
    return dict(task=task,version=board.version,events=dict(events),failed_checks=failures.most_common(5),
                lessons=list(lessons.values())[-8:],lesson_count=len(lessons),prompts=prompts,
                reads=counters['local_reads'],repeats=counters['exact_repeats'],
                measured=counters['hermes_closed'],developer=counters['developer'],
                limit='recorded events only; characters are not tokens or savings')
