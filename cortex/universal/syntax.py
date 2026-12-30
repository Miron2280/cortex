"""Best-effort AST extraction. No name matching across language boundaries."""

import re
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


def _local_calls(calls, declarations):
    # This is a lexical candidate, not runtime dispatch. Never bind a member by its last name.
    for position, name, scopes in calls:
        if name in declarations and not declarations[name].isdisjoint(scopes):
            yield position


def extract(lang, raw):
    root = parser(lang).parse(raw).root_node
    out = Analysis(lang, 2)
    if root.has_error:
        out.issues.append('syntax_error')
    js = lang == 'javascript'
    declarations = {}
    direct = []
    todo: list[tuple[Any, tuple[str, int], tuple[int, ...]]] = [(root, ('<module>', 0), ())]
    visited = 0
    while todo:
        node, owner, scopes = todo.pop()
        visited += 1
        if (
            visited > 220000
            or len(out.definitions) + len(out.calls) >= 20000
            or node.named_child_count > 60000
        ):
            out.issues.append('ast_limit')
            break
        kind = node.type
        if js and kind in ('program', 'statement_block'):
            scopes = (scopes + (node.id,))[-64:]
        if kind in DEFS or (
            kind == 'variable_declarator'
            and (val := node.child_by_field_name('value'))
            and val.type in {'arrow_function', 'function_expression'}
        ):
            name = identifier(node, False)
            if name:
                owner = (name, node.start_point.row + 1)
                out.definitions.append((*owner, node.end_point.row + 1))
                if js and scopes:
                    parent = node.parent
                    if kind == 'variable_declarator' and parent and parent.type == 'lexical_declaration':
                        parent = parent.parent
                    elif kind != 'function_declaration':
                        parent = None
                    if parent and parent.type == 'export_statement':
                        parent = parent.parent
                    if parent and parent.id == scopes[-1]:
                        declarations.setdefault(name, set()).add(parent.id)
        elif kind in CALLS:
            target = identifier(node, True)
            if target:
                callee = node.child_by_field_name('function') if js else None
                if callee and callee.type == 'identifier':
                    direct.append((len(out.calls), target, scopes))
                out.calls.append((*owner, node.start_point.row + 1, target))
        todo.extend((c, owner, scopes) for c in reversed(node.named_children))
    if js:
        out.local_calls.extend(_local_calls(direct, declarations))
    return out
