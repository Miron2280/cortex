"""Сверка конкретного pipeline GitLab с origin, ref и SHA; только CLI запрашивает сеть."""
from contextlib import closing
import json
from pathlib import Path
import subprocess
from urllib.parse import urlsplit

from cortex.index.store import clean,connect,git,project
from cortex.workflow.tasks import require

SCHEMA="""CREATE TABLE IF NOT EXISTS gitlab_observations(
 seq INTEGER PRIMARY KEY,project TEXT,remote_id INTEGER,pipeline INTEGER,sha TEXT,ref TEXT,status TEXT,
 source TEXT,checked_utc TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS deployment_observations(
 seq INTEGER PRIMARY KEY,project TEXT,pipeline INTEGER,job INTEGER,name TEXT,status TEXT,sha TEXT,checked_utc TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS gl_ci_project ON gitlab_observations(project,pipeline,seq);
"""


def repo_key(url):
    info=urlsplit(url)
    require(info.scheme in ('ssh','https') and info.hostname and not info.query and not info.fragment and
            not info.password and (info.scheme=='ssh' or not info.username),'Используйте обычный SSH/HTTPS origin')
    return info.scheme,info.hostname,info.port,info.path.removesuffix('.git')


def match(p,data,repo_id,pipeline,ref):
    remote=data['project']
    run=data['pipeline']
    origin=repo_key(git(p['root'],'remote','get-url','origin'))
    require(any(repo_key(remote[k])==origin for k in ('http','ssh') if remote.get(k)),
            'GitLab не соответствует origin')
    require(str(remote['id'])==str(repo_id)==str(run['project_id']) and str(run['id'])==str(pipeline),
            'Проект или pipeline не совпадает')
    require(run['sha']==p['sha'] and run['ref']==ref,'Pipeline другой ветки или SHA')
    require(run['status'] in ('created','waiting_for_resource','preparing','pending','running','success',
            'failed','canceled','skipped','manual','scheduled','blocked','canceling') and
            isinstance(run['source'],str) and clean(run['source'])==run['source'],'Неизвестный ответ GitLab')
    return run


def observation(db,p,pipeline) -> dict:
    row=db.execute('SELECT seq,remote_id,pipeline,sha AS basis_sha,ref,status,source,checked_utc '
                   'FROM gitlab_observations WHERE project=? AND pipeline=? ORDER BY seq DESC LIMIT 1',
                   (p['name'],pipeline)).fetchone()
    require(row,'Нет сверки GitLab')
    return dict(**dict(row),origin='gitlab_mcp',remote_checked=True,live_verified=False,stale=p['sha']!=row['basis_sha'])


def deployment(db,p,job) -> dict:
    row=db.execute('SELECT seq,pipeline,job,name,status,sha AS basis_sha,checked_utc FROM deployment_observations '
                   'WHERE project=? AND job=? ORDER BY seq DESC LIMIT 1',(p['name'],job)).fetchone()
    require(row,'Нет проверки deploy job')
    return dict(**dict(row),origin='gitlab_deploy_job',live_verified=False,stale=p['sha']!=row['basis_sha'])


def verify(folder,name,repo_id,pipeline,ref,expected_sha,python,deploy=0,job_name=''):
    require(all(type(i) is int and 0<i<2**63 for i in (repo_id,pipeline)) and ref and len(ref)<=200
            and clean(ref)==ref,'Укажите проект GitLab, pipeline и ref')
    require(Path(python).is_absolute() and Path(python).is_file(),'Нужен Python Hermes')
    require(type(deploy) is int and 0<=deploy<2**63 and bool(deploy)==bool(job_name) and
            (not deploy or (job_name.startswith('deploy') and 'rollback' not in job_name.lower() and clean(job_name)==job_name)),
            'Для deploy нужны ID и точное имя задачи выкладки')
    with closing(connect(folder)) as db:
        require(project(db,name)['sha']==expected_sha,'Обновите SHA проекта')
        script=Path(__file__).with_name('gitlab_bridge.py').resolve()
        proc=subprocess.run([python,'-I',str(script),str(repo_id),str(pipeline),str(deploy)],cwd=script.parent,
                            stdin=subprocess.DEVNULL,timeout=40,capture_output=True)
        require(not proc.returncode and 0<len(proc.stdout)<16000,'Нет ответа GitLab MCP')
        data=json.loads(proc.stdout)
        require('error' not in data,'Не удалось прочитать GitLab MCP: '+str(data.get('error',''))[:60])
        with db:
            db.execute('BEGIN IMMEDIATE')
            p=project(db,name)
            require(p['sha']==expected_sha,'Индекс изменился во время проверки')
            run=match(p,data,repo_id,pipeline,ref)
            db.execute('INSERT INTO gitlab_observations(project,remote_id,pipeline,sha,ref,status,source) '
                       'VALUES(?,?,?,?,?,?,?)',(name,repo_id,pipeline,expected_sha,ref,run['status'],run['source']))
            info=observation(db,p,pipeline)
            if deploy:
                job=data['deploy']
                require(str(job['id'])==str(deploy) and str(job['project'])==str(repo_id) and
                        str(job['pipeline'])==str(pipeline) and job['sha']==p['sha'] and job['ref']==ref
                        and job['name']==job_name and job['stage']=='deploy','Не совпала задача выкладки')
                db.execute('INSERT INTO deployment_observations(project,pipeline,job,name,status,sha) VALUES(?,?,?,?,?,?)',
                           (name,pipeline,deploy,job_name,job['status'],p['sha']))
                info['deployment']=deployment(db,p,deploy)
            return info
