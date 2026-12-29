"""Synthetic, offline domain fixtures; no repository fixtures or network services."""
import json
from textwrap import dedent
import unittest
from unittest.mock import patch

from cortex.universal.domain import analyze


class Domain(unittest.TestCase):
    def result(self, path, text):
        result = analyze(path, text)
        if result is None:
            self.fail(f'No analysis: {path}')
        return result

    def facts(self, path, text):
        text = dedent(text).lstrip('\n')
        result = self.result(path, text)
        self.assertEqual([], result.issues)
        self.assertEqual((4, [], []), (result.level, result.definitions, result.calls))
        rows = {}
        for f in result.facts:
            self.assertTrue(f.analyzer)
            self.assertIn(f.status, {'DECLARED', 'INFERRED'})
            self.assertTrue(1 <= f.line <= text.count('\n') + 1)
            key = (f.source, f.relation, f.target, f.line)
            self.assertNotIn(key, rows)
            rows[key] = f
        self.assertNotIn('private_value', repr(result))
        self.assertNotIn('private_value', repr(rows))
        return rows

    def test_prefilter(self):
        with patch('cortex.universal.domain._tree', side_effect=AssertionError):
            self.assertIsNone(analyze('readme.md', 'SELECT * FROM fake;'))
            self.assertIsNone(analyze('main.py', 'print(42)'))
            self.assertIsNone(analyze('client.ts', 'const value = 42;'))
        self.assertIsNone(analyze('foo.sql', '-- SELECT * FROM ignored;'))

    def test_statement_lineage_scope_and_lines(self):
        rows = self.facts('report.sql', '''
            -- SELECT * FROM ignored;
            CREATE VIEW app.daily AS
            WITH active AS (SELECT * FROM app.users)
            SELECT * FROM active JOIN app.active ON TRUE;
            INSERT INTO app.archive(id)
            SELECT id FROM app.source;
            SELECT * FROM app.unrelated;
        ''')
        self.assertEqual({
            ('@file', 'DEFINES', 'view:app.daily', 2),
            ('view:app.daily', 'READS', 'table:app.users', 3),
            ('view:app.daily', 'READS', 'table:app.active', 4),
            ('@file', 'WRITES', 'table:app.archive', 5),
            ('@file', 'READS', 'table:app.source', 6),
            ('table:app.archive', 'DERIVED_FROM', 'table:app.source', 6),
            ('@file', 'READS', 'table:app.unrelated', 7),
        }, set(rows))
        self.assertEqual('DECLARED', rows['@file', 'DEFINES', 'view:app.daily', 2].status)

    def test_local_view_identity_and_clickhouse_mutation(self):
        rows = self.facts('read.ch.sql', '''
            CREATE VIEW recent AS SELECT * FROM db.events;
            INSERT INTO db.copy SELECT * FROM recent;
            ALTER TABLE db.copy UPDATE amount=0 WHERE id=2;
            DROP VIEW recent;
            SELECT * FROM recent;
        ''')
        self.assertIn(('table:db.copy', 'DERIVED_FROM', 'view:recent', 2), rows)
        self.assertIn(('@file', 'WRITES', 'table:db.copy', 3), rows)
        self.assertIn(('@file', 'READS', 'table:recent', 5), rows)

    def test_ctes_do_not_hide_outer_relations(self):
        rows = self.facts('q.sql', '''
            SELECT * FROM (WITH x AS (SELECT * FROM nested) SELECT * FROM x) s JOIN x ON TRUE;
            WITH RECURSIVE seq AS (SELECT * FROM initial UNION ALL SELECT * FROM seq) SELECT * FROM seq;
            SELECT * FROM numbers(10);
            SELECT * FROM t JOIN t AS t2 ON TRUE;
        ''')
        self.assertEqual({'table:nested', 'table:x', 'table:initial', 'table:t'}, {key[2] for key in rows})

    def test_writes_are_not_reads(self):
        rows = self.facts('commands.sql', '''
            CREATE TABLE report AS SELECT * FROM sales;
            UPDATE users SET active=1 FROM accepted;
            DELETE FROM old_log USING expired;
            TRUNCATE TABLE staging;
            MERGE INTO dest USING src ON src.id=dest.id WHEN MATCHED THEN UPDATE SET score=1;
            DROP VIEW IF EXISTS obsolete;
        ''')
        self.assertIn(('table:report', 'READS', 'table:sales', 1), rows)
        self.assertIn(('@file', 'DROPS', 'view:obsolete', 6), rows)
        self.assertEqual({'table:users', 'table:old_log', 'table:staging', 'table:dest'},
                         {t for s, r, t, n in rows if r == 'WRITES'})
        self.assertEqual({'table:sales', 'table:accepted', 'table:expired', 'table:src'},
                         {t for s, r, t, n in rows if r == 'READS'})

    def test_clickhouse_materialized_view(self):
        rows = self.facts('analytics.ch.sql', '''
            CREATE TABLE agg.sink (id UInt32) ENGINE = MergeTree ORDER BY id;
            CREATE MATERIALIZED VIEW agg.mv TO agg.sink AS
            SELECT id FROM `raw`.`events` FINAL PREWHERE id > 0;
        ''')
        self.assertIn(('@file', 'DEFINES', 'table:agg.sink', 1), rows)
        self.assertIn(('view:agg.mv', 'WRITES', 'table:agg.sink', 2), rows)
        self.assertIn(('view:agg.mv', 'READS', 'table:raw.events', 3), rows)
        self.assertTrue(all(f.analyzer == 'sqlglot:clickhouse' for f in rows.values()))
        self.assertNotIn('table:agg.sink', {t for s, r, t, n in rows if r == 'READS'})

    def test_embedded_is_static_and_not_execution_evidence(self):
        rows = self.facts('store.py', '''
            def load(cursor, table):
                """cursor.execute('SELECT * FROM doc_example')"""
                # cursor.execute('DROP TABLE users')
                print('SELECT * FROM log_example')
                cursor.execute(f'SELECT * FROM {table}')
                cursor.execute('SELECT * FROM ' + table)
                cursor.execute("""
                    INSERT INTO target
                    SELECT * FROM source WHERE id = %s
                """, (1,))
                sql = 'SELECT * FROM constants'
        ''')
        self.assertEqual({'table:target', 'table:source', 'table:constants'}, {k[2] for k in rows})
        self.assertIn(('symbol:load', 'WRITES', 'table:target', 8), rows)
        self.assertIn(('symbol:load', 'READS', 'table:source', 9), rows)
        self.assertTrue(all(f.status == 'INFERRED' and f.detail == 'embedded' for f in rows.values()))

    def test_embedded_polyglot(self):
        for path, code in {
            'store.py': 'session.execute(text("SELECT * FROM events WHERE id=:key"))',
            'client.ts': 'const load = () => db.query(`SELECT * FROM events`);',
            'client.js': 'const value = sql`SELECT * FROM events`;',
            'store.go': 'package main\nfunc load(){ db.QueryContext(ctx,`SELECT * FROM events`) }',
            'Store.java': 'class Store { void load(){ stmt.executeQuery("SELECT * FROM events"); } }',
            'Store.cs': 'class Store { void Load(){ db.Query(@"SELECT * FROM events"); } }',
            'store.rb': 'db.execute("SELECT * FROM events")',
            'store.php': '<?php $db->query("SELECT * FROM events");',
            'store.rs': 'fn load(){ sqlx::query("SELECT * FROM events"); }',
        }.items():
            with self.subTest(path=path):
                self.assertEqual(['table:events'], [k[2] for k in self.facts(path, code)])
        self.assertIsNone(analyze('x.ts', '// sql`SELECT * FROM sample`\ndb.query(`SELECT * FROM ${name}`);'))

    def test_dbt_no_template_execution(self):
        rows = self.facts('models/sales.sql', '''
            -- {{ ref('not_a_relation') }}
            {{ config(materialized='table') }}
            SELECT * FROM {{ ref('customers') }} a
            JOIN {{ source('raw', 'orders') }} b ON a.id=b.user_id
            WHERE b.note = '{{ ref("not_a_relation") }}'
        ''')
        self.assertIn(('dbt_model:sales', 'READS', 'dbt_model:customers', 3), rows)
        self.assertIn(('dbt_model:sales', 'READS', 'dbt_source:raw.orders', 4), rows)
        self.assertNotIn('not_a_relation', repr(rows))
        self.assertNotIn('__dbt_ref', repr(rows))
        rows = self.facts('models/schema.yml', '''
            version: 2
            models: [{name: sales}]
            sources:
              - name: raw
                tables: [{name: orders}]
        ''')
        self.assertIn(('@file', 'DECLARES', 'dbt_source:raw.orders', 5), rows)
        self.assertTrue(self.result('models/bad.sql', 'SELECT * FROM {{ ref(dynamic) }}').issues)

    def test_python_routes_client_and_config(self):
        rows = self.facts('routes.py', '''
            @app.route('/sales', methods=['POST', 'GET'])
            def sales():
                requests.post('https://example.org/items?key=private_value#secret')
                os.environ.get('API_KEY', 'private_value')
                return settings.get('db.host')
        ''')
        self.assertEqual({
            ('symbol:sales', 'EXPOSES', 'http:POST /sales', 1),
            ('symbol:sales', 'EXPOSES', 'http:GET /sales', 1),
            ('symbol:sales', 'CALLS_HTTP', 'http:POST https://example.org/items', 3),
            ('symbol:sales', 'READS', 'env:API_KEY', 4),
            ('symbol:sales', 'READS', 'config:db.host', 5),
        }, set(rows))
        self.assertIsNone(analyze('app.py', 'cache.get("/x")\napp.get("/x")\n# requests.get("/x")'))

    def test_js_no_dynamic_methods_or_credentials(self):
        rows = self.facts('api.ts', '''
            router.get('/sales', handler);
            fetch('/sales', {method: 'POST'});
            fetch('/unknown', {method: dynamic});
            fetch('/unknown', {method: 'GET', ...options});
            fetch(`/dynamic/${id}`);
            axios.get('/items?key=private_value');
            const token = process.env.KEY;
            const name = import.meta.env.NAME;
        ''')
        self.assertEqual({'http:GET /sales', 'http:POST /sales', 'http:GET /items', 'env:KEY', 'env:NAME'},
                         {k[2] for k in rows})
        credentials = 'https://' + 'user:private_value' + '@example.org/a'
        self.assertIsNone(analyze('api.js', f'fetch("{credentials}");'))

    def test_openapi_json_and_yaml(self):
        obj = {'openapi': '3.1.0', 'paths': {'/sales/{id}': {'get': {
            'responses': {'200': {'schema': {'$ref': '#/components/schemas/Sale'}}}},
            'parameters': []}}, 'components': {'schemas': {'Sale': {'type': 'object'}}}}
        rows = self.facts('schema.json', json.dumps(obj, indent=2))
        self.assertIn(('@file', 'EXPOSES', 'http:GET /sales/{id}', 5), rows)
        self.assertIn(('http:GET /sales/{id}', 'REFERENCES', 'schema:Sale', 9), rows)
        rows = self.facts('spec.yml', '''
            swagger: '2.0'
            paths:
              /items:
                post: {}
            definitions:
              Item: { type: object }
        ''')
        self.assertEqual({'http:POST /items', 'schema:Item'}, {k[2] for k in rows})

    def test_kubernetes_list_and_multiple_documents(self):
        rows = self.facts('workload.yaml', '''
            apiVersion: apps/v1
            kind: Deployment
            metadata: {name: api, namespace: demo}
            spec:
              template:
                spec:
                  containers:
                    - image: demo/api:1
                      envFrom:
                        - configMapRef: {name: cfg}
                      env:
                        - name: KEY
                          valueFrom: {secretKeyRef: {name: creds, key: password}}
            ---
            apiVersion: v1
            kind: Secret
            metadata: {name: creds, namespace: demo}
            data: {password: private_value}
        ''')
        self.assertIn(('k8s:Deployment/demo/api', 'REFERENCES', 'k8s:Secret/demo/creds', 13), rows)
        self.assertIn(('k8s:Deployment/demo/api', 'USES', 'image:demo/api:1', 8), rows)
        self.assertIn(('k8s:Deployment/demo/api', 'REFERENCES', 'k8s:ConfigMap/demo/cfg', 10), rows)
        self.assertIn(('@file', 'DEFINES', 'k8s:Secret/demo/creds', 17), rows)
        self.assertNotIn('password', repr(rows))
        service = {'kind': 'Service', 'metadata': {'name': 'demo'}, 'spec': {'ports': [{'port': 80}]}}
        rows = self.facts('list.json', json.dumps({'apiVersion': 'v1', 'kind': 'List', 'items': [service]}))
        self.assertIn(('k8s:Service/demo', 'EXPOSES', 'port:80', 1), rows)

    def test_actions_scoped_names_and_no_run_execution(self):
        rows = self.facts('.github/workflows/test.yml', '''
            on: push
            jobs:
              build:
                steps:
                  - uses: actions/checkout@v4
              test:
                needs: [build]
                env:
                  ACCESS: ${{ secrets.TEST_KEY }}
                steps:
                  - run: echo private_value
        ''')
        self.assertIn(('job:test.yml/test', 'DEPENDS_ON', 'job:test.yml/build', 7), rows)
        self.assertIn(('job:test.yml/build', 'USES', 'action:actions/checkout@v4', 5), rows)
        self.assertIn(('job:test.yml/test', 'READS', 'secrets:TEST_KEY', 9), rows)

    def test_docker_and_compose(self):
        rows = self.facts('Dockerfile.dev', '''
            FROM python:3.12 AS build
            ARG TAG=private_value
            FROM build
            ENV API_KEY=private_value
            EXPOSE 8080/tcp
            RUN echo private_value
        ''')
        self.assertEqual({'image:python:3.12', 'build_arg:TAG', 'env:API_KEY', 'port:8080/tcp'},
                         {k[2] for k in rows})
        rows = self.facts('compose.yml', '''
            services:
              web:
                image: demo/api:1
                environment: {NAME: "${USER_NAME:-private_value}"}
                depends_on: [cache]
              cache: {image: redis:7}
        ''')
        self.assertIn(('service:web', 'DEPENDS_ON', 'service:cache', 5), rows)
        self.assertIn(('service:web', 'READS', 'env:USER_NAME', 4), rows)

    def test_terraform(self):
        rows = self.facts('main.tf', '''
            variable "size" { default = "private_value" }
            resource "demo_vm" "web" {
              size = var.size
              image = data.demo_image.current.id
              zone = "${module.network.zone}"
              depends_on = [demo_vpc.main]
              note = "demo_vm.false.id"
            }
        ''')
        self.assertIn(('terraform:demo_vm.web', 'REFERENCES', 'terraform:var.size', 3), rows)
        self.assertIn(('terraform:demo_vm.web', 'REFERENCES', 'terraform:data.demo_image.current', 4), rows)
        self.assertIn(('terraform:demo_vm.web', 'REFERENCES', 'terraform:module.network', 5), rows)
        self.assertIn(('terraform:demo_vm.web', 'DEPENDS_ON', 'terraform:demo_vpc.main', 6), rows)
        self.assertNotIn('demo_vm.false', repr(rows))

    def test_graphql_schema_not_query(self):
        rows = self.facts('schema.graphql', '''
            type Query {
              users(id: ID!): [User!]!
            }
            type User { id: ID! }
            extend type User { email: String }
        ''')
        self.assertIn(('graphql:Query.users', 'RETURNS', 'graphql:User', 2), rows)
        self.assertIn(('@file', 'EXTENDS', 'graphql:User', 5), rows)
        self.assertIsNone(analyze('op.gql', 'query Demo { users { id } }'))

    def test_airflow_tasks_and_dependencies(self):
        rows = self.facts('flows.py', '''
            from airflow import DAG
            with DAG('daily') as dag:
                a = SQLExecuteQueryOperator(task_id='load', sql='INSERT INTO sales SELECT * FROM raw_sales')
                b = EmptyOperator(task_id='publish')
                a >> b
            @dag(dag_id='other')
            def pipeline():
                @task
                def load():
                    db.execute('SELECT * FROM daily_summary')
        ''')
        self.assertIn(('task:daily/load', 'WRITES', 'table:sales', 3), rows)
        self.assertIn(('task:daily/publish', 'DEPENDS_ON', 'task:daily/load', 5), rows)
        self.assertIn(('task:other/load', 'READS', 'table:daily_summary', 10), rows)
        self.assertIsNone(analyze('app.py', 'DAG("unrelated")'))

    def test_airflow_no_links_after_rebinding(self):
        rows = self.facts('flow.py', '''
            from airflow import DAG
            with DAG('sample'):
                first = EmptyOperator(task_id='first')
                second = EmptyOperator(task_id='second')
                first = 8
                first >> second
        ''')
        self.assertNotIn('DEPENDS_ON', {key[1] for key in rows})

    def test_generic_config_and_xml(self):
        rows = self.facts('settings.json', '{\n\t"db": {"host":"${DB_HOST}"},\n"token":"private_value"}')
        self.assertIn(('config:db.host', 'READS', 'env:DB_HOST', 2), rows)
        self.assertIn(('@file', 'DEFINES', 'config:token', 3), rows)
        rows = self.facts('settings.yml', 'on: yes\nstore:\n  name: ${NAME}\n')
        self.assertIn(('@file', 'DEFINES', 'config:on', 1), rows)
        self.assertIn(('config:store.name', 'READS', 'env:NAME', 3), rows)
        rows = self.facts('settings.xml', '''
            <cfg xmlns="urn:test">
                <entry id="conn" key="db.host">${DB_HOST}</entry>
                <use ref="conn" value="private_value"/>
            </cfg>
        ''')
        self.assertIn(('@file', 'DECLARES', 'xml:cfg/entry', 2), rows)
        self.assertIn(('@file', 'REFERENCES', 'xml_id:conn', 3), rows)
        self.assertIn(('@file', 'READS', 'env:DB_HOST', 2), rows)
        self.facts('.env.example', 'export NAME=private_value\n')
        self.facts('demo.properties', 'db.host=${DB_HOST:private_value}')
        self.facts('app.ini', '[db]\nhost=private_value')

    def test_denied_documents_are_atomic(self):
        for path, text in [
            ('x.xml', '<!DOCTYPE x [<!ENTITY x "private_value">]><x>&x;</x>'),
            ('x.xml', '<root id="private_value"><bad></root>'),
            ('x.yml', 'key: !!python/object:private_value {}'),
            ('x.yml', 'key: &x [*x]'),
            ('x.yml', 'a: x\na: private_value'),
            ('x.json', '{"a": 1,"a":"private_value"}'),
            ('x.json', '{"test": NaN}'),
            ('x.sql', 'SELECT * FROM (private_value'),
        ]:
            with self.subTest(path=path):
                result = self.result(path, text)
                self.assertTrue(result.issues)
                self.assertFalse(result.facts)
                self.assertNotIn('private_value', repr(result))

    def test_budget_and_no_sql_excerpt(self):
        for path, text in [('x.json', '[' * 90 + '1' + ']' * 90), ('x.sql', 'SELECT 1;' * 160),
                           ('x.yml', 'x: ' + 'x' * 262_144), ('x.yml', 'x: ' + '[' * 80 + ']' * 80)]:
            self.assertTrue(self.result(path, text).issues)
        result = self.result('x.json', json.dumps({f'key{i}': i for i in range(1200)}))
        self.assertEqual(1024, len(result.facts))
        self.assertIn('domain:limit', result.issues)
        with self.assertNoLogs('sqlglot', 'WARNING'):
            result = analyze('x.sql', 'ALTER TABLE data UNSUPPORTED private_value')
        self.assertNotIn('private_value', repr(result))
