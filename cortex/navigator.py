"""Поиск по снимку, ограниченные фрагменты и журнал передачи задачи."""
import re
from cortex.index.store import git, project, clean


def search(db, p, query):
    terms = re.findall(r'[^\W_]+', query.casefold())
    if not terms or len(terms)>10 or len(query)>150:
        raise ValueError('Укажите 1-10 слов или имя символа')
    expr = ' AND '.join('"'+t+'"*' for t in terms)
    result = {}
    for kind in ('code','test','docs'):
        rows = db.execute('SELECT f.path, docs.body FROM docs JOIN files f ON f.rowid=docs.rowid '
            'WHERE docs MATCH ? AND f.project=? AND f.kind=? '
            'ORDER BY (instr(lower(body),lower(?))>0) DESC,rank LIMIT 4',
            (expr,p['name'],kind,query))
        hits = []
        for path, body in rows:
            lines = body.split('\n')
            def rank(i):
                value = lines[i].casefold()
                return (query.casefold() in value, value.startswith('@router.'),
                        query.casefold()+'(' in value, sum(t in value for t in terms),
                        bool(re.match(r'^\s*(export |async )*(class|def|function|const) ',value)))
            i = max(range(len(lines)),key=rank)
            if any(t in lines[i].casefold() for t in terms):
                hits.append(dict(path=path,line=i+1,text=lines[i].strip()[:170]))
            else:
                hits.append(dict(path=path))
        if kind=='test' and not hits:
            for candidate in result['code']:
                stem = candidate['path'].rsplit('.',1)[0].split('/')[-1]
                if len(stem)<6:
                    continue
                for row in db.execute("SELECT path FROM files WHERE project=? AND kind='test' "
                                      "AND instr(lower(path),lower(?))>0 LIMIT 2",(p['name'],stem)):
                    match = dict(path=row[0],related_by_filename=stem)
                    if not any(x['path']==row[0] for x in hits):
                        hits.append(match)
            hits=hits[:4]
        result[kind] = hits
    return result


def inspect_file(db,p,path,start=1,count=10):
    if not 1<=count<=30 or start<1:
        raise ValueError('Разрешено 1-30 строк')
    row = db.execute('SELECT body FROM files f JOIN docs ON docs.rowid=f.rowid '
        'WHERE f.project=? AND f.path=?',(p['name'],path)).fetchone()
    if not row:
        raise ValueError('Нет такого файла в индексе')
    lines = row[0].split('\n')
    if start>len(lines):
        raise ValueError('За пределами файла')
    history = git(p['root'],'log','--no-merges','-4','--format=%h %cs %s',p['sha'],'--',path)
    return dict(path=path,total=len(lines),lines=[f'{i+1}: {lines[i][:220]}'
        for i in range(start-1,min(len(lines),start-1+count))],
        history=[clean(x)[:170] for x in history.splitlines()])


def resume(db,p,task='',before=0) -> dict:
    if not task:
        rows = db.execute('SELECT task,max(version) AS version,created FROM events '
            'WHERE project=? GROUP BY task ORDER BY created DESC LIMIT 20',(p['name'],))
        return {'tasks':[dict(x) for x in rows]}
    items = [dict(x) for x in db.execute('SELECT version,kind,note,sha,created FROM events '
        'WHERE project=? AND task=? AND (?=0 OR version<?) ORDER BY version DESC LIMIT 7',
        (p['name'],task,before,before))]
    board=load(db,p,task)
    from cortex.universal.witness import hints
    return dict(**hints(db,p,task),task=task,workflow=board.summary() if board.mode else None,events=items[:6],next_before=items[5]['version'] if len(items)>6 else None,
                snapshot_changed=bool(items and items[0]['sha']!=p['sha']))


def record(db,p,task,version,kind,note):
    if not re.fullmatch(r'[\w.-]{1,80}',task) or kind not in ('goal','decision','rejected','check','next','blocker'):
        raise ValueError('Некорректная задача или тип записи')
    if not 1<=len(note.strip())<=800 or clean(note)!=note:
        raise ValueError('Нужна короткая запись без чувствительных данных')
    if load(db,p,task).mode:
        raise ValueError('Управляемая задача: используйте task_update')
    if db.execute('SELECT count(*) FROM events WHERE project=? AND task=?',
                  (p['name'],task)).fetchone()[0]!=version:
        raise ValueError('Версия изменилась: сначала прочитайте resume')
    db.execute('INSERT INTO events(project,task,version,sha,kind,note) VALUES(?,?,?,?,?,?)',
               (p['name'],task,version+1,p['sha'],kind,note.strip()))
    return dict(task=task,version=version+1)


from cortex.index.graph import impact
from cortex.index.brief import context
from cortex.workflow.tasks import accept, load, task_status, task_update

from cortex.quality.quality import quality

from cortex.agents.usage import usage,meter,track
from cortex.index.overlay import live

from cortex.quality import debt
from cortex.workflow import studies
from cortex.agents import workqueue
from cortex.index import semantic
from cortex.quality import evidence
from cortex.workflow import research, runs
from cortex.workflow import flow
from cortex.agents import developer
from cortex.workflow import handoff
from cortex.integrations import gitlab_ci
from cortex.release import discovery, assembly, delivery
from cortex.integrations import source_lookup
from cortex.quality import runtime_probe

from cortex.index import locations
from cortex.agents import client_meter
from cortex.workflow import learning
from cortex.index import pyrefs, footprints
from cortex.quality import efficiency, engineering
from cortex.agents import continuity
from cortex.workflow import checkpoints, mentoring
from cortex.quality import change_review
from cortex.agents import reuse

from cortex.universal import links,witness

from cortex.business import catalog, feeds, memory as metric_memory, registry as business

READ={'business_cards':metric_memory.report,'business_debt_history':metric_memory.history,
      'business_probe':metric_memory.probe,'business_external':feeds.browse,'business':business.report,'business_candidates':catalog.candidates,
      'business_history':catalog.timeline,'business_diff':business.what_if,
      'business_suggestions':business.leads,'depth':links.depth,'facts':links.facts,'bridge':links.bridge,'recheck':witness.recheck,'scopes':witness.hints,
      'suggestions':learning.candidates,'connections':learning.connections,'locate':locations.locate,'packet':reuse.bundle,'practice':mentoring.practice,'memory':mentoring.history,'review':change_review.review,
      'checkpoint':checkpoints.checkpoint,'economy':continuity.economy,'map':engineering.neighborhood,'handover':engineering.continuity,
      'retrospective':engineering.retrospective,'pyrefs':pyrefs.references,'contracts':footprints.contracts,'efficiency':efficiency.compare,
      'probe':runtime_probe.last,'delivery':delivery.prepare,'sources':source_lookup.results,'bundle':assembly.bundle,'artifact':assembly.artifact,'deployment':gitlab_ci.deployment,'discover':discovery.discover,'gitlab':gitlab_ci.observation,'flow':flow.route,'inbox':flow.dashboard,'preview':flow.preview,'trace':developer.trace,
      'candidate':handoff.candidate,'runs':runs.history,'comparisons':research.comparisons,'owner':research.owner,'debt_history':debt.history,'coverage':evidence.coverage,'pipeline':evidence.pipeline,'debt':debt.report,'study':studies.study,'links':studies.links,
      'references':semantic.references,'jobs':workqueue.jobs,'queue':workqueue.status}
WRITE={'business_propose':business.propose,'pin_scope':witness.pin,'receipt':client_meter.receipt,'start':flow.start,'assign':flow.assign,'stop_run':runs.stop,'scan':debt.scan,'triage':debt.triage,'save_study':studies.save,'link':studies.link,
       'enqueue':workqueue.enqueue,'cancel':workqueue.cancel}


def dispatch(db,p,operation,params):
    import inspect
    if operation not in READ and operation not in WRITE:
        raise ValueError('Недопустимая операция')
    fn=READ.get(operation) or WRITE[operation]
    if not isinstance(params,dict):
        raise ValueError('Нужен JSON-объект')
    require_public=all(k not in ('managed','db','p') for k in params)
    if not require_public:
        raise ValueError('Закрытые параметры операции')
    inspect.signature(fn).bind(db,p,**params)
    return fn(db,p,**params)


ACTIONS = {'workbench':dispatch,'usage':usage,'quality':quality,'task_status':task_status,'task_update':task_update,'accept':accept,'context':context,'impact':impact,'search':search,'inspect':inspect_file,'resume':resume,'record':record}


def read_head(db,name,action,kwargs):
    # Явные снимки и записи никогда не переназначаются на другой коммит.
    auto = action in ('context','search','inspect','impact','quality') and kwargs.get('mode')!='snapshot'
    if action=='workbench' and kwargs.get('operation') in ('map','contracts','pyrefs','review','checkpoint','packet','locate','recheck','depth','facts','bridge','scopes',
            'business','business_candidates','business_suggestions','business_diff',
            'business_cards','business_debt_history','business_probe','business_external'):
        auto=True
    return continuity.ensure(db,name) if auto else None


def call(db,action,name,**kwargs) -> dict:
    import time
    from cortex.index.brief import render
    from cortex.workflow import products
    if action=='workbench' and kwargs.get('operation') in products.OPERATIONS:
        return products.call(db,kwargs['operation'],kwargs.get('params',{}))
    if action=='workbench' and kwargs.get('operation')=='preview':
        return flow.preview(db,None,**kwargs.get('params',{}))
    started=time.perf_counter()
    label=kwargs.get('task_id','') if action=='context' else kwargs.pop('task_id',kwargs.get('task',''))
    if action=='workbench' and isinstance(kwargs.get('params'),dict):
        label=kwargs['params'].get('task','')
    if label and not re.fullmatch(r'[\w.-]{1,80}',label):
        raise ValueError('Некорректный ID задачи')
    include_new=kwargs.pop('include_new',False)
    local=kwargs.pop('local',False) or kwargs.get('mode')=='overlay'
    if include_new and not local:
        raise ValueError('Новые файлы доступны только в режиме overlay')
    head=read_head(db,name,action,kwargs)
    if local:
        result=live(db,project(db,name),action,kwargs,include_new)
    else:
        with db:
            writing=action in ('record','task_update','accept','meter') or (action=='workbench' and kwargs.get('operation') in WRITE)
            db.execute('BEGIN IMMEDIATE' if writing else 'BEGIN')
            p=project(db,name)
            fn=meter if action=='meter' else ACTIONS[action]
            result=dict(project=name,sha=p['sha'],**fn(db,p,**kwargs))
    if action in ('context','search','inspect','quality','impact','resume','task_status') or (
            action=='workbench' and kwargs.get('operation') in READ):
        continuity.check(db,name,head)
        text=render(result)
        elapsed=round((time.perf_counter()-started)*1000)
        track(db,name,label,action,[kwargs,local,include_new],text,elapsed)
        if action=='workbench' and kwargs.get('operation')=='packet' and result.get('unchanged'):
            reuse.count(db,name,label,result['avoided_chars'])
    notify_panel(db,name,action,kwargs.get('operation'))
    return result


def notify_panel(db,name,action='index',operation=None):
    if action not in ('record','task_update','index') and not (action=='workbench' and operation in ('start','save_study')):
        return
    from cortex.visualization import panel_store
    try:
        if panel_store.status(db,name) and panel_store.installed(db):
            panel_store.launch(name)
    except (OSError,ValueError,KeyError):
        # Локальная проекция не должна менять результат подтверждённой записи.
        pass
