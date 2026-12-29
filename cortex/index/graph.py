"""Синтаксический граф. Связи разрешаются по текущему снимку проекта при чтении."""
import re

SCHEMA = """
CREATE TABLE IF NOT EXISTS parsed(fid INTEGER PRIMARY KEY, version INTEGER, partial INTEGER);
CREATE TABLE IF NOT EXISTS symbols(fid INTEGER, symbol TEXT, start INTEGER, stop INTEGER);
CREATE INDEX IF NOT EXISTS by_symbol ON symbols(symbol,fid);
CREATE INDEX IF NOT EXISTS by_file ON symbols(fid);
CREATE TABLE IF NOT EXISTS refs(fid INTEGER, owner TEXT, first INTEGER, line INTEGER,
    relation TEXT, target TEXT, symbol TEXT);
CREATE INDEX IF NOT EXISTS by_source ON refs(fid,first);
CREATE INDEX IF NOT EXISTS by_target ON refs(target,symbol);
"""
SCHEMA += """
CREATE TABLE IF NOT EXISTS clones(fid INTEGER, symbol TEXT, line INTEGER, digest TEXT);
CREATE INDEX IF NOT EXISTS by_hash ON clones(digest);
CREATE INDEX IF NOT EXISTS clone_file ON clones(fid);
"""
VERSION = 3


def discard(db, fid):
    for table in ('parsed','symbols','refs','clones'):
        db.execute(f'DELETE FROM {table} WHERE fid=?',(fid,))


def update(db,fid,path,raw):
    from cortex.index.symbols import GRAMMARS,parse
    if path.rsplit('.',1)[-1] not in GRAMMARS:
        return
    defs,refs,partial=parse(path,raw)
    if path.endswith('.py'):
        from cortex.quality.metrics import fingerprints
        clones,failed=fingerprints(raw)
        partial=partial or failed
        db.executemany('INSERT INTO clones VALUES(?,?,?,?)',[(fid,*c) for c in clones])
    db.executemany('INSERT INTO symbols VALUES(?,?,?,?)',[(fid,*s) for s in defs])
    db.executemany('INSERT INTO refs VALUES(?,?,?,?,?,?,?)',[(fid,*r) for r in refs])
    db.execute('INSERT INTO parsed VALUES(?,?,?)',(fid,VERSION,int(partial)))


def neighbors(db,project,definition,direction):
    fid,path,symbol,start=map(definition.get,('fid','path','symbol','start'))
    keys=[path]
    if path.endswith(('.tsx','.ts')):
        keys.append(path.rsplit('.',1)[0])
    if path.endswith('/__init__.py'):
        keys.append(path[:-len('/__init__.py')]+'.py')
    params=','.join('?'*len(keys))
    incoming=db.execute(f"""SELECT f.path,r.line,r.owner,r.relation,f.kind
        FROM refs r JOIN files f ON f.rowid=r.fid
        WHERE r.target IN ({params}) AND r.symbol=? AND f.project=?
        ORDER BY f.path,r.line LIMIT 9""",(*keys,symbol,project))
    outgoing=db.execute("""SELECT DISTINCT r.line,r.relation,f.path,s.symbol,s.start
        FROM refs r JOIN files f ON f.project=? AND f.path IN
        (r.target,r.target||'.ts',r.target||'.tsx',CASE WHEN r.target LIKE '%.py' THEN substr(r.target,1,length(r.target)-3)||'/__init__.py' END)
        JOIN symbols s ON s.fid=f.rowid AND s.symbol=r.symbol
        WHERE r.fid=? AND r.first=? AND r.owner=? ORDER BY r.line,f.path LIMIT 9""",
        (project,fid,start,symbol))
    for label,rows in [('incoming',incoming),('outgoing',outgoing)]:
        if direction not in ('both',label):
            continue
        results=[dict(r) for r in rows]
        definition[label]=results[:8]
        if len(results)>8:
            definition[label+'_more']=True
    definition.pop('fid')
    return definition


def impact(db,p,symbol,path='',direction='both') -> dict:
    if direction not in ('both','incoming','outgoing'):
        raise ValueError('Укажите incoming, outgoing или both')
    if not re.fullmatch(r'[\w$]{1,120}',symbol):
        raise ValueError('Укажите одно точное имя')
    rows=db.execute("""SELECT f.rowid fid,f.path,s.symbol,s.start,s.stop,g.partial
        FROM symbols s JOIN files f ON f.rowid=s.fid JOIN parsed g ON g.fid=s.fid
        WHERE f.project=? AND s.symbol=? AND (?='' OR f.path=?)
        ORDER BY f.path,s.start LIMIT 9""",(p['name'],symbol,path,path)).fetchall()
    if path and not rows:
        raise ValueError('Нет такого определения по указанному пути')
    defs=[dict(row) for row in rows[:8]]
    if len(rows)>1 and not path or len(rows)>2:
        for item in defs:
            item.pop('fid')
        return dict(candidates=defs,more=len(rows)>8,hint='Уточните путь к определению')
    return dict(basis='syntax candidates, not runtime',
                definitions=[neighbors(db,p['name'],d,direction) for d in defs])
