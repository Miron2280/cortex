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
    def test_native_routing_survives_reindex_without_side_cache(self):
        from cortex.agents.routing import shortlist
        from cortex.index.graph import impact
        src = 'function calc(x) { return x; }\nfunction run() { return calc(2); }'
        self.commit_files({'app.js':src,'bundle.js':src,'caller.py':'from sample import sample\nsample()'})
        p=project(self.db,'demo')
        self.assertIn('caller.py:2',shortlist(self.db,p,['sample'],'graph'))
        self.assertIn('candidates',impact(self.db,p,'calc'))
        for path in ('app.js','bundle.js'):
            definition=impact(self.db,p,'calc',path)['definitions'][0]
            self.assertEqual([(r['path'],r['line']) for r in definition['incoming']],[(path,2)])
            hit=impact(self.db,p,'run',path)['definitions'][0]['outgoing'][0]
            self.assertEqual((hit['path'],hit['relation']),(path,'candidate'))
        self.commit_files({'app.js':src.replace('calc(2)','obj.calc(2)'), 'caller.py':'pass'})
        p=project(self.db,'demo')
        self.assertNotIn('caller.py:2',shortlist(self.db,p,['sample'],'graph'))
        self.assertFalse(impact(self.db,p,'calc','app.js')['definitions'][0]['incoming'])
        self.assertEqual(impact(self.db,p,'run','app.js')['definitions'][0]['gaps'][0]['status'],'AMBIGUOUS')

    def test_shadowed_calls_and_same_line_owners(self):
        from cortex.visualization.atlas import build
        from cortex.index.graph import impact
        src = ('function entry(){return helper()} function helper(){return 1} helper();\n'
               'function byArg(helper){return helper()}\n'
               'const byArrow=helper=>helper();\n'
               'function byLocal(){const helper=other; helper()}\n'
               'function byVar(){if(false){var helper=other} helper()}\n'
               'function byPattern({x: helper}){helper()}\n'
               'try{}catch(helper){helper()}\n'
               'function unique(){return 1} function demo(unique){unique()}\n'
               'function run(){helper()}')
        self.commit_files({'same.js':src, 'other.js':'function helper(){}'})
        p=project(self.db,'demo')
        calls=impact(self.db,p,'helper','same.js')['definitions'][0]['incoming']
        self.assertEqual({(r['owner'],r['line']) for r in calls},{('entry',1),('<module>',1),('run',9)})
        self.assertFalse(impact(self.db,p,'unique')['definitions'][0]['incoming'])
        graph=build(self.db,p)
        nodes=graph['nodes']
        links={(nodes[i]['name'],nodes[j]['name'],line) for i,j,relation,line in graph['edges']
               if relation=='candidate' and nodes[j]['path']=='same.js'}
        self.assertEqual(links,{('entry','helper',1),('same.js','helper',1),('run','helper',9)})

    def test_legacy_exports_never_indexed(self):
        from cortex.universal.registry import allowed
        for path in ('graphify-out/graph.json','docs/Graphify-out/GRAPH_REPORT.md','graphify-out/graph.html'):
            self.assertFalse(allowed(path,unknown=True))
        self.assertTrue(allowed('docs/graph.json'))

    def test_short_and_cyrillic_names_reach_prompt(self):
        import runpy
        from pathlib import Path
        from cortex.agents.routing import prompt
        classify=runpy.run_path(str(Path(__file__).resolve().parents[1]/'extensions/dev-system/__init__.py'))['classify']
        self.commit_files({'symbols.py':'def Расчет(): pass\ndef fn(): pass\nРасчет()\nfn()'})
        p=project(self.db,'demo')
        for name,line in [('Расчет',3),('fn',4)]:
            args=classify(f'Кто вызывает {name}?')
            self.assertEqual(args,dict(route='graph',names=[name]))
            result=prompt(self.db,p,dict(cap=100,workers=1,task=''), 'team','thread',args,
                          dict(used=0, measured=0, calls=0))
            self.assertIn(f'symbols.py:{line}',result)
        self.assertFalse(classify('Кто вызывает ПарольАдмина?')['names'])

    def test_only_visible_unique_declarations_can_hint_a_local_call(self):
        from cortex.index.graph import impact
        self.commit_files({'a.js': 'function one(){const fn=()=>2;fn()}\nfunction two(){fn()}\n',
                           'b.js': 'function fn() {}', 'c.js':'function fn(){}\nfunction fn(){}\nfn()'})
        p=project(self.db,'demo')
        definition=impact(self.db,p,'fn','a.js')['definitions'][0]
        self.assertEqual([r['owner'] for r in definition['incoming']],['one'])
        self.assertFalse(self.db.execute("SELECT 1 FROM refs WHERE target='c.js' AND symbol='fn'").fetchone())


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
