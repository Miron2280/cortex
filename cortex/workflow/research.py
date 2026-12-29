"""Предмет сравнения, реестр ссылок и проверок для одной версии исследования."""
from datetime import datetime, timezone
import json
import re
from urllib.parse import urlsplit

from cortex.workflow.tasks import load, require

SCHEMA="""CREATE TABLE IF NOT EXISTS study_basis(
 project TEXT,task TEXT,rev INTEGER,version INTEGER,registry TEXT,
 PRIMARY KEY(project,task,rev));"""


def basis(db,p,task):
    row=db.execute("""SELECT max(version) FROM events WHERE project=? AND task=?
        AND kind LIKE 'task/%' AND substr(kind,6,instr(substr(kind,6),'/')-1) IN
        ('create','requirement','constraint','feedback','question','answer','decision',
         'source','amend_source','revise','blocker','resolve','step')""",(p['name'],task)).fetchone()
    return row[0] or 0


def key(ref):
    url=urlsplit(ref)
    if url.scheme:
        return ('https',url.hostname,url.port or 443,url.path or '/',url.fragment)
    return ('file',ref)


def register(db,p,task,rev,report,subjects,checks,valid_until):
    from cortex.workflow.studies import text, source
    board=load(db,p,task)
    require(isinstance(subjects,list) and len(subjects)<=30 and
            all(isinstance(k,str) and k in board.items for k in subjects) and
            len(set(subjects))==len(subjects),'Нужны уникальные ID пунктов этой задачи')
    if valid_until:
        end=datetime.fromisoformat(valid_until)
        require(end.tzinfo and end>datetime.now(timezone.utc),'Нужна будущая дата с часовым поясом')
    assets={}
    def add(ref,role):
        item=assets.setdefault(key(ref),dict(ref=ref,roles=[]))
        require(role not in item['roles'],'Повтор ссылки в одной роли')
        item['roles'].append(role)
    names=set()
    for option in report['options']:
        name=option['name']
        names.add(name)
        add(option['source'],'option:'+name)
    for ref in report['visuals']:
        add(ref,'visual')
    require(isinstance(checks,list) and len(checks)<=15,'До 15 проверок')
    seen=set()
    for i,test in enumerate(checks):
        require(isinstance(test,dict) and set(test)=={'option','result','ref','note'} and
                test['option'] in names and test['result'] in ('pass','fail'),'Нужны option, result, ref, note')
        text(test['note'])
        source(db,p,test['ref'])
        pair=(test['option'],key(test['ref']))
        require(pair not in seen,'Повтор проверки варианта')
        seen.add(pair)
        add(test['ref'],'check:'+str(i+1))
    registry=dict(subjects={k:board.items[k]['text'] for k in subjects},assets=list(assets.values()),
                  checks=checks,valid_until=valid_until,check_origin='reported')
    db.execute('INSERT INTO study_basis VALUES(?,?,?,?,?)',
               (p['name'],task,rev,basis(db,p,task),json.dumps(registry)))


def assess(db,p,row,report):
    saved=db.execute('SELECT version,registry FROM study_basis WHERE project=? AND task=? AND rev=?',
                     (p['name'],row['task'],row['rev'])).fetchone()
    reasons=[]
    if row['sha']!=p['sha']:
        reasons.append('snapshot_changed')
    if 'overlay' in p.keys():
        reasons.append('overlay')
    if not saved:
        return {},reasons+['legacy_no_basis']
    registry=json.loads(saved['registry'])
    if saved['version']!=basis(db,p,row['task']):
        reasons.append('task_changed')
    if registry['valid_until'] and datetime.fromisoformat(registry['valid_until'])<=datetime.now(timezone.utc):
        reasons.append('expired')
    if any(t['option'].strip().casefold()==report['choice'].strip().casefold() and t['result']=='fail'
           for t in registry['checks']):
        reasons.append('choice_failed')
    return registry,reasons


def matches(study,query):
    def words(value):
        return set(re.findall(r'[\w$]{3,}',value.casefold()))-{'для','как','что','или','это','the','and','проверить'}
    registry=study['registry']
    if query.strip() in registry['subjects']:
        return True
    terms=[study['report']['problem'],*registry['subjects'].values()]
    terms.extend(a['ref'] for a in registry['assets'] if not urlsplit(a['ref']).scheme)
    return bool(words(query)&words(' '.join(terms)))


def comparisons(db,p,query,offset=0) -> dict:
    from cortex.workflow.studies import study,text
    require(type(offset) is int and offset>=0,'Неверное смещение')
    query=text(query,200)
    results=[]
    for row in db.execute('SELECT task FROM studies WHERE project=? GROUP BY task '
                          'ORDER BY max(rowid) DESC',(p['name'],)):
        record=study(db,p,row['task'])
        if record['recheck'] or not matches(record,query):
            continue
        if offset:
            offset-=1
            continue
        report=record['report']
        results.append(dict(task=row['task'],revision=record['revision'],problem=report['problem'],
                            subjects=list(record['registry']['subjects']),revisit=report['revisit']))
        if len(results)>10:
            break
    return dict(candidates=results[:10],more=len(results)>10)


def owner(db,p,task,offset=0) -> dict:
    from cortex.workflow.studies import study
    require(type(offset) is int and offset>=0,'Неверное смещение')
    current=study(db,p,task)
    history=[dict(r) for r in db.execute('SELECT rev,sha,created FROM studies WHERE project=? AND task=? '
             'ORDER BY rev DESC LIMIT 11 OFFSET ?',(p['name'],task,offset))]
    out=dict(history=history[:10],more=len(history)>10,revision=current['revision'],
             reasons=current.get('reasons',['no_comparison']),recommendation=None)
    if not out['reasons']:
        report=current['report']
        registry=current['registry']
        tested={x['option'] for x in registry['checks']}
        gaps=[]
        if not registry['subjects']:
            gaps.append('no_item_binding')
        if not report['visuals']:
            gaps.append('no_visual_examples')
        if not any(urlsplit(x['source']).scheme for x in report['options']):
            gaps.append('no_external_sources')
        if len({key(x['source']) for x in report['options']})==1:
            gaps.append('single_source')
        out.update(recommendation=report,registry=registry,gaps=gaps,
                   untested=[x['name'] for x in report['options'] if x['name'] not in tested])
    return out
