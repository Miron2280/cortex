"""Одноразовый индекс рабочей копии. Никаких записей в Git или постоянный граф."""
import hashlib
from pathlib import Path
import sqlite3
from contextlib import closing

from cortex.index import graph
from cortex.index.brief import workspace
from cortex.index.store import category,git,index,project
from cortex.universal.registry import allowed,packs,suffix
from cortex.universal.store import MAX_BYTES


def capture(p,include_new,extra=()):
    info: dict=workspace(p)
    if info['state'] not in ('matches','dirty','different_head'):
        raise ValueError('Рабочее дерево недоступно')
    root=Path(p['root'])
    if git(root,'ls-files','-u','-z'):
        raise ValueError('Сначала разрешите конфликты Git')
    tracked=set(git(root,'diff','--no-ext-diff','--no-textconv','--no-renames',
                    '--name-only','-z',info['head'],'--').split('\0'))-{''}
    new=set(git(root,'ls-files','--others','--exclude-standard','-z').split('\0'))-{''}
    changes={}
    skipped=0
    size=0
    for path in sorted(tracked | (new if include_new else set())):
        if not allowed(path,extra):
            skipped+=1
            continue
        candidate=root/path
        if (candidate.is_symlink() or candidate.resolve()!=candidate or
                not candidate.resolve().is_relative_to(root) or '\ufffd' in path):
            raise ValueError('Путь вне разрешённого дерева или ссылка')
        if not candidate.exists():
            changes[path]=None
            continue
        if not candidate.is_file() or candidate.stat().st_nlink>1:
            raise ValueError('Нужен обычный файл без ссылок')
        with candidate.open('rb') as f:
            raw=f.read(MAX_BYTES+1)
        size+=len(raw)
        if size>24_000_000 or len(raw)>MAX_BYTES:
            raise ValueError('Изменения выходят за пределы текстового индекса')
        changes[path]=raw
    identity=hashlib.sha256(info['head'].encode())
    for key,raw in changes.items():
        identity.update(key.encode()+b'\0'+(hashlib.sha256(raw).digest() if raw is not None else b'deleted'))
    meta=dict(head=info['head'],branch=info['branch'],fingerprint=identity.hexdigest(),
              files=len(changes),untracked_excluded=0 if include_new else len(new),skipped=skipped)
    return meta,changes


def apply(db,p,changes):
    from cortex.business import catalog
    for path,raw in changes.items():
        catalog.replace(db,p['name'],p['sha'],path,raw,oid='local',history=False)
        prev=db.execute('SELECT rowid FROM files WHERE project=? AND path=?',(p['name'],path)).fetchone()
        if prev:
            graph.discard(db,prev[0])
            db.execute('DELETE FROM docs WHERE rowid=?',(prev[0],))
            db.execute('DELETE FROM files WHERE rowid=?',(prev[0],))
        if raw is None:
            continue
        rid=db.execute('INSERT INTO files VALUES(?,?,?,?)',
            (p['name'],path,'local',category(path))).lastrowid
        body=graph.update(db,rid,path,raw,packs(db,p['name']).get(suffix(path)))
        db.execute('INSERT INTO docs(rowid,path,body) VALUES(?,?,?)',(rid,path,body))


def live(source,p,action,params,include_new=False):
    from cortex.navigator import ACTIONS
    from cortex.quality.quality import compare
    from cortex.index.brief import render
    if action not in ('context','search','inspect','impact','quality'):
        raise ValueError('Только чтение')
    extra=packs(source,p['name'])
    meta,changes=capture(p,include_new,extra)
    if params.get('expected_sha') and params['expected_sha']!=meta['head']:
        return dict(project=p['name'],sha=meta['head'],blocked='workspace_head_mismatch')
    with closing(sqlite3.connect(':memory:')) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA temp_store=MEMORY')
        source.backup(db)
        if p['sha']!=meta['head']:
            index(db,p['name'],p['root'],meta['head'])
        fresh=project(db,p['name'])
        old={r['path']:r['oid'] for r in db.execute('SELECT path,oid FROM files WHERE project=?',(p['name'],))}
        apply(db,fresh,changes)
        from cortex.business.memory import refresh
        refresh(db,p['name'],fresh['sha'])
        header=dict(project=p['name'],sha=fresh['sha'],overlay=meta)
        if action=='quality':
            files={k:v for k,v in changes.items() if v is not None and category(k)=='code'
                   and k.endswith(('.py','.ts','.tsx'))}
            answer=compare(db,fresh,meta['head'],old,files,local=True,**params)
        else:
            if action=='context':
                fresh=dict(fresh,overlay=meta)
            answer=ACTIONS[action](db,fresh,**params)
        result={**header,**answer}
        if action=='context' and len(render(result))>params.get('budget',4000):
            raise ValueError('Увеличьте бюджет для описания рабочей копии')
    if capture(p,include_new,extra)[0]!=meta:
        raise ValueError('Во время чтения рабочее дерево изменилось')
    return result
