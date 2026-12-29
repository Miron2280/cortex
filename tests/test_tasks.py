"""Сценарии приёмки, повторной проверки и отказа в завершении."""
from tests.test_local import RepoCase
from cortex.navigator import call


def event(op,key='',text='Проверка',ref=''):
    row=dict(op=op,id=key,note=text)
    if ref:
        row['ref']=ref
    return row


def proof(op='pass',key='R1'):
    return event(op,key,'Проверено на тестовом стенде','test_tasks.py')


class TaskTests(RepoCase):

    def status(self,**kwargs):
        return call(self.db,'task_status','demo',task='test',**kwargs)

    def update(self,*changes,version=None,sha=None):
        state=self.status()
        return call(self.db,'task_update','demo',task='test',changes=list(changes),
                    version=state['version'] if version is None else version,
                    expected_sha=sha or state['sha'])

    def create(self,mode='research'):
        return self.update(event('create',mode),event('requirement','R1'))

    def test_feedback_and_reopen(self):
        self.create()
        self.update(proof(),*(event('feedback',f'F{i}') for i in range(1,6)))
        state=self.update(*(proof('pass',f'F{i}') for i in range(1,5)))
        self.assertEqual(state['pending'],{'F5':'open'})
        with self.assertRaises(ValueError):
            self.update(event('close'))
        self.assertEqual(self.update(proof('pass','F5'),event('close'))['status'],'closed')
        self.assertEqual(self.update(event('feedback','F6'))['pending'],{'F6':'open'})
        self.assertIn('F6',call(self.db,'resume','demo',task='test')['workflow']['pending'])
        self.assertEqual(call(self.db,'context','demo',task='sample',task_id='test')['workflow'][0]['pending'],['F6'])

    def test_revision_and_decision(self):
        self.create()
        self.update(proof(),event('question','Q1'),event('blocker','B1'))
        self.assertEqual(self.status()['status'],'blocked')
        with self.assertRaises(ValueError):
            self.update(proof('pass','Q1'))
        result=self.update(event('answer','Q1'),event('resolve','B1'))
        self.assertEqual(result['pending'],{'R1':'stale'})
        self.assertEqual(self.update(proof(),event('decision'))['pending']['R1'],'stale')
        self.assertEqual(self.update(proof(),event('revise','R1'))['pending']['R1'],'open')
        self.assertEqual(self.update(proof('fail'))['pending']['R1'],'failed')

    def test_atomic_and_legacy(self):
        call(self.db,'record','demo',task='test',version=0,kind='goal',note='старая постановка')
        self.assertEqual(self.status()['status'],'journal')
        state=self.create()
        with self.assertRaises(ValueError):
            self.update(event('feedback','F1'),event('feedback','F1'))
        self.assertEqual(self.status()['version'],state['version'])
        for kw in [dict(version=0),dict(sha='0'*40)]:
            with self.assertRaises(ValueError):
                self.update(proof(),**kw)
        with self.assertRaises(ValueError):
            call(self.db,'record','demo',task='test',version=3,kind='check',note='готово')
        for change in (event('pass','R1'),event('live'),event('accept'),event('close'),
                       event('requirement','R2','password=demo')):
            with self.assertRaises(ValueError):
                self.update(change)
        self.assertEqual(self.status()['version'],3)

    def test_feature_release(self):
        self.create('feature')
        state=self.update(proof())
        self.assertEqual(state['missing'],['ci','deploy','live'])
        with self.assertRaises(ValueError):
            self.update(proof('deploy',''))
        state=self.update(*(proof(k,'') for k in ('ci','deploy','live')))
        self.assertEqual(state['status'],'awaiting_owner')
        for op in ('close','accept'):
            with self.assertRaises(ValueError):
                self.update(event(op))
        done=call(self.db,'accept','demo',task='test',version=state['version'],
                  expected_sha=state['sha'],note='Принято на стенде')
        self.assertEqual(done['status'],'closed')
        self.assertEqual(self.update(proof('ci',''))['missing'],['deploy','live'])

    def test_dirty_and_new_sha(self):
        self.create('fix')
        old=self.status()['sha']
        self.update(proof())
        (self.repo/'sample.py').write_text('pass')
        with self.assertRaises(ValueError):
            self.update(proof('ci',''))
        self.git('commit','-qam','next')
        self.refresh()
        state=self.status()
        self.assertEqual(state['pending']['R1'],'stale')
        self.assertEqual(state['items']['R1']['result']['sha'],old)
        self.assertEqual(self.update(proof(),*(proof(k,'') for k in ('ci','deploy','live')),
                                     event('close'))['status'],'closed')

    def test_empty_and_pagination(self):
        self.update(event('create','research'))
        with self.assertRaises(ValueError):
            self.update(event('close'))
        self.update(*(event('step',f'P{i}') for i in range(1,11)))
        self.assertEqual(self.status()['next_offset'],8)
        self.assertEqual(list(self.status(offset=8)['items']),['P9','P10'])
        self.assertEqual(len(self.status()['pending']),10)
