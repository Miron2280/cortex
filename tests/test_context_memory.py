"""Навигация и память: отдельные Git и SQLite, без доступа к рабочим проектам."""
from cortex.index.brief import render
from cortex.workflow.intake import assess
from cortex.navigator import call
from cortex.index.store import connect, index
from tests.test_local import RepoCase
from tests.test_tasks import event


class ContextCase(RepoCase):
    def commit_files(self,files):
        for path,text in files.items():
            target=self.repo/path
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_text(text,encoding='utf8')
        self.git('add','.')
        self.git('commit','-qm','context fixture')
        return self.refresh()['sha']

    def context(self,task='next_action flow.py',**opts):
        return call(self.db,'context','demo',task=task,**opts)

    def save(self,*changes,task='T',name='demo'):
        state=call(self.db,'task_status',name,task=task)
        return call(self.db,'task_update',name,task=task,version=state['version'],
                    expected_sha=state['sha'],changes=list(changes))


class Ranking(ContextCase):
    def setUp(self):
        super().setUp()
        self.sha=self.commit_files({
            'flow.py':'from actions import emit\ndef next_action():\n    return emit()\n',
            'actions.py':'def emit(): return 42',
            'navigator.py':'import flow\ndef resume():\n    return flow.next_action()  # flow.py',
            'test_route.py':'from flow import next_action as act\ndef test_route(): assert act() == 42',
            'guide.md':'Use next_action for routing.',
        })

    def test_declaration_beats_mentions(self):
        for text in ('next_action flow.py','next_action','flow.py:next_action',
                     'Покажи влияние `next_action` в `flow.py`'):
            with self.subTest(text=text):
                data=self.context(text,expected_sha=self.sha)
                self.assertEqual([(s['path'],s['symbol'],s['start'],s['stop']) for s in data['symbols']],
                                 [('flow.py','next_action',2,3)])
                self.assertEqual((data['code'][0]['path'],data['code'][0]['line']),('flow.py',2))
                self.assertEqual(data['incoming'][0]['owner'],'resume')
                self.assertEqual(data['outgoing'][0]['symbol'],'emit')
                self.assertEqual(data['test'][0]['path'],'test_route.py')
                self.assertEqual(data['docs'][0]['path'],'guide.md')
                self.assertEqual(data,self.context(text,expected_sha=self.sha))

    def test_explicit_scope_and_ambiguity(self):
        self.commit_files({'pkg/flow.py':'def next_action(): pass',
                           'one/api.ts':'export const loadItems = () => 1',
                           'two/api.ts':'export const loadItems = () => 2'})
        for text in ('next_action','loadItems api.ts','api.ts'):
            data=self.context(text)
            self.assertTrue(data['ambiguous'])
            self.assertIn('путь',data['ask_next'])
            self.assertFalse({'history','incoming','outgoing'} & data.keys())
        self.assertEqual(self.context()['symbols'][0]['path'],'flow.py')
        self.assertNotIn('symbol_not_in_path',self.context('Покажи flow.py')['gaps'])
        for path in ('pkg/flow.py','pkg\\flow.py','./pkg/flow.py'):
            data=self.context(f'{path}::next_action')
            self.assertEqual(data['symbols'][0]['path'],'pkg/flow.py')
            self.assertNotIn('incoming',data)
        self.assertEqual(self.context('loadItems two/api.ts')['symbols'][0]['path'],'two/api.ts')
        for text,gap in [('next_action missing/flow.py','path_not_indexed'),
                         ('x.h','path_not_indexed'),
                         ('next_action ../flow.py','path_not_indexed'),
                         ('next_action navigator.py','symbol_not_in_path')]:
            data=self.context(text)
            self.assertIn(gap,data['gaps'])
            self.assertFalse({'symbols','incoming','outgoing'} & data.keys())

    def test_same_name_in_file_and_short_budget(self):
        self.commit_files({'twice.py':'def run(): pass\ndef run(): return 42'})
        self.assertTrue(self.context('run twice.py')['ambiguous'])
        self.assertEqual(self.context('run twice.py:2')['symbols'][0]['start'],2)
        for size in (800,900,1100,4000,16000):
            data=self.context(budget=size)
            self.assertLessEqual(len(render(data)),size)
            self.assertEqual(data['symbols'][0]['symbol'],'next_action')
            if size==800:
                self.assertTrue(data['limited'])

    def test_missing_edges_and_weak_tests(self):
        self.commit_files({'isolated.py':'from missing import run\ndef unique_name(): run()',
                           'test_text.py':'# unique_name in prose only',
                           'test_wrong.py':'def test_old(): unique_name_old()',
                           'dead.py':'def orphan(): pass'})
        data=self.context('unique_name isolated.py')
        self.assertTrue({'no_incoming_refs','no_outgoing_refs','no_direct_test_ref','unresolved_targets'}
                        <=set(data['gaps']))
        self.assertEqual(data['unresolved'],[dict(line=2,symbol='run',target='missing.py')])
        self.assertEqual([(x['path'],x['via']) for x in data['test']],[('test_text.py','text')])
        self.assertIn('no_test_matches',self.context('orphan dead.py')['gaps'])
        self.assertNotIn('ask_next',data)

    def test_direct_test_after_graph_limit(self):
        self.commit_files({f'a{i}.py':'from flow import next_action\nnext_action()' for i in range(10)})
        data=self.context()
        self.assertTrue(data['limited'])
        self.assertIn('incoming_truncated',data['gaps'])
        self.assertNotIn('no_direct_test_ref',data['gaps'])
        self.assertEqual(data['test'][0],dict(path='test_route.py',line=2,via='syntax'))

    def test_indirect_test_is_not_direct_coverage(self):
        self.commit_files({'test_route.py':'from navigator import resume\ndef test_route(): assert resume()',
                           'use.py':'def another(): return missing_symbol()'})
        data=self.context()
        self.assertIn('no_direct_test_ref',data['gaps'])
        self.assertEqual(data['test'][0],dict(path='test_route.py',line=2,via='caller',through='navigator.py:resume'))
        not_found=self.context('missing_symbol')
        self.assertIn('no_symbol_resolved',not_found['gaps'])
        self.assertEqual(not_found['code'][0]['via'],'text')
        self.assertNotIn('symbols',not_found)


class Memory(ContextCase):
    def test_resume_across_sessions(self):
        self.save(event('create','research'),event('feedback','F1','Первая редакция'),
                  event('revise','F1','Проверять sample на пустом входе'),
                  event('decision',text='Оставить формат'),event('rejected',text='Не брать CSV'),
                  event('lesson','sample','Сохранять контракт','sample.py:1'),
                  *(event('step',f'P{i}') for i in range(1,9)))
        self.save(event('create','research'),event('decision',text='Личное замечание другой задачи'),task='OTHER')
        index(self.db,'other',self.repo,'HEAD')
        self.save(event('create','research'),event('feedback','F1','Не из этого проекта'),
                  event('lesson','sample','Чужая тема','test.md'),name='other')
        db=connect(self.repo.parent)
        self.addCleanup(db.close)
        data=call(db,'context','demo',task_id='T',task='sample')
        self.assertEqual([x['kind'] for x in data['prior_decisions']],['rejected','decision'])
        feedback=data['prior_feedback'][0]
        self.assertEqual((feedback['version'],feedback['id'],feedback['state']),(3,'F1','open'))
        self.assertIn('пустом входе',feedback['excerpt'])
        self.assertEqual([x['topic'] for x in data['prior_lessons']],['sample'])
        for unwanted in ('Первая редакция','Не из этого проекта','Чужая тема','Личное замечание'):
            self.assertNotIn(unwanted,render(data))
        anonymous=self.context('sample')
        self.assertIn('prior_lessons',anonymous)
        self.assertFalse({'prior_decisions','prior_feedback','events'} & anonymous.keys())
        self.save(event('pass','F1','Выполнено','test_sample.py'))
        self.assertEqual(self.context('sample',task_id='T')['prior_feedback'][0]['state'],'passed')
        self.commit_files({'sample.py':'def sample(): return 7'})
        current=self.context('sample',task_id='T')
        self.assertEqual(current['prior_feedback'][0]['state'],'stale')
        for key in ('prior_decisions','prior_feedback','prior_lessons'):
            self.assertTrue(all(x['recheck'] for x in current[key]))
        self.assertLessEqual(len(render(current)),4000)

    def test_lesson_by_source_and_not_by_prefix(self):
        self.commit_files({'flow.py':'def next_action(): pass'})
        self.save(event('create','research'),event('lesson','routing','Первый вывод','flow.py:1'),
                  event('lesson','next_action_old','Другая функция','old.py'),
                  event('lesson','next_action','Проверить переход','test_route.py'))
        self.assertEqual({x['topic'] for x in self.context()['prior_lessons']},{'routing','next_action'})
        self.save(event('retire','next_action','Неактуально'),
                  event('lesson','routing','Другой модуль','another.py:1'))
        self.assertNotIn('prior_lessons',self.context())

    def test_legacy_and_confidentiality(self):
        call(self.db,'record','demo',task='OLD',version=0,kind='decision',note='Сохранить API')
        self.assertEqual(self.context('sample',task_id='OLD')['prior_decisions'][0]['excerpt'],'Сохранить API')
        self.save(event('create','research'),event('lesson','sample','Проверено','https://example.test/a?token=hidden'),
                  event('feedback','F1','token=hidden'))
        for size in (800,1200,4000):
            data=self.context('sample',task_id='T',budget=size)
            self.assertLessEqual(len(render(data)),size)
            self.assertNotIn('hidden',render(data))
        for task in ('token=hidden','sample password=hidden'):
            with self.assertRaises(ValueError):
                self.context(task)
        (self.repo/'sample.py').write_text('pass')
        for data in (self.context('sample',task_id='OLD'),
                     self.context('sample',task_id='OLD',mode='snapshot',expected_sha='0'*40)):
            self.assertIn('blocked',data)
            self.assertFalse({'code','events','prior_decisions','prior_lessons','prior_feedback'} & data.keys())
        self.assertTrue(self.context('sample',task_id='OLD',mode='overlay')['prior_decisions'][0]['recheck'])


class Clarify(ContextCase):
    def test_one_material_fork(self):
        text='Добавь массовое удаление записей через очередь'
        data=self.context(text)
        self.assertEqual(data['intake']['depth'],'R3')
        self.assertEqual(data['fork']['gap'],'retention')
        self.assertEqual(len(data['fork']['options']),2)
        self.assertEqual(len(data['check_before_asking']),1)
        self.assertEqual(data['ask_next'].count('?'),1)
        self.assertEqual(data['ask_next'],(assess(text) or {})['ask_next'])
        for text in ('Исправь опечатку','Проверь массовое удаление','sample',
                     'Добавь массовое редактирование атомарно, всё или ничего'):
            self.assertNotIn('ask_next',self.context(text))
        self.assertFalse(call(self.db,'resume','demo')['tasks'])

    def test_existing_question_answer_and_revision(self):
        text='Добавь массовое редактирование'
        first=self.context(text)['ask_next']
        self.save(event('create','feature',text),event('question','Q1','Какие строки менять?'),
                  event('question','Q2',first))
        self.assertEqual(self.context(text,task_id='T')['question_id'],'Q1')
        self.save(event('answer','Q1','Только выбранные'))
        second=self.context('sample',task_id='T')
        self.assertEqual(second['question_id'],'Q2')
        self.assertEqual(second['fork']['gap'],'partial_failure')
        self.save(event('answer','Q2','Остановить все строки'))
        settled=self.context(text,task_id='T')
        self.assertNotIn('ask_next',settled)
        self.assertEqual(settled['prior_decisions'][0]['id'],'Q2')
        self.save(event('revise','Q2','Как обрабатывать повтор?'))
        revised=self.context(text,task_id='T')
        self.assertEqual(revised['ask_next'],'Как обрабатывать повтор?')
        self.assertEqual([x['id'] for x in revised['prior_decisions']],['Q1'])

    def test_preview_branches_and_explicit_scope(self):
        for text,gap in [('Добавь интеграцию с каталогом','integration'),
                         ('Переработай архитектуру всей платформы','compatibility'),
                         ('Добавь массовое редактирование цен','publication'),
                         ('Добавь массовое редактирование цен без публикации','partial_failure')]:
            preview=call(self.db,'workbench','demo',operation='preview',params=dict(text=text))
            self.assertEqual(preview['hints']['fork']['gap'],gap)
            self.assertEqual(self.context(text)['ask_next'],preview['hints']['ask_next'])
        self.assertNotIn('ask_next',self.context('Добавь массовое редактирование цен атомарно без публикации'))

    def test_recorded_decision_is_not_a_new_question(self):
        text='Добавь массовую загрузку'
        self.save(event('create','feature',text))
        self.assertEqual(self.context('sample',task_id='T')['fork']['gap'],'partial_failure')
        self.save(event('decision',text='При ошибке откатить весь пакет'))
        self.assertNotIn('ask_next',self.context('sample',task_id='T'))
        self.assertNotIn('ask_next',self.context(text,task_id='T'))
        self.assertIn('ask_next',self.context(text))
