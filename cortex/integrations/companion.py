"""Локальный канал Hermes. Не регистрирует HTTP-методов, не принимает команд и текстов чатов."""
import json
import os
import sqlite3
import sys
from importlib import import_module
from contextlib import closing
from pathlib import Path

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    sys.path.append(str(Path(__file__).resolve().parents[2]/'extensions'/'dev-system'))

from cortex.agents.continuity import ensure, setting, record_call
from cortex.index.store import project


def known(db,cwd,sid):
    project_for=import_module("reader").project_for
    chosen=project_for(db,cwd)
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='follow_head'").fetchone():
        return None
    if not chosen and sid and Path(cwd).absolute()==Path.home():
        from cortex.agents.continuity import digest
        row=db.execute('SELECT project FROM session_links WHERE thread=? AND expires>unixepoch()',
                       (digest(sid),)).fetchone()
        if row:
            chosen=project_for(db,project(db,row[0])['root'])
    if not chosen:
        return None
    p=project(db,chosen['name'])
    return p['name'] if setting(db,p) else None


def advise(db,cwd,name):
    summary=import_module("reader").context
    from cortex.index.brief import workspace
    from cortex.workflow.flow import dashboard,route
    head=ensure(db,name)
    if not head:
        return {}
    from cortex.visualization import panel_store
    from cortex.agents import client_meter
    registered=panel_store.status(db,name) or any(row['mode']=='native' for row in client_meter.sources(db,name))
    if registered and panel_store.installed(db) and os.environ.get('APPDATA'):
        try:
            panel_store.launch(name)
        except OSError:
            pass
    db.execute('BEGIN')
    p=project(db,name)
    work=workspace(p)
    if p['sha']!=head or work.get('head')!=head:
        return {'context':'Cortex: HEAD изменился, сначала сверь версию. Не используй прежние связи.'}
    mode='overlay' if work['state']=='dirty' else 'worktree'
    page: dict=dashboard(db,p)
    live=[i for i in page['items'] if i['status'] not in ('closed','journal')]
    text=summary(db,p['root'])['context']
    safety='Рабочая копия изменена, сверьте координаты. ' if mode=='overlay' else ''
    if len(live)==1 and not page['more']:
        f=route(db,p,live[0]['task'])
        if f['questions'] or f.get('conflicts'):
            safety+='До правок уточни открытые вопросы в checkpoint. '
        elif f['pending']:
            safety+=f"К проверке: {len(f['pending'])}. "
    return dict(project=name,safety=safety,context=text+f' context mode={mode}. Не повторяй неизменённые чтения. '+safety)


def inherited_parent(payload):
    sid=payload.get('session')
    parent=payload.get('parent')
    if not sid or not parent or sid==parent:
        return ''
    # Проверяем принадлежность по метаданным текущего профиля, не по присланному тексту.
    root=Path(os.environ['LOCALAPPDATA'])/'hermes'/'state.db'
    if not root.is_file() or root.resolve()!=root:
        return ''
    with closing(sqlite3.connect(root.as_uri()+'?mode=ro',uri=True,timeout=.25)) as src:
        src.execute('PRAGMA query_only=ON')
        match=src.execute("""SELECT 1 FROM sessions WHERE id=? AND source='subagent' AND parent_session_id=?
            AND coalesce(profile_name,'default') IN ('','default')""",(sid,parent)).fetchone()
        return parent if match else ''


def handle(path,cwd,op,payload):
    if not path.is_file() or not cwd or not Path(cwd).is_absolute():
        return {}
    with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,timeout=.35)) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA trusted_schema=OFF')
        try:
            parent=inherited_parent(payload)
            if payload.get('parent') and not parent:
                return {}
            name=known(db,cwd,payload.get('session'))
            inherited=''
            if not name and parent and Path(cwd).absolute()==Path.home():
                name=known(db,cwd,parent)
                inherited=parent
        except sqlite3.Error:
            return {}
        if not name:
            return {}
        if op=='turn':
            from cortex.agents import behavior
            result={'project':name,'context':f'Cortex: {name}. Сверь SHA, не дублируй поиск.'} if parent else advise(db,cwd,name)
            return behavior.context(db,name,payload,result)
        if op=='action' and payload.get('project')==name:
            from cortex.agents import behavior
            return behavior.inspect(db,name,cwd,payload)
        if op=='resume' and Path(cwd).absolute()==Path.home():
            # При обновлении плагина в середине хода нет состояния before. Только явная привязка.
            return record_call(db,name,payload['session'],payload['turn'],payload['request'],
                               payload['usage'],window=payload.get('started') or -1)
        if op=='usage' and payload.get('project')==name:
            return record_call(db,name,payload['session'],payload['turn'],payload['request'],
                               payload['usage'],payload['source'],inherited=inherited,
                               window=(payload.get('started') or -1) if inherited else None)
    return {}


def database(local,cwd):
    # CLI может работать через уже запущенный gateway. Отдельная учебная БД только в каталоге стенда.
    base=Path(local)
    import re
    current=Path(cwd)
    lab=current.parent
    if lab.parent==base/'hermes'/'cache'/'scratch' and re.fullmatch(r'cx-behavior-[a-z0-9-]{3,48}',lab.name):
        candidate=lab/'DevSystem'/'local.db'
        if candidate.resolve()==candidate and candidate.is_file() and candidate.stat().st_nlink==1:
            return candidate
        raise ValueError('Изолированное хранилище недоступно')
    return base/'DevSystem'/'local.db'


if __name__=='__main__':
    try:
        data=json.load(sys.stdin)
        path=database(os.environ['LOCALAPPDATA'],data['cwd'])
        reply=handle(path,data['cwd'],data['op'],data['payload'])
    except Exception:
        reply={'error':'unavailable'}
    print(json.dumps(reply,allow_nan=False))
