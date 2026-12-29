"""Public fixtures: the same index, syntax, evidence and fallback contract on both CI systems."""

import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from cortex.agents.continuity import configure
from cortex.index.store import project, index
from cortex.navigator import call
from cortex.universal.cli import execute, distill, ingest, watch
from cortex.universal.registry import validate_pack
from cortex.universal.sources import scan
from scripts.smoke_tasks import fixture
from tests.test_local import RepoCase

SAMPLES = {
    'go': 'package main\nfunc Start() { End() }\nfunc End() {}',
    'cs': 'class Flow { void Start(){End();} void End(){} }',
    'rs': 'fn Start(){ End(); } fn End() {}',
    'java': 'class Flow { void Start(){End();} void End(){} }',
    'lua': 'function Start() End() end\nfunction End() end',
    'c': 'void Start(){End();} void End(){}',
    'cpp': 'void Start(){End();} void End(){}',
    'js': 'function Start(){ End() } function End(){}',
    'rb': 'def Start; End(); end\ndef End; end',
    'py': 'def Start(): End()\ndef End(): pass',
    'ts': 'function Start(){ End() } function End(){}',
    'php': '<?php function Start(){End();} function End(){}',
}
PACK = {'name': 'River', 'extension': 'river', 'defines': 'routine', 'calls': 'run'}


class Universal(RepoCase):
    def op(self, op, **params):
        return call(self.db, 'workbench', 'demo', operation=op, params=params)

    def commit(self):
        self.git('add', '.')
        self.git('commit', '-qm', 'fixtures')
        return self.refresh()['sha']

    def test_matrix(self):
        for ext, code in SAMPLES.items():
            (self.repo / ('flow.' + ext)).write_text(code + '\n', encoding='utf8')
        self.commit()
        for ext in SAMPLES:
            with self.subTest(ext=ext):
                path = 'flow.' + ext
                coverage = self.op('depth', path=path)['file']
                self.assertGreaterEqual(coverage['level'], 2, coverage)
                result = call(self.db, 'impact', 'demo', symbol='Start', path=path)
                self.assertEqual(
                    [(i['path'], i['symbol']) for i in result['definitions'][0]['outgoing']],
                    [(path, 'End')],
                )
                self.assertIn('DEFINES', {e['rel'] for e in self.op('facts', path=path)['facts']})
        self.assertEqual(self.refresh()['reindexed'], 0)
        (self.repo / 'other.go').write_text('package main\nfunc End(){}\n')
        self.commit()
        item = call(self.db, 'impact', 'demo', symbol='Start', path='flow.go')['definitions'][0]
        self.assertFalse(item['outgoing'])
        self.assertEqual(item['gaps'][0]['status'], 'AMBIGUOUS')

    def test_source_pack_and_import_guards(self):
        (self.repo / 'flow.river').write_text('routine Start\nrun Finish\nroutine Finish\n')
        sha = self.commit()
        opts = dict(expected_sha=sha, rules=PACK)
        execute(self.repo.parent, 'demo', 'add-pack', opts)
        with self.assertRaises(ValueError):
            execute(self.repo.parent, 'demo', 'add-pack', opts)
        self.assertEqual(self.refresh()['reindexed'], 1)
        self.assertEqual(self.op('depth', path='flow.river')['file']['language'], 'River')
        p = project(self.db, 'demo')
        payload = json.dumps(
            [
                dict(
                    path='flow.river',
                    source='symbol:Start',
                    relation='READS',
                    target='table:items',
                    line=1,
                )
            ]
        ).encode()
        self.assertEqual(ingest(self.db, p, 'hypotheses', payload)['imported'], 1)
        self.assertFalse(self.op('facts', node='table:items', status='VERIFIED')['facts'])
        self.assertEqual(self.op('facts', node='table:items')['facts'][0]['status'], 'HYPOTHESIS')
        with self.assertRaises(ValueError):
            ingest(self.db, p, 'hypotheses', payload.replace(b'flow.river', b'../.env'))
        with self.assertRaises(ValueError):
            execute(
                self.repo.parent,
                'demo',
                'collect-lsp',
                dict(expected_sha=sha, paths=['flow.river'], trusted_command=['not-trusted']),
            )
        (self.repo / 'extra.txt').write_text('ok')
        self.commit()
        self.assertFalse(self.op('facts', node='table:items')['facts'])
        self.assertEqual(self.op('depth')['imports'][0]['stale'], 1)

    def test_encoding_large_file_and_shared_contract(self):
        (self.repo / 'big.txt').write_bytes(('x\n' * 305000 + 'маршрут').encode('utf-16'))
        (self.repo / 'a.txt').write_bytes('стоимость'.encode('cp1251'))
        (self.repo / 'a.sql').write_text('SELECT amount FROM orders;')
        (self.repo / 'data.txt').write_bytes(b'a\0hidden')
        (self.repo / 'auth.json').write_text('{"token":"private"}')
        self.commit()
        index(self.db, 'peer', self.repo, 'HEAD')
        self.assertEqual(self.op('depth', path='big.txt')['file']['encoding'], 'utf-16')
        self.assertEqual(self.op('depth', path='a.txt')['file']['encoding'], 'cp1251?')
        self.assertEqual(self.op('depth', path='data.txt')['file']['encoding'], 'binary')
        with self.assertRaises(ValueError):
            self.op('depth', path='auth.json')
        self.assertTrue(call(self.db, 'search', 'demo', query='стоимость')['code'])
        bridge = self.op('bridge', node='table:orders', other='peer')
        self.assertEqual(bridge['status'], 'INFERRED', bridge)
        self.assertEqual(self.op('bridge', node='table:absent', other='peer')['status'], 'UNRESOLVED')
        with self.assertRaises(ValueError):
            self.op('bridge', node='symbol:sample', other='peer')

    def test_domain_and_semantic_evidence_in_snapshot(self):
        (self.repo / 'Module.bsl').write_text(
            'Процедура Обновить()\n    Набор = РегистрыСведений.Цены.СоздатьНаборЗаписей();\n'
            '    Набор.Записать();\nКонецПроцедуры\n',
            encoding='utf8',
        )
        (self.repo / 'events.yml').write_text('openapi: 3.0.0\npaths:\n  /orders:\n    get: {}\n')
        self.commit()
        p = project(self.db, 'demo')
        self.assertIn('WRITES', {r['rel'] for r in self.op('facts', node='register:Цены')['facts']})
        self.assertEqual(self.op('depth', path='Module.bsl')['file']['level'], 4)
        self.assertTrue(self.op('facts', node='http:GET /orders')['facts'])
        event = dict(
            job=dict(name='load', namespace='test'),
            eventType='COMPLETE',
            inputs=[dict(name='orders', namespace='postgresql://example.invalid')],
        )
        ingest(self.db, p, 'openlineage', json.dumps(event).encode())
        self.assertIn(
            'READS', {r['rel'] for r in self.op('facts', path='@events', status='OBSERVED')['facts']}
        )
        doc = dict(
            relativePath='sample.py',
            language='Python',
            occurrences=[dict(symbol='local 0', symbolRoles=1, range=[0, 4, 10])],
        )
        ingest(self.db, p, 'scip', json.dumps(dict(documents=[doc])).encode())
        self.assertTrue(self.op('facts', path='sample.py', status='VERIFIED')['facts'])
        with self.assertRaises(ValueError):
            ingest(self.db, p, 'scip', b'not valid')
        self.assertTrue(self.op('facts', path='sample.py', status='VERIFIED')['facts'])

    def test_freshness_and_redaction_in_configuration(self):
        from cortex.quality.change_review import patch_rows

        before = b'-----BEGIN EXAMPLE-----\nold-sensitive\n-----END EXAMPLE-----\n'
        after = before.replace(b'old-sensitive', b'new-sensitive')
        rows = patch_rows(before, after)
        self.assertNotIn('sensitive', str(rows))
        self.assertIn('+[скрыто]', rows)
        self.assertIn('-[скрыто]', rows)

    def test_watch_requires_explicit_follow(self):
        with self.assertRaises(ValueError):
            watch(self.db, 'demo', 2, 1)
        sha = self.refresh()['sha']
        configure(self.db, 'demo', 'enable', sha)
        (self.repo / 'new.rs').write_text('fn added(){}')
        self.git('add', '.')
        self.git('commit', '-qm', 'new')
        self.assertNotEqual(watch(self.db, 'demo', 2, 1)['sha'], sha)
        self.assertTrue(call(self.db, 'impact', 'demo', symbol='added')['definitions'])


class Offline(unittest.TestCase):
    def test_archive_folder_and_literal_rules(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / 'src'
            src.mkdir()
            (src / 'demo.river').write_text('routine Go\nrun End\nroutine End')
            (src / 'data.unknown').write_text('example')
            (src / '.env').write_text('hidden')
            dest = src.parent / 'source.zip'
            with ZipFile(dest, 'w') as archive:
                for path in src.iterdir():
                    archive.write(path, path.name)
            result = scan(src, PACK, unknown=True, symbol='Go')
            self.assertEqual(result['impact']['definitions'][0]['outgoing'][0]['symbol'], 'End')
            self.assertEqual(result['snapshot'], scan(dest, PACK, unknown=True)['snapshot'])
            self.assertEqual(sum(row['files'] for row in result['languages']), 2)
            with ZipFile(dest, 'w') as archive:
                archive.writestr('../outside', 'no')
            with self.assertRaises(ValueError):
                scan(dest)
            for bad in [
                dict(PACK, extension='py'),
                dict(PACK, command='exec'),
                dict(PACK, defines='(.*)'),
                dict(PACK, grammar='none'),
            ]:
                with self.assertRaises(ValueError):
                    validate_pack(bad)

    def test_distill(self):
        result = distill(b'noise\n' * 100 + b'password=hidden\nERROR bad value\n', 400)
        self.assertTrue(result['text'].startswith('102: ERROR'))
        self.assertNotIn('hidden', result['text'])
        self.assertEqual(result['redacted'], 1)
        self.assertLess(result['output_bytes'], result['input_bytes'])

    def test_compact_readonly_mcp(self):
        async def scenario(folder):
            opts = StdioServerParameters(
                command=sys.executable,
                args=[
                    str(Path(__file__).resolve().parents[1] / 'dev.py'),
                    '--data',
                    folder,
                    'serve',
                    '--compact',
                ],
            )
            async with stdio_client(opts) as (r, w), ClientSession(r, w) as c:
                handshake = await c.initialize()
                self.assertNotIn('task_update', str(handshake.instructions))
                self.assertIn('scopes', str(handshake.instructions))
                self.assertEqual(
                    {t.name for t in (await c.list_tools()).tools},
                    {'impact', 'inspect_file', 'context', 'workbench'},
                )
                for op, deny in [('depth', False), ('pin_scope', True), ('start', True)]:
                    out = await c.call_tool('workbench', dict(operation=op, params={}, project='sample'))
                    self.assertEqual(getattr(out, 'isError'), deny, op)

        with tempfile.TemporaryDirectory() as folder:
            fixture(folder)
            asyncio.run(scenario(folder))
