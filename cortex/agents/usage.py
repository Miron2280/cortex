"""Счётчики Hermes: только метаданные явно выбранного дерева сессий, без переписки."""
from collections import Counter, defaultdict
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3

FIELDS=('input_tokens','cache_read_tokens','cache_write_tokens','output_tokens','api_call_count')
SCHEMA="""
CREATE TABLE IF NOT EXISTS meters(
 project TEXT,task TEXT,root TEXT PRIMARY KEY,baseline TEXT,started TEXT);
CREATE TABLE IF NOT EXISTS periods(
 project TEXT,task TEXT,started TEXT,finished TEXT,totals TEXT);
CREATE TABLE IF NOT EXISTS traffic(
 project TEXT,task TEXT,action TEXT,fingerprint TEXT,chars INTEGER,elapsed_ms INTEGER,
 created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS read_patterns(project TEXT, task TEXT, action TEXT, request_hash TEXT,
 result_hash TEXT, calls INTEGER, chars INTEGER, elapsed_ms INTEGER,
 PRIMARY KEY(project,task,action,request_hash,result_hash));
CREATE INDEX IF NOT EXISTS traffic_task ON traffic(project,task);
"""


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def sample(path,sid):
    if not sid:
        raise ValueError('Укажите ID сессии Hermes явно')
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as src:
        src.row_factory=sqlite3.Row
        src.execute('PRAGMA query_only=ON')
        src.execute('BEGIN')
        fields={r[1] for r in src.execute('PRAGMA table_info(sessions)')}
        if not set((*FIELDS,'source','id','parent_session_id','billing_provider','actual_cost_usd'))<=fields:
            raise ValueError('Неизвестная схема Hermes')
        rows=src.execute('WITH RECURSIVE tree(id) AS (SELECT id FROM sessions WHERE id=? '
            'UNION SELECT s.id FROM sessions s JOIN tree t ON s.parent_session_id=t.id) '
            'SELECT s.id,s.source,s.billing_provider,s.actual_cost_usd,'+','.join(FIELDS)+
            ' FROM sessions s JOIN tree t ON t.id=s.id',(sid,)).fetchall()
        if not rows or not any(r['id']==sid and r['source']!='subagent' for r in rows):
            raise ValueError('Нужна существующая родительская сессия')
        if any(r[k] is None for r in rows for k in FIELDS):
            raise ValueError('Нет полного набора счётчиков')
        return {'time':src.execute('SELECT datetime("now")').fetchone()[0],
                'rows':{digest(r['id']):dict(source=r['source'],provider=r['billing_provider'],
                         cost_recorded=r['actual_cost_usd'] is not None,
                         values=[r[k] for k in FIELDS]) for r in rows}}


def totals(current,baseline=None):
    before=baseline['rows'] if baseline else {}
    if before.keys()-current['rows'].keys():
        raise ValueError('Состав дерева потерян, расход нельзя подтвердить')
    groups=defaultdict(Counter)
    total=Counter()
    for key,row in current['rows'].items():
        old=before.get(key)
        if old and (old['provider'],old['source'])!=(row['provider'],row['source']):
            raise ValueError('Изменился провайдер или источник')
        delta={k:a-b for k,a,b in zip(FIELDS,row['values'],old['values'] if old else [0]*len(FIELDS))}
        if min(delta.values())<0:
            raise ValueError('Счётчики уменьшились, интервал недостоверен')
        group=groups[str(row['provider'])+'/'+str(row['source'])]
        group.update(delta)
        group['sessions']+=1
        total.update(delta)
    return dict(counters=dict(total),groups=dict(groups),observed_utc=current['time'],
                sessions=len(current['rows']),with_cost_record=sum(r['cost_recorded'] for r in current['rows'].values()))


def meter(db,p,task,operation='report',session='',source=None):
    if operation=='report':
        return usage(db,p,task)
    if not source and not os.getenv('HERMES_HOME'):
        raise ValueError('Запустите из профиля Hermes с HERMES_HOME')
    path=source or Path(os.environ['HERMES_HOME'])/'state.db'
    sid=session or os.getenv('HERMES_SESSION_ID','')
    current=sample(path,sid)
    if operation=='session':
        return totals(current)
    if not task or not db.execute('SELECT 1 FROM events WHERE project=? AND task=?',(p['name'],task)).fetchone():
        raise ValueError('Сначала зарегистрируйте задачу')
    key=digest(sid)
    if operation=='start':
        for row in db.execute('SELECT baseline FROM meters'):
            if current['rows'].keys() & json.loads(row[0])['rows'].keys():
                raise ValueError('Дерево сессий уже учитывается')
        db.execute('INSERT INTO meters VALUES(?,?,?,?,?)',
                   (p['name'],task,key,json.dumps(current),current['time']))
        return dict(started_utc=current['time'])
    row=db.execute('SELECT baseline,started FROM meters WHERE project=? AND task=? AND root=?',
                   (p['name'],task,key)).fetchone()
    if not row or operation not in ('peek','stop'):
        raise ValueError('Нет такого открытого интервала')
    result=totals(current,json.loads(row[0]))
    if operation=='stop':
        db.execute('INSERT INTO periods VALUES(?,?,?,?,?)',
                   (p['name'],task,row[1],current['time'],json.dumps(result)))
        db.execute('DELETE FROM meters WHERE root=?',(key,))
    return result


def track(db,name,label,action,request,text,elapsed):
    response=digest(text)
    signature=digest(json.dumps(request,sort_keys=True,ensure_ascii=False))
    with db:
        db.execute('INSERT INTO traffic(project,task,action,fingerprint,chars,elapsed_ms) '
                   'VALUES(?,?,?,?,?,?)',(name,label,action,response,len(text),elapsed))
        db.execute("""INSERT INTO read_patterns VALUES(?,?,?,?,?,1,?,?)
            ON CONFLICT(project,task,action,request_hash,result_hash) DO UPDATE SET
            calls=calls+1,elapsed_ms=elapsed_ms+excluded.elapsed_ms""",
            (name,label,action,signature,response,len(text),elapsed))


def suggestions(db,scope):
    rows=db.execute("""SELECT action,sum(calls-1) repeats,sum((calls-1)*chars) repeated_chars
        FROM read_patterns WHERE project=? AND task=? AND calls>1
        GROUP BY action ORDER BY repeated_chars DESC,action""",scope)
    advice={'inspect':'Сохранить диапазон строк и SHA вместо повторного чтения файла.',
            'context':'Передавать уже собранный контекст вместе с SHA и версией задачи.',
            'search':'Сохранить найденный путь и перейти к точечному inspect.',
            'impact':'Повторно использовать граф только на том же снимке.',
            'quality':'Переиспользовать отчёт только для той же дельты.'}
    return [dict(**dict(r),suggestion=advice.get(r['action'],'Сверить версию перед перечитыванием журнала.'))
            for r in rows]


def usage(db,p,task='') -> dict:
    scope=(p['name'],task)
    rows=db.execute('SELECT totals FROM periods WHERE project=? AND task=?',scope).fetchall()
    total=Counter()
    for row in rows:
        total.update(json.loads(row[0])['counters'])
    active=db.execute('SELECT count(*) FROM meters WHERE project=? AND task=?',scope).fetchone()[0]
    tools=[dict(row) for row in db.execute('SELECT action,count(*) calls,sum(chars) chars,'
           'count(*)-count(distinct fingerprint) repeated,sum(elapsed_ms) ms FROM traffic '
           'WHERE project=? AND task=? GROUP BY action',scope)]
    rounds=db.execute('SELECT r.chars,r.report FROM rounds r JOIN work w ON w.id=r.job_id '
                      'WHERE w.project=? AND w.task=?',scope).fetchall()
    readings=[json.loads(r['report'] or '{}').get('usage',{}) for r in rounds]
    def measured(k):
        counts=[x.get(k) for x in readings]
        if counts and all(type(v) is int and v>=0 for v in counts):
            return sum(counts)
        return None
    direct=dict(reserved_calls=len(rounds),request_chars=sum(x[0] for x in rounds),
                input_total=measured('input_total'),cached=measured('cached'),output=measured('output'))
    return dict(developer=direct,task=task,finished_intervals=len(rows),open_intervals=active,
                hermes_closed=dict(total) if rows else None,local_reads=tools,
                exact_repeats=suggestions(db,scope),
                units='Hermes counters; Dev System JSON characters, not tokens or charges')
