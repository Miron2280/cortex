"""Dependency witnesses for handoffs. A matching footprint is not a passing test.

Immutable task baselines. Rebuild the bounded cone on each read: looking only at
previous paths would miss new ambiguities and removed calls. Never execute a check.
"""

from collections import deque
from hashlib import sha256
import json
import re
from cortex.index.brief import workspace, render
from cortex.universal.links import candidates, family
from cortex.index.context_rank import target_keys
from cortex.universal.store import valid

MAX_NODES = 32
MAX_REFS = 48
MAX_DEPTH = 4


def require(ok, message):
    if not ok:
        raise ValueError(message)


def key(task, label):
    for value in (task, label):
        require(
            isinstance(value, str) and re.fullmatch(r'[\w.-]{1,60}', value) and valid(value),
            'Invalid task or label',
        )


def state(p):
    if dict(p).get('overlay'):
        return 'overlay'
    if str(p['root']).startswith('snapshot:'):
        return 'offline_snapshot'
    return workspace(p)['state']


def identity(path, symbol):
    return path + '::' + symbol


def footprint(db, p, path, symbol, checks) -> dict:
    project = p['name']
    queue = deque([(path, symbol, 0)])
    visited = set()
    nodes = {}
    edges = set()
    gaps = set()
    tests = {}
    while queue:
        file, name, depth = queue.popleft()
        id_ = identity(file, name)
        if id_ in visited:
            continue
        if len(visited) >= MAX_NODES:
            gaps.add('node_limit')
            break
        visited.add(id_)
        found = db.execute(
            '''SELECT f.rowid,f.oid,s.start,a.language,a.issues,a.version
            FROM files f JOIN symbols s ON s.fid=f.rowid JOIN cx_analysis a ON a.fid=s.fid
            WHERE f.project=? AND f.path=? AND s.symbol=? LIMIT 2''',
            (project, file, name),
        ).fetchall()
        if len(found) != 1:
            gaps.add(('ambiguous:' if found else 'missing:') + id_)
            continue
        fid, oid, start, lang, flags, version = found[0]
        # Whole blobs include imports, constants, decorators and code outside the AST span.
        nodes[id_] = [oid, start, version, lang]
        if flags != '[]':
            gaps.add('partial:' + id_)
        for (target,) in db.execute(
            "SELECT dst FROM cx_edges WHERE fid=? AND src=? AND status='UNRESOLVED' LIMIT 8",
            (fid, 'symbol:' + name),
        ):
            gaps.add('unresolved:' + id_ + ' -> ' + target)
        refs = db.execute(
            '''SELECT line,target,symbol,relation FROM refs WHERE fid=? AND owner=? AND first=?
                    ORDER BY line,target,symbol,relation LIMIT ?''',
            (fid, name, start, MAX_REFS + 1),
        ).fetchall()
        for line, target, callee, relation in refs:
            if len(edges) >= MAX_REFS or len(gaps) >= MAX_REFS:
                gaps.add('edge_limit')
                break
            found = candidates(db, project, lang, target, callee)
            if len(found) != 1:
                gaps.add(('ambiguous:' if found else 'unresolved:') + id_ + ' -> ' + callee)
                continue
            to = found[0][0]
            dest = identity(to, callee)
            edges.add((id_, dest, line, relation))
            if not target:
                gaps.add('by_name:' + dest)
            elif relation == 'candidate':
                gaps.add('inferred:' + dest)
            if depth < MAX_DEPTH:
                queue.append((to, callee, depth + 1))
            elif dest not in visited:
                gaps.add('depth_limit:' + dest)
        # Candidate tests are suggestions only. Do not equate references with coverage.
        keys = target_keys(file)
        params = ','.join('?' * len(keys))
        for test, blob in db.execute(
            f'''SELECT DISTINCT f.path,f.oid FROM refs r JOIN files f ON f.rowid=r.fid
                JOIN cx_analysis a ON a.fid=f.rowid WHERE f.project=? AND f.kind='test'
                AND r.symbol=? AND a.language IN (?,?) AND (r.target='' OR r.target IN ({params}))
                ORDER BY f.path LIMIT 9''',
            (project, name, *family(lang), *keys),
        ):
            if len(tests) >= 8:
                gaps.add('test_limit')
                break
            tests[test] = blob
    for test in checks:
        hit = db.execute('SELECT oid FROM files WHERE project=? AND path=?', (project, test)).fetchone()
        if hit:
            tests[test] = hit[0]
        else:
            gaps.add('missing_check:' + test)
    return dict(nodes=nodes, edges=[list(e) for e in sorted(edges)], gaps=sorted(gaps), tests=tests)


def latest(db, p, task, label):
    return db.execute(
        '''SELECT * FROM cx_checks WHERE project=? AND task=? AND label=?
                         ORDER BY version DESC LIMIT 1''',
        (p['name'], task, label),
    ).fetchone()


def pin(db, p, task, label, path, symbol, expected_sha, checks=None, previous=''):
    key(task, label)
    require(
        valid(path) and valid(symbol) and re.fullmatch(r'[\w$]{1,120}', symbol),
        'Expected an indexed path and symbol',
    )
    require(
        p['sha'] == expected_sha and state(p) == 'matches',
        'Refresh the index and use a clean, matching Git snapshot',
    )
    checks = [] if checks is None else checks
    require(
        isinstance(checks, list) and len(checks) <= 8 and all(valid(t) for t in checks),
        'Invalid check paths',
    )
    old = latest(db, p, task, label)
    require(
        previous == (old['receipt'] if old else ''), 'Stale receipt: recheck before replacing a baseline'
    )
    version = old['version'] + 1 if old else 1
    snapshot = footprint(db, p, path, symbol, checks)
    require(identity(path, symbol) in snapshot['nodes'], 'Missing or ambiguous root definition')
    require(set(checks) <= snapshot['tests'].keys(), 'Check file not indexed')
    body = render(dict(path=path, symbol=symbol, checks=checks, snapshot=snapshot))
    stamp = sha256(render([p['name'], task, label, version, expected_sha, body]).encode()).hexdigest()
    require(state(p) == 'matches', 'Worktree changed during capture')
    db.execute(
        'INSERT INTO cx_checks(project,task,label,version,revision,receipt,body) VALUES(?,?,?,?,?,?,?)',
        (p['name'], task, label, version, p['sha'], stamp, body),
    )
    return dict(
        receipt=stamp,
        version=version,
        tracked=len(snapshot['nodes']),
        gaps=snapshot['gaps'][:5],
        checks=list(snapshot['tests']),
        basis='Dependency baseline only. No test executed or accepted.',
    )


def route(snapshot, target):
    """The traversal recorded edges in breadth-first order; reconstruct a short explanation."""
    root = next(iter(snapshot['nodes']), None)
    if not root:
        return []
    todo = deque([(root, [root])])
    seen = {root}
    while todo:
        src, path = todo.popleft()
        if src == target:
            return path
        for owner, dest, _, _ in snapshot['edges']:
            if owner == src and dest not in seen:
                seen.add(dest)
                todo.append((dest, [*path, dest]))
    return []


def compare(db, p, old, workspace_state) -> dict:
    body = json.loads(old['body'])
    a = body['snapshot']
    b = footprint(db, p, body['path'], body['symbol'], body['checks'])
    diff = {}
    for kind in ('nodes', 'tests'):
        for action, keys in [
            ('removed', a[kind].keys() - b[kind].keys()),
            ('added', b[kind].keys() - a[kind].keys()),
            ('changed', {k for k in a[kind].keys() & b[kind].keys() if a[kind][k] != b[kind][k]}),
        ]:
            if keys:
                diff[kind + '_' + action] = sorted(keys)
    for kind in ('edges', 'gaps'):
        for action, left, right in [('removed', a, b), ('added', b, a)]:
            delta = [r for r in left[kind] if r not in right[kind]]
            if delta:
                diff[kind + '_' + action] = delta
    status = (
        'BLOCKED'
        if workspace_state != 'matches'
        else 'RECHECK'
        if diff
        else 'INCOMPLETE'
        if b['gaps']
        else 'UNCHANGED_SCOPE'
    )
    routes = []
    for key, snapshot in [('nodes_changed', b), ('nodes_removed', a), ('nodes_added', b)]:
        for dest in diff.get(key, []):
            chain = route(snapshot, dest)
            if len(chain) > 1:
                routes.append(chain)
    if routes:
        diff['why'] = routes
    return dict(
        label=old['label'],
        version=old['version'],
        status=status,
        baseline=old['revision'],
        receipt=old['receipt'],
        root=identity(body['path'], body['symbol']),
        workspace=workspace_state,
        changes=diff,
        gaps=b['gaps'],
        candidate_checks=sorted(b['tests']),
        tracked=len(b['nodes']),
        basis='Indexed static references and file contents only. Not a test result or a release decision.',
    )


def recheck(db, p, task, label, version=0, budget=3600):
    key(task, label)
    require(
        type(version) == int and version >= 0 and type(budget) == int and 1200 <= budget <= 12000,
        'Version or budget out of range',
    )
    old = (
        latest(db, p, task, label)
        if not version
        else db.execute(
            'SELECT * FROM cx_checks WHERE project=? AND task=? AND label=? AND version=?',
            (p['name'], task, label, version),
        ).fetchone()
    )
    require(old is not None, 'No such baseline')
    before = state(p)
    data = compare(db, p, old, before)
    if before != state(p):
        data.update(status='BLOCKED', workspace='changed_during_read')
    details = data.pop('changes')
    gaps = data.pop('gaps')
    tests = data.pop('candidate_checks')
    data.update(changes={}, gaps=[], candidate_checks=[], omitted=0)
    for kind, items in [
        ('gaps', gaps[:1]),
        ('candidate_checks', tests[:1]),
        *details.items(),
        ('gaps', gaps[1:]),
        ('candidate_checks', tests[1:]),
    ]:
        for item in items:
            bucket = data[kind] if kind in data else data['changes'].setdefault(kind, [])
            bucket.append(item)
            if len(render(data)) > budget - 8:
                bucket.pop()
                if not bucket:
                    data['changes'].pop(kind, None)
                data['omitted'] += 1
    require(len(render(data)) <= budget, 'Increase budget for root metadata')
    return data


def hints(db, p, task, offset=0):
    require(type(offset) is int and 0 <= offset < 1000000, 'Invalid scope offset')
    rows = db.execute(
        '''SELECT * FROM cx_checks WHERE project=? AND task=? AND (label,version) IN
        (SELECT label,max(version) FROM cx_checks WHERE project=? AND task=? GROUP BY label)
        ORDER BY rowid DESC LIMIT 5 OFFSET ?''',
        (p['name'], task, p['name'], task, offset),
    ).fetchall()
    if not rows:
        return {}
    before = state(p)
    notes = []
    for row in rows[:4]:
        data = compare(db, p, row, before)
        notes.append(
            dict(
                label=row['label'],
                status=data['status'],
                next='workbench recheck',
                changed=list(data['changes']),
                gaps=len(data['gaps']),
            )
        )
    return dict(
        witnesses=notes,
        more_witnesses=len(rows) > 4,
        next_scope_offset=offset + 4 if len(rows) > 4 else None,
    )
