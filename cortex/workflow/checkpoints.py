"""Проверяемые развилки: сформулированное требование важнее догадки по ключевым словам."""
import re
from collections import Counter
from cortex.index.brief import workspace
from cortex.workflow.intake import assess
from cortex.workflow.tasks import load, require
from cortex.index.store import clean

FORKS = (
    (r'\b(?:удалить|удали|стереть)\s+истори', r'(?:не удал\w*|сохран\w*|не трог\w*)\s+истори',
     'Удалять историю или сохранить её и только скрывать записи?'),
    (r'\b(?:опубликуй|опубликовать|публикуй)\b', r'\b(?:не публикуй|без публикации|только черновик)\b',
     'Подготовить черновик или опубликовать результат?'),
    (r'(?:все или ничего|всё или ничего|атомарно|откатить весь)',r'(?:сохранить успешн|пропускать ошибоч)',
     'При ошибке откатить весь пакет или сохранить успешные строки?'),
)


def conflicts(texts):
    messages = [str(x).casefold() for x in texts]
    result = []
    for yes,no,question in FORKS:
        left = [i for i,t in enumerate(messages) if re.search(yes,re.sub(no,'',t))]
        right = [i for i,t in enumerate(messages) if re.search(no,t)]
        if left and right:
            result.append(dict(question=question, indices=sorted(set(left+right))))
    return result


def tensions(board):
    rows = {k:v['text'] for k,v in board.items.items() if v['kind'] in ('requirement','constraint')}
    return [dict(question=c['question'],items=[list(rows)[i] for i in c['indices']])
            for c in conflicts(rows.values())]


def checkpoint(db,p,task,version=None,expected_sha='',offset=0):
    b = load(db,p,task)
    require(b.mode and (version is None or type(version) is int and version==b.version), 'Проверьте версию задачи')
    require(not expected_sha or expected_sha==p['sha'], 'Проверьте SHA')
    require(type(offset) is int and 0<=offset<=len(b.items),'Неверная страница')
    status = b.summary()
    conflicts_now = tensions(b)
    questions = [dict(id=k,text=clean(x['text'])[:250]) for k,x in b.items.items()
                 if k in status['pending'] and x['kind'] in ('question','blocker')]
    rows = [dict(id=k,kind=v['kind'],state=b.state(v),text=clean(v['text'])[:240],
                 proof_version=(v.get('result') or {}).get('version')) for k,v in b.items.items()]
    work = workspace(p)
    hints = assess(b.goal) or {}
    prior = {v['text'] for v in b.items.values() if v['kind']=='question'}
    unresolved = [q for q in hints.get('check_before_asking',[]) if q not in prior]
    ask = (questions or conflicts_now or [dict(question=q) for q in unresolved])
    return dict(task=task,version=b.version,workspace=work['state'],conflicts=conflicts_now,
                ask_next=ask[0] if ask else None, pending=len(status['pending']),
                counts=dict(Counter(row['state'] for row in rows)),items=rows[offset:offset+10],
                next_offset=offset+10 if len(rows)>offset+10 else None,
                verified=not ask and not status['pending'] and not status['missing'] and work['state']=='matches',
                missing=status['missing'],coverage=status['coverage'],
                action='clarify' if ask else 'check_version' if work['state']!='matches' else 'flow')
