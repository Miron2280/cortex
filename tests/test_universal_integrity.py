"""Boundary cases shared by indexing, handoff, data controls and review."""

import tempfile
from pathlib import Path
from zipfile import ZipFile

from tests.test_local import RepoCase
from cortex.index.store import project
from cortex.navigator import call
from cortex.universal.cli import execute, ingest
from cortex.universal.model import Analysis, Fact
from cortex.universal.sources import scan


class Integrity(RepoCase):
    def op(self, op, **options):
        return call(self.db, 'workbench', 'demo', operation=op, params=options)

    def load(self, files):
        for path, data in files.items():
            target = self.repo / path
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(data if isinstance(data, bytes) else data.encode())
        self.git('add', '.')
        self.git('commit', '-qm', 'sample')
        self.sha = self.refresh()['sha']

    def pin(self, path, symbol, label='root'):
        return self.op(
            'pin_scope', task='task', label=label, path=path, symbol=symbol, expected_sha=self.sha
        )

    def test_yaml_secrets_never_reach_search_or_diffs(self):
        path = 'settings.yaml'
        self.load({path: 'db:\n  password: |-\n    DEMO_MARKER\n\n    ANOTHER_MARKER\n  public: safe\n'})
        for key in ('DEMO_MARKER', 'ANOTHER_MARKER'):
            self.assertNotIn(key, str(call(self.db, 'inspect', 'demo', path=path)))
            self.assertNotIn(key, str(self.op('review', path=path)))
            self.assertNotIn(key, str(self.op('facts', path=path)))
            self.assertFalse(call(self.db, 'search', 'demo', query=key)['code'])
        self.assertIn('public: safe', str(call(self.db, 'inspect', 'demo', path=path)))
        (self.repo / path).write_text('token: >+\n  MORE_MARKER\nplain: hello\n')
        self.assertNotIn('MORE_MARKER', str(self.op('review', path=path, mode='worktree')))
        self.assertNotIn('MORE_MARKER', str(call(self.db, 'inspect', 'demo', path=path, local=True)))

    def test_same_line_overload_cannot_be_pinned(self):
        self.load({'amb.ts': 'class A { run() {} } class B { run() {} }'})
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            self.pin('amb.ts', 'run')

    def test_package_alias_tracks_test(self):
        self.load(
            {
                'pkg/__init__.py': 'def price(): return 10',
                'test_price.py': 'from pkg import price\ndef test_price(): assert price()==10',
            }
        )
        self.assertIn('test_price.py', self.pin('pkg/__init__.py', 'price')['checks'])
        self.load({'test_price.py': 'from pkg import price\ndef test_price(): assert price()==11'})
        result = self.op('recheck', task='task', label='root')
        self.assertEqual(result['changes']['tests_changed'], ['test_price.py'])

    def test_python_import_cannot_resolve_to_ts(self):
        self.load(
            {
                'entry.py': 'from missing import price\ndef invoke(): return price()',
                'missing.py.ts': 'export function price() { return 1 }',
            }
        )
        self.assertIn('unresolved:', str(self.pin('entry.py', 'invoke')['gaps']))
        self.assertEqual(
            call(self.db, 'impact', 'demo', symbol='invoke')['definitions'][0]['outgoing'], []
        )
        self.assertEqual(
            call(self.db, 'impact', 'demo', symbol='price')['definitions'][0]['incoming'], []
        )

    def test_pack_aliases_and_worktree_review(self):
        self.load(
            {
                'a.qscript': 'SELECT * FROM orders',
                'b.river': 'routine Pick',
                'deploy.newyaml': 'openapi: 3.0.0\npaths:\n  /items:\n    get: {}\n',
                'api.newjson': '{"openapi":"3.0.0","paths":{"/items":{"get":{}}}}',
            }
        )
        for ext, options in [
            ('qscript', {'grammar': 'sql'}),
            ('river', {'defines': 'routine'}),
            ('newyaml', {'grammar': 'yaml'}),
            ('newjson', {'grammar': 'json'}),
        ]:
            execute(
                self.repo.parent,
                'demo',
                'add-pack',
                dict(expected_sha=self.sha, rules=dict(name=ext, extension=ext, **options)),
            )
        self.refresh()
        self.assertIn('table:orders', str(self.op('facts', path='a.qscript')))
        for path in ('deploy.newyaml', 'api.newjson'):
            self.assertIn('http:GET /items', str(self.op('facts', path=path)))
        (self.repo / 'b.river').write_text('routine Changed')
        self.assertIn('b.river', self.op('review', mode='worktree')['paths'])
        self.assertIn(
            'Changed', str(self.op('review', mode='worktree', path='b.river')['change']['diff'])
        )

    def test_large_unchanged_source_does_not_trigger_quality(self):
        self.load({'large.py': 'def large(): pass\n#' + 'x ' * 330000})
        self.load({'notes.md': '# title'})
        self.assertEqual(call(self.db, 'quality', 'demo')['changed'], 0)

    def test_review_decodes_both_sides(self):
        encodings = {'win.txt': 'cp1251', 'wide.txt': 'utf-16'}
        self.load({path: 'Да\n'.encode(enc) for path, enc in encodings.items()})
        self.load({path: 'Но\n'.encode(enc) for path, enc in encodings.items()})
        for path in encodings:
            with self.subTest(path=path):
                change = self.op('review', path=path)['change']
                self.assertFalse(change['eol_only'])
                self.assertIn('-Да', change['diff'])
                self.assertIn('+Но', change['diff'])

    def test_nested_zip_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / 'source'
            (folder / 'a').mkdir(parents=True)
            archive = folder.parent / 'project.zip'
            with ZipFile(archive, 'w') as stream:
                for name in ('z.py', 'a/x.py'):
                    (folder / name).write_bytes(b'pass\n')
                    stream.write(folder / name, name)
            self.assertEqual(scan(folder)['snapshot'], scan(archive)['snapshot'])

    def test_more_scopes_are_discoverable(self):
        self.load({'a.py': 'def first(): return 1', 'b.py': 'def rest(): pass'})
        self.pin('a.py', 'first')
        for i in range(4):
            self.pin('b.py', 'rest', str(i))
        self.load({'a.py': 'def first(): return 2'})
        context = call(self.db, 'context', 'demo', task='first', task_id='task')
        self.assertTrue(context['limited'])
        self.assertTrue(context['more_witnesses'])
        rest = self.op('scopes', task='task', offset=4)
        self.assertEqual(rest['witnesses'][0]['status'], 'RECHECK')
        self.assertEqual(rest['witnesses'][0]['label'], 'root')

    def test_provider_boundaries(self):
        self.load(
            {
                'query.chsql': 'SELECT * FROM prices',
                'view.clickhouse': 'SELECT * FROM prices',
                'catalog.graphqls': 'type Query { list: [String] }',
                'Dockerfile.dev': 'FROM alpine:3.18\n',
                'fetch.py': 'import requests\nrequests.get("https://example.org/items?x=demo")',
            }
        )
        for path in ['query.chsql', 'view.clickhouse', 'catalog.graphqls', 'Dockerfile.dev']:
            self.assertTrue(self.op('facts', path=path)['facts'], path)
        linked = str(self.op('facts', path='fetch.py')['facts'])
        self.assertIn('CALLS_HTTP', linked)
        self.assertNotIn('example.org', linked)
        self.assertNotIn('x=demo', linked)
        result = ingest(
            self.db,
            project(self.db, 'demo'),
            'lsp',
            {
                'fetch.py': Analysis(
                    'python',
                    3,
                    facts=[
                        Fact('@file', 'DEFINES', 'symbol:a'),
                        Fact('@file', 'DEFINES', 'secret:value'),
                    ],
                    issues=['partial'],
                )
            },
        )
        self.assertEqual((result['filtered'], result['issues'], result['imported']), (1, 1, 1))
