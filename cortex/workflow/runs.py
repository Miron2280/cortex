"""Блокировка прохода между заданиями и журнал итогов диспетчера."""
import json
import time
import uuid

from cortex.workflow.tasks import require

SCHEMA="""CREATE TABLE IF NOT EXISTS dispatch_runs(
 id TEXT PRIMARY KEY,project TEXT,started REAL,deadline REAL,cap INTEGER,expires REAL,
 state TEXT,job_id TEXT,finished REAL,report TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS dispatch_active ON dispatch_runs(project) WHERE state='running';
"""


def acquire(db,name,until,limit):
    with db:
        db.execute('BEGIN IMMEDIATE')
        now=time.time()
        db.execute("UPDATE dispatch_runs SET state='interrupted',finished=? WHERE project=? "
                   "AND state='running' AND expires<=?",(now,name,now))
        if db.execute("SELECT 1 FROM work WHERE project=? AND state='running' AND expires>?",
                      (name,now)).fetchone():
            return None
        key=uuid.uuid4().hex
        ok=db.execute("INSERT OR IGNORE INTO dispatch_runs(id,project,started,deadline,cap,expires,state) "
                      "VALUES(?,?,?,?,?,?,'running')",(key,name,now,until,limit,now+180)).rowcount
        return key if ok else None


def renew(db,key,job_id):
    now=time.time()
    return db.execute("UPDATE dispatch_runs SET expires=?,job_id=? WHERE id=? AND state='running' "
                      "AND expires>?",(now+180,job_id,key,now)).rowcount


def stop(db,p,id):
    now=time.time()
    row=db.execute("SELECT job_id FROM dispatch_runs WHERE project=? AND id=? AND state='running' "
                   "AND expires>?",(p['name'],id,now)).fetchone()
    require(row,'Нет активного прохода с таким ID')
    db.execute("UPDATE dispatch_runs SET state='cancelled',finished=? WHERE id=?",(now,id))
    db.execute("UPDATE work SET state='cancelled',lease=NULL,expires=NULL,finished=? "
               "WHERE project=? AND id=? AND state='running'",(now,p['name'],row[0]))
    return dict(id=id,state='cancelled')


def close(db,key,result):
    with db:
        db.execute('BEGIN IMMEDIATE')
        state=db.execute('SELECT state FROM dispatch_runs WHERE id=?',(key,)).fetchone()[0]
        if state!='running':
            result['stop']=state
        db.execute('UPDATE dispatch_runs SET state=?,finished=coalesce(finished,?),report=? WHERE id=?',
                   (result['stop'],time.time(),json.dumps(result),key))


def history(db,p,id='',offset=0):
    require(type(offset) is int and offset>=0,'Неверное смещение')
    rows=db.execute("SELECT *,state='running' AND expires<=? AS abandoned FROM dispatch_runs "
                    "WHERE project=? AND (?='' OR id=?) ORDER BY started DESC LIMIT 11 OFFSET ?",
                    (time.time(),p['name'],id,id,offset)).fetchall()
    items=[]
    for row in rows[:10]:
        item=dict(row)
        report=item.pop('report')
        if id and report:
            item['report']=json.loads(report)
        items.append(item)
    return dict(items=items,more=len(rows)>10)
