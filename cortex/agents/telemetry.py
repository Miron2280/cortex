"""Только агрегаты назначенного проекта. Клиенту не передаются пути, запросы и ID сессий."""
from cortex.agents.behavior import policy,MODES


def history(db,name) -> dict:
    cfg=policy(db,name)
    empty=dict(mode=cfg['mode'],cap=cfg['cap'],workers=cfg['workers'],scoped=bool(cfg['task']),
               days=[],modes=[],actions=[],agents=[])
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'model_calls' not in tables:
        return empty
    rows=db.execute("""SELECT date(created) day,source,count(*) calls,count(fresh) measured,
                sum(fresh) fresh,sum(generated) output,sum(reused) cached,sum(written) written
        FROM model_calls WHERE project=? AND created>=date('now','-29 days')
        AND source IN ('hermes','hermes-child','codex','claude')
        GROUP BY day,source ORDER BY day DESC,source""",(name,))
    empty['days']=[dict(x)for x in rows if x['day']]
    if not {'cx_action','cx_turn'}<=tables:
        return empty
    current=db.execute('SELECT team FROM cx_turn WHERE project=? AND epoch=? ORDER BY rowid DESC LIMIT 1',
                       (name,cfg['epoch'])).fetchone()
    if current and cfg['mode']!='off':
        from cortex.agents.behavior import usage
        empty['latest']=usage(db,name,current[0])
    empty['modes']=modes(db,name)
    empty['actions']=actions(db,name)
    empty['agents']=agents(db,name)
    return empty


def modes(db,name):
    rows=db.execute("""WITH spent AS (
        SELECT t.mode,t.thread,t.turn,count(*) calls,count(m.fresh) measured,
          sum(m.fresh+m.generated) used,sum(m.reused) cached
        FROM cx_turn t JOIN model_calls m USING(project,thread,turn)
        WHERE t.project=? AND t.started>=unixepoch(date('now','-29 days'))
        GROUP BY t.thread,t.turn,t.mode)
        SELECT mode,count(*) turns,sum(calls) calls,sum(measured) measured,sum(cached) cached,
        count(CASE WHEN calls=measured THEN 1 END) complete,
        round(avg(CASE WHEN calls=measured THEN used END)) average
        FROM spent GROUP BY mode ORDER BY mode""",(name,))
    return [dict(x)for x in rows if x['mode'] in MODES]


def actions(db,name):
    rows=db.execute("""SELECT t.mode,a.reason,count(*) calls,sum(a.bytes) bytes,
               sum(a.state='blocked') stopped,sum(a.state='failed') failed,sum(a.state='pending') pending
        FROM cx_action a JOIN cx_turn t USING(project,thread,turn)
        WHERE a.project=? AND t.started>=unixepoch(date('now','-29 days'))
        GROUP BY t.mode,a.reason ORDER BY stopped DESC,calls DESC""",(name,))
    return [dict(x)for x in rows if x['mode'] in MODES and x['reason'] in
            ('repeat','budget','shared','previous','workers','forecast','override','')]


def agents(db,name):
    # Не умножать стоимость вызова на число инструментов в том же ходе.
    rows=db.execute("""WITH groupings AS (
        SELECT t.role,t.thread,t.mode,max(t.started) last,count(*) calls,count(m.fresh) measured,
            sum(m.fresh+m.generated) used,sum(m.reused) cached
        FROM cx_turn t JOIN model_calls m USING(project,thread,turn)
        WHERE t.project=? AND t.started>=unixepoch(date('now','-29 days'))
        GROUP BY t.role,t.thread,t.mode ORDER BY last DESC LIMIT 20)
        SELECT g.role,g.mode,g.calls,g.measured,g.used,g.cached,datetime(g.last,'unixepoch') stamp,
          count(a.call) tools,count(CASE WHEN a.reason IN ('repeat','shared','previous') THEN 1 END) repeats,
          count(CASE WHEN a.state='blocked' THEN 1 END) stopped
        FROM groupings g LEFT JOIN cx_turn t ON t.project=? AND t.thread=g.thread AND t.mode=g.mode
          AND t.started>=unixepoch(date('now','-29 days')) AND t.role=g.role
        LEFT JOIN cx_action a ON a.project=t.project AND a.thread=t.thread AND a.turn=t.turn
        GROUP BY g.thread,g.role,g.mode ORDER BY g.last DESC""",(name,name))
    return [dict(x)for x in rows if x['role'] in ('primary','child') and x['mode'] in MODES]


def estimate(db,name,route):
    # До первого вызова модели доступны только предыдущие наблюдения, а не цена будущего решения.
    rows=db.execute("""SELECT t.role,t.route,sum(m.fresh+m.generated) used FROM cx_turn t
       JOIN model_calls m USING(project,thread,turn) WHERE t.project=? AND t.started>=unixepoch()-2592000
       AND (t.route=? OR t.role='child') AND t.started<unixepoch()-300
       GROUP BY t.thread,t.turn HAVING count(*)=count(m.fresh) ORDER BY t.started DESC LIMIT 100""",(name,route))
    groups={'primary':[],'child':[]}
    for r in rows:
        if r['role'] in groups:
            groups[r['role']].append(r['used'])
    from statistics import median
    return {k:int(median(v)) for k,v in groups.items() if len(v)>=3}
