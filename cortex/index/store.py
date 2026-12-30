"""Локальные снимки только явно зарегистрированных Git-проектов."""
from contextlib import nullcontext
import os
import re
import sqlite3
from cortex.index import graph
import subprocess
from pathlib import Path

from cortex.universal.registry import EXTENSIONS,allowed,packs,suffix
from cortex.universal.store import MAX_BYTES, SCHEMA as universal
from cortex.business import catalog, memory

EXT = set(EXTENSIONS)
PRIVATE = re.compile(r'(?i)secret|credential|password|private[_-]?key|\.env|\.min\.|(?:^|/)(?:vendor|node_modules|dist|build|fixtures)/')
SENSITIVE = re.compile(r'(?i)password|passwd|secret|api[_-]?key|authorization|access[_-]?token|bearer\s+|-----BEGIN|://[^/ ]+:[^/ ]+@|[a-z0-9_+-]{48,}')


def clean(line):
    return '[скрыто]' if SENSITIVE.search(line) else line


def connect(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / 'local.db', timeout=20)
    db.row_factory = sqlite3.Row
    db.executescript('''
    CREATE TABLE IF NOT EXISTS projects(name TEXT PRIMARY KEY, root TEXT, sha TEXT);
    CREATE TABLE IF NOT EXISTS files(project TEXT,path TEXT,oid TEXT,kind TEXT,
        PRIMARY KEY(project,path));
    CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5(path,body,tokenize='unicode61');
    CREATE TABLE IF NOT EXISTS events(project TEXT, task TEXT, version INTEGER,
        sha TEXT, kind TEXT, note TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(project,task,version));
    ''')
    from cortex.agents.usage import SCHEMA
    from cortex.agents.continuity import SCHEMA as automatic
    from cortex.agents.reuse import SCHEMA as reuse_schema
    from cortex.visualization.panel_store import SCHEMA as panel_schema
    from cortex.agents.behavior import SCHEMA as behavior_schema
    from cortex.agents.client_meter import SCHEMA as client_schema
    from cortex.quality import debt
    from cortex.workflow import studies
    from cortex.agents import workqueue
    from cortex.quality import evidence
    from cortex.workflow import flow
    from cortex.integrations import gitlab_ci
    from cortex.release import discovery
    from cortex.workflow import products
    from cortex.release import assembly
    from cortex.integrations import source_lookup
    from cortex.release import exchange
    from cortex.quality import runtime_probe
    db.executescript(memory.SCHEMA+catalog.SCHEMA+universal+graph.SCHEMA+SCHEMA+automatic+behavior_schema+panel_schema+client_schema+reuse_schema+debt.SCHEMA+studies.SCHEMA+workqueue.SCHEMA+evidence.SCHEMA+flow.SCHEMA+gitlab_ci.SCHEMA+discovery.SCHEMA+products.SCHEMA+assembly.SCHEMA+source_lookup.SCHEMA+exchange.SCHEMA+runtime_probe.SCHEMA)
    return db


def git(root, *args):
    env = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_ALLOW_PROTOCOL='', GIT_NO_LAZY_FETCH='1', GIT_OPTIONAL_LOCKS='0', GIT_TERMINAL_PROMPT='0')
    return subprocess.check_output(['git', '--no-pager', '--no-replace-objects',
        '--literal-pathspecs', '-C', str(root), *args], env=env, stdin=subprocess.DEVNULL, timeout=12,
        stderr=subprocess.DEVNULL).decode('utf-8', 'replace').strip()


def project(db, name):
    row = db.execute('SELECT * FROM projects WHERE name=?', (name,)).fetchone()
    if not row:
        raise ValueError('Проект не зарегистрирован')
    return row


def category(path):
    if path.endswith('.md'):
        return 'docs'
    if re.search(r'(^|/)(tests?|__tests__)/|(^|/)test_|[._](test|spec)\.', path):
        return 'test'
    return 'code'


def changes(db,name,root,sha):
    previous = {r['path']:r for r in db.execute('SELECT rowid,* FROM files WHERE project=?',(name,))}
    rules=packs(db,name)
    skipped=0
    ready = {r[0] for r in db.execute('SELECT a.fid FROM cx_analysis a JOIN files f ON f.rowid=a.fid '
                                      'JOIN biz_index b ON b.project=f.project AND b.path=f.path AND b.oid=f.oid '
                                      'WHERE f.project=? AND a.version=?',(name,graph.VERSION))}
    changed, count = [], 0
    for record in git(root,'ls-tree','-rlz',sha).rstrip('\0').split('\0'):
        if not record:
            continue
        info, path = record.split('\t',1)
        mode, _, oid, size = info.split()
        if not mode.startswith('100') or not allowed(path,rules) or int(size)>MAX_BYTES:
            skipped+=1
            continue
        count += 1
        reusable = path in previous and previous[path]['rowid'] in ready
        if reusable and path in previous and previous[path]['oid']==oid:
            previous.pop(path)
        else:
            changed.append((path,oid))
    db.execute('INSERT OR REPLACE INTO cx_skips VALUES(?,?)',(name,skipped))
    return previous,changed,count


def index(db, name, directory, revision, *, guard=None, initialize=None, locked=False):
    """An optional first-registration initializer shares the snapshot transaction."""
    if not re.fullmatch('[a-zA-Z0-9_-]{1,60}', name):
        raise ValueError('Некорректное имя проекта')
    root = Path(directory).resolve(strict=True)
    if Path(git(root, 'rev-parse', '--show-toplevel')).resolve() != root:
        raise ValueError('Нужен корень Git')
    sha = git(root, 'rev-parse', '--verify', '--end-of-options', revision+'^{commit}')
    if not re.fullmatch('[a-f0-9]{40,64}',sha):
        raise ValueError('Не найден SHA')
    if locked and (not db.in_transaction or initialize is None):
        raise ValueError('Ожидалась транзакция создания проекта')
    with nullcontext() if locked else db:
        if not locked:
            db.execute('BEGIN IMMEDIATE')
        if guard:
            guard()
        current = db.execute('SELECT root FROM projects WHERE name=?',(name,)).fetchone()
        if initialize is not None and current:
            raise ValueError('Проект уже зарегистрирован')
        if current and Path(current[0]) != root:
            raise ValueError('Это имя уже занято другим проектом')
        previous,changed,count=changes(db,name,root,sha)
        for r in previous.values():
            graph.discard(db,r['rowid'])
            db.execute('DELETE FROM docs WHERE rowid=?',(r['rowid'],))
            db.execute('DELETE FROM files WHERE rowid=?',(r['rowid'],))
        if changed:
            rules=packs(db,name)
            with subprocess.Popen(['git','--no-replace-objects','-C',str(root),'cat-file','--batch'],
                env={**{k:v for k,v in os.environ.items() if not k.startswith('GIT_')},'GIT_NO_LAZY_FETCH':'1'},
                stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
                assert proc.stdin and proc.stdout
                for path, oid in changed:
                    proc.stdin.write((oid+'\n').encode());proc.stdin.flush()
                    header = proc.stdout.readline().split()
                    if len(header)!=3 or header[0].decode()!=oid or header[1]!=b'blob':
                        raise ValueError('Объект недоступен')
                    raw = proc.stdout.read(int(header[2]))
                    if proc.stdout.read(1)!=b'\n':
                        raise ValueError('Неполный объект')
                    rid = db.execute('INSERT INTO files VALUES (?,?,?,?)',
                        (name,path,oid,category(path))).lastrowid
                    body=graph.update(db,rid,path,raw,rules.get(suffix(path)))
                    catalog.replace(db,name,sha,path,raw,oid=oid)
                    db.execute('INSERT INTO docs(rowid,path,body) VALUES(?,?,?)',(rid,path,body))
        catalog.remove_orphans(db,name,sha)
        memory.refresh(db,name,sha)
        if guard:
            guard()
        elif db.execute('SELECT 1 FROM follow_head WHERE project=?',(name,)).fetchone():
            if sha!=git(root,'rev-parse','--verify','HEAD'):
                raise ValueError('Отключите follow перед закреплением исторического SHA')
        db.execute('INSERT OR REPLACE INTO projects VALUES(?,?,?)',(name,str(root),sha))
        if initialize is not None:
            initialize()
    return dict(project=name,sha=sha,files=count,reindexed=len(changed))
