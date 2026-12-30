"""Портфель до первого коммита: уточнения и история не зависят от существования проекта."""
import json
import re
from cortex.agents.candidates import digest
from cortex.index.store import clean
from cortex.workflow.tasks import require
from cortex.workflow import workspaces

SCHEMA=workspaces.SCHEMA+"""
CREATE TABLE IF NOT EXISTS product_ideas(id TEXT PRIMARY KEY, version INTEGER, state TEXT,
 body TEXT, project TEXT, updated TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS product_history(id TEXT,version INTEGER,state TEXT,body TEXT,
 project TEXT,updated TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(id,version));
"""
QUESTIONS={
 'user':'Кто будет пользоваться продуктом первым?',
 'problem':'Какую проблему решаем и как её обходят сейчас?',
 'outcome':'Какой результат пользователь должен получить в первом сквозном сценарии?',
 'success':'Как отличим полезный результат от неудачного?',
 'excluded':'Что намеренно не входит в первую версию?',
 'constraints':'Где работает продукт и какие есть ограничения по данным и расходам?',
 'decision':'Какие варианты сравнили, какой выбрали и почему?',
 'features':'Какие требования войдут в первый работающий сценарий?',
 'examples':'Какие обычные и граничные примеры проверят этот сценарий?',
}


def validate_id(key):
    require(isinstance(key,str) and re.fullmatch('[a-z][a-z0-9_-]{1,48}',key) and
            not re.fullmatch('con|prn|aux|nul|com[0-9]|lpt[0-9]',key),'Нужен короткий идентификатор продукта')


def prose(text):
    require(isinstance(text,str) and 1<=len(text.strip())<=500 and clean(text)==text and
            not any(ord(c)<32 for c in text),'Нужен ответ в одну строку без секретов')
    return text.strip()


def validate(body):
    require(isinstance(body,dict) and set(body)<=set(QUESTIONS)|{'idea','template'} and 'idea' in body,'Проверьте поля идеи')
    require(body.get('template','brief') in ('brief','python','typescript'),'Неизвестный шаблон')
    for key in set(body)-{'features','examples'}:
        prose(body[key])
    if 'features' in body:
        items=body['features']
        require(isinstance(items,list) and 1<=len(items)<=8 and len({prose(t).casefold() for t in items})==len(items),
                'Нужно 1–8 уникальных требований')
    if 'examples' in body:
        examples=body['examples']
        require(isinstance(examples,list) and 2<=len(examples)<=16,'Нужны минимум два проверяемых примера')
        covered,inputs=set(),set()
        for case in examples:
            require(isinstance(case,dict) and set(case)=={'item','input','expected'} and type(case['item']) is int
                    and 1<=case['item']<=len(body.get('features',[])),'Пример должен указывать номер требования от 1')
            value=json.dumps(case,ensure_ascii=False,allow_nan=False,sort_keys=True)
            require(len(value)<=1200 and clean(value)==value,'Проверьте содержимое примера')
            key=json.dumps(case['input'],sort_keys=True)
            require(key not in inputs,'Входы примеров должны различаться')
            inputs.add(key)
            covered.add(case['item'])
        require(len(covered)==len(body['features']),'Не все требования имеют проверку')


def stage(body):
    for phase,fields in [('discovery',('user','problem','outcome','success')),('scope',('excluded','constraints','features')),
                         ('compare',('decision',)),('prototype',('examples',))]:
        pending={k:QUESTIONS[k] for k in fields if k not in body}
        if pending:
            return phase,pending
    if not body.get('template'):
        return 'stack',{'template':'Как подготовить первый шаг: только спецификация, Python или TypeScript?'}
    return 'ready',{}


def present(row):
    body=json.loads(row['body'])
    questions=stage(body)[1]
    return dict(id=row['id'],version=row['version'],state=row['state'],body=body,
                ask_next=next(iter(questions.values()),None),
                linked_project=row['project'],questions=questions,updated=row['updated'],
                fingerprint=digest(json.dumps([row['id'],row['version'],body],sort_keys=True)))


def idea(db,id,version=0):
    validate_id(id)
    row=(db.execute('SELECT * FROM product_history WHERE id=? AND version=?',(id,version)) if version else
         db.execute('SELECT * FROM product_ideas WHERE id=?',(id,))).fetchone()
    require(row,'Неизвестный продукт или версия')
    return present(row)


def save(db,id,version,body,state,project=None):
    value=json.dumps(body,ensure_ascii=False,sort_keys=True,allow_nan=False)
    if version:
        require(db.execute('UPDATE product_ideas SET version=version+1,state=?,body=?,project=?,updated=CURRENT_TIMESTAMP '
                           'WHERE id=? AND version=?',(state,value,project,id,version)).rowcount,'Изменена версия продукта')
    else:
        require(db.execute('INSERT OR IGNORE INTO product_ideas(id,version,state,body) VALUES(?,1,?,?)',
                           (id,state,value)).rowcount,'Идея уже есть')
    db.execute('INSERT INTO product_history SELECT * FROM product_ideas WHERE id=?',(id,))
    return idea(db,id)


def propose(db,id,text):
    from cortex.workflow.intake import assess
    validate_id(id)
    hint=assess(prose(text)) or {}
    require(hint.get('suggested')=='product' and not hint.get('read_only') and not text.strip().endswith('?'),
            'Для создания нужна явная постановка нового продукта, а не вопрос')
    require(not db.execute('SELECT 1 FROM projects WHERE name=? COLLATE NOCASE',(id,)).fetchone(),'Имя проекта занято')
    workspaces.unique(db,id,text)
    return save(db,id,0,dict(idea=text),'discovery')


def refine(db,id,version,answers):
    previous=idea(db,id)
    require(previous['version']==version and previous['state'] not in ('linked','creating'),'Идея изменилась или связана')
    require(isinstance(answers,dict) and answers and set(answers)<=set(QUESTIONS)|{'template'},'Нужны ответы на вопросы продукта')
    body=dict(previous['body'])
    if any(k in answers and answers[k]!=body.get(k) for k in ('user','problem','outcome','success','constraints','features')):
        for key in ('decision','examples'):
            body.pop(key,None)
    for k,v in answers.items():
        if v is None:
            body.pop(k,None)
        else:
            body[k]=v
    validate(body)
    require(body!=previous['body'],'Ответы не изменились')
    return save(db,id,version,body,stage(body)[0])


def portfolio(db,offset=0):
    require(type(offset) is int and offset>=0,'Проверьте смещение')
    rows=db.execute('SELECT * FROM product_ideas ORDER BY updated DESC,id LIMIT 11 OFFSET ?',(offset,)).fetchall()
    return dict(items=[dict(id=r['id'],version=r['version'],state=r['state'],project=r['project'],
                            goal=json.loads(r['body'])['idea'][:140]) for r in rows[:10]],more=len(rows)>10)


OPERATIONS={'workspace_lookup':workspaces.lookup,'idea':idea,'portfolio':portfolio,'propose':propose,'refine':refine}


def call(db,op,params):
    with db:
        db.execute('BEGIN IMMEDIATE' if op in ('propose','refine') else 'BEGIN')
        require(isinstance(params,dict),'Нужен объект параметров')
        return OPERATIONS[op](db,**params)
