"""Проверки пользовательского пути на временных Git-репозиториях."""
from pathlib import Path
import tempfile
import json
from tests.test_local import RepoCase
from cortex.index.store import project,git,index
from cortex.navigator import call
from cortex.workflow.mentoring import practice,history as decisions
from cortex.visualization.local_view import publish


class LocalMap(RepoCase):
    def setUp(self):
        super().setUp()
        self.sha=project(self.db,'demo')['sha']
        self.path=self.repo/'sample.py'

    def read(self,op,**params):
        return call(self.db,'workbench','demo',operation=op,params=params)

    def test_bulk_locations_are_pinned_and_do_not_return_source(self):
        a=self.read('locate',names=['sample','absent','sample'],expected_sha=self.sha)
        self.assertEqual(a['definitions'],{'sample':[[0,1]],'absent':[]})
        self.assertEqual(a['paths'],['sample.py'])
        self.path.write_text('# hidden text\ndef editing(): return 42\n')
        b=self.read('locate',names=['sample','editing'])
        self.assertEqual(b['definitions'],{'sample':[],'editing':[[0,2]]})
        self.assertIn('overlay',b)
        self.assertNotIn('hidden text',str(b))
        for names in ([],['f()'],['../name'],['x']*17, [None]):
            with self.assertRaises(ValueError):
                self.read('locate',names=names)
        with self.assertRaises(ValueError):
            self.read('locate',names=['editing'],expected_sha='0'*40)

    def test_receipt_requires_same_data(self):
        a=self.read('packet',query='sample')
        b=self.read('packet',query='sample',previous=a['receipt'])
        self.assertTrue(b['unchanged'])
        self.assertNotIn('packet',b)
        self.assertGreater(b['avoided_chars'],0)
        self.assertEqual(self.read('economy')['reuse']['hits'],1)
        self.path.write_text('def sample(): return 10\n')
        changed=self.read('packet',query='sample',previous=a['receipt'])
        self.assertNotEqual(changed['receipt'],a['receipt'])
        self.assertIn('packet',changed)
        with self.assertRaises(ValueError):
            self.read('packet',query='sample',previous='not-an-id')

    def test_paged_patch_and_commit(self):
        self.path.write_text('def sample():\n'+''.join(f'    x = {n}\n' for n in range(65)))
        change=self.read('review',path='sample.py',mode='worktree')
        self.assertEqual(change['change']['next_offset'],50)
        self.assertEqual(change['change']['added'],66)
        with self.assertRaises(ValueError):
            self.read('review',path='sample.py',mode='worktree',fingerprint='old')
        self.git('commit','-qam','review sample')
        index(self.db,'demo',self.repo,'HEAD')
        same=self.read('review',path='sample.py',mode='commit')
        self.assertEqual(change['change']['diff'],same['change']['diff'])
        self.assertEqual(same['change']['history'][0]['subject'],'review sample')
        with self.assertRaises(ValueError):
            self.read('review',path='../sample.py')

    def test_offline_file_is_not_an_api(self):
        p=project(self.db,'demo')
        self.path.write_text('# </script><script>window.injected=true</script>\n# РО утвердил\ndef sample(): return 8\n',encoding='utf-8')
        with tempfile.TemporaryDirectory() as where:
            where=Path(where).resolve(strict=True)
            out=where/'local.html'
            got=publish(self.db,'demo',out,self.sha,'worktree')
            json_file=Path(where)/'map.json'
            publish(self.db,'demo',json_file,self.sha,'worktree')
            model=json.loads(json_file.read_text(encoding='utf-8'))
            self.assertEqual(model['schema'],'cortex-map-1')
            self.assertEqual(set(model),{'name','sha','focus','atlas','utc','schema','delta'})
            self.assertEqual(set(model['delta']['files'][0]),{'path','diff'})
            html=out.read_text(encoding='utf-8')
            self.assertNotIn('</script><script>window.injected',html)
            self.assertEqual(got['files'],1)
            data=json.loads(html.split('id="model">',1)[1].split('</script>',1)[0])
            self.assertIn('sample',[n['name'] for n in data['atlas']['nodes']])
            self.assertIn('author_comment',[x['rule'] for x in data['advice']])
            with self.assertRaises(ValueError):publish(self.db,'demo',out,self.sha,'worktree')
            with self.assertRaises(ValueError):publish(self.db,'demo',self.repo/'copy.html',self.sha)
            with self.assertRaises(ValueError):publish(self.db,'demo',Path(where)/'again.html','0'*40)
        self.assertEqual(git(self.repo,'rev-parse','HEAD'),p['sha'])

    def test_project_learning_not_personal_rating(self):
        p=project(self.db,'demo')
        self.assertFalse(practice(self.db,p)['recommendations'])
        self.assertFalse(decisions(self.db,p)['records'])
        with self.db:
            for i,k in enumerate(['fail/R1','pass/R1','fail/R1','decision/D1','rejected/A1','lesson/L1'],1):
                self.db.execute('INSERT INTO events(project,task,version,sha,kind,note) VALUES (?,?,?,?,?,?)',
                                ('demo','S',i,self.sha,'task/'+k,'Сравнение вариантов'))
        growth=practice(self.db,p)
        self.assertEqual(growth['recurring'],[dict(task='S',item='R1',failures=2)])
        self.assertEqual(len(growth['recommendations']),1)
        records=decisions(self.db,p,limit=2)
        self.assertEqual(records['next_offset'],2)
        self.assertFalse(any(x['recheck'] for x in records['records']))
