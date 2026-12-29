"""Лексические ссылки Python в отфильтрованных файлах одного снимка."""
import ast
from collections import Counter
import re
import warnings

from cortex.index.store import project


PAGE = 30


def sources(db, p, path, extensions, issues):
    if not isinstance(path, str) or (path and not db.execute(
            'SELECT 1 FROM files WHERE project=? AND path=?', (p['name'], path)).fetchone()):
        raise ValueError('Нужен путь из индекса проекта')
    if project(db, p['name'])['sha'] != p['sha']:
        raise ValueError('Снимок изменился')
    size = 0
    filters = ' OR '.join('f.path LIKE ?' for _ in extensions)
    rows = db.execute('SELECT f.path,docs.body FROM files f JOIN docs ON docs.rowid=f.rowid '
                      f'WHERE f.project=? AND ({filters}) ORDER BY f.path',
                      (p['name'], *('%' + ext for ext in extensions)))
    for key, body in rows:
        size += len(body)
        if size > 32_000_000:
            raise ValueError('Превышен предел анализа: 32 млн символов')
        if '[скрыто]' in body or '\ufffd' in body or any(len(s) >= 500 for s in body.split('\n')):
            issues['filtered_files'] += 1
            if key.endswith('.py') and parse_python(body,Counter()) is None:
                body=complete_regions(db,p,key,body,issues)
        yield key, body


def complete_regions(db, p, key, body, issues):
    # Уже известные границы определений именно этого снимка. Не достраиваем скрытый текст.
    lines=body.split('\n')
    keep=['']*len(lines)
    rows=db.execute('SELECT s.start,s.stop FROM symbols s JOIN files f ON f.rowid=s.fid '
                    'WHERE f.project=? AND f.path=? ORDER BY s.start,s.stop DESC',(p['name'],key))
    last=0
    for start,stop in rows:
        if start<=last or stop>len(lines) or not re.match(r'^(?:async def|def|class) ',lines[start-1]):
            continue
        last=stop
        region=lines[start-1:stop]
        if any('[скрыто]' in s or '\ufffd' in s or len(s)>=500 for s in region):
            continue
        block=parse_python('\n'.join(region),Counter())
        if block and len(block.body)==1 and isinstance(block.body[0],(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
            keep[start-1:stop]=region
    if any(keep):
        issues['partial_python']+=1
    else:
        issues['filtered_unavailable']+=1
    return '\n'.join(keep)


def parse_python(body, issues):
    # Маркер маскировки сам по себе похож на выражение Python.
    text = re.sub(r'(?m)^\[скрыто\]$', '', body)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', SyntaxWarning)
            return ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        issues['syntax_errors'] += 1


class Scope:
    def __init__(self, parent=None, kind='module', owner='<module>'):
        # Тело метода не замыкается на локальные имена класса.
        self.outer = parent.outer if parent and parent.kind == 'class' else parent
        self.kind, self.owner = kind, owner
        self.bindings = {}
        self.members = {}
        self.globals = set()
        self.nonlocals = set()

    def lookup(self, name):
        scope = self
        while scope:
            if name in scope.globals:
                while scope.outer:
                    scope = scope.outer
            if name in scope.bindings and name not in scope.nonlocals:
                return scope
            scope = scope.outer

    def bind(self, name, alias=None):
        if name in self.globals and self.outer:
            module = self.outer
            while module.outer:
                module = module.outer
            module.bind(name, alias)
            return
        if name in self.nonlocals:
            return
        if name in self.bindings and self.bindings[name] != alias:
            alias = None  # Не переносим неоднозначное присваивание в другой модуль.
        self.bindings[name] = alias
        self.members.pop(name, None)


class Collector(ast.NodeVisitor):
    def __init__(self, body, module, package, issues):
        self.lines = body.split('\n')
        self.scope, self.package, self.issues = module, package, issues
        self.calls = set()
        self.points = []

    def point(self, node, names, role, end=False):
        name = node.name if role == 'import_name' else names[-1]
        line, byte = (node.end_lineno, node.end_col_offset) if end else (node.lineno, node.col_offset)
        text = self.lines[line - 1]
        col = len(text.encode()[:byte].decode())
        if end:
            col -= len(name)
        elif role == 'definition':
            prefix = re.match(r'(?:async\s+)?(?:def|class)\s+', text[col:])
            col = col + prefix.end() if prefix else -1
        if col < 0 or text[col:col + len(name)] != name:
            self.issues['unknown_positions'] += 1
            return
        self.points.append((self.scope, names, line, col + 1, 'call' if node in self.calls else role, name))

    def visit_Call(self, node):
        self.calls.add(node.func)
        self.generic_visit(node)

    def visit_Name(self, node):
        write = not isinstance(node.ctx, ast.Load)
        if write:
            self.scope.bind(node.id)
        self.point(node, (node.id,), 'write' if write else 'read')

    def visit_Attribute(self, node):
        attrs = []
        base = node
        while isinstance(base, ast.Attribute):
            attrs.append(base.attr)
            base = base.value
        if isinstance(base, ast.Call) and isinstance(base.func, ast.Name):
            attrs.append('()')
            base = base.func
        if isinstance(base, ast.Name):
            self.point(node, (base.id, *reversed(attrs)),
                       'read' if isinstance(node.ctx, ast.Load) else 'write', end=True)
        self.visit(node.value)

    def visit_Global(self, node):
        self.scope.globals.update(node.names)

    def visit_Nonlocal(self, node):
        self.scope.nonlocals.update(node.names)

    def visit_NamedExpr(self, node):
        # Включение не создаёт область для цели :=.
        outer = self.scope
        while self.scope.kind == 'comprehension' and self.scope.outer is not None:
            self.scope = self.scope.outer
        self.visit(node.target)
        self.scope = outer
        self.visit(node.value)

    def visit_ExceptHandler(self, node):
        if node.name:
            self.scope.bind(node.name)
        self.generic_visit(node)

    def pattern(self, node):
        if node.name:
            self.scope.bind(node.name)
        self.generic_visit(node)

    visit_MatchStar = visit_MatchAs = pattern

    def visit_Import(self, node):
        for item in node.names:
            name = item.asname or item.name.split('.')[0]
            self.scope.bind(name, (item.name if item.asname else name, ''))
            self.point(item, (name,), 'import', end=bool(item.asname))

    def visit_ImportFrom(self, node):
        module = node.module or ''
        if node.level:
            parts = self.package.split('.') if self.package else []
            base = parts[:len(parts) + 1 - node.level]
            module = '.'.join(base + ([module] if module else [])) if node.level <= len(parts) else '?'
        for item in node.names:
            if item.name == '*':
                self.issues['star_imports'] += 1
                continue
            name = item.asname or item.name
            self.scope.bind(name, (module, item.name))
            if item.asname:
                self.point(item, (name,), 'import_name')
            self.point(item, (name,), 'import', end=bool(item.asname))

    def nested(self, node):
        outer = self.scope
        is_class = isinstance(node, ast.ClassDef)
        name = getattr(node, 'name', '<lambda>')
        inner = Scope(outer, 'class' if is_class else 'function', name)
        if not isinstance(node, ast.Lambda):
            outer.bind(name)
            self.point(node, (name,), 'definition')
            for deco in node.decorator_list:
                self.visit(deco)
        if is_class:
            outer.members[name] = inner
            for base in node.bases + node.keywords:
                self.visit(base)
        else:
            args = node.args
            positional = args.posonlyargs + args.args
            for default in args.defaults + args.kw_defaults + [getattr(node, 'returns', None)]:
                if default:
                    self.visit(default)
            for arg in positional + args.kwonlyargs + [args.vararg, args.kwarg]:
                if not arg:
                    continue
                if arg.annotation:
                    self.visit(arg.annotation)
                self.scope = inner
                inner.bind(arg.arg)
                self.point(arg, (arg.arg,), 'parameter')
                self.scope = outer
            if outer.kind == 'class' and positional and positional[0].arg in ('self', 'cls'):
                if not any(getattr(d, 'id', '') == 'staticmethod' for d in getattr(node, 'decorator_list', [])):
                    inner.members[positional[0].arg] = outer
        self.scope = inner
        for stmt in node.body if isinstance(node.body, list) else [node.body]:
            self.visit(stmt)
        self.scope = outer

    visit_AsyncFunctionDef = visit_ClassDef = visit_Lambda = visit_FunctionDef = nested

    def comprehension(self, node):
        outer = self.scope
        self.visit(node.generators[0].iter)
        self.scope = Scope(outer, 'comprehension', outer.owner)
        for i, gen in enumerate(node.generators):
            if i:
                self.visit(gen.iter)
            self.visit(gen.target)
            for check in gen.ifs:
                self.visit(check)
        for expr in [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]:
            self.visit(expr)
        self.scope = outer

    visit_SetComp = visit_DictComp = visit_GeneratorExp = visit_ListComp = comprehension


def resolve(modules, scope, names):
    name = names[0]
    scope = scope.lookup(name)
    if not scope:
        return None
    for i, name in enumerate(names):
        if name == '()':
            if scope.kind != 'class':
                return None
            continue
        if i and name not in scope.bindings:
            sub = modules.get(scope.owner + '.' + name) if scope.kind == 'module' else None
            if not sub:
                return None
            scope, name = sub, ''
        seen = set()
        while alias := scope.bindings.get(name):
            if (scope, name) in seen or len(seen) >= 32:
                return None
            seen.add((scope, name))
            source, symbol = alias
            target = modules.get(source)
            if not symbol and target:
                scope, name = target, ''
            elif target and symbol in target.bindings and (target, symbol) != (scope, name):
                scope, name = target, symbol
            elif symbol and source + '.' + symbol in modules:
                scope, name = modules[source + '.' + symbol], ''
            else:
                break  # У внешнего импорта различим только локальное имя.
        if i < len(names) - 1 and name:
            scope = scope.members.get(name)
            if not scope:
                return None
    return scope, name


def references(db, p, path, symbol, line, column=0, offset=0) -> dict:
    if not all(type(v) is int and 0 <= v < 2**31 for v in (line, column, offset)) or not line:
        raise ValueError('Неверные координаты или смещение')
    if not isinstance(symbol, str) or len(symbol) > 120 or not symbol.isidentifier():
        raise ValueError('Нужно точное имя Python')
    if not isinstance(path, str) or not path.endswith('.py'):
        raise ValueError('Нужен файл Python из индекса')
    modules, files, issues = {}, {}, Counter()
    count = 0
    for key, body in sources(db, p, path, ('.py',), issues):
        tree = parse_python(body, issues)
        if tree is None:
            continue
        package, _, stem = key[:-3].replace('/', '.').rpartition('.')
        module = package if stem == '__init__' else key[:-3].replace('/', '.')
        scope = Scope(owner=module)
        visitor = Collector(body, scope, package, issues)
        try:
            visitor.visit(tree)
        except RecursionError:
            issues['too_deep'] += 1
            continue
        modules[module] = scope
        while '.' in module:
            module = module.rpartition('.')[0]
            modules.setdefault(module, Scope(owner=module))
        count += len(visitor.points)
        if count > 1_000_000:
            raise ValueError('Слишком много позиций Python')
        files[key] = visitor.points
    points = [pt for pt in files.get(path, ()) if pt[2] == line and (not column or pt[3] == column)
              and pt[-1] == symbol]
    if len(points) != 1:
        raise ValueError('Нет однозначной точки в снимке: проверьте имя, разбор, line и column от 1')
    target = resolve(modules, *points[0][:2])
    if not target:
        raise ValueError('Не удалось установить привязку имени в снимке')
    refs, total = [], 0
    for key, items in files.items():
        for scope, names, row, col, role, name in sorted(items, key=lambda x: (x[2], x[3])):
            binding = resolve(modules, scope, names)
            if role == 'import' and (binding is None or binding == (scope, names[0])):
                issues['local_only_imports'] += 1
            if binding != target:
                continue
            if offset <= total < offset + PAGE:
                refs.append(dict(path=key, line=row, column=col, length=len(name), symbol=name,
                                 write=role in ('definition', 'parameter', 'import', 'write'),
                                 relation=role, owner=scope.owner[:120]))
            total += 1
    return dict(engine='python ast', matches=1, references=refs, total=total,
                next_offset=offset + PAGE if total > offset + PAGE else None,
                syntax_errors=issues['syntax_errors'], reasons=dict(issues),
                scope='Индекс Python: лексические имена и явные импорты; без динамики и вывода типов')
