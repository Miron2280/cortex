"""Поиск по документации проекта и фиксированным первоисточникам. Запрос не покидает ПК."""
from contextlib import closing
from html.parser import HTMLParser
import re
from urllib.request import build_opener,HTTPRedirectHandler

from cortex.agents.candidates import digest
from cortex.workflow.research import basis,comparisons
from cortex.index.store import clean,connect,project
from cortex.workflow.tasks import load,require

SCHEMA="""CREATE TABLE IF NOT EXISTS consulted(
 project TEXT,task TEXT,sha TEXT,version INTEGER,ref TEXT,title TEXT,fingerprint TEXT,
 excerpt TEXT,checked_utc TEXT DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(project,task,sha,version,ref));"""
CATALOG={
    'unittest':('https://docs.python.org/3/library/unittest.html',r'unittest|python|тест|testing'),
    'node-test':('https://nodejs.org/api/test.html',r'node|typescript|javascript|тест|testing'),
    'pipelines':('https://docs.gitlab.com/api/pipelines/',r'gitlab|pipeline|\bci\b|пайплайн'),
    'tasks':('https://docs.python.org/3/library/asyncio-task.html',r'asyncio|асинхрон|конкурент'),
    'queue':('https://docs.python.org/3/library/queue.html',r'очеред|queue|worker|воркер'),
    'sqlite':('https://www.sqlite.org/lang_transaction.html',r'sqlite|транзакц|transaction'),
    'git-diff':('https://git-scm.com/docs/git-diff',r'дельт|diff|дифф|изменени[яй] git'),
    'git-log':('https://git-scm.com/docs/git-log',r'истори|коммит|commit|git log'),
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts=[]
        self.stack=[]
        self.title=''

    def handle_starttag(self,tag,attrs):
        if tag in ('script','style','title','nav','footer','svg'):
            self.stack.append(tag)

    def handle_endtag(self,tag):
        if self.stack and self.stack[-1]==tag:
            self.stack.pop()

    def handle_data(self,data):
        if self.stack==['title']:
            self.title+=data
        if not self.stack:
            self.parts.append(data)


def fetch(key,keywords):
    url=CATALOG[key][0]
    with build_opener(NoRedirect).open(url,timeout=10) as response:
        require(response.status==200 and response.geturl()==url and response.headers.get_content_type()=='text/html',
                'Неожиданная страница')
        raw=response.read(2500001)
    require(len(raw)<=2500000,'Источник слишком велик')
    page=Page()
    page.feed(raw.decode('utf8','replace'))
    text=' '.join(' '.join(page.parts).split())
    require(page.title.strip() and len(text)>800,'Пустой первоисточник')
    sections=[s for s in re.split(r'(?<=[.!?])\s+',text) if 50<=len(s)<=900]
    def score(fragment):
        return sum(1 for word in keywords if word in fragment.casefold())
    fragment=max(sections or [text],key=score)
    return dict(ref=url,title=clean(page.title.strip()[:120]),fingerprint=digest(text),
                excerpt=clean(' '.join(fragment.split()[:18])[:160]))


def discover(db,p,task) -> dict:
    b=load(db,p,task)
    require(b.mode,'Нет задачи')
    text=' '.join([b.goal]+[x['text'] for x in b.items.values()]).casefold()
    keys=[key for key,(_,pattern) in CATALOG.items() if re.search(pattern,text)]
    terms=[s for s in dict.fromkeys(re.findall(r'[\w]{4,}',text)) if s not in
           ('добавь','сделай','исправь','нужно','сделать','проверить','добавить')][:8]
    docs=[]
    if terms:
        matches=' OR '.join('"'+s+'"' for s in terms)
        docs=[r[0] for r in db.execute("SELECT f.path FROM docs JOIN files f ON f.rowid=docs.rowid "
                     "WHERE f.project=? AND f.kind='docs' AND docs MATCH ? ORDER BY rank LIMIT 5",(p['name'],matches))]
    seen=[dict(r) for r in db.execute('SELECT ref,title,fingerprint,excerpt,checked_utc FROM consulted '
          'WHERE project=? AND task=? AND sha=? AND version=? ORDER BY ref',(p['name'],task,p['sha'],basis(db,p,task)))]
    return dict(suggested={k:CATALOG[k][0] for k in keys},local_docs=docs,consulted=seen,
                prior=comparisons(db,p,b.goal[:180])['candidates'][:3],
                status='content fetched; not an endorsement or verification of claims')


def collect(folder,name,task,expected_sha,version,keys):
    with closing(connect(folder)) as db:
        p=project(db,name)
        b=load(db,p,task)
        require(p['sha']==expected_sha and b.version==version,'Изменена задача или SHA')
        matches=discover(db,p,task)['suggested']
        if keys==['auto']:
            keys=list(matches)[:3]
        require(1<=len(keys)<=3 and len(keys)==len(set(keys)) and set(keys)<=set(CATALOG),'Укажите 1–3 ключа каталога')
        keywords=re.findall(r'[a-z0-9]{3,}',b.goal.lower())[:10]
        result=[]
        errors={}
        for k in keys:
            try:
                result.append(fetch(k,keywords+[k.split('-')[-1]]))
            except (OSError,ValueError) as exc:
                errors[k]=type(exc).__name__
        with db:
            db.execute('BEGIN IMMEDIATE')
            p=project(db,name)
            require(p['sha']==expected_sha and load(db,p,task).version==version,'Изменена задача или SHA')
            for item in result:
                db.execute('INSERT OR REPLACE INTO consulted(project,task,sha,version,ref,title,fingerprint,excerpt) '
                           'VALUES(?,?,?,?,?,?,?,?)',(name,task,p['sha'],basis(db,p,task),item['ref'],item['title'],
                                                    item['fingerprint'],item['excerpt']))
        return dict(fetched=len(result),errors=errors,refs=[r['ref'] for r in result])
