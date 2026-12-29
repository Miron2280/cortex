"""Local, additive domain evidence. Inputs are data; never import the scanned project."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
from urllib.parse import urlsplit

from cortex.universal.model import Analysis, Fact


_NAME = re.compile(r'[\w][\w.-]{0,127}')
_ENV = re.compile(r'[A-Za-z_][A-Za-z_0-9]{0,127}')
_PLACEHOLDER = re.compile(r'(?<!\$)\$\{([A-Za-z_][A-Za-z_0-9]{0,127})(?=\}|[:?+-])')
_METHODS = frozenset('GET POST PUT PATCH DELETE HEAD OPTIONS TRACE'.split())
_LANG = {'py': 'python', 'js': 'javascript', 'cjs': 'javascript', 'mjs': 'javascript',
         'jsx': 'javascript', 'ts': 'typescript', 'tsx': 'tsx', 'mts': 'typescript',
         'go': 'go', 'java': 'java', 'cs': 'csharp', 'rb': 'ruby', 'php': 'php', 'rs': 'rust'}
_HINT = re.compile(r'\b(?:select|insert|update|delete|merge|truncate|create|alter|drop|'
                   r'fetch|axios|requests|https?|httpx|route|reqwest|getproperty|'
                   r'app|api|router|bp|server|fastify|blueprint|\w+_router|'
                   r'handlefunc|map(?:get|post|put|patch|delete)|(?:get|post|put|patch|delete)mapping|'
                   r'http(?:get|post|put|patch|delete)|env|environ|getenv|GetEnvironmentVariable|'
                   r'config|settings|airflow)\b|@(?:Get|Post|Put|Patch|Head|Options)\b', re.I)
_SQL_START = re.compile(r'\s*(?:select|insert|update|delete|merge|create|truncate|with|alter|drop)\b|\s*(?:--|/\*)', re.I)


class _Limit(Exception):
    pass


class _Output:
    def __init__(self, path, language):
        self.path = path
        self.file = path.split('/')[-1]
        self.stem = self.file.rsplit('.', 1)[0]
        self.result = Analysis(language)
        self.seen = set()
        self.sql_count = 0
        self.sql_size = 0

    def issue(self, code):
        if code not in self.result.issues:
            self.result.issues.append(code)

    def add(self, source, relation, target, line, analyzer, status='INFERRED', detail=''):
        key = source, relation, target, line
        if key in self.seen or max(len(source), len(target)) > 320:
            return
        if len(self.seen) >= 1024:
            raise _Limit
        self.seen.add(key)
        self.result.facts.append(Fact(*key, status, analyzer, detail))
        self.result.level = 4

    def env(self, source, name, line, analyzer, declare=False):
        if _ENV.fullmatch(name):
            self.add(source, 'DEFINES' if declare else 'READS', 'env:' + name, line,
                     analyzer, 'DECLARED' if declare else 'INFERRED')

    def placeholders(self, source, text, line, analyzer):
        for match in _PLACEHOLDER.finditer(text):
            self.env(source, match[1], line, analyzer)

    def image(self, source, name, line, analyzer):
        if re.fullmatch(r'[\w][\w./:-]{0,190}(?:@sha256:[a-f0-9]{64})?', name):
            self.add(source, 'USES', 'image:' + name, line, analyzer, 'DECLARED')

    def http(self, source, method, url, line, analyzer, *, server=False):
        method = method.upper()
        if method not in _METHODS or not url or len(url) > 2048 or url.startswith('//'):
            return ''
        try:
            parts = urlsplit(url)
        except ValueError:
            return ''
        if parts.netloc and (server or parts.scheme not in ('http', 'https') or '@' in parts.netloc
                             or not re.fullmatch(r'[\w.-]+(?::\d{1,5})?', parts.netloc)):
            return ''
        if parts.scheme and not parts.netloc:
            return ''
        path = parts.path or ('/' if parts.netloc else '')
        if not re.fullmatch(r'/[\w/{}.:*~<>-]{0,200}', path):
            return ''
        origin = f'{parts.scheme}://{parts.netloc.lower()}' if parts.netloc else ''
        target = f'http:{method} {origin}{path}'
        self.add(source, 'EXPOSES' if server else 'CALLS_HTTP', target, line, analyzer,
                 'DECLARED' if server else 'INFERRED')
        return target


# A bounded, line-marked representation shared by JSON and YAML providers.
@dataclass(slots=True)
class _Value:
    line: int = 1
    key_line: int = 1
    text: str = ''
    fields: dict[str, _Value] = field(default_factory=dict)
    items: list[_Value] = field(default_factory=list)
    mapping: bool = False

    def __getitem__(self, key):
        return self.fields.get(key, _EMPTY)

    def values(self):
        return self.items or ([self] if self.text else [])

    def walk(self):
        yield self
        for child in self.fields.values():
            yield from child.walk()
        for child in self.items:
            yield from child.walk()


_EMPTY = _Value()


def _json(text):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError
        return result

    def invalid(_):
        raise ValueError

    data = json.loads(text, object_pairs_hook=unique, parse_constant=invalid)
    # The decoder preserves key order. Track each key and value start, not a string search
    # for its name (identical keys in different subtrees are common).
    def positions():
        line = 1
        for m in re.finditer(r'"(?:[^"\\]|\\.)*"|[\[{]|[^\s"\[\]{}:,]+|\n', text):
            if m[0] == '\n':
                line += 1
            else:
                yield line

    marks = positions()
    count = 0

    def convert(raw, depth=0, key_line=0):
        nonlocal count
        count += 1
        if depth > 48 or count > 12_000:
            raise _Limit
        line = next(marks)
        v = _Value(line, key_line or line)
        if isinstance(raw, dict):
            v.mapping = True
            v.fields = {key: convert(x, depth + 1, next(marks)) for key, x in raw.items()}
        elif isinstance(raw, list):
            v.items = [convert(x, depth + 1) for x in raw]
        elif isinstance(raw, (str, int)) and not isinstance(raw, bool):
            v.text = str(raw)
        return v

    return [convert(data)]


def _yaml(text):
    import yaml

    class Loader(yaml.BaseLoader):
        # Compose only. No constructor, Python objects, implicit conversion of 'on',
        # alias expansion, merge keys or recursion into arbitrary tag handlers.
        depth = count = 0

        def compose_node(self, parent, index):
            self.depth += 1
            self.count += 1
            if self.depth > 48 or self.count > 16_000:
                raise _Limit
            event = self.peek_event()
            if isinstance(event, yaml.AliasEvent) or getattr(event, 'tag', None):
                raise ValueError
            result = super().compose_node(parent, index)
            self.depth -= 1
            return result

    def convert(node, key_line=0):
        line = node.start_mark.line + 1
        v = _Value(line, key_line or line)
        if isinstance(node, yaml.MappingNode):
            v.mapping = True
            for key, value in node.value:
                if not isinstance(key, yaml.ScalarNode) or key.value in v.fields or key.value == '<<':
                    raise ValueError
                v.fields[key.value] = convert(value, key.start_mark.line + 1)
        elif isinstance(node, yaml.SequenceNode):
            v.items = [convert(item) for item in node.value]
        else:
            v.text = node.value
        return v

    try:
        return [convert(root) for root in yaml.compose_all(text, Loader=Loader)]
    except yaml.YAMLError:
        raise ValueError from None


def _generic(out, node, prefix=''):
    analyzer = out.result.language
    for key, value in node.fields.items():
        if key == '$ref' and re.fullmatch(r'#/([\w.-]+/)*[\w.-]+', value.text):
            out.add('@file', 'REFERENCES', 'config:' + value.text[2:].replace('/', '.'),
                    value.line, analyzer)
        elif _NAME.fullmatch(key):
            name = prefix + key
            if len(name) > 220:
                continue
            out.add('@file', 'DEFINES', 'config:' + name, value.key_line, analyzer, 'DECLARED')
            _generic(out, value, name + '.')
    for child in node.items:
        _generic(out, child, prefix)
    out.placeholders('config:' + prefix[:-1] if prefix else '@file', node.text, node.line, analyzer)


def _openapi(out, root):
    schemas = root['components']['schemas'] if root['openapi'].text else root['definitions']
    for name, value in schemas.fields.items():
        if _NAME.fullmatch(name):
            out.add('@file', 'DEFINES', 'schema:' + name, value.key_line, 'openapi', 'DECLARED')
            _schema_refs(out, 'schema:' + name, value)
    for path, entry in root['paths'].fields.items():
        for method, op in entry.fields.items():
            if op.mapping and method.upper() in _METHODS:
                target = out.http('@file', method, path, op.key_line, 'openapi', server=True)
                if target:
                    _schema_refs(out, target, op)


def _schema_refs(out, owner, node):
    for item in node.walk():
        ref = item['$ref']
        match = re.fullmatch(r'#/(?:components/schemas|definitions)/([\w.-]{1,128})', ref.text)
        if match:
            out.add(owner, 'REFERENCES', 'schema:' + match[1], ref.line, 'openapi', 'DECLARED')


def _kubernetes(out, root):
    kind = root['kind'].text
    if kind == 'List':
        for item in root['items'].items:
            _kubernetes(out, item)
        return
    name = root['metadata']['name']
    ns = root['metadata']['namespace'].text
    if not (_NAME.fullmatch(kind) and _NAME.fullmatch(name.text) and (not ns or _NAME.fullmatch(ns))):
        return

    def resource(typ, ident):
        return 'k8s:' + typ + '/' + (ns + '/' if ns else '') + ident

    owner = resource(kind, name.text)
    out.add('@file', 'DEFINES', owner, name.line, 'kubernetes', 'DECLARED')

    def reference(typ, item):
        if _NAME.fullmatch(item.text):
            out.add(owner, 'REFERENCES', resource(typ, item.text), item.line, 'kubernetes', 'DECLARED')

    spec = root['spec']
    if kind == 'Service':
        for port in spec['ports'].items:
            _port(out, owner, port['port'].text, port['port'].line, 'kubernetes')
        return
    if kind == 'Ingress':
        for node in spec['rules'].walk():
            reference('Service', node['backend']['service']['name'])
        return
    if kind == 'CronJob':
        spec = spec['jobTemplate']['spec']
    if kind != 'Pod':
        spec = spec['template']['spec']
    for volume in spec['volumes'].items:
        reference('Secret', volume['secret']['secretName'])
        reference('ConfigMap', volume['configMap']['name'])
    for container in spec['containers'].items + spec['initContainers'].items:
        image = container['image']
        out.image(owner, image.text, image.line, 'kubernetes')
        for env in container['env'].items:
            out.env(owner, env['name'].text, env['name'].line, 'kubernetes', True)
            reference('Secret', env['valueFrom']['secretKeyRef']['name'])
            reference('ConfigMap', env['valueFrom']['configMapKeyRef']['name'])
        for env in container['envFrom'].items:
            reference('Secret', env['secretRef']['name'])
            reference('ConfigMap', env['configMapRef']['name'])


def _environment(out, owner, env, analyzer):
    for key, v in env.fields.items():
        out.env(owner, key, v.key_line, analyzer, True)
    for v in env.items:
        out.env(owner, v.text.partition('=')[0], v.line, analyzer, '=' in v.text)


def _actions(out, root):
    if not _NAME.fullmatch(out.file):
        return
    workflow = 'workflow:' + out.file
    out.add('@file', 'DEFINES', workflow, root.line, 'github-actions', 'DECLARED')
    _environment(out, workflow, root['env'], 'github-actions')
    for key, job in root['jobs'].fields.items():
        if not _NAME.fullmatch(key):
            continue
        prefix = 'job:' + out.file + '/'
        owner = prefix + key
        out.add(workflow, 'DEFINES', owner, job.key_line, 'github-actions', 'DECLARED')
        for need in job['needs'].values():
            if _NAME.fullmatch(need.text):
                out.add(owner, 'DEPENDS_ON', prefix + need.text, need.line, 'github-actions', 'DECLARED')
        for node in [job, *job['steps'].items]:
            _environment(out, owner, node['env'], 'github-actions')
            use = node['uses']
            if re.fullmatch(r'(?:\./|[\w.-]+/)[\w./-]+(?:@[\w./-]+)?', use.text):
                out.add(owner, 'USES', 'action:' + use.text, use.line, 'github-actions', 'DECLARED')
        for node in job.walk():
            for m in re.finditer(r'\$\{\{\s*(secrets|vars|env)\.([\w-]{1,128})\s*}}', node.text):
                out.add(owner, 'READS', m[1] + ':' + m[2], node.line, 'github-actions')


def _compose(out, root):
    for key, svc in root['services'].fields.items():
        if not _NAME.fullmatch(key):
            continue
        owner = 'service:' + key
        out.add('@file', 'DEFINES', owner, svc.key_line, 'compose', 'DECLARED')
        image = svc['image']
        out.image(owner, image.text, image.line, 'compose')
        _environment(out, owner, svc['environment'], 'compose')
        needs = svc['depends_on']
        for name, line in ([(k, v.key_line) for k, v in needs.fields.items()] +
                           [(v.text, v.line) for v in needs.items]):
            if _NAME.fullmatch(name):
                out.add(owner, 'DEPENDS_ON', 'service:' + name, line, 'compose', 'DECLARED')
        for value in svc.walk():
            out.placeholders(owner, value.text, value.line, 'compose')


def _dbt(out, root):
    if out.stem == 'dbt_project' and _NAME.fullmatch(root['name'].text):
        out.add('@file', 'DEFINES', 'dbt_project:' + root['name'].text, root['name'].line, 'dbt', 'DECLARED')
    for model in root['models'].items:
        name = model['name']
        if _NAME.fullmatch(name.text):
            out.add('@file', 'DECLARES', 'dbt_model:' + name.text, name.line, 'dbt', 'DECLARED')
    for source in root['sources'].items:
        name = source['name'].text
        if _NAME.fullmatch(name):
            for table in source['tables'].items:
                key = table['name']
                if _NAME.fullmatch(key.text):
                    out.add('@file', 'DECLARES', f'dbt_source:{name}.{key.text}', key.line, 'dbt', 'DECLARED')
    for value in root.walk():
        for m in re.finditer(r'''\{\{\s*env_var\(\s*['"]([\w]+)['"]''', value.text):
            out.env('@file', m[1], value.line, 'dbt')


def _document(out, root):
    path = '/' + out.path.lower()
    if root['openapi'].text or root['swagger'].text:
        _openapi(out, root)
    elif root['apiVersion'].text and root['kind'].text:
        _kubernetes(out, root)
    elif '/.github/workflows/' in path and root['jobs'].mapping:
        _actions(out, root)
    elif root['services'].mapping and ('compose' in out.file.lower() or any(
            svc['image'].text or 'build' in svc.fields for svc in root['services'].fields.values())):
        _compose(out, root)
    elif out.stem == 'dbt_project' or (('/models/' in path or root['version'].text == '2')
                                     and (root['sources'].items or root['models'].items)):
        _dbt(out, root)
    else:
        _generic(out, root)


def _xml(out, text):
    from defusedxml.ElementTree import DefusedXMLParser, ParseError
    from defusedxml.common import DefusedXmlException

    class Target:
        count = 0

        def __init__(self):
            self.stack = []
            self.tags = set()

        def start(self, tag, attrs):
            self.count += 1
            if len(self.stack) >= 48 or self.count > 12_000 or len(tag) > 1024:
                raise _Limit
            line = parser.parser.CurrentLineNumber
            tag = tag.rsplit('}', 1)[-1]
            self.stack.append(tag)
            path = '/'.join(self.stack)
            if len(path) <= 220 and path not in self.tags:
                self.tags.add(path)
                out.add('@file', 'DECLARES', 'xml:' + path, line, 'xml', 'DECLARED')
            for key, value in attrs.items():
                key = key.rsplit('}', 1)[-1]
                if _NAME.fullmatch(value):
                    if key == 'id':
                        out.add('@file', 'DEFINES', 'xml_id:' + value, line, 'xml', 'DECLARED')
                    elif key in ('ref', 'idref'):
                        out.add('@file', 'REFERENCES', 'xml_id:' + value, line, 'xml')
                    elif key == 'key':
                        out.add('@file', 'DEFINES', 'config:' + value, line, 'xml', 'DECLARED')
                out.placeholders('@file', value, line, 'xml')

        def data(self, data):
            out.placeholders('@file', data, parser.parser.CurrentLineNumber, 'xml')

        def end(self, tag):
            self.stack.pop()

        def close(self):
            pass

    parser = DefusedXMLParser(target=Target(), forbid_dtd=True, forbid_entities=True, forbid_external=True)
    try:
        parser.feed(text)
        parser.close()
    except (ParseError, DefusedXmlException):
        raise ValueError from None


# Tree-sitter adapters. Only fixed grammar names from the installed offline pack.
def _tree(language, text):
    from tree_sitter_language_pack import get_parser

    data = text.encode('utf-8')
    remaining = 20_000

    def budget(*_):
        nonlocal remaining
        remaining -= 1
        return remaining <= 0

    tree = get_parser(language).parse(lambda pos, point: data[pos:pos + 8192], progress_callback=budget)
    if not tree or remaining <= 0 or tree.root_node.descendant_count > 50_000:
        raise _Limit
    return tree.root_node


def _walk(root):
    stack = [(root, 0)]
    while stack:
        node, depth = stack.pop()
        if depth > 96:
            raise _Limit
        if node.is_error or node.is_missing:
            continue
        yield node
        stack.extend((child, depth + 1) for child in reversed(node.named_children))


def _text(node, limit=256):
    if node is None or node.end_byte - node.start_byte > limit:
        return ''
    return node.text.decode('utf-8')


def _line(node):
    return node.start_point.row + 1


def _child(node, kind):
    return next((c for c in node.named_children if c.type == kind), None)


def _field(node, key):
    return node.child_by_field_name(key)


def _parent(node, *kinds):
    node = node.parent
    while node and node.type not in kinds:
        node = node.parent
    return node


def _port(out, owner, text, line, analyzer):
    match = re.fullmatch(r'(\d{1,5})(?:/(?:tcp|udp))?', text)
    if match and 1 <= int(match[1]) <= 65535:
        out.add(owner, 'EXPOSES', 'port:' + text, line, analyzer, 'DECLARED')


def _docker(out, root):
    aliases = set()
    for node in root.named_children:
        line = _line(node)
        if node.type == 'from_instruction':
            spec = _text(_child(node, 'image_spec'))
            if spec not in aliases and spec != 'scratch':
                out.image('@file', spec, line, 'dockerfile')
            alias = _text(_field(node, 'as'))
            if alias:
                aliases.add(alias)
        elif node.type == 'expose_instruction':
            for child in node.named_children:
                _port(out, '@file', _text(child), line, 'dockerfile')
        elif node.type in ('arg_instruction', 'env_instruction'):
            for pair in [node] if node.type == 'arg_instruction' else node.named_children:
                key = _text(_field(pair, 'name'))
                if node.type == 'arg_instruction' and _ENV.fullmatch(key):
                    out.add('@file', 'DEFINES', 'build_arg:' + key, line, 'dockerfile', 'DECLARED')
                else:
                    out.env('@file', key, _line(pair), 'dockerfile', True)
        elif node.type == 'copy_instruction':
            for param in node.named_children:
                if param.type == 'param' and _text(param).startswith('--from='):
                    image = _text(param)[7:]
                    if image not in aliases and not image.isdecimal():
                        out.image('@file', image, line, 'dockerfile')


def _graphql(out, root):
    for node in _walk(root):
        if not node.type.endswith(('_type_definition', '_type_extension')):
            continue
        name = _text(_child(node, 'name'))
        if not _NAME.fullmatch(name):
            continue
        owner = 'graphql:' + name
        out.add('@file', 'EXTENDS' if node.type.endswith('extension') else 'DEFINES',
                owner, _line(node), 'graphql', 'DECLARED')
        fields = _child(node, 'fields_definition') or _child(node, 'input_fields_definition')
        if not fields:
            continue
        for item in fields.named_children:
            key = _text(_child(item, 'name'))
            result = _child(item, 'type')
            if not _NAME.fullmatch(key) or not result:
                continue
            ident = owner + '.' + key
            out.add(owner, 'DEFINES', ident, _line(item), 'graphql', 'DECLARED')
            typ = next((t for t in _walk(result) if t.type == 'named_type'), None)
            if typ and _NAME.fullmatch(_text(typ)):
                relation = 'RETURNS' if item.type == 'field_definition' else 'REFERENCES'
                out.add(ident, relation, 'graphql:' + _text(typ), _line(typ), 'graphql', 'DECLARED')


def _tf_refs(out, block, owner):
    for node in _walk(block):
        if node.type != 'variable_expr':
            continue
        first = _text(node)
        if first in ('count', 'each', 'path', 'self', 'terraform'):
            continue
        parts = [first]
        current = node.next_named_sibling
        count = 3 if first == 'data' else 2
        while current and current.type == 'get_attr' and len(parts) < count:
            parts.append(_text(_child(current, 'identifier')))
            current = current.next_named_sibling
        if len(parts) != count or not all(_NAME.fullmatch(x) for x in parts):
            continue
        attr = _parent(node, 'attribute')
        explicit = attr and _text(_child(attr, 'identifier')) == 'depends_on'
        out.add(owner, 'DEPENDS_ON' if explicit else 'REFERENCES', 'terraform:' + '.'.join(parts),
                _line(node), 'terraform', 'DECLARED' if explicit else 'INFERRED')


def _terraform(out, root):
    body = _child(root, 'body')
    if not body:
        return
    for block in body.named_children:
        if block.type != 'block':
            continue
        kind = _text(_child(block, 'identifier'))
        if kind == 'locals':
            local = _child(block, 'body')
            for attr in local.named_children if local else []:
                key = _text(_child(attr, 'identifier'))
                if _NAME.fullmatch(key):
                    owner = 'terraform:local.' + key
                    out.add('@file', 'DEFINES', owner, _line(attr), 'terraform', 'DECLARED')
                    _tf_refs(out, attr, owner)
            continue
        labels = [_text(n).strip('"') for n in block.named_children if n.type == 'string_lit']
        if (kind not in ('resource', 'data', 'variable', 'output', 'provider', 'module')
                or len(labels) != (2 if kind in ('resource', 'data') else 1)
                or not all(_NAME.fullmatch(x) for x in labels)):
            continue
        prefix = {'variable': 'var.', 'resource': ''}.get(kind, kind + '.')
        owner = 'terraform:' + prefix + '.'.join(labels)
        out.add('@file', 'DEFINES', owner, _line(block), 'terraform', 'DECLARED')
        _tf_refs(out, block, owner)


_STRINGS = {'string', 'template_string', 'string_literal', 'raw_string_literal', 'verbatim_string_literal',
            'interpreted_string_literal', 'encapsed_string'}
_FUNCTIONS = ('function_definition', 'function_declaration', 'method_declaration', 'method_definition',
              'function_item', 'method', 'arrow_function', 'function_expression', 'lambda')
_CALLS = {'call', 'call_expression', 'method_invocation', 'invocation_expression', 'member_call_expression',
          'scoped_call_expression', 'function_call_expression', 'annotation', 'attribute'}
_SQL_CALLS = {'execute', 'exec', 'executequery', 'executeupdate', 'executemany', 'executescript',
              'query', 'queryrow', 'querycontext', 'execcontext', 'queryrowcontext', 'prepare',
              'preparestatement', 'raw', 'rawquery', 'sql', 'read_sql', 'read_sql_query', 'queryasync',
              'executeasync', 'execute_sql', 'run_query', 'exec_driver_sql', 'executesqlraw'}


def _literal(node):
    if not node or node.type not in _STRINGS or node.has_error:
        return ''
    if any(n.type in ('interpolation', 'template_substitution', 'variable_name', 'escape_sequence',
                      'member_access_expression', 'subscript_expression') for n in node.named_children):
        return ''
    text = _text(node, 32_768)
    if text[:1] in ('r', 'R', 'u', 'U', '@'):
        text = text[1:]
    if len(text) < 2 or text[0] not in ('"', "'", '`') or text[-1] != text[0]:
        return ''
    width = 3 if text.startswith(text[0] * 3) else 1
    return text[width:-width]


def _arguments(call):
    func = _field(call, 'function')
    if func:
        name = _text(func)
    else:
        obj = _field(call, 'object') or _field(call, 'receiver') or _field(call, 'scope')
        name = (_text(obj) + '.' if obj else '') + _text(_field(call, 'method') or _field(call, 'name'))
    args = _field(call, 'arguments') or _child(call, 'attribute_argument_list')
    pos, kw = [], {}
    if args and args.type == 'template_string':
        pos.append(args)
    elif args:
        for arg in args.named_children:
            if arg.type in ('keyword_argument', 'element_value_pair'):
                kw[_text(_field(arg, 'name') or _field(arg, 'key'))] = _field(arg, 'value')
            elif arg.type in ('argument', 'attribute_argument'):
                pos.append(arg.named_child(0))
            elif arg.type not in ('comment', 'line_comment', 'block_comment'):
                pos.append(arg)
    return name.replace('::', '.').replace('->', '.'), pos, kw


def _option(node, name):
    if not node or node.type != 'object':
        return None
    found = None
    for pair in node.named_children:
        if pair.type != 'pair':
            return node  # spread, shorthand, etc. can override the default method
        key = _field(pair, 'key')
        if key.type == 'computed_property_name':
            return node
        if (_literal(key) or _text(key)) == name:
            found = _field(pair, 'value')
    return found


def _function(node):
    if node.parent.type == 'decorator' and node.parent.parent.type == 'decorated_definition':
        return _field(node.parent.parent, 'definition')
    return _parent(node, *_FUNCTIONS)


def _owner(node, contexts):
    fn = _function(node)
    if fn:
        if fn.id in contexts:
            return contexts[fn.id]
        key = _text(_field(fn, 'name'))
        if not key and fn.parent.type == 'variable_declarator':
            key = _text(_field(fn.parent, 'name'))
        if _NAME.fullmatch(key):
            return 'symbol:' + key
    return '@file'


def _embedded(out, owner, node):
    if node and node.type == 'call':
        # A text() wrapper is evidence only inside a SQL-specific call or binding.
        name, args, _ = _arguments(node)
        if name in ('text', 'sa.text', 'sqlalchemy.text') and len(args) == 1:
            node = args[0]
    sql = _literal(node)
    if not sql or not _SQL_START.match(sql):
        return
    out.sql_count += 1
    out.sql_size += len(sql)
    if out.sql_count > 64 or out.sql_size > 65_536:
        out.issue('sql:limit')
        return
    from cortex.universal.queries import extract
    extract(out, sql, _line(node), owner, embedded=True)


def _assigned_sql(out, node, contexts):
    left = _field(node, 'left') or _field(node, 'name') or _field(node, 'pattern')
    key = _text(left).lstrip('$').rsplit('.', 1)[-1]
    if not re.fullmatch(r'(?:\w*_)?(?:sql|query)(?:_text)?', key, re.I):
        return
    value = _field(node, 'right') or _field(node, 'value')
    if node.type == 'variable_declarator' and not value:
        value = node.named_children[-1]
    if value and value.type == 'expression_list' and value.named_child_count == 1:
        value = value.named_child(0)
    _embedded(out, _owner(node, contexts), value)


def _http_call(out, node, owner, name, args, kw):
    app, _, verb = name.rpartition('.')
    language = out.result.language
    first = args[0] if args else None
    second = args[1] if len(args) > 1 else None
    url = _literal(kw.get('url') or kw.get('path') or kw.get('value') or first)
    method = verb.upper()
    line = _line(node)
    server = False
    if name in ('fetch', 'window.fetch', 'axios', 'axios.request'):
        options = second
        if name.startswith('axios') and first and first.type == 'object':
            options = first
            url = _literal(_option(options, 'url'))
        if options and options.type != 'object':
            return
        value = _option(options, 'method')
        method = _literal(value) if value else 'GET'
    elif name in ('requests.request', 'httpx.request', 'http.NewRequest'):
        method = _literal(kw.get('method') or first)
        url = _literal(kw.get('url') or second)
    elif app in ('requests', 'httpx', 'axios', 'http', 'https', 'reqwest', 'Http') and method in _METHODS:
        pass
    elif name in ('http.HandleFunc', 'http.Handle', 'mux.HandleFunc'):
        method, _, url = url.partition(' ')
        server = True
    elif node.type in ('annotation', 'attribute') and language in ('java', 'csharp'):
        method = verb.removesuffix('Mapping').removeprefix('Http')
        server = True
    elif node.parent.type == 'decorator' and language in ('typescript', 'tsx'):
        server = True
    elif (app.rsplit('.', 1)[-1].lower() in ('app', 'api', 'router', 'route', 'bp', 'server', 'fastify', 'blueprint')
          or app.lower().endswith('_router')):
        if language == 'python' and node.parent.type != 'decorator':
            return
        if language != 'python' and len(args) < 2:
            return
        if language == 'csharp':
            method = verb.removeprefix('Map')
        if verb in ('route', 'api_route') and language == 'python':
            methods = kw.get('methods')
            if methods:
                for item in methods.named_children:
                    out.http(owner, _literal(item), url, line, 'http:server', server=True)
                return
            method = 'GET'
        server = True
    else:
        return
    out.http(owner, method, url, line, 'http:server' if server else 'http:client', server=server)


def _config(out, owner, key, line):
    if _NAME.fullmatch(key):
        out.add(owner, 'READS', 'config:' + key, line, 'config')


def _access(out, node, contexts):
    if node.parent.type in _CALLS and _field(node.parent, 'function') == node:
        return
    if node.parent.type in ('assignment', 'assignment_expression') and _field(node.parent, 'left') == node:
        return
    if node.type in ('member_expression', 'attribute'):
        text = _text(node)
        prefix, _, key = text.rpartition('.')
    else:
        prefix = _text(_field(node, 'value') or _field(node, 'object'))
        key = _literal(_field(node, 'subscript') or _field(node, 'index') or node.named_child(1))
    if prefix in ('os.environ', 'process.env', 'import.meta.env', 'ENV'):
        out.env(_owner(node, contexts), key, _line(node), 'config')
    elif prefix in ('config', 'settings'):
        _config(out, _owner(node, contexts), key, _line(node))


def _airflow(out, nodes):
    """Use explicit lexical DAGs and direct, unique task assignments only."""
    contexts, aliases, tasks = {}, {}, {}
    if not any(n.type in ('import_from_statement', 'import_statement') and
               re.match(r'(?:from|import)\s+airflow\b', _text(n)) for n in nodes):
        return contexts
    bindings = {}
    for node in nodes:
        if node.type in ('assignment', 'augmented_assignment'):
            key = (node.parent.id, _text(_field(node, 'left')))
            bindings[key] = node.end_byte if key not in bindings else None
    for node in nodes:
        if node.type not in ('call', 'decorator'):
            continue
        if node.type == 'decorator':
            if node.named_child(0).type == 'call':
                continue
            name, pos, kw = _text(node.named_child(0)), [], {}
        else:
            name, pos, kw = _arguments(node)
        name = name.rsplit('.', 1)[-1]
        fn = _function(node) if node.type == 'call' else _field(node.parent, 'definition')
        decorated = node.type == 'decorator' or node.parent.type == 'decorator'
        if name == 'DAG' or (name == 'dag' and decorated):
            ident = _literal(kw.get('dag_id') or (pos[0] if pos else None))
            if not ident and decorated and 'dag_id' not in kw and fn:
                ident = _text(_field(fn, 'name'))
            if not _NAME.fullmatch(ident):
                continue
            owner = 'dag:' + ident
            out.add('@file', 'DEFINES', owner, _line(node), 'airflow', 'DECLARED')
            block = fn if decorated else _parent(node, 'with_item')
            if block:
                block = block if decorated else _parent(block, 'with_statement')
                contexts[block.id] = owner
            if node.parent.type == 'assignment':
                alias = _text(_field(node.parent, 'left'))
                aliases[alias] = owner if alias not in aliases else ''
        elif name.endswith(('Operator', 'Sensor')) or (name == 'task' and decorated):
            key = _literal(kw.get('task_id'))
            if not key and decorated and 'task_id' not in kw and fn:
                key = _text(_field(fn, 'name'))
            if not _NAME.fullmatch(key):
                continue
            if 'dag' in kw:
                dag = aliases.get(_text(kw['dag']))
            else:
                parent = node.parent
                while parent and parent.id not in contexts:
                    parent = parent.parent
                dag = contexts.get(parent.id) if parent else ''
            dag = dag if dag and dag.startswith('dag:') else ''
            owner = 'task:' + (dag[4:] + '/' if dag else '') + key
            out.add(dag or '@file', 'DEFINES', owner, _line(node), 'airflow', 'DECLARED')
            contexts[(fn if decorated and fn else node).id] = owner
            if dag and node.parent.type == 'assignment':
                index = (node.parent.parent.id, _text(_field(node.parent, 'left')))
                tasks[index] = owner if index not in tasks else ''
    for node in nodes:
        if node.type != 'binary_operator' or _text(_field(node, 'operator')) not in ('>>', '<<'):
            continue
        block = _parent(node, 'block', 'module')
        left, right = _field(node, 'left'), _field(node, 'right')
        if left.type == 'binary_operator' and _text(_field(left, 'operator')) in ('>>', '<<'):
            left = _field(left, 'right')
        keys = [(block.id, _text(n)) for n in (left, right)]
        if any(not bindings.get(k) or bindings[k] > node.start_byte for k in keys):
            continue
        a, b = (tasks.get(k) for k in keys)
        if a and b and a.split('/')[0] == b.split('/')[0]:
            if _text(_field(node, 'operator')) == '<<':
                a, b = b, a
            out.add(b, 'DEPENDS_ON', a, _line(node), 'airflow')
    return contexts


def _code(out, root):
    nodes = list(_walk(root))
    contexts = _airflow(out, nodes) if out.result.language == 'python' else {}
    for node in nodes:
        if node.type in ('assignment', 'assignment_expression', 'variable_declarator', 'let_declaration',
                          'var_spec', 'short_var_declaration'):
            _assigned_sql(out, node, contexts)
        elif node.type in ('subscript', 'subscript_expression', 'member_expression', 'element_reference') or (
                node.type == 'attribute' and out.result.language == 'python'):
            _access(out, node, contexts)
        elif node.type in _CALLS and not node.has_error:
            name, args, kw = _arguments(node)
            if not name:
                continue
            owner = contexts.get(node.id) or _owner(node, contexts)
            verb = name.rsplit('.', 1)[-1].lower()
            if verb in _SQL_CALLS or (node.id in contexts and 'sql' in kw):
                index = 1 if verb.endswith('context') else 0
                value = kw.get('sql') or kw.get('query') or (args[index] if len(args) > index else None)
                _embedded(out, owner, value)
            elif name in ('os.getenv', 'os.environ.get', 'os.Getenv', 'System.getenv',
                          'Environment.GetEnvironmentVariable', 'std.env.var', 'env.var', 'getenv'):
                key = _literal(args[0] if args else kw.get('key'))
                out.env(owner, key, _line(node), 'config')
            elif name in ('config.get', 'settings.get', 'config.Get', 'System.getProperty') and args:
                _config(out, owner, _literal(args[0]), _line(node))
            else:
                _http_call(out, node, owner, name, args, kw)


_FORMATS = {'sql': 'sql', 'ddl': 'sql', 'dml': 'sql', 'chsql': 'sql', 'clickhouse': 'sql',
            'xml': 'xml', 'xsd': 'xml', 'json': 'json', 'yml': 'yaml', 'yaml': 'yaml',
            'graphql': 'graphql', 'graphqls': 'graphql', 'gql': 'graphql', 'tf': 'hcl',
            'properties': 'properties', 'ini': 'ini'}


def _settings(out, text):
    section = ''
    language = out.result.language
    for line, row in enumerate(text.split('\n'), 1):
        if language == 'ini' and (match := re.fullmatch(r'\s*\[([\w.-]+)]\s*', row)):
            section = match[1] + '.'
        elif match := re.match(r'\s*(?:export\s+)?([\w.-]{1,128})\s*[:=]', row):
            key = match[1]
            if language == 'env':
                out.env('@file', key, line, 'env', True)
            else:
                out.add('@file', 'DEFINES', 'config:' + section + key, line, language, 'DECLARED')
                out.placeholders('config:' + section + key, row[match.end():], line, language)


def analyze(path: str, text: str) -> Analysis | None:
    """Return a separate domain layer, or None for files without relevant signals."""
    if len(path) > 2048:
        return None
    path = path.replace('\\', '/')
    file = path.rsplit('/', 1)[-1].lower()
    suffix = file.rpartition('.')[2] if '.' in file else ''
    language = _FORMATS.get(suffix) or _LANG.get(suffix)
    if file in ('dockerfile', 'containerfile') or file.startswith(('dockerfile.', 'containerfile.')) or file.endswith('.dockerfile'):
        language = 'dockerfile'
    elif file == '.env' or file.startswith('.env.'):
        language = 'env'
    if not language or not text:
        return None
    if len(text) > 262_144:
        return Analysis(language, issues=['domain:limit'])
    code = language in _LANG.values()
    if code and not _HINT.search(text):
        return None
    out = _Output(path, language)
    text = text.removeprefix('\ufeff').replace('\r\n', '\n').replace('\r', '\n')
    try:
        if language == 'sql':
            from cortex.universal.queries import extract
            model = ''
            if '/models/' in '/' + path.lower() and _NAME.fullmatch(out.stem):
                model = 'dbt_model:' + out.stem
            clickhouse = suffix in ('chsql', 'clickhouse') or 'clickhouse' in path.lower() or file.endswith('.ch.sql')
            extract(out, text, clickhouse=clickhouse, model=model)
        elif language in ('yaml', 'json'):
            for root in (_json(text) if language == 'json' else _yaml(text)):
                _document(out, root)
        elif language == 'xml':
            _xml(out, text)
        elif language in ('properties', 'ini', 'env'):
            _settings(out, text)
        else:
            root = _tree(language, text)
            if root.has_error and not code:
                raise ValueError
            if code:
                _code(out, root)
            else:
                {'graphql': _graphql, 'hcl': _terraform, 'dockerfile': _docker}[language](out, root)
    except (_Limit, OverflowError, RecursionError):
        out.issue('domain:limit')
    except (ImportError, OSError):
        return Analysis(language, issues=[language + ':unavailable'])
    except (ValueError, TypeError, LookupError, AttributeError, StopIteration, AssertionError):
        # Never pass parser diagnostics or excerpts from untrusted input into the graph.
        return Analysis(language, issues=[language + ':parse'])
    return out.result if out.result.facts or out.result.issues else None
