"""Offline 1C provider: BSL syntax, static data access and Designer XML."""
import re
from itertools import count
from xml.etree.ElementTree import Element, ParseError, TreeBuilder
from xml.parsers.expat import XMLParserType

from defusedxml.ElementTree import DefusedXMLParser
from defusedxml.common import DefusedXmlException
from tree_sitter import Node, Parser
import tree_sitter_bsl

from cortex.universal.model import Analysis, Fact


_MAX_BYTES = 1_000_000
_MAX_RESULTS = 10_000
_NAME = re.compile(r'[A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё_0-9]{0,127}')
_UUID = re.compile(r'[\da-fA-F]{8}(?:-[\da-fA-F]{4}){3}-[\da-fA-F]{12}', re.ASCII)

# XML and query names are singular, BSL managers are plural.
_TYPES = {
    'Document': ('document', 'Документ', 'Документы'),
    'Catalog': ('catalog', 'Справочник', 'Справочники'),
    'InformationRegister': ('register', 'РегистрСведений', 'РегистрыСведений'),
    'AccumulationRegister': ('register', 'РегистрНакопления', 'РегистрыНакопления'),
    'AccountingRegister': ('register', 'РегистрБухгалтерии', 'РегистрыБухгалтерии'),
    'CalculationRegister': ('register', 'РегистрРасчета', 'РегистрыРасчета'),
    'Constant': ('constant', 'Константа', 'Константы'),
    'Enum': ('enum', 'Перечисление', 'Перечисления'),
    'BusinessProcess': ('process', 'БизнесПроцесс', 'БизнесПроцессы'),
    'Task': ('task', 'Задача', 'Задачи'),
}
_TABLES = {s.casefold(): kind for en, (kind, ru, _) in _TYPES.items() for s in (en, ru)}


def _plural(name: str) -> str:
    return name + ('es' if name.endswith('ss') else 's')


_MANAGERS = {s.casefold(): kind for en, (kind, _, ru) in _TYPES.items()
             for s in (_plural(en), ru)}
_MOVEMENTS = {'движения', 'registerrecords', 'records'}
_OBJECTS = {name: data[0] for name, data in _TYPES.items()} | {
    'CommonModule': 'module', 'CommonForm': 'form', 'Form': 'form',
    'EventSubscription': 'subscription', 'ScheduledJob': 'job',
    'Configuration': 'configuration', 'Report': 'report', 'DataProcessor': 'processor',
}
_FOLDERS = {_plural(name).lower(): kind for name, kind in _OBJECTS.items()}


class _Limit(Exception):
    pass


def _check_size(a: Analysis) -> None:
    if len(a.facts) + len(a.calls) + len(a.definitions) >= _MAX_RESULTS:
        raise _Limit


def _fact(a: Analysis, source: str, relation: str, target: str, line: int,
          analyzer: str = 'tree-sitter-bsl', status: str = 'INFERRED') -> None:
    _check_size(a)
    a.facts.append(Fact(source, relation, target, line, status, analyzer))
    a.level = 4


def _location(path: str) -> tuple[str, str]:
    """Use only validated object names from standard dump paths, never read the path."""
    parts = path.replace('\\', '/').split('/')
    owner = form = ''
    for folder, part in zip(parts, parts[1:]):
        kind = _FOLDERS.get(folder.lower())
        name = part[:-4] if part.lower().endswith('.xml') else part
        if kind and _NAME.fullmatch(name):
            if kind == 'form':
                form = name
            else:
                owner = f'{kind}:{name}'
    return owner, form


# SDBL is not part of the BSL grammar. Tokenize only SELECT literals from string nodes.
_TOKEN = re.compile(r'//[^\n]*|"(?:[^"]|"")*+"?|\n|\w+|[^\s|]')
_FROM = {'из', 'from', 'соединение', 'join'}
_END_FROM = {'где', 'where', 'по', 'on', 'сгруппировать', 'group', 'упорядочить',
             'order', 'объединить', 'union', 'итоги', 'totals', 'имеющие', 'having'}


def _sdbl(a: Analysis, source: str, literal: str, line: int) -> None:
    depth = 0
    sources = set()
    temporaries = {}
    state = 'start'
    kind = ''
    for match in _TOKEN.finditer(literal[1:-1].replace('""', '"')):
        token = match[0]
        if token.startswith('//'):
            continue
        if token == '\n' or token.startswith('"'):
            line += token.count('\n')
            if token != '\n':
                if state == 'start':
                    return
                state = ''
            continue
        word = token.casefold().replace('ё', 'е')
        if state == 'start' and word not in ('выбрать', 'select'):
            return
        if token == '(':
            depth += 1
        elif token == ')':
            sources.discard(depth)
            depth = max(0, depth - 1)
        elif token == ';':
            sources.clear()
            state = 'start'
            continue
        elif word in _FROM or (token == ',' and depth in sources):
            sources.add(depth)
            state = 'source'
            continue
        elif word in _END_FROM:
            sources.discard(depth)
        elif word in ('поместить', 'into'):
            state = 'into'
            continue
        elif state == 'into' and _NAME.fullmatch(token):
            temporaries[word] = f'temp:{token}'
            _fact(a, source, 'WRITES', temporaries[word], line, 'sdbl')
        elif state == 'source' and word in _TABLES:
            kind = _TABLES[word]
            state = 'dot'
            continue
        elif state == 'source' and word in temporaries:
            _fact(a, source, 'READS', temporaries[word], line, 'sdbl')
        elif state == 'dot' and token == '.':
            state = 'name'
            continue
        elif state == 'name' and _NAME.fullmatch(token):
            _fact(a, source, 'READS', f'{kind}:{token}', line, 'sdbl')
        state = ''


_FACTORIES = set('''создатьдокумент createdocument создатьэлемент createitem создатьгруппу creategroup
    создатьнаборзаписей createrecordset создатьменеджерзаписи createrecordmanager'''.split())
_REFS = set('''получитьобъект getobject получитьссылку getref findbynumber
    найтипономеру найтипокоду findbycode найтипонаименованию findbydescription
    найтипореквизиту findbyattribute'''.split())
_READS = _REFS | set('''выбрать select выбратьиерархически selecthierarchically прочитать read
    получить get получитьпоследнее getlast получитьпервое getfirst срезпоследних slicelast
    срезпервых slicefirst остатки balance обороты turnovers остаткииобороты balanceandturnovers'''.split())
_WRITES = {'записать', 'write', 'удалить', 'delete', 'установить', 'set',
           'установитьпометкуудаления', 'setdeletionmark'}
_BRANCH_END = {'ELSE_KEYWORD', 'ELSIF_KEYWORD', 'ENDIF_KEYWORD', 'ENDDO_KEYWORD',
               'EXCEPT_KEYWORD', 'ENDTRY_KEYWORD', 'preprocessor', 'goto_statement', 'label_statement'}


def _text(data: bytes, node: Node) -> str:
    return data[node.start_byte:node.end_byte].decode('utf-8')


def _name(data: bytes, node: Node | None) -> str:
    if node is None or node.end_byte - node.start_byte > 256:
        return ''
    value = _text(data, node)
    return value if _NAME.fullmatch(value) else ''


def _access(data: bytes, node: Node, aliases: dict[str, str]) -> tuple[str, list[Node], bool]:
    """Flatten only the receiver chain; never infer a receiver from arguments or an index."""
    parts = []
    while node.type in ('access', 'call_expression', 'property_access'):
        children = [c for c in node.named_children if c.type != 'line_comment']
        if not children or len(children) > 2 or len(parts) >= 32:
            return '', [], False
        if len(children) == 2:
            parts.append(children[1])
        node = children[0]
    if node.type != 'identifier':
        return '', [], False
    base = _name(data, node).casefold()
    movement = base in _MOVEMENTS
    kind = 'register' if movement else _MANAGERS.get(base.replace('ё', 'е'))
    if kind and parts and parts[-1].type == 'property':
        name = _name(data, parts.pop())
        target = f'{kind}:{name}' if name else ''
    else:
        target = aliases.get(base, '')
    return target, list(reversed(parts)), movement


def _access_facts(a: Analysis, data: bytes, node: Node, source: str, aliases: dict[str, str]) -> str:
    target, parts, movement = _access(data, node, aliases)
    if not target:
        return ''
    alias = target
    emitted = set()
    for part in parts:
        if part.type != 'method_call':
            alias = ''
            break
        method = _name(data, part.child_by_field_name('name')).casefold()
        if method in _WRITES or (movement and method in ('добавить', 'add')):
            relation = 'WRITES'
        elif method in _READS:
            relation = 'READS'
        elif method in _FACTORIES:
            continue
        else:
            alias = ''
            break
        line = part.start_point.row + 1
        if (relation, line) not in emitted:
            _fact(a, source, relation, target, line)
            emitted.add((relation, line))
        if method not in _REFS:
            alias = ''
            break
    if not emitted:
        _fact(a, source, 'REFERENCES', target, node.start_point.row + 1)
    return alias


def _body(a: Analysis, data: bytes, root: Node, owner: str, start: int, aliases: dict[str, str]) -> None:
    source = f'symbol:{owner}' if owner != '@file' else owner
    # An assignment takes effect only after visiting its RHS (including nested calls).
    stack = [(root, False)]
    pending = None
    while stack:
        node, leaving = stack.pop()
        kind = node.type
        if leaving:
            if pending:
                name, _, target = pending
                if target:
                    aliases[name] = target
                else:
                    aliases.pop(name, None)
            pending = None
            continue
        if node.is_error or kind in _BRANCH_END:
            aliases.clear()
            continue
        if kind in ('line_comment', 'parameters'):
            continue
        if kind == 'assignment_statement':
            left = node.child_by_field_name('left')
            right = node.child_by_field_name('right')
            if left and right and left.type == 'identifier':
                name = _name(data, left).casefold()
                rhs = right.named_child(0) if right.named_child_count == 1 else None
                if name and rhs and not right.has_error:
                    value = aliases.get(_name(data, rhs).casefold(), '') if rhs.type == 'identifier' else ''
                    pending = (name, rhs, value)
                    stack.append((node, True))
                else:
                    aliases.pop(name, None)
            elif left and right and _name(data, right).casefold() in ('истина', 'true'):
                target, parts, movement = _access(data, left, aliases)
                if (target and movement and len(parts) == 1
                        and _name(data, parts[0]).casefold() in ('записывать', 'write')):
                    _fact(a, source, 'WRITES', target, left.start_point.row + 1)
                    continue
        elif kind in ('call_expression', 'property_access') and not node.has_error:
            target = _access_facts(a, data, node, source, aliases)
            if pending and node == pending[1]:
                pending = (pending[0], node, target)
        elif kind == 'method_call' and not node.has_error:
            name = _name(data, node.child_by_field_name('name'))
            if name:
                _check_size(a)
                a.calls.append((owner, start, node.start_point.row + 1, name))
        elif kind == 'string' and not node.has_error:
            _sdbl(a, source, _text(data, node), node.start_point.row + 1)
            continue
        stack.extend((child, False) for child in reversed(node.named_children))


def _bsl(a: Analysis, path: str, text: str) -> None:
    data = text.encode('utf-8')
    # Grammar 0.1.6 omits ё from identifiers. Preserve byte offsets and read names from data.
    parsed = text.replace('Ё', 'Е').replace('ё', 'е').encode('utf-8')
    checks = count()
    tree = Parser(tree_sitter_bsl.Language()).parse(
        lambda offset, point: parsed[offset:offset + 8192],
        progress_callback=lambda offset, error: next(checks) > 40_000,
    )
    if tree is None or tree.root_node.descendant_count > 300_000:
        raise _Limit
    a.level = 2
    root = tree.root_node
    if root.has_error:
        a.issues.append('BSL: неполный синтаксический разбор')
    container, form = _location(path)
    if form:
        container = _form_id(container, form)
    if container:
        _fact(a, '@file', 'BELONGS_TO', container, 1)
    annotations = []
    aliases = {}
    error_line = -1
    for node in root.named_children:
        if node.type == 'line_comment':
            continue
        if node.type == 'preprocessor' and not node.has_error:
            children = node.named_children
            if children and children[0].type == 'annotation':
                annotations.append(node)
                continue
        if node.type in ('procedure_definition', 'function_definition'):
            name = _name(data, node.child_by_field_name('name'))
            start = node.start_point.row + 1
            if name:
                _check_size(a)
                a.definitions.append((name, start, node.end_point.row + 1))
                source = f'symbol:{name}'
                for directive in annotations:
                    line = directive.start_point.row + 1
                    label = _text(data, directive.named_child(0))[1:]
                    _fact(a, source, 'ANNOTATED_WITH', f'annotation:{label}', line, status='DECLARED')
                    for arg in directive.named_children:
                        if arg.type == 'string' and _NAME.fullmatch(target := _text(data, arg)[1:-1]):
                            _fact(a, source, 'EXTENDS', f'symbol:{target}', line, status='DECLARED')
                if node.child_by_field_name('export'):
                    _fact(a, container or '@file', 'EXPORTS', source, start, status='DECLARED')
                _body(a, data, node, name, start, {})
        elif node.is_error:
            error_line = node.end_point.row
            aliases.clear()
        elif node.start_point.row != error_line:
            _body(a, data, node, '@file', 1, aliases)
        annotations.clear()


# Designer XML. Only explicit metadata properties and form bindings become graph IDs.
_MD_NS = re.compile(r'https?://v8\.1c\.ru/8\.\d+/(?:MDClasses|xcf/logform)')
_XML_HINT = re.compile(r'<(?:[\w.-]+:)?MetaDataObject\b|https?://v8\.1c\.ru/8\.\d+/(?:MDClasses|xcf/logform)')
_FIELDS = {'Attribute', 'Dimension', 'Resource', 'Column'}
_LINKS = {'Source': 'SUBSCRIBES_TO', 'Type': 'REFERENCES',
          'RegisterRecords': 'RECORDS_IN', 'Recorders': 'RECORDED_BY'}


class _LocatedTree(TreeBuilder):
    """Bound the XML tree during parsing, recording opening-tag lines from Expat."""
    def __init__(self):
        super().__init__()
        self.lines = {}
        self.depth = 0
        self.expat: XMLParserType | None = None

    def start(self, tag, attrs):
        self.depth += 1
        if self.depth > 96 or len(self.lines) >= 30_000 or len(attrs) > 128 or len(tag) > 512:
            raise _Limit
        node = super().start(tag, attrs)
        assert self.expat is not None
        self.lines[node] = self.expat.CurrentLineNumber
        return node

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)

    def start_ns(self, prefix, uri):
        if len(uri) > 512:
            raise _Limit


def _tag(node: Element) -> str:
    return node.tag.rsplit('}', 1)[-1]


def _child(node: Element, name: str) -> Element | None:
    return next((child for child in node if _tag(child) == name), None)


def _value(node: Element | None) -> str:
    return (node.text or '').strip() if node is not None else ''


def _object_name(node: Element) -> str:
    props = _child(node, 'Properties')
    name = _value(_child(props, 'Name')) if props is not None else node.get('name') or _value(node)
    return name if _NAME.fullmatch(name) else ''


def _form_id(owner: str, name: str) -> str:
    return f'form:{owner.partition(":")[2]}.{name}' if owner else f'form:{name}'


def _reference(value: str) -> str:
    if len(value) > 512:
        return ''
    parts = value.removeprefix('cfg:').split('.')
    if len(parts) < 2 or not all(_NAME.fullmatch(p) for p in parts):
        return ''
    kind = _OBJECTS.get(re.sub(r'(?:RecordSet|RecordManager|Ref|Object|Manager)$', '', parts[0]))
    if not kind:
        return ''
    if len(parts) == 2:
        return f'{kind}:{parts[1]}'
    if len(parts) == 4 and parts[2] == 'Form':
        return f'form:{parts[1]}.{parts[3]}'
    return ''


def _metadata(a: Analysis, path: str, root: Element, lines: dict[Element, int]) -> None:
    def emit(source, relation, target, node, status='DECLARED'):
        if target:
            _fact(a, source, relation, target, lines[node], 'metadata:1c', status)

    def handler(source, node):
        value = _value(node)
        if len(value) > 384:
            return
        parts = value.removeprefix('CommonModule.').split('.')
        if len(parts) in (1, 2) and all(_NAME.fullmatch(p) for p in parts):
            if len(parts) == 2:
                emit(source, 'USES', 'module:' + parts[0], node)
            emit(source, 'CALLS', 'symbol:' + parts[-1], node)

    def properties(source, node):
        uuid = node.get('uuid', '')
        if _UUID.fullmatch(uuid):
            emit(source, 'HAS_UUID', 'uuid:' + uuid.lower(), node)
        props = _child(node, 'Properties')
        if props is None:
            props = node
        for prop in props:
            tag, value = _tag(prop), _value(prop)
            if tag == 'ExtendedConfigurationObject':
                ref = 'uuid:' + value.lower() if _UUID.fullmatch(value) else _reference(value)
                emit(source, 'EXTENDS', ref, prop)
            elif tag == 'ObjectBelonging' and value == 'Adopted':
                emit('@file', 'EXTENDS', source, prop)
            elif tag in ('Handler', 'MethodName'):
                handler(source, prop)
            elif tag == 'Event' and _NAME.fullmatch(value):
                emit(source, 'ON', 'event:' + value, prop)
            elif tag in _LINKS:
                for item in prop.iter():
                    if item is prop or _tag(item) in ('Type', 'Item', 'Link', 'ExtendValue'):
                        emit(source, _LINKS[tag], _reference(_value(item)), item)
            elif tag.startswith('Default') and tag.endswith('Form'):
                emit(source, 'HAS_FORM', _reference(value), prop)

    def children(source, parent):
        for child in parent:
            tag = _tag(child)
            name = _object_name(child)
            if not name:
                continue
            if tag in _FIELDS or tag == 'TabularSection':
                section = tag == 'TabularSection'
                kind = 'section' if section else 'field'
                prefix = source.partition(':')[2]
                target = f'{kind}:{prefix}.{name}' if prefix else f'{kind}:{name}'
                if len(target) > 400:
                    raise _Limit
                emit(source, 'HAS_SECTION' if section else 'HAS_FIELD', target, child)
                properties(target, child)
                for group in child:
                    if _tag(group) in ('ChildObjects', 'Columns'):
                        children(target, group)
            elif tag in _OBJECTS:
                if tag == 'Form':
                    target = _form_id(source, name)
                    emit(source, 'HAS_FORM', target, child)
                else:
                    target = f'{_OBJECTS[tag]}:{name}'
                    emit(source, 'CONTAINS', target, child)
                properties(target, child)

    owner, form = _location(path)
    nodes = root if _tag(root) == 'MetaDataObject' else [root]
    for node in nodes:
        tag = _tag(node)
        if tag not in _OBJECTS:
            continue
        name = _object_name(node)
        if tag == 'Form' and _child(node, 'Properties') is None:
            name = name or form
            source = _form_id(owner, name) if name else '@file'
            if name:
                emit('@file', 'BELONGS_TO', source, node, 'INFERRED')
            for item in node.iter():
                if _tag(item) in ('Event', 'Action'):
                    handler(source, item)
                elif _tag(item) == 'Attributes':
                    children(source, item)
            continue
        if not name:
            if not a.issues:
                a.issues.append('1C XML: нет корректного имени объекта')
            continue
        source = _form_id(owner, name) if tag == 'Form' else f'{_OBJECTS[tag]}:{name}'
        emit('@file', 'DEFINES', source, node)
        if tag == 'Form' and owner:
            emit(owner, 'HAS_FORM', source, node, 'INFERRED')
        properties(source, node)
        group = _child(node, 'ChildObjects')
        if group is not None:
            children(source, group)


def _xml(a: Analysis, path: str, text: str) -> Analysis | None:
    target = _LocatedTree()
    parser = DefusedXMLParser(target=target, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    target.expat = parser.parser
    try:
        parser.feed(text)
        root = parser.close()
    finally:
        target.expat = None
    ns, _, tag = root.tag.partition('}')
    if not tag:
        tag, ns = ns, ''
    if ns and not _MD_NS.fullmatch(ns[1:]):
        return None
    if tag == 'MetaDataObject':
        if not ns and not any(_tag(c) in _OBJECTS and _child(c, 'Properties') is not None for c in root):
            return None
    elif tag not in _OBJECTS or not ns:
        return None
    a.level = 4
    _metadata(a, path, root, target.lines)
    return a


def analyze(path: str, text: str) -> Analysis | None:
    """Analyze in-memory BSL/OneScript or 1C XML; never open files or evaluate input."""
    ext = path[-4:].lower()
    xml = ext == '.xml'
    if not xml and not ext.endswith(('.bsl', '.os')):
        return None
    if xml and not _XML_HINT.search(text, 0, _MAX_BYTES):
        return None
    a = Analysis('1c-xml' if xml else 'bsl')
    try:
        if len(text) > _MAX_BYTES or len(text.encode('utf-8')) > _MAX_BYTES or len(path) > 2048:
            raise _Limit
        text = text.removeprefix('\ufeff').replace('\r\n', '\n').replace('\r', '\n')
        if xml:
            return _xml(a, path, text)
        _bsl(a, path, text)
    except _Limit:
        a.issues.append('1C: превышен лимит размера или сложности')
    except (DefusedXmlException, ParseError, UnicodeError, LookupError, ValueError):
        a.issues.append('1C XML: некорректный или запрещённый XML' if xml else 'BSL: разбор прерван')
    return a
