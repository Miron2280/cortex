"""Очередь и аренда задач. Модель запускается отдельной CLI-командой, не обычным worker."""
import json
from datetime import datetime
import time
import uuid
from cortex.workflow import runs

from cortex.workflow.tasks import load,require
from cortex.agents.usage import usage
from cortex.quality.debt import require_sha

SCHEMA=runs.SCHEMA+"""
CREATE TABLE IF NOT EXISTS work(
 id TEXT PRIMARY KEY,project TEXT,task TEXT,sha TEXT,job TEXT,priority INTEGER,deadline REAL,
 after_id TEXT,budget INTEGER,attempts INTEGER DEFAULT 0,lease TEXT,expires REAL,
 state TEXT,detail TEXT,created REAL,finished REAL);
CREATE INDEX IF NOT EXISTS work_active ON work(project,state);
CREATE TABLE IF NOT EXISTS work_history(
 seq INTEGER PRIMARY KEY,project TEXT,job_id TEXT,state TEXT,attempt INTEGER,at_utc TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS work_events ON work_history(project,seq);
CREATE TRIGGER IF NOT EXISTS work_changed AFTER UPDATE OF state ON work
 WHEN new.state<>old.state BEGIN
 INSERT INTO work_history(project,job_id,state,attempt) VALUES(new.project,new.id,new.state,new.attempts);
 END;
"""
ALLOWED=('debt_scan','hotspots','quality','task_report')


def enqueue(db,p,task,expected_sha,job,deadline,priority=5,after_id='',budget=0,*,managed=False):
    require_sha(p,expected_sha)
    require(load(db,p,task).mode,'Нужна зарегистрированная задача')
    when=datetime.fromisoformat(deadline)
    require(when.tzinfo and when.timestamp()>time.time(),'Нужен будущий срок с часовым поясом')
    require((job in ALLOWED or (managed and job=='develop')) and type(priority) is int and 0<=priority<=9 and
            type(budget) is int and budget>=0,'Недопустимый вид работы, приоритет или бюджет')
    require(isinstance(after_id,str),'Нужен ID зависимости')
    if after_id:
        require(db.execute('SELECT 1 FROM work WHERE project=? AND id=? AND sha=?',(p['name'],after_id,p['sha'])).fetchone(),
                'Зависимость не найдена в этом проекте')
    prior=db.execute("SELECT id,budget,after_id,priority,deadline FROM work WHERE project=? AND task=? AND sha=? AND job=? "
                     "AND state IN ('queued','running')",(p['name'],task,p['sha'],job)).fetchone()
    if prior:
        return dict(id=prior[0],duplicate=True,conflicts=[k for k,v in
                    dict(budget=budget,after_id=after_id,priority=priority,deadline=when.timestamp()).items()
                    if prior[k]!=v])
    key=uuid.uuid4().hex
    db.execute("INSERT INTO work(id,project,task,sha,job,priority,deadline,after_id,budget,state,created) "
               "VALUES(?,?,?,?,?,?,?,?,?,'queued',?)",
               (key,p['name'],task,p['sha'],job,priority,when.timestamp(),after_id,budget,time.time()))
    return dict(id=key,duplicate=False)


def jobs(db,p,id='',offset=0):
    require(offset>=0,'Неверное смещение')
    rows=db.execute("SELECT id,task,job,sha,priority,datetime(deadline,'unixepoch') deadline_utc,"
                    "state,attempts,after_id,budget,expires,finished,detail FROM work WHERE project=? AND (?='' OR id=?) "
                    "ORDER BY created DESC LIMIT 11 OFFSET ?",(p['name'],id,id,offset)).fetchall()
    items=[]
    for r in rows[:10]:
        entry=dict(r)
        detail=entry.pop('detail')
        if id and detail:
            entry['result']=json.loads(detail)
        items.append(entry)
    return dict(items=items,more=len(rows)>10)


def cancel(db,p,id):
    n=db.execute("UPDATE work SET state='cancelled',lease=NULL,expires=NULL,finished=? WHERE project=? AND id=? "
                 "AND state IN ('queued','running')",(time.time(),p['name'],id)).rowcount
    require(n,'Можно отменить ожидающее или выполняемое задание')
    return dict(id=id,state='cancelled')


def budget_reason(db,p,row):
    if row['budget']:
        stats=usage(db,p,row['task'])
        if stats['open_intervals'] or not stats['hermes_closed']:
            return 'missing_meter'
        used=stats['hermes_closed'].get('input_tokens')
        if type(used) is not int or used<0:
            return 'missing_meter'
        if used>=row['budget']:
            return 'budget_exhausted'
    return ''


def occupied(db,name,development):
    running=db.execute("SELECT w.job,f.scope FROM work w LEFT JOIN plans f ON w.id=f.job_id "
                       "WHERE w.project=? AND w.state='running'",(name,)).fetchall()
    if not running:
        return False
    if not development or len(running)>=2 or any(not r['scope'] for r in running):
        return True
    def paths(raw):
        scope=json.loads(raw)
        return {s.casefold() for s in scope['paths']+scope['tests']} if scope.get('isolated') else set()
    proposed=db.execute('SELECT scope FROM plans WHERE job_id=?',(development,)).fetchone()
    a=paths(proposed['scope']) if proposed else set()
    b=paths(running[0]['scope'])
    return not a or not b or bool(a & b)


def claim(db,p,now,run_id='',*,development=''):
    name=p['name']
    if db.execute("SELECT 1 FROM dispatch_runs WHERE project=? AND state='running' AND expires>? AND id<>?",
                  (name,now,run_id)).fetchone():
        return None
    db.execute("UPDATE work SET state=CASE WHEN attempts>=2 THEN 'failed' ELSE 'queued' END,lease=NULL,expires=NULL,finished=CASE WHEN attempts>=2 THEN ? END "
               "WHERE project=? AND state='running' AND expires<=?",(now,name,now))
    db.execute("UPDATE work SET state='expired',finished=? WHERE project=? AND state='queued' AND deadline<=?",
               (now,name,now))
    if occupied(db,name,development):
        return None
    rows=db.execute("SELECT w.*,d.state parent_state FROM work w LEFT JOIN work d ON w.after_id=d.id "
                    "WHERE w.project=? AND w.state='queued' ORDER BY w.priority DESC,w.deadline,w.created",(name,)).fetchall()
    for r in rows:
        if (development and r['id']!=development) or (not development and r['job']=='develop'):
            continue
        if r['parent_state'] in ('queued','running'):
            continue
        reason=''
        if r['after_id'] and r['parent_state']!='done':
            reason='dependency_failed'
        elif r['sha']!=p['sha']:
            reason='stale_snapshot'
        else:
            reason=budget_reason(db,p,r)
        if reason:
            db.execute('UPDATE work SET state=?,finished=? WHERE id=?',(reason,now,r['id']))
            continue
        lease=uuid.uuid4().hex
        db.execute("UPDATE work SET state='running',attempts=attempts+1,lease=?,expires=? WHERE id=?",
                   (lease,now+180,r['id']))
        return {**dict(r),'lease':lease,'attempts':r['attempts']+1}
    # Родитель мог получить отказ в ходе этого обхода; закроем и всю цепочку потомков.
    db.execute("""WITH RECURSIVE blocked(id) AS (
        SELECT id FROM work WHERE project=? AND state NOT IN ('done','queued','running')
        UNION SELECT w.id FROM work w JOIN blocked b ON w.after_id=b.id
        WHERE w.project=? AND w.state='queued')
        UPDATE work SET state='dependency_failed',finished=? WHERE state='queued'
        AND project=? AND id IN (SELECT id FROM blocked)""",(name,name,now,name))
    return None


def status(db,p,after=0) -> dict:
    require(type(after) is int and after>=0,'Нужен номер события')
    name=p['name']
    counts=dict(db.execute('SELECT state,count(*) FROM work WHERE project=? GROUP BY state',(name,)))
    events=[dict(x) for x in db.execute('SELECT seq,job_id,state,attempt,at_utc FROM work_history '
            'WHERE project=? AND seq>? ORDER BY seq LIMIT 51',(name,after))]
    active=[dict(x) for x in db.execute("SELECT id,task,job,expires,expires<=? recoverable FROM work "
            "WHERE project=? AND state='running'",(time.time(),name))]
    current=db.execute("SELECT id FROM dispatch_runs WHERE project=? AND state='running' AND expires>?",
                       (name,time.time())).fetchone()
    return dict(counts=counts,active=active,events=events[:50],more=len(events)>50,
                dispatcher=current[0] if current else None)


def worker(folder,name,limit=10):
    from cortex.agents.dispatcher import drain
    return drain(folder,name,limit)
