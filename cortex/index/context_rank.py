"""Точные цели из индекса. Текстовое совпадение не доказывает связь с определением."""
import re
from pathlib import PurePosixPath

from cortex.index.graph import neighbors
from cortex.index.store import EXT, PRIVATE
from cortex.universal.links import family
from cortex.universal.registry import language


FILE=re.compile(r'(?<![\w./-])([\w@./$+-]+\.(?:'+'|'.join(map(re.escape,sorted(EXT)))+r'))(?![\w/-])(?::(\d{1,7}))?')
NAME=re.compile(r'(?<![\w$])[^\W\d][\w$]{0,119}(?![\w$])|\$[\w$]{1,119}')


def paths_for(db,project,requested):
    # Имя в корне точнее совпадения последнего компонента. Указанный каталог не отбрасываем.
    for path in requested:
        row=db.execute('SELECT path,kind FROM files WHERE project=? AND path=?',
                       (project,path.removeprefix('./'))).fetchone()
        if row:
            yield dict(row)
        elif '/' not in path:
            for row in db.execute('SELECT path,kind FROM files WHERE project=? AND substr(path,-?)=? '
                                  'ORDER BY path',(project,len(path)+1,'/'+path)):
                yield dict(row)


def identifier_candidates(text,requested):
    rest=FILE.sub(' ',text)
    names=list(dict.fromkeys(NAME.findall(rest)))
    specific=[]
    if requested or not NAME.fullmatch(rest.strip()):
        names=[n for n in names if (n.isascii() or requested) and n.lower() not in
               ('in','of','for','the','and','def','from','file','в','из','и','файл','покажи','найди')]
        # В описании приоритет у явного идентификатора, не у соседних глаголов.
        specific=[n for n in names if '_' in n or '$' in n or re.search('[a-z][A-Z]',n)
                  or '`'+n+'`' in text or n+'(' in text]
        if not requested and not specific and '-' in text:
            return None,[]
        names=specific or names
    return names,specific


def matching_symbols(db,p,names,files,line):
    args=[p['name']]
    clause=''
    if names:
        clause=' AND s.symbol IN ('+','.join('?'*len(names))+')'
        args.extend(names)
    if files:
        clause+=' AND f.path IN ('+','.join('?'*len(files))+')'
        args.extend(f['path'] for f in files)
    if line:
        clause+=' AND s.start<=? AND s.stop>=?'
        args.extend((int(line),int(line)))
    rows=db.execute('SELECT f.rowid fid,f.path,s.symbol,s.start,s.stop,g.partial FROM symbols s '
                    'JOIN files f ON f.rowid=s.fid JOIN parsed g ON g.fid=s.fid '
                    'WHERE f.project=?'+clause+
                    ' ORDER BY f.path,s.start,s.symbol LIMIT 9',args).fetchall()
    return rows


def locate(db,p,task) -> dict | None:
    text=task.strip().replace('\\','/')
    requested=dict(FILE.findall(text))
    line=next(iter(requested.values())) if len(requested)==1 else ''
    files=list(paths_for(db,p['name'],requested))
    if requested and not files:
        return dict(gap='path_not_indexed')
    names,specific=identifier_candidates(text,requested)
    if names is None:
        return None
    fallback=dict(files=files[:4],more=len(files)>4,ambiguous_path=len(files)>1)
    if not names and not line:
        return fallback if requested else None
    rows=matching_symbols(db,p,names,files,line)
    if not rows:
        if requested:
            return dict(fallback,gap='symbol_not_in_path')
        if len(names)==1 and (specific or '_' in names[0]):
            return dict(term=names[0])
        return None
    if len(rows)>1:
        return dict(candidates=[dict(r) for r in rows[:8]],more=len(rows)>8)
    return dict(definitions=[neighbors(db,p['name'],dict(rows[0]),'both')])


def mentions(db,project,name,kind):
    # FTS разбивает next_action на два слова. Не выдавать next_action_old за тест цели.
    expr='"'+name.replace('"','""')+'"'
    match=re.compile(r'(?<![\w$])'+re.escape(name)+r'(?![\w$])')
    rows=db.execute('SELECT f.path,docs.body FROM docs JOIN files f ON f.rowid=docs.rowid '
                    'WHERE docs MATCH ? AND f.project=? AND f.kind=? ORDER BY f.path LIMIT 32',
                    (expr,project,kind))
    for path,body in rows:
        for number,line in enumerate(body.split('\n'),1):
            if match.search(line):
                yield dict(path=path,line=number,text=line.strip()[:140],via='text')
                break


def target_keys(path):
    keys=[path]
    if path.endswith(('.ts','.tsx')):
        keys.append(path.rsplit('.',1)[0])
    if path.endswith('/__init__.py'):
        keys.append(path[:-len('/__init__.py')]+'.py')
    return keys


def unresolved(db,project,item):
    # Не путать усечённый список соседей с неразрешённым импортом.
    if item.get('outgoing_more'):
        return []
    resolved={(e['line'],e['symbol'],path) for e in item['outgoing'] for path in target_keys(e['path'])}
    rows=db.execute('SELECT r.line,r.symbol,r.target FROM refs r JOIN files f ON f.rowid=r.fid '
                    'WHERE f.project=? AND f.path=? AND r.owner=? AND r.first=? '
                    'ORDER BY r.line,r.symbol,r.target',
                    (project,item['path'],item['symbol'],item['start']))
    return [dict(row) if not PRIVATE.search(row['target']) else dict(line=row['line'],target='[скрыто]')
            for row in rows if tuple(row) not in resolved]


def test_refs(db,project,item):
    # Отдельная выборка: первые восемь соседей могут оказаться только обычным кодом.
    def tests(path,name):
        keys=target_keys(path)
        return db.execute("SELECT f.path,min(r.line) FROM refs r JOIN files f ON f.rowid=r.fid "
                          "JOIN cx_analysis a ON a.fid=f.rowid WHERE f.project=? AND f.kind='test' "
                          "AND r.symbol=? AND a.language IN (?,?) AND r.target IN ("+
                          ','.join('?'*len(keys))+') GROUP BY f.path ORDER BY f.path LIMIT 5',
                          (project,name,*family(language(path)),*keys)).fetchall()
    direct=tests(item['path'],item['symbol'])
    if direct:
        for path,line in direct:
            yield dict(path=path,line=line,via='syntax')
        return
    # Один дополнительный шаг до теста вызывающей функции, не утверждение о покрытии.
    callers=dict.fromkeys((r['path'],r['owner']) for r in item['incoming']
                          if r['kind']=='code' and r['relation']=='call' and r['owner']!='<module>')
    for source,owner in callers:
        for path,line in tests(source,owner):
            yield dict(path=path,line=line,via='caller',through=f'{source}:{owner}')


def add_references(db,p,item,hits):
    from itertools import chain
    path,name=item['path'],item['symbol']
    for key in ('test','docs'):
        refs=test_refs(db,p['name'],item) if key=='test' else ()
        for row in chain(refs,mentions(db,p['name'],name,key)):
            if not any(other['path']==row['path'] for other in hits[key]):
                hits[key].append(row)
            if len(hits[key])>=4:
                break
    if not hits['test']:
        stem=PurePosixPath(path).stem
        for row in db.execute("SELECT path FROM files WHERE project=? AND kind='test' "
                              "AND instr(lower(path),lower(?))>0 ORDER BY path LIMIT 2",(p['name'],stem)):
            hits['test'].append(dict(path=row[0],related_by_filename=stem))


def targeted_hits(db,p,graph) -> dict:
    hits=dict(code=[],test=[],docs=[])
    if graph.get('term'):
        for kind in hits:
            hits[kind]=list(mentions(db,p['name'],graph['term'],kind))[:4]
        return hits
    for file in graph.get('files',[])[:4]:
        hits[file['kind']].append(dict(path=file['path'],via='path'))
    if not graph.get('definitions'):
        return hits
    item=graph['definitions'][0]
    path=item['path']
    kind,body=db.execute('SELECT f.kind,d.body FROM files f JOIN docs d ON f.rowid=d.rowid '
                         'WHERE f.project=? AND f.path=?',(p['name'],path)).fetchone()
    lines=body.split('\n')
    line=item['start']
    hit=dict(path=path,line=line,via='definition')
    if line<=len(lines):
        hit['text']=lines[line-1].strip()[:170]
    hits[kind].append(hit)
    add_references(db,p,item,hits)
    return hits


def reference_gaps(item,hits):
    if item['partial']:
        yield 'partial_parse'
    for key in ('incoming','outgoing'):
        if not item[key]:
            yield 'no_'+key+'_refs'
        if item.get(key+'_more'):
            yield key+'_truncated'
    if not (any(r.get('via')=='syntax' for r in hits['test']) or
            any(r['kind']=='test' for r in item['incoming'])):
        yield 'no_direct_test_ref'


def gaps(graph,hits):
    if graph.get('gap'):
        yield graph['gap']
    if graph.get('ambiguous_path'):
        yield 'ambiguous_path'
        return
    elif graph.get('candidates'):
        yield 'ambiguous_symbol'
        return
    elif not graph.get('definitions'):
        yield 'no_symbol_resolved'
        if graph.get('files') or graph.get('gap')=='path_not_indexed':
            return
    else:
        item=graph['definitions'][0]
        yield from reference_gaps(item,hits)
    for key in ('code','test','docs'):
        if not hits[key]:
            yield 'no_'+key+'_matches'
