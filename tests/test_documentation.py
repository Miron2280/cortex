"""Check the public quick starts against real Git blobs and Cortex's local graph."""
from pathlib import Path
import re
import tomllib
import unittest

from cortex.navigator import call
from scripts.public_snapshot import approved
from tests.test_local import RepoCase

ROOT = Path(__file__).resolve().parents[1]
LOCALES = {'ru', 'es', 'ja', 'fr', 'pt-BR', 'de', 'zh-CN'}
PAGES = {ROOT / 'README.md'} | {ROOT / 'docs/i18n' / f'README.{code}.md' for code in LOCALES}
AUTHOR = 'https://github.com/Miron2280'


class Documentation(unittest.TestCase):
    def test_languages(self):
        import xml.etree.ElementTree as ET
        pages = {ROOT / 'README.md', *(ROOT / 'docs/i18n').glob('README*.md')}
        self.assertEqual(pages, PAGES)
        blocks = set()
        for page in pages:
            text = page.read_text(encoding='utf-8')
            nav = re.findall(r'href="([^"]+)"', text.splitlines()[0])
            self.assertCountEqual([(page.parent / v).resolve() for v in nav], pages - {page}, page)
            self.assertIn(f'[Miron2280]({AUTHOR})', text)
            self.assertTrue(approved(page.relative_to(ROOT).as_posix()))
            self.assertIn('```mermaid', text)
            self.assertEqual(text.count('<details>'), text.count('</details>'))
            buttons = re.findall(r'<a href="([^"]+)"><img height="40" alt="([^"]+)" src="([^"]+)"', text)
            self.assertEqual(len(buttons), 3, page)
            self.assertEqual([x[0] for x in buttons[:2]], ['#quick-start', '#mcp'])
            self.assertTrue(buttons[2][0].endswith('architecture.md'))
            for _, alt, icon in buttons:
                tree = ET.parse(page.parent / icon)
                self.assertEqual(tree.getroot().get('aria-label'), alt)
                self.assertFalse(any(n.tag.endswith('script') for n in tree.iter()))
            commands = re.findall(r'```sh\n(.*?)\n```', text, re.S)
            self.assertEqual(len(commands), 3)
            blocks.add(tuple(commands))
        self.assertEqual(len(blocks), 1)

    def test_links_and_metadata(self):
        pages = [*ROOT.glob('*.md'), *(ROOT / 'docs').rglob('*.md'),
                 *(ROOT / '.github').glob('*.md'), ROOT / 'cortex/README.md']
        for page in pages:
            if not approved(page.relative_to(ROOT).as_posix()):
                continue
            body = re.sub(r'```.*?```', '', page.read_text(encoding='utf-8'), flags=re.S)
            links = re.findall(r'\]\(([^)\s]+)\)', body) + re.findall(r'(?:href|src)="([^"]+)"', body)
            for dest in links:
                if dest.startswith('https://'):
                    continue
                url, _, anchor = dest.partition('#')
                path = (page.parent / url).resolve() if url else page
                self.assertTrue(path.is_relative_to(ROOT) and path.exists(), (page, dest))
                if path.is_file():
                    self.assertTrue(approved(path.relative_to(ROOT).as_posix()), (page, path))
                if anchor and path.suffix == '.md':
                    content = path.read_text(encoding='utf-8')
                    names = re.findall(r'<a name="([^"]+)"', content)
                    names.extend(t.lower().replace(' ', '-') for t in re.findall(r'^#+ (.+)$', content, re.M))
                    self.assertIn(anchor, names, (page, dest))
        for path in ('docs/business.md','cortex/business/catalog.py','cortex/business/guard.py'):
            self.assertTrue(approved(path) and (ROOT/path).is_file())
        for path in ('CITATION.cff', 'llms.txt', 'examples/beacon.py'):
            self.assertTrue(approved(path))
            self.assertIn(AUTHOR, (ROOT / path).read_text(encoding='utf-8'))
        meta = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']
        self.assertEqual(meta['urls']['Repository'], AUTHOR + '/cortex')
        self.assertIn('version: "' + meta['version'] + '"', (ROOT / 'CITATION.cff').read_text(encoding='utf-8'))
        for dest in [meta['urls']['Documentation'], *re.findall(r'\]\((https://raw[^)]+)\)',
                (ROOT / 'llms.txt').read_text(encoding='utf-8'))]:
            self.assertTrue((ROOT / dest.split('/main/', 1)[1]).is_file(), dest)
        for private in ('examples/local.py', 'README.personal.md', '.github/workflows/secrets.yml',
                        'docs/assets/ru/private.svg', 'docs/i18n/README.local.md', 'docs/ru/private.md'):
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
