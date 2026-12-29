"""Один локальный аналитический процесс. Право записи результата принадлежит аренде."""
from collections import Counter
from contextlib import closing
from datetime import datetime
import json
import multiprocessing
import sqlite3
import time

from cortex.quality import debt
from cortex.workflow import runs
from cortex.quality.quality import quality
from cortex.index.store import connect, project
from cortex.workflow.tasks import load, require
from cortex.agents.usage import usage
from cortex.agents.workqueue import claim, budget_reason, status


def owns(db,row):
    return db.execute("SELECT 1 FROM work WHERE id=? AND lease=? AND state='running' AND expires>?",
                      (row['id'],row['lease'],time.time())).fetchone()


def calculate(db,p,row):
    job=row['job']
    if job=='task_report':
        return dict(board=load(db,p,row['task']).summary(),resources=usage(db,p,row['task'])),[]
    if job=='hotspots':
        return debt.report(db,p),[]
    require(job in ('quality','debt_scan'),'Вид работы запрещён')
    staged=[]
    offset=0
    result: dict=dict(pages=0,checked=0,partial=0,counts=Counter())
    while offset is not None:
        require(owns(db,row) and time.time()<row['stop'],'Работа остановлена')
        debt.require_sha(project(db,p['name']),row['sha'])
        page=quality(db,p,offset=offset,full=job=='debt_scan')
        if job=='debt_scan':
            staged.append(page)
        elif not offset:
            result['first_page']=page
        result['counts'].update(page['counts'])
        result['pages']+=1
        result['checked']+=page['checked']
        result['partial']+=len(page['partial'])
        offset=page['next_offset']
    return result,staged


def finish(db,row,result,staged):
    with db:
        db.execute('BEGIN IMMEDIATE')
        if not owns(db,row):
            return
        p=project(db,row['project'])
        state=('stale_snapshot' if p['sha']!=row['sha'] else budget_reason(db,p,row))
        if not state:
            state='failed' if 'error' in result else 'done'
        db.execute('SAVEPOINT findings')
        if staged and state=='done' and time.time()<row['stop']:
            pages=[debt.persist(db,p,x) for x in staged]
            result.update(first_page=pages[0],observations=sum(x['observations'] for x in pages))
        now=time.time()
        if now>=row['stop']:
            db.execute('ROLLBACK TO findings')
            state='expired' if now>=row['deadline'] else 'queued'
            result=dict(reason='deadline' if state=='expired' else 'dispatcher_deadline')
        elif state not in ('done','failed'):
            result=dict(reason=state)
        db.execute('RELEASE findings')
        db.execute("""UPDATE work SET state=?,detail=?,finished=?,lease=NULL,expires=NULL,
                   attempts=attempts-? WHERE id=? AND lease=? AND expires>?""",
                   (state,json.dumps(result),None if state=='queued' else now,int(state=='queued'),
                    row['id'],row['lease'],now))
        require(db.execute('SELECT changes()').fetchone()[0],'Аренда истекла')


def perform(db,row):
    try:
        if not owns(db,row) or time.time()>=row['stop']:
            finish(db,row,{},[])
            return
        p=project(db,row['project'])
        debt.require_sha(p,row['sha'])
        require(not budget_reason(db,p,row),'Изменился бюджет')
        finish(db,row,*calculate(db,p,row))
    except Exception as exc:
        finish(db,row,dict(error=type(exc).__name__),[])


def child(folder,row):
    with closing(connect(folder)) as db:
        perform(db,row)


def supervise(db,folder,row,key):
    proc=multiprocessing.get_context('spawn').Process(target=child,args=(folder,row))
    try:
        proc.start()
    except (OSError,RuntimeError) as exc:
        finish(db,row,dict(error=type(exc).__name__),[])
        return
    try:
        renew=time.monotonic()+30
        while proc.is_alive() and owns(db,row):
            left=row['stop']-time.time()
            if left<=0:
                break
            proc.join(min(left,0.2))
            if time.monotonic()>=renew:
                with db:
                    now=time.time()
                    if not runs.renew(db,key,row['id']):
                        break
                    db.execute('UPDATE work SET expires=? WHERE id=? AND lease=? AND expires>?',
                               (now+180,row['id'],row['lease'],now))
                renew=time.monotonic()+30
    finally:
        if proc.is_alive():
            proc.terminate()
        proc.join()
        proc.close()
        # При штатном завершении или отмене аренда уже снята.
        if owns(db,row):
            finish(db,row,dict(error='worker_interrupted'),[])


def consume(db,folder,name,limit,until,key,completed):
    for _ in range(limit):
        with db:
            db.execute('BEGIN IMMEDIATE')
            now=time.time()
            if until is not None and now>=until:
                return 'deadline'
            if key and not runs.renew(db,key,None):
                return 'interrupted'
            p=project(db,name)
            row=claim(db,p,now,key)
            if not row:
                info=status(db,p)
                if info['active'] or (info['dispatcher'] and info['dispatcher']!=key):
                    return 'busy'
                return 'blocked' if info['counts'].get('queued') else 'empty'
            if key:
                require(runs.renew(db,key,row['id']),'Проход потерял аренду')
        row['stop']=min(row['deadline'],until) if until is not None else row['deadline']
        if until is None:
            perform(db,row)
        elif time.time()>=row['stop']:
            finish(db,row,{},[])
        else:
            supervise(db,folder,row,key)
        state=db.execute('SELECT state FROM work WHERE id=?',(row['id'],)).fetchone()[0]
        completed.append(dict(id=row['id'],state=state))
        if until is not None and time.time()>=until:
            return 'deadline'
    return 'limit'


def report(db,p,cursor,key,limit,completed,reason) -> dict:
    info=status(db,p,cursor)
    if info['dispatcher']==key:
        info['dispatcher']=None
    budgets=[]
    for task,cap in db.execute('SELECT DISTINCT w.task,w.budget FROM work w JOIN work_history h '
            'ON w.id=h.job_id WHERE h.project=? AND h.seq>? ORDER BY w.task,w.budget',(p['name'],cursor)):
        stats=usage(db,p,task)
        used=(stats['hermes_closed'] or {}).get('input_tokens')
        budgets.append(dict(task=task,limit=cap,measured=used,open_intervals=stats['open_intervals'],
                            remaining=max(0,cap-used) if cap and used is not None and not stats['open_intervals'] else None))
    return dict(completed=completed,stop=reason,queue=info,after=cursor,budgets=budgets,
                scope='local analytics only',limit=limit,run_id=key)


def drain(folder,name,limit,until=None):
    require(type(limit) is int and 1<=limit<=100,'Лимит 1–100')
    completed=[]
    with closing(connect(folder)) as db:
        db.execute('PRAGMA busy_timeout=1000')
        p=project(db,name)
        cursor=db.execute('SELECT coalesce(max(seq),0) FROM work_history').fetchone()[0]
        key=''
        try:
            if until is not None:
                if time.time()>=until:
                    return report(db,p,cursor,None,limit,completed,'deadline')
                key=runs.acquire(db,name,until,limit)
                if not key:
                    return report(db,p,cursor,None,limit,completed,'busy')
            reason=consume(db,folder,name,limit,until,key,completed)
        except sqlite3.OperationalError as exc:
            if getattr(exc,'sqlite_errorcode',None) not in (sqlite3.SQLITE_LOCKED,sqlite3.SQLITE_BUSY):
                raise
            reason='database_busy'
        except KeyboardInterrupt:
            reason='interrupted'
        result=report(db,p,cursor,key,limit,completed,reason)
        if key:
            runs.close(db,key,result)
        return result


def dispatch(folder,name,until,limit=10):
    end=datetime.fromisoformat(until)
    require(end.tzinfo,'Нужен часовой пояс')
    require(end.timestamp()-time.time()<=86400,'Срок более суток')
    return drain(folder,name,limit,end.timestamp())
