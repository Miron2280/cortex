"""Изоляция знаний и контроль действий. Все проекты и квитанции тестовые."""
import json
from tests.test_context_memory import ContextCase
from tests.test_tasks import event,proof
from cortex.index.store import project
from cortex.workflow import learning
from cortex.workflow.knowledge import related
from cortex.agents.telemetry import history,estimate
from cortex.agents.behavior import configure,context,inspect
from cortex.agents.continuity import configure as follow,record_call


class Decisions(ContextCase):
    def test_review_only_confirmed_in_same_snapshot(self):
        p=project(self.db,'demo')
        self.save(event('create','research','Проверить sample'),event('requirement','R1'),
                  event('decision',text='Обрабатывать sample через адаптер'),proof('fail'))
        self.assertFalse(learning.candidates(self.db,p)['items'])
        self.save(proof(),event('close'))
        a,b=learning.candidates(self.db,p)['items']
        self.assertEqual((a['kind'],b['kind']),('repair','decision'))
        self.assertFalse(related(self.db,p,'OTHER',['sample']))
        def decide(obj,choice):
            with self.db:
                return learning.review(self.db,p,'T',obj['topic'],obj['version'],p['sha'],choice)
        decide(b,'keep')
        with self.assertRaises(ValueError):
            decide(a,'skip')
        self.assertEqual(related(self.db,p,'OTHER',['sample'])[0]['topic'],b['topic'])
        self.save(event('create','research','Проверить sample'),task='OTHER')
        self.assertTrue(learning.connections(self.db,p,'OTHER')['related'])
        self.assertFalse(learning.connections(self.db,p,'T')['related'])
        a,=learning.candidates(self.db,p)['items']
        decide(a,'skip')
        self.assertFalse(learning.candidates(self.db,p)['items'])
        self.commit_files({'another.py':'def another(): pass'})
        self.assertFalse(related(self.db,project(self.db,'demo'),'OTHER',['sample']))

    def test_reopened_or_dirty(self):
        p=project(self.db,'demo')
        self.save(event('create','research'),event('requirement','R1'),event('decision',text='Правило sample'),proof())
        item,=learning.candidates(self.db,p)['items']
        (self.repo/'sample.py').write_text('pass')
        with self.assertRaises(ValueError):
            learning.review(self.db,p,'T',item['topic'],item['version'],p['sha'],'keep')
        self.save(event('feedback','F1'))
        self.assertTrue(learning.candidates(self.db,p)['items'][0]['recheck'])


class Routing(ContextCase):
    def test_versions(self):
        from cortex.agents.routing import graphify
        from cortex.integrations.graph_cache import coordinates
        p=project(self.db,'demo')
        node=dict(_origin='ast',label='sample()',_callable=True,id='f',source_file='sample.py',source_location='L1')
        link=dict(_origin='ast',target='f',relation='calls',confidence='EXTRACTED',
                  source_file='test_sample.py',source_location='L1')
        links=list(coordinates(dict(nodes=[node],edges=[link,dict(link,confidence='INFERRED')]),
                               {'sample.py','test_sample.py'}))
        self.assertEqual(len(links),1)
        with self.db:
            self.db.execute('INSERT INTO cx_graph VALUES(?,?,?,?,?,?,?)',('demo',p['sha'],*links[0]))
        self.assertEqual(graphify(self.db,p,['sample']),['sample.py:1','test_sample.py:1'])
        self.commit_files({'unrelated.py':'pass'})
        self.assertFalse(graphify(self.db,project(self.db,'demo'),['sample']))


class Metrics(ContextCase):
    def test_teams_and_budget(self):
        p=project(self.db,'demo')
        follow(self.db,'demo','enable',p['sha'])
        configure(self.db,'demo','guard',p['sha'],110,1)
        for i in range(4):
            data=dict(session='root' if not i else 'child-'+str(i),parent='root' if i else '',
                      turn=str(i),route='git',names=['sample'])
            q=context(self.db,'demo',data,dict(project='demo',context=''))
            if i:
                self.assertIn('Другая ветка',q['context'])
            for k in range(2):
                record_call(self.db,'demo',data['session'],data['turn'],str(k),
                            dict(input_tokens=35,output_tokens=5,cache_read_tokens=20,cache_write_tokens=0),
                            'hermes-child' if i else 'hermes')
            payload=dict(**data,call='read',tool='read_file',path='sample.py',slice='[1, 2000]',quantity=1)
            self.assertFalse(inspect(self.db,'demo',self.repo,payload))
            inspect(self.db,'demo',self.repo,dict(**payload,finish=True,ok=True,size=20))
        self.db.execute('UPDATE cx_turn SET started=unixepoch()-400')
        self.db.commit()
        self.assertEqual(estimate(self.db,'demo','git')['child'],80)
        rows=history(self.db,'demo')
        self.assertEqual(rows['modes'][0]['average'],80)
        self.assertEqual(sum(r['used'] for r in rows['agents']),320)
        self.assertEqual(sum(r['cached'] for r in rows['days']),160)
        self.assertNotIn('sample.py',json.dumps(rows))
        self.assertNotIn('child-1',json.dumps(rows))
        data=dict(session='next',turn='new',route='git',names=[])
        context(self.db,'demo',data,dict(project='demo',context=''))
        record_call(self.db,'demo','next','new','req',dict(input_tokens=45,output_tokens=1,
                    cache_read_tokens=900,cache_write_tokens=0))
        stop=inspect(self.db,'demo',self.repo,dict(**data,call='go',tool='delegate_task',quantity=1))
        self.assertIn('истории',stop['message'])
        self.assertEqual(history(self.db,'other')['days'],[])
