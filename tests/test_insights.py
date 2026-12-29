"""Проверки на временных Git-снимках, без рабочих проектов."""
import subprocess

from cortex.index.brief import render
from cortex.quality.efficiency import compare
from cortex.index.footprints import contracts
from cortex.navigator import call
from cortex.index.pyrefs import references
from cortex.index.store import index, project
from cortex.workflow.studies import link
from tests.test_local import RepoCase


class Insights(RepoCase):
    @property
    def p(self):
        return project(self.db, 'demo')

    def add(self, files, refresh=True):
        for path, body in files.items():
            target = self.repo / path
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_text(body, encoding='utf8')
        self.git('add', '.')
        self.git('commit', '-qm', 'test snapshot')
        if refresh:
            self.refresh()

    def refs(self, *args, **kwargs):
        return references(self.db, self.p, *args, **kwargs)

    def test_import_chain_and_shadowing(self):
        self.add({
            'pkg/impl.py': 'async def fetch(): pass\nraise RuntimeError("never")',
            'pkg/__init__.py': 'from .impl import fetch as load',
            'pkg/use.py': 'from . import load as run\ndef go(): return run()\n'
                          'def shadow(run): return run()\n'
                          'def local():\n    run = other\n    run()\n'
                          'def default(run=run): return run()\n'
                          '[run() for run in tasks]\n(lambda run: run())(other)',
            'main.py': 'import pkg.impl as service\nservice.fetch()\nimport pkg.impl\npkg.impl.fetch()',
            'other.py': 'def fetch(): pass\nfetch()\nobj.fetch()',
            'broken.py': 'def fetch(:\n', 'wild.py': 'from pkg import *\nload()'})
        out = self.refs('pkg/impl.py', 'fetch', 1)
        self.assertEqual(self.refs('pkg/use.py', 'run', 2), out)
        self.assertEqual(self.refs('pkg/__init__.py', 'fetch', 1), out)
        self.assertEqual({(r['path'], r['line'], r['owner']) for r in out['references'] if r['relation'] == 'call'},
                         {('pkg/use.py', 2, 'go'), ('main.py', 2, 'main'), ('main.py', 4, 'main')})
        self.assertEqual([r['line'] for r in out['references'] if r['path'] == 'pkg/use.py'], [1, 1, 2, 7])
        self.assertEqual(out['syntax_errors'], 1)
        self.assertEqual(out['reasons']['star_imports'], 1)
        self.assertNotIn('other.py', render(out))
        self.assertEqual(self.refs('pkg/use.py', 'run', 3, 12)['total'], 2)

    def test_methods_closures_and_global(self):
        self.add({'a.py': 'def work(): pass\n'
                          'class A:\n    def work(self): pass\n    def run(self): self.work(); work()\n'
                          'class B:\n    def work(self): pass\n    def run(self): self.work()\n'
                          'def outer():\n    def work(): pass\n'
                          '    def inner():\n        nonlocal work\n        work()\n'
                          '    def separate():\n        global work\n        work()\n'
                          'A.work(obj)\nobj.work()\nA().work()\nfactory().work()'})
        def calls(line):
            refs = self.refs('a.py', 'work', line)['references']
            return [r['line'] for r in refs if r['relation'] == 'call']
        self.assertEqual(calls(1), [4, 15])
        self.assertEqual(calls(3), [4, 16, 18])
        self.assertEqual(calls(6), [7])
        self.assertEqual(calls(9), [12])

    def test_namespace_reexports_rebinding_and_cycles(self):
        self.add({'a/__init__.py': 'from . import core',
                  'a/core.py': 'def run(): pass',
                  'use.py': 'from a import core as inner\ninner.run()\n'
                            'def shadow():\n    from a.core import run\n    run = other\n    run()\n'
                            'from unknown import run\nrun()\n'
                            'def f():\n    [(x := item) for item in rows]\n    return x',
                  'cycle.py': 'from loop import run\nrun()', 'loop.py': 'from cycle import run'})
        result = self.refs('a/core.py', 'run', 1)
        self.assertEqual([(r['path'], r['line']) for r in result['references']],
                         [('a/core.py', 1), ('use.py', 2)])
        self.assertTrue(result['reasons']['local_only_imports'])
        self.assertEqual(self.refs('use.py', 'x', 11)['total'], 2)
        with self.assertRaises(ValueError):
            self.refs('cycle.py', 'run', 2)

    def test_coordinates_limits_and_snapshot(self):
        self.add({'a.py': 'я = 1; x = 0\n' + 'x();' * 33 + '\n# x\npassword="x"'})
        (self.repo / 'a.py').write_text('pass')
        out = self.refs('a.py', 'x', 1, 8)
        self.assertEqual(len(out['references']), 30)
        rest = self.refs('a.py', 'x', 2, 1, offset=out['next_offset'])
        points = out['references'] + rest['references']
        self.assertEqual(len({(r['line'], r['column']) for r in points}), 34)
        self.assertEqual(len(points), rest['total'])
        self.assertIsNone(rest['next_offset'])
        self.assertTrue(out['reasons']['filtered_files'])
        for args in [('a.py', 'x', 2), ('a.py', 'x', 1, 9), ('a.py', 'x', 3), ('a.py', 'x', 4),
                     ('a.py', 'x', True), ('a.py', 'x', 1, 8, -1), ('secrets.py', 'x', 1),
                     ('a.py', 'скрыто', 4), ('../a.py', 'x', 1), ('README.md', 'x', 1)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.refs(*args)

    def test_filtered_sibling_does_not_hide_clean_definition(self):
        self.add({'limited.py':'def hidden():\n    password = 42\n\ndef identity(n):\n    return n\n',
                  'caller.py':'from limited import identity\nidentity(4)\n'})
        result=self.refs('limited.py','identity',4)
        self.assertIn('partial_python',result['reasons'])
        self.assertEqual(result['syntax_errors'],0)
        self.assertTrue(any(x['path']=='caller.py' and x['relation']=='call' for x in result['references']))
        with self.assertRaises(ValueError):
            self.refs('limited.py','hidden',1)

    def test_http_and_sql_peers(self):
        self.add({
            'api.py': 'router = APIRouter(prefix="/api")\n@router.post("/orders/{id}")\n'
                      'async def save(id):\n    conn.execute("UPDATE sales.orders SET id = ?", id)\n'
                      '    conn.execute(query)\n    return cache.get("/not-route")',
            'client.ts': '// fetch("/never")\nfetch(`/api/orders/${id}`, {method:"POST"})\n'
                         'axios.get("/api/orders/{id}")\nfetch(url)\nfetch("https://example.invalid/leak")',
            'read.sql': "-- UPDATE other.tab\nWITH tmp AS (SELECT 'FROM fake' FROM sales.orders)\n"
                        'SELECT * FROM tmp JOIN sales.items ON true; /* FROM other */',
            'ddl.sql': 'CREATE TABLE IF NOT EXISTS "sales"."orders" (id int);',
            'other.py': 'value = "SELECT * FROM fake"\nrequests.get("/health?foo=bar")',
            'README.md': 'SELECT * FROM ignored'})
        all_items = contracts(self.db, self.p)
        self.assertEqual(all_items['total'], 8)
        self.assertEqual(all_items['reasons']['dynamic_or_external_http'], 2)
        self.assertEqual(all_items['reasons']['dynamic_sql'], 1)
        self.assertEqual({r['table'] for r in all_items['items'] if r['kind'] == 'sql'},
                         {'sales.orders', 'sales.items'})
        for bad in ('fake', 'leak', 'foo=bar', 'ignored', 'not-route', 'never'):
            self.assertNotIn(bad, render(all_items))
        route, query = contracts(self.db, self.p, 'api.py')['items']
        self.assertEqual((route['method'], route['handler']), ('POST', 'save'))
        self.assertEqual(route['related'], [dict(path='client.ts', line=2, role='client')])
        self.assertEqual(query['role'], 'write')
        self.assertEqual((query['owner'], query['owner_line']), ('save', 3))
        self.assertEqual(self.refs('api.py', query['owner'], query['owner_line'])['total'], 1)
        self.assertEqual(query['related'], [dict(path='ddl.sql', line=1, role='ddl'),
                                            dict(path='read.sql', line=2, role='read')])

    def test_methods_dynamic_and_relative_only(self):
        self.add({'app.py': '@app.route("/x", methods=["DELETE", "POST"])\ndef remove(): pass\n'
                            'httpx.request("POST", "/x?trace=a")\nclient.get("//outside/x")',
                  'client.js': 'fetch("/x", {method:"DELETE"}); db.query(`SELECT * FROM s.${name}`);\n'
                               'fetch("/x", options); const fake = "fetch(\'/x\')";'})
        out = contracts(self.db, self.p)
        self.assertEqual(out['total'], 4)
        self.assertTrue(all(i['related_count'] == 1 for i in out['items']))
        self.assertEqual(out['reasons']['dynamic_or_external_http'], 2)
        self.assertEqual(out['reasons']['dynamic_sql'], 1)
        self.assertNotIn('trace', render(out))

    def test_explicit_links_only(self):
        self.add({'public.py': '@app.get("/items")\ndef items(): pass'})
        old = self.p
        self.add({'foreign.py': 'requests.get("/items")\nrequests.get("/hidden-foreign")\n'
                                 'from public import items\nitems()'}, refresh=False)
        other = index(self.db, 'other', self.repo, 'HEAD')
        self.assertEqual(self.refs('public.py', 'items', 2)['total'], 1)
        self.assertEqual(contracts(self.db, old)['links'], [])
        with self.db:
            link(self.db, old, 'public.py', 'other', 'foreign.py', 'http', old['sha'], other['sha'])
        out = contracts(self.db, old, 'public.py')
        self.assertFalse(out['links'][0]['recheck'])
        self.assertFalse(out['items'][0]['related'])
        self.assertNotIn('hidden-foreign', render(out))
        with self.assertRaises(ValueError):
            contracts(self.db, old, 'foreign.py')
        index(self.db, 'other', self.repo, old['sha'])
        self.assertTrue(contracts(self.db, old)['links'][0]['recheck'])
        self.assertTrue(contracts(self.db, project(self.db, 'other'))['links'][0]['recheck'])

    def test_contract_pages_and_checks(self):
        self.add({'a.sql': 'DELETE FROM tab;\n' * 13})
        first = contracts(self.db, self.p)
        last = contracts(self.db, self.p, offset=first['next_offset'])
        items = first['items'] + last['items']
        self.assertEqual([i['line'] for i in items], list(range(1, 14)))
        self.assertEqual(first['total'], len(items))
        self.assertIsNone(last['next_offset'])
        self.assertTrue(all(i['related_count'] == 12 and len(i['related']) == 3 for i in items))
        for args in [('../a.sql',), ('', -1), ('', False), ('secrets.py',)]:
            with self.assertRaises(ValueError):
                contracts(self.db, self.p, *args)

    def test_git_sizes_and_observed_reads_are_separate(self):
        self.add({'notes.md': 'текст 🚀\n' * 100 + 'password=hidden\n'})
        p = self.p
        self.add({'notes.md': 'short'}, refresh=False)
        raw = subprocess.check_output(['git', 'show', p['sha'] + ':notes.md'], cwd=self.repo)
        for task in ('A', 'B', 'A'):
            answer = call(self.db, 'inspect', 'demo', task_id=task, path='notes.md')
        before = self.db.total_changes
        result = compare(self.db, p, ['notes.md'], 'A')
        self.assertEqual(self.db.total_changes, before)
        totals = result['totals']
        self.assertEqual((totals['git_bytes'], totals['git_chars']), (len(raw), len(raw.decode())))
        self.assertEqual(totals['inspect_chars'], len(render(answer)))
        self.assertLess(totals['inspect_minus_git_chars'], 0)
        self.assertNotIn('hidden', render(result))
        self.assertEqual(result['observed']['calls'], 2)
        self.assertEqual(result['observed']['json_chars'], 2 * len(render(answer)))
        self.assertEqual(result['observed']['exact_repeats'][0]['repeats'], 1)
        short = compare(self.db, p, ['sample.py'])
        self.assertIsNone(short['observed'])
        self.assertGreater(short['totals']['inspect_minus_git_chars'], 0)
        self.assertIsNone(compare(self.db, p, ['sample.py'], 'unknown')['observed']['json_chars'])
        self.refresh()
        with self.assertRaises(ValueError):
            compare(self.db, p, ['notes.md'])

    def test_bad_paths_and_stale_oid(self):
        for paths in ['sample.py', [], ['../sample.py'], ['sample.py'] * 2, ['secrets.py'], [None]]:
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                compare(self.db, self.p, paths)
        with self.db:
            self.db.execute("UPDATE files SET oid=? WHERE project='demo' AND path='sample.py'", ('0' * 40,))
        with self.assertRaises(ValueError):
            compare(self.db, self.p, ['sample.py'])
