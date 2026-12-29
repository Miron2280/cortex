"""Check the public quick starts against real Git blobs and Cortex's local graph."""
from pathlib import Path
import re
import tomllib
import unittest

from navigator import call
from public_snapshot import approved
from test_local import RepoCase

ROOT = Path(__file__).resolve().parent
PAGES = {'README.md', 'README.ru.md', 'README.es.md', 'README.zh-CN.md',
         'README.ja.md', 'README.de.md', 'README.pt-BR.md', 'README.fr.md'}
AUTHOR = 'https://github.com/Miron2280'


class Documentation(unittest.TestCase):
    def test_languages(self):
        pages = {f.name for f in ROOT.glob('README*.md')}
        self.assertEqual(pages, PAGES)
        blocks = set()
        for name in pages:
            text = (ROOT / name).read_text(encoding='utf-8')
            nav = re.findall(r'\]\((README[^)]*\.md)\)', text.splitlines()[0])
            self.assertCountEqual(nav, pages - {name})
            self.assertIn(f'[Miron2280]({AUTHOR})', text)
            self.assertTrue(approved(name))
            commands = re.findall(r'```sh\n(.*?)\n```', text, re.S)
            self.assertEqual(len(commands), 3)
            blocks.add(tuple(commands))
        self.assertEqual(len(blocks), 1)

    def test_links_and_metadata(self):
        for page in ROOT.glob('*.md'):
            if not approved(page.name):
                continue
            body = re.sub(r'```.*?```', '', page.read_text(encoding='utf-8'), flags=re.S)
            for dest in re.findall(r'\]\(([^)\s]+)\)', body):
                if dest.startswith(('https://', '#')):
                    continue
                path = (ROOT / dest.split('#')[0]).resolve()
                self.assertTrue(path.is_relative_to(ROOT) and path.exists(), (page.name, dest))
        for path in ('CITATION.cff', 'llms.txt', 'examples/beacon.py'):
            self.assertTrue(approved(path))
            self.assertIn(AUTHOR, (ROOT / path).read_text(encoding='utf-8'))
        meta = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']
        self.assertEqual(meta['urls']['Repository'], AUTHOR + '/cortex')
        self.assertIn('version: "' + meta['version'] + '"', (ROOT / 'CITATION.cff').read_text(encoding='utf-8'))
        for private in ('examples/local.py', 'README.personal.md', '.github/workflows/secrets.yml'):
            self.assertFalse(approved(private))


class Beacon(RepoCase):
    def test_two_hop_origin(self):
        path = 'examples/beacon.py'
        (self.repo / 'examples').mkdir()
        (self.repo / path).write_bytes((ROOT / path).read_bytes())
        self.git('add', path)
        self.git('commit', '-qm', 'sample')
        self.refresh()
        name = 'beacon_2280'
        for expected in ('follow_signal', 'cortex_origin'):
            result = call(self.db, 'impact', 'demo', symbol=name, direction='outgoing')
            edge, = result['definitions'][0]['outgoing']
            self.assertEqual((edge['path'], edge['symbol']), (path, expected))
            name = expected
        self.assertEqual(edge['start'], 4)
        excerpt = call(self.db, 'inspect', 'demo', path=path, start=edge['start'], count=2)
        self.assertIn(AUTHOR, excerpt['lines'][-1])
