"""Только интерактивная публикация новой ветки и draft MR, без merge, deploy или изменения проекта."""
from contextlib import closing
import json
from pathlib import Path
import subprocess
import sys

from cortex.release.bootstrap import command
from cortex.release.delivery import prepare
from cortex.integrations.gitlab_ci import repo_key
from cortex.index.store import connect,project,git
from cortex.workflow.tasks import require


def bridge(python,req):
    require(Path(python).is_absolute() and Path(python).is_file(),'Укажите Python Hermes')
    script=Path(__file__).with_name('mr_bridge.py').resolve()
    result=subprocess.run([python,'-I',str(script),json.dumps(req)],cwd=script.parent,timeout=110,capture_output=True)
    require(not result.returncode and 0<len(result.stdout)<12000,'Неизвестный результат; перечитайте ветку и MR')
    response=json.loads(result.stdout)
    require('error' not in response,'Нет подтверждения GitLab. До повторного запуска проверьте состояние ветки и MR')
    return response


def publish(folder,name,batch,target,repo_id,python,approval=''):
    require(repo_id>0,'Нужен ID проекта')
    with closing(connect(folder)) as db:
        p=project(db,name)
        plan=prepare(db,p,batch,target)
        require('origin' in git(p['root'],'remote').splitlines(),'Нет origin, доступна только локальная сборка')
        origin=git(p['root'],'remote','get-url','origin')
        repo_key(origin)
        record=json.loads(db.execute('SELECT body FROM assembled WHERE project=? AND id=?',(name,batch)).fetchone()[0])
        probe=bridge(python,dict(repo_id=repo_id,target=target))
        remote=probe['project']
        require(str(remote['id'])==str(repo_id) and origin in (remote['ssh'],remote['http'])
                and probe['target']==dict(name=target,sha=p['sha']),'Не тот origin, проект или SHA целевой ветки')
        require(command(record['repo'],'rev-parse','HEAD')==plan['tip'],'Изменена изолированная сборка')
        if not approval:
            return dict(**plan,repo_id=repo_id,verified_base=p['sha'])
        require(approval==plan['approval'] and sys.stdin.isatty(),'Нужно личное подтверждение из терминала')
        branch=plan['payload']['source_branch']
        print(json.dumps(plan['payload'],ensure_ascii=False,indent=2),file=sys.stderr)
        key=f"push {repo_id} {branch} {plan['tip']}"
        require(input('Публикация ветки может запустить CI. Введите '+key+': ')==key,'Отмена')
        with db:
            db.execute('BEGIN IMMEDIATE')
            require(prepare(db,project(db,name),batch,target)==plan,'Пересоберите план')
            ref='refs/heads/'+branch
            current=command(record['repo'],'ls-remote','--heads',origin,ref)
            if not current:
                command(record['repo'],'push','--atomic','--no-follow-tags',origin,plan['tip']+':'+ref)
                current=command(record['repo'],'ls-remote','--heads',origin,ref)
            require(current.split()==[plan['tip'],ref],'Не подтверждён точный SHA ветки')
        print(f"Для нового MR введите draft {repo_id} {plan['tip']} (если существует, только сверка)",file=sys.stderr)
        return bridge(python,dict(repo_id=repo_id,origin=origin,target=target,base=p['sha'],tip=plan['tip'],
                                  payload=plan['payload'],action='create_draft'))
