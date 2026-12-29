"""От обращения без Git до связанного, но ещё не реализованного продукта."""
import tempfile
from pathlib import Path
import unittest
from cortex.navigator import call
from cortex.index.store import connect
from cortex.release.bootstrap import materialize
from cortex.quality.experiments import cases,evaluate

ANSWERS=dict(template='python',user='Диспетчер',problem='Вручную считает число машин для заказа',
             outcome='По числу коробок вернуть минимальное количество машин вместимостью 12 коробок',
             success='Для нуля, неполной и полной загрузки получаем точное целое',
             excluded='Оптимизация маршрута',constraints='Локальный расчёт. Вход — неотрицательное целое.',
             decision='Целочисленная формула на Python вместо ручного округления, без сети',
             features=['Расчёт числа машин с округлением вверх, вместимость 12 коробок',
                       'При отсутствии коробок не отправлять машину'],
             examples=[dict(item=i,input=a,expected=b) for i,a,b in [(1,1,1),(1,12,1),(1,13,2),(2,0,0)]])


class NewProduct(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        self.db=connect(self.folder)
        self.addCleanup(self.db.close)

    def op(self,key,**params):
        return call(self.db,'workbench','no-project',operation=key,params=params)

    def test_routes(self):
        for text,kind in [('Как создать новый продукт?','question'),('Сравни подходы','research'),
                          ('Разработка нового продута','product'),('Спроектируй прототип','design'),
                          ('Исправь ошибку','fix'),('Добавь фильтр','feature'),('Проведи аудит','audit'),
                          ('Разбей модуль на части','refactor'),('Напиши инструкцию','docs'),('Выпусти версию','release')]:
            with self.subTest(text=text):
                self.assertEqual(self.op('preview',text=text)['hints']['suggested'],kind)
        for text in ('Спроектируй новый сервис','Почему не новый продукт?'):
            data=self.op('preview',text=text)
            self.assertEqual((data['route'],data['hints']['lifecycle']),('read','greenfield'))
        with self.assertRaises(ValueError):
            self.op('propose',id='fleet',text='Создадим новый продукт?')
        self.assertFalse(self.op('portfolio')['items'])

    def test_create(self):
        first=self.op('propose',id='fleet',text='Создай новый продукт для диспетчера')
        with self.assertRaises(ValueError):
            materialize(self.folder,'','fleet',first['fingerprint'],self.folder)
        with self.assertRaises(ValueError):
            self.op('refine',id='fleet',version=1,answers={**ANSWERS,'examples':ANSWERS['examples'][:2]})
        ready=self.op('refine',id='fleet',version=1,answers=ANSWERS)
        self.assertEqual(ready['state'],'ready')
        self.assertIsNone(ready['ask_next'])
        self.assertIn('пользоваться',first['ask_next'])
        with self.assertRaises(ValueError):
            self.op('refine',id='fleet',version=1,answers=dict(user='Другой'))
        self.assertEqual(self.op('idea',id='fleet',version=1)['state'],'discovery')
        result=materialize(self.folder,'','fleet',ready['fingerprint'],self.folder)
        self.assertEqual(result['status'],'contract_only')
        self.assertEqual(self.op('idea',id='fleet')['state'],'linked')
        self.assertEqual(call(self.db,'workbench','fleet',operation='flow',params=dict(task='MVP-1'))['next'],'assign')
        with self.assertRaises(ValueError):
            materialize(self.folder,'','fleet',ready['fingerprint'],self.folder)

    def test_explicit_stack(self):
        from cortex.release.bootstrap import files
        from cortex.quality.test_runs import run
        self.op('propose',id='fleet',text='Создай приложение для диспетчера')
        answers=dict(ANSWERS)
        del answers['template']
        result=self.op('refine',id='fleet',version=1,answers=answers)
        self.assertEqual(result['state'],'stack')
        spec=files(dict(ANSWERS,idea='Первый сценарий',template='brief'))
        self.assertEqual(set(spec),{'README.md','scenarios.json'})
        ready=self.op('refine',id='fleet',version=2,answers={'template':'typescript'})
        root=Path(materialize(self.folder,'','fleet',ready['fingerprint'],self.folder)['root'])
        self.assertFalse(run(root,['product.test.ts'])['success'])
        (root/'product.ts').write_bytes(b'export function solve(value:number) { return Math.ceil(value / 12); }\n')
        self.assertTrue(run(root,['product.test.ts'])['success'])

    def test_invalidate_examples(self):
        self.op('propose',id='fleet',text='Создай новый продукт для диспетчера')
        self.op('refine',id='fleet',version=1,answers=ANSWERS)
        info=self.op('refine',id='fleet',version=2,answers=dict(features=['Другая формула']))
        self.assertNotIn('examples',info['body'])
        self.assertIn('decision',info['questions'])

    def test_experiments(self):
        from cortex.release.bootstrap import files
        payload=files(dict(ANSWERS,idea='Диспетчер'))
        example=cases(payload,['product.py'],['test_product.py'])
        self.assertFalse(evaluate('def solve(n):return n//12',example)['ok'])
        self.assertTrue(evaluate('def solve(n):return (n+11)//12',example)['ok'])
        with self.assertRaises(ValueError):
            cases({'tests.py':'print(123)'},['product.py'],['tests.py'])
