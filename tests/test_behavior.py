"""Проверки влияния на действия и отказов в отдельном каталоге."""
from pathlib import Path
import runpy
import json
from types import SimpleNamespace
import os
import tempfile
from unittest.mock import patch
from tests.test_local import RepoCase
from cortex.agents import behavior
from cortex.agents import continuity
from cortex.index import store


class Control(RepoCase):
    def setUp(self):
        super().setUp()
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        local=Path(folder.name).resolve(strict=True)
        env=patch.dict(os.environ,LOCALAPPDATA=str(local))
        env.start()
        self.addCleanup(env.stop)
        self.local=store.connect(local/'DevSystem')
        self.addCleanup(self.local.close)
        store.index(self.local,'demo',str(self.repo),'HEAD')
        self.sha=store.project(self.local,'demo')['sha']
        continuity.configure(self.local,'demo','enable',self.sha)
        package=Path(__file__).resolve().parents[1]/'extensions/dev-system'
        self.hooks={}
        runpy.run_path(str(package/'__init__.py'))['register'](SimpleNamespace(
            session_cwd=lambda:str(self.repo),register_hook=self.hooks.__setitem__))
        self.ids=dict(session_id='s',turn_id='v',platform='cli')
        self.args=dict(tool_name='read_file',args=dict(path='sample.py'))

    def start(self,mode='guard'):
        behavior.configure(self.local,'demo',mode,self.sha,100,1)
        return self.hooks['pre_llm_call'](**self.ids,user_message='Найди sample и исправь')

    def ask(self,call,**fields):
        return self.hooks['pre_tool_call'](**self.ids,tool_call_id=call,**{**self.args,**fields})

    def done(self,call,status='ok',**fields):
        return self.hooks['transform_tool_result'](**self.ids,tool_call_id=call,result='{"content":"hello"}',
               status=status,**{**self.args,**fields})

    def test_routing(self):
        classifier=runpy.run_path(str(Path(__file__).resolve().parents[1]/'extensions/dev-system/__init__.py'))['classify']
        self.assertEqual(classifier('Независимые тесты. Исправь overlap_minutes.'),dict(route='git',names=['overlap_minutes']))
        self.assertEqual(classifier('Сверь зависимости sample')['route'],'graph')
        self.assertEqual(classifier('Продолжай предыдущую задачу')['route'],'packet')

    def test_change_and_explicit_recovery(self):
        result=self.start()
        self.assertIn('sample.py:1',result['context'])
        self.assertIsNone(self.ask('1'))
        self.done('1','error')
        self.assertIsNone(self.ask('2'))
        self.done('2')
        self.assertIsNone(self.ask('other',args=dict(path='sample.py',offset=2)))
        self.assertEqual(self.ask('3')['action'],'block')
        self.assertIsNone(self.ask('4'))
        self.done('4')
        (self.repo/'sample.py').write_text('def sample():return 2\n')
        self.assertIsNone(self.ask('5'))
        self.assertIsNone(self.ask('6',args=dict(path='../sample.py')))
        self.assertNotIn('hello',str([tuple(x)for x in self.local.execute('SELECT * FROM cx_action')]))

    def test_read_tool_returned_error(self):
        self.start()
        self.ask('one')
        self.hooks['transform_tool_result'](**self.ids,tool_call_id='one',result='{"error":"no file"}',
              status='ok',**self.args)
        self.assertIsNone(self.ask('two'))

    def test_budget_and_controls(self):
        self.start()
        d=dict(tool_name='delegate_task',args=dict(tasks=[{}]))
        self.assertIsNone(self.ask('1',**d))
        self.assertEqual(self.ask('2',**d)['action'],'block')
        self.done('1','error',**d)
        self.assertIsNone(self.ask('3',**d))
        self.hooks['post_api_request'](**self.ids,api_request_id='1',usage=dict(input_tokens=95,
            cache_write_tokens=0,cache_read_tokens=99,output_tokens=10))
        self.assertIn('Бюджет',self.ask('4',**d)['message'])
        for control in ('list','stop','steer','continue'):
            self.assertIsNone(self.ask(control,tool_name='delegate_task',args=dict(action=control)))
        self.assertIsNone(self.ask('test',tool_name='terminal',args={}))
        behavior.configure(self.local,'demo','off',self.sha)
        self.assertIsNone(self.ask('5',**d))

    def test_modes(self):
        for mode,advice in (('observe',False),('guide',True)):
            self.ids['turn_id']=mode
            self.start(mode)
            self.ask('1');self.done('1')
            self.assertIsNone(self.ask('2'))
            reply=self.done('2')
            self.assertEqual(bool(reply and json.loads(reply)['cortex_note']),advice)
        with self.assertRaises(ValueError):
            behavior.configure(self.local,'demo','guard','a'*40)
