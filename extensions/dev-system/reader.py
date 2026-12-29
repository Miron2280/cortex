"""Одно чтение в отдельном Python Dev System. На выходе нет текстов журнала."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

# Только cwd, установленный адаптером. Не root из реестра и не cwd чата.
if __name__ == '__main__':
    sys.path.append(os.getcwd())
    sys.path.append(str(Path(__file__).resolve().parent))
    from cortex.index import store

    def no_git(*args):
        # task_status проверяет дерево, а route иногда проверяет коммит кандидата.
        # Обе операции для этой проекции недоступны, даже если проект на диске.
        raise subprocess.SubprocessError('offline')

    store.git = no_git


STEPS = set('''confirm_scope closed clarify reconcile close research cancel_stale deadline_expired
recover run_authorized monitor inspect_patch test_candidate rework replan verify_items assign owner
bind_candidate bind_batch waiting_dependency dependency_failed ci deploy live'''.split())
STATES = set('''in_progress blocked awaiting_release awaiting_owner ready_to_close closed journal
queued running done cancelled failed expired stale_snapshot missing_meter budget_exhausted
accepted rejected interrupted error dependency_failed'''.split())
ID = re.compile(r'[\w-][\w.-]{0,46}')
PRIVATE = re.compile(r'(?i)token|passwd|private|api[_-]?key|bearer|authorization|'
                     r'(?:^|[_-])(?:sk[-_]|gh[pousr]_|glpat[-_]|github_pat_|xox[baprs]-|AKIA|eyJ)|[a-z0-9]{28}')
ITEM = re.compile(r'[RCFQBP][1-9][0-9]{0,5}')


def public(value):
    from cortex.index.store import PRIVATE as restricted
    return (isinstance(value, str) and ID.fullmatch(value) is not None
            and not restricted.search(value) and not PRIVATE.search(value))


def known(value, choices):
    return value if value in choices else None


def number(value):
    return value if type(value) is int and 0 <= value < 2**53 else None


def short_sha(value):
    return value[:10] if isinstance(value, str) and re.fullmatch(r'[a-f0-9]{40}(?:[a-f0-9]{24})?', value or '') else None


def project_for(db, cwd):
    # Сравнение компонентов пути без чтения файлов и обхода сетевых каталогов.
    if not os.path.isabs(cwd) or cwd.startswith(('\\\\', '//')):
        return None
    path = Path(os.path.normpath(cwd))
    found = []
    for row in db.execute('SELECT name, root, sha FROM projects'):
        root = Path(row['root'])
        if root.is_absolute() and path.is_relative_to(root):
            found.append((len(root.parts), row))
    if found:
        depth = max(n for n, _ in found)
        best = [row for n, row in found if n == depth]
        if len(best) == 1 and public(best[0]['name']):
            return dict(name=best[0]['name'], sha=best[0]['sha'], root='')
    return None


def context(db, cwd):
    from cortex.workflow import flow
    p = project_for(db, cwd)
    if not p:
        return {}
    line = f"Cortex: явно указывай project={p['name']}, индекс {short_sha(p['sha']) or '—'}. "
    # Не выбираем произвольно последнюю задачу, если в работе несколько.
    active = [r[0] for r in db.execute("""SELECT DISTINCT task FROM work WHERE project=?
        AND job='develop' AND state IN ('running','queued') LIMIT 2""", (p['name'],))]
    if not active:
        page: dict = flow.dashboard(db, p)
        if not page['more']:
            active = [i['task'] for i in page['items'] if i['status'] not in ('closed', 'journal')]
    if len(active) == 1 and public(active[0]):
        f = flow.route(db, p, active[0])
        version = number(f['version'])
        if version and f['status'] not in ('not_found', 'closed', 'journal') and f['next'] in STEPS:
            return {'context': line + f"workbench flow: task={active[0]}, v{version}, next={f['next']}. "
                    'Сверь SHA и текущую попытку. Не запускай второго исполнителя.'}
    return {'context': line + 'Для навигации: workbench inbox. Сверь SHA и выбери задачу по запросу.'}


def totals(rows, fields):
    result: dict[str, int | None] = dict.fromkeys(fields, 0)
    n = 0
    for payload, in rows:
        n += 1
        try:
            data = json.loads(payload or '{}')
        except (ValueError, TypeError):
            data = None
        for key in fields:
            value = number(data.get(key)) if isinstance(data, dict) else None
            prev = result[key]
            result[key] = number(prev + value) if prev is not None and value is not None else None
    return {'count': n, **(result if n else dict.fromkeys(fields))}


def costs(db, name, task=''):
    scope = (name, task, task)
    where = " WHERE project=? AND (?='' OR task=?)"
    closed = totals(db.execute("""SELECT CASE WHEN json_valid(totals) THEN json_extract(totals,'$.counters') END
        FROM periods""" + where, scope), ('input_tokens', 'output_tokens', 'cache_read_tokens',
                                          'cache_write_tokens', 'api_call_count'))
    children=totals(db.execute("""SELECT g.value FROM periods p JOIN json_each(
        CASE WHEN json_valid(p.totals) THEN json_extract(p.totals,'$.groups') END) g
        WHERE p.project=? AND (?='' OR p.task=?) AND g.key LIKE '%/subagent' AND g.type='object'""",scope),
        ('input_tokens','output_tokens','cache_read_tokens','cache_write_tokens','api_call_count'))
    opened = db.execute('SELECT count(*) FROM meters' + where, scope).fetchone()[0]
    direct = totals(db.execute("""SELECT CASE WHEN json_valid(report) THEN json_extract(report,'$.usage') END
        FROM rounds JOIN work ON work.id=rounds.job_id""" + where, scope), ('input_total', 'output', 'cached'))
    calls, chars = db.execute('SELECT count(*),sum(chars) FROM traffic' + where, scope).fetchone()
    from cortex.agents.continuity import totals as measured_calls
    observed=[] if task else measured_calls(db,name)
    groups=[{k:(number(v) if k!='source' else v) for k,v in row.items()} for row in observed]
    saved=None
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reuse_stats'").fetchone():
        saved=number(db.execute('SELECT sum(avoided_chars) FROM reuse_stats'+where,scope).fetchone()[0])
    from cortex.agents.client_meter import sources
    clients=[] if task else [dict(client=r['client'],mode=r['mode'],skipped=number(r['skipped']),
                                read=number(r['last_read'])) for r in sources(db,name)]
    return dict(closed=closed, opened=opened, direct=direct, reads=calls, chars=number(chars),
                children=children, clients=clients,
                observed=groups,saved=saved)


def task_row(db, p, item):
    from cortex.workflow import tasks
    board = tasks.load(db, p, item['task'])
    pending = board.summary()['pending']
    activity = item.get('activity') or {}
    return dict(task=item['task'], version=number(board.version), status=known(item['status'], STATES),
                next=known(item['next'], STEPS), execution=known(item['execution'], STATES),
                role=known(activity.get('role'), ('developer', 'reviewer')), turn=number(activity.get('seq')),
                activity=known(activity.get('state'), STATES), pending=len(pending),
                blockers=[k for k in pending if k.startswith(('B', 'Q')) and ITEM.fullmatch(k)])


def detail(db, p, task, part):
    from cortex.workflow import flow
    from cortex.workflow import tasks
    info: dict = tasks.task_status(db, p, task, part)
    if info['status'] in ('not_found', 'journal'):
        return None
    items = [dict(id=k, state=known(v['state'], ('open', 'stale', 'failed', 'passed', 'answered', 'resolved')))
             for k, v in info['items'].items() if ITEM.fullmatch(k)]
    work = flow.latest(db, p, task)
    attempt = None
    if work:
        attempt = dict(number=number(work['attempts']), applied=bool(work['adopted']),
                       state=known(work['state'], STATES), sha=short_sha(work['sha']))
    return dict(task=task, mode=known(info['mode'], ('fix', 'feature', 'research')), items=items,
                part=part, next_part=info['next_offset'], attempt=attempt,
                missing=[k for k in info['missing'] if k in ('coverage', 'requirement', 'ci', 'deploy', 'live')],
                costs=costs(db, p['name'], task))


def journal(db, project='', task='', offset=0, part=0):
    from cortex.workflow import flow
    projects = [r[0] for r in db.execute('SELECT name FROM projects ORDER BY name') if public(r[0])]
    has_products = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='product_ideas'").fetchone()
    phases = ('discovery','scope','compare','prototype','stack','ready','creating','linked')
    ideas = []
    if has_products:
        ideas = [dict(id=k, version=number(v), state=known(s,phases)) for k,v,s in db.execute(
            'SELECT id,version,state FROM product_ideas WHERE project IS NULL ORDER BY updated DESC LIMIT 10') if public(k)]
    if not projects:
        return dict(projects=[],ideas=ideas)
    name = project or projects[0]
    if name not in projects or (task and not public(task)):
        return {'error': 'query'}
    sha = db.execute('SELECT sha FROM projects WHERE name=?', (name,)).fetchone()[0]
    p = dict(name=name, sha=sha, root='')
    page: dict = flow.dashboard(db, p, offset)
    rows = [task_row(db, p, i) for i in page['items'] if public(i['task'])]
    jobs = dict(db.execute("""SELECT state,count(*) FROM work WHERE project=?
        AND state IN ('queued','running') GROUP BY state""", (name,)))
    products = []
    if has_products:
        products = [dict(id=k, version=number(v), state=known(s, phases)) for k, v, s in db.execute(
            'SELECT id,version,state FROM product_ideas WHERE project=? ORDER BY updated DESC LIMIT 10',
            (name,)) if public(k)]
    return dict(projects=projects, project=name, sha=short_sha(sha), jobs=jobs, tasks=rows,
                offset=offset, more=page['more'], hidden=len(rows) < len(page['items']),
                costs=costs(db, name), products=products, ideas=ideas,
                detail=detail(db, p, task, part) if any(i['task'] == task for i in rows) else None)


# Экран Cortex не читает очередь или тела записей. У каждой вкладки своя проекция.
VIEWS = ('project', 'links', 'knowledge', 'quality', 'costs', 'reads')
ACTIONS = ('context', 'search', 'inspect', 'quality', 'impact', 'resume', 'task_status', 'workbench')
KINDS = ('code', 'docs', 'test')


def timestamp(value):
    if isinstance(value, str) and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}', value):
        return value
    return None


def readings(db, project):
    rows = db.execute("""SELECT action,chars,elapsed_ms,created FROM traffic
        WHERE project=? ORDER BY rowid DESC LIMIT 10""", (project,))
    return [dict(action=known(a, ACTIONS), chars=number(n), ms=number(ms), utc=timestamp(t))
            for a, n, ms, t in rows]


def knowledge(db, p):
    # Отмена относится к паре (задача, тема), а не ко всем тёзкам проекта.
    args = (p['sha'], p['name'])
    lessons, current = db.execute("""SELECT count(*),count(*) FILTER(WHERE sha=?) FROM (
        SELECT kind,sha,row_number() OVER (PARTITION BY task,substr(kind,13) ORDER BY version DESC) AS seq
        FROM events WHERE project=? AND (kind GLOB 'task/lesson/?*' OR kind GLOB 'task/retire/?*'))
        WHERE seq=1 AND kind GLOB 'task/lesson/*'""", args).fetchone()
    studies, fresh = db.execute("""SELECT count(*),count(*) FILTER(WHERE sha=?) FROM (
        SELECT sha,row_number() OVER (PARTITION BY task ORDER BY rev DESC) AS seq
        FROM studies WHERE project=?) WHERE seq=1""", args).fetchone()
    where = """ FROM events WHERE project=? AND kind IN
        ('decision','rejected','task/decision/','task/rejected/','task/decision','task/rejected')"""
    decisions, rejected = db.execute("SELECT count(*) FILTER(WHERE kind LIKE '%decision%'),"
                                     "count(*) FILTER(WHERE kind LIKE '%rejected%')" + where, (p['name'],)).fetchone()
    last = db.execute('SELECT kind,created,sha' + where + ' ORDER BY created DESC,rowid DESC LIMIT 6', (p['name'],))
    return dict(lessons=lessons, recheck=lessons-current, studies=studies, older=studies-fresh,
                decisions=decisions, rejected=rejected, recent=[
                    dict(rejected='rejected' in k, utc=timestamp(t), sha=short_sha(s), current=s == p['sha'])
                    for k, t, s in last])


def quality(db, p):
    args = (p['name'],)
    groups, copies = db.execute("""SELECT count(*),coalesce(sum(n),0) FROM (
        SELECT count(*) n FROM clones c JOIN files f ON f.rowid=c.fid
        WHERE f.project=? AND f.kind='code' GROUP BY c.digest HAVING count(*)>1)""", args).fetchone()
    debt = dict(db.execute("""SELECT status,count(*) FROM debt WHERE project=?
        AND status IN ('open','deferred','resolved') GROUP BY status""", args))
    seen = db.execute('SELECT count(*) FROM sightings WHERE project=? AND sha=?', (*args,p['sha'])).fetchone()[0]
    ci = db.execute('SELECT status,imported_utc FROM imported_ci WHERE project=? AND sha=? '
                    'ORDER BY imported_utc DESC,pipeline DESC LIMIT 1', (*args,p['sha'])).fetchone()
    return dict(groups=groups, copies=copies, debt=debt, seen=seen,
                ci=known(ci[0], ('success','failed','canceled','running','pending','skipped','manual')) if ci else None,
                utc=timestamp(ci[1]) if ci else None)


def symbol_id(value):
    return public(value) and re.fullmatch(r'[^\W\d]\w*', value) is not None


def links(db, p, symbol, node):
    from cortex.index import graph
    args = (p['name'],)
    if not symbol:
        # Только имена определений с распознанными связями, без путей и фрагментов.
        rows = db.execute("""SELECT s.symbol FROM files f JOIN symbols s ON s.fid=f.rowid
            JOIN refs r ON r.fid=s.fid AND r.first=s.start AND r.owner=s.symbol
            WHERE f.project=? AND f.kind='code' GROUP BY s.symbol ORDER BY count(*) DESC,s.symbol LIMIT 48""", args)
        return dict(choices=[s for s, in rows if symbol_id(s)][:8])
    rows = db.execute("""SELECT s.rowid AS id, f.rowid AS fid,f.path,f.kind,s.symbol,s.start,g.partial
        FROM files f JOIN symbols s ON s.fid=f.rowid JOIN parsed g ON g.fid=s.fid
        WHERE f.project=? AND s.symbol=? AND (?=0 OR s.rowid=?) ORDER BY f.path,s.start LIMIT 9""",
        (*args,symbol,node,node)).fetchall()
    if len(rows) != 1:
        return dict(candidates=[dict(id=number(r['id']), kind=known(r['kind'],KINDS), line=number(r['start']))
                                for r in rows[:8]], more=len(rows)>8)
    d = graph.neighbors(db, p['name'], dict(rows[0]), 'both')
    result: dict = dict(line=number(d['start']), kind=known(d['kind'], KINDS), partial=bool(d['partial']))
    def indexed(value):
        return symbol_id(value) and db.execute('SELECT 1 FROM symbols s JOIN files f ON f.rowid=s.fid '
                                              'WHERE f.project=? AND s.symbol=? LIMIT 1', (*args,value)).fetchone()

    for key, field in (('incoming', 'owner'), ('outgoing', 'symbol')):
        result[key] = [dict(symbol=x[field], line=number(x['line']), relation=known(x['relation'], ('reference','call','jsx')))
                       for x in d[key] if indexed(x[field])]
        result[key+'_limited'] = bool(d.get(key+'_more') or len(result[key]) != len(d[key]))
    return result


def find_symbol(db, project, lookup):
    # Даже опечатка в поиске не должна попасть открытым текстом в журнал GET.
    nonce, expected = lookup.split('.')
    rows = db.execute('SELECT DISTINCT s.symbol FROM files f JOIN symbols s ON s.fid=f.rowid '
                      'WHERE f.project=? AND length(s.symbol)<=47', (project,))
    for value, in rows:
        if not symbol_id(value):
            continue
        actual = hashlib.sha256((nonce + ':symbol:' + value).encode()).hexdigest()[:32]
        if actual == expected:
            return value
    return None


def match_project(rows, roots):
    # В URL нет cwd. Сравниваем одноразовые отпечатки предков от самого глубокого.
    if not roots:
        return None
    nonce, *keys = roots.split('.')
    matches = {}
    for row in rows:
        path = Path(row['root'] or '')
        if not path.is_absolute():
            continue
        key = path.as_posix().rstrip('/')
        value = key.lower() if os.name == 'nt' else key
        fingerprint = hashlib.sha256((nonce + ':' + value).encode()).hexdigest()[:32]
        matches.setdefault(fingerprint, []).append(row['name'])
    for key in keys:
        if key in matches:
            return matches[key][0] if len(matches[key]) == 1 else None
    return None


def panel_identity(db,p,result,view):
    if view not in ('links','quality','knowledge'):
        return
    from cortex.visualization import panel_store
    selected=p['name']
    saved=panel_store.status(db,selected)
    if (saved and saved['sha']==p['sha'] and result['git'].get('head')==result['sha']
            and re.fullmatch(r'[a-f0-9]{24}:[1-9][0-9]?:[1-9][0-9]?',saved['seed'] or '')):
        result['generation']=saved['seed']
    result['map_id'] = hashlib.sha256(f"atlas:{selected}:{p['sha']}".encode()).hexdigest()[:32]


def snapshot(db, view='project', project='', roots='', symbol='', node=0, lookup=''):
    import cortex_git
    if (view not in VIEWS or (symbol and (view != 'links' or not symbol_id(symbol))) or
            (lookup and (view != 'links' or symbol or not re.fullmatch(r'[0-9a-f]{16}\.[0-9a-f]{32}', lookup))) or
            (node and not (symbol or lookup)) or number(node) is None or
            (roots and (project or not re.fullmatch(r'[0-9a-f]{16}(?:\.[0-9a-f]{32}){1,32}', roots)))):
        return {'error':'query'}
    rows = db.execute('SELECT name,root,sha FROM projects ORDER BY name').fetchall()
    projects = [r['name'] for r in rows if public(r['name'])]
    if project and project not in projects:
        return {'error':'query'}
    selected = project or match_project(rows, roots)
    if not selected and not roots and len(rows) == 1:
        selected = rows[0]['name']
    if selected not in projects:
        return dict(projects=projects, project=None)
    p = next(r for r in rows if r['name'] == selected)
    args = (selected,)
    counts = dict(db.execute("SELECT kind,count(*) FROM files WHERE project=? AND kind IN ('code','docs','test') GROUP BY kind", args))
    definitions = db.execute('SELECT count(*) FROM symbols s JOIN files f ON f.rowid=s.fid WHERE f.project=?', args).fetchone()[0]
    parsed, partial = db.execute('SELECT count(*),count(*) FILTER(WHERE g.partial=1) FROM parsed g '
                                 'JOIN files f ON f.rowid=g.fid WHERE f.project=?', args).fetchone()
    result: dict = dict(projects=projects, project=selected, sha=short_sha(p['sha']),
                  files={k:counts.get(k,0) for k in KINDS}, definitions=definitions,
                  parsed=parsed, partial=partial, git=cortex_git.inspect(db,p,public))
    panel_identity(db,p,result,view)
    if view == 'links':
        if lookup:
            symbol = find_symbol(db, selected, lookup)
        result['links'] = links(db,p,symbol,node) if symbol is not None else dict(candidates=[],more=False)
    elif view == 'quality':
        result['quality'] = quality(db,p)
    elif view == 'knowledge':
        result['knowledge'] = knowledge(db,p)
    elif view == 'costs':
        from cortex.agents.telemetry import history
        result['costs'] = costs(db,selected)
        result['costs']['history'] = history(db,selected)
    elif view == 'reads':
        result['reads'] = readings(db,selected)
    return result


def mask_private(action, table, column, database, source):
    # flow.latest выбирает work.*; аренда и сырой результат ему здесь не нужны.
    if action == sqlite3.SQLITE_READ and table == 'work' and column in ('lease', 'detail'):
        return sqlite3.SQLITE_IGNORE
    return sqlite3.SQLITE_OK


def compatibility_snapshot(db, project='', task='', offset=0, part=0):
    # Уже загруженный маршрут 1.x знает только параметры журнала. Двоеточие
    # запрещено в ID, поэтому служебное чтение никогда не станет запросом задачи.
    selector = re.fullmatch(r':cx2:([a-z]+)(?::([0-9a-f]{16}\.[0-9a-f]{32})(?::([1-9][0-9]{0,14}))?)?', task)
    if not selector or not project or not public(project) or part or offset:
        return {'error':'query'}
    view, lookup, node = selector.groups()
    return snapshot(db, view=view, project=project, lookup=lookup or '', node=int(node or '0'))


def run(cwd=None, view=None, **query):
    path = Path(os.environ['LOCALAPPDATA']) / 'DevSystem' / 'local.db'
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=.25)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA query_only=ON')
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA temp_store=MEMORY')
            db.set_authorizer(mask_private)
            db.execute('BEGIN')
            if cwd is not None:
                return context(db, cwd)
            if view is None and {'task', 'part', 'offset'}.intersection(query):
                if str(query.get('task', '')).startswith(':cx2:'):
                    return compatibility_snapshot(db, **query)
                return journal(db, **query)
            return snapshot(db, view='project' if view is None else view, **query)
    except sqlite3.Error:
        return {'error': 'database'}
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        return {'error': 'schema'}


if __name__ == '__main__':
    print(json.dumps(run(**json.load(sys.stdin)), allow_nan=False))
