"""Best-effort AST extraction. No name matching across language boundaries."""

import re
from collections import defaultdict
from functools import lru_cache
from typing import Any
from cortex.universal.model import Analysis
from cortex.universal.registry import GRAMMARS

DEFS = set(
    """function_declaration function_definition function_item function_statement method_declaration
method_definition method singleton_method constructor_declaration local_function_statement
class_declaration class_definition class_specifier class class_item interface_declaration
struct_specifier struct_item struct_declaration type_spec trait_item enum_item enum_declaration
object_declaration module function function_signature procedure_declaration FnProto
function_definition_item subroutine module_declaration local_function function_clause""".split()
)
CALLS = set(
    """call_expression invocation_expression function_call call method_invocation
function_call_expression member_call_expression scoped_call_expression method_call_expression
command_call method_call""".split()
)
IDENT = {
    'identifier',
    'simple_identifier',
    'name',
    'field_identifier',
    'type_identifier',
    'IDENTIFIER',
    'constant',
    'variable_name',
    'property_identifier',
    'word',
}


@lru_cache(maxsize=32)
def parser(key):
    from tree_sitter_language_pack import get_parser

    if key not in GRAMMARS:
        raise ValueError('Unavailable grammar')
    return get_parser(key)


def identifier(node, invocation):
    candidate = None
    for key in (
        ('name', 'function', 'method', 'callee') if invocation else ('name', 'declarator', 'function')
    ):
        candidate = node.child_by_field_name(key)
        if candidate:
            break
    if not candidate:
        candidate = next((x for x in node.named_children[:8] if x.type in IDENT), None)
    for _ in range(6):
        if not candidate:
            return None
        if candidate.type in IDENT and candidate.end_byte - candidate.start_byte < 360:
            name = candidate.text.decode('utf8', 'replace')
            return name if re.fullmatch(r'[\w$]{1,120}', name) else None
        candidate = next(
            (
                c
                for k in ('declarator', 'field', 'name', 'attribute', 'property', 'function')
                if (c := candidate.child_by_field_name(k))
            ),
            None,
        )
    return None


_FUNCTIONS = {'function_declaration', 'function_expression', 'arrow_function', 'method_definition',
              'generator_function', 'generator_function_declaration'}


def _bindings(pattern):
    # Walk binding positions only: the right side of a default is not a declaration.
    todo = [pattern] if pattern else []
    while todo:
        part = todo.pop()
        if part.type in ('identifier', 'shorthand_property_identifier_pattern'):
            if part.end_byte - part.start_byte <= 480:
                yield part.text.decode('utf-8', 'replace')
        elif part.type in ('assignment_pattern', 'object_assignment_pattern', 'pair_pattern'):
            value = part.child_by_field_name('value' if part.type == 'pair_pattern' else 'left')
            if value:
                todo.append(value)
        elif part.type in ('array_pattern', 'object_pattern', 'rest_pattern', 'formal_parameters'):
            todo.extend(part.named_children)


def _js_scope(node, scopes, function, blocked):
    kind = node.type
    if kind in _FUNCTIONS or kind == 'program':
        function = node.id
    if kind in _FUNCTIONS or kind in ('program', 'statement_block', 'for_statement', 'for_in_statement',
                                      'catch_clause', 'switch_body', 'class', 'class_declaration'):
        scopes = (scopes + (node.id,))[-64:]
    if not scopes:
        return scopes, function
    if kind in _FUNCTIONS or kind == 'catch_clause':
        for field in ('parameter', 'parameters'):
            blocked[node.id].update(_bindings(node.child_by_field_name(field)))
    if kind in ('function_expression', 'generator_function', 'class', 'class_declaration'):
        blocked[node.id].update(_bindings(node.child_by_field_name('name')))
        if kind == 'class_declaration' and len(scopes) > 1:
            blocked[scopes[-2]].update(_bindings(node.child_by_field_name('name')))
    if kind == 'for_in_statement':
        scope = function if any(c.type == 'var' for c in node.children) else node.id
        blocked[scope].update(_bindings(node.child_by_field_name('left')))
    if kind == 'variable_declarator':
        value = node.child_by_field_name('value')
        if not value or value.type not in ('arrow_function', 'function_expression'):
            scope = function if node.parent.type == 'variable_declaration' else scopes[-1]
            blocked[scope].update(_bindings(node.child_by_field_name('name')))
    return scopes, function


def _local_calls(calls, declarations, blocked, out):
    # A shadowed call is not a reference to the outer function, even on a unique-name search.
    remove = set()
    for position, name, scopes in calls:
        if name not in declarations:
            continue
        for scope in reversed(scopes):
            if name in blocked.get(scope, ()):
                remove.add(position)
                break
            if scope in declarations[name]:
                out.local_calls.append(position - len(remove))
                break
    if remove:
        out.calls = [v for i, v in enumerate(out.calls) if i not in remove]


def extract(lang, raw):
    root = parser(lang).parse(raw).root_node
    out = Analysis(lang, 2)
    if root.has_error:
        out.issues.append('syntax_error')
    js = lang == 'javascript'
    blocked = defaultdict(set)
    declarations = {}
    direct = []
    todo: list[tuple[Any, tuple[str, int], tuple[int, ...], int]] = [(root, ('<module>', 0), (), 0)]
    visited = 0
    while todo:
        node, owner, scopes, function = todo.pop()
        visited += 1
        if (
            visited > 220000
            or len(out.definitions) + len(out.calls) >= 20000
            or node.named_child_count > 60000
        ):
            out.issues.append('ast_limit')
            break
        kind = node.type
        outer = scopes
        if js:
            scopes, function = _js_scope(node, scopes, function, blocked)
        if kind in DEFS or (
            kind == 'variable_declarator'
            and (val := node.child_by_field_name('value'))
            and val.type in {'arrow_function', 'function_expression'}
        ):
            name = identifier(node, False)
            if name:
                owner = (name, node.start_point.row + 1)
                out.definitions.append((*owner, node.end_point.row + 1))
                if js and outer:
                    parent = node.parent
                    if kind == 'variable_declarator' and parent and parent.type == 'lexical_declaration':
                        parent = parent.parent
                    elif kind != 'function_declaration':
                        parent = None
                    if parent and parent.type == 'export_statement':
                        parent = parent.parent
                    if parent and parent.id == outer[-1]:
                        declarations.setdefault(name, set()).add(parent.id)
        elif kind in CALLS:
            target = identifier(node, True)
            if target:
                callee = node.child_by_field_name('function') if js else None
                if callee and callee.type == 'identifier':
                    direct.append((len(out.calls), target, scopes))
                out.calls.append((*owner, node.start_point.row + 1, target))
        todo.extend((c, owner, scopes, function) for c in reversed(node.named_children))
    if js:
        _local_calls(direct, declarations, blocked, out)
    return out
