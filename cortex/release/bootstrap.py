"""Создание первого Python-сценария по подтверждённым примерам. Никаких внешних репозиториев."""
from contextlib import closing
from pathlib import Path
import subprocess
import os
import tempfile

from cortex.workflow.products import idea,save,validate
from cortex.index.store import connect,index,project
from cortex.workflow.tasks import task_update,require
from cortex.workflow.flow import route
from cortex.workflow import workspaces


def files(body):
    validate(body)
    title=body['idea']
    outline=[f'# {title}','','## Первый пользователь',body['user'],body['problem'],'',
             '## Сценарий',body['outcome'],body['success'],'','## Граница первой версии',
             *['- '+v for v in body['features']],'','Вне первой версии: '+body['excluded'],'',
             '## Условия и решение',body['constraints'],body['decision'],'',
             'Проверка: `python -m unittest -v test_product`. Реализуйте `solve(value)` в product.py.']
    if body.get('template')=='brief':
        import json
        return {'README.md':'\n'.join(outline[:-1])+'\n',
                'scenarios.json':json.dumps(body['examples'],ensure_ascii=False,indent=2,allow_nan=False)+'\n'}
    if body.get('template')=='typescript':
        import json
        outline[-1]='Проверка: `node --test product.test.ts`. Реализуйте `solve(value)` в product.ts.'
        examples=json.dumps(body['examples'],ensure_ascii=False,indent=2,allow_nan=False)
        runner=("import test from 'node:test';\nimport assert from 'node:assert/strict';\n"
                "import { solve } from './product.ts';\n\nconst examples = "+examples+";\n"
                "for (const [index, example] of examples.entries()) {\n"
                "    test(`R${example.item} case ${index+1}`, () => {\n"
                "        assert.deepEqual(solve(example.input), example.expected);\n    });\n}\n")
        return {'README.md':'\n'.join(outline)+'\n','product.test.ts':runner,
                'product.ts':"export function solve(value: unknown): unknown {\n    throw new Error('First scenario');\n}\n"}
    tests=['import unittest','from product import solve','','','class FirstScenario(unittest.TestCase):']
    for number,case in enumerate(body['examples'],1):
        tests.extend([f"    def test_r{case['item']}_{number}(self):",
                      f"        self.assertEqual(solve({case['input']!r}), {case['expected']!r})",''])
    return {'README.md':'\n'.join(outline)+'\n','test_product.py':'\n'.join(tests),
            'product.py':'def solve(value):\n    raise NotImplementedError("First scenario")\n',
            '.gitignore':'__pycache__/\n*.pyc\n'}


def command(repo,*args):
    env={k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT='0')
    return subprocess.check_output(['git','-C',str(repo),'-c','user.name=Dev System',
          '-c','user.email=local@dev-system.invalid','-c','core.autocrlf=false','-c','core.hooksPath='+os.devnull,
          *args],stdin=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=25,env=env).decode().strip()


def blueprint(folder,name,id):
    with closing(connect(folder)) as db:
        data=idea(db,id)
        require(data['state']=='ready','Сначала ответьте на вопросы')
        return dict(**data,files=files(data['body']),runtime=data['body']['template'],status='contract_only')


def materialize(folder,name,id,approval,parent,*,activate=None):
    from cortex.workflow.products import validate_id
    validate_id(id)
    directory=Path(parent).resolve(strict=True)
    require(directory.is_dir() and not any((d/'.git').exists() for d in [directory,*directory.parents]),
            'Нужна отдельная папка вне Git')
    target=directory/id
    with closing(connect(folder)) as db:
        with db:
            db.execute('BEGIN IMMEDIATE')
            data=idea(db,id)
            b=data['body']
            require(data['state']=='ready' and data['fingerprint']==approval,'Подтвердите текущий план')
            workspaces.unique(db,id,b['idea'])
            workspaces.available(db,target)
            require(not target.exists() and not target.is_symlink() and not db.execute(
                'SELECT 1 FROM projects WHERE name=? COLLATE NOCASE',(id,)).fetchone(),'Имя или каталог уже занят')
            ops=[dict(op='create',id='feature',note=b['outcome'])]
            for i,text in enumerate(b['features'],1):
                ops.extend(dict(op=op,id='R'+str(i),note=text) for op in ('source','requirement'))
            for key,caption in [('excluded','Вне первой версии'),('success','Критерий'),('constraints','Ограничения'),
                                ('user','Пользователь'),('problem','Проблема'),('decision','Выбор')]:
                ops.append(dict(op='decision',note=caption+': '+b[key]))
            created=save(db,id,data['version'],b,'creating',id)
        try:
            with tempfile.TemporaryDirectory(dir=directory,prefix='.cortex-new-') as tmp:
                root=Path(tmp)/'new'
                root.mkdir()
                for path,value in files(b).items():
                    (root/path).write_bytes(value.encode())
                command(root,'init','--initial-branch=main','--template=','-q')
                command(root,'add','--','.')
                command(root,'commit','-qm','test: зафиксировать первый сценарий продукта')
                sha=command(root,'rev-parse','HEAD')
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    workspaces.unique(db,id,b['idea'])
                    workspaces.available(db,target)
                    require(not os.path.lexists(target) and not db.execute(
                        'SELECT 1 FROM projects WHERE name=? COLLATE NOCASE',(id,)).fetchone(),
                        'Целевой каталог или проект уже появился')
                    root.rename(target)

                    def initialize():
                        if activate:
                            activate(db,target,id)

                    index(db,id,str(target),sha,initialize=initialize,locked=True)
                    info=task_update(db,project(db,id),'MVP-1',0,sha,ops)
                    save(db,id,created['version'],b,'linked',id)
                    state=route(db,project(db,id),info['task'])
                    return dict(project=id,root=str(target),sha=sha,task=info['task'],version=info['version'],
                                status='contract_only',next=state['next'] if b['template']!='brief' else 'choose_runtime')
        except BaseException:
            if not target.exists():
                with db:
                    save(db,id,created['version'],b,'ready')
            raise
