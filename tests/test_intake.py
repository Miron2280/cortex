"""Проверки правил постановки, отказов и лимитов ответа."""
from cortex.index.brief import render
from cortex.workflow.intake import assess
from cortex.navigator import call
from tests.test_local import RepoCase


class IntakeTests(RepoCase):
    def test_depth(self):
        for depth,text in enumerate(['Исправь опечатку в заголовке','Добавь фильтр',
                'Добавь массовое редактирование','Опять зависает очередь',
                'Переработай архитектуру всей платформы']):
            with self.subTest(text=text):
                hints=assess(text) or {}
                self.assertEqual(hints['depth'],f'R{depth}')
        self.assertIsNone(assess('cards_oz_documents'))
        self.assertIsNone(assess('add'))

    def test_read_only(self):
        result=call(self.db,'context','demo',task='Изучи новый экран, ничего не меняй')
        self.assertTrue(result['intake']['read_only'])
        self.assertIn('визуальные',result['research'][0])
        self.assertFalse(call(self.db,'resume','demo')['tasks'])
        with self.assertRaises(ValueError):
            call(self.db,'context','demo',task='Исправь пароль; password=sample')

    def test_dirty_keeps_only_intake(self):
        (self.repo/'extra.py').write_text('pass')
        text=('Не работает фильтр, кнопка слишком большая, не сохраняется выбранный кабинет, '
              'неправильно отображается цена, ещё пропала сортировка.')
        for size in (800,4000):
            result=call(self.db,'context','demo',task=text,budget=size)
            self.assertLessEqual(len(render(result)),size)
            self.assertIn('blocked',result)
            self.assertFalse({'code','history','docs','events','test','symbols'} & result.keys())
            self.assertEqual(result['intake']['candidate_count'],5)
        self.assertEqual([x['candidate'] for x in result['draft']],['feedback']*5)
        self.assertFalse(call(self.db,'resume','demo')['tasks'])

    def test_constraints(self):
        result=call(self.db,'context','demo',task='Добавь массовый выбор; не меняй историю')
        self.assertEqual(result['draft'][1]['candidate'],'constraint')
        self.assertIn('частичной',result['check_before_asking'][0])
        self.assertNotIn('intake',call(self.db,'context','demo',task='sample'))
