"""Изолированная проверка рабочего дерева без изменения основной базы."""
from unittest.mock import patch
from tests.test_local import RepoCase
from cortex.navigator import call
from cortex.index.overlay import capture
from cortex.index.brief import render
from cortex.index.store import project


class Overlay(RepoCase):
    def test_graph_and_quality(self):
        path=self.repo/'sample.py'
        path.write_text('def staged(): pass')
        self.git('add','sample.py')
        path.write_text('# решение PO\ndef current(): pass',encoding='utf8')
        (self.repo/'caller.py').write_text('from sample import current\ndef consume(): current()')
        (self.repo/'README.md').unlink()
        base=call(self.db,'impact','demo',symbol='sample')
        partial=call(self.db,'impact','demo',symbol='current',local=True)
        self.assertFalse(partial['definitions'][0]['incoming'])
        result=call(self.db,'impact','demo',symbol='current',local=True,include_new=True)
        self.assertEqual(result['definitions'][0]['incoming'][0]['owner'],'consume')
        self.assertNotEqual(partial['overlay']['fingerprint'],result['overlay']['fingerprint'])
        self.assertFalse(call(self.db,'search','demo',query='sample',local=True)['docs'])
        self.assertEqual(call(self.db,'quality','demo',local=True)['counts'],{'author_comment':1})
        self.assertIn('current',call(self.db,'inspect','demo',local=True,path='sample.py')['lines'][1])
        self.assertEqual(call(self.db,'impact','demo',symbol='sample'),base)
        self.assertFalse(call(self.db,'impact','demo',symbol='current')['definitions'])

    def test_head(self):
        self.git('switch','-qc','other')
        path=self.repo/'sample.py'
        path.write_text('def moved(): pass')
        self.git('commit','-qam','change')
        info=call(self.db,'context','demo',task='moved',mode='overlay',budget=1100)
        self.assertEqual(info['symbols'][0]['symbol'],'moved')
        self.assertEqual(info['overlay']['branch'],'other')
        self.assertLessEqual(len(render(info)),1100)
        original=project(self.db,'demo')['sha']
        self.assertNotEqual(info['sha'],original)
        self.assertIn('blocked',call(self.db,'context','demo',mode='overlay',task='moved',expected_sha=original))
        self.assertIn('blocked',call(self.db,'context','demo',task='moved'))

    def test_denial(self):
        (self.repo/'private_key.py').write_text('def private():pass')
        with self.assertRaises(ValueError):
            call(self.db,'inspect','demo',local=True,path='private_key.py',include_new=True)
        with self.assertRaises(ValueError):
            call(self.db,'record','demo',local=True,task='bad')
        with self.assertRaises(ValueError):
            call(self.db,'inspect','demo',local=True,path='../outside')
        first=capture(project(self.db,'demo'),False)
        (self.repo/'sample.py').write_text('pass')
        second=capture(project(self.db,'demo'),False)
        with patch('cortex.index.overlay.capture',side_effect=[first,second]),self.assertRaises(ValueError):
            call(self.db,'search','demo',local=True,query='sample')
