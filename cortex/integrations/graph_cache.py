"""Необязательный локальный импорт координат Graphify. Без обращений к моделям."""
import argparse
import os
import re
import sqlite3
import tempfile
from pathlib import Path
from contextlib import closing


def location(record,allowed):
    path=record.get('source_file')
    line=re.fullmatch(r'L([1-9]\d{0,6})',str(record.get('source_location')))
    if path in allowed and line and record.get('_origin')=='ast':
        return path,int(line[1])
    return None


def coordinates(data,allowed):
    ids={}
    for node in data['nodes']:
        label=node.get('label','').removesuffix('()')
        pos=location(node,allowed)
        if pos and re.fullmatch(r'[A-Za-z_]\w{2,55}',label) and node.get('_callable'):
            ids[node['id']]=(label,*pos)
    for edge in data['edges']:
        pos=location(edge,allowed)
        target=ids.get(edge.get('target'))
        if pos and target and edge.get('relation')=='calls' and edge.get('confidence')=='EXTRACTED':
            yield (*target,*pos)


def confirm(db,name,expected):
    from cortex.index.store import git,project
    p=project(db,name)
    folder=Path(p['root'])
    if (p['sha']!=expected or folder.resolve()!=folder or git(folder,'rev-parse','HEAD')!=expected
            or git(folder,'status','--porcelain','--untracked-files=no')):
        raise ValueError('Требуется чистая версия проекта на указанном SHA')
    return folder


def build(db,name,expected):
    from importlib import import_module
    extract=import_module('graphify.extract').extract
    from cortex.agents.routing import clean_path
    root=confirm(db,name,expected)
    allowed={r[0] for r in db.execute('SELECT path FROM files WHERE project=?',(name,))
             if clean_path(r[0]) and r[0].endswith(('.py','.ts','.tsx','.js','.jsx'))}
    if not 1<=len(allowed)<=20000:
        raise ValueError('Нужно от 1 до 20 000 файлов')
    paths=[root/path for path in sorted(allowed)]
    if any(f.resolve()!=f or not f.is_file() or f.stat().st_nlink!=1 for f in paths):
        raise ValueError('Состав снимка изменился')
    with tempfile.TemporaryDirectory() as folder:
        data=extract(paths,cache_root=Path(folder),root=root,max_workers=1)
    if data.get('input_tokens') or data.get('output_tokens') or data.get('failed_sources'):
        raise ValueError('Неполная или нелокальная выборка')
    refs=set(coordinates(data,allowed))
    with db:
        db.execute('BEGIN IMMEDIATE')
        if confirm(db,name,expected)!=root:
            raise ValueError('Изменился путь')
        db.execute('DELETE FROM cx_graph WHERE project=?',(name,))
        db.executemany('INSERT INTO cx_graph VALUES(?,?,?,?,?,?,?)',((name,expected,*r)for r in refs))
    return dict(files=len(paths),edges=len(refs),skipped=len(data.get('skipped_sources',[])))


if __name__=='__main__':
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project')
    parser.add_argument('expected_sha')
    parser.add_argument('--data',type=Path,default=Path(os.environ['LOCALAPPDATA'])/'DevSystem')
    args=parser.parse_args()
    with closing(sqlite3.connect((args.data/'local.db').resolve().as_uri()+'?mode=rw',uri=True)) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA trusted_schema=OFF')
        print(build(db,args.project,args.expected_sha))
