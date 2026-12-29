"""Проверки аренды и CLI на отдельной БД."""
from datetime import datetime, timedelta, timezone
import json
import subprocess
import sys
import time
from unittest.mock import patch

from cortex.agents.dispatcher import dispatch, finish, drain
from cortex.workflow import runs
from cortex.navigator import call
from cortex.index.store import project
from tests.test_local import RepoCase
from cortex.agents.workqueue import claim


def slow_child(folder,row):
    time.sleep(10)


def future(seconds:float=60):
    return (datetime.now(timezone.utc)+timedelta(seconds=seconds)).isoformat()


class Sandbox(RepoCase):
    def setUp(self):
        super().setUp()
        self.folder=self.repo.parent
        self.sha=project(self.db,'demo')['sha']
        self.update(0,dict(op='create',id='research',note='sample'))

    def update(self,version,*changes):
        return call(self.db,'task_update','demo',task='T',version=version,
                    expected_sha=self.sha,changes=list(changes))

    def op(self,operation,**params):
        return call(self.db,'workbench','demo',operation=operation,params=params)

    def enqueue(self,job='task_report',**kw):
        return self.op('enqueue',task='T',job=job,expected_sha=self.sha,deadline=future(),**kw)['id']

    def cli(self,*args):
        return json.loads(subprocess.check_output([sys.executable,'dev.py','--data',str(self.folder),
                            '--project','demo',*args],timeout=25))


class Dispatch(Sandbox):
    def take(self,age=0):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            row=claim(self.db,project(self.db,'demo'),time.time()-age)
            assert row
            return dict(row,stop=row['deadline'])

    def test_cli(self):
        a=self.enqueue()
        self.enqueue('hotspots',after_id=a)
        out=self.cli('dispatch','--until',future(),'--limit','1')
        self.assertEqual(out['stop'],'limit')
        saved=self.op('runs',id=out['run_id'])['items'][0]
        self.assertEqual(saved['report'],out)
        self.assertEqual(out['completed'],[dict(id=a,state='done')])
        self.assertEqual(self.cli('dispatch','--until',future())['stop'],'empty')
        self.assertEqual(self.cli('workbench','queue')['counts'],{'done':2})
        self.assertEqual(self.op('jobs',id=a)['items'][0]['result']['board']['status'],'in_progress')

    def test_conflict_cancel(self):
        key=self.enqueue()
        row=self.take()
        self.assertEqual(dispatch(self.folder,'demo',future())['stop'],'busy')
        self.op('cancel',id=key)
        finish(self.db,row,{},[])
        self.assertEqual(self.op('queue')['counts'],{'cancelled':1})
        with self.assertRaises(ValueError):
            self.op('cancel',id=key)

    def test_recovery(self):
        self.enqueue()
        first=self.take(500)
        self.take(250)
        finish(self.db,first,{},[])
        self.assertEqual(drain(self.folder,'demo',1)['queue']['counts'],{'failed':1})
        self.assertEqual([x['state'] for x in self.op('queue')['events']],
                         ['running','queued','running','failed'])

    def test_deadlines(self):
        self.enqueue()
        self.assertEqual(dispatch(self.folder,'demo',future(-1))['stop'],'deadline')
        row=self.take()
        finish(self.db,dict(row,stop=0),{},[])
        self.assertEqual(self.op('jobs')['items'][0]['attempts'],0)
        with self.assertRaises(ValueError):
            dispatch(self.folder,'demo','2030-01-01')
        for job in ['shell','model','accept','https://example.org']:
            with self.assertRaises(ValueError):
                self.enqueue(job)

    def test_cancel_during_scan(self):
        key=self.enqueue('debt_scan')
        def cancel(*args,**kwargs):
            self.op('cancel',id=key)
            return dict(checked=1,partial=[],next_offset=None,counts={},warnings=[dict(path='sample.py',rule='x')])
        with patch('cortex.agents.dispatcher.quality',side_effect=cancel):
            self.assertEqual(drain(self.folder,'demo',1)['completed'][0]['state'],'cancelled')
        self.assertFalse(self.op('debt')['items'])

    def test_run_stop(self):
        a=self.enqueue(priority=9)
        self.enqueue('hotspots')
        key=runs.acquire(self.db,'demo',time.time()+60,5)
        assert key
        self.assertEqual(dispatch(self.folder,'demo',future())['stop'],'busy')
        self.assertEqual(drain(self.folder,'demo',5)['stop'],'busy')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            job=claim(self.db,project(self.db,'demo'),time.time(),key)
            assert job
            runs.renew(self.db,key,job['id'])
        self.assertEqual(self.op('queue')['dispatcher'],key)
        self.op('stop_run',id=key)
        with self.assertRaises(ValueError):
            self.op('stop_run',id=key)
        self.assertEqual(self.op('jobs',id=a)['items'][0]['state'],'cancelled')
        self.assertEqual(self.op('queue')['counts'],{'cancelled':1,'queued':1})

    def test_interrupt_running_process(self):
        self.enqueue()
        with patch('cortex.agents.dispatcher.child',slow_child):
            out=dispatch(self.folder,'demo',future(0.6))
        self.assertEqual(out['stop'],'deadline')
        self.assertEqual(out['completed'][0]['state'],'queued')
        self.assertEqual(self.op('jobs')['items'][0]['attempts'],0)
        self.assertEqual(dispatch(self.folder,'demo',future())['completed'][0]['state'],'done')

    def test_stale_and_scan(self):
        self.enqueue()
        (self.repo/'sample.py').write_text('# решение PO',encoding='utf8')
        self.git('commit','-qam','next')
        self.sha=str(self.refresh()['sha'])
        self.enqueue('quality')
        key=self.enqueue('debt_scan')
        out=self.cli('dispatch','--until',future())
        self.assertEqual(out['queue']['counts'],{'stale_snapshot':1,'done':2})
        self.assertEqual(self.op('jobs',id=key)['items'][0]['result']['observations'],1)
        self.assertEqual(self.op('debt')['total'],1)

    def test_all_pages(self):
        for n in range(26):
            (self.repo/f'm{n}.py').write_text('# решение PO',encoding='utf8')
        self.git('add','.')
        self.git('commit','-qm','many')
        self.sha=str(self.refresh()['sha'])
        key=self.enqueue('quality')
        self.cli('dispatch','--until',future())
        result=self.op('jobs',id=key)['items'][0]['result']
        self.assertEqual((result['pages'],result['checked']),(2,26))
        self.assertEqual(result['counts'],{'author_comment':26})
        self.assertEqual(result['first_page']['omitted'],10)

    def test_budget(self):
        self.enqueue(budget=20)
        with self.db:
            self.db.execute('INSERT INTO periods VALUES(?,?,?,?,?)',('demo','T','a','b',
                            json.dumps(dict(counters=dict(input_tokens=20)))))
        out=dispatch(self.folder,'demo',future())
        self.assertEqual(out['queue']['counts'],{'budget_exhausted':1})
        self.assertEqual(out['budgets'][0]['remaining'],0)
