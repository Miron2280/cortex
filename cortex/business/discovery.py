"""Bounded source hints, not execution or data-flow inference. Never open the supplied path."""

import ast
import re
from itertools import count
from unicodedata import normalize
from xml.etree.ElementTree import Comment, TreeBuilder
from xml.parsers.expat import ExpatError, ParserCreate

from tree_sitter import Parser
from tree_sitter_language_pack import get_language

from cortex.universal.registry import builtin_language
from cortex.universal.store import valid

_LANGUAGES = {
    "python": "python",
    "typescript": "ts",
    "tsx": "ts",
    "javascript": "js",
    "java": "java",
    "csharp": "csharp",
    "go": "go",
    "rust": "rust",
    "c": "c",
    "cpp": "cpp",
    "bsl": "bsl",
    "sql": "sql",
    "markdown": "markdown",
}
_COMMENT_ONLY = {"ruby", "bash", "kotlin", "scala", "php", "lua", "swift", "yaml"}
_PRIVATE = re.compile(
    r"(?i)token|cookie|credential|bearer|private_?key|connection_?string|пароль|токен|секрет|__"
)
_LITERALS = {
    "null",
    "true",
    "false",
    "undefined",
    "none",
    "nan",
    "inf",
    "infinity",
    "истина",
    "ложь",
    "неопределено",
}
_METRIC = re.compile(r"@metric[ \t]+([^\W\d]\w*)[ \t]*=[ \t]*(.+)")
_ALIAS = re.compile(r"(?:`([^`]+)`|\*\*(\w+)\*\*|(\w+))\s*[:=]\s*(.+)")
_SUM = {"sum", "сумма", "avg", "среднее"}
_SCALAR = {"round", "abs", "min", "max", "окр", "мин", "макс", "абс"}
_ARITHMETIC = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.Load,
    ast.Call,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.UAdd,
    ast.USub,
)


class _Limit(Exception):
    pass


def _identifier(value):
    return (
        len(value) <= 80
        and value.isidentifier()
        and normalize("NFKC", value) == value
        and valid(value)
        and not _PRIVATE.search(value)
    )


def _safe_node(node):
    if isinstance(node, ast.Name):
        return _identifier(node.id) and node.id.casefold() not in _LITERALS
    if isinstance(node, ast.Constant):
        return type(node.value) in (int, float)
    if isinstance(node, ast.Attribute):
        return isinstance(node.value, (ast.Name, ast.Attribute)) and _identifier(node.attr)
    return isinstance(node, _ARITHMETIC)


def _screen(expression, report):
    """Only arithmetic with actual inputs. The caller separately validates scalar semantics."""
    if (
        not valid(expression)
        or normalize("NFKC", expression) != expression
        or not re.fullmatch(r"[\w .+*/(),-]+", expression)
        or re.search(r"\+\+|--|//|\*\*", expression)
    ):
        return None
    try:
        tree = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError, RecursionError):
        return None
    inputs = 0
    calculation = aggregate = qualified = False
    for node in ast.walk(tree):
        if not _safe_node(node):
            return None
        if isinstance(node, ast.Name):
            inputs += 1
        elif isinstance(node, ast.Attribute):
            qualified = True
        elif isinstance(node, (ast.BinOp, ast.UnaryOp)):
            calculation = True
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or not node.args:
                return None
            name = node.func.id.casefold()
            if name not in _SCALAR and name not in _SUM:
                return None
            aggregate |= name in _SUM or (name in {"max", "min", "мин", "макс"} and len(node.args) == 1)
            inputs -= 1  # The call target is also visited as a Name.
            calculation = True
    # Keep qualified columns only as non-scalar report evidence. Never strip a qualifier.
    if qualified and not (report and aggregate):
        return None
    return aggregate if calculation and inputs else None


class _Results:
    def __init__(self, provider):
        self.provider = provider
        self.rows = []
        self.issues = set()

    def add(self, name, expression, line, *, annotation=False, grouped=False):
        explicit = annotation or self.provider == "skd"
        expression = " ".join(
            s.strip(" ") for s in expression.strip(" \t\n").replace("\t", " ").split("\n")
        )
        if len(expression) > 350:
            if explicit or re.match(r"[\w(+-]", expression):
                self.issues.add("incomplete")
            return
        aggregate = _screen(expression, self.provider in {"sql", "skd"}) if _identifier(name) else None
        if grouped and not aggregate:
            return  # A group-specific scalar is not an unconditional formula.
        if aggregate is None:
            if explicit:
                self.issues.add("unsupported")
            return
        if aggregate:
            self.issues.add("aggregate")  # Never rewrite sum(x) to an invented scalar input.
        row = dict(name=name, expression=expression, line=line, provider=self.provider)
        if annotation and any(
            r["line"] == line
            and r["name"] == name
            and r["expression"].replace(" ", "") == expression.replace(" ", "")
            for r in self.rows
        ):
            return
        if len(self.rows) == 64:
            raise _Limit
        self.rows.append(row)

    def annotation(self, text, line):
        body = text.strip()
        for left, right in (("<!--", "-->"), ("/*", "*/"), ("//", ""), ("--", ""), ("#", "")):
            if body.startswith(left) and body.endswith(right):
                body = body.removeprefix(left).removesuffix(right).strip()
                break
        if match := _METRIC.fullmatch(body):
            line += text.partition("@metric")[0].count("\n")
            self.add(match[1], match[2], line, annotation=True)
        elif body.startswith("@metric"):
            self.issues.add("unsupported")


def _markdown(node, read, out):
    if node.type == "html_block":
        out.annotation(read(node), node.start_point.row + 1)
        return
    for line, text in enumerate(read(node).splitlines(), node.start_point.row + 1):
        text = text.strip()
        if text.startswith("`") and text.endswith("`") and text.count("`") == 2:
            text = text[1:-1]
        if "@metric" in text:
            out.annotation(text[text.find("<!--") :] if "<!--" in text else text, line)
            continue
        if match := _ALIAS.fullmatch(text):
            a, b, c, expression = match.groups()
            if expression.startswith("`") and expression.endswith("`"):
                expression = expression[1:-1]
            out.add(a or b or c, expression, line)


def _skd(text, out):
    """Keep XML locations and field boundaries. Reject DTDs before any entity expansion."""
    parser = ParserCreate(namespace_separator="}")
    builder = TreeBuilder(insert_comments=True, insert_pis=True)
    lines = {}
    depth = 0

    def start(tag, attrs):
        nonlocal depth
        depth += 1
        if depth > 80 or len(lines) >= 30000 or len(tag) > 512 or len(attrs) > 128:
            raise _Limit
        lines[builder.start(tag.rsplit("}", 1)[-1], attrs)] = parser.CurrentLineNumber

    def end(tag):
        nonlocal depth
        depth -= 1
        builder.end(tag.rsplit("}", 1)[-1])

    def reject(*args):
        raise ValueError

    def namespace(prefix, uri):
        if uri and len(uri) > 512:
            raise _Limit

    def comment(value):
        if len(lines) >= 30000:
            raise _Limit
        lines[builder.comment(value)] = parser.CurrentLineNumber

    parser.StartDoctypeDeclHandler = reject
    parser.StartNamespaceDeclHandler = namespace
    parser.ExternalEntityRefHandler = reject
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler, parser.CommentHandler = builder.data, comment
    parser.ProcessingInstructionHandler = builder.pi
    parser.Parse(text, True)
    root = builder.close()
    kinds = {"calculatedField", "totalField"}
    for field in [root] if root.tag in kinds else root:
        if field.tag is Comment:
            out.annotation(field.text or "", lines[field])
            continue
        if field.tag not in kinds:
            continue
        paths, values = field.findall("dataPath"), field.findall("expression")
        if len(paths) != 1 or len(values) != 1 or len(paths[0]) or len(values[0]):
            out.issues.add("skd_field")
            continue
        grouped = field.find("group") is not None
        if grouped:
            out.issues.add("group_scope")
        name, value = (paths[0].text or "").strip(), values[0]
        expr = (value.text or "").strip()
        # A calculated zero/empty field is often only a slot for a separate resource.
        if not expr or re.fullmatch(r"0+(?:\.0+)?|null|неопределено", expr, re.I) or expr == name:
            continue
        out.add(name, expr, lines[value], grouped=grouped)


_COMMENTS = {"comment", "line_comment", "block_comment", "marginalia", "single_line_comment"}
_FUNCTIONS = {
    "function_definition",
    "procedure_definition",
    "function_declaration",
    "method_definition",
    "method_declaration",
    "function_item",
    "arrow_function",
    "function_expression",
    "lambda",
    "local_function_statement",
}
_BINDINGS = {
    "assignment",
    "assignment_expression",
    "assignment_statement",
    "variable_declarator",
    "short_var_declaration",
    "var_spec",
    "let_declaration",
    "init_declarator",
}
# Only transparent *statement* containers. In particular, never enter a condition,
# a callback argument, a string, a subquery, or a union arm looking for a formula.
_DECLARATIONS = {
    "declaration",
    "lexical_declaration",
    "variable_declaration",
    "local_variable_declaration",
    "local_declaration_statement",
    "field_declaration",
    "var_declaration",
}
_CONTAINERS = {
    "expression_statement",
    "export_statement",
    "global_statement",
    "statement_list",
    "statement",
    "select",
    "select_expression",
    "create_view",
    "create_query",
    "section",
    "list_item",
}
_RETURNS = {"return_statement", "return_expression"}


def _field(node, key):
    return node.child_by_field_name(key)


def _statements(node):
    stack = list(reversed(node.named_children))
    while stack:
        item = stack.pop()
        if item.type in _CONTAINERS or (item.type == "list" and node.type == "document"):
            stack.extend(reversed(item.named_children))
        elif item.type in _DECLARATIONS:
            stack.extend(c for c in reversed(item.named_children) if c.type in _DECLARATIONS | _BINDINGS)
        elif item.type in {"class_definition", "class_declaration"}:
            body = _field(item, "body")
            if body:
                stack.extend(reversed(body.named_children))
        else:
            yield item


def _nodes(root):
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        if node.type not in _COMMENTS and "string" not in node.type:
            stack.extend(reversed(node.named_children))


def _conditional(body):
    for node in _nodes(body):
        if node.type in {
            "conditional_expression",
            "ternary_expression",
            "boolean_operator",
            "if_expression",
            "match_expression",
            "if_statement",
            "preprocessor",
        }:
            return True
        if node.type == "binary_expression" and (op := _field(node, "operator")):
            if op.type in {"&&", "||", "??"}:
                return True
    return False


def _function(node, owner, read, out):
    if not owner:
        target = _field(node, "name")
        if not target and (declarator := _field(node, "declarator")):
            target = _field(declarator, "declarator")
        owner = read(target)
    if not _identifier(owner):
        return
    body = node if out.provider == "bsl" else _field(node, "body")
    if not body:
        return
    if body.type == "arrow_expression_clause":
        body = body.named_child(0)
    if body.type not in {
        "block",
        "compound_statement",
        "statement_block",
        "function_definition",
        "procedure_definition",
    }:
        out.add(owner, read(body), body.start_point.row + 1)
        return
    statements = list(_statements(body))
    # Do not publish a fallback return after a guard or an earlier return.
    executable = [
        s
        for s in statements
        if s.type not in _COMMENTS
        and s.type != "string"
        and not (
            out.provider == "bsl"
            and (s.type.endswith("_KEYWORD") or s.type in {"parameters", "identifier"})
        )
    ]
    if not executable or _conditional(body):
        return
    if any(s.type not in _BINDINGS for s in executable[:-1]):
        return
    last = executable[-1]
    if last.type not in _BINDINGS | _RETURNS and out.provider != "rust":
        return
    for item in statements:
        if item == last and item.type not in _BINDINGS | _RETURNS:
            out.add(owner, read(item), item.start_point.row + 1)
        else:
            _statement(item, owner, read, out)


def _binding(node, owner, read, out):
    left = (
        _field(node, "name")
        or _field(node, "left")
        or _field(node, "pattern")
        or _field(node, "declarator")
    )
    right = _field(node, "value") or _field(node, "right")
    if not right and out.provider == "csharp" and node.named_child_count == 2:
        right = node.named_child(1)
    if not left or not right:
        return
    if (op := _field(node, "operator")) and read(op) not in {"=", ":="}:
        return
    if right.type in _FUNCTIONS:
        if not owner:
            _function(right, read(left), read, out)
    else:
        out.add(read(left), read(right), node.start_point.row + 1)


def _statement(node, owner, read, out):
    kind = node.type
    line = node.start_point.row + 1
    if out.provider == "markdown" and kind in {"paragraph", "html_block", "atx_heading"}:
        _markdown(node, read, out)
    elif out.provider == "sql" and kind == "term" and (alias := _field(node, "alias")):
        name = read(alias)
        if len(name) > 2 and name[0] == name[-1] and name[0] in '`"':
            name = name[1:-1]
        out.add(name, read(_field(node, "value")), line)
    elif out.provider == "bsl" and kind in {"assignment_statement", "return_statement"}:
        # The BSL grammar can recover grouping parentheses as ERROR nodes outside
        # the RHS. Screen the complete original statement, not the recovered RHS.
        text = read(node).strip().removesuffix(";")
        if kind == "assignment_statement" and "=" in text:
            name, expr = text.split("=", 1)
            out.add(name.strip(), expr, line)
        elif owner and (match := re.fullmatch(r"(?is)(?:возврат|return)\b(.+)", text)):
            out.add(owner, match[1], line)
    elif kind in _FUNCTIONS and not owner:
        _function(node, "", read, out)
    elif kind in _BINDINGS:
        _binding(node, owner, read, out)
    elif kind in _RETURNS and owner and node.named_child_count == 1:
        out.add(owner, read(node.named_child(0)), line)


def _bsl_grouping(root, read):
    """Only tolerate the pinned grammar's grouping errors inside a whole statement."""
    pending = [(root, False)]
    while pending:
        node, inside = pending.pop()
        if node.is_missing:
            return False
        if node.is_error:
            if not inside or not re.fullmatch(r"[()\s,0-9.]+", read(node)):
                return False
            continue
        inside |= node.type in {"return_statement", "assignment_statement"}
        pending.extend((child, inside) for child in node.children if child.has_error)
    return True


def _parse(language, text):
    data = text.encode("utf-8")
    parsed = data
    if language == "bsl":
        parsed = text.replace("Ё", "Е").replace("ё", "е").encode()
    elif language == "sql":
        # The bundled SQL grammar only accepts ASCII identifiers. Keep byte offsets.
        parsed = re.sub("[А-Яа-яЁё]", "zz", text).encode()
    checks = count()
    tree = Parser(get_language(language)).parse(
        lambda offset, point: parsed[offset : offset + 8192],
        progress_callback=lambda offset, error: next(checks) > 40000,
    )
    if tree is None or tree.root_node.descendant_count > 180000:
        raise _Limit

    def read(node):
        return data[node.start_byte : node.end_byte].decode() if node else ""

    return tree.root_node, read


def _nested(path, language, root, read, out):
    # Separate evidence channel. A branch is not an executable definition of a rule.
    from cortex.business.vocabulary import classify, eligible

    if language not in (
        "python",
        "javascript",
        "typescript",
        "tsx",
        "bsl",
    ) or not eligible(path):
        return
    seen = {(r["name"], r["line"]) for r in out.rows}
    for node in _nodes(root):
        if node.type not in {
            "assignment",
            "variable_declarator",
            "assignment_statement",
        }:
            continue
        left = _field(node, "name") or _field(node, "left")
        right = _field(node, "value") or _field(node, "right")
        if not left or not right or left.end_byte - left.start_byte > 240:
            continue
        name, line = read(left), node.start_point.row + 1
        if (name, line) in seen or not _identifier(name) or not classify(name, path):
            continue
        conditional = right.type in ("conditional_expression", "ternary_expression")
        if conditional:
            # Keep only the arithmetic arm of an explicit missing-value fallback.
            args = right.named_children
            if len(args) != 3 or read(args[2]) not in ("null", "None"):
                continue
            right = args[0 if language == "python" else 1]
        if right.end_byte - right.start_byte > 700:
            continue
        part = _Results(out.provider)
        part.add(name, read(right), line)
        if part.rows:
            if len(out.rows) >= 64:
                raise _Limit
            row = part.rows[0]
            row["provider"] = ("guarded:" if conditional else "local:") + out.provider
            out.rows.append(row)


def _syntax(language, text, out, signals=""):
    root, read = _parse(language, text)
    # Retry a bare marker as a comment only if the original syntax was invalid.
    if root.has_error and "@metric" in text and language in _LANGUAGES and language != "markdown":
        marker = {"sql": "--", "python": "#"}.get(language, "//")
        marked = re.sub(r"(?m)^([ \t]*)(?=@metric[ \t]+\w+[ \t]*=)", rf"\1{marker}", text)
        if marked != text:
            root, read = _parse(language, marked)
    if root.has_error and not (language == "bsl" and _bsl_grouping(root, read)):
        out.issues.add("syntax")
        return
    if language == "bsl" and re.search(
        r"(?im)^[ \t]*#[ \t]*(?:если|иначе(?:если)?|конецесли|if|else|elsif|endif)\b", text
    ):
        out.issues.add("conditional")
        return
    if language not in _COMMENT_ONLY:
        for node in _statements(root):
            _statement(node, "", read, out)
    if "@metric" in text:
        for node in _nodes(root):
            if node.type in _COMMENTS:
                out.annotation(read(node), node.start_point.row + 1)
    if signals:
        _nested(signals, language, root, read, out)


def discover(path: str, text: str, *, signals=False) -> tuple[list[dict], list[str]]:
    """Return at most 64 source-local candidates and short, non-source-bearing issues."""
    if type(path) is not str or type(text) is not str or "\0" in text:
        return [], ["invalid"]
    if len(text) > 512000:
        return [], ["incomplete"]
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    language = builtin_language(path.replace("\\", "/")) or "text"
    out = _Results(_LANGUAGES.get(language, "annotation"))
    if "[скрыто]" in text:
        out.issues.add("redacted")
    try:
        if language == "xml" and any(s in text for s in ("totalField", "calculatedField", "@metric")):
            out.provider = "skd"
            _skd(text, out)
        elif language in _LANGUAGES or (language in _COMMENT_ONLY and "@metric" in text):
            _syntax(language, text, out, path if signals else "")
        elif "@metric" in text:
            # With no grammar, only accept a dedicated annotation file, never scan arbitrary strings.
            lines = text.split("\n")
            if all(
                not s.strip() or re.match(r"(?:(?://|#|--|/\*)[ \t]*)?@metric\s", s.lstrip()) for s in lines
            ):
                for i, line in enumerate(lines, 1):
                    out.annotation(line, i)
    except _Limit:
        out.issues.add("incomplete")
    except (ExpatError, ValueError, LookupError, TypeError, OSError, RecursionError):
        return [], ["syntax"]
    return sorted(out.rows, key=lambda row: row["line"]), sorted(out.issues)
