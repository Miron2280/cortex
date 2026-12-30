"""Offline provider catalogue. Project files are data, never plugin configuration."""

import json
from pathlib import PurePosixPath
import re
from tree_sitter_language_pack import SupportedLanguage
from cortex.universal.model import Analysis

GRAMMARS = frozenset(SupportedLanguage.__args__) - {'pem', 'test', 'comment'}
FILES = {
    'makefile': 'make',
    'dockerfile': 'dockerfile',
    'containerfile': 'dockerfile',
    'cmakelists.txt': 'cmake',
    'go.mod': 'gomod',
    'jenkinsfile': 'groovy',
    'rakefile': 'ruby',
}
EXTENSIONS: dict[str, str] = {k: k for k in GRAMMARS}
for group in """python py pyw pyi;typescript ts mts cts;javascript js mjs cjs jsx;ruby rb rake gemspec;
csharp cs csx;fsharp fs fsx;rust rs;cpp cc cxx hpp hh hxx;c h;kotlin kt kts;haskell hs;commonlisp lisp cl;
elisp el;clojure clj cljs cljc;bash sh zsh;powershell ps1 psm1;elixir ex exs;erlang erl hrl;php phtml;
bsl os;xml xsd xslt csproj mdo;yaml yml;sql ddl dml chsql clickhouse;hcl tf tfvars;graphql gql graphqls;html htm;markdown md mdx;
pascal pas pp dpr;fortran f f90 f95 f03 f08;cobol cbl cob cpy;perl pl pm;ocaml ml;ocaml_interface mli;
julia jl;solidity sol;verilog sv svh;vhdl vhd;scala sc;objc m mm;groovy gradle;latex tex;asm s;racket rkt;
scheme scm ss;gdscript gd;cuda cu cuh;ada adb ads;text txt adoc 1cql sdbl""".split(';'):
    lang, *exts = group.split()
    EXTENSIONS.update(dict.fromkeys(exts, lang))
EXTENSIONS.update({'bsl': 'bsl', 'graphql': 'graphql', 'dockerfile': 'dockerfile', 'proto': 'proto'})
SKIP = re.compile(
    r'(?i)(?:^|/)(?:\.|__pycache__|target/|coverage/|out/|bin/|obj/|venv/|id_rsa|id_ed25519|kubeconfig|config\.local)|\.(?:pem|p12|pfx|crt|key|lock|db|sqlite|class|exe|dll|so|zip|tgz|gz|bin|log|map|tfstate)$|token|auth\.json|[\x00-\x1f\u202a-\u202e\u2066-\u2069]'
)


def suffix(path):
    return path.rsplit('/', 1)[-1].rsplit('.', 1)[-1].lower()


def builtin_language(path):
    name = path.rsplit('/', 1)[-1].lower()
    if name.startswith(('dockerfile.', 'containerfile.')):
        return 'dockerfile'
    return FILES.get(name) or EXTENSIONS.get(suffix(path))


def language(path):
    return builtin_language(path) or 'text'


def allowed(path, extra=(), unknown=False):
    from cortex.index.store import PRIVATE, clean

    if not path or len(path) > 300 or PRIVATE.search(path) or clean(path) != path:
        return False
    p = PurePosixPath(path)
    if (
        p.is_absolute()
        or '..' in p.parts
        or any(part.casefold() == 'graphify-out' for part in p.parts)
        or p.as_posix() != path
        or any(x in path for x in ('\\', ':', '\ufffd'))
    ):
        return False
    if SKIP.search(path.removeprefix('.github/workflows/')):
        return False
    return unknown or builtin_language(path) is not None or suffix(path) in extra


def validate_pack(data):
    if not isinstance(data, dict) or not {'extension', 'name'} <= data.keys() <= {
        'extension',
        'name',
        'grammar',
        'defines',
        'calls',
    }:
        raise ValueError('Expected an extension, name and grammar or literal rules')
    if any(not isinstance(v, str) or not re.fullmatch(r'[\w-]{1,36}', v) for v in data.values()):
        raise ValueError('Literal keywords only, no scripts, patterns or imports')
    if data['extension'].lower() in EXTENSIONS or not data['extension'].islower():
        raise ValueError('Choose a new lower-case extension')
    if data.get('grammar') not in GRAMMARS and ('grammar' in data or 'defines' not in data):
        raise ValueError('Unknown grammar or missing definition keyword')
    return data


def packs(db, project):
    # A formerly custom suffix can become built-in after an upgrade. Retain the
    # original row, but never activate it or reject the entire project's index.
    return {
        ext: validate_pack(json.loads(rules))
        for ext, rules in db.execute('SELECT ext,rules FROM cx_packs WHERE project=?', (project,))
        if ext not in EXTENSIONS
    }


def literal(pack, text):
    out = Analysis(pack['name'], 1)
    owner = None
    for n, line in enumerate(text.splitlines(), 1):
        fields = line[:256].strip().split(None, 2)
        if len(fields) < 2 or not re.fullmatch(r'[\w$]{1,120}', fields[1]):
            continue
        key, symbol = fields[:2]
        if key == pack.get('defines'):
            if owner:
                out.definitions.append((*owner, n - 1))
            owner = (symbol, n)
        elif owner and key == pack.get('calls'):
            out.calls.append((*owner, n, symbol))
        if len(out.definitions) + len(out.calls) >= 12000:
            out.issues.append('rule_limit')
            break
    if owner:
        out.definitions.append((*owner, max(owner[1], text.count('\n') + 1)))
    return out
