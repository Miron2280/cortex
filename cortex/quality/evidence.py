"""Сверка явного списка и происхождение свидетельств. Сетевых проверок нет."""
from collections import defaultdict
import hashlib
import json
import re

from cortex.index.store import clean, git, project

SCHEMA="""
CREATE TABLE IF NOT EXISTS imported_ci(project TEXT,pipeline INTEGER,sha TEXT,status TEXT,
 fingerprint TEXT,imported_utc TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(project,pipeline));
CREATE TABLE IF NOT EXISTS proofs(project TEXT,task TEXT,version INTEGER,body TEXT,
 PRIMARY KEY(project,task,version));
"""


def check(ok,message):
    if not ok:
        raise ValueError(message)


def source_id(key):
    return isinstance(key,str) and re.fullmatch(r'[RCFQBP][1-9][0-9]{0,5}',key)


def normalized(text):
    return ' '.join(text.split()).casefold()


def reconcile(items,source):
    expected={}
    repeated=[]
    groups=defaultdict(list)
    registered=defaultdict(list)
    for key,text in source:
        check(source_id(key) and isinstance(text,str) and 1<=len(text.strip())<=800 and clean(text)==text,
              'Нужны ID пункта и исходный текст без секретов')
        if key in expected:
            repeated.append(key)
        expected[key]=normalized(text)
        groups[normalized(text)].append(key)
    for key,item in items.items():
        registered[normalized(item['text'])].append(key)
    missing=[key for key in expected if key not in items]
    changed=[key for key in expected if key in items and normalized(items[key]['text'])!=expected[key]]
    duplicates=[v for v in groups.values() if len(v)>1]
    same=[v for k,v in registered.items() if k in groups and len(v)>1]
    return dict(ok=not (missing or repeated or duplicates or same or changed),missing=missing,
                repeated_ids=repeated,source_duplicates=duplicates,registered_duplicates=same,
                changed=changed,extra=[k for k in items if k not in expected])


def coverage(db,p,task,source=None):
    from cortex.workflow.tasks import load
    board=load(db,p,task)
    if source is None:
        return dict(source=board.source,coverage=board.coverage())
    check(isinstance(source,list) and 1<=len(source)<=500,'Нужен список из 1–500 пунктов')
    if all(isinstance(x,str) for x in source):
        rows=defaultdict(list)
        ids=defaultdict(list)
        for n,value in enumerate(source,1):
            check(1<=len(value.strip())<=800 and clean(value)==value,'Некорректный исходный пункт')
            rows[normalized(value)].append(n)
        for k,item in board.items.items():
            ids[normalized(item['text'])].append(k)
        missing=[n for text,positions in rows.items() if text not in ids for n in positions]
        duplicates=[v for v in rows.values() if len(v)>1]
        same=[v for k,v in ids.items() if k in rows and len(v)>1]
        return dict(preview=True,coverage=dict(ok=not (missing or duplicates or same),
                    missing=sorted(missing),source_duplicates=duplicates,registered_duplicates=same,
                    matches=[ids.get(normalized(x),[]) for x in source],
                    extra=[k for text,keys in ids.items() if text not in rows for k in keys]))
    check(all(isinstance(x,dict) and set(x)=={'id','text'} for x in source),'Нужен список id, text')
    return dict(preview=True,coverage=reconcile(board.items,[(x['id'],x['text']) for x in source]))


def unique(pairs):
    check(len(dict(pairs))==len(pairs),'Повтор ключа JSON')
    return dict(pairs)


def import_ci(db,name,raw):
    check(0<len(raw)<=4096,'Допустимо до 4096 байт JSON')
    data=json.loads(raw.decode('utf-8-sig'),object_pairs_hook=unique)
    check(isinstance(data,dict) and set(data)=={'project','sha','pipeline','status'},
          'Нужны project, sha, pipeline, status')
    with db:
        db.execute('BEGIN IMMEDIATE')
        p=project(db,name)
        key=data['pipeline']
        check(data['project']==name and data['sha']==p['sha'] and data['status']=='success'
              and type(key) is int and 0<key<2**63,'Не совпали проект, SHA, статус или ID pipeline')
        digest=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
        db.execute('INSERT OR IGNORE INTO imported_ci(project,pipeline,sha,status,fingerprint) '
                   'VALUES(?,?,?,?,?)',(name,key,p['sha'],data['status'],digest))
        result=pipeline(db,p,key)
        check(result['fingerprint']==digest,'Конфликт ID pipeline')
        return result


def pipeline(db,p,pipeline):
    check(type(pipeline) is int and 0<pipeline<2**63,'Нужен ID pipeline')
    row=db.execute('SELECT pipeline,sha AS basis_sha,status,fingerprint,imported_utc FROM imported_ci '
                   'WHERE project=? AND pipeline=?',(p['name'],pipeline)).fetchone()
    check(row,'Нет такого локального свидетельства')
    return dict(**dict(row),origin='local_ci_export',live_verified=False,stale=row['basis_sha']!=p['sha'])


def proof(db,p,change):
    kind=change.get('check_kind','reported')
    ref=change['ref'].strip()
    if 'check_kind' in change or 'check_sha' in change:
        check(change.get('check_sha')==p['sha'],'Нужен точный SHA проверки')
    result=dict(origin='reported',ref=ref,project=p['name'],sha=p['sha'],live_verified=False)
    if kind=='gitlab':
        from cortex.integrations.gitlab_ci import observation
        check(change['op']=='ci' and re.fullmatch('gitlab:[1-9][0-9]{0,17}',ref),'Нужна ссылка gitlab:ID')
        remote=observation(db,p,int(ref.split(':')[1]))
        check(not remote['stale'] and remote['status']=='success','Нет успешного CI этого SHA')
        result.update(remote)
    elif kind=='deploy_job':
        from cortex.integrations.gitlab_ci import deployment,observation
        from cortex.workflow.tasks import load
        check(change['op']=='deploy' and re.fullmatch('deploy:[1-9][0-9]{0,17}',ref),'Нужна ссылка deploy:ID')
        job=deployment(db,p,int(ref.split(':')[1]))
        event=load(db,p,change['_task']).gates.get('ci')
        if not event:
            raise ValueError('Сначала проверьте CI')
        proof_row=db.execute('SELECT body FROM proofs WHERE project=? AND task=? AND version=?',
                             (p['name'],change['_task'],event['version'])).fetchone()
        original=json.loads(proof_row[0]) if proof_row else {}
        current=observation(db,p,job['pipeline'])
        check(not job['stale'] and job['status']=='success' and current['status']=='success' and not current['stale']
              and original.get('origin')=='gitlab_mcp' and original['pipeline']==job['pipeline'],
              'Нет успешной выкладки для подтверждённого pipeline')
        result.update(job)
    elif kind=='local_tests':
        from cortex.workflow.flow import latest
        job=latest(db,p,change.get('_task',''))
        check(change['op']=='pass' and job and ref=='tests:'+job['id'] and job['adopted']==p['sha'],'Нет привязки тестов')
        row=db.execute('SELECT success,details FROM flow_checks WHERE job_id=? AND sha=? ORDER BY rowid DESC LIMIT 1',
                       (job['id'],p['sha'])).fetchone()
        check(row and row[0],'Нет пройденных проверок')
        result.update(json.loads(row[1]))
    elif kind=='ci_export':
        check(change['op'] in ('ci','pass') and re.fullmatch('ci:[1-9][0-9]{0,18}',ref),'Нужна ссылка ci:ID')
        artifact=pipeline(db,p,int(ref[3:]))
        check(not artifact['stale'] and artifact['status']=='success','Устаревший CI')
        result.update(artifact)
    elif kind=='git_blob':
        check(change['op'] in ('pass','fail') and ref.count('@')==1,'Нужна ссылка путь@OID')
        path,oid=ref.split('@')
        check(db.execute('SELECT 1 FROM files WHERE project=? AND path=? AND oid=?',
                         (p['name'],path,oid)).fetchone(),'Нет такого объекта в индексе')
        record=git(p['root'],'ls-tree','-z',p['sha'],'--',path).rstrip(chr(0))
        check(record in [mode+' blob '+oid+chr(9)+path for mode in ('100644','100755')],
              'Объект не совпал с деревом Git')
        result.update(origin='git_tree_checked',path=path,oid=oid)
    else:
        check(kind=='reported','Неизвестный вид свидетельства')
    return result


def attach(db,p,board,event):
    row=db.execute('SELECT body FROM proofs WHERE project=? AND task=? AND version=?',
                   (p['name'],board.task,event['version'])).fetchone()
    event['evidence']=json.loads(row[0]) if row else dict(origin='reported',sha=event['sha'],
                         ref=event['note'].partition(chr(10)+'ref: ')[2],live_verified=False)
