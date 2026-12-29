"""Измеряем только контракт чистой функции. Код проекта не импортируется в процесс Dev System."""
import ast
import json
import time
from pathlib import Path
import sys

from cortex.agents.candidates import digest
from cortex.workflow.tasks import require


def cases(files,editable,tests):
    require(len(editable)==1 and editable[0].endswith('.py'),'Нужен один модуль Python')
    module=editable[0][:-3].replace('/','.')
    result=[]
    for path in tests:
        tree=ast.parse(files[path])
        imports={}
        local=[]
        for item in tree.body:
            if isinstance(item,ast.ImportFrom) and item.module==module and not item.level:
                imports.update({n.asname or n.name:n.name for n in item.names})
            elif isinstance(item,ast.Import) and all(t.name=='unittest' and not t.asname for t in item.names):
                continue
            elif isinstance(item,ast.ClassDef):
                require(not item.decorator_list and len(item.bases)==1 and ast.unparse(item.bases[0])=='unittest.TestCase',
                        'Поддерживается обычный unittest.TestCase')
                for method in item.body:
                    require(isinstance(method,ast.FunctionDef) and method.name.startswith('test_')
                            and not method.decorator_list and len(method.body)==1,'Нужен один assertEqual на метод')
                    if not isinstance(method,ast.FunctionDef):
                        raise ValueError('Нужен метод')
                    expr=method.body[0]
                    require(isinstance(expr,ast.Expr) and isinstance(expr.value,ast.Call)
                            and ast.unparse(expr.value.func)=='self.assertEqual' and len(expr.value.args)==2
                            and not expr.value.keywords,'Нужен assertEqual с двумя аргументами')
                    if not isinstance(expr,ast.Expr) or not isinstance(expr.value,ast.Call):
                        raise ValueError('Проверьте вызов')
                    fn,expected=expr.value.args
                    require(isinstance(fn,ast.Call) and isinstance(fn.func,ast.Name) and fn.func.id in imports
                            and not fn.keywords,'Нужен прямой вызов функции')
                    if not isinstance(fn,ast.Call) or not isinstance(fn.func,ast.Name):
                        raise ValueError('Нужна функция')
                    local.append(dict(name=method.name,function=imports[fn.func.id],args=[ast.literal_eval(x) for x in fn.args],
                                      expected=ast.literal_eval(expected)))
            else:
                raise ValueError('Неподдерживаемая инструкция в контракте')
        require(local,'Не найдены тесты')
        result.extend(local)
    require(0<len(result)<=40 and len(json.dumps(result,allow_nan=False))<=36000,'До 40 небольших примеров')
    return result


def evaluate(code,examples) -> dict:
    from importlib import import_module
    Monty=import_module('pydantic_monty').Monty
    require(len(code)<=48000 and 0<len(examples)<=40,'Недопустимый размер эксперимента')
    limits=dict(max_feed_duration_secs=0.5,max_memory=8000000,max_recursion_depth=80,max_total_sleep_secs=0)
    started=time.perf_counter()
    bad=[]
    binary=Path(sys.executable).with_name('monty.exe' if sys.platform=='win32' else 'monty')
    require(binary.is_file(),'Нет среды Monty')
    with Monty(binary_path=str(binary),max_processes=1,request_timeout=5) as runtime:
        for n,example in enumerate(examples,1):
            symbol=example['function']
            require(symbol.isidentifier() and not symbol.startswith('_'),'Проверьте имя функции')
            try:
                with runtime.checkout(limits=limits) as session:
                    result=session.feed_run(code+'\n'+symbol+'(*_argv)',inputs={'_argv':example['args']},
                                            print_callback=lambda *args:None)
                if type(result) is not type(example['expected']) or result!=example['expected']:
                    bad.append(dict(case=n,reason='wrong_result'))
            except Exception as exc:
                bad.append(dict(case=n,reason=type(exc).__name__))
    return dict(passed=len(examples)-len(bad),total=len(examples),failed=bad,ok=not bad,
                source=digest(code),elapsed_ms=round((time.perf_counter()-started)*1000),engine='monty')
