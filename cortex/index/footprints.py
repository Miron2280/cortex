"""Статические точки HTTP и SQL. За границей проекта — только явные связи."""
import ast
from collections import Counter, defaultdict
from functools import lru_cache
import re

from cortex.index.pyrefs import parse_python, sources
from cortex.index.store import clean
from cortex.workflow.studies import links
from cortex.index.symbols import grammar, name, ts


METHODS = {'get', 'post', 'put', 'patch', 'delete', 'head', 'options'}
CLIENTS = {'http', 'httpx', 'requests', 'client', 'session', 'api', 'axios'}
QUERIES = {'execute', 'executemany', 'executescript', 'query', 'read_sql', 'read_sql_query', 'text'}
PAGE = 10

# Не искать имена внутри комментариев и строк SQL.
SKIP = re.compile(r"--[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|'(?:''|[^'])*(?:'|\Z)|\$\$[\s\S]*?(?:\$\$|\Z)")
IDENT = r'(?:[\w]+|"[\w]+"|`[\w]+`|\[[\w]+\])'
TABLE = re.compile(r'\b(from|join|insert\s+into|merge\s+into|delete\s+from|update|'
                   r'(?:create|alter|drop|truncate)\s+(?:table|view))\s+'
                   rf'(?:if\s+(?:not\s+)?exists\s+)?({IDENT}(?:\s*\.\s*{IDENT})*)', re.I)


def sql(text, line, issues):
    if not text:
        issues['dynamic_sql'] += 1
        return
    text = SKIP.sub(lambda m: ' ' + '\n' * m[0].count('\n'), text)
    skip = {'set', 'select', 'only', 'lateral'}
    skip.update(n.casefold() for n in re.findall(r'(?i)\b(\w+)\s+as\s*\(', text))
    pos = 0
    for hit in TABLE.finditer(text):
        line += text.count('\n', pos, hit.start(2))
        pos = hit.start(2)
        op = ' '.join(hit[1].upper().split())
        table = '.'.join(x.strip('"`[]') for x in re.split(r'\s*\.\s*', hit[2]))
        if table.casefold() in skip:
            continue
        if len(table) > 160 or clean(table) != table or not table[0].isalpha() and table[0] != '_':
            issues['unsupported_table'] += 1
            continue
        role = 'read' if op in ('JOIN', 'FROM') else 'write'
        if op.endswith((' TABLE', ' VIEW')):
            role = 'ddl'
        yield dict(kind='sql', line=line, role=role, table=table, operation=op)


def http(role, method, value, line, issues):
    route = re.split(r'[?#]', value or '', maxsplit=1)[0]
    if (not method or method.lower() not in METHODS or not re.fullmatch(r'/(?!/)[\w/.{}:-]{0,159}', route)
            or clean(route) != route):
        issues['dynamic_or_external_http'] += 1
        return
    route = re.sub(r'/(?:\{\w*\}|:\w+)(?=/|$)', '/{}', route)
    yield dict(kind='http', line=line, role=role, method=method.upper(), route=route)


def literal(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value


def argument(call, key, index=0):
    if index < len(call.args):
        return call.args[index]
    return next((kw.value for kw in call.keywords if kw.arg == key), None)


def calls(tree):
    stack: list[tuple[ast.AST, ast.FunctionDef | ast.AsyncFunctionDef | None]] = [(tree, None)]
    while stack:
        node, owner = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owner = node
        if isinstance(node, ast.Call):
            yield node, owner
        stack.extend((child, owner) for child in ast.iter_child_nodes(node))


def python_items(body, issues):
    tree = parse_python(body, issues)
    if tree is None:
        return
    prefixes = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            func = node.value.func
            if getattr(func, 'id', getattr(func, 'attr', '')) == 'APIRouter':
                prefix = next((literal(k.value) for k in node.value.keywords if k.arg == 'prefix'), '')
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        prefixes[target.id] = prefix
    for node, owner in calls(tree):
        location = dict(owner=owner.name[:120], owner_line=owner.lineno) if owner else {}
        func = node.func
        receiver = getattr(getattr(func, 'value', None), 'id', '')
        method = getattr(func, 'attr', getattr(func, 'id', ''))
        if owner and node in owner.decorator_list and receiver and method in METHODS | {'route', 'api_route'}:
            path = literal(argument(node, 'path'))
            prefix = prefixes.get(receiver, '')
            methods = [method]
            if method in ('route', 'api_route'):
                verbs = next((k.value for k in node.keywords if k.arg == 'methods'), None)
                methods = ['get'] if verbs is None else [literal(v) for v in getattr(verbs, 'elts', ())]
            for verb in methods or [None]:
                for item in http('route', verb, prefix + path if prefix is not None and path else '',
                                 node.lineno, issues):
                    yield dict(item, handler=owner.name[:120], **location)
        elif receiver in CLIENTS and method in METHODS | {'request'}:
            url = argument(node, 'url', int(method == 'request'))
            if method == 'request':
                method = literal(argument(node, 'method'))
            value = literal(url)
            if isinstance(url, ast.JoinedStr):
                value = ''.join(str(v.value) if isinstance(v, ast.Constant) else '{}' for v in url.values)
            for item in http('client', method, value, node.lineno, issues):
                yield dict(item, **location)
        elif method in QUERIES:
            arg = argument(node, 'sql')
            for item in sql(literal(arg), getattr(arg, 'lineno', node.lineno), issues):
                yield dict(item, **location)


def js_string(node):
    if node.type == 'string':
        return name(node)[1:-1]
    if node.type == 'template_string':
        return re.sub(r'\$\{[^{}]+\}', '{}', name(node)[1:-1])


def fetch_method(args):
    if len(args) == 1:
        return 'get'
    if args[1].type != 'object':
        return None
    method = 'get'
    for pair in args[1].named_children:
        if pair.type != 'pair':
            return None
        if name(pair.child_by_field_name('key')).strip('"\'') == 'method':
            method = js_string(pair.child_by_field_name('value'))
    return method


@lru_cache(maxsize=2)
def js_grammar(ext):
    lang, _ = grammar(ext)
    return lang, ts.Query(lang, '(call_expression) @call')


def js_items(path, body, issues):
    lang, query = js_grammar('ts' if path.endswith('.ts') else 'tsx')
    root = ts.Parser(lang).parse(body.encode()).root_node
    if root.has_error:
        issues['partial_js'] += 1

    for node in ts.QueryCursor(query).captures(root).get('call', []):
        params = node.child_by_field_name('arguments')
        if node.has_error or not params:
            continue
        args = [x for x in params.named_children if x.type != 'comment']
        if not args:
            continue
        receiver, _, method = name(node.child_by_field_name('function')).rpartition('.')
        line = node.start_point.row + 1
        if method == 'fetch' and receiver in ('', 'window', 'globalThis'):
            yield from http('client', fetch_method(args), js_string(args[0]), line, issues)
        elif method in METHODS and receiver in CLIENTS | {'router', 'app'}:
            role = 'route' if receiver in ('router', 'app') else 'client'
            yield from http(role, method, js_string(args[0]), line, issues)
        elif method in ('query', 'execute'):
            dynamic = any(n.type == 'template_substitution' for n in args[0].named_children)
            yield from sql(None if dynamic else js_string(args[0]), args[0].start_point.row + 1, issues)


def key(item):
    if item['kind'] == 'sql':
        return 'sql', item['table']
    return 'http', item['method'], item['route']


def contracts(db, p, path='', offset=0) -> dict:
    if type(offset) is not int or not 0 <= offset < 2**31:
        raise ValueError('Неверное смещение')
    issues, groups, items = Counter(), defaultdict(list), []
    extensions = ('.py', '.sql', '.js', '.jsx', '.ts', '.tsx')
    for source, body in sources(db, p, path, extensions, issues):
        if source.endswith('.py'):
            rows = python_items(body, issues)
        elif source.endswith('.sql'):
            rows = sql(body, 1, issues)
        else:
            rows = js_items(source, body, issues)
        for row in rows:
            if len(items) >= 100_000:
                raise ValueError('Слишком много точек HTTP/SQL')
            items.append(dict(path=source, **row))
    items.sort(key=lambda i: (i['path'], i['line'], key(i), i['role']))
    for item in items:
        groups[key(item)].append(item)
    if path:
        items = [i for i in items if i['path'] == path]
    page = []
    for item in items[offset:offset + PAGE]:
        peers = [r for r in groups[key(item)] if r is not item and
                 (item['kind'] == 'sql' or r['role'] != item['role'])]
        related = [dict(path=r['path'], line=r['line'], role=r['role']) for r in peers[:3]]
        page.append(dict(item, related=related, related_count=len(peers)))
    edges = links(db, p, path, offset)
    more = edges['more'] or offset + PAGE < len(items)
    if path and not path.endswith(extensions):
        issues['unsupported_language'] += 1
    return dict(items=page, total=len(items), links=edges['edges'], reasons=dict(issues),
                next_offset=offset + PAGE if more else None,
                scope='Кандидаты по методу и пути HTTP или имени таблицы. Без исполнения и динамического SQL.',
                cross_project='Только явные связи файлов; recheck означает смену снимка')
