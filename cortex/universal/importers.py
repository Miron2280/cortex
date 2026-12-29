"""Bounded, in-memory imports. No path, URL, command or callback is followed."""

import hashlib
import io
import json
import re

from cortex.universal.model import Analysis, Fact

MAX_BYTES = 16 * 1024 * 1024
MAX_RECORDS = 100_000
MAX_DOCUMENTS = 4096
_DEVICE = re.compile(r'(?:con|nul|aux|prn|conin\$|conout\$|(?:com|lpt)[0-9¹²³])', re.I)
_IDENTIFIER = re.compile(r'[\w$][\w.$+\-]{0,191}')
_SQL = {'postgres', 'postgresql', 'mysql', 'mssql', 'sqlserver', 'oracle', 'bigquery',
        'snowflake', 'clickhouse', 'sqlite', 'redshift', 'trino', 'hive', 'duckdb'}


def source_path(value: str) -> str:
    """Require a portable canonical relative path, even on non-Windows hosts."""
    if (not isinstance(value, str) or not 0 < len(value) <= 1024 or not value.isprintable()
            or value.startswith('@') or any(c in value for c in '\\:<>"|?*')):
        raise ValueError('invalid import path')
    for part in value.split('/'):
        if (not part or part.endswith((' ', '.')) or part.casefold() == '.git'
                or _DEVICE.fullmatch(part.partition('.')[0].rstrip())):
            raise ValueError('invalid import path component')
    return value


def identifier(value) -> str:
    return value if isinstance(value, str) and _IDENTIFIER.fullmatch(value) else ''


def scoped(name: str, identity: str) -> str:
    """Disambiguate without copying package coordinates or namespace URIs."""
    return name + '@' + hashlib.sha256(identity.encode()).hexdigest()[:24]


def issue(analysis: Analysis, message: str) -> None:
    if message not in analysis.issues:
        analysis.issues.append(message)


def objects(values):
    if not isinstance(values, list) or len(values) > MAX_RECORDS:
        raise ValueError('expected bounded list')
    for value in values:
        if not isinstance(value, dict):
            raise ValueError('expected object')
        yield value


def bound_containers(data: bytes, *, binary=False) -> None:
    # Check before decoding: millions of two-byte empty submessages fit within
    # the byte limit. Count conservatively (including marks in strings). Wire
    # tags 2, 3 and 4 cover repeated documents, occurrences, symbols and edges.
    marks = (b'\x12', b'\x1a', b'\x22') if binary else (b'{', b'[')
    if sum(data.count(mark) for mark in marks) > 6 * MAX_RECORDS:
        raise ValueError('excessive import structure')


def _events(data: bytes):
    try:
        body = json.loads(data)
    except json.JSONDecodeError:
        # A pretty-printed single document is tried first; otherwise require JSONL.
        for line, raw in enumerate(io.BytesIO(data), 1):
            if line > MAX_RECORDS:
                raise ValueError('too many event lines')
            if raw.strip():
                yield line, json.loads(raw)
        return
    if isinstance(body, dict) and 'events' in body:
        body = body['events']
    for event in objects(body if isinstance(body, list) else [body]):
        yield 1, event


def _entity(kind: str, item: dict) -> str:
    name = item.get('name')
    namespace = item.get('namespace', '')
    if (not isinstance(name, str) or not 0 < len(name) <= 1024 or not name.isprintable()
            or not isinstance(namespace, str) or len(namespace) > 2048):
        return ''
    if not identifier(name):  # e.g. path-like object store keys
        return kind + ':' + scoped('opaque', namespace + '\0' + name)
    return kind + ':' + (scoped(name, namespace) if namespace else name)


def _lineage(events, add, analysis):
    def dataset(item, line):
        key = _entity('dataset', item)
        if not key:
            issue(analysis, 'unsupported dataset identifier')
            return ''
        # A shared logical name is useful evidence, not proof of physical identity.
        scheme = item.get('namespace', '').partition(':')[0].lower()
        if not identifier(item['name']):
            return key
        if scheme in _SQL:
            add(key, 'MAPS_TO', 'table:' + item['name'], line, 'INFERRED')
        elif scheme == 'kafka':
            add(key, 'MAPS_TO', 'topic:' + item['name'], line, 'INFERRED')
        return key

    for line, event in events:
        if 'dataset' in event:
            if key := dataset(event['dataset'], line):
                add('@file', 'DECLARES', key, line, 'DECLARED')
            continue
        job = _entity('job', event['job'])
        if not job:
            issue(analysis, 'unsupported job identifier')
            continue
        state = event.get('eventType')
        if state is not None and state not in ('START', 'RUNNING', 'COMPLETE', 'FAIL', 'ABORT', 'OTHER'):
            issue(analysis, 'unsupported run state')
            continue
        runtime = bool(state or event.get('run'))
        status = 'OBSERVED' if runtime else 'DECLARED'
        add('@file', 'OBSERVES' if runtime else 'DECLARES', job, line, status)
        for member, relation in (('inputs', 'READS'), ('outputs', 'WRITES')):
            for item in objects(event.get(member, [])):
                if key := dataset(item, line):
                    # Even a failed or starting run can list intended outputs.
                    evidence = status if state == 'COMPLETE' else 'DECLARED'
                    add(job, relation, key, line, evidence)
                    if member == 'outputs':
                        fields = item.get('facets', {}).get('columnLineage', {}).get('fields', {})
                        for column, info in fields.items():
                            if not identifier(column):
                                continue
                            target = f'field:{key.removeprefix("dataset:")}.{column}'
                            for source in objects(info.get('inputFields', [])):
                                origin = _entity('dataset', source)
                                field = identifier(source.get('field'))
                                if origin and field:
                                    source_key = origin.removeprefix('dataset:')
                                    add(target, 'DERIVED_FROM', f'field:{source_key}.{field}', line, evidence)


def _attributes(item: dict) -> dict:
    attrs = {}
    for attr in objects(item.get('attributes', [])):
        value = attr.get('value', {}).get('stringValue')
        if isinstance(value, str) and len(value) <= 256:
            attrs[attr['key']] = value
    return attrs


def _trace_id(value, size):
    if isinstance(value, str) and len(value) == size and re.fullmatch('[a-fA-F0-9]+', value) and int(value, 16):
        return value.lower()
    return ''


def _span_edges(span: dict):
    attrs = _attributes(span)
    kind = span.get('kind')
    method = attrs.get('http.request.method', attrs.get('http.method', '')).upper()
    route = attrs.get('http.route', '')
    if (method in {'GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'HEAD', 'TRACE', 'CONNECT'}
            and re.fullmatch(r'/(?!/)[\w/{}.:*\-]*', route)):
        if kind in (2, 'SPAN_KIND_SERVER'):
            yield 'EXPOSES', f'http:{method} {route}'
        elif kind in (3, 'SPAN_KIND_CLIENT'):
            yield 'CALLS_HTTP', f'http:{method} {route}'
    peer = identifier(attrs.get('peer.service'))
    if peer and kind in (3, 'SPAN_KIND_CLIENT'):
        yield 'CALLS', 'service:' + peer
    rpc = identifier(attrs.get('rpc.service'))
    if rpc and kind in (2, 3, 'SPAN_KIND_SERVER', 'SPAN_KIND_CLIENT'):
        yield ('EXPOSES' if kind in (2, 'SPAN_KIND_SERVER') else 'CALLS'), 'rpc:' + rpc
    table = identifier(attrs.get('db.collection.name') or attrs.get('db.sql.table'))
    database = identifier(attrs.get('db.namespace') or attrs.get('db.name'))
    if table or database:
        operation = attrs.get('db.operation.name', attrs.get('db.operation', '')).upper()
        relation = 'ACCESSES'
        if operation in ('SELECT', 'GET', 'FIND', 'COUNT', 'SCAN'):
            relation = 'READS'
        elif operation in ('INSERT', 'UPDATE', 'DELETE', 'MERGE', 'UPSERT', 'REPLACE', 'SET'):
            relation = 'WRITES'
        system = attrs.get('db.system.name') or attrs.get('db.system')
        entity = 'collection:' if system and system.lower() not in _SQL else 'table:'
        yield relation, (entity + table if table else 'database:' + database)
    topic = identifier(attrs.get('messaging.destination.name') or attrs.get('messaging.destination'))
    if topic:
        operation = attrs.get('messaging.operation.type', attrs.get('messaging.operation'))
        if operation in ('send', 'publish') or (not operation and kind in (4, 'SPAN_KIND_PRODUCER')):
            yield 'PUBLISHES', 'topic:' + topic
        elif operation in ('receive', 'process') or (not operation and kind in (5, 'SPAN_KIND_CONSUMER')):
            yield 'CONSUMES', 'topic:' + topic


def _otlp(events, add, analysis):
    owners, parents = {}, []
    count = 0
    for line, batch in events:
        for resource in objects(batch['resourceSpans']):
            name = identifier(_attributes(resource.get('resource', {})).get('service.name'))
            if not name:
                issue(analysis, 'missing or unsupported service.name')
                continue
            service = 'service:' + name
            for scope in objects(resource.get('scopeSpans', resource.get('instrumentationLibrarySpans', []))):
                for span in objects(scope.get('spans', [])):
                    count += 1
                    if count > MAX_RECORDS:
                        raise ValueError('too many spans')
                    add('@file', 'OBSERVES', service, line)
                    for relation, target in _span_edges(span):
                        add(service, relation, target, line)
                    trace = _trace_id(span.get('traceId'), 32)
                    child = _trace_id(span.get('spanId'), 16)
                    parent = _trace_id(span.get('parentSpanId'), 16)
                    if trace and child:
                        key = (trace, child)
                        if owners.setdefault(key, service) != service:
                            owners[key] = None
                            issue(analysis, 'ambiguous span owner')
                        if parent:
                            parents.append((key, (trace, parent), line))
    # Resolve across resources and batches, never by span ID alone.
    for key, ancestor, line in parents:
        caller, callee = owners.get(ancestor), owners[key]
        if caller and callee and caller != callee:
            add(caller, 'CALLS', callee, line)


def _runtime(kind, data):
    analysis = Analysis(kind, 5)
    facts = {}

    def add(source, relation, target, line, status='OBSERVED'):
        facts[Fact(source, relation, target, line, status, kind)] = None
        if len(facts) > MAX_RECORDS:
            raise ValueError('too many facts')

    parser = _otlp if kind == 'otlp' else _lineage
    parser(_events(data), add, analysis)
    analysis.facts = list(facts)
    if not facts:
        issue(analysis, 'no supported events')
    return {'@events': analysis}


def load(kind: str, data: bytes) -> dict[str, Analysis]:
    """Import an offline artifact. Invalid envelopes/paths fail atomically."""
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES:
        raise ValueError('empty or oversized import')
    if kind not in ('scip', 'lsp', 'otlp', 'openlineage'):
        raise ValueError('unsupported import format')
    try:
        if kind == 'scip':
            from cortex.universal.scip import parse
            return parse(data)
        bound_containers(data)
        if kind == 'lsp':
            from cortex.universal.lsp import parse
            return parse(json.loads(data))
        return _runtime(kind, data)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError):
        # A parser error can contain source, identifiers, connection strings or SQL.
        raise ValueError(f'invalid or oversized {kind} import') from None
