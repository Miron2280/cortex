"""Локальный Git-обмен требованиями с проверкой обеих сторон. Никаких состояний допуска или выполнения."""
from contextlib import closing
import json
from pathlib import Path
import re
import subprocess
import tempfile

from cortex.release.bootstrap import command
from cortex.agents.candidates import digest
from cortex.index.store import clean,connect,project
from cortex.workflow.tasks import load,require,task_update

SCHEMA="""CREATE TABLE IF NOT EXISTS transfers(
 project TEXT,task TEXT,ref TEXT,base TEXT,tip TEXT,version INTEGER,PRIMARY KEY(project,task,ref));"""


def init_hub(folder,name,hub):
    root=Path(hub).resolve()
    require(not root.exists() and root.name.endswith('.git'),'Нужен новый каталог .git')
    root.mkdir(parents=True,exist_ok=False)
    command(root,'init','--bare','--template=','--initial-branch=main')
    command(root,'config','devsystem.hub','1')
    return dict(hub=str(root),bare=command(root,'rev-parse','--is-bare-repository')=='true')


def destination(hub,name,task):
    root=Path(hub).resolve(strict=True)
    require((root/'HEAD').is_file() and (root/'objects').is_dir() and root.name.endswith('.git') and command(root,'rev-parse','--is-bare-repository')=='true'
            and command(root,'config','--local','--get','devsystem.hub')=='1','Нужен Git-узел Dev System')
    ref='refs/heads/tasks/'+digest(json.dumps([name,task]))[:32]
    tip=command(root,'for-each-ref','--format=%(objectname)',ref)
    require(not tip or re.fullmatch('[a-f0-9]{40,64}',tip),'Неоднозначная ссылка')
    return root,ref,tip


def content(board,name):
    require(board.mode in ('fix','feature'),'Поддерживаются требования к изменениям')
    items=[dict(id=k,kind=v['kind'],text=v['text']) for k,v in board.items.items()]
    require(items and len(items)<=18,'От одного до 18 пунктов')
    return dict(format=1,project=name,task=board.task,mode=board.mode,goal=board.goal,items=items)


def status(db,p,task,root,ref,tip) -> dict:
    board=load(db,p,task)
    row=db.execute('SELECT tip,version FROM transfers WHERE project=? AND task=? AND ref=?',
                   (p['name'],task,str(root))).fetchone()
    base,version=(row['tip'],row['version']) if row else ('',0)
    local=version!=board.version
    remote=base!=tip
    state='conflict' if local and remote else 'push' if local else 'pull' if remote else 'current'
    manifest=content(board,p['name']) if board.mode else None
    if tip:
        size=int(command(root,'cat-file','-s',tip+':scope.json'))
        require(size<48000,'Слишком большой пакет')
        incoming=json.loads(command(root,'show',tip+':scope.json'))
        require(incoming['format']==1 and incoming['task']==task and incoming['project']==p['name'],'Не тот пакет')
        if state=='pull':
            manifest=incoming
    raw=json.dumps(manifest,ensure_ascii=False,sort_keys=True,allow_nan=False)
    require(clean(raw)==raw and not re.search(r'[a-zA-Z]:[\\/]|/(?:home|Users)/',raw),'Уберите чувствительные данные')
    approval=digest(json.dumps([raw,board.version,p['sha'],str(root),base,tip,state]))
    return dict(action=state,tip=tip,base=base,version=board.version,manifest=manifest,approval=approval)


def sync(folder,name,task,hub,direction='plan',approval='') -> dict:
    action=direction
    root,ref,tip=destination(hub,name,task)
    with closing(connect(folder)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        p=project(db,name)
        plan=status(db,p,task,root,ref,tip)
        if action=='plan':
            return plan
        require(action==plan['action'] and approval==plan['approval'] and action in ('push','pull'),
                'Проверить заново: расхождение или конфликт версий')
        require(not db.execute("SELECT 1 FROM work WHERE project=? AND task=? AND state IN ('queued','running')",
                               (name,task)).fetchone(),'Сначала завершите назначение')
        data=plan['manifest']
        version=plan['version']
        if action=='push':
            require(data,'Нет постановки')
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/'scope.json'
                path.write_bytes(json.dumps(data,ensure_ascii=False,sort_keys=True,indent=2).encode())
                oid=command(root,'hash-object','-w','--',str(path))
                tree=subprocess.check_output(['git','-C',str(root),'mktree'],input=f'100644 blob {oid}\tscope.json\n'.encode(),
                                             timeout=8,stderr=subprocess.PIPE).decode().strip()
                commit=command(root,'commit-tree',tree,*(['-p',tip] if tip else []),'-m','sync: состав требований')
                command(root,'update-ref',ref,commit,tip or '0'*len(commit))
                require(command(root,'rev-parse',ref)==commit,'Проверьте конфликт обновления')
                tip=commit
        else:
            require(command(root,'rev-parse',ref)==tip,'Обновите план')
            if plan['base']:
                command(root,'merge-base','--is-ancestor',plan['base'],tip)
            b=load(db,p,task)
            require(not b.closed and not b.gates and not any(x.get('result') for x in b.items.values()),
                    'Не импортируем поверх решений и подтверждений')
            changes=[]
            if not version:
                require(data['mode'] in ('fix','feature'),'Режим запрещён')
                changes.append(dict(op='create',id=data['mode'],note=data['goal']))
            else:
                require(b.mode==data['mode'] and b.goal==data['goal'],'Разные цели')
            require(1<=len(data['items'])<=18,'Пустой или слишком большой пакет')
            present=set()
            for i in data['items']:
                key=i['id']
                kind=i['kind']
                require(key not in present and kind in ('requirement','constraint','feedback','step','question','blocker'),
                        'Повтор или недопустимое событие')
                present.add(key)
                if key in b.items:
                    require(b.items[key]['kind']==kind,'Нельзя сменить тип пункта')
                    if b.items[key]['text']==i['text']:
                        continue
                    if key in b.source:
                        changes.append(dict(op='amend_source',id=key,note=i['text']))
                    changes.append(dict(op='revise',id=key,note=i['text']))
                else:
                    if kind not in ('question','blocker'):
                        changes.append(dict(op='source',id=key,note=i['text']))
                    changes.append(dict(op=kind,id=key,note=i['text']))
            require(set(b.items)<=present,'Нельзя удалять пункты при обмене')
            if changes:
                result=task_update(db,p,task,version,p['sha'],changes)
                require(result['coverage'] and result['coverage']['ok'],'Нарушена полнота постановки')
                version=result['version']
            require(content(load(db,p,task),name)==data,'Состав требований не совпал')
        db.execute('INSERT OR REPLACE INTO transfers VALUES(?,?,?,?,?,?)',(name,task,str(root),plan['base'],tip,version))
        return dict(action=action,tip=tip,version=version,scope_only=True)
