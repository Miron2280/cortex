"""Размеры полных Git-объектов и первых ответов inspect, не расход модели."""
import re
from subprocess import SubprocessError

from cortex.index.brief import render
from cortex.quality.quality import blobs
from cortex.index.store import git, project
from cortex.agents.usage import suggestions


def selected(db, p, paths):
    if (not isinstance(paths, list) or not 1 <= len(paths) <= 12 or
            not all(isinstance(k, str) and 1 <= len(k) <= 300 for k in paths) or
            len(set(paths)) != len(paths)):
        raise ValueError('Нужно от 1 до 12 разных путей из индекса')
    current = project(db, p['name'])
    if any(p[k] != current[k] for k in ('sha', 'root')):
        raise ValueError('Снимок изменился')
    marks = ','.join('?' for _ in paths)
    files = dict(db.execute(f'SELECT path,oid FROM files WHERE project=? AND path IN ({marks})',
                            (p['name'], *paths)))
    if len(files) != len(paths):
        raise ValueError('Путь вне снимка')
    # Проверяем принадлежность каждого объекта именно этому коммиту.
    objects = {}
    for entry in git(p['root'], 'ls-tree', '-lz', p['sha'], '--', *paths).split('\0'):
        if entry:
            info, path = entry.split('\t', 1)
            mode, kind, oid, size = info.split()
            if mode.startswith('100') and kind == 'blob' and int(size) <= 600000:
                objects[path] = oid
    if objects != files:
        raise ValueError('Индекс не соответствует доступному Git-снимку')
    return [files[k] for k in paths]


def compare(db, p, paths, task='') -> dict:
    from cortex.navigator import inspect_file
    if not isinstance(task, str) or (task and not re.fullmatch(r'[\w.-]{1,80}', task)):
        raise ValueError('Неверный ID задачи')
    files = []
    try:
        oids = selected(db, p, paths)
        for path, raw in zip(paths, blobs(p['root'], oids), strict=True):
            if b'\0' in raw:
                raise ValueError('Нужны текстовые файлы UTF-8')
            answer: dict = dict(project=p['name'], sha=p['sha'], **inspect_file(db, p, path, start=1, count=10))
            files.append(dict(path=path, git_bytes=len(raw), git_chars=len(raw.decode('utf8')),
                              inspect_chars=len(render(answer)), lines_returned=len(answer['lines'])))
    except (OSError, SubprocessError, UnicodeDecodeError) as exc:
        raise ValueError('Не удалось прочитать текстовый Git-снимок') from exc
    totals = {k: sum(row[k] for row in files) for k in ('git_bytes', 'git_chars', 'inspect_chars')}
    totals['inspect_minus_git_chars'] = totals['inspect_chars'] - totals['git_chars']
    observed = None
    if task:
        scope = (p['name'], task)
        calls, chars, ms = db.execute('SELECT count(*),sum(chars),sum(elapsed_ms) FROM traffic '
                                      'WHERE project=? AND task=?', scope).fetchone()
        observed = dict(task=task, calls=calls, json_chars=chars, ms=ms,
                        exact_repeats=suggestions(db, scope)[:10],
                        scope='Все чтения задачи до запроса; в журнале нет привязки к путям и SHA')
    return dict(files=files, totals=totals, observed=observed,
                scope='Полный Git-текст и JSON inspect первых 10 строк с историей. Разный объём сведений.',
                units='Байты Git и символы Unicode; не токены, стоимость или фактическая экономия')
