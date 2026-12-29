"""Извлечение статических кандидатов. Код из репозитория не исполняется."""
import posixpath as posix
import re
from functools import lru_cache

import tree_sitter as ts
import tree_sitter_python as python
import tree_sitter_typescript as typescript

GRAMMARS = {'py': python.language, 'ts': typescript.language_typescript,
            'tsx': typescript.language_tsx}
PY = '''
[(function_definition) (class_definition)] @definition
[(import_from_statement) (import_statement)] @binding
(call function: [(identifier) (attribute)] @call)
(argument_list [(attribute) (identifier)] @reference)
'''
TS = '''
[(function_declaration) (class_declaration) (method_definition)
 (interface_declaration) (type_alias_declaration)] @definition
(variable_declarator value: [(arrow_function) (function_expression)]) @definition
(import_specifier) @binding
(call_expression function: (identifier) @call)
(arguments (identifier) @reference)
'''


@lru_cache(maxsize=3)
def grammar(ext):
    lang = ts.Language(GRAMMARS[ext]())
    query = PY if ext == 'py' else TS
    if ext == 'tsx':
        query += '\n(jsx_opening_element name: (identifier) @jsx)\n(jsx_self_closing_element name: (identifier) @jsx)'
    return lang, ts.Query(lang, query)


def name(node):
    return node.text.decode('utf8','replace') if node else ''


def module_path(path, module):
    dots = len(module) - len(module.lstrip('.'))
    relative = module[dots:].replace('.', '/')
    if not dots:
        return relative
    return posix.normpath(posix.join(posix.dirname(path), '../'*(dots-1), relative))


def bindings(path, node):
    if node.type == 'import_specifier':
        parent = node.parent
        while parent and parent.type != 'import_statement':
            parent = parent.parent
        if not parent:
            return
        source = name(parent.child_by_field_name('source'))[1:-1]
        if source.startswith('.'):
            target = posix.normpath(posix.join(posix.dirname(path), source))
            symbol = name(node.child_by_field_name('name'))
            yield name(node.child_by_field_name('alias')) or symbol, target, symbol
        return
    base = name(node.child_by_field_name('module_name'))
    for item in node.children_by_field_name('name'):
        original = name(item.child_by_field_name('name')) or name(item)
        alias = name(item.child_by_field_name('alias')) or original
        if base:
            yield alias, module_path(path,base), original
        else:
            yield alias, module_path(path,original), ''


def parse(path, raw, unbound=None):
    ext = path.rsplit('.',1)[-1]
    lang, query = grammar(ext)
    root = ts.Parser(lang).parse(raw).root_node
    nodes = ts.QueryCursor(query).captures(root)
    defs = {}
    for node in nodes.get('definition',[]):
        symbol = name(node.child_by_field_name('name'))
        if re.fullmatch(r'[\w$]{1,120}',symbol):
            defs[node.id] = (symbol,node.start_point.row+1,node.end_point.row+1)

    def scope(node):
        parent = node.parent
        while parent:
            if parent.id in defs:
                yield parent.id
            parent = parent.parent
        yield 0

    imports = {}
    for node in nodes.get('binding',[]):
        for alias, target, original in bindings(path,node):
            imports[next(scope(node)),alias] = (target,original)
    local_symbols = {d[0] for d in defs.values()}
    refs = set()
    for kind in ('call','reference','jsx'):
        for node in nodes.get(kind,[]):
            value = name(node)
            if not re.fullmatch(r'[\w$.]{1,160}',value):
                continue
            scopes = list(scope(node))
            owner, first, _ = defs.get(scopes[0],('<module>',0,0))
            prefix, _, attr = value.rpartition('.')
            binding = next((imports[s,prefix or value] for s in scopes if (s,prefix or value) in imports),None)
            if binding:
                target, symbol = binding
                if prefix:
                    target = posix.join(target,symbol) if symbol else target
                    symbol = attr
                if ext == 'py':
                    target += '.py'
                else:
                    target = re.sub(r'\.js$', '',target)
            elif not prefix and value in local_symbols:
                target, symbol = path,value
            else:
                if kind=='call' and unbound is not None:
                    unbound.append((owner,node.start_point.row+1,value))
                continue
            if symbol:
                refs.add((owner,first,node.start_point.row+1,kind,target,symbol))
    return list(defs.values()), sorted(refs), root.has_error
