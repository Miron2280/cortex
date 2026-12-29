"""Контролируемый запуск выбранных проверок только для явно доверенного коммита."""
import os
import re
import shutil
import subprocess
import sys

from cortex.workflow.tasks import require


def suite(paths):
    require(isinstance(paths,list) and paths and all(isinstance(k,str) for k in paths),'Нужны защищённые тесты')
    if all(k.endswith('.py') and all(x.isidentifier() for x in k[:-3].split('/')) for k in paths):
        return 'unittest'
    if all(k.endswith('.ts') for k in paths):
        return 'node'
    raise ValueError('Используйте один набор unittest (py) или node:test (ts)')


def run(root,tests) -> dict:
    engine=suite(tests)
    if engine=='unittest':
        modules=[x[:-3].replace('/','.') for x in tests]
        runner=('import sys,unittest;sys.path.insert(0,".");'
                'suite=unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:]);'
                'r=unittest.TextTestRunner().run(suite);'
                'sys.exit(0 if r.testsRun>0 and r.wasSuccessful() and not r.skipped and not r.expectedFailures else 1)')
        command=[sys.executable,'-I','-B','-c',runner,*modules]
    else:
        node=shutil.which('node')
        if node is None:
            raise ValueError('Нет Node.js')
        command=[node,'--test','--test-reporter=tap',*['./'+t for t in tests]]
    keep={'SYSTEMROOT','WINDIR','TEMP','TMP','PATH','PATHEXT','LANG','LC_ALL'}
    env={k:v for k,v in os.environ.items() if k.upper() in keep}
    try:
        proc=subprocess.run(command,cwd=root,stdin=subprocess.DEVNULL,env=env,capture_output=True,timeout=90)
    except subprocess.TimeoutExpired:
        return dict(success=False,tests=None,exit=None,reason='timeout',engine=engine)
    if engine=='unittest':
        summary=re.findall(rb'Ran (\d+) tests? in ',proc.stderr)
        count=int(summary[-1]) if summary else 0
        ok=proc.returncode==0 and count>0
    else:
        report={k:int(n) for k,n in re.findall(rb'^# (tests|pass|fail|skipped|todo|cancelled) (\d+)\r?$',proc.stdout,re.M)}
        count=report.get(b'tests',0)
        ok=proc.returncode==0 and count>0 and count==report.get(b'pass')
    return dict(success=ok,tests=count,exit=proc.returncode,engine=engine)
