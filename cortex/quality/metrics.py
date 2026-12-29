"""Структурные признаки для сравнения версий, без сохранения исходного кода."""
import ast
import hashlib
import re
from collections import Counter

import tree_sitter as ts
from cortex.index.symbols import grammar
from cortex.quality.standards import LIMITS,script_hint

# Фиксируем новые ссылки на авторитет вместо технической причины; не наказываем обычные имена ролей.
_ACTOR = (r'(?:[A-ZА-ЯЁ]{2,9}|[A-ZА-ЯЁ][a-zа-яё]{1,30}(?: [A-ZА-ЯЁ][a-zа-яё]{1,30})?'
          r'|(?i:заказчик|владелец|команда|разработчик|дизайнер|аналитик|менеджер|руководитель|'
          r'ревьюер|пользователь|product owner|maintainer|customer|reviewer|manager|team|client|assistant|agent|bot|я|мы|I|we))')
_CREDIT = (r'(?i:утвердил[аи]?|согласовал[аи]?|решил[аи]?|попросил[аи]?|одобрил[аи]?|'
           r'approved|requested|decided|signed off)')
ATTRIBUTION = re.compile(
    rf'\b(?:{_ACTOR}\s+{_CREDIT}\b|'
    rf'(?i:решени[ею]|замечани[ею]|просьб[ае]|согласовано с|по указанию|'
    rf'(?:approved|requested|generated|written|implemented|decided) by)\s+{_ACTOR}\b|'
    r'(?i:(?:я|мы)\s+(?:исправил|добавил|реализовал|сделал|переписал|обновил)[аи]?|'
    r'(?:i|we)\s+(?:fixed|implemented|added|updated|changed|wrote)|as an AI|как языковая модель)\b)')
FUNCS={'function_definition','function_declaration','method_definition','arrow_function','function_expression'}
BRANCHES={'if_statement','elif_clause','for_statement','while_statement','catch_clause',
          'except_clause','case_clause','switch_case','conditional_expression','ternary_expression'}


def measure(path,raw) -> dict:
    ext=path.rsplit('.',1)[-1]
    lang,_=grammar(ext)
    root=ts.Parser(lang).parse(raw).root_node
    comments=[]
    scripts=[]
    funcs=[]
    stack: list[tuple[ts.Node,dict | None]]=[(root,None)]
    while stack:
        node,owner=stack.pop()
        if node.type in FUNCS:
            ident=node.child_by_field_name('name')
            if not ident and node.parent and node.parent.type=='variable_declarator':
                ident=node.parent.child_by_field_name('name')
            name=ident.text.decode('utf8','replace')[:100] if ident else '<anonymous>'
            owner=dict(name=name,line=node.start_point.row+1,
                       lines=node.end_point.row-node.start_point.row+1,branches=0)
            funcs.append(owner)
        elif owner is not None and node.type in BRANCHES:
            owner['branches']+=1
        elif node.type=='comment' or (ext=='py' and node.type=='string' and node.parent
             and node.parent.type=='expression_statement' and not node.parent.prev_named_sibling):
            for i,line in enumerate(node.text.decode('utf8','replace').splitlines()):
                hint=script_hint(line)
                if hint:
                    scripts.append((node.start_point.row+1+i,hint,hashlib.sha256(line.strip().encode()).hexdigest()))
                if ATTRIBUTION.search(line):
                    comments.append((node.start_point.row+1+i,hashlib.sha256(line.strip().encode()).hexdigest()))
        stack.extend((child,owner) for child in reversed(node.named_children))
    clones,failed=fingerprints(raw) if ext=='py' else ([],False)
    return dict(lines=len(raw.splitlines()),partial=root.has_error or failed,comments=comments,functions=funcs,clones=clones,scripts=scripts)


def fingerprints(raw):
    clones=[]
    partial=False
    if raw:
        try:
            module=ast.parse(raw)
            for n in ast.walk(module):
                if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.end_lineno and n.end_lineno-n.lineno>=11:
                    clones.append((n.name,n.lineno,hashlib.sha256(ast.dump(n).encode()).hexdigest()))
        except (ValueError,SyntaxError,RecursionError,LookupError):
            partial=True
    return clones,partial


def warnings(before,after,policy=None):
    rules=policy or LIMITS
    language=rules.get('comments','any')
    if language!='any':
        seen=Counter(digest for _,_,digest in before.get('scripts',[]))
        for line,hint,digest in after.get('scripts',[]):
            if seen[digest]:
                seen[digest]-=1
            elif hint!=language:
                yield dict(rule='comment_language',line=line,expected=language,observed=hint)
    if after['lines']>=rules['file_lines'] and after['lines']>before['lines']:
        yield dict(rule='large_file_growth',before=before['lines'],after=after['lines'])
    existing=Counter(h for _,h in before['comments'])
    for line,h in after['comments']:
        if existing[h]:
            existing[h]-=1
        else:
            yield dict(rule='author_comment',line=line)
    for key,threshold in [('lines',rules['function_lines']),('branches',rules['branches'])]:
        old=Counter()
        for f in before['functions']:
            old[f['name']]=max(old[f['name']],f[key])
        for f in after['functions']:
            if f[key]>=threshold and f[key]>old[f['name']]:
                yield dict(rule='function_'+key,line=f['line'],symbol=f['name'],before=old[f['name']],after=f[key])
