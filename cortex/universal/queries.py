"""Bounded SQLGlot extraction. No execution, catalog, template engine or optimizer."""
import re
from typing import TYPE_CHECKING

from sqlglot import Dialect, Token, TokenType, exp
from sqlglot.dialects.clickhouse import ClickHouse
from sqlglot.dialects.postgres import Postgres
from sqlglot.errors import SqlglotError

if TYPE_CHECKING:
    from cortex.universal.domain import _Output


_CH = re.compile(r'\b(?:PREWHERE|FINAL|MergeTree|ClickHouse|GLOBAL\s+JOIN|ON\s+CLUSTER|'
                 r'ALTER\s+TABLE\s+[\w.-]+\s+UPDATE)\b|ENGINE\s*=|`', re.I)
_PART = re.compile(r'[\w][\w$-]{0,127}')
_DML = (exp.Insert, exp.Update, exp.Delete, exp.Merge)


class _Quiet:
    # SQLGlot normally logs a fragment of the input on fallback to Command.
    def _warn_unsupported(self):
        pass


class _DefaultParser(_Quiet, Dialect.parser_class):
    pass


class _ClickHouseParser(_Quiet, ClickHouse.parser_class):
    pass


class _PostgresParser(_Quiet, Postgres.parser_class):
    pass


def _templates(tokens, sql):
    """Replace only tokenized, literal dbt calls. Never match comments or strings."""
    result, refs = [], {}
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token.token_type != TokenType.L_BRACE or not sql.startswith(('{{', '{%', '{#'), token.start):
            result.append(token)
            i += 1
            continue
        j = i + 2
        while j < len(tokens) and not (tokens[j].token_type == TokenType.R_BRACE
                                      and sql.startswith('}}', tokens[j].start)):
            j += 1
        if j + 1 >= len(tokens) or not sql.startswith('{{', token.start):
            raise ValueError('unsupported template')
        body = tokens[i + 2:j]
        if len(body) < 3 or body[1].text != '(' or body[-1].text != ')':
            raise ValueError('unsupported template')
        func = body[0].text
        if func != 'config':
            args = body[2:-1]
            if (len(args) not in (1, 3) or (len(args) == 3 and args[1].text != ',')
                    or not all(a.token_type == TokenType.STRING and _PART.fullmatch(a.text)
                               for a in args[::2])
                    or not (func == 'ref' or (func == 'source' and len(args) == 3))):
                raise ValueError('nonliteral template')
            kind = 'dbt_model' if func == 'ref' else 'dbt_source'
            refs[token.start] = kind + ':' + '.'.join(a.text for a in args[::2])
            result.append(Token(TokenType.VAR, '__dbt_ref', token.line, token.col,
                                token.start, tokens[j + 1].end))
        i = j + 2
    return result, refs


def _mutation(tokens):
    """Normalize the narrow ClickHouse ALTER TABLE [db.]t UPDATE ... WHERE form.

    The pinned parser returns an opaque Command for this syntax. Retain token source
    locations and require SQLGlot to parse the whole normalized UPDATE statement.
    """
    if len(tokens) < 8 or [t.token_type for t in tokens[:2]] != [TokenType.ALTER, TokenType.TABLE]:
        return tokens
    names = ClickHouse.parser_class.ID_VAR_TOKENS
    if tokens[2].token_type not in names:
        return tokens
    i = 3
    if tokens[i].token_type == TokenType.DOT and tokens[i + 1].token_type in names:
        i += 2
    if tokens[i].token_type != TokenType.UPDATE or not any(t.token_type == TokenType.WHERE for t in tokens[i:]):
        return tokens

    def keyword(kind, t):
        return Token(kind, kind.name, t.line, t.col, t.start, t.end)

    return [keyword(TokenType.UPDATE, tokens[0]), *tokens[2:i], keyword(TokenType.SET, tokens[i]), *tokens[i + 1:]]


def _parse(sql, clickhouse):
    dialect, cls = Dialect(), _DefaultParser
    if clickhouse:
        dialect, cls = ClickHouse(), _ClickHouseParser
    elif '%s' in sql or '%(' in sql:
        dialect, cls = Postgres(), _PostgresParser
    tokens = dialect.tokenize(sql)
    if len(tokens) > 10_000 or sum(t.token_type == TokenType.SEMICOLON for t in tokens) > 128:
        raise OverflowError
    refs = {}
    if '{{' in sql or '{%' in sql or '{#' in sql:
        tokens, refs = _templates(tokens, sql)
    if clickhouse:
        normalized = []
        start = 0
        for i, t in enumerate(tokens):
            if t.token_type == TokenType.SEMICOLON:
                normalized.extend(_mutation(tokens[start:i]))
                normalized.append(t)
                start = i + 1
        normalized.extend(_mutation(tokens[start:]))
        tokens = normalized
    parser = cls(dialect=dialect, max_nodes=10_000, error_message_context=0)
    return parser.parse(tokens, sql), refs


def _cte(table):
    """Check only visible aliases, not every CTE of the file or a sibling subquery."""
    if table.db or table.catalog:
        return False
    current = table
    enclosing = None
    for _ in range(128):
        if isinstance(current, exp.CTE):
            enclosing = current
        current = current.parent
        if current is None:
            return False
        group = current.args.get('with_')
        if not group:
            continue
        for item in group.expressions:
            if enclosing is item and not group.args.get('recursive'):
                break
            if item.alias.casefold() == table.name.casefold():
                return True
    raise OverflowError


def _name(table, refs):
    if not isinstance(table, exp.Table) or not isinstance(table.this, exp.Identifier):
        return None
    ref = refs.get(table.this.meta.get('start'))
    if ref:
        return ref if not (table.db or table.catalog) else None
    parts = table.parts
    if not all(isinstance(p, exp.Identifier) and _PART.fullmatch(p.name)
               and p.meta.get('start') not in refs for p in parts):
        return None
    return 'table:' + '.'.join(p.name for p in parts)


def _statement(out, root, refs, owner, start, embedded, model, analyzer, views):
    def emit(source, relation, target, table, status='INFERRED'):
        line = start + table.this.meta.get('line', 1) - 1
        out.add(source, relation, target, line, analyzer, 'INFERRED' if embedded else status,
                'embedded' if embedded else '')

    if isinstance(root, exp.Command):
        views.clear()
        out.issue('sql:unsupported')
        return
    if isinstance(root, (exp.Use, exp.Set)):
        views.clear()
        return
    if isinstance(root, exp.TruncateTable) and not root.args.get('is_database'):
        for table in root.expressions:
            if name := _name(table, refs):
                emit(owner, 'WRITES', name, table)
        return
    if not isinstance(root, (exp.Query, exp.Create, exp.Alter, exp.Drop, *_DML)):
        return
    if isinstance(root, (exp.Create, exp.Alter, exp.Drop)) and root.args.get('kind') not in ('TABLE', 'VIEW'):
        return
    if isinstance(root, exp.Drop):
        for table in root.args.get('tables') or ():
            if name := _name(table, refs):
                views.pop(name, None)
                if root.args.get('kind') == 'VIEW':
                    name = 'view:' + name.partition(':')[2]
                emit(owner, 'DROPS', name, table)
        return
    if isinstance(root, exp.Delete) and root.args.get('tables'):
        out.issue('sql:multi-target')
        return
    if any(n is not root and isinstance(n.this, exp.Table) for n in root.find_all(*_DML)):
        out.issue('sql:nested-dml')
        return

    destination = None
    if isinstance(root, exp.Query):
        into = root.args.get('into')
        destination = into.this if into else None
    else:
        destination = root.this
        if isinstance(destination, exp.Schema):
            destination = destination.this
    target = _name(destination, refs)
    if destination is not None and not target:
        out.issue('sql:dynamic-target')
        return
    if isinstance(root, exp.Create):
        if not target:
            return
        views.pop(target, None)
        if root.args.get('kind') == 'VIEW':
            views[target] = 'view:' + target.partition(':')[2]
            target = views[target]
        emit(owner, 'DEFINES', target, destination, 'DECLARED')
        owner = target
    elif isinstance(root, exp.Alter):
        if target:
            views.pop(target, None)
            if root.args.get('kind') == 'VIEW':
                target = 'view:' + target.partition(':')[2]
            emit(owner, 'ALTERS', target, destination)
            if any(isinstance(a, (exp.Delete, exp.Update)) for a in root.args.get('actions') or ()):
                emit(owner, 'WRITES', target, destination)
        return
    elif target:
        emit(owner, 'WRITES', target, destination)
    elif model:
        out.add('@file', 'DEFINES', model, start, 'dbt', 'INFERRED')
        owner = model

    for table in root.find_all(exp.Table):
        if table is destination:
            continue
        parent = table.parent
        name = _name(table, refs)
        if not name:
            continue  # table functions, placeholders, dynamic identifiers
        if isinstance(parent, exp.ToTableProperty):
            emit(owner, 'WRITES', name, table)
        elif isinstance(parent, exp.Create) and table.arg_key == 'expression':
            emit(owner, 'REFERENCES', name, table)
        elif (isinstance(parent, (exp.From, exp.Join, exp.Final)) or table.arg_key == 'using'):
            if name.startswith('table:') and _cte(table):
                continue
            name = views.get(name, name)
            emit(owner, 'READS', name, table)
            # Never pair reads/writes across statements, UPDATE filters or MERGE conditions.
            if target and target != name and isinstance(root, (exp.Insert, exp.Query)):
                emit(target, 'DERIVED_FROM', name, table)


def extract(out: '_Output', sql: str, start: int = 1, owner: str = '@file', *,
            embedded: bool = False, clickhouse: bool = False, model: str = '') -> None:
    """Analyze a single standalone script or static literal with physical line offset."""
    if len(sql) > 131_072 or '$$' in sql:
        out.issue('sql:limit' if len(sql) > 131_072 else 'sql:unsupported')
        return
    ch = clickhouse or bool(_CH.search(sql))
    try:
        try:
            roots, refs = _parse(sql, ch)
        except SqlglotError:
            if ch:
                raise
            roots, refs = _parse(sql, True)
            ch = True
        if refs and not embedded and not model and _PART.fullmatch(out.stem):
            model = 'dbt_model:' + out.stem
        views = {}  # Only preceding exact declarations within the same SQL literal/script.
        for root in roots:
            if root is not None:
                _statement(out, root, refs, owner, start, embedded, model,
                           'sqlglot:clickhouse' if ch else 'sqlglot', views)
    except (OverflowError, RecursionError):
        out.issue('sql:limit')
    except (SqlglotError, ValueError, IndexError, KeyError, TypeError, AttributeError, ArithmeticError, AssertionError):
        out.issue('sql:parse')
