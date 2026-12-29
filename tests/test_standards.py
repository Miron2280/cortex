"""Политика из снимка для контроля дельты; рабочие правки её не меняют."""
from tests.test_local import RepoCase
from cortex.quality.standards import policy
from cortex.index.store import project
from cortex.navigator import call
from cortex.agents.candidates import build
from cortex.quality.metrics import warnings,measure


class Standards(RepoCase):
    def configure(self,line):
        file=self.repo/'.cortex.toml'
        file.write_text('[quality]\n'+line+'\n',encoding='utf-8')
        self.git('add','.')
        self.git('commit','-qm','rules')
        self.refresh()
        return policy(project(self.db,'demo'))

    def test_pinned(self):
        (self.repo/'sample.py').write_text('# Remove this entry after processing\ndef sample():\n    return 3\n')
        self.configure('comments="ru"\nfile_lines=3')
        (self.repo/'.cortex.toml').write_text('[quality]\ncomments="en"')
        result=call(self.db,'quality','demo')
        self.assertEqual(result['counts'],{'comment_language':1,'large_file_growth':1})
        self.assertEqual(result['policy']['comments'],'ru')
        with self.assertRaises(ValueError):
            build({'sample.py':'pass\n'},['sample.py'],[dict(path='sample.py',old='pass',
                  new='# Remove this entry after processing\npass')],policy=result['policy'])

    def test_safe(self):
        for rule in ['file_lines=501','branches=false','hooks=["bad"]','comments="auto"','function_lines=0']:
            with self.assertRaises(ValueError):
                self.configure(rule)

    def test_existing_comments(self):
        rules=self.configure('comments="en"')
        old='# Не возвращаем отрицательный остаток\n'
        new=old+'# GET /api/items\n# https://example.invalid/path\ntext="Данные из локальной базы"\n'
        a,b=[measure('sample.py',s.encode())for s in (old,new)]
        self.assertFalse(list(warnings(a,b,rules)))
