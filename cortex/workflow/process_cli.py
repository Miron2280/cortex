"""Права на запуск и принятие результатов не передаются инструментам модели."""
from contextlib import closing
import sys
from cortex.agents.developer import authorization,develop
from cortex.workflow.handoff import adopt,trusted_test,candidate
from cortex.index.store import connect,project


def inspect(folder,name,id,show=False,model=''):
    with closing(connect(folder)) as db,db:
        db.execute('BEGIN')
        from cortex.agents.developer import packet,lookup
        p=project(db,name)
        info=authorization(db,p,id,model)
        if show:
            info['request']=packet(db,p,lookup(db,p,id))
        return info


def bind(folder,name,**args):
    with closing(connect(folder)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        return adopt(db,project(db,name),**args)


def export(folder,name,id,checksum):
    with closing(connect(folder)) as db,db:
        db.execute('BEGIN')
        val=candidate(db,project(db,name),id)
        if val['checksum']!=checksum:
            raise ValueError('Проверьте отпечаток')
        patch=db.execute('SELECT diff FROM changesets WHERE job_id=?',(id,)).fetchone()[0]
    sys.stdout.buffer.write(patch.encode())
    raise SystemExit(0)


def register_developer(commands):
    table={'packet':inspect,'develop':develop,'adopt':bind,'verify':trusted_test,'export-patch':export}
    for key in table:
        cmd=commands.add_parser(key)
        cmd.add_argument('id')
        if key in ('packet','develop'):
            cmd.add_argument('--model',default='',help='OpenRouter: vendor/model; меняет отпечаток')
        if key=='packet':
            cmd.add_argument('--show',action='store_true')
        if key=='develop':
            cmd.add_argument('--approval',required=True)
            cmd.add_argument('--python',default='')
            cmd.add_argument('--allow-external',action='store_true')
        if key in ('adopt','export-patch'):
            cmd.add_argument('checksum')
        if key=='adopt':
            cmd.add_argument('expected_sha')
        if key=='verify':
            cmd.add_argument('--trust-commit',required=True)
    return table


def register(commands):
    table=register_developer(commands)
    from cortex.integrations import gitlab_ci
    from cortex.release import discovery, release_gate, bootstrap
    table.update(blueprint=bootstrap.blueprint,materialize=bootstrap.materialize)
    for key in ('blueprint','materialize'):
        cmd=commands.add_parser(key)
        cmd.add_argument('id')
        if key=='materialize':
            cmd.add_argument('--approval',required=True)
            cmd.add_argument('--parent',required=True)
    table['confirm-live']=release_gate.live
    cmd=commands.add_parser('confirm-live')
    cmd.add_argument('task')
    cmd.add_argument('version',type=int)
    cmd.add_argument('expected_sha')
    cmd.add_argument('ref')
    cmd.add_argument('note')
    table['collect']=discovery.collect
    cmd=commands.add_parser('collect')
    cmd.add_argument('task')
    cmd.add_argument('expected_sha')
    cmd.add_argument('version',type=int)
    cmd.add_argument('keys',nargs='+')
    table['gitlab-ci']=gitlab_ci.verify
    cmd=commands.add_parser('gitlab-ci')
    cmd.add_argument('repo_id',type=int)
    cmd.add_argument('pipeline',type=int)
    cmd.add_argument('ref')
    cmd.add_argument('expected_sha')
    cmd.add_argument('--python',required=True)
    cmd.add_argument('--deploy',type=int,default=0)
    cmd.add_argument('--job-name',default='')
    from cortex.release import assembly
    table.update(team=assembly.team,assemble=assembly.assemble)
    cmd=commands.add_parser('team')
    cmd.add_argument('--python',required=True)
    cmd.add_argument('approvals',nargs='+')
    cmd=commands.add_parser('assemble')
    cmd.add_argument('approval')
    cmd.add_argument('ids',nargs='+')
    from cortex.release import delivery
    from cortex.integrations import source_lookup
    table.update(lookup=source_lookup.search,stage=delivery.publish_local)
    cmd=commands.add_parser('lookup')
    cmd.add_argument('task')
    cmd.add_argument('version',type=int)
    cmd.add_argument('expected_sha')
    cmd.add_argument('--python',required=True)
    cmd.add_argument('--public-query',required=True)
    cmd=commands.add_parser('stage')
    cmd.add_argument('batch')
    cmd.add_argument('target')
    cmd.add_argument('approval')
    cmd.add_argument('destination')
    from cortex.release import exchange
    table.update(hub=exchange.init_hub,sync=exchange.sync)
    commands.add_parser('hub').add_argument('hub')
    cmd=commands.add_parser('sync')
    cmd.add_argument('task')
    cmd.add_argument('hub')
    cmd.add_argument('--direction',choices=('plan','push','pull'),default='plan')
    cmd.add_argument('--approval',default='')
    from cortex.workflow import rollup
    table['bind-batch']=rollup.bind
    cmd=commands.add_parser('bind-batch')
    cmd.add_argument('batch')
    cmd.add_argument('expected_sha')
    from cortex.integrations import publication
    table['draft-mr']=publication.publish
    cmd=commands.add_parser('draft-mr')
    cmd.add_argument('batch')
    cmd.add_argument('target')
    cmd.add_argument('repo_id',type=int)
    cmd.add_argument('--python',required=True)
    cmd.add_argument('--approval',default='')
    from cortex.quality import runtime_probe
    table['check-local']=runtime_probe.probe
    cmd=commands.add_parser('check-local')
    cmd.add_argument('batch')
    cmd.add_argument('tip')
    cmd.add_argument('port',type=int)
    cmd.add_argument('path')
    cmd.add_argument('expected')
    return table
