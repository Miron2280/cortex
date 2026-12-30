"""Единый маршрут задачи для CLI и MCP. Состояние вычисляется из журнала и очереди."""
from collections import Counter
import json
import time

from cortex.index.brief import workspace
from cortex.workflow.intake import assess,draft
from cortex.workflow.research import basis,owner
from cortex.index.store import clean
from cortex.workflow.tasks import ITEMS,load,require,task_update

SCHEMA="""
CREATE TABLE IF NOT EXISTS managed_tasks(project TEXT,task TEXT,PRIMARY KEY(project,task));
CREATE TABLE IF NOT EXISTS plans(
 job_id TEXT PRIMARY KEY REFERENCES work(id), version INTEGER, scope TEXT, revision INTEGER,
 attempts_cap INTEGER, chars_cap INTEGER, started REAL, adopted TEXT, adopted_utc TEXT);
CREATE TABLE IF NOT EXISTS rounds(
 job_id TEXT, seq INTEGER, role TEXT, state TEXT, chars INTEGER, at_utc TEXT DEFAULT CURRENT_TIMESTAMP,
 report TEXT, PRIMARY KEY(job_id,seq));
CREATE TABLE IF NOT EXISTS changesets(
 job_id TEXT PRIMARY KEY, checksum TEXT, diff TEXT, hashes TEXT, review TEXT);
CREATE TABLE IF NOT EXISTS flow_checks(
 job_id TEXT,sha TEXT,checked_utc TEXT DEFAULT CURRENT_TIMESTAMP,success INTEGER,details TEXT);
CREATE INDEX IF NOT EXISTS flow_lookup ON work(project,task,job,created);
"""


def preview(db,p,text):
    from cortex.workflow import workspaces
    result: dict = classify_request(text)
    if p is None and workspaces.enabled(db):
        match = workspaces.lookup(db,text)
        if match['items']:
            result['workspace'] = match
            if result['route']=='product':
                result['route']='resolve_workspace'
    return result


def classify_request(text):
    require(isinstance(text,str) and 0<len(text.strip())<=600 and clean(text)==text,'Нужна краткая постановка без секретов')
    hints=assess(text) or {}
    if hints.get('read_only') or not hints or text.strip().endswith('?'):
        return dict(route='read' if hints else 'clarify',items=[],hints=hints)
    if hints['suggested']=='product':
        from cortex.workflow.products import QUESTIONS
        return dict(route='product',items=[],hints=hints,questions=dict(list(QUESTIONS.items())[:4]))
    if hints['suggested']=='release':
        return dict(route='release_check',items=[],hints=hints)
    parts=draft(text) or [dict(candidate='requirement',text=text.strip())]
    if not any(x['candidate']=='requirement' for x in parts):
        parts[0]['candidate']='requirement'
    return dict(route='confirm',items=[dict(kind=x['candidate'],text=x['text']) for x in parts],hints=hints)


def start(db,p,task,expected_sha,goal,mode,items,questions=None):
    require(mode in ('fix','feature') and preview(db,p,goal)['route']=='confirm','Вопрос или исследование не создаёт разработку')
    require(isinstance(items,list) and 1<=len(items)<=17,'Нужен подтверждённый список из 1–17 пунктов')
    questions=[] if questions is None else questions
    require(isinstance(questions,list) and len(questions)<=5,'До пяти открытых вопросов')
    prompts=(assess(goal+'\n'+'\n'.join(str(i.get('text','')) for i in items if isinstance(i,dict))) or {}).get('check_before_asking',[])
    from cortex.workflow.checkpoints import conflicts
    forks=conflicts(i.get('text','') for i in items if isinstance(i,dict))
    questions=list(dict.fromkeys([*questions,*[x['question'] for x in forks],*prompts]))
    require(len(questions)+len(items)*2<=39,'Слишком много пунктов, выделите отдельную задачу')
    ops=[dict(op='create',id=mode,note=goal)]
    ids=Counter()
    for item in items:
        require(isinstance(item,dict) and set(item)=={'kind','text'} and item['kind'] in
                ('feedback','requirement','constraint','step'),'Проверьте тип и текст пункта')
        kind=item['kind']
        ids[kind]+=1
        key=ITEMS[kind]+str(ids[kind])
        ops.extend(dict(op=op,id=key,note=item['text']) for op in ('source',kind))
    from cortex.quality.evidence import normalized
    explicit=draft(goal)
    if explicit:
        supplied={normalized(i['text']) for i in items}
        require(all(normalized(x['text']) in supplied for x in explicit),'Сверьте каждый пункт исходного списка')
    ops.extend(dict(op='question',id='Q'+str(i),note=q) for i,q in enumerate(questions,1))
    result=task_update(db,p,task,0,expected_sha,ops)
    db.execute('INSERT INTO managed_tasks VALUES(?,?)',(p['name'],task))
    require(ids['requirement'] and result['coverage']['ok'],'Нужны требование и уникальные исходные пункты')
    return route(db,p,task)


def latest(db,p,task):
    return db.execute('''SELECT w.*,f.version,f.scope,f.revision,f.adopted,f.chars_cap,f.attempts_cap,
        c.checksum FROM work w JOIN plans f ON w.id=f.job_id LEFT JOIN changesets c ON c.job_id=w.id
        WHERE w.project=? AND w.task=? ORDER BY w.rowid DESC LIMIT 1''',(p['name'],task)).fetchone()


def study_gate(db,p,b) -> dict:
    text='\n'.join([b.goal]+[x['text'] for x in b.items.values()])
    hints=assess(text) or {}
    level=hints.get('depth','R1')
    record=owner(db,p,b.task)
    required=level in ('R2','R3','R4')
    gaps=[]
    if required:
        gaps.extend(record['reasons'])
        gaps.extend(x for x in record.get('gaps',[]) if x!='no_visual_examples' or
                    any('визуальн' in h for h in hints.get('research',[])))
        if record['recommendation']:
            refs={x['source'] for x in record['recommendation']['options']}
            seen={r[0] for r in db.execute('SELECT ref FROM consulted WHERE project=? AND task=? AND sha=? AND version=?',
                 (p['name'],b.task,p['sha'],basis(db,p,b.task)))}
            if not refs.intersection(seen) and not record['registry']['checks']:
                gaps.append('collect_or_test_source')
        if level in ('R3','R4'):
            gaps.extend('untested:'+x for x in record.get('untested',[]))
    return dict(depth=level,required=required,gaps=gaps,revision=record['revision'],
                choice=(record['recommendation'] or {}).get('choice'),clarify=hints.get('check_before_asking',[]))


def next_action(info,study,j,stale,checks):
    if info['status'] in ('not_found','journal'):
        return 'confirm_scope'
    if info['status']=='closed':
        return 'closed'
    if info['status']=='blocked':
        return 'clarify'
    if 'coverage' in info['missing'] or 'requirement' in info['missing']:
        return 'reconcile'
    if info['mode']=='research':
        return 'close' if info['status']=='ready_to_close' else 'research'
    if j and j['state'] in ('queued','running'):
        if stale:
            return 'cancel_stale'
        if j['deadline']<=time.time():
            return 'deadline_expired'
        if j['state']=='running' and j['expires']<=time.time():
            return 'recover'
        return 'run_authorized' if j['state']=='queued' else 'monitor'
    if j and not stale and j['state']=='done' and j['checksum']:
        if not j['adopted']:
            return 'inspect_patch'
        if not checks:
            return 'test_candidate'
        if not checks['success']:
            return 'rework'
    else:
        if study['gaps']:
            return 'research'
        if j:
            return 'replan' if stale else 'rework'
    if info['pending']:
        return 'verify_items' if j else 'assign'
    if info['missing']:
        return info['missing'][0]
    return 'owner' if info['mode']=='feature' else 'close'


def release_step(db,p,b,action,job,stale):
    if job and not stale and b.gates and action in ('ci','deploy','live','owner','close','closed'):
        from cortex.release.release_gate import current as release_issue
        problem=release_issue(db,p,b)
        if problem:
            action=problem
    return action


def route(db,p,task) -> dict:
    b=load(db,p,task)
    info=b.summary()
    study=study_gate(db,p,b)
    job=latest(db,p,task)
    checks=None
    current=None
    stale=False
    if job:
        failed=db.execute("SELECT 1 FROM events WHERE project=? AND task=? AND kind LIKE 'task/fail/%' AND version>?",(p['name'],task,job['version'])).fetchone()
        stale=(bool(failed) or basis(db,p,task)>job['version'] or (job['adopted'] or job['sha'])!=p['sha']
               or (not job['adopted'] and (job['version']!=b.version or study['revision']!=job['revision']
                   or bool(study['gaps']))))
        current={k:job[k] for k in ('id','state','attempts','deadline','expires','adopted','checksum')}
        current.update(stale=stale,executor='hermes:openai-codex',scope=json.loads(job['scope']))
        current['last']=dict(db.execute('SELECT seq,role,state,at_utc FROM rounds WHERE job_id=? ORDER BY seq DESC LIMIT 1',
                                       (job['id'],)).fetchone() or {})
        row=db.execute('SELECT success,checked_utc FROM flow_checks WHERE job_id=? AND sha=? ORDER BY rowid DESC LIMIT 1',
                       (job['id'],p['sha'])).fetchone()
        checks=dict(row) if row else None
    action=next_action(info,study,job,stale,checks)
    action=release_step(db,p,b,action,job,stale)
    if action=='replan' and job and job['state']=='done' and not job['adopted'] and job['version']==b.version \
            and job['revision']==study['revision'] and job['sha']!=p['sha']:
        from cortex.agents.candidates import check_commit
        from cortex.workflow.rollup import rollout,verify
        from subprocess import SubprocessError
        row=db.execute('SELECT hashes FROM changesets WHERE job_id=?',(job['id'],)).fetchone()
        try:
            group=rollout(db,p,task,job)
            if group:
                verify(db,p,group)
                action='bind_batch'
                if current is not None:
                    current['batch']=group
            elif row:
                check_commit(p,job['sha'],json.loads(row[0]))
                action='bind_candidate'
        except (ValueError,SubprocessError):
            pass
    if action=='run_authorized' and job and job['after_id']:
        parent=db.execute('SELECT state FROM work WHERE id=?',(job['after_id'],)).fetchone()
        if not parent or parent[0]!='done':
            action='waiting_dependency' if parent and parent[0] in ('queued','running') else 'dependency_failed'
    from cortex.workflow.checkpoints import tensions
    conflicts=tensions(b)
    questions=[dict(id=k,text=b.items[k]['text']) for k in info['pending'] if k[0] in 'BQ']
    if conflicts:
        action='clarify'
    return dict(**info,next=action,assignment=current,checks=checks,research=study,
                questions=questions,conflicts=conflicts)


def dashboard(db,p,offset=0):
    require(type(offset) is int and offset>=0,'Неверное смещение')
    rows=db.execute("SELECT task FROM events WHERE project=? AND kind LIKE 'task/%' GROUP BY task "
                    "ORDER BY max(rowid) DESC LIMIT 11 OFFSET ?",(p['name'],offset)).fetchall()
    items=[]
    for row in rows[:10]:
        f=route(db,p,row['task'])
        job=f['assignment'] or {}
        items.append(dict(task=f['task'],next=f['next'],status=f['status'],unverified=len(f['pending']),
                          id=job.get('id'),execution=job.get('state'),activity=job.get('last')))
    return dict(items=items,more=len(rows)>10)


def assign(db,p,task,version,expected_sha,paths,tests,deadline,rounds=2,chars=64000,priority=5,after_id='',budget=0,windows=None,token_cap=0,isolated=False):
    from cortex.agents.candidates import sources
    from cortex.agents.workqueue import enqueue
    plan=route(db,p,task)
    require(plan['next'] in ('assign','rework','replan'),'Сначала: '+plan['next'])
    require(plan['version']==version and p['sha']==expected_sha,'Версия задачи или проекта изменилась')
    require(plan['coverage'] and plan['coverage']['ok'],'Сначала сверьте исходные требования')
    require(workspace(p)['state']=='matches','Нужен чистый снимок HEAD')
    from cortex.quality.test_runs import suite
    suite(tests)
    require(type(rounds) is int and 1<=rounds<=3 and type(chars) is int and 1000<=chars<=250000,
            'Лимиты: 1–3 итерации и 1000–250000 символов запросов')
    require(type(token_cap) is int and 0<=token_cap<=10000000,'Проверьте границу токенов исполнителя')
    require(type(isolated) is bool,'Нужен явный выбор режима')
    raw=sources(db,p,paths,tests,windows)
    if isolated:
        from cortex.quality.experiments import cases
        require(not windows or not set(windows).intersection(tests),'Нужны полные защищённые тесты')
        cases(raw,paths,tests)
    work=enqueue(db,p,task,expected_sha,'develop',deadline,priority,after_id,budget,managed=True)
    require(not work['duplicate'],'У задачи уже есть исполнитель')
    db.execute('INSERT INTO plans(job_id,version,scope,revision,attempts_cap,chars_cap) VALUES(?,?,?,?,?,?)',
               (work['id'],version,json.dumps(dict(paths=paths,tests=tests,windows=windows,token_cap=token_cap,isolated=isolated)),plan['research']['revision'],rounds,chars))
    return route(db,p,task)


def guard(db,p,task,op):
    if not latest(db,p,task):
        require(not db.execute('SELECT 1 FROM managed_tasks WHERE project=? AND task=?',(p['name'],task)).fetchone(),
                'Сначала назначьте исполнителя и проверьте результат')
        return
    state=route(db,p,task)
    require(state['next'] in ('verify_items','ci','deploy','live','owner','close'),
            'Подтверждение запрещено: '+state['next'])
    expected={'accept':'owner','close':'close','deploy':'deploy','live':'live'}
    if op in expected:
        require(state['next']==expected[op],'Сначала: '+state['next'])
