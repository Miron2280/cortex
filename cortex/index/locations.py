"""Точные определения: один Git-срез для всех имён, без передачи исходного кода."""
import re
from cortex.visualization.atlas import permitted
from cortex.index.brief import workspace
from cortex.index.overlay import capture
from cortex.workflow.tasks import require


def changed_definitions(changes, keys):
    from cortex.index.symbols import GRAMMARS,parse
    from cortex.quality.metrics import fingerprints
    result={k:[] for k in keys}
    literals=[k.encode() for k in keys]
    for path,raw in changes.items():
        if not raw or path.rsplit('.',1)[-1] not in GRAMMARS or not permitted(path):
            continue
        # Имя берётся из текста узла. Отсутствие всех литералов исключает совпадение.
        if not any(k in raw for k in literals):
            continue
        defs,_,partial=parse(path,raw)
        if path.endswith('.py') and not partial:
            partial=fingerprints(raw)[1]
        for name,line,_ in defs:
            if name in result:
                result[name].append((path,line,partial))
    return result


def definitions(db,p,keys,changes):
    local=changed_definitions(changes,keys)
    paths=[]
    results={}
    more=[]
    for key in keys:
        rows=db.execute('SELECT f.path,s.start,g.partial FROM files f JOIN symbols s ON s.fid=f.rowid '
                        'JOIN parsed g ON g.fid=f.rowid WHERE f.project=? AND s.symbol=? '
                        'ORDER BY f.path,s.start',(p['name'],key))
        matches=list(local[key])
        kept=0
        for row in rows:
            if row[0] not in changes:
                matches.append(tuple(row))
                kept+=1
                if kept==9:
                    break
        found=[]
        results[key]=found
        for path,line,partial in sorted(matches)[:8]:
            if not permitted(path):
                continue
            if path not in paths:
                paths.append(path)
            item=[paths.index(path),line]
            if partial:
                item.append('partial')
            found.append(item)
        if len(found)<len(matches):
            more.append(key)
    return dict(paths=paths,definitions=results,limited=more)


def locate(db,p,names,expected_sha='') -> dict:
    require(isinstance(names,list) and 1<=len(names)<=16 and
            all(isinstance(s,str) and re.fullmatch(r'[^\W\d]\w{0,79}',s) and permitted(s) for s in names),
            'Передайте от 1 до 16 безопасных имён без путей и скобок')
    state=workspace(p)
    require(state.get('head')==p['sha'] and (not expected_sha or expected_sha==p['sha']),'Проверьте HEAD и снимок')
    keys=list(dict.fromkeys(names))
    if state['state']=='dirty':
        meta,changes=capture(p,False)
        require(meta['head']==p['sha'],'HEAD изменился')
        result=definitions(db,p,keys,changes)
        require(capture(p,False)[0]==meta,'Во время чтения изменились файлы')
        return dict(**result,overlay=meta['fingerprint'],skipped=meta['skipped'],untracked=meta['untracked_excluded'])
    require(state['state']=='matches','Не удалось подтвердить состояние проекта')
    result=definitions(db,p,keys,{})
    require(workspace(p)==state,'Во время чтения изменилась версия')
    return result
