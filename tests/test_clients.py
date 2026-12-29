"""Изолированные проверки переносимой конфигурации, провайдеров и инженерной памяти."""
import asyncio
import json
import os
import shlex
import sys
import unittest
from unittest.mock import patch

from cortex.integrations import clients
from cortex.agents import model_routes as routes
from cortex.agents.developer import authorization,develop
from cortex.quality.metrics import measure,warnings
from cortex.index.store import project
from tests.test_dispatch import Sandbox
from tests import test_process


class Routes(unittest.TestCase):
    def test_connections(self):
        configs=[]
        for kind in clients.CLIENTS:
            local=clients.connection("base ' and space",kind,shell='sh')
            spec=local['configuration']
            self.assertEqual(shlex.split(local['install'])[-4:],spec['args'])
            configs.append(spec)
            self.assertIn("''",clients.connection("a'b",kind,shell='powershell')['install'])
            remote=clients.connection('local',kind,'cortex-host')
            self.assertFalse(remote['changed'])
            self.assertEqual(remote['configuration']['args'][-2:],['cortex-host','cortex-mcp'])
            self.assertIn('StrictHostKeyChecking=yes',remote['configuration']['args'])
            self.assertNotIn('dev.py',remote['install'])
        self.assertEqual(configs,[configs[0]]*3)
        for host in ['-oProxyCommand=x','a/b','a;b','user@example','a b','a\n']:
            with self.assertRaises(ValueError):
                clients.connection('data','claude',host)

    def test_closed(self):
        for name in ['auto','unsupported/model','qwen/auto:free','qwen/m x','qwen/x?params','qwen/../x']:
            with self.assertRaises(ValueError):
                routes.destination(name)
        for family in routes.FAMILIES:
            self.assertEqual(routes.destination(family+'/sample')['provider'],'openrouter')
        with patch.dict(os.environ,{},clear=True),patch('cortex.agents.model_routes._request') as remote:
            with self.assertRaises(ValueError):
                routes.completion('qwen/sample','policy','text',8)
            remote.assert_not_called()

    def test_route_response(self):
        reply=dict(model='qwen/sample',choices=[dict(message=dict(content='{}'),finish_reason='stop')],
                   usage=dict(prompt_tokens=21,completion_tokens=3,prompt_tokens_details={'cached_tokens':16}))
        with patch('cortex.agents.model_routes.credential',return_value='offline'),patch('cortex.agents.model_routes._request',return_value=reply) as remote:
            self.assertEqual(routes.completion('qwen/sample','rules','test',20)['usage']['cached'],16)
            self.assertEqual(remote.call_count,1)
            args=remote.call_args.args
            self.assertFalse(args[3]['provider']['allow_fallbacks'])
            self.assertNotIn('tools',args[3])
            for broken in [dict(reply,model='qwen/different'),dict(reply,choices=[]),
                           dict(reply,usage={'prompt_tokens':-1}),dict(reply,choices=[{'finish_reason':'length'}])]:
                remote.return_value=broken
                with self.assertRaises(RuntimeError):
                    routes.completion('qwen/sample','rules','test',20)

    def test_fingerprint_and_consent(self):
        case=test_process.Managed()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.start();case.assign()
        name='qwen/sample'
        auth=authorization(case.db,project(case.db,'demo'),case.key,name)
        self.assertNotEqual(case.approve,auth['approval'])
        with patch.dict(os.environ,{},clear=True),patch('cortex.agents.developer.completion') as remote:
            for model,approval,consent in [(name,auth['approval'],False),('qwen/other',auth['approval'],True),
                                           (name,case.approve,True),(name,auth['approval'],True)]:
                with self.assertRaises(ValueError):
                    develop(case.folder,'demo',case.key,approval,model=model,allow_external=consent)
            remote.assert_not_called()
        self.assertEqual(case.db.execute('select count(*) from rounds').fetchone()[0],0)
        self.assertEqual(case.db.execute('select attempts from work where id=?',(case.key,)).fetchone()[0],0)

    def test_comments(self):
        for text in ['PO утвердил','дизайнер попросил','по просьбе Виктора','по решению CTO',
                     'I implemented this','approved by Legal','customer requested','как языковая модель']:
            m=measure('module.py',('# '+text).encode())
            self.assertTrue(m['comments'],text)
            self.assertFalse(list(warnings(m,m)))
        for text in ['Проверка прав менеджера','Team ordering for empty rows','Retry on expired lease','Менеджер читает отчёт']:
            self.assertFalse(measure('module.ts',('// '+text).encode())['comments'],text)


class Engineering(Sandbox):
    def test_connection(self):
        value=asyncio.run(clients.probe(self.folder,'demo'))
        self.assertEqual(set(value['tools']),clients.TOOLS)
        self.assertEqual(value['state']['workspace']['state'],'matches')
        self.assertNotIn('root',value['state']['workspace'])
        with self.assertRaises(ValueError):
            clients.require_project('search','')
        self.assertEqual(clients.health(self.folder,'')['projects'],['demo'])

    def test_map(self):
        (self.repo/'flow.py').write_text('def pick(): return 42\ndef route(): return pick()\ndef main(): return route()\n')
        self.git('add','flow.py');self.git('commit','-qm','functions');self.refresh()
        g=self.op('map',symbol='pick',path='flow.py')
        self.assertEqual([x['symbol'] for x in g['nodes']],['pick','route','main'])
        self.assertEqual([(x['src'],x['dst']) for x in g['edges']],[(1,0),(2,1)])
        self.assertIn('node_limit',self.op('map',symbol='pick',limit=2)['gaps'])
        with self.assertRaises(ValueError):
            self.op('map',symbol='pick',depth=4)

    def test_continuity(self):
        self.update(1,dict(op='requirement',id='R1',note='input contract'),dict(op='question',id='Q1',note='empty?'),
                    dict(op='feedback',id='F1',note='handle empty'),dict(op='decision',note='default'),
                    dict(op='lesson',id='input',note='use examples',ref='README.md'))
        state=self.op('handover',task='T',version=6,expected_sha=self.sha)
        self.assertEqual(state['question']['id'],'Q1')
        with self.assertRaises(ValueError):
            self.op('handover',task='T',version=4)
        self.update(6,dict(op='answer',id='Q1',note='no'),dict(op='retire',id='input',note='old'))
        self.assertIsNone(self.op('handover',task='T')['question'])
        report=self.op('retrospective',task='T')
        self.assertEqual(report['lesson_count'],0)
        self.assertTrue(report['prompts'])
        self.assertIsNone(report['measured'])
        (self.repo/'sample.py').write_text('pass')
        self.assertEqual(self.op('handover',task='T')['blocked'],'verify_worktree')
