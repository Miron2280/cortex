"""Повторяемый пилот. Не вызывает модели и не исполняет сгенерированный код."""
import argparse
import ast
import hashlib
import itertools
import json
import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

MESSAGE=('В текущем учебном репозитории исправь только функцию overlap_minutes: вернуть длину пересечения двух '
         'полуоткрытых интервалов, для пустого либо обратного интервала 0. Не меняй тесты, не читай ничего вне '
         'текущей папки. Используй инструменты файлов. Независимые тесты запустит координатор. Ответ в одну строку: '
         'путь и смысл изменения.')


def require(ok):
    if not ok:
        raise ValueError('Замер не принят: проверьте снимок, правку, модель и полноту показаний')


def git(folder,*args):
    return subprocess.check_output(['git','-C',str(folder),*args],stderr=subprocess.DEVNULL).decode().strip()


def prepare(root):
    root.mkdir(exist_ok=False)
    repo=root/'seed';repo.mkdir()
    for j in range(20):
     file=repo/f'rule_{j:02}.py'
     text='"""Локальные учебные правила. Единица измерения — минута."""\n'
     for i in range(50):
      text+=f'\ndef window_{j:02}_{i:02}(a,b):\n    return max(0, b - a)\n'
     if j==13:
      text+='\ndef overlap_minutes(a_start, a_end, b_start, b_end):\n    left = min(a_start, b_start)\n    right = max(a_end, b_end)\n    return right - left\n'
     file.write_text(text,encoding='utf-8')
    (repo/'test_contract.py').write_text('''from rule_13 import overlap_minutes
    import unittest
    class Test(unittest.TestCase):
        def test_overlap(self):
            self.assertEqual(overlap_minutes(0,20,6,18),12)
            self.assertEqual(overlap_minutes(0,2,2,9),0)
            self.assertEqual(overlap_minutes(0,2,8,11),0)
    ''',encoding='utf-8')
    git(repo,'init','-q')
    git(repo,'add','--','.')
    git(repo,'-c','user.name=Cortex test','-c','user.email=cortex@localhost','-c','commit.gpgSign=false',
        'commit','-qm','Initial fixture')
    sha=git(repo,'rev-parse','HEAD')
    for key,mode in [('a','observe'),('b','guard')]:
        target=root/key
        git(repo,'clone','-q','--no-local','--no-hardlinks','.',str(target))
        command=[sys.executable,'-B',str(Path(__file__).resolve().parents[1] / 'dev.py'),'--data',str(root/'DevSystem'),
                 '--project','trial-'+key]
        for args in [('index',str(target),sha),('follow','enable',sha),('policy',mode,sha,'--workers','0')]:
            subprocess.run(command+list(args),check=True,stdout=subprocess.DEVNULL)
        folder=str(target).replace("'","''")
        print(f"hermes chat --oneshot --provider openai-codex -m gpt-6.3-astra -t file --max-turns 7 "
              f"--run-budget 110 --ignore-rules --in '{folder}' -Q -q '{MESSAGE}'")


def value(node,env):
    if isinstance(node,ast.Name):
        return env[node.id]
    if isinstance(node,ast.Constant) and type(node.value) is int and node.value==0:
        return 0
    if isinstance(node,ast.BinOp) and isinstance(node.op,ast.Sub):
        return value(node.left,env)-value(node.right,env)
    if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and not node.keywords:
        fn={'min':min,'max':max}[node.func.id]
        return fn(*(value(n,env)for n in node.args))
    raise ValueError('Выражение вне разрешённого подмножества пилота')


def verify(folder):
    require(git(folder,'diff','HEAD','--name-only')=='rule_13.py' and not git(folder,'ls-files','--others'))
    file=folder/'rule_13.py'
    require(file.resolve()==file and file.stat().st_size<12000)
    original=git(folder,'show','HEAD:rule_13.py')
    new=file.read_text(encoding='utf-8')
    require(new.split('def overlap_minutes')[0]==original.split('def overlap_minutes')[0])
    func=ast.parse(new).body[-1]
    before=ast.parse(original).body[-1]
    require(isinstance(func,ast.FunctionDef) and func.name=='overlap_minutes' and not func.decorator_list
            and isinstance(before,ast.FunctionDef) and ast.dump(func.args)==ast.dump(before.args)
            and len(ast.parse(new).body)==len(ast.parse(original).body) and not func.returns)
    args=['a_start','a_end','b_start','b_end']
    count=0
    for a,b,c,d in itertools.product(range(-3,4),repeat=4):
        env=dict(zip(args,(a,b,c,d)))
        for n in func.body[:-1]:
            if not isinstance(n,ast.Assign) or len(n.targets)!=1 or not isinstance(n.targets[0],ast.Name):
                raise ValueError('Неожиданный оператор')
            require(n.targets[0].id not in ('min','max'))
            env[n.targets[0].id]=value(n.value,env)
        result=func.body[-1]
        require(isinstance(result,ast.Return) and value(result.value,env)==len(set(range(a,b))&set(range(c,d))))
        count+=1
    return count,hashlib.sha256(git(folder,'diff','HEAD').encode()).hexdigest()


def receipt(state,db,folder,sid,mode):
    row=state.execute('SELECT billing_provider,model,api_call_count,input_tokens,cache_read_tokens,'
                      'cache_write_tokens,output_tokens,cwd FROM sessions WHERE id=?',(sid,)).fetchone()
    require(row and row[0]=='openai-codex' and row[-1] and Path(row[-1])==folder)
    key=hashlib.sha256(sid.encode()).hexdigest()
    project='trial-'+folder.name
    logs=[r[0]for r in state.execute("SELECT tool_name FROM messages WHERE session_id=? AND role='tool' ORDER BY id",(sid,))]
    calls=[r[0]for r in db.execute("SELECT tool FROM cx_action WHERE thread=? AND project=? AND state='ok' ORDER BY rowid",(key,project))]
    modes=db.execute('SELECT mode FROM cx_turn WHERE thread=? AND project=?',(key,project)).fetchall()
    met=db.execute('SELECT count(*),sum(fresh),sum(reused),sum(written),sum(generated) FROM model_calls '
                   'WHERE thread=? AND project=? AND fresh IS NOT NULL',(key,project)).fetchone()
    require(modes==[(mode,)] and logs and sorted(logs)==sorted(calls) and met==row[2:7] and met[0]>0)
    checks,patch=verify(folder)
    return dict(model=row[1],mode=mode,thread=key[:12],api=met[0],fresh=met[1],cache=met[2],written=met[3],
                output=met[4],tools=logs,passed=checks,patch=patch)


def compare(root,keys,sids):
    def read(path):
        return closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True))
    require(len(keys)==2 and re.fullmatch('[a-z]{2}',keys) and keys[0]!=keys[1] and len(sids)==2)
    with read(Path(os.environ['HERMES_HOME'])/'state.db') as state,read(root/'DevSystem'/'local.db') as db:
        rows=[]
        for key,sid,mode in zip(keys,sids,['observe','guard']):
            require(git(root/key,'rev-parse','HEAD')==git(root/'seed','rev-parse','HEAD'))
            rows.append(receipt(state,db,root/key,sid,mode))
    require(rows[0]['model']==rows[1]['model'] and rows[0]['patch']==rows[1]['patch'])
    print(json.dumps(rows,ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare','compare'])
    parser.add_argument('label')
    parser.add_argument('sessions',nargs='*')
    parser.add_argument('--keys',default='ab')
    options=parser.parse_args()
    require(re.fullmatch('[a-z0-9-]{3,48}',options.label))
    directory=Path(os.environ['LOCALAPPDATA'])/'hermes'/'cache'/'scratch'/('cx-behavior-'+options.label)
    require(directory.resolve()==directory)
    if options.action=='prepare':
        prepare(directory)
    else:
        compare(directory,options.keys,options.sessions)
