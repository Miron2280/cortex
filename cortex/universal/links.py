"""Bounded graph reads with per-edge provenance. Names are candidates, never proof."""

import json
from cortex.universal.store import STATUS, valid


def family(lang):
    return ('typescript', 'tsx') if lang in ('typescript', 'tsx') else (lang, lang)


def candidates(db, project, lang, target, symbol):
    if target:
        paths = [target]
        if lang in ('typescript', 'tsx'):
            paths.extend((target + '.ts', target + '.tsx'))
        elif lang == 'python' and target.endswith('.py'):
            paths.append(target[:-3] + '/__init__.py')
        params = ','.join('?' * len(paths))
        return db.execute(
            f"""SELECT f.path,s.start FROM symbols s JOIN files f ON f.rowid=s.fid
            JOIN cx_analysis a ON a.fid=s.fid
            WHERE f.project=? AND s.symbol=? AND f.path IN ({params}) AND a.language IN (?,?)
            ORDER BY f.path,s.start LIMIT 2""",
            (project, symbol, *paths, *family(lang)),
        ).fetchall()
    return db.execute(
        '''SELECT f.path,s.start FROM symbols s JOIN files f ON f.rowid=s.fid
        JOIN cx_analysis a ON a.fid=s.fid WHERE f.project=? AND s.symbol=? AND a.language=?
        ORDER BY f.path,s.start LIMIT 2''',
        (project, symbol, lang),
    ).fetchall()


def enrich(db, project, d, direction):
    fid = d['fid']
    item = db.execute('SELECT language FROM cx_analysis WHERE fid=?', (fid,)).fetchone()
    if not item:
        return
    lang = item[0]
    if direction != 'incoming':
        out = d['outgoing']
        for line, name in db.execute(
            "SELECT line,symbol FROM refs WHERE fid=? AND owner=? AND first=? AND target='' ORDER BY line LIMIT 9",
            (fid, d['symbol'], d['start']),
        ):
            if len(out) == 8:
                d['outgoing_more'] = True
                break
            matches = candidates(db, project, lang, '', name)
            if len(matches) == 1:
                out.append(
                    dict(
                        path=matches[0][0],
                        symbol=name,
                        start=matches[0][1],
                        line=line,
                        relation='candidate',
                        status='INFERRED',
                    )
                )
            else:
                d.setdefault('gaps', []).append(
                    dict(symbol=name, line=line, status='AMBIGUOUS' if matches else 'UNRESOLVED')
                )
    if direction != 'outgoing' and len(candidates(db, project, lang, '', d['symbol'])) == 1:
        for path, line, owner, kind in db.execute(
            """SELECT f.path,r.line,r.owner,f.kind FROM refs r
                JOIN files f ON f.rowid=r.fid JOIN cx_analysis a ON a.fid=r.fid
                WHERE f.project=? AND a.language=? AND r.target='' AND r.symbol=? ORDER BY f.path,r.line LIMIT 9""",
            (project, lang, d['symbol']),
        ):
            if len(d['incoming']) == 8:
                d['incoming_more'] = True
                break
            d['incoming'].append(
                dict(
                    path=path, line=line, owner=owner, kind=kind, relation='candidate', status='INFERRED'
                )
            )


def depth(db, p, path='', offset=0):
    if type(offset) != int or offset < 0:
        raise ValueError('offset')
    project = p['name']
    rows = db.execute(
        """SELECT coalesce(a.language,'unindexed') language,coalesce(level,0) level,
        count(*) files,sum(CASE WHEN a.issues='[]' THEN 0 ELSE 1 END) partial
        FROM files f LEFT JOIN cx_analysis a ON f.rowid=a.fid WHERE f.project=?
        GROUP BY 1,2 ORDER BY files DESC,1,2 LIMIT 41 OFFSET ?""",
        (project, offset),
    ).fetchall()
    skipped = db.execute('SELECT skipped FROM cx_skips WHERE project=?', (project,)).fetchone()
    out = dict(
        languages=[dict(r) for r in rows[:40]],
        skipped=skipped[0] if skipped else None,
        scope='Indexed snapshot; levels are not completeness. No evidence is not absence.',
    )
    if len(rows) > 40:
        out['next_offset'] = offset + 40
    if path:
        r = db.execute(
            '''SELECT language,level,encoding,issues FROM files f JOIN cx_analysis a ON f.rowid=a.fid
                        WHERE f.project=? AND f.path=?''',
            (project, path),
        ).fetchone()
        if not r:
            raise ValueError('Path not indexed')
        out['file'] = {**dict(r), 'issues': json.loads(r['issues'])}
    out['imports'] = [
        dict(r)
        for r in db.execute(
            '''SELECT provider,revision,count(*) facts,revision!=? stale
           FROM cx_external WHERE project=? GROUP BY provider,revision ORDER BY stale,provider LIMIT 20''',
            (p['sha'], project),
        )
    ]
    return out


def facts(db, p, node='', path='', status='', limit=12, offset=0):
    if not (node or path) or (node and not valid(node)) or (status and status not in STATUS):
        raise ValueError('Use an exact typed node or path and an optional evidence status')
    if type(limit) != int or not 1 <= limit <= 50 or type(offset) != int or not 0 <= offset <= 100000:
        raise ValueError('limit 1..50, offset 0..100000')
    where = []
    values = []
    if node:
        where.append('(src=? OR dst=?)')
        values.extend((node, node))
    for key, value in [('path', path), ('status', status)]:
        if value:
            where.append(key + '=?')
            values.append(value)
    clause = ' AND '.join(where)
    rows = db.execute(
        f'''SELECT f.path,src,rel,dst,line,status,analyzer FROM cx_edges e
          JOIN files f ON f.rowid=e.fid WHERE f.project=? AND {clause}
          UNION ALL SELECT path,src,rel,dst,line,status,analyzer FROM cx_external
          WHERE project=? AND revision=? AND {clause}
          ORDER BY 1,5,2,3,4,6,7 LIMIT ? OFFSET ?''',
        (p['name'], *values, p['name'], p['sha'], *values, limit + 1, offset),
    ).fetchall()
    result: dict = dict(
        facts=[dict(r) for r in rows[:limit]],
        scope='Source occurrences, not resolved identities. Inspect path and status.',
    )
    if len(rows) > limit:
        result['next_offset'] = offset + limit
    return result


def bridge(db, p, node, other):
    from cortex.index.store import project

    if (
        not isinstance(node, str)
        or not node.startswith(('table:', 'http:', 'dataset:', 'topic:', 'service:', 'register:'))
        or p['name'] == other
    ):
        raise ValueError('Choose an explicit contract and a second registered project')
    sides = []
    for item in (p, project(db, other)):
        data = facts(db, item, node=node, limit=6)
        sides.append(
            dict(
                project=item['name'],
                revision=item['sha'],
                evidence=data['facts'],
                more='next_offset' in data,
            )
        )
    return dict(
        sides=sides,
        status='INFERRED' if all(s['evidence'] for s in sides) else 'UNRESOLVED',
        reason='Matching contract names do not prove the same deployment, tenant or database.',
    )
