"""Экспорт только разрешённых файлов зафиксированного коммита, без истории и пользовательской БД."""
import argparse
from pathlib import Path, PurePosixPath
import hashlib
import json
import re
import subprocess
import zipfile

ROOT=Path(__file__).resolve().parents[1]
FIXED = {
    '.gitignore', '.gitattributes', 'pyproject.toml', 'uv.lock', 'package.json', 'package-lock.json',
    'dev.py', 'README.md', 'CHANGELOG.md', 'CITATION.cff', 'llms.txt', 'LICENSE', 'LICENSE.md', 'NOTICE',
    '.github/workflows/check.yml', '.github/SECURITY.md', '.github/CONTRIBUTING.md', 'server/cortex-mcp',
    'examples/beacon.py', 'cortex/index/semantic.cjs', 'cortex/navigator.py', 'cortex/__init__.py',
    'cortex/README.md', 'tests/__init__.py', 'tests/map_checks.py', 'scripts/__init__.py',
    'docs/README.md', 'docs/guide.md', 'docs/business.md', 'docs/publication.md', 'docs/architecture.md',
    'docs/assets/cortex.svg',
    'extensions/cortex-enroll/__init__.py', 'extensions/cortex-enroll/join.py', 'extensions/cortex-enroll/library.py',
    'extensions/cortex-enroll/plugin.yaml', 'extensions/cortex-enroll/roots.example.json',
}
LANGUAGES = ('ru','zh-CN','ja','de','es','pt-BR','fr')
FIXED.update('docs/i18n/README.' + lang + '.md' for lang in LANGUAGES)
FIXED.update(f'docs/assets/{lang}/{button}.svg' for lang in ('en', *LANGUAGES)
             for button in ('start', 'connect', 'map'))
FIXED.update('docs/ru/' + guide + '.md' for guide in (
    'clients','context','continuity','control','desktop','greenfield','guide','insights',
    'process','server','tasks','workbench','architecture'))
FIXED.update('scripts/' + name + '.py' for name in (
    'pilot','benchmark','public_snapshot','build_desktop','smoke','smoke_tasks'))
FIXED.update({'docs/universal.md','docs/domain.md','docs/importers.md','docs/ru/onec.md'})
PACKAGES = {'business','universal','index','agents','workflow','release','quality','integrations','visualization'}
EXCLUDED={'AGENTS.md','EVALUATION.md','LOCAL-RESULTS.md','PROCESS-RESULTS.md','GREENFIELD-RESULTS.md'}
BLOCKED=re.compile(r'(?i)(?:[A-Z]:[\\/]+Users[\\/]+(?![<${])|/home/[a-z0-9._-]+/|'
                   r'-----BEGIN (?:OPENSSH |RSA |EC )?PRIVATE KEY-----|'
                   r'\b(?:sk-[a-z0-9_-]{20,}|gh[pousr]_[a-z0-9]{24,}|glpat-[a-z0-9_-]{18,})|'
                   r'https?://[^/\s]+:[^/\s]+@|https?://(?:10\.|192\.168\.|172\.(?:1[6-9]|2[0-9]|3[01])\.))')


def approved(path):
    p=PurePosixPath(path)
    if (path in EXCLUDED or not path or p.is_absolute() or '..' in p.parts or
            str(p)!=path or not re.fullmatch(r'[A-Za-z0-9_./-]+',path)):
        return False
    if path in FIXED:
        return True
    if len(p.parts)==3 and p.parts[0]=='cortex' and p.parts[1] in PACKAGES:
        return p.name=='__init__.py' or bool(re.fullmatch(r'[a-z][a-z0-9_]*\.py',p.name))
    if len(p.parts)==2 and p.parts[0]=='tests':
        return bool(re.fullmatch(r'test_[a-z][a-z0-9_]*\.py',p.name))
    return (p.parts[:2]==('extensions','dev-system') and p.suffix in {'.py','.js','.yaml','.json','.md'}
            and not any(s.startswith('.') for s in p.parts))


def git(*args):
    return subprocess.check_output(['git','--no-replace-objects','-C',str(ROOT),*args],timeout=30)


def collect():
    sha=git('rev-parse','--verify','HEAD^{commit}').decode().strip()
    files={}
    for record in git('ls-tree','-rz','--full-tree',sha).split(b'\0'):
        if not record:
            continue
        info,key=record.decode().split('\t',1)
        mode,kind,oid=info.split()
        if key in EXCLUDED:
            continue
        if mode not in ('100644','100755') or kind!='blob' or not approved(key):
            raise ValueError('Нужно явно проверить путь: '+key)
        raw=git('cat-file','blob',oid)
        if len(raw)>5_000_000 or b'\x00' in raw or BLOCKED.search(raw.decode('utf-8')):
            raise ValueError('Проверить содержимое перед экспортом: '+key)
        if key.casefold() in {k.casefold() for k in files}:
            raise ValueError('Два пути совпадают без учёта регистра')
        files[key]=(mode,raw)
    if not {'dev.py','README.md','uv.lock','cortex/integrations/clients.py','cortex/index/store.py'}<=set(files):
        raise ValueError('Неполный снимок')
    return sha,files


def export(path):
    sha,files=collect()
    out=Path(path).resolve()
    if out.suffix.lower()!='.zip' or out.is_relative_to(ROOT):
        raise ValueError('Нужен новый ZIP вне checkout')
    with zipfile.ZipFile(out,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for key,(mode,raw) in sorted(files.items()):
            info=zipfile.ZipInfo('cortex/'+key)
            info.create_system=3
            info.external_attr=int(mode,8)<<16
            z.writestr(info,raw,compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(out) as z:
        if len(z.namelist())!=len(files) or any(z.read('cortex/'+k)!=data for k,(_,data) in files.items()):
            raise ValueError('Проверка экспорта не пройдена')
    return dict(source=sha,files=len(files),sha256=hashlib.sha256(out.read_bytes()).hexdigest(),
                license=any(k in files for k in ('LICENSE','LICENSE.md')),published=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('output')
    print(json.dumps(export(parser.parse_args().output)))
