"""Локальная политика обновления и идемпотентный учёт обращений без переписки."""
from hashlib import sha256
from pathlib import Path
import os

from cortex.index.store import git, index, project

SCHEMA = """
CREATE TABLE IF NOT EXISTS follow_head(
 project TEXT PRIMARY KEY, root TEXT NOT NULL, identity TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS session_links(
 thread TEXT PRIMARY KEY, project TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS link_windows(
 thread TEXT PRIMARY KEY REFERENCES session_links(thread) ON DELETE CASCADE,
 project TEXT NOT NULL, started INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS model_calls(
 receipt TEXT PRIMARY KEY, project TEXT NOT NULL, thread TEXT NOT NULL, turn TEXT NOT NULL,
 source TEXT NOT NULL, fresh INTEGER, reused INTEGER, written INTEGER, generated INTEGER,
 created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS model_project ON model_calls(project,created);
"""


def identity(root):
    if not os.path.isabs(root) or root.startswith(('\\', '//')):
        raise ValueError('Нужен локальный корень')
    path = Path(root)
    if path.resolve(strict=True) != path or not (path / '.git').is_dir():
        raise ValueError('Нужен основной рабочий каталог зарегистрированного проекта')
    folder = path / '.git'
    if folder.resolve(strict=True) != folder or folder.is_symlink():
        raise ValueError('Подмена каталога Git')
    stat = folder.stat()
    return f'{stat.st_dev}:{stat.st_ino}'


def setting(db, p):
    row = db.execute('SELECT root,identity FROM follow_head WHERE project=?', (p['name'],)).fetchone()
    if not row:
        return None
    if (Path(row[0]) != Path(p['root']) or row[1] != identity(p['root'])
            or (row[0] != p['root'] and row[1] != identity(row[0]))):
        raise ValueError('Сменился каталог проекта. Проверьте регистрацию.')
    return row[1]


def configure(db, name, policy, expected_sha):
    with db:
        db.execute('BEGIN IMMEDIATE')
        p = project(db, name)
        if p['sha'] != expected_sha:
            raise ValueError('Версия снимка изменилась')
        if policy == 'enable':
            stamp = identity(p['root'])
            if git(p['root'], 'rev-parse', '--verify', 'HEAD') != expected_sha:
                raise ValueError('Сначала подтвердите и проиндексируйте текущий HEAD')
            db.execute('INSERT OR REPLACE INTO follow_head VALUES (?,?,?)', (name, p['root'], stamp))
        elif policy == 'disable':
            from cortex.visualization import panel_store
            db.execute("UPDATE client_sources SET mode='off' WHERE project=?",(name,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='cx_policy'").fetchone():
                db.execute('DELETE FROM cx_policy WHERE project=?',(name,))
            panel_store.disable(db,name)
            db.execute('DELETE FROM follow_head WHERE project=?', (name,))
            db.execute('DELETE FROM link_windows WHERE project=?',(name,))
            db.execute('DELETE FROM session_links WHERE project=?',(name,))
        else:
            raise ValueError('Неизвестный режим')
    return dict(project=name, follow=bool(setting(db,p)), sha=p['sha'])


def ensure(db, name):
    p = project(db, name)
    stamp = setting(db, p)
    if not stamp:
        return None
    head = git(p['root'], 'rev-parse', '--verify', 'HEAD')
    if head == p['sha']:
        return head

    def verify():
        current = project(db, name)
        if (p['sha'] != current['sha'] or current['root'] != p['root'] or setting(db,current) != stamp
                or git(p['root'], 'rev-parse', '--verify', 'HEAD') != head):
            raise ValueError('Проект изменился во время обновления. Повторите чтение.')
    index(db, name, p['root'], head, guard=verify)
    return head


def check(db, name, head):
    if head:
        p = project(db, name)
        if p['sha'] != head or git(p['root'], 'rev-parse', '--verify', 'HEAD') != head:
            raise ValueError('HEAD изменился во время чтения. Повторите запрос.')


def digest(value):
    if type(value) is not str or not value or len(value)>512:
        raise ValueError('Требуется стабильный идентификатор')
    return sha256(value.encode()).hexdigest()


def associate(db,name,action,sid,minutes=60):
    if type(minutes) is not int or not 1<=minutes<=240:
        raise ValueError('Привязка доступна на срок от 1 до 240 минут')
    key=digest(sid)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if not setting(db,project(db,name)):
            raise ValueError('Сначала подтвердите follow')
        db.execute('DELETE FROM link_windows WHERE thread IN (SELECT thread FROM session_links WHERE expires<=unixepoch())')
        db.execute('DELETE FROM session_links WHERE expires<=unixepoch()')
        if action=='link':
            previous=db.execute('SELECT project FROM session_links WHERE thread=?',(key,)).fetchone()
            if previous and previous[0]!=name:
                raise ValueError('Сначала отключите прежнюю привязку')
            db.execute('INSERT OR REPLACE INTO session_links VALUES (?,?,unixepoch()+?)',(key,name,minutes*60))
            db.execute('INSERT OR REPLACE INTO link_windows VALUES (?,?,unixepoch()+1)',(key,name))
        elif action=='unlink':
            db.execute('DELETE FROM link_windows WHERE thread=? AND project=?',(key,name))
            db.execute('DELETE FROM session_links WHERE thread=? AND project=?',(key,name))
        elif action!='status':
            raise ValueError('Неизвестный режим')
        row=db.execute("SELECT datetime(expires,'unixepoch') FROM session_links WHERE thread=? AND project=?",
                       (key,name)).fetchone()
    return dict(project=name,linked=bool(row),until_utc=row[0] if row else None)


def in_window(db,thread,name,started):
    if type(started) not in (int,float) or not 0<started<10**11:
        return False
    return bool(db.execute('SELECT 1 FROM session_links l JOIN link_windows w USING (thread,project) '
                           'WHERE thread=? AND project=? AND w.started<=? AND ?<=unixepoch()+1 '
                           'AND l.expires>unixepoch()', (thread,name,started,started)).fetchone())


def record_call(db, name, session, turn, request, usage, source='hermes', *, window=None, inherited=''):
    if source not in ('hermes','hermes-child','codex','claude'):
        raise ValueError('Неизвестный источник')
    thread, step, req = (digest(v) for v in (session,turn,request))
    receipt = digest(source+thread+step+req)
    fields = ('input_tokens','cache_read_tokens','cache_write_tokens','output_tokens')
    data = usage if isinstance(usage,dict) else {}
    values = [data.get(k) for k in fields]
    if not all(type(v) is int and 0<=v<=10**10 for v in values):
        values = [None]*4
    if data.get('prompt_tokens') is not None and values[0] is not None and sum(v for v in values[:3] if type(v) is int) != data['prompt_tokens']:
        values = [None]*4
    with db:
        db.execute('BEGIN IMMEDIATE')
        if not setting(db, project(db,name)):
            raise ValueError('Учёт выключен')
        linked=digest(inherited) if inherited else thread
        if window is not None and not in_window(db,linked,name,window):
            return dict(recorded=False,measured=False)
        prior = db.execute('SELECT project, fresh, reused, written, generated FROM model_calls WHERE receipt=?',
                           (receipt,)).fetchone()
        if prior and tuple(prior) != (name,*values):
            raise ValueError('Конфликт показаний для запроса')
        if not prior:
            db.execute('INSERT INTO model_calls VALUES (?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)',
                       (receipt,name,thread,step,source,*values))
    return dict(recorded=not prior, measured=values[0] is not None)


def totals(db, name):
    # Не суммировать эти данные с ручными интервалами или резервами исполнителя.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='model_calls'").fetchone():
        return []
    rows = db.execute('''SELECT source,count(*) calls,count(fresh) measured,
                count(distinct thread) sessions, sum(fresh) fresh,sum(reused) cached,
                sum(written) written,sum(generated) output
             FROM model_calls WHERE project=? GROUP BY source ORDER BY source''', (name,))
    return [dict(r) for r in rows if r['source'] in ('hermes','hermes-child','codex','claude')]


def economy(db,p) -> dict:
    args = (p['name'],)
    repeats = db.execute('SELECT action,sum(calls-1) repeats,sum((calls-1)*chars) chars FROM read_patterns '
                        'WHERE project=? AND calls>1 GROUP BY action ORDER BY chars DESC', args)
    records = totals(db,p['name'])
    for r in records:
        if r['measured']:
            prompt = r['fresh']+r['cached']+r['written']
            r['prompt'] = prompt
            r['cached_fraction'] = round(r['cached']/prompt,4) if prompt else None
    reuse=db.execute('SELECT coalesce(sum(hits),0),coalesce(sum(avoided_chars),0) FROM reuse_stats WHERE project=?',args).fetchone()
    return dict(observed=records,repeated=[dict(r) for r in repeats],reuse=dict(hits=reuse[0],avoided_chars=reuse[1]),
                basis='Нормализованные токены по измеренным вызовам, отдельно от интервалов. Повторы в знаках — не экономия.')
