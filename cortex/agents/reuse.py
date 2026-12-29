"""Условная выдача: отправляем короткую квитанцию только клиенту с предыдущим ответом."""
from cortex.index.brief import render,context,workspace
from cortex.workflow.tasks import require
from cortex.agents.usage import digest
import re

SCHEMA="""CREATE TABLE IF NOT EXISTS reuse_stats(project TEXT, task TEXT, hits INTEGER,
        avoided_chars INTEGER, PRIMARY KEY(project,task));"""


def bundle(db,p,query,task='',budget=2400,previous='',expected_sha='') -> dict:
    require(isinstance(previous,str) and (not previous or re.fullmatch('[a-f0-9]{64}',previous)),
            'Ожидался полный отпечаток')
    require(type(budget) is int and 1200<=budget<=12000,'Бюджет 1200–12000 знаков')
    require(not expected_sha or expected_sha==p['sha'],'Изменился SHA')
    state=workspace(p)
    opts: dict=dict(task=query,budget=budget-250,task_id=task,expected_sha=p['sha'])
    if state['state']=='dirty':
        from cortex.index.overlay import live
        # live копирует базу в память, без импорта новых файлов.
        data=live(db,p,'context',dict(opts,mode='overlay'))
    else:
        data=context(db,p,**opts)
    if data.get('blocked'):
        return {'blocked':data['blocked']}
    token=digest(render(dict(project=p['name'],sha=p['sha'],data=data)))
    full=dict(receipt=token,packet=data)
    if previous==token:
        short=dict(receipt=token,unchanged=True)
        saved=len(render(full))-len(render(short))
        if saved>0:
            # Запись агрегата выполняет внешний диспетчер после завершения чтения.
            avoided=len(render(full))-len(render(dict(short,avoided_chars=saved)))
            return dict(short,avoided_chars=max(0,avoided))
    return full


def count(db,name,task,amount):
    if amount>0:
        with db:
            db.execute('INSERT INTO reuse_stats VALUES (?,?,1,?) ON CONFLICT(project,task) DO UPDATE '
                       'SET hits=hits+1,avoided_chars=avoided_chars+excluded.avoided_chars', (name,task,amount))
