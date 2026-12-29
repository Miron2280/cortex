"""Read a projection of scip.proto without generated code or a protoc dependency."""

import re
from typing import Any

from google.protobuf import descriptor_pb2, descriptor_pool, json_format, message_factory
from google.protobuf.message import DecodeError

from cortex.universal.importers import (MAX_DOCUMENTS, MAX_RECORDS, bound_containers,
                                        identifier, issue, scoped, source_path)
from cortex.universal.model import Analysis, Fact


def _schema() -> Any:
    # Field numbers from the upstream SCIP schema (see docs/importers.md).
    # Unknown fields, including source, commands and documentation, aren't exported.
    schema = descriptor_pb2.FileDescriptorProto(name='index.proto', package='scip', syntax='proto3')
    field = descriptor_pb2.FieldDescriptorProto
    scalars = {'str': field.TYPE_STRING, 'int': field.TYPE_INT32, 'bool': field.TYPE_BOOL}

    def message(name, *fields):
        spec = schema.message_type.add(name=name)
        for number, key, kind in fields:
            repeated = kind.startswith('*')
            kind = kind.lstrip('*')
            item = spec.field.add(name=key, number=number, type=scalars.get(kind, field.TYPE_MESSAGE),
                                  label=field.LABEL_REPEATED if repeated else field.LABEL_OPTIONAL)
            if kind not in scalars:
                item.type_name = '.scip.' + kind
        return spec

    message('Index', (2, 'documents', '*Document'), (3, 'external_symbols', '*SymbolInformation'))
    message('Document', (1, 'relative_path', 'str'), (2, 'occurrences', '*Occurrence'),
            (3, 'symbols', '*SymbolInformation'), (4, 'language', 'str'))
    message('SymbolInformation', (1, 'symbol', 'str'), (4, 'relationships', '*Relationship'),
            (6, 'display_name', 'str'), (8, 'enclosing_symbol', 'str'))
    message('Relationship', (1, 'symbol', 'str'), (2, 'is_reference', 'bool'),
            (3, 'is_implementation', 'bool'), (4, 'is_type_definition', 'bool'), (5, 'is_definition', 'bool'))
    message('Single', (1, 'line', 'int'), (2, 'start_character', 'int'), (3, 'end_character', 'int'))
    message('Multi', (1, 'start_line', 'int'), (2, 'start_character', 'int'),
            (3, 'end_line', 'int'), (4, 'end_character', 'int'))
    occurrence = message('Occurrence', (1, 'range', '*int'), (2, 'symbol', 'str'), (3, 'symbol_roles', 'int'),
                         (7, 'enclosing_range', '*int'), (8, 'single_line_range', 'Single'),
                         (9, 'multi_line_range', 'Multi'), (10, 'single_line_enclosing_range', 'Single'),
                         (11, 'multi_line_enclosing_range', 'Multi'))
    for i, name in enumerate(('typed_range', 'typed_enclosing_range')):
        occurrence.oneof_decl.add(name=name)
        for item in occurrence.field[4 + 2 * i:6 + 2 * i]:
            item.oneof_index = i
    pool = descriptor_pool.DescriptorPool()
    pool.Add(schema)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName('scip.Index'))


_Index = _schema()
_RELATIONS = {'is_implementation': 'IMPLEMENTS', 'is_reference': 'RELATED_REFERENCE',
              'is_type_definition': 'HAS_TYPE', 'is_definition': 'DEFINED_BY'}
_DESCRIPTOR = re.compile(r'(?:^|[ ./#:\[(!])`?([\w$+\-]+)`?(?:\([\w$+\-]*\)\.|[.#/:!\])])?$')


def _range(occ, field='range'):
    typed = occ.WhichOneof('typed_' + field)
    if typed:
        pos = getattr(occ, typed)
        if typed.startswith('single'):
            first = last = pos.line
        else:
            first, last = pos.start_line, pos.end_line
        start, stop = pos.start_character, pos.end_character
    else:
        raw = getattr(occ, field)
        if len(raw) == 3:
            first, start, stop = raw
            last = first
        elif len(raw) == 4:
            first, start, last, stop = raw
        else:
            return None
    if min(first, start, last, stop) < 0 or (last, stop) < (first, start):
        return None
    return (first, start), (last, stop)


def _name(raw, display):
    if name := identifier(display):
        return name.rsplit('.', 1)[-1]
    if not raw.startswith('local ') and (match := _DESCRIPTOR.search(raw)):
        return identifier(match[1])
    return ''


def _document(doc, path, names):
    result = Analysis(identifier(doc.language).lower() or 'scip', 3)
    local = {s.symbol: s.display_name for s in doc.symbols if s.symbol.startswith('local ')}
    definitions = {}
    facts = {}

    def symbol(raw):
        if not raw or len(raw) > 4096 or not raw.isprintable():
            issue(result, 'invalid SCIP symbol')
            return '', ''
        is_local = raw.startswith('local ')
        name = _name(raw, (local if is_local else names).get(raw))
        identity = path + '\0' + raw if is_local else raw
        return name, 'symbol:' + scoped(name or ('local' if is_local else 'unnamed'), identity)

    def add(source, relation, target, line, status='VERIFIED'):
        if source and target:
            facts[Fact(source, relation, target, line, status, 'scip')] = None

    for occ in doc.occurrences:
        if not occ.symbol:  # syntax highlighting only
            continue
        pos = _range(occ)
        roles = occ.symbol_roles
        if not pos or roles < 0:
            issue(result, 'invalid SCIP range or roles')
            continue
        name, target = symbol(occ.symbol)
        if not target:
            continue
        line = pos[0][0] + 1
        if roles & 64:
            add('@file', 'DECLARES', target, line, 'DECLARED')
        elif roles & 1:
            definitions.setdefault(target, line)
            add('@file', 'DEFINES', target, line)
            extent = _range(occ, 'enclosing_range')
            if not extent or not (extent[0] <= pos[0] and extent[1] >= pos[1]):
                extent = pos
            first, (last, col) = extent
            if name:
                result.definitions.append((name, first[0] + 1, max(line, last + int(col > 0))))
        else:
            add('@file', 'REFERENCES', target, line)
        for mask, relation in ((2, 'IMPORTS'), (4, 'WRITES'), (8, 'READS')):
            if roles & mask:
                add('@file', relation, target, line)

    for info in doc.symbols:
        _, key = symbol(info.symbol)
        if not key:
            continue
        line = definitions.get(key, 1)
        if key not in definitions:
            add('@file', 'DECLARES', key, line, 'DECLARED')
        if info.enclosing_symbol:
            add(symbol(info.enclosing_symbol)[1], 'CONTAINS', key, line)
        for edge in info.relationships:
            _, target = symbol(edge.symbol)
            for flag, relation in _RELATIONS.items():
                if getattr(edge, flag):
                    add(key, relation, target, line)
    result.facts = list(facts)
    result.definitions = list(dict.fromkeys(result.definitions))
    return result


def parse(data: bytes) -> dict[str, Analysis]:
    index = _Index()
    is_json = data.lstrip().startswith(b'{')
    bound_containers(data, binary=not is_json)
    try:
        if is_json:
            # A binary metadata tag (0x0a) followed by a length of 123 also
            # looks like whitespace and '{'. Fall back to the wire decoder.
            try:
                json_format.Parse(data.decode('utf-8'), index, ignore_unknown_fields=True, max_recursion_depth=12)
            except (json_format.ParseError, UnicodeError):
                bound_containers(data, binary=True)
                index.ParseFromString(data)
        else:
            index.ParseFromString(data)
    except (DecodeError, json_format.Error):
        raise ValueError('invalid SCIP index') from None
    if not 0 < len(index.documents) <= MAX_DOCUMENTS:
        raise ValueError('invalid SCIP document count')
    budget = MAX_RECORDS - len(index.external_symbols)
    if budget < 0:
        raise ValueError('too many external symbols')
    names = {s.symbol: s.display_name for s in index.external_symbols if s.display_name}
    docs = {}
    for doc in index.documents:
        path = source_path(doc.relative_path)
        if path in docs:
            raise ValueError('duplicate SCIP document')
        docs[path] = doc
        budget -= len(doc.symbols) + len(doc.occurrences)
        if budget < 0:
            raise ValueError('too many SCIP records')
        for info in doc.symbols:
            budget -= len(info.relationships)
            if budget < 0:
                raise ValueError('too many SCIP relationships')
            if info.display_name and not info.symbol.startswith('local '):
                names[info.symbol] = info.display_name
    return {path: _document(doc, path, names) for path, doc in docs.items()}
