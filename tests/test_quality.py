"""Дельта исходников и перенос инженерных решений между задачами."""
from tests.test_local import RepoCase
from cortex.navigator import call
from cortex.index.store import index
from cortex.quality.metrics import measure,warnings


class QualityTests(RepoCase):
    def test_existing_vs_added(self):
        old='// решение PO\nconst a = "решение PO";\n'+'\n'*498
        new=old+'// PO утвердил\n'
        a,b=[measure('screen.tsx',s.encode()) for s in (old,new)]
        self.assertEqual(list(warnings(a,a)),[])
        issues=list(warnings(a,b))
        self.assertEqual([x['rule'] for x in issues],['large_file_growth','author_comment'])
        self.assertEqual(issues[-1]['line'],501)
        self.assertFalse(measure('script.py','print("решение PO")'.encode())['comments'])
        self.assertTrue(measure('script.py','"""решение PO"""'.encode())['comments'])

    def test_clones(self):
        body='def sample():\n'+''.join(f'    a={i}\n' for i in range(12))
        (self.repo/'sample.py').write_text(body)
        self.git('commit','-qam','original')
        (self.repo/'copy.py').write_text(body)
        self.git('add','copy.py')
        self.git('commit','-qm','copy')
        self.refresh()
        report=call(self.db,'quality','demo')
        self.assertEqual(report['counts'],{'same_python_ast':1})
        self.assertEqual(report['warnings'][0]['other']['path'],'sample.py')
        with self.assertRaises(ValueError):
            call(self.db,'quality','demo',path='../secrets.py')

    def test_knowledge(self):
        def save(*events):
            info=call(self.db,'task_status','demo',task='test')
            return call(self.db,'task_update','demo',task='test',version=info['version'],
                        expected_sha=info['sha'],changes=list(events))
        def search(project='demo'):
            return call(self.db,'context',project,task='sample',mode='snapshot').get('prior_lessons',[])
        save(dict(op='create',id='research',note='Сравнение'))
        lesson=dict(op='lesson',id='sample',note='Сохранить формат',ref='docs/notes.md')
        with self.assertRaises(ValueError):
            save({**lesson,'ref':''})
        save(lesson)
        self.assertFalse(search()[0]['recheck'])
        save({**lesson,'note':'Проверять формат повторно'})
        self.assertEqual([x['excerpt'] for x in search()],['Проверять формат повторно'])
        index(self.db,'other',self.repo,'HEAD')
        self.assertFalse(search('other'))
        (self.repo/'sample.py').write_text('pass')
        self.git('commit','-qam','change')
        self.refresh()
        self.assertTrue(search()[0]['recheck'])
        save(dict(op='retire',id='sample',note='Устарело'))
        self.assertFalse(search())
