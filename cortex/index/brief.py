"""Компактный контекст из зарегистрированного проекта без смены ветки."""
import json
import re
from pathlib import Path
from subprocess import SubprocessError

from cortex.index.context_rank import gaps, locate, targeted_hits, unresolved
from cortex.index.graph import impact
from cortex.workflow.intake import assess, clarification, draft
from cortex.workflow.knowledge import lessons, recall, safe
from cortex.index.store import clean, git


def workspace(p):
    root = Path(p['root'])
    try:
        if Path(git(root,'rev-parse','--show-toplevel')).resolve() != root:
            return {'state':'wrong_root'}
        rows = git(root,'status','--porcelain=v2','--branch','--no-renames',
                   '--untracked-files=normal','--ignore-submodules=none','-z').split('\0')
    except (OSError, SubprocessError):
        return {'state':'unavailable'}
    fields = {r.split(' ',2)[1]:r.split(' ',2)[2] for r in rows if r.startswith('# branch.')}
    head = fields.get('branch.oid','')
    dirty = sum(bool(r) and not r.startswith('# ') for r in rows)
    state = 'different_head' if head!=p['sha'] else 'dirty' if dirty else 'matches'
    return dict(root=str(root),branch=fields.get('branch.head','')[:100],head=head,
                changes=dirty,state=state)


def terms_for(task):
    if not task.strip() or len(task)>600:
        raise ValueError('Нужно короткое описание задачи до 600 символов')
    words=[]
    for word in re.findall(r'[^\W_]+',task.casefold()):
        if word in {'добавить','добавь','как','для','найди','нужно','надо','при','что','где',
                    'the','and','with','find','возможность','реализовать','проверить'} or len(word)<2:
            continue
        if len(word)>=6 and re.fullmatch('[а-яё]+',word):
            word=re.sub('(иями|ами|ого|ение|ения|ание|ания|ий|ое|ую|ые|ом|ов|ах|и|а|у|е|ы)$','',word)
        if word not in words:
            words.append(word)
    if not words:
        raise ValueError('Нужны ключевые слова')
    return words[:8]


def render(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'))


def enrich_topics(db,project,words,hits):
    # Вступление модуля информативнее случайных совпадений по всему файлу.
    from itertools import combinations
    expr=' OR '.join(f'("{a}"* AND "{b}"*)' for a,b in combinations(words,2))
    rows=db.execute("SELECT f.path,substr(docs.body,1,420) FROM docs JOIN files f "
                    "ON f.rowid=docs.rowid WHERE docs MATCH ? AND f.project=? AND "
                    "f.kind='code' AND f.path NOT LIKE '%/docs/%' ORDER BY rank,f.path LIMIT 450",
                    (expr,project))
    ranked=[]
    for path,lead in rows:
        count=sum(w in lead.casefold() for w in words)
        if count<2 or Path(path).stem=='__init__':
            continue
        lineno,text=max(enumerate(lead.splitlines(),1),key=lambda pair:
                        sum(w in pair[1].casefold() for w in words))
        score=count+2*sum(w in text.casefold() for w in words)-lineno/100
        ranked.append((score,dict(path=path,line=lineno,text=text.strip()[:160],via='module lead')))
    ordered=[row for _,row in sorted(ranked,key=lambda pair:-pair[0])]
    # При равной теме не вытеснять клиентскую часть несколькими серверными модулями.
    best=[]
    seen=set()
    for row in ordered:
        ext=Path(row['path']).suffix
        if ext not in seen:
            best.append(row)
            seen.add(ext)
    best=(best+[row for row in ordered if row not in best])[:3]
    paths={row['path'] for row in best}
    hits['code']=(best+[row for row in hits['code'] if row['path'] not in paths])[:4]
    if not hits['test']:
        for hit in best:
            stem=Path(hit['path']).stem
            if len(stem)<5 or not stem[0].isupper():
                continue
            for row in db.execute("SELECT f.path FROM docs JOIN files f ON f.rowid=docs.rowid "
                                  "WHERE docs MATCH ? AND f.project=? AND f.kind='test' "
                                  "AND instr(docs.body,?)>0 ORDER BY rank,f.path LIMIT 2",
                                  ('"'+stem.replace('"','""')+'"',project,stem)):
                hits['test'].append(dict(path=row[0],mentions=stem))


def collector(result,header,budget):
    def add(key,item,single=False):
        if isinstance(item,dict):
            item={k:'[скрыто]' if isinstance(v,str) and k!='sha' and not safe(v) else v
                  for k,v in item.items()}
        elif isinstance(item,str) and not safe(item):
            item='[скрыто]'
        if single:
            result[key]=item
        else:
            result.setdefault(key,[]).append(item)
        if len(render({**header,**result}))>budget:
            if not single:
                result[key].pop()
            if single or not result[key]:
                del result[key]
            result['limited']=True
            return False
        return True
    return add


def add_intake(hints,parts,add,question):
    if question.get('fork'):
        add('check_before_asking',question['fork']['verify'])
    for part in parts:
        add('draft',part)
    for hint in hints.get('research',[]):
        add('research',hint)


def thematic(db,p,task,words):
    from cortex.navigator import search
    query=' '.join(words)[:150]
    if re.fullmatch(r'[\w$.-]{2,120}',task) and len(re.findall(r'[^\W_]+',task))<=10:
        query=task
    hits=search(db,p,query)
    if not hits['code'] and len(words)>2:
        query=' '.join(words[:2])[:150]
        hits=search(db,p,query)
    if len(words)>=3:
        enrich_topics(db,p['name'],words,hits)
    hits['code'].sort(key=lambda row:not row.get('text','').startswith('@router.'))
    for hit in hits['code']:
        line=hit.get('line')
        if not line:
            continue
        row=db.execute('SELECT s.symbol FROM files f JOIN symbols s ON s.fid=f.rowid '
            'WHERE f.project=? AND f.path=? AND s.start<=? AND s.stop>=? '
            'ORDER BY (s.start=?+1 AND ? LIKE "@router.%") DESC,s.stop-s.start,s.symbol LIMIT 1',
            (p['name'],hit['path'],line+int(hit.get('text','').startswith('@router.')),line,line,hit.get('text',''))).fetchone()
        if not row and hit.get('via')=='module lead':
            row=db.execute('SELECT s.symbol FROM files f JOIN symbols s ON s.fid=f.rowid '
                           'WHERE f.project=? AND f.path=? AND s.symbol=? LIMIT 1',
                           (p['name'],hit['path'],Path(hit['path']).stem)).fetchone()
        if row:
            graph=impact(db,p,row[0],hit['path'])
            if graph.get('definitions'):
                return query,hits,graph
    return query,hits,{}


def ranked(db,p,task):
    graph=locate(db,p,task)
    targets=[]
    if graph is not None:
        hits=targeted_hits(db,p,graph)
        rows=graph.get('definitions') or graph.get('candidates',[])
        targets=list(dict.fromkeys(s['symbol'] for s in rows))
        if graph.get('term'):
            targets.append(graph['term'])
        elif graph.get('definitions'):
            targets.append(rows[0]['path'])
        else:
            targets.extend(f['path'] for f in graph.get('files',[]))
        query=targets[0][:150] if targets else ''
        words=[]
    else:
        words=terms_for(task)
        query,hits,graph=thematic(db,p,task,words)
    return query,hits,graph,words,targets


def add_query(result,header,budget,mode,query,graph,journal):
    candidates=graph.get('candidates',[])
    result.update(query=query if safe(query) else '[скрыто]',basis='worktree; history from HEAD; recheck task evidence' if mode=='overlay' else 'pinned Git; syntax and text candidates only',limited=False)
    if candidates or graph.get('ambiguous_path'):
        result['ambiguous']=True
    notes=journal.get('events',[])
    if notes:
        result['latest_version']=notes[0]['version']
        if any(event['sha']!=header['sha'] for event in notes):
            result['task_version_warning']='other snapshot; verify with resume'
    if journal.get('more_witnesses'):
        result.update(more_witnesses=True,next_scope_offset=journal['next_scope_offset'],limited=True)
    if journal.get('next_before') or graph.get('more'):
        result['limited']=True
    for key in ('intake','query'):
        if len(render({**header,**result}))+100>budget:
            result.pop(key,None)
            result['limited']=True
    if len(render({**header,**result}))>budget:
        raise ValueError('Увеличьте бюджет для метаданных снимка')


def add_workflow(db,p,task_id,flow,add):
    if flow:
        if 'overlay' not in p.keys():
            from cortex.workflow.flow import route
            current=route(db,p,task_id)
            add('control',dict(next=current['next'],job=(current['assignment'] or {}).get('id')))
        add('workflow',dict(status=flow['status'],pending=list(flow['pending'])[:12],
                            pending_count=len(flow['pending']),missing=flow['missing']))


def add_question(result,board,hints,add):
    # При навигации по имени риск может быть указан только в сохранённой постановке.
    scope=hints
    if not scope and board and board.mode in ('fix','feature'):
        scope=assess(board.goal)
    question=clarification(scope or {},board)
    if result.get('ambiguous') and 'question_id' not in question:
        question=dict(ask_next='Какой путь к файлу и строку определения взять для анализа?')
    if question and add('ask_next',question['ask_next'],single=True):
        if 'question_id' in question:
            add('question_id',question['question_id'],single=True)
        fork=question.get('fork')
        if isinstance(fork,dict):
            add('fork',{k:fork[k] for k in ('gap','options')},single=True)
    return question


def add_connections(db,p,definitions,add,result):
    for item in definitions:
        for direction in ('incoming','outgoing'):
            if item[direction]:
                add(direction,item[direction][0])
            if item.get(direction+'_more'):
                result['limited']=True
        external=unresolved(db,p['name'],item)
        if external:
            add('gaps','unresolved_targets')
            for edge in external[:2]:
                add('unresolved',edge)
            if len(external)>2:
                result['limited']=True


def add_background(db,p,task,task_id,definitions,hits,result,add):
    if task_id:
        from cortex.workflow.studies import study
        prior=study(db,p,task_id)
        from cortex.workflow.research import matches
        if prior['found'] and prior['recheck']:
            add('comparison_gap',prior['reasons'])
        elif prior['found'] and matches(prior,task):
            add('comparison',dict(revision=prior['revision'],choice=prior['report']['choice'],
                                  recheck=prior['recheck'],revisit=prior['report']['revisit']))
    if definitions:
        from cortex.workflow.studies import links
        path=definitions[0]['path']
        for edge in links(db,p,path)['edges'][:2]:
            add('contracts',edge)
        for finding in db.execute("SELECT rule,symbol,status,last_sha FROM debt WHERE project=? "
                                  "AND path=? AND EXISTS (SELECT 1 FROM sightings s WHERE s.project=debt.project "
                                  "AND s.fingerprint=debt.fingerprint AND s.sha=?) AND status!='resolved' "
                                  "ORDER BY version DESC,fingerprint LIMIT 2",(p['name'],path,p['sha'])):
            add('debt',dict(finding))
    primary=definitions or (hits['code'] if not result.get('ambiguous') else [])
    if primary:
        try:
            log=git(p['root'],'log','--no-merges','-3','--format=%h %cs %s',p['sha'],'--',primary[0]['path'])
            for entry in log.splitlines():
                add('history',clean(entry)[:150])
        except (SubprocessError,OSError):
            add('gaps','history_unavailable')


def fill_remaining(memory,notes,definitions,hits,result,add):
    for key,items in memory.items():
        for extra in items[1:]:
            add(key,extra)
    if notes:
        add('events',notes[0])
    for item in definitions:
        for direction in ('incoming','outgoing'):
            for edge in item[direction][1:]:
                add(direction,edge)
    for event in notes[1:]:
        if not result.get('events') or result['events'][-1]['version']!=event['version']+1:
            break
        add('events',event)
    for i in range(1,4):
        for key in ('code','test','docs'):
            if i<len(hits[key]):
                add(key,hits[key][i])


def add_brief_intake(task,header,result,budget,state,mode):
    hints=assess(task)
    parts=draft(task) if hints else []
    if hints:
        result['intake']={k:v for k,v in hints.items() if k in ('depth','suggested','read_only','lifecycle')}
        if parts:
            result['intake']['candidate_count']=len(parts)
        if len(render({**header,**result}))+130>budget:
            result.pop('intake')
    if mode=='worktree' and state['state']!='matches':
        result['blocked']='Reindex clean HEAD or explicitly request snapshot; local changes excluded.'
        if hints and 'intake' in result:
            result['limited']=False
            add_intake(hints,parts,collector(result,header,budget),{})
    return hints,parts


def context(db,p,task,budget=4000,task_id='',mode='worktree',expected_sha=''):
    from cortex.navigator import resume
    from cortex.workflow.tasks import load
    if not 800<=budget<=16000 or mode not in ('worktree','snapshot','overlay'):
        raise ValueError('budget: 800–16000 символов, mode: worktree или snapshot')
    state=workspace(p)
    header=dict(project=p['name'],sha=p['sha'])
    if mode=='overlay':
        header['overlay']=p['overlay']
    result: dict = dict(mode=mode,workspace={k:'[скрыто]' if k in ('root','branch') and not safe(v)
                                             else v for k,v in state.items()})
    if len(render({**header,**result}))+130>budget:
        raise ValueError("Увеличьте бюджет для метаданных снимка")
    if not task.strip() or len(task)>600:
        raise ValueError('Нужно короткое описание задачи до 600 символов')
    if expected_sha and expected_sha!=p['sha']:
        result['blocked']='snapshot_mismatch'
        return result
    if not safe(task) or not safe(task_id):
        raise ValueError('Уберите чувствительные данные из запроса')
    hints,parts=add_brief_intake(task,header,result,budget,state,mode)
    if result.get('blocked'):
        from cortex.business.memory import hints as draft_hints
        add=collector(result,header,budget)
        for item in draft_hints(db,p,question=task)[:2]:
            add('business',dict(item,snapshot_only=True))
        return result
    query,hits,graph,words,targets=ranked(db,p,task)
    candidates=graph.get('candidates',[])
    definitions=graph.get('definitions',[])
    journal=resume(db,p,task_id) if task_id else {}
    notes=journal.get('events',[])
    add_query(result,header,budget,mode,query,graph,journal)
    add=collector(result,header,budget)

    from cortex.business.registry import review_hints
    paths = [r['path'] for r in definitions+candidates+hits['code'][:2]]
    for warning in review_hints(db,p,task=task_id,question=task,paths=paths)[:3]:
        add('business',warning)
    for note in journal.get('witnesses',[]):
        add('witnesses',note)
    for item in definitions+candidates:
        add('symbols',{k:item[k] for k in ('path','symbol','start','stop','partial')})
    flow=journal.get('workflow')
    board=load(db,p,task_id) if notes else None
    add_workflow(db,p,task_id,flow,add)
    question=add_question(result,board,hints,add)
    for gap in gaps(graph,hits):
        add('gaps',gap)
    if task_id and not notes and not journal.get('witnesses'):
        add('gaps','task_not_found')
    for key in ('code','test'):
        if hits[key]:
            add(key,hits[key][0])
    add_connections(db,p,definitions,add,result)
    memory=recall(db,p,board) if board else {}
    memory['prior_lessons']=lessons(db,p,words,targets)
    for key,items in memory.items():
        if items:
            add(key,items[0])
    if hints or question:
        add_intake(hints or {},parts,add,question)
    if hits['docs']:
        add('docs',hits['docs'][0])
    add_background(db,p,task,task_id,definitions,hits,result,add)
    fill_remaining(memory,notes,definitions,hits,result,add)
    if mode=='worktree' and workspace(p)!=state:
        return dict(blocked='workspace_changed_during_query')
    return result
