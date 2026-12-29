"""Сборка результатов без checkout в исходном репозитории и без запуска кода проекта."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import tempfile
import json
from cortex.release.bootstrap import command
from cortex.index.brief import workspace
from cortex.agents.candidates import check_commit,digest,safe_path
from cortex.agents.developer import authorization,develop,lookup,trace
from cortex.workflow.flow import route
from cortex.workflow.handoff import candidate
from cortex.index.store import connect,project
from cortex.workflow.tasks import require

SCHEMA="""CREATE TABLE IF NOT EXISTS assembled(
 id TEXT PRIMARY KEY,project TEXT,base TEXT,tip TEXT,body TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);"""


def bundle(db,p,ids,*,queued=False) -> dict:
    require(isinstance(ids,list) and 1<=len(ids)<=4 and len(set(ids))==len(ids),'От одного до четырёх назначений')
    require(workspace(p)['state']=='matches','Проект изменился')
    used=set()
    result=[]
    for key in ids:
        job=lookup(db,p,key)
        status=route(db,p,job['task'])
        require(job['sha']==p['sha'] and not status['assignment']['stale'],'Устаревший результат')
        scope=json.loads(job['scope'])
        # Независимы только непересекающиеся исходники и тесты.
        paths={safe_path(x).casefold() for x in scope['paths']+scope['tests']}
        require(not used.intersection(paths),'Пересечение областей: последовательно перепланируйте задачи')
        used.update(paths)
        if queued:
            require(status['next']=='run_authorized','Не готово к параллельному запуску')
            info=authorization(db,p,key)
            result.append(dict(task=job['task'],id=key,approval=info['approval'],scope=scope))
        else:
            require(status['next']=='inspect_patch' and job['state']=='done','Нет свежей правки')
            change=candidate(db,p,key)
            result.append(dict(task=job['task'],id=key,checksum=change['checksum'],files=change['files'],
                               review=change['reviewer'],experiment=trace(db,p,key)['detail'].get('experiment')))
    code=digest(json.dumps([p['name'],p['sha'],result],sort_keys=True))
    return dict(batch=code,items=result,base=p['sha'])


def team(folder,name,approvals,python):
    tickets=dict(t.split(':',1) for t in approvals)
    require(len(tickets)==len(approvals),'Повторяющийся исполнитель')
    with closing(connect(folder)) as db,db:
        db.execute('BEGIN')
        plan=bundle(db,project(db,name),list(tickets),queued=True)
        require(all(tickets[x['id']]==x['approval'] for x in plan['items']),'Проверьте все пакеты')
        require(all(x['scope'].get('isolated') for x in plan['items']),'Для группы обязательна проверка контрактов')
    def start(ticket):
        try:
            result=develop(folder,name,ticket,tickets[ticket],python)
            return dict(id=ticket,state=result['state'],detail=result['detail'])
        except (ValueError,RuntimeError) as error:
            return dict(id=ticket,state='blocked',reason=str(error)[:250])
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes=list(pool.map(start,tickets))
    return dict(items=outcomes,ready=all(x['state']=='done' for x in outcomes))


def assemble(folder,name,approval,ids):
    with closing(connect(folder)) as db:
        with db:
            db.execute('BEGIN')
            p=project(db,name)
            data=bundle(db,p,ids)
            require(approval==data['batch'],'Утвердите текущий состав сборки')
            old=db.execute('SELECT body FROM assembled WHERE id=?',(approval,)).fetchone()
            if old:
                info=json.loads(old[0])
                require(command(info['repo'],'rev-parse','HEAD')==info['tip'],'Сборка изменилась')
                return info
            diffs=[db.execute('SELECT diff FROM changesets WHERE job_id=?',(i,)).fetchone()[0] for i in ids]
        dest=Path(folder).resolve()/'builds'
        require(not dest.is_symlink() and not dest.is_junction(),'Проверьте хранилище сборок')
        dest.mkdir(exist_ok=True)
        final=dest/approval
        branch='dev-system/'+approval[:16]
        changes={path:d for part in data['items'] for path,d in part['files'].items()}
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            repo=Path(tmp)/'repository'
            repo.mkdir()
            command(repo,'init','--initial-branch='+branch,'--template=','-q')
            command(repo,'fetch','--no-tags','--no-recurse-submodules','--depth=2',Path(p['root']).resolve().as_posix(),p['sha'])
            command(repo,'read-tree',p['sha'])
            patch=Path(tmp)/'change.diff'
            for i,text in enumerate(diffs):
                require(digest(text)==data['items'][i]['checksum'],'Правка не совпадает с просмотренной')
                patch.write_bytes(text.encode())
                command(repo,'apply','--cached','--whitespace=error',str(patch))
            command(repo,'diff','--cached','--check',p['sha'])
            tree=command(repo,'write-tree')
            title='feat: '+', '.join(x['task'] for x in data['items'])
            tip=command(repo,'commit-tree',tree,'-p',p['sha'],'-m',title)
            command(repo,'update-ref','refs/heads/'+branch,tip)
            check_commit(dict(root=repo,sha=tip),p['sha'],changes)
            # Не извлекать произвольное содержимое монорепозитория в файловую систему.
            report=dict(**data,tip=tip,repo=str(final),branch=branch,files=sorted(changes),
                        checkout=False,published=False,release='not_run')
            with db:
                db.execute('BEGIN IMMEDIATE')
                require(bundle(db,project(db,name),ids)['batch']==approval,'Задания изменились')
                require(not final.exists(),'Каталог сборки уже существует')
                repo.rename(final)
                db.execute('INSERT INTO assembled(id,project,base,tip,body) VALUES(?,?,?,?,?)',
                           (approval,name,p['sha'],tip,json.dumps(report)))
            return report


def artifact(db,p,batch):
    row=db.execute('SELECT body FROM assembled WHERE id=? AND project=?',(batch,p['name'])).fetchone()
    require(row,'Неизвестная сборка')
    info=json.loads(row[0])
    info.pop('repo')
    info['stale']=p['sha']!=info['base']
    return info
