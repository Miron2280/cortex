"""Проверки границ, изоляции и отрицательных ответов внешних адаптеров."""
from http.server import BaseHTTPRequestHandler,HTTPServer
import json
import sys
import threading
import subprocess
from unittest.mock import patch
from cortex.quality.runtime_probe import probe
from cortex.integrations.source_lookup import search,results
from cortex.index.store import project
from tests.test_local import RepoCase
from cortex.navigator import call


class Probes(RepoCase):
    def setUp(self):
        super().setUp()
        self.folder=self.repo.parent
        self.p=project(self.db,'demo')
        self.tip=self.p['sha']
        self.record=dict(tip=self.tip,base=self.tip,batch='unit',repo=str(self.repo),items=[])
        with self.db:
            self.db.execute('INSERT INTO assembled(id,project,base,tip,body) VALUES(?,?,?,?,?)',
                            ('unit','demo',self.tip,self.tip,json.dumps(self.record)))

    def test_loopback(self):
        expected={'sha':self.tip,'result':4}
        class Handler(BaseHTTPRequestHandler):
            def do_GET(handler):
                handler.send_response(200)
                handler.send_header('Content-type','application/json')
                handler.end_headers()
                handler.wfile.write(json.dumps(expected).encode())

            def log_message(handler,format,*args):
                pass
        with HTTPServer(('127.0.0.1',0),Handler) as server:
            th=threading.Thread(target=server.serve_forever,daemon=True)
            th.start()
            try:
                args=(self.folder,'demo','unit',self.tip,server.server_port)
                with self.assertRaises(ValueError):
                    probe(*args,'//foreign',json.dumps(expected))
                self.assertFalse(probe(*args,'/test',json.dumps(dict(expected,result=3)))['matches'])
                self.assertTrue(probe(*args,'/test',json.dumps(expected))['matches'])
                result=call(self.db,'workbench','demo',operation='probe',params=dict(batch='unit'))
                self.assertFalse(result['production'])
            finally:
                server.shutdown()
                th.join(3)

    def test_external_search(self):
        call(self.db,'task_update','demo',task='S',version=0,expected_sha=self.tip,
             changes=[dict(op='create',id='research',note='Внутренняя постановка')])
        args=(self.folder,'demo','S',1,self.tip,sys.executable)
        with patch('cortex.integrations.source_lookup.subprocess.run') as web:
            with self.assertRaises(ValueError):
                search(*args,'https://domain.test/doc')
            web.assert_not_called()
            items=[dict(url='https://example.test/doc?q=foo',title='Test'),dict(url='http://invalid.local/x')]
            web.return_value=subprocess.CompletedProcess([],0,stdout=json.dumps(items).encode())
            data=search(*args,'public query')
            self.assertEqual(web.call_args.kwargs['input'],b'public query')
            self.assertEqual(data['links'],['https://example.test/doc'])
            self.assertEqual(len(results(self.db,self.p,'S')['items']),1)

    def test_no_cli_from_mcp(self):
        for action in ('assemble','stage','lookup','hub','sync','team','draft-mr','check-local','bind-batch','materialize'):
            with self.assertRaises(ValueError):
                call(self.db,'workbench','demo',operation=action,params={})
