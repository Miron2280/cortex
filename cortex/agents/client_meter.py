"""Учитывать только атрибутированные счётчики. Не записывать входные события, пути и сообщения."""
from collections import Counter
from pathlib import Path
import json
import re
import sqlite3

from cortex.agents.continuity import digest,setting
from cortex.index.store import project
from cortex.workflow.tasks import require

SCHEMA="""CREATE TABLE IF NOT EXISTS client_history(project TEXT,client TEXT,mode TEXT,PRIMARY KEY(project,client));
CREATE TABLE IF NOT EXISTS client_sources(
 project TEXT,client TEXT,mode TEXT,started INTEGER,last_read INTEGER,skipped INTEGER,
 PRIMARY KEY(project,client));"""
CLIENTS=('codex','claude')


def normalize(client,usage):
    require(client in CLIENTS and type(usage) is dict,'Источник или счётчики не поддерживаются')
    keys=('input_tokens','cached_input_tokens','cache_write_input_tokens','output_tokens') if client=='codex' else (
          'input_tokens','cache_read_input_tokens','cache_creation_input_tokens','output_tokens')
    vals=[usage.get(k,0 if client=='codex' and k=='cache_write_input_tokens' else None) for k in keys]
    require(all(type(v) is int and 0<=v<=10**10 for v in vals),'Нужны полные целые счётчики')
    vals=[v for v in vals if type(v) is int]
    if client=='codex':
        require(vals[0]>=vals[1]+vals[2],'Кеш превышает вход')
        require('total_tokens' not in usage or usage['total_tokens']==vals[0]+vals[3],'Конфликт общего итога')
        vals[0]-=vals[1]+vals[2]
    return tuple(vals)


def key(s):
    require(type(s) is str and re.fullmatch(r'[A-Za-z0-9._:-]{1,160}',s),'Нужен непрозрачный идентификатор')
    return digest(s)


def insert(db,name,client,sid,rid,usage):
    thread,step=key(sid),key(rid)
    code=digest(client+thread+step)
    counts=normalize(client,usage)
    prev=db.execute('SELECT project,fresh,reused,written,generated FROM model_calls WHERE receipt=?',(code,)).fetchone()
    require(not prev or tuple(prev)==(name,*counts),'Повтор с другими показаниями или проектом')
    if not prev:
        db.execute('INSERT INTO model_calls VALUES (?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)',
                   (code,name,thread,step,client,*counts))
    return not prev


def receipt(db,p,client,session,request,usage):
    fields={'cached_input_tokens','cache_write_input_tokens','total_tokens'} if client=='codex' else {'cache_read_input_tokens','cache_creation_input_tokens'}
    require(type(usage) is dict and not set(usage)-{'input_tokens','output_tokens'}-fields and all(type(v) is int for v in usage.values()),
            'Только числовая квитанция')
    require(db.in_transaction and setting(db,p) and client in CLIENTS,'Сначала включите follow и выберите источник')
    name=p['name']
    row=db.execute('SELECT mode FROM client_sources WHERE project=? AND client=?',(name,client)).fetchone()
    require(row and row[0]=='receipt','Приём квитанций этого клиента не включён')
    return dict(client=client,recorded=insert(db,name,client,session,request,usage))


def sources(db,name):
    try:
        rows=db.execute('SELECT client,mode,last_read,skipped FROM client_sources WHERE project=? ORDER BY client',(name,))
        return [dict(r) for r in rows if r['client'] in CLIENTS and r['mode'] in ('native','receipt','off')]
    except sqlite3.OperationalError:
        return []


def configure(db,name,client,mode,expected_sha):
    require(client in CLIENTS and mode in ('native','receipt','status','off','sync'),'Неверный режим')
    p=project(db,name)
    require(p['sha']==expected_sha and (mode in ('off','status') or setting(db,p)),'Проверьте SHA и follow')
    with db:
        db.execute('BEGIN IMMEDIATE')
        match=db.execute('SELECT mode FROM client_sources WHERE project=? AND client=?',(name,client)).fetchone()
        if mode in ('native','receipt','off'):
            if mode!='off' and (not match or match[0]!=mode):
                require(not db.execute('SELECT 1 FROM model_calls WHERE project=? AND source=? LIMIT 1',
                           (name,client)).fetchone() or (match and match[0]=='off' and db.execute(
                           'SELECT 1 FROM client_history WHERE project=? AND client=? AND mode=?',
                           (name,client,mode)).fetchone()),'Смена источника после учёта приведёт к дублям')
            db.execute('INSERT INTO client_sources VALUES (?,?,?,unixepoch(),NULL,NULL) '
                       'ON CONFLICT(project,client) DO UPDATE SET mode=excluded.mode',(name,client,mode))
            if mode!='off':
                db.execute('INSERT OR REPLACE INTO client_history VALUES (?,?,?)',(name,client,mode))
    counts={}
    if mode in ('sync','native'):
        counts=collect(db,name,client)
    return dict(project=name,sources=sources(db,name),result=counts)


def logs(client):
    root=Path.home()/('.codex/sessions' if client=='codex' else '.claude/projects')
    if not root.is_dir() or root.resolve()!=root:
        return []
    return [p for p in root.glob('**/*.jsonl') if p.is_file() and p.resolve()==p and p.stat().st_nlink==1]


def belongs(root,cwd):
    if type(cwd) is not str or cwd.startswith(('\\\\','//')) or not Path(cwd).is_absolute():
        return False
    p=Path(cwd)
    return p.is_relative_to(root) and '..' not in p.parts and p.resolve()==p


def codex_events(stream,root):
    meta=json.loads(stream.readline(2**20))
    if meta.get('type')!='session_meta':
        return
    data=meta['payload']
    if not belongs(root,data.get('cwd')):
        return
    sid=data['id']
    last=0
    for raw in stream:
        if b'"turn_context"' in raw:
            obj=json.loads(raw)
            if obj.get('type')=='turn_context' and not belongs(root,obj['payload'].get('cwd')):
                return
        if b'"token_count"' not in raw:
            continue
        evt=json.loads(raw)
        q=evt.get('payload',{})
        if evt.get('type')!='event_msg' or q.get('type')!='token_count' or not q.get('info'):
            continue
        now=q['info']['total_token_usage']['total_tokens']
        if now==last:
            continue
        usage=q['info']['last_token_usage']
        require(now>last and now-last==usage['total_tokens'],'Разрыв счётчиков')
        last=now
        yield sid,str(now),usage


def claude_events(stream,root):
    for raw in stream:
        if b'"usage"' not in raw or b'"assistant"' not in raw:
            continue
        item=json.loads(raw)
        if item.get('type')!='assistant' or not belongs(root,item.get('cwd')):
            continue
        msg=item['message']
        if msg.get('role')!='assistant' or not msg.get('usage'):
            continue
        yield item['sessionId'],item.get('requestId') or msg['id'],msg['usage']


def collect(db,name,client):
    p=project(db,name)
    def enabled():
        return setting(db,project(db,name)) and any(r['client']==client and r['mode']=='native' for r in sources(db,name))
    require(client in CLIENTS and enabled(),'Чтение локальных журналов отключено')
    files=logs(client)
    counts=Counter(files=len(files),recorded=0,duplicates=0,skipped=0)
    for path in files:
        try:
            require(path.stat().st_size<=128*1024*1024,'Слишком большой журнал')
            with path.open('rb') as stream:
                parse=codex_events if client=='codex' else claude_events
                events=list(parse(stream,Path(p['root'])))
            if not events:
                continue
            with db:
                db.execute('BEGIN IMMEDIATE')
                require(enabled() and project(db,name)['root']==p['root'],'Привязка изменилась')
                n=sum(insert(db,name,client,*values) for values in events)
            counts.update(recorded=n,duplicates=len(events)-n)
        except (ValueError,TypeError,KeyError,AttributeError,OSError):
            counts.update(skipped=1)
    with db:
        db.execute("UPDATE client_sources SET last_read=unixepoch(),skipped=? WHERE project=? AND client=? AND mode='native'",
                   (counts['skipped'],name,client))
    return dict(counts)
