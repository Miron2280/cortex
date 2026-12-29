"""Привязка одной собранной ветки ко всем задачам с сохранением раздельных доказательств."""
from contextlib import closing
import json
from cortex.index.brief import workspace
from cortex.agents.candidates import check_commit
from cortex.agents.developer import lookup
from cortex.workflow.flow import route
from cortex.workflow.handoff import candidate
from cortex.index.store import connect,project
from cortex.workflow.studies import study
from cortex.workflow.tasks import load,require


def verify(db,p,batch):
    row=db.execute('SELECT body FROM assembled WHERE project=? AND id=? AND tip=?',(p['name'],batch,p['sha'])).fetchone()
    require(row and workspace(p)['state']=='matches','Нужен чистый индексированный SHA сборки')
    info=json.loads(row[0])
    paths={}
    for item in info['items']:
        job=lookup(db,p,item['id'])
        board=load(db,p,job['task'])
        require(job['version']==board.version and job['sha']==info['base'] and job['state']=='done'
                and not job['adopted'] and job['checksum']==item['checksum'],'Назначение или постановка изменились')
        require(study(db,p,job['task'])['revision']==job['revision'],'Изменилось исследование')
        verified=candidate(db,p,job['id'])['files']
        require(verified==item['files'] and not set(verified).intersection(paths),'Расхождение файлов')
        paths.update(verified)
    check_commit(p,info['base'],paths)
    return info


def bind(folder,name,batch,expected_sha):
    with closing(connect(folder)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        p=project(db,name)
        require(p['sha']==expected_sha,'Сверьте SHA')
        data=verify(db,p,batch)
        for item in data['items']:
            db.execute('UPDATE plans SET adopted=?,adopted_utc=CURRENT_TIMESTAMP WHERE job_id=?',(p['sha'],item['id']))
        return dict(batch=batch,sha=p['sha'],tasks={i['task']:route(db,p,i['task'])['next'] for i in data['items']})


def rollout(db,p,task,job):
    rows=db.execute('SELECT id,body FROM assembled WHERE project=? AND tip=? AND base=?',
                    (p['name'],p['sha'],job['sha']))
    for row in rows:
        info=json.loads(row['body'])
        if any(x['id']==job['id'] and x['task']==task for x in info['items']):
            return row['id']
    return None
