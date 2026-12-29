"""Только декларативные ограничения из проверяемого коммита, без импорта кода."""
import re
import tomllib
from cortex.index.store import git

LIMITS={'file_lines':500,'function_lines':100,'branches':12}


def policy(p):
    root,sha=p['root'],p['sha']
    entry=git(root,'ls-tree','-l',sha,'--','.cortex.toml')
    if not entry:
        return dict(**LIMITS,comments='any',source='builtin')
    if not re.fullmatch(r'100(?:644|755) blob [a-f0-9]{40,64}\s+\d+\t\.cortex\.toml',entry) or int(entry.split()[3])>8192:
        raise ValueError('Нужен обычный .cortex.toml до 8 КиБ')
    try:
        parsed=tomllib.loads(git(root,'show',sha+':.cortex.toml'))
    except (ValueError,RecursionError):
        raise ValueError('Ошибка в .cortex.toml') from None
    data=parsed.get('quality')
    if set(parsed)!={'quality'} or not isinstance(data,dict) or set(data)-{*LIMITS,'comments'}:
        raise ValueError('Недопустимая настройка качества')
    for key,cap in LIMITS.items():
        value=data.get(key,cap)
        if type(value) is not int or not 1<=value<=cap:
            raise ValueError('Порог можно только уменьшить: '+key)
    if data.get('comments','any') not in ('any','ru','en'):
        raise ValueError('Язык комментариев: any, ru или en')
    return {**LIMITS,'comments':'any',**data,'source':'.cortex.toml'}


def script_hint(line):
    # Не принимаем URI, разметку и код за объяснение. Считаем только связный текст.
    words=re.findall(r'(?<![\w/.-])[A-Za-zА-Яа-яЁё]{3,}(?![\w/.-])',line)
    if len(words)<4 or '://' in line or line.lstrip('#/ *').startswith(('noqa','type:','eslint','pragma:')):
        return None
    latin=sum(word.isascii() for word in words)
    if latin==len(words):
        return 'en'
    if len(words)-latin>=4 and latin*3<=len(words):
        return 'ru'
    return None
