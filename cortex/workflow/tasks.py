"""Состояние задачи выводится из журнала. Произвольной установки статуса нет."""
import re
import json
from cortex.quality import evidence
from dataclasses import dataclass, field

from cortex.index.brief import workspace
from cortex.index.store import clean

PREFIX = 'task/'
ITEMS = {'requirement':'R','constraint':'C','feedback':'F','question':'Q',
         'blocker':'B','step':'P'}
RESOLUTIONS = {'question':'answer','blocker':'resolve'}
MODES = {'research','fix','feature'}
RELEASE = ('ci','deploy','live')


def require(ok, message):
    if not ok:
        raise ValueError(message)


@dataclass
class Board:
    task: str
    sha: str
    version: int = 0
    mode: str = ''
    goal: str = ''
    items: dict = field(default_factory=dict)
    source: dict = field(default_factory=dict)
    gates: dict = field(default_factory=dict)
    closed: dict = field(default_factory=dict)
    decisions: list = field(default_factory=list)

    def apply(self, op, key, note, sha):
        self.version += 1
        event = dict(version=self.version,sha=sha,note=note)
        if op == 'create':
            self.mode, self.goal = key, note
        elif op in ('source','amend_source'):
            self.source[key]=note
        elif op in ITEMS:
            self.items[key] = dict(kind=op,text=note)
        elif op == 'revise':
            self.items[key]['text'] = note
            self.items[key].pop('result',None)
        elif op in ('pass','fail','answer','resolve'):
            self.items[key]['result'] = dict(op=op,**event)
        elif op in ('decision','rejected'):
            self.decisions.append(dict(kind=op,**event))
        elif op in RELEASE:
            self.gates[op] = event
            for later in RELEASE[RELEASE.index(op)+1:]:
                self.gates.pop(later,None)
        elif op in ('close','accept'):
            self.closed = event
        if op in ('decision','answer','revise','source','amend_source'):
            # Решение могло изменить смысл любого уже проверенного пункта.
            for item in self.items.values():
                if item['kind'] not in RESOLUTIONS and 'result' in item:
                    item['result']['obsolete'] = True
        if op not in (*RELEASE,'close','accept','rejected','lesson','retire'):
            self.gates.clear()
        if op not in ('close','accept','rejected','lesson','retire'):
            self.closed.clear()

    def state(self, item):
        result=item.get('result')
        if not result:
            return 'open'
        if item['kind'] in RESOLUTIONS:
            return 'answered' if item['kind']=='question' else 'resolved'
        if result['op']=='fail':
            return 'failed'
        if result.get('obsolete') or result['sha']!=self.sha:
            return 'stale'
        return 'passed'

    def coverage(self):
        return evidence.reconcile(self.items,self.source.items()) if self.source else None

    def summary(self) -> dict:
        pending={k:self.state(v) for k,v in self.items.items()
                 if self.state(v) in ('open','stale','failed')}
        coverage=self.coverage()
        missing=['coverage'] if coverage and not coverage['ok'] else []
        if self.mode and not any(i['kind']=='requirement' for i in self.items.values()):
            missing.append('requirement')
        if self.mode in ('fix','feature'):
            missing.extend(k for k in RELEASE if self.gates.get(k,{}).get('sha')!=self.sha)
        if not self.mode:
            status='journal' if self.version else 'not_found'
        elif any(k.startswith(('B','Q')) for k in pending):
            status='blocked'
        elif pending or 'requirement' in missing or 'coverage' in missing:
            status='in_progress'
        elif missing:
            status='awaiting_release'
        elif self.closed.get('sha')==self.sha:
            status='closed'
        else:
            status='awaiting_owner' if self.mode=='feature' else 'ready_to_close'
        return dict(task=self.task,version=self.version,mode=self.mode,status=status,
                    pending=pending,missing=missing,coverage=coverage)


def load(db,p,task):
    require(re.fullmatch(r'[\w.-]{1,80}',task),'Некорректный ID задачи')
    board=Board(task,p['sha'])
    rows=db.execute('SELECT version,kind,note,sha FROM events WHERE project=? AND task=? '
                    'ORDER BY version',(p['name'],task))
    for row in rows:
        if row['kind'].startswith(PREFIX):
            _,op,key=row['kind'].split('/')
            board.apply(op,key,row['note'],row['sha'])
        else:
            board.version=row['version']
    return board


def task_status(db,p,task,offset=0):
    require(offset>=0,'Неверное смещение')
    board=load(db,p,task)
    info=board.summary()
    from cortex.workflow.flow import route
    control=route(db,p,task) if board.mode else {}
    keys=list(board.items)
    for key in keys[offset:offset+8]:
        result=board.items[key].get('result')
        if result and result['op'] in ('pass','fail'):
            evidence.attach(db,p,board,result)
    for event in board.gates.values():
        evidence.attach(db,p,board,event)
    from cortex.business.memory import hints
    topic=' '.join([board.goal, *(board.items[k]['text'] for k in keys[:24])])[:3000]
    tips=hints(db,p,question=topic)[:4] if topic.strip() else []
    return dict(**info,business=tips,next=control.get('next'),job=(control.get('assignment') or {}).get('id'),workspace=workspace(p)['state'],goal=board.goal,items={k:dict(**board.items[k],state=board.state(board.items[k]))
        for k in keys[offset:offset+8]},next_offset=offset+8 if offset+8<len(keys) else None,
        decisions=board.decisions[-3:],release=board.gates,closure=board.closed,
        evidence_source='inspect evidence.origin: reported, local checks, GitLab, operator')


def validate(board,op,key):
    info=board.summary()
    if op=='create':
        require(not board.mode and key in MODES,'Нужен новый план research, fix или feature')
        return
    require(board.mode,'Сначала create')
    if op in ('source','amend_source'):
        require(evidence.source_id(key) and (key in board.source)==(op=='amend_source'),
                'Неверный ID, повтор или нет исходного пункта')
        return
    if op in ('lesson','retire'):
        require(re.fullmatch(r'[\w.-]{2,64}',key),'Нужна тема без пробелов')
        return
    if op in ITEMS:
        require(re.fullmatch(ITEMS[op]+r'[1-9]\d{0,5}',key) and key not in board.items,
                'Неверный или занятый ID пункта')
        return
    if op in ('revise','answer','resolve','pass','fail'):
        require(key in board.items,'Неизвестный пункт')
        kind=board.items[key]['kind']
        if op!='revise':
            allowed=[RESOLUTIONS[kind]] if kind in RESOLUTIONS else ['pass','fail']
            require(op in allowed,'Тип подтверждения не подходит к пункту')
        return
    require(not key,'Лишний ID пункта')
    if op in RELEASE:
        require(board.mode!='research' and not info['pending'] and not {'coverage','requirement'}.intersection(info['missing']),
                'Сначала нужны требования и проверки всех пунктов')
        require(not set(RELEASE[:RELEASE.index(op)]).intersection(info['missing']),
                'Порядок подтверждений: ci, deploy, live')
    elif op in ('close','accept'):
        expected='awaiting_owner' if op=='accept' else 'ready_to_close'
        require(info['status']==expected,'Закрытие запрещено: '+str(info))
    else:
        require(op in ('decision','rejected'),'Неизвестная операция')


def append(db,p,board,op,key,note):
    require(isinstance(note,str) and 1<=len(note.strip())<=800 and clean(note)==note,
            'Нужны описание или основание без чувствительных данных, до 800 символов')
    validate(board,op,key)
    if op in ('close','accept','deploy','ci','live','pass'):
        from cortex.workflow.checkpoints import tensions
        require(not tensions(board),'Сначала устраните противоречия через revise')
    if op in ('pass','accept','close',*RELEASE):
        from cortex.workflow.flow import guard
        guard(db,p,board.task,op)
    board.apply(op,key,note.strip(),p['sha'])
    db.execute('INSERT INTO events(project,task,version,sha,kind,note) VALUES(?,?,?,?,?,?)',
        (p['name'],board.task,board.version,p['sha'],PREFIX+op+'/'+key,note.strip()))


def task_update(db,p,task,version,expected_sha,changes) -> dict:
    board=load(db,p,task)
    require(version==board.version and expected_sha==p['sha'],'Версия задачи или SHA изменились')
    require(isinstance(changes,list) and 1<=len(changes)<=40,'Нужно 1–40 изменений')
    for change in changes:
        require(isinstance(change,dict) and {'op','note'}<=set(change)<={'op','note','id','ref','check_kind','check_sha'}
                and all(isinstance(x,str) for x in change.values()),'Нужны op, note и при необходимости id')
        op=change['op']
        require(op!='accept','Личная приёмка недоступна через MCP')
        note=change['note']
        proof=None
        if op not in ('pass','fail',*RELEASE):
            require(not {'check_kind','check_sha'}.intersection(change),'Лишние поля проверки')
        if op in ('pass','fail','lesson',*RELEASE):
            ref=change.get('ref','').strip()
            require(note.strip() and 3<=len(ref)<=300 and '\n' not in ref,
                    'Нужны результат и ref: команда, путь к отчёту или ID проверки')
            if op!='lesson':
                proof=evidence.proof(db,p,dict(change,_task=task))
                if op in ('pass','ci','deploy','live'):
                    from cortex.workflow.flow import latest
                    if latest(db,p,task):
                        require(op!='live','Проверка сервиса фиксируется отдельно через CLI')
                        required={'ci':'gitlab_mcp','deploy':'gitlab_deploy_job','pass':'trusted_local_tests'}[op]
                        require(proof['origin']==required,'Требуется проверенное свидетельство: '+required)
            note=note.strip()+'\nref: '+ref
        else:
            require('ref' not in change,'Лишнее поле ref')
        append(db,p,board,op,change.get('id',''),note)
        if proof:
            db.execute('INSERT INTO proofs VALUES(?,?,?,?)',
                       (p['name'],task,board.version,json.dumps(proof)))
    if board.mode!='research' and any(x['op'] in ('pass',*RELEASE,'close') for x in changes):
        require(workspace(p)['state']=='matches','Подтверждения требуют чистого дерева на SHA индекса')
    return board.summary()


def accept(db,p,task,version,expected_sha,note):
    board=load(db,p,task)
    require(version==board.version and expected_sha==p['sha'],'Проверьте версию и SHA')
    require(workspace(p)['state']=='matches','Проверьте рабочую копию')
    append(db,p,board,'accept','',note)
    return board.summary()
