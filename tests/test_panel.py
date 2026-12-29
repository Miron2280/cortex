"""Приёмка автономной проекции на реальном Git и изолированной папке приложения."""
from pathlib import Path
import json
from unittest.mock import patch

from tests.test_local import RepoCase
from cortex.visualization import panel_store as panel
from cortex.agents import continuity
from cortex.index.store import project


class LocalPanel(RepoCase):
    def setUp(self):
        super().setUp()
        self.sha=project(self.db,'demo')['sha']
        self.out=self.repo.parent/'user'/'panel'
        self.addCleanup(patch.stopall)
        patch.object(panel,'installed',return_value=True).start()
        patch.object(panel,'location',return_value=self.out).start()
        continuity.configure(self.db,'demo','enable',self.sha)
        seed=panel.configure(self.db,'demo','enable',self.sha,'sample')['generation']
        assert seed
        self.seed=seed.split(':')[0]

    def file(self,kind):
        return self.out/f"{panel.slot('demo')}-{self.seed}-{kind}-0.json"

    def test_corrupted_piece_same_size(self):
        note=self.file('notes')
        data=note.read_bytes()
        self.assertIn(b'cortex-notes-1',data)
        note.write_bytes(data.replace(b'cortex-notes-1',b'cortex-notes-x'))
        self.assertTrue(panel.build(self.db,'demo'))
        self.assertFalse(note.exists())
        self.assertFalse(panel.build(self.db,'demo'))

    def test_missing_piece(self):
        self.file('map').unlink()
        self.assertTrue(panel.build(self.db,'demo'))
        self.assertFalse(panel.build(self.db,'demo'))
        updated=panel.status(self.db,'demo')
        assert updated
        self.assertNotEqual(updated['seed'].split(':')[0],self.seed)
        self.assertEqual(len(panel.valid_parts(self.out,panel.slot('demo'))),2)

    def test_disable_only_removes_owned_files(self):
        other=self.out/'my-project.json'
        other.write_text('safe')
        data=json.loads(self.file('map').read_text(encoding='utf-8'))
        self.assertEqual(data['sha'],self.sha)
        self.assertNotIn('password',str(data))
        self.assertEqual(json.loads(self.file('notes').read_text(encoding='utf-8'))['schema'],'cortex-notes-1')
        continuity.configure(self.db,'demo','disable',self.sha)
        self.assertFalse(panel.valid_parts(self.out,panel.slot('demo')))
        self.assertEqual(other.read_text(),'safe')
        self.assertFalse(panel.build(self.db,'demo'))

    def test_refresh_on_edit_and_failed_refresh(self):
        (self.repo/'sample.py').write_text('def edited(): return 42\n')
        with patch.object(panel,'signature',side_effect=['a','b']),self.assertRaises(ValueError):
            panel.build(self.db,'demo')
        self.assertTrue(self.file('map').exists())
        self.assertTrue(panel.build(self.db,'demo'))
        self.assertFalse(self.file('map').exists())
        self.assertFalse(panel.build(self.db,'demo'))
