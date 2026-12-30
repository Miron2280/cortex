"""Проверки на искусственных строках: секреты и домашние пути не упаковываются."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import public_snapshot as ps


class Snapshot(unittest.TestCase):
    def test_paths(self):
        for path in ('.git/config','AGENTS.md','.env','home.db','private/x.py','x/../y.py','cortex/private/db.py',
                     'docs/ru/AGENTS.md','docs/assets/private.svg','tests/other.py','scripts/private.py',
                     'extensions/dev-system/../../x.py','extensions/dev-system/.env','settings.json',
                     'extensions/local/plugin.yaml','extensions/local/__init__.py','workspace-policy.json',
                     'extensions/dev-system/workspace-policy.json','extensions/dev-system/settings.LOCAL.json'):
            self.assertFalse(ps.approved(path),path)
        self.assertTrue(ps.approved('cortex/integrations/clients.py'))
        self.assertTrue(ps.approved('extensions/dev-system/desktop/plugin.js'))
        for sample in ['C:'+chr(92)+'Users'+chr(92)+'person','/home/'+'someone/','sk-'+'x'*26,
                       'http'+'://192.168.10.1/','https'+'://name:pass@example.org/']:
            self.assertRegex(sample,ps.BLOCKED)

    def test_archive(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'core.zip'
            with patch.object(ps,'collect',return_value=('x',{'entry.py':('100644',b'pass\n')})):
                self.assertFalse(ps.export(out)['published'])
                with self.assertRaises(FileExistsError):
                    ps.export(out)
