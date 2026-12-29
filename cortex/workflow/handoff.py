"""Проверка точного кандидата и передача на тестирование. Релиз и приёмку не выполняет."""
from contextlib import closing
import json
import time
from cortex.quality.test_runs import suite,run

from cortex.index.brief import workspace
from cortex.agents.candidates import check_commit,digest
from cortex.agents.developer import lookup
from cortex.workflow.flow import route
from cortex.index.store import connect,project
from cortex.workflow.tasks import load,require
from cortex.workflow.research import basis


def candidate(db,p,id,offset=0):
    row=db.execute('SELECT c.*,w.sha FROM changesets c JOIN work w ON w.id=c.job_id WHERE w.project=? AND w.id=?',
                   (p['name'],id)).fetchone()
    require(row and digest(row['diff'])==row['checksum'],'Нет проверенной правки')
    require(type(offset) is int and 0<=offset<len(row['diff']),'Неверное смещение')
    return dict(base=row['sha'],checksum=row['checksum'],files=json.loads(row['hashes']),
                diff=row['diff'][offset:offset+4000],next_offset=offset+4000 if len(row['diff'])>offset+4000 else None,
                reviewer=json.loads(row['review']),scope='proposal only')


def binding(db,p,id,checksum):
    job=lookup(db,p,id)
    board=load(db,p,job['task'])
    require(job['state']=='done' and checksum and job['checksum']==checksum and not job['adopted'],
            'Не совпал отпечаток или результат уже привязан')
    from cortex.workflow.studies import study
    require(study(db,p,job['task'])['revision']==job['revision'],'Изменилось исследование')
    require(board.version==job['version'] and basis(db,p,job['task'])<=job['version'],
            'Задача изменилась после ревью')
    require(workspace(p)['state']=='matches','Нужен чистый индексированный HEAD')
    patch=candidate(db,p,id)
    check_commit(p,job['sha'],patch['files'])
    return job


def adopt(db,p,id,checksum,expected_sha):
    require(expected_sha==p['sha'],'Сверьте SHA')
    job=binding(db,p,id,checksum)
    db.execute('UPDATE plans SET adopted=?,adopted_utc=CURRENT_TIMESTAMP WHERE job_id=?',(p['sha'],id))
    return route(db,p,job['task'])


def preflight(db,p,id,sha):
    job=lookup(db,p,id)
    require(job['adopted']==sha==p['sha'] and workspace(p)['state']=='matches','Нужен чистый принятый коммит')
    state=route(db,p,job['task'])
    require(not state['assignment']['stale'] and state['next'] in ('test_candidate','rework','verify_items','ci'),
            'Устаревший результат или уже начался выпуск')
    tests=json.loads(job['scope'])['tests']
    suite(tests)
    return job,tests


def trusted_test(folder,name,id,trust_commit):
    # Запуск доверенного кода только из CLI по подтверждённому SHA. Это не песочница.
    with closing(connect(folder)) as db:
        p=project(db,name)
        job,tests=preflight(db,p,id,trust_commit)
        started=time.monotonic()
        result=run(p['root'],tests)
        ok=result['success']
        result.update(paths=tests,elapsed_ms=round((time.monotonic()-started)*1000),
                      origin='trusted_local_tests',sha=trust_commit)
        with db:
            db.execute('BEGIN IMMEDIATE')
            p=project(db,name)
            preflight(db,p,id,trust_commit)
            db.execute('INSERT INTO flow_checks(job_id,sha,success,details) VALUES(?,?,?,?)',
                       (id,trust_commit,int(ok),json.dumps(result)))
        return result
