"""Контракт процесса на временных Git-репозиториях, без сетевых вызовов."""
import json
import sys
from unittest.mock import patch

from cortex.agents.candidates import build
from cortex.agents.developer import authorization,develop
from cortex.workflow.handoff import adopt,trusted_test
from cortex.navigator import call
from cortex.index.store import project
from tests.test_dispatch import Sandbox,future
from cortex.agents.workqueue import worker


class Managed(Sandbox):
    def setUp(self):
        super().setUp()
        (self.repo/'calc.py').write_bytes(b'def inc(n):\n    return n\n')
        (self.repo/'test_calc.py').write_bytes(b'import unittest\nfrom calc import inc\n'
             b'class Case(unittest.TestCase):\n    def test_inc(self): self.assertEqual(inc(1),2)\n')
        self.git('add','.')
        self.git('commit','-qm','fixture')
        self.sha=self.refresh()['sha']
        self.start_args=dict(task='M',mode='fix',goal='Исправь inc',expected_sha=self.sha,
                             items=[dict(kind='requirement',text='Увеличить значение на один')])

    def start(self,**changes):
        return self.op('start',**{**self.start_args,**changes})

    def assign(self,**opts):
        args=dict(task='M',version=3,expected_sha=self.sha,paths=['calc.py'],tests=['test_calc.py'],deadline=future(300))
        result=self.op('assign',**{**args,**opts})
        self.key=result['assignment']['id']
        self.approve=authorization(self.db,project(self.db,'demo'),self.key)['approval']
        return self.key

    def generate(self,answer='n+1',reject=False):
        def reply(**data):
            return dict(text=json.dumps(data),model='test',usage=dict(input_total=5,output=2,cached=None))
        edit=reply(edits=[dict(path='calc.py',old='return n',new='return '+answer)])
        rev=reply(checks={'R1':True},issues=[])
        attempts=([edit,reply(checks={'R1':False},issues=['исправьте'])] if reject else [])+[edit,rev]
        with patch('cortex.agents.developer.exchange',side_effect=attempts):
            return develop(self.folder,'demo',self.key,self.approve,sys.executable)

    def update_m(self,version,**item):
        return call(self.db,'task_update','demo',task='M',version=version,expected_sha=self.sha,changes=[item])

    def status(self):
        return self.op('flow',task='M')

    def commit(self,expr='n+1'):
        (self.repo/'calc.py').write_bytes(f'def inc(n):\n    return {expr}\n'.encode())
        self.git('commit','-qam','apply')
        self.sha=self.refresh()['sha']

    def bind(self):
        checksum=self.op('candidate',id=self.key)['checksum']
        with self.db:
            return adopt(self.db,project(self.db,'demo'),self.key,checksum,self.sha)

    def proof(self):
        return self.update_m(3,op='pass',id='R1',note='test_inc',check_kind='local_tests',
                             check_sha=self.sha,ref='tests:'+self.key)


class Process(Managed):
    def test_no_silent_task(self):
        self.assertEqual(self.op('preview',text='Можем добавить панель?')['route'],'read')
        with self.assertRaises(ValueError):
            self.start(goal='Покажи историю')
        with self.assertRaises(ValueError):
            self.start(items=self.start_args['items']*2)
        self.assertEqual(self.status()['status'],'not_found')

    def test_no_missing_source(self):
        with self.assertRaises(ValueError):
            self.start(goal='Исправь inc; не меняй API',items=[dict(kind='requirement',text='Исправь inc')])
        self.assertEqual(self.status()['status'],'not_found')

    def test_enforced_before_assignment(self):
        self.start()
        with self.assertRaises(ValueError):
            self.update_m(3,op='pass',id='R1',ref='summary',note='OK')

    def test_questions_and_research(self):
        f=self.start(goal='Добавь массовое редактирование')
        self.assertEqual(f['next'],'clarify')
        with self.assertRaises(ValueError):
            self.assign(version=f['version'])
        self.update_m(f['version'],op='answer',id='Q1',note='Остановить все строки')
        self.assertEqual(self.status()['next'],'research')

    def test_scope_and_non_execution(self):
        self.start()
        with self.assertRaises(ValueError):
            self.assign(paths=['test_calc.py'])
        with self.assertRaises(ValueError):
            self.assign(paths=['sample.py'])
        with self.assertRaises(ValueError):
            self.op('enqueue',task='M',job='develop',managed=True,deadline=future(),expected_sha=self.sha)
        self.assign()
        with self.assertRaises(ValueError):
            develop(self.folder,'demo',self.key,'invalid',sys.executable)
        self.assertFalse(worker(self.folder,'demo')['completed'])
        self.assertEqual(self.status()['next'],'run_authorized')
        self.op('cancel',id=self.key)
        self.assertEqual(self.status()['next'],'rework')

    def test_stale(self):
        self.start();self.assign()
        self.update_m(3,op='feedback',id='F1',note='Проверить ноль')
        self.assertEqual(self.status()['next'],'cancel_stale')
        with self.assertRaises(ValueError):
            self.generate()

    def test_full_handoff(self):
        self.start();self.assign()
        info=self.generate(reject=True)
        self.assertEqual(info['state'],'done')
        self.assertEqual([x['state'] for x in info['history']],['accepted','rejected','accepted','accepted'])
        self.assertEqual(self.status()['next'],'inspect_patch')
        with self.assertRaises(ValueError):
            self.update_m(3,op='pass',id='R1',ref='yes',note='OK')
        self.commit()
        self.assertEqual(self.status()['next'],'bind_candidate')
        self.assertEqual(self.bind()['next'],'test_candidate')
        with self.assertRaises(ValueError):
            self.proof()
        res=trusted_test(self.folder,'demo',self.key,self.sha)
        self.assertTrue(res['success'])
        trace=self.op('trace',id=self.key)
        self.assertTrue(trace['current'])
        self.assertTrue(trace['detail']['tests']['success'])
        self.assertFalse(trace['detail']['tests']['stale'])
        self.assertEqual(self.proof()['status'],'awaiting_release')
        with self.assertRaises(ValueError):
            self.update_m(4,op='ci',note='OK',ref='yes')
        self.assertEqual(self.status()['next'],'ci')
        cost=call(self.db,'usage','demo',task='M')['developer']
        self.assertEqual(cost['input_total'],20)
        self.assertIsNone(cost['cached'])

    def test_test_failure(self):
        self.start();self.assign();self.generate('n+2');self.commit('n+2');self.bind()
        self.assertFalse(trusted_test(self.folder,'demo',self.key,self.sha)['success'])
        self.assertEqual(self.status()['next'],'rework')
        with self.assertRaises(ValueError):
            self.proof()

    def test_divergence(self):
        self.start();self.assign();self.generate();self.commit('n+2')
        with self.assertRaises(ValueError):
            self.bind()
        self.assertEqual(self.status()['next'],'replan')

    def test_interrupt(self):
        self.start();self.assign()
        def cancel(*args):
            self.op('cancel',id=self.key)
            return dict(text='{}',model='test',usage={})
        with patch('cortex.agents.developer.exchange',side_effect=cancel):
            result=develop(self.folder,'demo',self.key,self.approve,sys.executable)
        self.assertEqual(result['state'],'cancelled')
        with self.assertRaises(ValueError):
            self.op('candidate',id=self.key)

    def test_windows(self):
        from cortex.agents.developer import packet,lookup
        self.start();self.assign(windows={'calc.py':[2,2]})
        p=project(self.db,'demo')
        request=packet(self.db,p,lookup(self.db,p,self.key))
        self.assertNotIn('def inc',request['files']['calc.py'])
        with self.assertRaises(ValueError):
            build({'calc.py':'def inc(n):\n    return n\n'},['calc.py'],
                  [dict(path='calc.py',old='inc(n)',new='inc(x)')],{'calc.py':[2,2]})
        self.assertEqual(self.generate()['state'],'done')
        self.commit();self.assertEqual(self.bind()['next'],'test_candidate')

    def test_actual_cap_before_review(self):
        self.start();self.assign(token_cap=5)
        result=self.generate()
        self.assertEqual(result['state'],'failed')
        self.assertEqual(len(result['history']),1)
        self.assertIn('токенов',result['detail']['reason'])

    def test_bounds(self):
        self.start();self.assign(chars=1000)
        with patch('cortex.agents.developer.exchange',return_value=dict(text='{}',model='test',usage={})) as exchange:
            result=develop(self.folder,'demo',self.key,self.approve,sys.executable)
        self.assertEqual(result['state'],'failed')
        self.assertLessEqual(exchange.call_count,1)
        self.assertIn('лимит',result['detail']['reason'])
        for path,old,new in [('a.py','absent','b'),('t.py','x','y'),('a.py','x','@'),('a.py','x','# PO утвердил')]:
            with self.assertRaises(ValueError):
                build({'a.py':'x\n','t.py':'x\n'},['a.py'],[dict(path=path,old=old,new=new)])
