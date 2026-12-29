"""Изолированные проверки инструментов, не приёмка продуктовой задачи."""
from datetime import datetime, timedelta, timezone
import time
from unittest.mock import patch
from tests.test_local import RepoCase
from cortex.navigator import call
from cortex.index.store import project,index
from cortex.agents.workqueue import claim,worker


class Tools(RepoCase):
    def setUp(self):
        super().setUp()
        self.sha=project(self.db,'demo')['sha']
        self.folder=self.repo.parent
        call(self.db,'task_update','demo',task='one',version=0,expected_sha=self.sha,
             changes=[dict(op='create',id='research',note='Посмотреть варианты')])

    def op(self,operation,**params):
        return call(self.db,'workbench','demo',operation=operation,params=params)

    def test_denial(self):
        for operation,params in [('shell',{}),('references',dict(path='../bad.ts',line=1,symbol='x')),
                ('scan',dict(expected_sha='wrong')),('debt',dict(limit=10000))]:
            with self.assertRaises(ValueError):
                self.op(operation,**params)

    def test_columns(self):
        (self.repo/'many.ts').write_text('let val=0;\n'+'val++;'*31)
        self.git('add','many.ts')
        self.git('commit','-qm','columns')
        self.refresh()
        args=dict(path='many.ts',symbol='val',line=2)
        with self.assertRaises(ValueError):
            self.op('references',**args)
        start=self.op('references',**args,column=1)
        last=self.op('references',**args,column=7,offset=start['next_offset'])
        refs=start['references']+last['references']
        self.assertEqual(len({(x['line'],x['column']) for x in refs}),32)
        self.assertEqual(len(refs),start['total'])
        self.assertIsNone(last['next_offset'])

    def test_ts(self):
        for path,body in [('source.ts','export function load(){return 1}'),
                          ('via.ts',"export {load} from './source'"),
                          ('ui.tsx',"import {load as go} from './via';\ngo()"),
                          ('different.ts','function load(){}\nload()')]:
            (self.repo/path).write_text(body)
        self.git('add','.')
        self.git('commit','-qm','typescript')
        self.refresh()
        refs=self.op('references',path='source.ts',symbol='load',line=1)['references']
        self.assertIn(('ui.tsx',2),[(r['path'],r['line']) for r in refs])
        self.assertNotIn('different.ts',{r['path'] for r in refs})

    def test_debt(self):
        (self.repo/'sample.py').write_text('# решение PO\ndef sample():pass',encoding='utf8')
        self.git('commit','-qam','change')
        sha=self.refresh()['sha']
        self.assertEqual(self.op('scan',expected_sha=sha)['observations'],1)
        self.assertEqual(self.op('scan',expected_sha=sha)['observations'],0)
        item=self.op('debt')['items'][0]
        self.assertEqual(item['commits'],2)
        payload=dict(fingerprint=item['fingerprint'],version=1,status='resolved',note='Проверено',expected_sha=sha)
        self.op('triage',**payload)
        with self.assertRaises(ValueError):
            self.op('triage',**payload)
        self.assertEqual(self.op('debt')['items'][0]['status'],'resolved')

    def test_research(self):
        opts=[dict(name=n,benefit='свойство',risk='риск',operations='проверка',source='README.md') for n in ('A','B')]
        report=dict(problem='Проверка',options=opts,choice='A',why='причина',test='команда',
                    rollback='откат',revisit='смена версии',visuals=[])
        opts[0]['source']='../file'
        with self.assertRaises(ValueError):
            self.op('save_study',task='one',revision=0,report=report,expected_sha=self.sha)
        opts[0]['source']='sample.py'
        self.op('save_study',task='one',revision=0,report=report,expected_sha=self.sha)
        with self.assertRaises(ValueError):
            self.op('save_study',task='one',revision=0,report=report,expected_sha=self.sha)
        ctx=call(self.db,'context','demo',task='sample',task_id='one')
        self.assertEqual(ctx['comparison'][0]['choice'],'A')

    def test_links(self):
        index(self.db,'other',self.repo,'HEAD')
        args=dict(path='sample.py',other='other',target='README.md',relation='data',
                  expected_sha=self.sha,target_sha=self.sha)
        self.op('link',**args)
        self.assertFalse(self.op('links')['edges'][0]['recheck'])
        (self.repo/'README.md').write_text('v2')
        self.git('commit','-qam','new')
        self.refresh()
        self.assertTrue(self.op('links')['edges'][0]['recheck'])
        with self.assertRaises(ValueError):
            self.op('link',**args)

    def enqueue(self,job='task_report',**kw):
        return self.op('enqueue',task='one',expected_sha=self.sha,job=job,
                       deadline=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),**kw)

    def test_priority_and_dependency(self):
        root=self.enqueue(priority=2)['id']
        self.assertTrue(self.enqueue()['duplicate'])
        dep=self.enqueue('hotspots',priority=9,after_id=root)['id']
        result=worker(self.folder,'demo')
        self.assertEqual([x['id'] for x in result['completed']],[root,dep])
        self.assertEqual(self.op('jobs',id=dep)['items'][0]['state'],'done')
        self.assertNotEqual(call(self.db,'task_status','demo',task='one')['status'],'closed')

    def test_budget_and_cancel(self):
        root=self.enqueue(budget=100)['id']
        dep=self.enqueue('hotspots',after_id=root)['id']
        other=self.enqueue('quality')['id']
        self.op('cancel',id=other)
        worker(self.folder,'demo')
        self.assertEqual(self.op('jobs',id=root)['items'][0]['state'],'missing_meter')
        self.assertEqual(self.op('jobs',id=dep)['items'][0]['state'],'dependency_failed')
        self.assertEqual(self.op('jobs',id=other)['items'][0]['state'],'cancelled')

    def test_expiry_retry(self):
        key=self.enqueue()['id']
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            r=claim(self.db,project(self.db,'demo'),time.time()-240)
            self.assertTrue(r)
        worker(self.folder,'demo')
        item=self.op('jobs',id=key)['items'][0]
        self.assertEqual((item['attempts'],item['state']),(2,'done'))
        new=self.enqueue()['id']
        with self.db:
            self.db.execute('UPDATE work SET deadline=0 WHERE id=?',(new,))
        worker(self.folder,'demo')
        self.assertEqual(self.op('jobs',id=new)['items'][0]['state'],'expired')

    def test_failure_isolation(self):
        a=self.enqueue(priority=1)['id']
        b=self.enqueue('hotspots',priority=9)['id']
        with patch('cortex.quality.debt.report',side_effect=RuntimeError('test')):
            result=worker(self.folder,'demo')['completed']
        self.assertEqual(result,[dict(id=b,state='failed'),dict(id=a,state='done')])
