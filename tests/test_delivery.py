"""Групповая разработка, локальная ветка, повтор после неудачи и обмен требованиями."""
from contextlib import closing
import json
from pathlib import Path
import sys
import threading
from unittest.mock import patch

from cortex.release.assembly import team,bundle,assemble
from cortex.release.bootstrap import command
from cortex.release.delivery import prepare,publish_local
from cortex.agents.developer import authorization,develop
from cortex.release.exchange import init_hub,sync
from cortex.navigator import call
from cortex.index.store import connect,index,project,git
from tests.test_dispatch import future
from tests.test_process import Managed


class Delivery(Managed):
    def setUp(self):
        super().setUp()
        (self.repo/'extra.py').write_bytes(b'def inc(n):\n    return n\n')
        (self.repo/'test_extra.py').write_bytes((self.repo/'test_calc.py').read_bytes().replace(b'from calc',b'from extra'))
        self.git('add','.')
        self.git('commit','-qm','separate work')
        self.sha=self.refresh()['sha']
        self.start_args['expected_sha']=self.sha
        self.start()
        self.assign(isolated=True,rounds=2)

    def reply(self,policy,text,timeout) -> dict:
        body=json.loads(text)
        result=(dict(checks={'R1':True},issues=[]) if 'patch' in body else dict(edits=[dict(
                path=body['editable'][0],old='return n',new='return n+1')]))
        return dict(text=json.dumps(result),model='test',usage={'input_total':7,'output':3})

    def test_isolated_rework(self):
        def first_invalid(python,policy,text,timeout):
            info=self.reply(policy,text,timeout)
            if json.loads(text).get('feedback')=='':
                info['text']=info['text'].replace('n+1','n+2')
            return info
        with patch('cortex.agents.developer.exchange',side_effect=first_invalid):
            result=develop(self.folder,'demo',self.key,self.approve,sys.executable)
        self.assertEqual(result['state'],'done')
        self.assertEqual(result['history'][0]['state'],'rejected')
        self.assertIn('wrong_result',result['history'][0]['report']['reason'])
        self.assertEqual(result['detail']['experiment']['passed'],1)

    def test_team(self):
        self.start(task='N')
        plan=self.op('assign',task='N',version=3,expected_sha=self.sha,paths=['extra.py'],tests=['test_extra.py'],
                     deadline=future(300),isolated=True)
        other=plan['assignment']['id']
        p=project(self.db,'demo')
        approval=authorization(self.db,p,other)['approval']
        tickets=[self.key+':'+self.approve,other+':'+approval]
        both=threading.Barrier(2,timeout=12)
        def simultaneous(python,policy,text,timeout):
            if 'patch' not in json.loads(text):
                both.wait()
            return self.reply(policy,text,timeout)
        with patch('cortex.agents.developer.exchange',side_effect=simultaneous):
            info=team(self.folder,'demo',tickets,sys.executable)
        self.assertTrue(info['ready'],info)
        ids=[self.key,other]
        batch=bundle(self.db,p,ids)['batch']
        with self.assertRaises(ValueError):
            assemble(self.folder,'demo','wrong',ids)
        result=assemble(self.folder,'demo',batch,ids)
        self.assertEqual(result['files'],['calc.py','extra.py'])
        self.assertEqual(command(self.repo,'rev-parse','HEAD'),self.sha)
        self.assertFalse(git(self.repo,'status','--porcelain'))
        self.assertEqual(command(result['repo'],'rev-parse','HEAD^'),self.sha)
        target=command(self.repo,'branch','--show-current')
        plan=prepare(self.db,p,batch,target)
        root=Path(self.folder)/'staging'/'ready.git'
        with self.assertRaises(ValueError):
            publish_local(self.folder,'demo',batch,target,'wrong',root)
        from cortex.integrations.publication import publish
        with self.assertRaisesRegex(ValueError,'origin'):
            publish(self.folder,'demo',batch,target,99,sys.executable)
        staged=publish_local(self.folder,'demo',batch,target,plan['approval'],root)
        self.assertEqual(command(root,'rev-parse',staged['source']),result['tip'])
        self.assertEqual(command(root,'rev-parse',target),self.sha)
        self.assertIsNone(staged['remote_mr'])
        with self.assertRaises(ValueError):
            publish_local(self.folder,'demo',batch,target,plan['approval'],root)
        from cortex.workflow.rollup import bind
        self.git('fetch','--update-shallow',root.as_posix(),staged['source'])
        self.git('switch','--detach',result['tip'])
        self.refresh()
        self.assertEqual(self.status()['next'],'bind_batch')
        bound=bind(self.folder,'demo',batch,result['tip'])
        self.assertEqual(bound['tasks'],{'M':'test_candidate','N':'test_candidate'})

    def test_conflicting_files(self):
        self.start(task='N')
        plan=self.op('assign',task='N',version=3,expected_sha=self.sha,paths=['calc.py'],tests=['test_calc.py'],
                     deadline=future(300),isolated=True)
        with self.assertRaises(ValueError):
            bundle(self.db,project(self.db,'demo'),[self.key,plan['assignment']['id']],queued=True)

    def test_sync(self):
        other=Path(self.folder)/'other'
        hub=Path(self.folder)/'hub.git'
        self.op('cancel',id=self.key)
        init_hub(self.folder,'demo',hub)
        def transfer(folder,action='plan') -> dict:
            info=sync(folder,'demo','M',hub)
            if action=='plan':
                return info
            return sync(folder,'demo','M',hub,action,info['approval'])
        with closing(connect(other)) as db:
            index(db,'demo',self.repo,'HEAD')
            transfer(self.folder,'push')
            self.assertEqual(transfer(other,'pull')['version'],3)
            self.assertFalse(call(db,'task_status','demo',task='M')['job'])
            call(db,'task_update','demo',task='M',expected_sha=self.sha,version=3,
                 changes=[dict(op='feedback',id='F1',note='Второе мнение')])
            self.update_m(3,op='feedback',id='F1',note='Первое мнение')
            transfer(self.folder,'push')
            self.assertEqual(transfer(other)['action'],'conflict')
            with self.assertRaises(ValueError):
                transfer(other,'pull')
