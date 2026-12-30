"""Выбирает источник и собирает только координаты. Тексты файлов не попадают в инструкцию."""
from pathlib import Path
import re
import subprocess
from cortex.visualization.atlas import permitted
from cortex.agents.continuity import digest
from cortex.index.store import git


def clean_path(path):
    return permitted(path) and re.fullmatch(r'[\w./-]{1,178}',path) and '..' not in Path(path).parts


def exact(p,names):
    # Поиск в конкретном коммите. Игнорируем бинарные файлы и текст совпадений.
    if not names:
        return []
    pattern=r'(^|[[:space:]])(def|function|class|const|type|interface)[[:space:]]+('+'|'.join(names)+r')([^[:alnum:]_]|$)'
    try:
        rows=git(p['root'],'grep','--no-color','-nI','-E',pattern,p['sha'],'--').splitlines()
    except (OSError,subprocess.SubprocessError):
        return []
    matches=[]
    for row in rows:
        bits=row.split(':',3)
        if len(bits)==4 and clean_path(bits[1]) and bits[2].isdecimal():
            matches.append(f'{bits[1]}:{bits[2]}')
            if len(matches)==5:
                break
    return matches


def shortlist(db,p,names,route):
    from cortex.index.graph import impact
    selected=[]
    for term in names:
        found=impact(db,p,term,direction='incoming')
        for record in found.get('definitions',found.get('candidates',[])):
            if clean_path(record['path']):
                selected.append(f"{record['path']}:{record['start']}")
            if route=='graph':
                for r in record.get('incoming',[]):
                    if clean_path(r['path']):
                        selected.append(f"{r['path']}:{r['line']}")
        if len(selected)>=6:
            break
    return list(dict.fromkeys(selected))[:6]


def shared(db,p,team,thread):
    found=[]
    rows=db.execute("""SELECT DISTINCT a.artifact FROM cx_action a JOIN cx_turn t USING(project,thread,turn)
        WHERE t.project=? AND t.team=? AND t.sha=? AND t.thread!=? AND a.tool='read_file'
        AND a.state='ok' AND a.fingerprint!='' AND a.created>=unixepoch()-1800 LIMIT 8""",
        (p['name'],team,p['sha'],thread)).fetchall()
    if rows:
        keys={r[0] for r in rows}
        for (path,) in db.execute('SELECT path FROM files WHERE project=? ORDER BY path LIMIT 25000',(p['name'],)):
            if digest(path) in keys and clean_path(path):
                found.append(path)
                if len(found)==4:
                    break
    return found


def budget_text(db,p,cfg,route,numbers,title):
    text=f"Маршрут: {title}. Бюджет входа и выхода {numbers['used']}/{cfg['cap']}. "
    if numbers['measured']!=numbers['calls']:
        text+='Есть неполные измерения. '
    from cortex.agents.telemetry import estimate
    forecast=estimate(db,p['name'],route)
    text+=f"Новых исполнителей за задачу не более {cfg['workers']}. "
    if 'primary' in forecast:
        text+=f"Ориентир на ход по истории: {forecast['primary']}. "
    if forecast.get('child',0)>=forecast.get('primary',10**12):
        text+='По истории помощник не дешевле основного хода. Предпочти локальное решение. '
    if numbers['used']>=cfg['cap']:
        text+='Бюджет исчерпан. Заверши проверки без новой делегации. '
    return text


def prompt(db,p,cfg,team,thread,data,numbers):
    from cortex.workflow.knowledge import related
    route=data['route']
    terms=[n for n in data.get('names',[])[:12] if permitted(n) and re.fullmatch(r'[^\W\d][\w]{1,63}',n)]
    terms=[t for t in terms if db.execute('SELECT 1 FROM symbols s JOIN files f ON s.fid=f.rowid '
           'WHERE f.project=? AND s.symbol=? LIMIT 1',(p['name'],t)).fetchone()][:4]
    refs=exact(p,terms) if route=='git' else []
    if not refs:
        refs=shortlist(db,p,terms,route)
        if refs and route=='git':
            route='packet'
    title={'graph':'граф связей Cortex (статические кандидаты, не факт исполнения)',
           'packet':'единая выборка Cortex','git':'точечный Git'}[route]
    text=budget_text(db,p,cfg,route,numbers,title)
    from cortex.business import memory
    labels=' '.join(k for k in data.get('names',[])[:12] if isinstance(k,str) and permitted(k))
    if labels:
        cards=memory.hints(db,p,question=labels)
        if cards:
            pairs=', '.join(c['concept']+'/'+c['scope'] for c in cards[:3])
            text+='Черновики business_cards: '+pairs+'. Сверь исходники и business_external до правки; это не эталоны. '

    if refs:
        text+='Начни с read_file по координатам: '+', '.join(refs)+'. Не ищи известный путь повторно. Проверь актуальный код перед изменением. '
    peers=shared(db,p,team,thread)
    if peers:
        text+='Другая ветка уже читала: '+', '.join(peers)+'. Не дублируй поиск; при необходимости проверь сам. '
    hints=related(db,p,cfg['task'],terms)
    if hints:
        text+='Похожие проверенные решения: '+', '.join(x['task']+'@'+x['sha'][:10] for x in hints)+'. Смотри workbench memory.'
    return text
