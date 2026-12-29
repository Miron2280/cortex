"""История технического долга: отдельные находки, наблюдения и сортировка по Git."""
from collections import Counter
import json
from cortex.index.store import git,clean
from cortex.agents.usage import digest
from cortex.quality.quality import quality

SCHEMA='''CREATE TABLE IF NOT EXISTS debt(
 project TEXT, fingerprint TEXT, path TEXT, rule TEXT, symbol TEXT, status TEXT,
 first_sha TEXT,last_sha TEXT,version INTEGER,PRIMARY KEY(project,fingerprint));
CREATE TABLE IF NOT EXISTS sightings(project TEXT,fingerprint TEXT,sha TEXT,info TEXT,
 PRIMARY KEY(project,fingerprint,sha));
CREATE TABLE IF NOT EXISTS debt_log(project TEXT,fingerprint TEXT,version INTEGER,
 status TEXT,note TEXT,updated TEXT DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(project,fingerprint,version));
CREATE TABLE IF NOT EXISTS debt_timeline(project TEXT,fingerprint TEXT,version INTEGER,
 sha TEXT,event TEXT,status TEXT,at_utc TEXT DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(project,fingerprint,version));'''


def require_sha(p,expected_sha):
    if p['sha']!=expected_sha:
        raise ValueError('Устаревший SHA, обновите данные')


def scan(db,p,expected_sha,offset=0):
    require_sha(p,expected_sha)
    report=quality(db,p,offset=offset,full=True)
    return persist(db,p,report)


def persist(db,p,report):
    added=0
    for w in report['warnings']:
        symbol=w.get('symbol','')
        key=digest(json.dumps([w['path'],w['rule'],symbol]))[:24]
        keypair=(p['name'],key)
        seen=db.execute('INSERT OR IGNORE INTO sightings VALUES(?,?,?,?)',
                        (*keypair,p['sha'],json.dumps(w))).rowcount
        if not seen:
            continue
        added+=1
        db.execute("INSERT INTO debt VALUES(?,?,?,?,?,'open',?,?,1) "
                   "ON CONFLICT(project,fingerprint) DO UPDATE SET last_sha=excluded.last_sha,"
                   "version=version+1,status=CASE WHEN status='resolved' THEN 'open' ELSE status END",
                   (*keypair,w['path'],w['rule'],symbol,p['sha'],p['sha']))
        remember(db,p,key,'observed')
    return dict(observations=added,checked=report['checked'],partial=report['partial'],
                next_offset=report['next_offset'],base=report['base'])


def triage(db,p,fingerprint,version,status,note,expected_sha):
    require_sha(p,expected_sha)
    if status not in ('open','deferred','resolved') or not 1<=len(note.strip())<=300 or clean(note)!=note:
        raise ValueError('Укажите статус и обоснование без чувствительных данных')
    pair=(p['name'],fingerprint)
    if not db.execute('UPDATE debt SET status=?,version=version+1 WHERE project=? AND fingerprint=? AND version=?',
                      (status,*pair,version)).rowcount:
        raise ValueError('Карточка изменилась или не существует')
    db.execute('INSERT INTO debt_log(project,fingerprint,version,status,note) VALUES(?,?,?,?,?)',
               (*pair,version+1,status,note))
    remember(db,p,fingerprint,'triage')
    return dict(status=status,version=version+1)


def remember(db,p,fingerprint,event):
    db.execute('INSERT INTO debt_timeline(project,fingerprint,version,sha,event,status) '
               'SELECT project,fingerprint,version,?,?,status FROM debt WHERE project=? AND fingerprint=?',
               (p['sha'],event,p['name'],fingerprint))


def history(db,p,fingerprint,offset=0):
    if type(offset) is not int or offset<0:
        raise ValueError('Неверное смещение')
    pair=(p['name'],fingerprint)
    row=db.execute('SELECT * FROM debt WHERE project=? AND fingerprint=?',pair).fetchone()
    if not row:
        raise ValueError('Нет такой карточки')
    events=[dict(x) for x in db.execute("""SELECT t.version,t.sha,t.event,t.status,t.at_utc,l.note
        FROM debt_timeline t LEFT JOIN debt_log l USING(project,fingerprint,version)
        WHERE t.project=? AND t.fingerprint=? UNION ALL
        SELECT version,NULL,'triage',status,updated,note FROM debt_log l WHERE project=? AND fingerprint=?
        AND NOT EXISTS (SELECT 1 FROM debt_timeline t WHERE t.project=l.project
          AND t.fingerprint=l.fingerprint AND t.version=l.version)
        ORDER BY version DESC LIMIT 11 OFFSET ?""",(*pair,*pair,offset))]
    seen=[dict(basis_sha=x[0],finding=json.loads(x[1])) for x in db.execute(
        'SELECT sha,info FROM sightings WHERE project=? AND fingerprint=? ORDER BY rowid DESC LIMIT 11 OFFSET ?',
        (*pair,offset))]
    return dict(card=dict(row),events=events[:10],observations=seen[:10],more=max(len(events),len(seen))>10)


def churn(p,limit):
    if not 1<=limit<=300:
        raise ValueError('Нужно 1–300 коммитов')
    text=git(p['root'],'log',p['sha'],'--no-merges',f'-{limit}','--format=','--name-only','-z','--no-renames')
    return Counter(x for x in text.split('\0') if x)


def report(db,p,limit=100,offset=0):
    if offset<0:
        raise ValueError('Неверное смещение')
    touches=churn(p,limit)
    rows=db.execute("SELECT d.*,count(s.sha) observations,max(s.sha=?) current FROM debt d JOIN sightings s ON "
                    "s.project=d.project AND d.fingerprint=s.fingerprint WHERE d.project=? "
                    "GROUP BY d.project,d.fingerprint",(p['sha'],p['name']))
    items: list[dict]=[{**dict(r),'commits':touches[r['path']]} for r in rows]
    for item in items:
        item['priority']=('resolved' if item['status']=='resolved' else 'recheck' if not item['current']
                          else 'deferred' if item['status']=='deferred' else 'recurring'
                          if item['observations']>1 else 'new')
    order=['recurring','new','deferred','recheck','resolved']
    items.sort(key=lambda i:(order.index(i['priority']),-i['observations'],-i['commits'],
                             i['path'],i['fingerprint']))
    top=[]
    for r in db.execute("SELECT f.path,count(s.symbol) n,max(s.stop-s.start+1) largest FROM files f "
                        "JOIN symbols s ON s.fid=f.rowid WHERE f.project=? AND f.kind='code' GROUP BY f.rowid",(p['name'],)):
        if touches[r['path']]:
            top.append(dict(path=r['path'],commits=touches[r['path']],largest_symbol=r['largest']))
    top.sort(key=lambda i:(-i['commits'],-i['largest_symbol'],i['path']))
    return dict(window=limit,hotspots=top[:6],total=len(items),items=items[offset:offset+10],
                next_offset=offset+10 if len(items)>offset+10 else None)
