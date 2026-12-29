"""Проверяемый пакет выпуска. Ветки публикуются только отдельной командой локального стенда."""
from contextlib import closing
import json
from pathlib import Path
import re

from cortex.release.assembly import artifact,bundle
from cortex.release.bootstrap import command
from cortex.agents.candidates import check_commit,digest
from cortex.index.store import connect,project
from cortex.workflow.tasks import require


def prepare(db,p,batch,target='main') -> dict:
    info=artifact(db,p,batch)
    require(not info['stale'] and re.fullmatch(r'[\w/-]{1,90}',target) and not target.startswith(('-','/')) and
            not target.endswith('/') and '//' not in target,'Устаревший результат или неверная ветка')
    require(command(p['root'],'rev-parse','refs/heads/'+target)==p['sha'],'Целевая ветка ушла вперёд')
    require(bundle(db,p,[x['id'] for x in info['items']])['batch']==batch,'Изменилось назначение')
    tasks=', '.join(x['task'] for x in info['items'])
    lines=[]
    for item in info['items']:
        exp=item.get('experiment') or {}
        text=f"{exp['passed']}/{exp['total']} в Monty" if exp.get('ok') else 'нет изолированной проверки'
        lines.append(f"- {item['task']}: {', '.join(item['files'])}; {text}")
    message='\n'.join([*lines,'','CI, выкладка и проверка сервиса не подтверждены.',
                      'База: '+p['sha'],'Кандидат: '+info['tip']])
    payload=dict(source_branch=info['branch'],target_branch=target,title='Draft: '+tasks,
                 description=message,remove_source_branch=False,squash=False)
    approval=digest(json.dumps([batch,payload],sort_keys=True))
    return dict(approval=approval,payload=payload,tip=info['tip'],batch=batch,published=False)


def publish_local(folder,name,batch,target,approval,destination):
    root=Path(destination).resolve()
    require(root.is_relative_to(Path(folder).resolve()/'staging') and not root.exists(),
            'Нужен новый локальный репозиторий в DATA/staging')
    with closing(connect(folder)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        p=project(db,name)
        plan=prepare(db,p,batch,target)
        require(plan['approval']==approval,'Подтвердите текущий пакет публикации')
        record=json.loads(db.execute('SELECT body FROM assembled WHERE id=?',(batch,)).fetchone()[0])
        repo=record['repo']
        branch=record['branch']
        require(command(repo,'rev-parse','HEAD')==plan['tip'],'Сборка изменилась')
        hashes={k:v for item in record['items'] for k,v in item['files'].items()}
        check_commit(dict(root=repo,sha=plan['tip']),p['sha'],hashes)
        root.mkdir(parents=True,exist_ok=False)
        command(root,'init','--bare','--template=','--initial-branch='+target)
        command(root,'fetch','--no-tags','--no-recurse-submodules','--update-shallow',Path(repo).as_posix(),
                plan['tip']+':refs/heads/'+branch,p['sha']+':refs/heads/'+target)
        require(command(root,'rev-parse','refs/heads/'+branch)==plan['tip'] and
                command(root,'rev-parse','refs/heads/'+target)==p['sha'],'Не прошла сверка веток')
        manifest=root/'draft.json'
        manifest.write_text(json.dumps(plan['payload'],ensure_ascii=False,indent=2),encoding='utf8')
        require(json.loads(manifest.read_text(encoding='utf8'))==plan['payload'],'Черновик отличается')
        return dict(mode='local_only',source=branch,target=target,tip=plan['tip'],review_file=str(manifest),
                    remote_mr=None,deployed=False)
