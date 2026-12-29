"""Ограниченная правка исходного снимка. Не записывает файлы проекта и не исполняет их."""
import difflib
import hashlib
import json
import os
import re

from cortex.quality.metrics import measure, warnings
from cortex.quality.quality import blobs
from cortex.index.store import clean, git, PRIVATE
from cortex.workflow.tasks import require


def digest(value):
    return hashlib.sha256(value.encode('utf8')).hexdigest()


def safe_path(path):
    require(isinstance(path,str) and re.fullmatch(r'[\w-]+(?:[./][\w-]+)*\.(?:py|ts|tsx|md)',path)
            and not PRIVATE.search(path) and len(path)<=220 and clean(path)==path
            and not any(getattr(os.path,'isreserved',lambda s:False)(part) for part in path.split('/')),
            'Недопустимый путь к исходнику')
    return path


def sources(db,p,paths,tests,windows=None):
    require(isinstance(paths,list) and 1<=len(paths)<=8 and isinstance(tests,list) and len(tests)<=8,
            'Нужны 1–8 исходников и до 8 защищённых тестов')
    all_paths=paths+tests
    require(len({safe_path(k).casefold() for k in all_paths})==len(all_paths),'Пути пересекаются')
    ids=[]
    for path in all_paths:
        row=db.execute('SELECT oid,kind FROM files WHERE project=? AND path=?',(p['name'],path)).fetchone()
        require(row and (row['kind']=='test')==(path in tests),'Нет пути или тест указан как изменяемый файл')
        ids.append(row['oid'])
    files={}
    for path,raw in zip(all_paths,list(blobs(p['root'],ids)),strict=True):
        text=raw.decode('utf8')
        require(text and text.endswith('\n') and '\r' not in text and '\x00' not in text
                and clean(text)==text and '[скрыто]' not in text,'Нужен безопасный UTF-8 исходник с LF: '+path)
        files[path]=text
    excerpts(files,windows)
    return files


def split(text,bounds):
    if bounds is None:
        return '',text,''
    lines=text.splitlines(True)
    require(isinstance(bounds,list) and len(bounds)==2 and all(type(x) is int for x in bounds)
            and 1<=bounds[0]<=bounds[1]<=len(lines),'Нужен существующий диапазон строк [начало,конец]')
    a,b=bounds[0]-1,bounds[1]
    return ''.join(lines[:a]),''.join(lines[a:b]),''.join(lines[b:])


def excerpts(files,windows=None):
    windows={} if windows is None else windows
    require(isinstance(windows,dict) and set(windows)<=set(files) and all(windows.values()),'Неверные окна чтения')
    selected={k:split(v,windows.get(k))[1] for k,v in files.items()}
    require(sum(map(len,selected.values()))<=36000,'Сократите пакет до 36 000 символов через windows')
    return selected


def build(original,allowed,edits,windows=None,*,include_source=False,policy=None):
    require(isinstance(edits,list) and 1<=len(edits)<=32,'Нужны 1–32 адресных замены')
    files=excerpts(original,windows)
    for item in edits:
        require(isinstance(item,dict) and set(item)=={'path','old','new'}
                and all(isinstance(x,str) for x in item.values()),'Неверный формат замены')
        path,old,new=item['path'],item['old'],item['new']
        require(path in allowed and path in files,'Нельзя менять этот файл')
        require(old and old!=new and files[path].count(old)==1,'Вставьте уникальный исходный фрагмент целиком')
        require(len(new)<=12000 and clean(new)==new and not any(ord(c)<32 and c not in '\t\n' for c in new),
                'Недопустимое содержимое замены')
        files[path]=files[path].replace(old,new,1)
    proposed={}
    delta=[]
    hashes={}
    for path in sorted(allowed):
        before=original[path]
        left,_,right=split(before,(windows or {}).get(path))
        after=left+files[path]+right
        if before==after:
            continue
        require(after.strip() and after.endswith('\n') and clean(after)==after,'Пустой файл, секрет либо нет LF')
        if path.endswith(('.py','.ts','.tsx')):
            old_metrics=measure(path,before.encode())
            new_metrics=measure(path,after.encode())
            require(not new_metrics['partial'],'Ошибка разбора: '+path)
            flags=list(warnings(old_metrics,new_metrics,policy))
            require(not flags,'Устраните предупреждения '+path+': '+','.join(str(x['rule']) for x in flags[:4]))
            if path.endswith('.py'):
                try:
                    compile(after,path,'exec',dont_inherit=True)
                except SyntaxError as exc:
                    raise ValueError(f'Ошибка Python {path}:{exc.lineno}') from None
        hashes[path]=digest(after)
        proposed[path]=after
        delta.extend(difflib.unified_diff(before.splitlines(True),after.splitlines(True),'a/'+path,'b/'+path))
    patch=''.join(delta)
    require(hashes and len(patch)<=24000,'Пустая или слишком большая правка')
    result=dict(diff=patch,hashes=hashes,checksum=digest(patch))
    if include_source:
        result['proposed']=proposed
    return result


def check_commit(p,base,hashes):
    root,head=p['root'],p['sha']
    require(head!=base and git(root,'rev-parse',head+'^')==base,'Нужен коммит поверх согласованной базы')
    require(len(git(root,'rev-list','--parents','-1',head).split())==2,'Merge не является кандидатом')
    changed=git(root,'diff','--no-ext-diff','--no-textconv','--no-renames','--name-only','-z',base,head,'--')
    require(set(changed.rstrip('\0').split('\0'))==set(hashes),'Состав коммита не совпадает с кандидатом')
    for path,expected in hashes.items():
        old=git(root,'ls-tree','-z',base,'--',path).split()
        current=git(root,'ls-tree','-z',head,'--',path).split()
        require(old[:2]==current[:2] and current[0] in ('100644','100755'),'Изменён тип или режим файла')
        data=list(blobs(root,[current[2]]))[0]
        require(hashlib.sha256(data).hexdigest()==expected,'Изменилось содержимое '+path)


def decode(text):
    if text.startswith('```') and text.endswith('```'):
        text=text.partition('\n')[2][:-3]
    try:
        parsed=json.loads(text)
    except (ValueError,TypeError):
        raise ValueError('Ожидался JSON без пояснений') from None
    require(isinstance(parsed,dict),'Нужен JSON-объект')
    return parsed
