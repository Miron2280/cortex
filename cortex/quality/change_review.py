"""Построчная дельта только между разрешёнными версиями локального проекта."""
from collections import Counter
import difflib
import re

from cortex.visualization.atlas import permitted
from cortex.quality.metrics import measure,warnings
from cortex.index.overlay import capture
from cortex.quality.quality import blobs
from cortex.quality.standards import policy
from cortex.index.store import clean,git,category
from cortex.universal.registry import allowed,packs
from cortex.universal.store import MAX_BYTES,decode,redact
from cortex.workflow.tasks import require


def history(p,path='',count=20):
    cmd=['log','--no-show-signature','--no-notes','--format=%H%x09%cs%x09%s','-'+str(count),p['sha'],'--']
    if path:
        cmd.append(path)
    rows=[]
    for row in git(p['root'],*cmd).splitlines():
        parts=row.split('\t',2)
        if len(parts)==3 and re.fullmatch('[a-f0-9]{40,64}',parts[0]):
            rows.append(dict(sha=parts[0],date=parts[1],subject=clean(parts[2])[:180]))
    return rows


def version_files(p,sha,extra=()):
    files={}
    if not sha:
        return files
    for entry in git(p['root'],'ls-tree','-rlz',sha).split('\0'):
        if not entry:
            continue
        header,k=entry.split('\t',1)
        mode,_,oid,size=header.split()
        if (mode.startswith('100') and allowed(k,extra) and int(size)<=MAX_BYTES
                and len(k)<=300 and permitted(k)):
            files[k]=oid
    return files


def patch_rows(a,b):
    # Вычислять различия до фильтрации, чтобы не потерять две разные скрытые строки.
    a,b=(raw.replace(b'\r\n',b'\n') for raw in (a,b))
    # Match the raw diff, but identify private blocks across the entire file first.
    left,right=(raw.decode('utf-8','replace').splitlines(keepends=True) for raw in (a,b))
    hidden={line for lines in (left,right) for line,checked in zip(lines,redact(''.join(lines)),strict=True)
            if checked=='[скрыто]'}
    raw=list(difflib.unified_diff(left,right,fromfile='до',tofile='после',n=3))
    rows=[]
    for x in raw[2:]:
        prefix=x[0]
        if x.startswith('@@'):
            rows.append(x.strip())
        else:
            visible='[скрыто]' if x[1:] in hidden else clean(x[1:].rstrip('\r\n'))
            rows.append(prefix+visible[:500]+('…' if len(visible)>500 else ''))
    return rows


def changes(db,p,mode) -> tuple[dict,dict,dict]:
    require(mode in ('worktree','commit'),'Допустимы worktree и commit')
    sha=p['sha']
    current=dict(db.execute('SELECT path,oid FROM files WHERE project=?',(p['name'],)))
    if mode=='worktree':
        meta,local=capture(p,False,packs(db,p['name']))
        require(meta['head']==sha,'Сначала обновите снимок')
        return dict(mode=mode,base=sha,**meta),current,local
    parents=git(p['root'],'rev-list','--parents','-1',sha).split()
    base=parents[1] if len(parents)>1 else ''
    old=version_files(p,base,packs(db,p['name']))
    delta={k:current.get(k) for k in set(old)|set(current) if old.get(k)!=current.get(k)}
    return dict(mode=mode,base=base,head=sha),old,delta


def style(before,after):
    old=Counter(k for _,_,k in before['scripts'])
    scripts=Counter(lang for _,lang,_ in before['scripts'])
    common=scripts.most_common(1)
    for line,lang,digest in after['scripts']:
        if old[digest]:
            old[digest]-=1
        elif common and common[0][1]>=3 and common[0][1]*5>=4*sum(scripts.values()) and lang!=common[0][0]:
            yield dict(rule='local_comment_drift',line=line,expected=common[0][0],observed=lang)
    existing={f['name'] for f in before['functions']}
    for f in after['functions']:
        name=f['name']
        if name not in existing and re.search('[А-Яа-яЁё]',name):
            yield dict(rule='identifier_language',line=f['line'],symbol=name)


def review_quality(db,p,path,a,b,limits):
    if not path.endswith(('.py','.ts','.tsx')):
        return [],False
    before=measure(path,a)
    after=measure(path,b)
    found=list(warnings(before,after,limits))
    found.extend(style(before,after))
    previous=Counter(x[2] for x in before['clones'])
    for symbol,line,key in after['clones']:
        if previous[key]:
            previous[key]-=1
            continue
        row=db.execute('SELECT f.path,c.line FROM clones c JOIN files f ON f.rowid=c.fid '
                       'WHERE f.project=? AND f.path<>? AND c.digest=? ORDER BY f.path LIMIT 1',
                       (p['name'],path,key)).fetchone()
        if row and permitted(row[0]):
            found.append(dict(rule='same_python_ast',line=line,symbol=symbol,other=dict(row)))
    return found,before['partial'] or after['partial']


def affected(db,p,path):
    from cortex.index.context_rank import target_keys
    from cortex.universal.links import family
    from cortex.universal.registry import language
    keys=target_keys(path)
    rows=db.execute('SELECT f.path,f.kind,min(r.line) line,r.symbol FROM refs r JOIN files f ON r.fid=f.rowid '
                    'JOIN cx_analysis a ON a.fid=f.rowid WHERE f.project=? AND f.path<>? '
                    'AND a.language IN (?,?) AND r.target IN ('+','.join('?'*len(keys))+') '
                    "GROUP BY f.path,f.kind ORDER BY (f.kind='test') DESC,f.path,line LIMIT 41",
                    (p['name'],path,*family(language(path)),*keys)).fetchall()
    return [dict(r) for r in rows[:40] if permitted(r[0]) and permitted(r[3])],len(rows)>40


def scan(db,p,mode='commit',path='',history_size=0) -> dict:
    meta,old,delta=changes(db,p,mode)
    selected=sorted(k for k in delta if permitted(k) and (not path or k==path))
    require(not path or path in selected,'Нет такого изменения в разрешённой области')
    require(len(selected)<=1000,'Разделите проверку по файлам')
    limits=policy(p)
    rows=[]
    oids=[x for k in selected for x in (old.get(k),delta[k]) if isinstance(x,str)]
    stream=blobs(p['root'],oids)
    total=0
    try:
        for k in selected:
            a=next(stream) if k in old else b''
            b=next(stream) if isinstance(delta[k],str) else (delta[k] or b'')
            total+=len(a)+len(b)
            require(total<=48000000,'Проверьте дельту по отдельным файлам')
            raw_before,raw_after=a,b
            before,enc_before=decode(a)
            after,enc_after=decode(b)
            if 'binary' in (enc_before,enc_after) or '\0' in before or '\0' in after:
                meta['binary_skipped']=meta.get('binary_skipped',0)+1
                continue
            a,b=before.encode('utf-8'),after.encode('utf-8')
            diff=patch_rows(a,b)
            flags,partial=review_quality(db,p,k,a,b,limits)
            impacted,limited=affected(db,p,k)
            row=dict(path=k,kind=category(k),diff=diff,findings=flags,partial=partial,
                     eol_only=not diff and a!=b and enc_before==enc_after,
                     encoding_only=not diff and a==b and raw_before!=raw_after,
                     impacted=impacted,limited=limited,added=sum(x.startswith('+') for x in diff),
                     removed=sum(x.startswith('-') for x in diff),lines=len(b.splitlines()),
                     before=len(a.splitlines()),history=history(p,k,history_size) if history_size else [])
            rows.append(row)
        next(stream,None)
    finally:
        stream.close()
    if mode=='worktree':
        now=capture(p,False,packs(db,p['name']))[0]
        require(all(meta[k]==v for k,v in now.items()),'Рабочие файлы изменились во время чтения')
    return dict(version=meta,policy=limits,files=rows)


def review(db,p,path='',mode='commit',offset=0,expected_sha='',fingerprint='') -> dict:
    require(type(offset) is int and offset>=0 and isinstance(path,str),'Проверьте путь и смещение')
    require(not expected_sha or expected_sha==p['sha'],'Несовпадение SHA')
    if not path:
        meta,_,delta=changes(db,p,mode)
        options=sorted(x for x in delta if permitted(x))
        require(not fingerprint or fingerprint==meta.get('fingerprint'),'Рабочие файлы изменились')
        return dict(version=meta,total=len(options),paths=options[offset:offset+25],
                    next_offset=offset+25 if offset+25<len(options) else None)
    scan_result=scan(db,p,mode,path,5)
    meta=scan_result['version']
    require(not fingerprint or fingerprint==meta.get('fingerprint'),'Рабочие файлы изменились')
    require(scan_result['files'],'Нет доступного текстового изменения')
    item=scan_result['files'][0]
    from cortex.business.registry import review_hints
    business=review_hints(db,p,path=path)
    if business:
        item['business_snapshot']=business[:4]
        item['more_business']=len(business)>4
    diff=item['diff']
    item.update(diff=diff[offset:offset+50],total=len(diff),next_offset=offset+50 if offset+50<len(diff) else None,
                omitted=max(0,len(item['findings'])-20),findings=item['findings'][:20])
    return dict(version=meta,change=item,basis='Влияние по снимку, не подтверждение покрытия тестами')
