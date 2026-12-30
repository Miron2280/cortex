"""Статическая карта: идентичность узла включает файл и строку определения."""
from collections import Counter, defaultdict
from pathlib import PurePosixPath
import re

from cortex.index import footprints
from cortex.quality.quality import blobs
from cortex.index.store import clean, PRIVATE

MAX_NODES = 150000
MAX_EDGES = 400000
MAX_CONCEPTS = 256
MAX_BUSINESS_EDGES = 4096
BUSINESS_STATES = {
    'OBSERVED': 'Обнаружено',
    'REVIEW': 'Нужна проверка',
    'CONFLICT': 'Конфликт вариантов',
    'APPROVED': 'Согласовано',
    'EXCEPTION': 'Согласованное исключение',
    'REGRESSION': 'Регрессия',
    'INCOMPLETE': 'Недостаточно данных',
    'UNKNOWN': 'Статус неизвестен',
}


def permitted(value):
    return (isinstance(value,str) and bool(value) and len(value)<=320 and clean(value)==value
            and not PRIVATE.search(value) and not re.search(r'[\x00-\x1f\u202a-\u202e\u2066-\u2069]',value))


def unit(path):
    parts=PurePosixPath(path).parts
    if len(parts)<2:
        return 'Корень'
    if len(parts)>3 and parts[:3]==('frontend','src','features'):
        return '/'.join(parts[:4])
    if len(parts)>2 and parts[0] in ('src','services','apps','packages','tests'):
        return '/'.join(parts[:3 if len(parts)>3 and parts[1]=='domains' else 2])
    return parts[0]


def endpoints(path,body,issues):
    if path.endswith('.py'):
        return footprints.python_items(body,issues)
    if path.endswith('.sql'):
        return footprints.sql(body,1,issues)
    if path.endswith(('.js','.jsx','.ts','.tsx')):
        return footprints.js_items(path,body,issues)
    return ()


class Atlas:
    def __init__(self):
        self.nodes=[]
        self.ids={}
        self.edges=set()
        self.issues=Counter()
        self.defs=defaultdict(list)
        self.calls=defaultdict(set)
        self.paths={}

    def node(self,kind,name,path='',line=0):
        key=(kind,name,path,line)
        if key not in self.ids:
            if len(self.nodes)>=MAX_NODES:
                raise ValueError('Карта слишком велика для локального просмотра')
            self.ids[key]=len(self.nodes)
            self.nodes.append(dict(kind=kind,name=name,path=path,line=line))
        return self.ids[key]

    def link(self,a,b,role,line=0):
        if len(self.edges)>=MAX_EDGES:
            raise ValueError('Превышено ограничение связей')
        self.edges.add((a,b,role,line))

    def add_file(self,path,kind):
        fid=self.node('test' if kind=='test' else 'file',path.split('/')[-1],path)
        self.paths[path]=fid
        self.link(self.node('module',unit(path)),fid,'contains')

    def define(self,path,name,line,stop):
        ident=self.node('symbol',name,path,line)
        self.defs[path].append((line,stop,ident))
        self.calls[path,name].add(ident)
        if path.endswith(('.ts','.tsx')):
            self.calls[path.rsplit('.',1)[0],name].add(ident)
        if path.endswith('/__init__.py'):
            self.calls[path.removesuffix('/__init__.py')+'.py',name].add(ident)
        self.link(self.paths[path],ident,'defines',line)

    def owner(self,path,line):
        return max((x for x in self.defs[path] if x[0]<=line<=x[1]),default=(0,0,self.paths[path]))[2]

    def contracts(self,path,body):
        if '\ufffd' in body:
            self.issues['encoding']+=1
        try:
            for point in endpoints(path,body,self.issues):
                k=point['kind']
                label=str(point['table']) if k=='sql' else f"{point['method']} {point['route']}"
                if not permitted(label):
                    continue
                at=int(point['line'])
                self.link(self.owner(path,at),self.node(k,label),point['role'],at)
        except (ValueError,RecursionError,SyntaxError,UnicodeError):
            self.issues['parse_failure']+=1


def _business_label(value):
    from cortex.business.catalog import identifier
    return permitted(value) and identifier(value)


def _business_source(atlas,source):
    if not isinstance(source,dict):
        return None
    path,line,name=map(source.get,('path','line','name'))
    if not (isinstance(path,str) and path in atlas.paths and type(line) is int and 1<=line<=2**31
            and isinstance(name,str) and _business_label(name)):
        return None
    return atlas.owner(path,line),'source:'+name,line


def _business_counts(item):
    def count(value):
        return value if type(value) is int and 0<=value<=2**31 else None

    counts={key:count(item.get(key)) for key in ('variations','compared','different','flips')}
    for key in ('different','flips'):
        if counts['compared'] is None or (counts[key] or 0)>counts['compared']:
            counts[key]=None
    return counts


def _business_graph(atlas,rows):
    # Desktop проверяет типы узлов cortex-map-1. Только HTML добавляет этот слой
    # к основной карте; номера узлов относятся к объединённому списку.
    nodes,edges=[],[]
    states,seen={},set()
    items=rows['items']
    limited=bool(rows.get('limited')) or len(items)>MAX_CONCEPTS
    budget=min(MAX_BUSINESS_EDGES,MAX_EDGES-len(atlas.edges))
    for item in items[:MAX_CONCEPTS]:
        if not isinstance(item,dict) or not isinstance(item.get('sources'),list):
            limited=True
            continue
        name,scope,status=map(item.get,('concept','scope','status'))
        if not _business_label(name) or not _business_label(scope) or (name,scope) in seen:
            limited=True
            continue
        if not isinstance(status,str) or status not in BUSINESS_STATES:
            status='UNKNOWN'
        ident=len(atlas.nodes)+len(nodes)
        room=budget-len(edges)-1  # Оставить связь со статусом даже при усечении.
        if room<1 or ident+1+(status not in states)>MAX_NODES:
            limited=True
            break
        candidates=[_business_source(atlas,s) for s in item['sources'][:room]]
        sources={s for s in candidates if s is not None}
        limited=limited or None in candidates or len(item['sources'])>room
        if not sources:
            limited=True
            continue
        seen.add((name,scope))
        nodes.append(dict(kind='concept',name=name,scope=scope,path='',line=0,status=status,**_business_counts(item)))
        if status not in states:
            states[status]=ident+1
            nodes.append(dict(kind='business_status',name=BUSINESS_STATES[status],path='',line=0,status=status))
        edges.extend((src,ident,role,line) for src,role,line in sorted(sources))
        edges.append((ident,states[status],'status',0))
    return dict(nodes=nodes,edges=edges,limited=limited)


def build(db,p) -> dict:
    from cortex.business.registry import atlas_rows
    from cortex.universal.links import family
    from cortex.universal.registry import language
    a=Atlas()
    name=(p['name'],)
    for path,kind in db.execute('SELECT path,kind FROM files WHERE project=? ORDER BY path',name):
        if permitted(path):
            a.add_file(path,kind)
    for path,key,line,stop in db.execute('SELECT f.path,s.symbol,s.start,s.stop FROM files f JOIN symbols s '
            'ON s.fid=f.rowid WHERE f.project=? ORDER BY f.path,s.start,s.symbol',name):
        if path in a.paths and permitted(key):
            a.define(path,key,line,stop)
    for path,line,target,symbol,kind,owner,first in db.execute('SELECT f.path,r.line,r.target,r.symbol,r.relation,r.owner,r.first '
            'FROM refs r JOIN files f ON f.rowid=r.fid WHERE f.project=?',name):
        if path not in a.paths:
            continue
        if not target:
            # Never guess an identity from a global name in the static graph.
            a.issues['name_only']+=1
            continue
        langs=family(language(path))
        matches={i for i in a.calls.get((target,symbol),set()) if language(a.nodes[i]['path']) in langs}
        if len(matches)==1:
            # A row may contain several definitions or a module-level invocation after a definition.
            source = (a.paths[path] if (owner, first) == ('<module>', 0)
                      else a.ids.get(('symbol', owner, path, first)))
            if source is None:
                a.issues['unresolved'] += 1
                continue
            a.link(source,next(iter(matches)),kind,line)
        else:
            a.issues['ambiguous' if matches else 'unresolved']+=1
    # Docs отфильтрованы и сокращены для вывода. Разбор ведём в памяти по полному Git-объекту.
    objects=[(path,oid) for path,oid in db.execute('SELECT path,oid FROM files WHERE project=? ORDER BY path',name)
             if path in a.paths and path.endswith(('.py','.ts','.tsx','.js','.jsx','.sql'))]
    for (path,_),raw in zip(objects,blobs(p['root'],[oid for _,oid in objects]),strict=True):
        a.contracts(path,raw.decode('utf-8','replace'))
    from cortex.universal.links import depth
    coverage=depth(db,p)
    graph=dict(nodes=a.nodes,edges=sorted(a.edges),issues=dict(a.issues),coverage=coverage,
               counts=dict(Counter(n['kind'] for n in a.nodes)),basis='Индекс Git. Модуль по каталогу, связи по синтаксису.')
    rows=atlas_rows(db,p)
    if rows['items']:
        graph['business']=_business_graph(a,rows)
    return graph
