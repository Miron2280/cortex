"""Исходный список, атомарность, локальный экспорт и проверка дерева."""
import json
import subprocess
import sys

from cortex.quality.evidence import import_ci
from cortex.navigator import call
from tests.test_dispatch import Sandbox
from tests.test_tasks import event,proof


class Evidence(Sandbox):
    def status(self):
        return call(self.db,'task_status','demo',task='T')

    def test_preview(self):
        self.update(1,event('requirement','R1','Проверка  1'),event('requirement','R2','проверка 1'))
        src=[dict(id=k,text='Проверка 1') for k in ('R1','R1','R3')]
        out=self.op('coverage',task='T',source=src)['coverage']
        self.assertEqual(out['repeated_ids'],['R1'])
        self.assertEqual(out['missing'],['R3'])
        self.assertEqual(out['registered_duplicates'],[['R1','R2']])
        self.assertIsNone(self.status()['coverage'])

    def test_unlabelled(self):
        self.update(1,event('requirement','R1','Сохранить выбор'))
        report=self.op('coverage',task='T',source=['Сохранить выбор','Пропуск',' сохранить  выбор '])
        self.assertEqual(report['coverage']['missing'],[2])
        self.assertEqual(report['coverage']['matches'],[['R1'],[],['R1']])
        self.assertEqual(report['coverage']['source_duplicates'],[[1,3]])

    def test_gate(self):
        self.update(1,event('source','R1'),event('source','C1','Лимит'),event('requirement','R1'),proof())
        self.assertEqual(self.status()['missing'],['coverage'])
        with self.assertRaises(ValueError):
            self.update(5,event('close'))
        with self.assertRaises(ValueError):
            self.update(5,event('source','R1'))
        self.update(5,event('constraint','C1','Иное'),proof('pass','C1'))
        self.assertEqual(self.status()['coverage']['changed'],['C1'])
        self.update(7,event('amend_source','C1','Иное'))
        self.assertEqual(self.status()['pending']['R1'],'stale')
        self.assertEqual(self.update(8,proof(),proof('pass','C1'),event('close'))['status'],'closed')

    def test_blob(self):
        oid=self.db.execute("SELECT oid FROM files WHERE path='sample.py'").fetchone()[0]
        test=dict(proof(),check_kind='git_blob',check_sha=self.sha,ref='sample.py@'+oid)
        for bad in [dict(test,check_sha=self.sha[:8]),dict(test,ref='README.md@'+oid),
                    dict(test,check_kind='live_verified')]:
            with self.assertRaises(ValueError):
                self.update(1,event('requirement','R1'),bad)
        self.update(1,event('requirement','R1'),test)
        result=self.status()['items']['R1']['result']['evidence']
        self.assertEqual(result['origin'],'git_tree_checked')
        self.assertFalse(result['live_verified'])
        self.update(3,proof())
        self.assertEqual(self.status()['items']['R1']['result']['evidence']['origin'],'reported')

    def test_ci_gate(self):
        def update(version,*changes):
            return call(self.db,'task_update','demo',task='feature',expected_sha=self.sha,
                        version=version,changes=list(changes))
        update(0,event('create','feature'),event('requirement','R1'),proof())
        ci=dict(proof('ci',''),check_kind='ci_export',check_sha=self.sha,ref='ci:555')
        with self.assertRaises(ValueError):
            update(3,ci)
        payload=dict(project='demo',sha=self.sha,status='success',pipeline=555)
        import_ci(self.db,'demo',json.dumps(payload).encode())
        state=update(3,ci)
        self.assertEqual(state['missing'],['deploy','live'])
        with self.assertRaises(ValueError):
            update(4,dict(ci,op='deploy'))
        with self.assertRaises(ValueError):
            update(4,event('accept'))
        result=call(self.db,'task_status','demo',task='feature')
        self.assertFalse(result['release']['ci']['evidence']['live_verified'])
        self.assertEqual(result['version'],4)

    def test_ci(self):
        payload=dict(project='demo',sha=self.sha,status='success',pipeline=105)
        for diff in [dict(project='other'),dict(sha=self.sha[:9]),dict(status='failed'),
                     dict(pipeline=True),dict(url='bad')]:
            with self.assertRaises(ValueError):
                import_ci(self.db,'demo',json.dumps({**payload,**diff}).encode())
        raw=json.dumps(payload).encode()
        with self.assertRaises(ValueError):
            import_ci(self.db,'demo',b'{"project":"other",'+raw[1:])
        out=json.loads(subprocess.check_output([sys.executable,'dev.py','--data',str(self.folder),
                       '--project','demo','import-ci'],input=raw,timeout=10))
        self.assertEqual(out['fingerprint'],self.op('pipeline',pipeline=105)['fingerprint'])
        test=dict(proof(),check_kind='ci_export',check_sha=self.sha,ref='ci:105')
        self.update(1,event('requirement','R1'),test)
        result=self.status()['items']['R1']['result']['evidence']
        self.assertEqual(result['origin'],'local_ci_export')
        self.assertFalse(result['live_verified'])
        (self.repo/'README.md').write_text('v2')
        self.git('commit','-qam','next')
        self.sha=str(self.refresh()['sha'])
        self.assertTrue(self.op('pipeline',pipeline=105)['stale'])
        with self.assertRaises(ValueError):
            self.update(3,dict(test,check_sha=self.sha))
        with self.assertRaises(ValueError):
            import_ci(self.db,'demo',json.dumps(dict(payload,sha=self.sha)).encode())
