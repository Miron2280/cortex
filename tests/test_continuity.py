"""Временные проекты и изолированные обработчики без модели и сетевого доступа."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import os
import runpy
import tempfile

from tests.test_local import RepoCase
from cortex.navigator import call
from cortex.index.store import project,git,connect,index
from cortex.agents.continuity import configure,ensure,record_call,economy,associate


class Automatic(RepoCase):
    def setUp(self):
        super().setUp()
        self.sha=project(self.db,'demo')['sha']
        self.assertTrue(configure(self.db,'demo','enable',self.sha)['follow'])

    def new(self):
        self.git('checkout','-qb','revision')
        (self.repo/'sample.py').write_text('def revised(): pass\n')
        self.git('commit','-qam','next')
        return git(self.repo,'rev-parse','HEAD')

    def test_change_branch_pins_and_dirty(self):
        new=self.new()
        self.assertEqual(call(self.db,'context','demo',task='sample',mode='snapshot')['sha'],self.sha)
        changed=call(self.db,'context','demo',task='sample',expected_sha=self.sha)
        self.assertEqual(changed['blocked'],'snapshot_mismatch')
        self.assertEqual(changed['sha'],new)
        with patch('cortex.agents.continuity.index',side_effect=AssertionError):
            self.assertEqual(ensure(self.db,'demo'),new)
        self.git('checkout','-q',self.sha)
        path=self.repo/'sample.py'
        path.write_text('def editing(): pass\n')
        self.assertIn('blocked',call(self.db,'context','demo',task='editing'))
        result=call(self.db,'context','demo',task='editing',mode='overlay')
        self.assertEqual(result['symbols'][0]['symbol'],'editing')
        self.assertEqual(project(self.db,'demo')['sha'],self.sha)
        self.assertEqual(self.db.execute("SELECT count(*) FROM symbols WHERE symbol='editing'").fetchone()[0],0)
        self.assertEqual(path.read_text(),'def editing(): pass\n')

    def test_race_rolls_back(self):
        changed=self.new()
        with patch('cortex.agents.continuity.git',side_effect=[changed,changed,self.sha]),self.assertRaises(ValueError):
            ensure(self.db,'demo')
        self.assertEqual(project(self.db,'demo')['sha'],self.sha)
        self.assertFalse(self.db.execute("SELECT 1 FROM symbols WHERE symbol='revised'").fetchone())
        self.assertTrue(self.db.execute("SELECT 1 FROM symbols WHERE symbol='sample'").fetchone())
        self.assertFalse(configure(self.db,'demo','disable',self.sha)['follow'])
        self.assertIsNone(ensure(self.db,'demo'))

    def test_reload_recovers_only_a_call_inside_a_linked_window(self):
        import time
        from cortex.integrations.companion import handle
        dbpath=Path(self.db.execute('PRAGMA database_list').fetchone()[2])
        data: dict=dict(session='local-user',turn='t1',request='r1',started=int(time.time())-60,
                  usage=dict(input_tokens=2,cache_read_tokens=5,cache_write_tokens=0,output_tokens=3))
        def resume():return handle(dbpath,str(Path.home()),'resume',data)
        import sys
        with patch.object(sys,'path',[str(Path(__file__).resolve().parents[1]/'extensions/dev-system'),*sys.path]):
            self.assertFalse(resume())
            associate(self.db,'demo','link',data['session'])
            self.assertFalse(resume()['recorded'])
            with self.db:
                self.db.execute('UPDATE link_windows SET started=unixepoch()-5')
            data['started']=time.time()
            self.assertTrue(resume()['recorded'])
            self.assertFalse(resume()['recorded'])
            associate(self.db,'demo','unlink',data['session'])
            data['request']='r2'
            self.assertFalse(resume())
            self.assertEqual(self.db.execute('SELECT count(*) FROM model_calls').fetchone()[0],1)

    def test_expiring_link(self):
        self.assertTrue(associate(self.db,'demo','link','sid',5)['linked'])
        self.assertFalse(associate(self.db,'demo','status','else')['linked'])
        with self.assertRaises(ValueError):
            associate(self.db,'demo','link','',5)
        with self.assertRaises(ValueError):
            associate(self.db,'demo','link','sid',600)
        with self.db:
            self.db.execute('UPDATE session_links SET expires=0')
        self.assertFalse(associate(self.db,'demo','status','sid')['linked'])
        associate(self.db,'demo','link','sid',5)
        configure(self.db,'demo','disable',self.sha)
        self.assertFalse(self.db.execute('SELECT 1 FROM session_links').fetchone())

    def test_metrics_identity_and_missing(self):
        p=project(self.db,'demo')
        data=dict(input_tokens=10,cache_read_tokens=20,cache_write_tokens=5,output_tokens=9,prompt_tokens=35)
        def log(req,d):return record_call(self.db,'demo','thread','turn',req,d)
        self.assertTrue(log('req',data)['recorded'])
        self.assertFalse(log('req',data)['recorded'])
        with self.assertRaises(ValueError):log('req',{})
        self.assertFalse(log('other',dict(data,prompt_tokens=10))['measured'])
        self.assertFalse(log('unknown',None)['measured'])
        r=economy(self.db,p)['observed'][0]
        self.assertEqual((r['calls'],r['measured'],r['prompt'],r['cached'],r['output']),(3,1,35,20,9))
        with self.assertRaises(ValueError):record_call(self.db,'demo','id','t','',data)
        configure(self.db,'demo','disable',self.sha)
        with self.assertRaises(ValueError):log('outside',data)

    def test_conflict_requires_reconciliation(self):
        def update(version,changes):
            return call(self.db,'task_update','demo',task='R',version=version,expected_sha=self.sha,changes=changes)
        update(0,[dict(op='create',id='fix',note='Исправить историю'),dict(op='requirement',id='R1',note='Удалить историю'),
                  dict(op='constraint',id='C1',note='Не удалять историю')])
        def read():return call(self.db,'workbench','demo',operation='checkpoint',params={'task':'R'})
        self.assertEqual(read()['conflicts'][0]['items'],['R1','C1'])
        with self.assertRaisesRegex(ValueError,'противоречия'):
            update(3,[dict(op='pass',id='R1',note='результат',ref='sample.py')])
        update(3,[dict(op='revise',id='R1',note='Скрыть запись из рабочего списка')])
        self.assertFalse(read()['conflicts'])
        self.assertFalse(read()['verified'])

    def test_fresh_turn_unchanged_turn_and_receipt(self):
        hooks={}
        package=Path(__file__).resolve().parents[1]/'extensions/dev-system'
        register=runpy.run_path(str(package/'__init__.py'))['register']
        with tempfile.TemporaryDirectory() as home,patch.dict(os.environ,LOCALAPPDATA=str(Path(home).resolve(strict=True))):
            db=connect(Path(home)/'DevSystem')
            try:
                index(db,'demo',self.repo,self.sha)
                configure(db,'demo','enable',self.sha)
                register(SimpleNamespace(session_cwd=lambda:str(self.repo),register_hook=hooks.__setitem__))
                def ask(n):return hooks['pre_llm_call'](platform='desktop',session_id='onlyhere',turn_id=n,
                                     user_message='not stored',is_first_turn=n=='1')
                self.assertIn('mode=worktree',ask('1')['context'])
                associate(db,'demo','link','bound')
                home_hooks={}
                register(SimpleNamespace(session_cwd=lambda:str(Path.home()),register_hook=home_hooks.__setitem__))
                before=home_hooks['pre_llm_call']
                self.assertIn('demo',before(platform='desktop',session_id='bound',turn_id='5')['context'])
                self.assertIsNone(before(platform='desktop',session_id='other',turn_id='6'))
                associate(db,'demo','unlink','bound')
                self.assertIsNone(before(platform='desktop',session_id='bound',turn_id='7'))
                self.assertIsNone(ask('2'))
                new=self.new()
                self.assertIn(new[:10],ask('3')['context'])
                self.assertEqual(project(db,'demo')['sha'],new)
                for n in ('2','2','no-turn'):
                    hooks['post_api_request'](session_id='onlyhere',turn_id=n,api_request_id='req',
                        usage={'input_tokens':7,'cache_read_tokens':3,'cache_write_tokens':0,'output_tokens':2},
                        response='not stored')
                self.assertEqual(db.execute('SELECT count(*),sum(fresh) FROM model_calls').fetchone()[:],(1,7))
                self.assertNotIn('onlyhere',str([tuple(x) for x in db.execute('SELECT * FROM model_calls')]))
            finally:
                db.close()
