"""Выбор только по актуальному предмету. История не заменяет проверку."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from cortex.navigator import call
from tests.test_dispatch import Sandbox, future
from tests.test_tasks import event, proof


class Research(Sandbox):
    def setUp(self):
        super().setUp()
        self.update(1,event('requirement','R1','Проверить фильтры'))
        opts=[dict(name=n,benefit='скорость',risk='стоимость',operations='диагностика',source='README.md')
              for n in ('A','B')]
        self.report: dict=dict(problem='Поиск',options=opts,choice='A',why='проще',test='замер',
                         rollback='откат',revisit='рост времени',visuals=['https://example.org'])
        self.check=dict(option='A',ref='sample.py',note='замер',result='pass')

    def save(self,rev=0,**kw):
        return self.op('save_study',task='T',revision=rev,report=self.report,expected_sha=self.sha,**kw)

    def context(self,query):
        return call(self.db,'context','demo',task_id='T',task=query)

    def test_scope_and_history(self):
        self.save(task_version=2,subjects=['R1'],checks=[self.check])
        summary=self.op('owner',task='T')
        self.assertEqual(summary['untested'],['B'])
        self.assertIn('single_source',summary['gaps'])
        self.assertEqual(self.op('comparisons',query='фильтры')['candidates'][0]['task'],'T')
        self.assertEqual(len(summary['registry']['assets']),3)
        self.assertEqual(self.context('фильтры')['comparison'][0]['choice'],'A')
        self.assertNotIn('comparison',self.context('billing'))
        self.assertEqual(self.context('R1')['comparison'][0]['choice'],'A')
        self.update(2,proof())
        self.assertFalse(self.op('study',task='T')['recheck'])
        self.update(3,event('revise','R1','Выгрузка'))
        self.assertNotIn('comparison',self.context('фильтры'))
        self.assertFalse(self.op('comparisons',query='фильтры')['candidates'])
        self.assertEqual(self.op('owner',task='T')['reasons'],['task_changed'])
        self.save(1,subjects=['R1'],checks=[dict(self.check,result='fail')])
        out=self.op('owner',task='T')
        self.assertIsNone(out['recommendation'])
        self.assertEqual(out['reasons'],['choice_failed'])
        self.assertEqual([x['rev'] for x in out['history']],[2,1])
        self.assertEqual(self.op('study',task='T',revision=1)['registry']['subjects']['R1'],'Проверить фильтры')

    def test_validity(self):
        for kw in [dict(task_version=1),dict(subjects=['R2']),dict(checks=[self.check,self.check]),
                   dict(valid_until=future(-1)),dict(checks=[dict(self.check,ref='file:///bad')])]:
            with self.assertRaises(ValueError):
                self.save(**kw)
        self.report['visuals'].append('https://EXAMPLE.org:443/')
        with self.assertRaises(ValueError):
            self.save()
        self.report['visuals'].pop()
        self.save(valid_until=future())
        with patch('cortex.workflow.research.datetime',wraps=datetime) as clock:
            clock.now.return_value=datetime.now(timezone.utc)+timedelta(days=1)
            self.assertEqual(self.op('owner',task='T')['reasons'],['expired'])
        (self.repo/'README.md').write_text('v2')
        self.git('commit','-qam','next')
        self.refresh()
        self.assertEqual(self.op('owner',task='T')['reasons'],['snapshot_changed'])

    def test_debt_timeline(self):
        def scan(text):
            (self.repo/'sample.py').write_text(text,encoding='utf8')
            self.git('commit','-qam','next')
            sha=self.refresh()['sha']
            self.op('scan',expected_sha=sha)
            return self.op('debt')['items'][0]
        item=scan('# решение PO 1')
        self.assertEqual(item['priority'],'new')
        key=item['fingerprint']
        self.op('triage',fingerprint=key,version=1,status='resolved',note='проверено',expected_sha=item['last_sha'])
        item=scan('# решение PO 2')
        self.assertEqual(item['priority'],'recurring')
        self.assertEqual(scan('pass')['priority'],'recheck')
        result=self.op('debt_history',fingerprint=key)
        self.assertEqual([e['event'] for e in result['events']],['observed','triage','observed'])
        self.assertEqual(result['events'][1]['note'],'проверено')
        self.assertEqual(len(result['observations']),2)
