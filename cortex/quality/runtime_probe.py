"""Проверка явно выбранного локального JSON-сценария. Не выдаёт локальный прогон за production."""
from contextlib import closing
from http.client import HTTPConnection
import json
import re
from cortex.index.store import clean,connect,project
from cortex.workflow.tasks import require
from cortex.agents.candidates import digest
from cortex.release.assembly import artifact

SCHEMA="""CREATE TABLE IF NOT EXISTS runtime_probes(
 row_id INTEGER PRIMARY KEY,project TEXT,batch TEXT,tip TEXT,result TEXT,checked TEXT DEFAULT CURRENT_TIMESTAMP);"""


def probe(folder,name,batch,tip,port,path,expected):
    require(type(port) is int and 1024<=port<=65535 and re.fullmatch('/[a-zA-Z0-9_/-]{1,120}',path)
            and '//' not in path,'Нужен локальный TCP-порт и путь без параметров')
    require(len(expected)<=3000 and clean(expected)==expected,'Укажите ожидаемый публичный JSON')
    target=json.loads(expected)
    require(isinstance(target,dict) and set(target)=={'sha','result'} and target['sha']==tip and target['result'] is not None,
            'Ожидается объект с SHA сборки и результатом сценария')
    def canonical(v):
        return json.dumps(v,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':'))
    with closing(connect(folder)) as db:
        def guard():
            p=project(db,name)
            record=artifact(db,p,batch)
            require(tip==record['tip'] and p['sha'] in (record['base'],tip),'Сборка не соответствует проекту')
        guard()
        with closing(HTTPConnection('127.0.0.1',port=port,timeout=4)) as conn:
            conn.request('GET',path,headers={'Accept':'application/json'})
            response=conn.getresponse()
            require(response.status==200 and response.headers.get_content_type()=='application/json','Нет корректного JSON')
            raw=response.read(32769)
            require(len(raw)<=32768,'Слишком большой ответ')
            data=json.loads(raw)
        result=dict(environment='loopback',matches=canonical(data)==canonical(target),
                    expected=digest(canonical(target)),observed=digest(canonical(data)),production=False)
        with db:
            db.execute('BEGIN IMMEDIATE')
            guard()
            db.execute('INSERT INTO runtime_probes(project,batch,tip,result) VALUES(?,?,?,?)',
                       (name,batch,tip,json.dumps(result)))
            return last(db,project(db,name),batch)


def last(db,p,batch):
    row=db.execute('SELECT tip,result,checked FROM runtime_probes WHERE project=? AND batch=? ORDER BY row_id DESC LIMIT 1',
                   (p['name'],batch)).fetchone()
    require(row,'Нет проверки этой сборки')
    return dict(tip=row['tip'],checked=row['checked'],**json.loads(row['result']))
