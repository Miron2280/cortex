"""Отказ при устаревшем CI, смене проекта и непроверенной выкладке."""
import subprocess
import sys
from unittest.mock import patch

from cortex.integrations.gitlab_ci import match
from tests.test_process import Managed
from cortex.index.store import project
from cortex.release.release_gate import live
from cortex.workflow.handoff import trusted_test
from cortex.quality.test_runs import run


class Gates(Managed):
    def test_release(self):
        self.start();self.assign();self.generate();self.commit();self.bind()
        trusted_test(self.folder,'demo',self.key,self.sha)
        self.proof()
        def log(status):
            with self.db:
                self.db.execute('INSERT INTO gitlab_observations(project,remote_id,pipeline,sha,ref,status,source) '
                        'VALUES(?,?,?,?,?,?,?)',('demo',7,8,self.sha,'main',status,'push'))
        def record(n,op,kind,ref):
            return self.update_m(n,op=op,check_kind=kind,check_sha=self.sha,ref=ref,note='Проверка')
        log('failed')
        with self.assertRaises(ValueError):
            record(4,'ci','gitlab','gitlab:8')
        log('success')
        record(4,'ci','gitlab','gitlab:8')
        with self.assertRaises(ValueError):
            record(5,'deploy','reported','self')
        with self.db:
            self.db.execute('INSERT INTO deployment_observations(project,pipeline,job,name,status,sha) '
                            'VALUES(?,?,?,?,?,?)',('demo',8,9,'deploy','success',self.sha))
        record(5,'deploy','deploy_job','deploy:9')
        with self.assertRaises(ValueError):
            record(6,'live','reported','self')
        self.assertEqual(self.status()['next'],'live')
        live(self.folder,'demo','M',6,self.sha,'test:9','Изолированное испытание')
        self.assertEqual(self.status()['next'],'close')
        log('failed')
        with self.assertRaises(ValueError):
            self.update_m(7,op='close',note='Больше нет подтверждения')
        self.assertEqual(self.status()['next'],'ci')

    def test_remote(self):
        self.git('remote','add','origin','https://git.example.test/a/b.git')
        row=dict(project=dict(id=1,http='https://git.example.test/a/b.git'),
                 pipeline=dict(id=3,project_id='1',sha=self.sha,source='push',status='success',ref='main'))
        p=project(self.db,'demo')
        self.assertEqual(match(p,row,1,3,'main')['status'],'success')
        for args in [(1,3,'master'),(1,4,'main'),(2,3,'main')]:
            with self.assertRaises(ValueError):
                match(p,row,*args)
        row['project']['http']='https://other.example.test/a/b.git'
        with self.assertRaises(ValueError):
            match(p,row,1,3,'main')

    def test_node(self):
        name='math.test.ts'
        (self.repo/name).write_text("import test from 'node:test';\nimport assert from 'node:assert/strict';\n"
                                    "test('sum',()=>assert.equal(1+2,3));\n")
        self.assertTrue(run(self.repo,[name])['success'])
        (self.repo/name).write_text("import test from 'node:test';\ntest.skip('not run',()=>{});\n")
        self.assertFalse(run(self.repo,[name])['success'])

    def test_no_forged_remote(self):
        self.start();self.assign()
        for key in ('develop','gitlab-ci','confirm-live','verify','adopt','export-patch','collect'):
            with self.assertRaises(ValueError):
                self.op(key)

    def test_collect_denied(self):
        from cortex.release.discovery import collect
        self.start()
        with patch('cortex.release.discovery.fetch') as fetch:
            with self.assertRaises(ValueError):
                collect(self.folder,'demo','M',self.sha,3,['https://invalid.example'])
            fetch.assert_not_called()

    def test_stdin_does_not_confirm(self):
        proc=subprocess.run([sys.executable,'dev.py','--data',str(self.folder),'--project','demo',
                             'confirm-live','T','1',str(self.sha),'local','test'],capture_output=True,input=b'T\n')
        self.assertNotEqual(proc.returncode,0)

    def test_timeouts_and_skips(self):
        with patch('cortex.quality.test_runs.subprocess.run',side_effect=subprocess.TimeoutExpired('test',90)):
            self.assertFalse(run(self.repo,['test_calc.py'])['success'])
        (self.repo/'test_calc.py').write_bytes(b'import unittest\n')
        self.assertFalse(run(self.repo,['test_calc.py'])['success'])
