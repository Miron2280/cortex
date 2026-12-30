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
VERSION = 8


def discard(db, fid):
    for table in ('parsed','symbols','refs','clones','cx_edges','cx_analysis'):
        db.execute(f'DELETE FROM {table} WHERE fid=?',(fid,))


def update(db,fid,path,raw,pack=None):
    from cortex.universal.store import index_file
    return index_file(db,fid,path,raw,pack)


def neighbors(db,project,definition,direction):
    fid,path,symbol,start=map(definition.get,('fid','path','symbol','start'))
    from cortex.index.context_rank import target_keys
    from cortex.universal.links import family
    keys=target_keys(path)
    has_analysis=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cx_analysis'").fetchone()
    lang=has_analysis and db.execute('SELECT language FROM cx_analysis WHERE fid=?',(fid,)).fetchone()
    if lang:
        join='JOIN cx_analysis a ON a.fid=f.rowid'
        match='a.language IN (?,?)'
        langs=family(lang[0])
    else:
        # Read-only desktop snapshots can predate the table or its first rebuild.
        # Only the three legacy syntax parsers emitted bound references.
        join=''
        match='(f.path GLOB ? OR f.path GLOB ?)'
        if path.endswith('.py'):
            langs=('*.py','*.py')
        elif path.endswith(('.ts','.tsx')):
            langs=('*.ts','*.tsx')
        else:
            langs=(None,None)
    params=','.join('?'*len(keys))
    incoming=db.execute(f"""SELECT f.path,r.line,r.owner,r.relation,f.kind
        FROM refs r JOIN files f ON f.rowid=r.fid {join}
        WHERE r.target IN ({params}) AND r.symbol=? AND f.project=? AND {match}
        ORDER BY f.path,r.line LIMIT 9""",(*keys,symbol,project,*langs))
    outgoing=db.execute(f"""SELECT DISTINCT r.line,r.relation,f.path,s.symbol,s.start
        FROM refs r JOIN files f ON f.project=? AND f.path IN
        (r.target,r.target||'.ts',r.target||'.tsx',CASE WHEN r.target LIKE '%.py' THEN substr(r.target,1,length(r.target)-3)||'/__init__.py' END)
        JOIN symbols s ON s.fid=f.rowid AND s.symbol=r.symbol {join}
        WHERE r.fid=? AND r.first=? AND r.owner=? AND {match} ORDER BY r.line,f.path LIMIT 9""",
        (project,fid,start,symbol,*langs))
    for label,rows in [('incoming',incoming),('outgoing',outgoing)]:
        if direction not in ('both',label):
            continue
        results=[dict(r) for r in rows]
        for result in results:
            if result['relation']=='candidate':
                result['status']='INFERRED'
        definition[label]=results[:8]
        if len(results)>8:
            definition[label+'_more']=True
    if lang:
        from cortex.universal.links import enrich
        enrich(db,project,definition,direction)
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
