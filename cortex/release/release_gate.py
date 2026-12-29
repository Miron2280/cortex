"""Отдельное свидетельство проверки сервиса. Не заменяет личную приёмку владельца."""
from contextlib import closing
import json
from cortex.index.brief import workspace
from cortex.integrations.gitlab_ci import deployment,observation
from cortex.index.store import clean,connect,project
from cortex.workflow.tasks import append,load,require


def current(db,p,board):
    for gate in ('ci','deploy'):
        event=board.gates.get(gate)
        if not event:
            continue
        row=db.execute('SELECT body FROM proofs WHERE project=? AND task=? AND version=?',
                       (p['name'],board.task,event['version'])).fetchone()
        proof=json.loads(row[0]) if row else {}
        if gate=='ci' and proof.get('origin')=='gitlab_mcp':
            value=observation(db,p,proof['pipeline'])
        elif gate=='deploy' and proof.get('origin')=='gitlab_deploy_job':
            value=deployment(db,p,proof['job'])
        else:
            return gate
        if value['status']!='success' or value['stale']:
            return gate
    return None


def live(folder,name,task,version,expected_sha,ref,note):
    from cortex.workflow.flow import route
    require(3<=len(ref)<=300 and len(ref.splitlines())==1 and clean(ref)==ref and note.strip(),
            'Укажите основание проверки и фактический результат')
    with closing(connect(folder)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        p=project(db,name)
        board=load(db,p,task)
        require(p['sha']==expected_sha and board.version==version and workspace(p)['state']=='matches',
                'Проверьте версию и SHA')
        require(route(db,p,task)['next']=='live' and not current(db,p,board),'Сначала нужны CI и выкладка')
        append(db,p,board,'live','',note+'\nref: '+ref)
        db.execute('INSERT INTO proofs VALUES(?,?,?,?)',(name,task,board.version,json.dumps(dict(
            origin='operator_attestation',ref=ref,sha=expected_sha,live_verified=False))))
        return board.summary()
