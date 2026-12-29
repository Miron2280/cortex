"""Политика одного проекта. В БД — отпечатки, причины и числа, без текстов чата."""
from pathlib import Path
import hashlib
import re
import time
from cortex.agents.continuity import digest,setting
from cortex.workflow.tasks import require
from cortex.index.store import project,git

SCHEMA="""CREATE TABLE IF NOT EXISTS cx_policy(
 project TEXT PRIMARY KEY,mode TEXT,cap INTEGER,workers INTEGER,task TEXT,epoch TEXT);
CREATE TABLE IF NOT EXISTS cx_turn(
 project TEXT,thread TEXT,turn TEXT,team TEXT,epoch TEXT,task TEXT,sha TEXT,mode TEXT,
 route TEXT,role TEXT,cap INTEGER,workers INTEGER,started INTEGER,
 PRIMARY KEY(project,thread,turn));
CREATE INDEX IF NOT EXISTS cx_team ON cx_turn(project,team,started);
CREATE TABLE IF NOT EXISTS cx_action(
 project TEXT,thread TEXT,turn TEXT,call TEXT,tool TEXT,artifact TEXT,fingerprint TEXT,
 state TEXT,reason TEXT,quantity INTEGER,bytes INTEGER,created INTEGER,
 PRIMARY KEY(project,thread,turn,call));
CREATE TABLE IF NOT EXISTS cx_graph(
 project TEXT,sha TEXT,symbol TEXT,path TEXT,line INTEGER,caller TEXT,at_line INTEGER,
 PRIMARY KEY(project,sha,symbol,path,line,caller,at_line));
CREATE INDEX IF NOT EXISTS cx_artifact ON cx_action(project,fingerprint,created);
"""
MODES=('off','observe','guide','guard')
TOOLS=('read_file','search_files','delegate_task','patch','write_file','execute_code','terminal','skill_view')


def policy(db,name):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cx_policy'").fetchone():
        data=db.execute('SELECT * FROM cx_policy WHERE project=?',(name,)).fetchone()
        if data and data['mode'] in MODES:
            return dict(data)
    return dict(project=name,mode='off',cap=0,workers=0,task='',epoch='')


def configure(db,name,mode,expected_sha,cap=30000,workers=1,task=''):
    p=project(db,name)
    if mode=='status':
        return policy(db,name)
    require(mode in MODES and type(cap) is int and 100<=cap<=10000000 and type(workers) is int
            and 0<=workers<=10,'Неверный режим, бюджет или число исполнителей')
    require(not task or (re.fullmatch(r'[\w.-]{1,80}',task) and db.execute(
        'SELECT 1 FROM events WHERE project=? AND task=?',(name,task)).fetchone()),'Нет такой задачи')
    with db:
        db.execute('BEGIN IMMEDIATE')
        require(project(db,name)['sha']==expected_sha and (mode=='off' or
                (setting(db,p) and git(p['root'],'rev-parse','HEAD')==expected_sha)),'Проверьте follow и HEAD')
        db.execute('INSERT OR REPLACE INTO cx_policy VALUES (?,?,?,?,?,?)',
                   (name,mode,cap,workers,task,digest(str(time.time_ns()))[:20]))
    return policy(db,name)


def team_for(db,p,data,cfg):
    parent=data.get('parent')
    if parent:
        parent_row=db.execute('SELECT team FROM cx_turn WHERE project=? AND thread=? AND epoch=? AND sha=? '
             'AND started>=unixepoch()-86400 ORDER BY rowid DESC LIMIT 1',
             (p['name'],digest(parent),cfg['epoch'],p['sha'])).fetchone()
        if parent_row:
            return parent_row[0]
    # Без выбора задачи бюджет ограничен одной веткой разговора и поколением политики.
    return digest(cfg['epoch']+':'+(cfg['task'] or digest(parent or data['session'])))


def usage(db,name,team):
    return dict(db.execute('''SELECT count(*) calls, count(m.fresh) measured,
      coalesce(sum(m.fresh+m.generated),0) used,coalesce(sum(m.reused),0) cached
      FROM model_calls m JOIN cx_turn t USING(project,thread,turn) WHERE t.project=? AND t.team=?''', (name,team)).fetchone())


def context(db,name,data,response):
    cfg=policy(db,name)
    if cfg['mode']=='off' or not data.get('session') or not data.get('turn') or response.get('project')!=name:
        return response
    if db.in_transaction:
        db.commit()
    p=project(db,name)
    route=data.get('route','git')
    if route not in ('git','packet','graph'):
        return response
    with db:
        db.execute('BEGIN IMMEDIATE')
        team=team_for(db,p,data,cfg)
        thread=digest(data['session'])
        turn=digest(data['turn'])
        role='child' if data.get('parent') else 'primary'
        db.execute('INSERT OR IGNORE INTO cx_turn VALUES (?,?,?,?,?,?,?,?,?,?,?,?,unixepoch())',
          (name,thread,turn,team,cfg['epoch'],cfg['task'],p['sha'],cfg['mode'],route,role,cfg['cap'],cfg['workers']))
    response.update(control=True)
    if cfg['mode']=='observe':
        return response
    from cortex.agents.routing import prompt
    numbers=usage(db,name,team)
    guide=prompt(db,p,cfg,team,thread,data,numbers)
    notes=response.get('safety','')
    response['context']=f"Cortex: project={name}, HEAD {p['sha'][:10]}. "+notes+guide[:1350]
    return response


def file_key(db,p,cwd,data):
    # Не открывать сетевые/чужие файлы, ссылки, спецфайлы, бинарники, непроиндексированные файлы.
    location=data.get('path','')
    if not location or location.startswith(('\\\\','//')) or '..' in Path(location).parts:
        return '',''
    path=Path(cwd)/location
    root=Path(p['root'])
    if not path.is_relative_to(root) or path.resolve()!=path or not path.is_file():
        return '',''
    rel=path.relative_to(root).as_posix()
    row=db.execute('SELECT kind FROM files WHERE project=? AND path=?',(p['name'],rel)).fetchone()
    if not row or row[0] not in ('code','test','docs') or path.stat().st_nlink!=1 or path.stat().st_size>1000000:
        return '',''
    artifact=digest(rel)
    return artifact,digest(artifact+hashlib.sha256(path.read_bytes()).hexdigest()+data['slice'])


def repeat(db,ctx,stamp):
    if not stamp:
        return ''
    old=db.execute('''SELECT a.thread,a.turn,t.team FROM cx_action a JOIN cx_turn t USING(project,thread,turn)
      WHERE a.project=? AND a.fingerprint=? AND a.state='ok' AND a.tool='read_file'
      AND a.created>=unixepoch()-1800 AND t.team=? AND t.sha=? ORDER BY a.rowid DESC LIMIT 1''',
      (ctx['project'],stamp,ctx['team'],ctx['sha'])).fetchone()
    if not old:
        return ''
    if old['thread']!=ctx['thread']:
        return 'shared'
    return 'repeat' if old['turn']==ctx['turn'] else 'previous'


def decision(db,ctx,data,stamp):
    tool=data['tool']
    name=ctx['project']
    budget=usage(db,name,ctx['team'])
    over=budget['used']>=ctx['cap']
    if tool=='delegate_task':
        used=db.execute('''SELECT coalesce(sum(quantity),0) FROM cx_action JOIN cx_turn USING(project,thread,turn)
          WHERE project=? AND team=? AND tool='delegate_task' AND state IN ('ok','pending')''',
          (name,ctx['team'])).fetchone()[0]
        if over:
            return 'budget','Бюджет исчерпан. Заверши локально, не запускай новых исполнителей.'
        from cortex.agents.telemetry import estimate
        forecast=estimate(db,name,ctx['route'])
        if forecast.get('child',0)*data['quantity']>ctx['cap']-budget['used']:
            return 'forecast','По истории на запрошенных исполнителей не хватит бюджета. Продолжи локально.'
        if used+data['quantity']>ctx['workers']:
            return 'workers',f"Лимит исполнителей: {ctx['workers']}. Сделай самостоятельно или сократи пакет."
    if tool=='read_file':
        same=repeat(db,ctx,stamp)
        if same=='repeat':
            once=db.execute("SELECT 1 FROM cx_action WHERE project=? AND thread=? AND turn=? AND fingerprint=? AND state='blocked'",
              (name,ctx['thread'],ctx['turn'],stamp)).fetchone()
            if not once:
                return same,'Этот диапазон уже прочитан в текущем ходе и не менялся. Используй результат выше. При потере контекста повтор разрешён.'
            return 'override',''
        if same:
            return same,''
    if over:
        return 'budget',''
    return '',''


def inspect(db,name,cwd,data):
    if data.get('tool') not in TOOLS or not data.get('call'):
        return {}
    ids=(name,digest(data['session']),digest(data['turn']))
    key=(*ids,digest(data['call']))
    finish=data.get('finish')
    p=project(db,name)
    artifact,stamp=('','')
    if data['tool']=='read_file':
        try:
            artifact,stamp=file_key(db,p,cwd,data)
        except (ValueError,OSError):
            pass
    with db:
        db.execute('BEGIN IMMEDIATE')
        ctx=db.execute('SELECT t.* FROM cx_turn t JOIN cx_policy s USING(project,epoch) '
                       'WHERE project=? AND thread=? AND turn=? AND t.sha=?',(*ids,p['sha'])).fetchone()
        if not ctx:
            return {}
        if finish:
            return completed(db,ctx,key,data,stamp)
        reason,msg=decision(db,ctx,data,stamp)
        block=bool(msg) and ctx['mode']=='guard'
        inserted=db.execute('INSERT OR IGNORE INTO cx_action VALUES (?,?,?,?,?,?,?,?,?,?,?,unixepoch())',
            (*key,data['tool'],artifact,stamp,'blocked' if block else 'pending',reason,data['quantity'],0))
        if inserted.rowcount and block:
            return {'action':'block','message':'Cortex: '+msg}
        return {}


def completed(db,ctx,key,data,stamp):
    row=db.execute("SELECT * FROM cx_action WHERE project=? AND thread=? AND turn=? AND call=? AND state='pending'",key).fetchone()
    if not row or row['tool']!=data['tool']:
        return {}
    ok=data.get('ok',False)
    db.execute('UPDATE cx_action SET state=?,bytes=?,fingerprint=? WHERE project=? AND thread=? AND turn=? AND call=?',
      ('ok' if ok else 'failed',data['size'],stamp if row['fingerprint']==stamp else '',*key))
    if ctx['mode']=='observe' or not ok:
        return {}
    if row['reason']=='budget':
        return {'hint':'Бюджет входа и выхода исчерпан. Не делегируй. Заверши проверки и зафиксируй остаток.'}
    if row['reason'] in ('shared','previous','repeat'):
        return {'hint':'Неизменённый диапазон уже читался в этой задаче. Не повторяй чтение без причины.'}
    return {}
