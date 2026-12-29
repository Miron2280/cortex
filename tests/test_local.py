"""Проверки на временном Git без подключения к пользовательским данным."""
import tempfile
import unittest
import subprocess
from pathlib import Path
from cortex.index.store import connect,index
from cortex.navigator import call


class RepoCase(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        # Windows CI may give tempfile an 8.3 alias. The index stores canonical paths.
        folder=Path(temp.name).resolve(strict=True)
        self.db=connect(folder)
        self.addCleanup(self.db.close)
        self.repo=folder/'repo'
        self.repo.mkdir()
        self.git('init','-q')
        for path,text in [('sample.py','def sample(): pass\npassword="hidden"'),
                          ('test_sample.py','assert sample()'),('README.md','sample'),
                          ('secrets.py','sample'),('.env','sample')]:
            (self.repo/path).write_text(text,encoding='utf8')
        self.git('add','.')
        self.git('commit','-qm','initial')
        self.refresh()

    def git(self,*args):
        subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                        *args],cwd=self.repo,check=True,capture_output=True)

    def refresh(self):
        return index(self.db,'demo',self.repo,'HEAD')


class Local(RepoCase):
    def test_isolation(self):
        for path in ('../sample.py','.env','secrets.py','C:/Windows/win.ini'):
            with self.assertRaises(ValueError):
                call(self.db,'inspect','demo',path=path)
        with self.assertRaises(ValueError):
            call(self.db,'resume','another')
        self.assertNotIn('hidden',str(call(self.db,'inspect','demo',path='sample.py')))

    def test_delta(self):
        self.assertEqual(self.refresh()['reindexed'],0)
        result=call(self.db,'search','demo',query='sample')
        self.assertTrue(all(result[k] for k in ('code','test','docs')))
        (self.repo/'sample.py').write_text('def replacement(): pass')
        (self.repo/'README.md').unlink()
        self.git('commit','-qam','next')
        self.assertEqual(self.refresh()['reindexed'],1)
        self.assertFalse(call(self.db,'search','demo',query='sample')['docs'])
        self.assertTrue(call(self.db,'search','demo',query='replacement')['code'])

    def test_workspace(self):
        def read(**kw):
            return call(self.db,'context','demo',task='sample',**kw)
        initial=read()
        self.assertEqual(initial['workspace']['state'],'matches')
        self.assertIn('symbols',initial)
        self.assertIn('blocked',read(expected_sha='0'*40,mode='snapshot'))
        self.git('switch','-qc','other')
        self.assertEqual(read()['workspace']['branch'],'other')
        (self.repo/'new.py').write_text('pass')
        self.assertEqual(read()['workspace']['state'],'dirty')
        self.assertNotIn('code',read())
        self.git('add','new.py')
        self.assertIn('blocked',read())
        self.git('commit','-qm','next')
        self.assertEqual(read()['workspace']['state'],'different_head')
        self.assertEqual(read(mode='snapshot')['sha'],initial['sha'])
        self.refresh()
        self.assertNotIn('blocked',read())
        (self.repo/'sample.py').write_text('pass')
        self.assertIn('blocked',read())

    def test_linked_worktree(self):
        linked=self.repo.parent/'side'
        self.git('worktree','add','-qb','side',str(linked))
        index(self.db,'side',linked,'HEAD')
        (linked/'extra.py').write_text('pass')
        self.assertIn('blocked',call(self.db,'context','side',task='sample'))
        self.assertNotIn('blocked',call(self.db,'context','demo',task='sample'))
        with self.assertRaises(ValueError):
            index(self.db,'demo',linked,'HEAD')

    def test_budget(self):
        from cortex.index.brief import render
        call(self.db,'record','demo',task='TEST',version=0,kind='decision',note='Выбор: ' * 100)
        for size in (800,1100,4000):
            info=call(self.db,'context','demo',task='sample',task_id='TEST',budget=size)
            self.assertLessEqual(len(render(info)),size)
        self.assertEqual(info['events'][0]['version'],1)
        for kwargs in [dict(mode='unsafe'),dict(budget=799),dict(budget=16001)]:
            with self.assertRaises(ValueError):
                call(self.db,'context','demo',task='sample',**kwargs)

    def test_graph(self):
        (self.repo/'caller.py').write_text('from sample import sample as run\ndef caller(): return run()')
        (self.repo/'grid.tsx').write_text("import {load as go} from './api'; function Grid(){return go()}")
        (self.repo/'api.ts').write_text('export const load = () => 1')
        self.git('add','.')
        self.git('commit','-qm','callers')
        self.refresh()
        for name,owner in [('sample','caller'),('load','Grid')]:
            info=call(self.db,'impact','demo',symbol=name)['definitions'][0]
            self.assertEqual(info['incoming'][0]['owner'],owner)
        index(self.db,'other',self.repo,'HEAD')
        (self.repo/'caller.py').unlink()
        self.git('commit','-qam','remove')
        self.refresh()
        self.assertFalse(call(self.db,'impact','demo',symbol='sample')['definitions'][0]['incoming'])
        self.assertTrue(call(self.db,'impact','other',symbol='sample')['definitions'][0]['incoming'])
        with self.assertRaises(ValueError):
            call(self.db,'impact','demo',symbol='sample',path='../outside')

    def test_task(self):
        for v in range(8):
            call(self.db,'record','demo',task='one',version=v,kind='decision',note=str(v))
        with self.assertRaises(ValueError):
            call(self.db,'record','demo',task='one',version=0,kind='next',note='stale')
        page=call(self.db,'resume','demo',task='one')
        self.assertEqual(page['events'][0]['version'],8)
        self.assertEqual(len(call(self.db,'resume','demo',task='one',before=page['next_before'])['events']),2)
