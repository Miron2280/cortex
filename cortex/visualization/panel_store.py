"""Сборка частной проекции Desktop. Не вызывается из HTTP-запросов."""
from contextlib import closing
from datetime import datetime,timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import sys
import time

if __name__=='__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from cortex.index.store import project,git
from cortex.workflow.tasks import require
from cortex.agents.continuity import setting

SCHEMA="""CREATE TABLE IF NOT EXISTS desktop_panels(
 project TEXT PRIMARY KEY, sha TEXT, seed TEXT, signature TEXT, owner TEXT, busy INTEGER, focus TEXT);"""


def location():
    root=Path(os.environ['APPDATA'])/'Hermes'
    require(root.is_absolute() and not str(root).startswith(('\\','//')) and root.is_dir(), 'Нет локального Desktop')
    path=root/'plugin-files'/'data'/'dev-system'
    require(path.resolve()==path,'Недопустимый путь к данным панели')
    return path


def slot(name):
    return sha256(('panel:'+name).encode()).hexdigest()[:32]


def installed(db):
    path=Path(db.execute('PRAGMA database_list').fetchone()[2])
    actual=Path(os.environ['LOCALAPPDATA'])/'DevSystem'/'local.db'
    return actual.is_absolute() and path==actual and path.resolve()==actual


def status(db,name):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desktop_panels'").fetchone():
        return None
    return db.execute('SELECT * FROM desktop_panels WHERE project=?',(name,)).fetchone()


def signature(db,p):
    # Индекс версии, событий и Git-дельты: не передавать пути и тексты клиенту HTTP.
    args=(p['name'],)
    versions=[db.execute('SELECT coalesce(max(rowid),0) FROM '+t+' WHERE project=?',args).fetchone()[0]
              for t in ('events','studies')]
    from cortex.index.overlay import capture
    meta=capture(p,False)[0]
    require(meta['head']==p['sha'],'Сначала сверьте HEAD')
    return sha256(json.dumps([p['sha'],versions,meta],sort_keys=True).encode()).hexdigest()


def valid_parts(folder,key):
    pattern=re.compile(re.escape(key)+r'-[a-f0-9]{24}-(map|notes)-[0-9]+\.json')
    return [s for s in folder.glob(key+'-*.json') if pattern.fullmatch(s.name) and not s.is_symlink()]


def clear(folder,key,keep=''):
    for path in valid_parts(folder,key):
        if keep and path.name.startswith(key+'-'+keep+'-'):
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError:
            if not keep:
                raise


def contents(folder,slot_id,seed):
    if not seed or not re.fullmatch(r'[a-f0-9]{24}:[1-9][0-9]?:[1-9][0-9]?',seed):
        return None
    ident,maps,notes=seed.split(':')
    state=sha256()
    for kind,count in (('map',maps),('notes',notes)):
        for number in range(int(count)):
            path=folder/f'{slot_id}-{ident}-{kind}-{number}.json'
            if not path.is_file() or path.is_symlink() or not 0<path.stat().st_size<=4*1024*1024:
                return None
            state.update(sha256(path.read_bytes()).digest())
    return state.hexdigest()


def chunks(folder,key,seed,kind,value):
    text=json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False)
    require(len(text.encode())<=32*1024*1024,'Локальная проекция больше 32 МиБ')
    total=0
    for start in range(0,len(text),900000):
        out=folder/f'{key}-{seed}-{kind}-{total}.json'
        with out.open('x',encoding='utf-8',newline='\n') as stream:
            stream.write(text[start:start+900000])
        total+=1
    return total


def collect(db,p,focus):
    from cortex.quality.change_review import scan
    from cortex.visualization.atlas import build
    from cortex.workflow.learning import candidates
    from cortex.workflow.mentoring import history,practice,advice
    network=build(db,p)
    delta=scan(db,p,'worktree')
    shared=dict(name=p['name'],sha=p['sha'],utc=datetime.now(timezone.utc).isoformat(timespec='minutes'))
    files=delta['files']
    graph=dict(**shared,schema='cortex-map-1',focus=focus,atlas=network,
               delta=dict(files=[dict(path=x['path'],diff=x['diff']) for x in files]))
    notes=dict(**shared,proposals=candidates(db,p),schema='cortex-notes-1',events=history(db,p,limit=250),practice=practice(db,p),
               advice=advice(files),findings=sum(len(x['findings']) for x in files),changed=len(files),
               partial=sum(bool(x['partial']) for x in files),skipped=delta['version'].get('skipped',0))
    return graph,notes


def build(db,name,force=False):
    owner=secrets.token_hex(12)
    with db:
        db.execute('BEGIN IMMEDIATE')
        row=status(db,name)
        if not row or (row['busy'] or 0)>time.time():
            return False
        p=project(db,name)
        require(setting(db,p) and installed(db),'Сверка отключена или подмена базы')
        db.execute('UPDATE desktop_panels SET owner=?,busy=unixepoch()+120 WHERE project=?',(owner,name))
    slot_id=slot(name)
    try:
        folder=location()
        folder.mkdir(parents=True,exist_ok=True)
        with db:
            db.execute('BEGIN')
            mark=signature(db,p)
            checksum=None if force else contents(folder,slot_id,row['seed'])
            if checksum and mark+':'+checksum==row['signature']:
                return False
            graph,notes=collect(db,p,row['focus'])
        sizes=[]
        for k,data in (('map',graph),('notes',notes)):
            sizes.append(chunks(folder,slot_id,owner,k,data))
        with db:
            db.execute('BEGIN IMMEDIATE')
            current=status(db,name)
            require(current and current['owner']==owner and setting(db,p) and project(db,name)['sha']==p['sha']
                    and signature(db,p)==mark,'Изменения во время обновления')
            seed=owner+':'+':'.join(map(str,sizes))
            checksum=contents(folder,slot_id,seed)
            require(checksum,'Не удалось подтвердить все части')
            db.execute('UPDATE desktop_panels SET sha=?,seed=?,signature=? WHERE project=?',
                       (p['sha'],seed,mark+':'+str(checksum),name))
        with db:
            db.execute('BEGIN IMMEDIATE')
            current=status(db,name)
            if current and current['owner']==owner:
                clear(folder,slot_id,owner)
        return True
    finally:
        with db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('UPDATE desktop_panels SET owner=NULL,busy=NULL WHERE project=? AND owner=?',(name,owner))
            current=status(db,name)
            if not current or not str(current['seed']).startswith(owner+':'):
                for path in valid_parts(location(),slot_id):
                    if path.name.startswith(slot_id+'-'+owner+'-'):
                        path.unlink(missing_ok=True)


def disable(db,name):
    if status(db,name):
        require(installed(db),'Подмена базы')
        clear(location(),slot(name))
        db.execute('DELETE FROM desktop_panels WHERE project=?',(name,))


def configure(db,name,action,expected_sha,focus=''):
    from cortex.visualization.atlas import permitted
    require(installed(db),'Только локальная база Desktop')
    p=project(db,name)
    require(p['sha']==expected_sha and (not focus or permitted(focus)),'Проверьте версию и имя узла')
    if action=='disable':
        with db:
            db.execute('BEGIN IMMEDIATE')
            disable(db,name)
    if action=='enable':
        require(setting(db,p) and git(p['root'],'rev-parse','HEAD')==expected_sha,'Сверьте follow')
        with db:
            db.execute('INSERT INTO desktop_panels(project,focus) VALUES (?,?) '
                       'ON CONFLICT(project) DO UPDATE SET focus=excluded.focus,signature=NULL',(name,focus))
    changed=build(db,name,True) if action in ('enable','refresh') else False
    row=status(db,name)
    return dict(project=name,enabled=bool(row),changed=changed,sha=row['sha'] if row else None,
                generation=row['seed'] if row else None)


def launch(name):
    # Короткая сборка по событию, не постоянный наблюдатель. Фиксированный исполняемый путь.
    path=Path(__file__).resolve()
    env={k:os.environ[k] for k in ('SystemRoot','APPDATA','LOCALAPPDATA','PATH','USERPROFILE','HOME') if k in os.environ}
    env.update(GIT_OPTIONAL_LOCKS='0',GIT_NO_LAZY_FETCH='1',GIT_TERMINAL_PROMPT='0',GIT_ALLOW_PROTOCOL='')
    subprocess.Popen([sys.executable,'-IB',str(path),name],cwd=path.parent,env=env,
                     close_fds=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))


if __name__=='__main__':
    with closing(sqlite3.connect((Path(os.environ['LOCALAPPDATA'])/'DevSystem'/'local.db').as_uri()+'?mode=rw',
                                 uri=True,timeout=2)) as conn:
        conn.row_factory=sqlite3.Row
        conn.execute('PRAGMA trusted_schema=OFF')
        from cortex.agents import client_meter
        for source in client_meter.sources(conn,sys.argv[1]):
            if source['mode']=='native' and (source['last_read'] or 0)+300<=time.time():
                try:
                    client_meter.collect(conn,sys.argv[1],source['client'])
                except (ValueError,sqlite3.Error,OSError):
                    pass
        if status(conn,sys.argv[1]):
            build(conn,sys.argv[1])
