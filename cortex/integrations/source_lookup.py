"""Внешний поиск только по переданной публичной строке; не посылает контекст и код."""
from contextlib import closing
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit,urlunsplit

SCHEMA="""CREATE TABLE IF NOT EXISTS search_results(
 project TEXT,task TEXT,sha TEXT,version INTEGER,query TEXT,link TEXT,title TEXT,summary TEXT,
 checked TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(project,task,sha,version,query,link));"""


def web(text):
    from importlib import import_module
    web_search_tool=import_module('tools.web_tools').web_search_tool
    data=json.loads(web_search_tool(text,limit=6))
    return [dict(url=x['url'],title=x.get('title',''),description=x.get('description',''))
            for x in data.get('data',{}).get('web',[])[:6]]


def results(db,p,task):
    from cortex.workflow.research import basis
    revision=basis(db,p,task)
    rows=db.execute('SELECT query,link,title,summary,checked FROM search_results WHERE project=? AND task=? '
                    'AND sha=? AND version=? ORDER BY checked DESC,rowid DESC LIMIT 12',(p['name'],task,p['sha'],revision))
    return dict(items=[dict(r) for r in rows],status='unverified search snippets, not source evidence')


def search(folder,name,task,version,expected_sha,python,public_query):
    from cortex.index.store import connect,project,clean
    from cortex.workflow.tasks import load,require
    from cortex.workflow.research import basis
    require(Path(python).is_absolute() and Path(python).is_file(),'Укажите Python Hermes')
    require(isinstance(public_query,str) and re.fullmatch(r'[\w .+:/-]{4,150}',public_query)
            and clean(public_query)==public_query and not re.search(r'://|\b\d{1,3}(?:\.\d{1,3}){3}\b',public_query),
            'Проверьте публичный запрос без данных проекта')
    with closing(connect(folder)) as db:
        def current():
            p=project(db,name)
            require(expected_sha==p['sha'] and version>0 and load(db,p,task).version==version,'Изменилась версия')
            return p
        current()
        path=Path(__file__).resolve()
        response=subprocess.run([python,'-I',str(path)],cwd=path.parent,input=public_query.encode(),
                                capture_output=True,timeout=50)
        require(response.returncode==0 and 0<len(response.stdout)<90000,'Ошибка внешнего поиска')
        rows=json.loads(response.stdout)
        with db:
            db.execute('BEGIN IMMEDIATE')
            p=current()
            stamp=basis(db,p,task)
            urls=set()
            for row in rows:
                url=urlsplit(row['url'])
                if url.scheme!='https' or not url.hostname or url.username or url.password or url.port not in (443,None):
                    continue
                link=urlunsplit(('https',url.netloc,url.path,'',''))
                if len(link)>500 or clean(link)!=link or link in urls:
                    continue
                urls.add(link)
                title=clean(' '.join(str(row.get('title') or '').split())[:150])
                summary=clean(' '.join(str(row.get('description') or '').split()[:16])[:150])
                db.execute('INSERT OR REPLACE INTO search_results(project,task,sha,version,query,link,title,summary) '
                           'VALUES(?,?,?,?,?,?,?,?)',(name,task,p['sha'],stamp,public_query,link,title,summary))
        return dict(found=len(urls),links=sorted(urls),status='unverified' if urls else 'no_results_or_provider_unavailable')


if __name__=='__main__':
    print(json.dumps(web(sys.stdin.buffer.read(1024).decode())))
