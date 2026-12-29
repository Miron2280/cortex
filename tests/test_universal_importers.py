"""Synthetic offline protocol fixtures. No project, network or installed server required."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from cortex.universal.importers import load
from cortex.universal.lsp import collect


def encoded(data):
    return json.dumps(data, ensure_ascii=False).encode()


def block(tag, payload):
    # Independent short length-delimited protobuf wire fixture (no reader schema).
    assert len(payload) < 128
    return bytes([tag * 8 + 2, len(payload)]) + payload


def attrs(**values):
    return [{'key': key, 'value': {'stringValue': value}} for key, value in values.items()]


def resource(service, *spans):
    return {'resource': {'attributes': attrs(**{'service.name': service})}, 'scopeSpans': [{'spans': spans}]}


def extent(line, col=0, stop=4):
    return {'start': {'line': line, 'character': col}, 'end': {'line': line, 'character': stop}}


class Semantic(unittest.TestCase):
    def test_scip_wire_and_protojson(self):
        raw = b'scip-x pkg example 1 io/parse().'
        symbol = raw.decode()
        occurrence = block(1, b'\x02\x01\x05') + block(2, raw) + b'\x18\x01' + block(7, b'\x01\x00\x05\x00')
        info = block(1, raw) + block(6, b'read')
        a = block(1, b'lib.py') + block(2, occurrence) + block(3, info) + block(4, b'Python')
        ref = block(8, b'\x08\x06\x10\x02\x18\x06') + block(2, raw) + b'\x18\x0a'
        b = block(1, b'app.ts') + block(2, ref) + block(4, b'TypeScript')
        binary = load('scip', block(1, b'') + block(2, b) + block(2, a))
        recorded = load('scip', encoded({'documents': [
            {'relative_path': 'lib.py', 'language': 'Python', 'text': 'not exported',
             'symbols': [{'symbol': symbol, 'displayName': 'read', 'documentation': ['not exported']}],
             'occurrences': [{'symbol': symbol, 'symbolRoles': 1, 'range': [2, 1, 5], 'enclosingRange': [1, 0, 5, 0]}]},
            {'relativePath': 'app.ts', 'language': 'TypeScript', 'occurrences': [
                {'symbol': symbol, 'symbol_roles': 10, 'range': [1, 0, 2],
                 'singleLineRange': {'line': 6, 'startCharacter': 2, 'endCharacter': 6}}]}]}))
        self.assertEqual(binary, recorded)
        self.assertEqual(binary['lib.py'].definitions, [('read', 2, 5)])
        definition, = binary['lib.py'].facts
        self.assertEqual((definition.relation, definition.line), ('DEFINES', 3))
        self.assertEqual({(f.relation, f.target, f.line, f.status) for f in binary['app.ts'].facts},
                         {(rel, definition.target, 7, 'VERIFIED') for rel in ['REFERENCES', 'IMPORTS', 'READS']})
        self.assertEqual(binary['app.ts'].language, 'typescript')
        self.assertFalse(binary['app.ts'].calls)
        self.assertNotIn('not exported', repr(recorded))

    def test_scip_local_disambiguation_relationships_and_ranges(self):
        doc = {'symbols': [{'symbol': 'local 0', 'displayName': 'value', 'enclosingSymbol': 'Container#',
                            'relationships': [{'symbol': 'Trait#', 'isImplementation': True}]}],
               'occurrences': [{'symbol': 'local 0', 'symbolRoles': 5, 'range': [0, 1, 2]},
                               {'symbol': 'func().', 'symbolRoles': 64, 'range': [3, 0, 4]},
                               {'symbol': 'bad', 'range': [1, 2]},
                               {'symbol': 'Trait#', 'multiLineRange': {'startLine': 2, 'endLine': 3}}]}
        parsed = load('scip', encoded({'documents': [dict(doc, relativePath=p) for p in ['a.rs', 'b.rs']],
                                      'externalSymbols': [{'symbol': 'Trait#', 'displayName': 'Reader'}]}))
        for item in parsed.values():
            self.assertEqual(item.definitions, [('value', 1, 1)])
            self.assertTrue(item.issues)
            by_relation = {f.relation: f for f in item.facts}
            self.assertEqual(by_relation['DECLARES'].status, 'DECLARED')
            self.assertEqual(by_relation['CONTAINS'].target, by_relation['WRITES'].target)
            self.assertEqual(by_relation['IMPLEMENTS'].target, by_relation['REFERENCES'].target)
            self.assertTrue(by_relation['IMPLEMENTS'].target.startswith('symbol:Reader@'))
        self.assertNotEqual(parsed['a.rs'].facts[0].target, parsed['b.rs'].facts[0].target)

    def test_lsp_hierarchy_relative_and_uri_references(self):
        doc = {'rootUri': 'file:///project', 'documents': [
            {'path': 'a.py', 'symbols': [{'name': 'Box', 'range': {'start': {'line': 0}, 'end': {'line': 5}},
                'children': [{'name': 'get()', 'range': extent(1), 'references': [
                    {'uri': 'file:///project/b%20b.py', 'range': extent(7)},
                    {'uri': 'file:///project-other/off.py', 'range': extent(3)},
                    {'uri': 'file:///project/%2e%2e/off.py', 'range': extent(3)},
                    {'path': 'b b.py', 'range': extent(7)}]}]}]},
            {'path': 'b b.py', 'symbols': [{'name': 'get', 'location': {'path': 'b b.py', 'range': extent(4)}}]}]}
        with patch.object(subprocess, 'Popen', side_effect=AssertionError), patch.object(Path, 'open', side_effect=AssertionError):
            result = load('lsp', encoded(doc))
        self.assertEqual(set(result), {'a.py', 'b b.py'})
        self.assertEqual(result['a.py'].definitions, [('Box', 1, 5), ('get', 2, 2)])
        self.assertTrue(result['a.py'].issues)
        ref, own = result['b b.py'].facts
        self.assertEqual((ref.relation, ref.line, ref.target), ('REFERENCES', 8, result['a.py'].facts[1].target))
        self.assertNotEqual(own.target, ref.target)

    def test_invalid_inputs_and_unsafe_paths(self):
        for path in ('/root.x', '../name', 'f/../name', 'C:/root', 'a\\b', 'NUL.py', 'x//y', '.git/config',
                     'file:///x.py', 'x.py:stream', '@events', 'a\x00b', 'x./a.py'):
            for kind, field in [('lsp', 'path'), ('scip', 'relativePath')]:
                with self.subTest(path=path, kind=kind), self.assertRaises(ValueError):
                    load(kind, encoded({'documents': [{field: path}]}))
        for fmt, data in [('scip', b'\x12\x7f'), ('lsp', b'{}'), ('otlp', b'{}'), ('other', b'a'),
                          ('openlineage', b'{"job":"not exported"}'), ('scip', b'{"documents":[{},{}]}')]:
            with self.subTest(fmt=fmt), self.assertRaises(ValueError) as error:
                load(fmt, data)
            self.assertNotIn('not exported', str(error.exception))

    def test_expansion_guards_and_wire_json_prefix_collision(self):
        with self.assertRaises(ValueError):
            load('scip', b'\x12\x00' * 600_001)
        with self.assertRaises(ValueError):
            load('otlp', b'[' + b'{},' * 600_001 + b'{}]')
        wire = block(1, block(3, b'x' * 121)) + block(2, block(1, b'lib.py'))
        self.assertTrue(wire.startswith(b'\n{'))
        self.assertIn('lib.py', load('scip', wire))


class Runtime(unittest.TestCase):
    def test_lineage_design_run_and_columns(self):
        source = {'name': 'raw.orders', 'namespace': 'postgresql://example.invalid'}
        target = {'name': 'public.orders', 'namespace': 'postgresql://example.invalid', 'facets': {
            'columnLineage': {'fields': {'id': {'inputFields': [dict(source, field='order_id')]}}}}}
        job = {'name': 'refresh', 'namespace': 'workflows', 'facets': {'sql': {'query': 'never exported'}}}
        spec = {'job': job, 'inputs': [source], 'outputs': [target]}
        raw = b'\n'.join(encoded(x) for x in [spec, dict(spec, eventType='FAIL'), dict(spec, eventType='COMPLETE')])
        item = load('openlineage', raw)['@events']
        self.assertEqual(item.level, 5)
        self.assertEqual([(f.status, f.line) for f in item.facts if f.relation == 'WRITES'],
                         [('DECLARED', 1), ('DECLARED', 2), ('OBSERVED', 3)])
        self.assertTrue(any(f.relation == 'READS' and f.source.startswith('job:refresh@') for f in item.facts))
        self.assertTrue(any(f.relation == 'DERIVED_FROM' and f.target.endswith('.order_id') for f in item.facts))
        self.assertTrue(any(f.target == 'table:public.orders' and f.status == 'INFERRED' for f in item.facts))
        self.assertNotIn('example.invalid', repr(item))
        self.assertNotIn('never exported', repr(item))

    def test_dataset_namespace_and_typed_bridges(self):
        events = [{'dataset': {'name': 'orders', 'namespace': ns}} for ns in ['kafka://a', 'kafka://b']]
        facts = load('openlineage', encoded(events))['@events'].facts
        self.assertEqual(len({f.source for f in facts if f.target == 'topic:orders'}), 2)

    def test_otlp_out_of_order_parents_and_structured_attributes(self):
        trace = 'a' * 32
        downstream = resource('inventory', {
            'traceId': trace.upper(), 'spanId': '2' * 16, 'parentSpanId': '1' * 16, 'name': 'not exported',
            'kind': 2, 'attributes': attrs(**{'http.route': '/orders/{id}', 'http.request.method': 'GET',
                                              'url.full': 'not exported', 'db.statement': 'not exported'})},
            {'attributes': attrs(**{'db.operation.name': 'SELECT', 'db.collection.name': 'public.orders'})},
            {'kind': 4, 'attributes': attrs(**{'messaging.destination.name': 'orders'})})
        upstream = resource('api', {'traceId': trace, 'spanId': '1' * 16, 'kind': 3})
        other = resource('other', {'traceId': 'b' * 32, 'spanId': '1' * 16})
        data = encoded({'resourceSpans': [downstream, other, upstream]})
        item = load('otlp', data)['@events']
        self.assertTrue(all(f.status == 'OBSERVED' and not f.detail for f in item.facts))
        facts = {(f.source, f.relation, f.target) for f in item.facts}
        self.assertIn(('service:api', 'CALLS', 'service:inventory'), facts)
        self.assertNotIn(('service:other', 'CALLS', 'service:inventory'), facts)
        self.assertIn(('service:inventory', 'EXPOSES', 'http:GET /orders/{id}'), facts)
        self.assertIn(('service:inventory', 'READS', 'table:public.orders'), facts)
        self.assertIn(('service:inventory', 'PUBLISHES', 'topic:orders'), facts)
        self.assertNotIn('not exported', repr(item))
        self.assertNotIn(trace, repr(item))

    def test_untrusted_routes_and_invalid_trace_are_not_links(self):
        span = {'traceId': 'invalid', 'spanId': '1' * 16, 'kind': 2,
                'attributes': attrs(**{'http.method': 'GET', 'http.route': '/a?query=ignored'})}
        item = load('otlp', encoded({'resourceSpans': [resource('a', span), resource('b', dict(
            span, spanId='2' * 16, parentSpanId='1' * 16))]}))['@events']
        self.assertEqual({f.relation for f in item.facts}, {'OBSERVES'})
        self.assertNotIn('ignored', repr(item))


# Our own minimal peer exercises real framing, interleaved requests and shutdown.
_PEER = r'''
import json, os, sys
from pathlib import Path
assert 'CORTEX_TEST_MARKER' not in os.environ
workspace = Path.cwd() / 'sources'
assert sorted(p.name for p in workspace.iterdir()) == ['lib.py', 'use.py']
assert sys.argv[1] == 'spaces & literal'
def recv():
    stream = sys.stdin.buffer
    n = int(stream.readline().split(b':')[1])
    assert stream.readline() == b'\r\n'
    return json.loads(stream.read(n))
def send(**obj):
    body = json.dumps(dict(jsonrpc='2.0', **obj), ensure_ascii=False).encode()
    sys.stdout.buffer.write(b'Content-Length: %d\r\n\r\n' % len(body) + body)
    sys.stdout.buffer.flush()
req = recv()
assert req['method'] == 'initialize'
assert req['params']['rootUri'] == workspace.as_uri()
send(id=999, method='workspace/configuration', params={'items': [{}]})
assert recv()['result'] == [None]
send(id=req['id'], result={'capabilities': {'referencesProvider': True}})
assert recv()['method'] == 'initialized'
for name in ['lib.py', 'use.py']:
    doc = recv()['params']['textDocument']
    assert doc['text'] == (workspace / name).read_text(encoding='utf-8')
    assert doc['languageId'] == 'python'
for name in ['lib.py', 'use.py']:
    req = recv()
    assert req['method'] == 'textDocument/documentSymbol'
    send(method='window/logMessage', params={'message': 'never exported'})
    symbol = {'name':'счёт', 'kind':12, 'range':{'start':{'line':0}, 'end':{'line':1,'character':8}},
              'selectionRange':{'start':{'line':0,'character':4}}}
    send(id=req['id'], result=[symbol] if name == 'lib.py' else [])
req = recv()
assert req['method'] == 'textDocument/references'
assert req['params']['position'] == {'line':0,'character':4}
assert not req['params']['context']['includeDeclaration']
send(id=req['id'], result=[{'uri':(workspace / 'use.py').as_uri(),'range':{'start':{'line':1}}}])
req = recv()
assert req['method'] == 'shutdown'
send(id=req['id'], result=None)
assert recv()['method'] == 'exit'
'''


class Stdio(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / 'lib.py').write_bytes('def счёт():\n    pass'.encode())
        (self.root / 'use.py').write_bytes('from lib import счёт\nсчёт()'.encode())
        (self.root / 'other.py').write_text('not selected')
        self.python = [sys.executable, '-I', '-B', '-c']

    def test_stdio_isolated_and_utf8(self):
        with patch.dict(os.environ, {'CORTEX_TEST_MARKER': '1'}):
            got = collect([*self.python, _PEER, 'spaces & literal'], self.root, ['lib.py', 'use.py'], timeout=8)
        self.assertEqual(got['lib.py'].definitions, [('счёт', 1, 2)])
        ref, = got['use.py'].facts
        self.assertEqual((ref.line, ref.target), (2, got['lib.py'].facts[0].target))
        self.assertNotIn('never exported', repr(got))

    def test_timeout_and_bad_framing(self):
        start = time.monotonic()
        with self.assertRaises(TimeoutError):
            collect([*self.python, 'import time; time.sleep(20)'], self.root, ['lib.py'], timeout=.4)
        self.assertLess(time.monotonic() - start, 8)
        code = r'import sys; sys.stdout.buffer.write(b"Content-Length: 9000000\r\n\r\n")'
        with self.assertRaises(ValueError):
            collect([*self.python, code], self.root, ['lib.py'], timeout=5)

    def test_timeout_reaps_workspace_workers(self):
        marker = self.root / 'started'
        worker = ('from pathlib import Path; import sys, time; '
                  'Path(sys.argv[1]).write_text(str(Path.cwd()), encoding="utf-8"); time.sleep(20)')
        server = ('import subprocess, sys, time; '
                  'subprocess.Popen([sys.executable, "-I", "-B", "-c", *sys.argv[1:]]); time.sleep(20)')
        with self.assertRaises(TimeoutError):
            collect([*self.python, server, worker, str(marker)], self.root, ['lib.py'], timeout=1.5)
        self.assertFalse(Path(marker.read_text(encoding='utf-8')).exists())

    def test_refuse_before_launch(self):
        with patch.object(subprocess, 'Popen', side_effect=AssertionError):
            for command, path in [(['python'], 'lib.py'), ([str(self.root / 'other.py')], 'lib.py'),
                                  (self.python, '../lib.py'), (self.python, 'a:stream'), (self.python, 'other.exe')]:
                with self.subTest(path=path), self.assertRaises(ValueError):
                    collect(command, self.root, [path])

    def test_reject_link(self):
        target = self.root / 'original'
        target.mkdir()
        (target / 'lib.py').write_bytes(b'')
        link = self.root / 'link'
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            link.symlink_to(target, target_is_directory=True)
        with self.assertRaises(ValueError), patch.object(subprocess, 'Popen', side_effect=AssertionError):
            collect(self.python, self.root, ['link/lib.py'])
