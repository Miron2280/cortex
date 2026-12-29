"""Проверки дельты индексированного коммита, не рабочего дерева и не CI."""
import os
import subprocess
from cortex.universal.store import MAX_BYTES
from collections import Counter

from cortex.index.store import git
from cortex.quality.metrics import measure,warnings


def blobs(root,oids):
    with subprocess.Popen(['git','--no-replace-objects','-C',root,'cat-file','--batch'],
            env={**{k:v for k,v in os.environ.items() if not k.startswith('GIT_')},'GIT_ALLOW_PROTOCOL':'','GIT_NO_LAZY_FETCH':'1'},
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
        assert proc.stdin and proc.stdout
        for oid in oids:
            proc.stdin.write((oid+'\n').encode());proc.stdin.flush()
            head=proc.stdout.readline().split()
            if len(head)!=3 or head[0].decode()!=oid or head[1]!=b'blob' or int(head[2])>MAX_BYTES:
                raise ValueError('Ожидался доступный объект допустимого размера')
            raw=proc.stdout.read(int(head[2]))
            if proc.stdout.read(1)!=b'\n':
                raise ValueError('Объект неполон')
            yield raw


def quality(db,p,path='',offset=0,*,full=False) -> dict:
    if offset<0:
        raise ValueError('Неверное смещение')
    root,sha=p['root'],p['sha']
    parents=git(root,'rev-list','--parents','-1',sha).split()
    if len(parents)<2:
        raise ValueError('Нет доступного первого родителя для сравнения')
    base=parents[1]
    files={r['path']:r['oid'] for r in db.execute('SELECT f.path,f.oid FROM files f JOIN parsed g '
          'ON f.rowid=g.fid WHERE f.project=? AND f.kind=?',(p['name'],'code')) if r['path'].endswith(('.py','.ts','.tsx'))}
    if path and path not in files:
        raise ValueError('Нужен индексированный путь Python/TS/TSX вне тестов')
    old={}
    for entry in git(root,'ls-tree','-rlz',base).rstrip('\0').split('\0'):
        if entry:
            info,key=entry.split('\t',1)
            mode,_,oid,size=info.split()
            if key in files:
                old[key]=oid if mode.startswith('100') and int(size)<=MAX_BYTES else None
    return compare(db,p,base,old,files,path,offset,full=full)


def compare(db,p,base,old,files,path='',offset=0,local=False,full=False):
    root=p['root']
    if offset<0 or (path and path not in files):
        raise ValueError('Неверное смещение или путь вне дельты')
    changed=sorted(k for k in files if old.get(k)!=files[k] and (not path or k==path))
    page=changed[offset:offset+25]
    from cortex.quality.standards import policy
    rules=policy(p)
    findings=[]
    incomplete=[]
    oids=[oid for k in page for oid in (old.get(k),files[k]) if oid and isinstance(oid,str)]
    raw=iter(blobs(root,oids))
    for k in page:
        before=measure(k,next(raw) if old.get(k) else b'')
        after=measure(k,files[k] if local else next(raw))
        if (k in old and not old[k]) or before['partial'] or after['partial']:
            incomplete.append(k)
        findings.extend(dict(path=k,**w) for w in warnings(before,after,rules))
        existing=Counter(c[2] for c in before['clones'])
        for symbol,line,digest in after['clones']:
            if existing[digest]:
                existing[digest]-=1
                continue
            other=db.execute('SELECT f.path,c.line FROM clones c JOIN files f ON f.rowid=c.fid '
                "WHERE f.project=? AND f.kind='code' AND f.path<>? AND c.digest=? ORDER BY f.path LIMIT 1",
                (p['name'],k,digest)).fetchone()
            if other:
                findings.append(dict(rule='same_python_ast',path=k,line=line,symbol=symbol,other=dict(other)))
    next(raw,None)
    return dict(base=base,policy=rules,scope='worktree vs HEAD, added/modified source' if local else 'indexed source files vs first parent, not worktree',
                changed=len(changed),checked=len(page),partial=incomplete,
                next_offset=offset+25 if offset+25<len(changed) else None,
                counts=dict(Counter(w['rule'] for w in findings)),warnings=findings if full else findings[:15],
                omitted=0 if full else max(0,len(findings)-15))
