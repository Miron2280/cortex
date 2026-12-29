"""Статическая карта: идентичность узла включает файл и строку определения."""
from collections import Counter, defaultdict
from pathlib import PurePosixPath
import re

from cortex.index import footprints
from cortex.quality.quality import blobs
from cortex.index.store import clean, PRIVATE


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
            if len(self.nodes)>=150000:
                raise ValueError('Карта слишком велика для локального просмотра')
            self.ids[key]=len(self.nodes)
            self.nodes.append(dict(kind=kind,name=name,path=path,line=line))
        return self.ids[key]

    def link(self,a,b,role,line=0):
        if len(self.edges)>=400000:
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


def build(db,p):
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
    for path,line,target,symbol,kind in db.execute('SELECT f.path,r.line,r.target,r.symbol,r.relation '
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
            a.link(a.owner(path,line),next(iter(matches)),kind,line)
        else:
            a.issues['ambiguous' if matches else 'unresolved']+=1
    # Docs отфильтрованы и сокращены для вывода. Разбор ведём в памяти по полному Git-объекту.
    objects=[(path,oid) for path,oid in db.execute('SELECT path,oid FROM files WHERE project=? ORDER BY path',name)
             if path in a.paths and path.endswith(('.py','.ts','.tsx','.js','.jsx','.sql'))]
    for (path,_),raw in zip(objects,blobs(p['root'],[oid for _,oid in objects]),strict=True):
        a.contracts(path,raw.decode('utf-8','replace'))
    from cortex.universal.links import depth
    coverage=depth(db,p)
    return dict(nodes=a.nodes,edges=sorted(a.edges),issues=dict(a.issues),coverage=coverage,
                counts=dict(Counter(n['kind'] for n in a.nodes)),basis='Индекс Git. Модуль по каталогу, связи по синтаксису.')
