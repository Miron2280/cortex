"""Числа ниже — изолированные тестовые примеры, не показания пользователя."""
import os
import sys
import sqlite3
import json
from pathlib import Path
from unittest.mock import patch

from cortex.agents import client_meter as cm
from cortex.agents import continuity
from cortex.integrations.companion import handle
from cortex.navigator import call
from cortex.index.store import project
from tests.test_local import RepoCase


class Secondary(RepoCase):
    def setUp(self):
        super().setUp()
        self.sha=project(self.db,'demo')['sha']
        continuity.configure(self.db,'demo','enable',self.sha)
        self.codex=dict(input_tokens=42,cached_input_tokens=20,cache_write_input_tokens=2,output_tokens=9,total_tokens=51)
        self.claude=dict(input_tokens=20,cache_read_input_tokens=20,cache_creation_input_tokens=2,output_tokens=9)

    def select(self,source,mode) -> dict:
        return cm.configure(self.db,'demo',source,mode,self.sha)

    def test_strict_source_and_reuse(self):
        for client,counts in [('codex',self.codex),('claude',self.claude)]:
            args: dict=dict(client=client,session='private',request='id',usage=counts)
            def emit():return call(self.db,'workbench','demo',operation='receipt',params=args)
            with self.assertRaises(ValueError):emit()
            self.select(client,'receipt')
            self.assertTrue(emit()['recorded'])
            self.assertFalse(emit()['recorded'])
            with self.assertRaises(ValueError):self.select(client,'native')
            for broken in (dict(counts,output_tokens=99),dict(counts,raw='sensitive'),dict(counts,input_tokens=-1)):
                args['usage']=broken
                with self.assertRaises(ValueError):emit()
            self.select(client,'off')
            args['usage']=counts
            with self.assertRaises(ValueError):emit()
            with self.assertRaises(ValueError):self.select(client,'native')
            self.select(client,'receipt')
            self.assertFalse(emit()['recorded'])
        rows=continuity.totals(self.db,'demo')
        self.assertEqual(len(rows),2)
        for row in rows:
            self.assertEqual([row[k] for k in ('fresh','cached','written','output')],[20,20,2,9])
        self.assertNotIn('private',str([tuple(r)for r in self.db.execute('SELECT * FROM model_calls')]))

    def test_native_jsonl_and_ambiguous_directory(self):
        def line(t,payload):return json.dumps(dict(type=t,payload=payload))+'\n'
        log=self.repo.parent/'log.jsonl'
        event=line('event_msg',dict(type='token_count',info=dict(total_token_usage=self.codex,last_token_usage=self.codex)))
        with patch.object(cm,'logs',return_value=[log]):
            for cwd in (self.repo.parent,self.repo/'..',self.repo):
                log.write_text(line('session_meta',dict(id='new',cwd=str(cwd)))+event*3)
                data=self.select('codex','native')['result']
                self.assertEqual(data['recorded'],int(cwd==self.repo))
            self.assertEqual(self.select('codex','sync')['result']['duplicates'],1)
            log.write_text(json.dumps(dict(type='assistant',sessionId='abc',cwd=str(self.repo),requestId='request',
               message=dict(id='id',role='assistant',content='private chat',usage=self.claude)))+'\n')
            self.assertEqual(self.select('claude','native')['result']['recorded'],1)
            self.assertEqual(self.select('claude','sync')['result']['duplicates'],1)
            log.write_text('{"type":"assistant","usage":')
            self.assertEqual(self.select('claude','sync')['result']['skipped'],1)
        self.assertEqual(len(continuity.totals(self.db,'demo')),2)

    def test_child_requires_a_real_relation_and_active_window(self):
        import time
        home=self.repo.parent/'hermes'
        home.mkdir()
        with sqlite3.connect(home/'state.db') as sessions:
            sessions.execute('CREATE TABLE sessions (id,source,parent_session_id,profile_name)')
            sessions.execute("INSERT INTO sessions VALUES ('child','subagent','parent','default')")
        sessions.close()
        path=Path(self.db.execute('PRAGMA database_list').fetchone()[2])
        data=dict(parent='parent',session='child',turn='turn',project='demo',source='hermes-child',
             request='req',started=time.time(),usage=dict(input_tokens=2,cache_read_tokens=5,cache_write_tokens=0,output_tokens=3))
        def invoke(payload):return handle(path,str(Path.home()),'usage',payload)
        with patch.dict(os.environ,LOCALAPPDATA=str(home.parent)),patch.object(sys,'path',[str(Path(__file__).resolve().parents[1]/'extensions/dev-system'),*sys.path]):
            self.assertFalse(invoke(data))
            continuity.associate(self.db,'demo','link','parent')
            with self.db:
                self.db.execute('UPDATE link_windows SET started=unixepoch()-1')
            self.assertFalse(invoke(dict(data,parent='other')))
            self.assertTrue(invoke(data)['recorded'])
            self.assertFalse(invoke(data)['recorded'])
            continuity.associate(self.db,'demo','unlink','parent')
            self.assertFalse(invoke(dict(data,request='req2')))
            self.assertEqual(continuity.totals(self.db,'demo')[0]['source'],'hermes-child')
