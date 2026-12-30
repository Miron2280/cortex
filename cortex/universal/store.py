"""Source-local evidence and rebuildable syntax. No SQL or raw source in facts."""

import json
import re
from cortex.universal.model import Fact
from cortex.universal.registry import builtin_language

MAX_BYTES = 4_000_000
SCHEMA = """
CREATE TABLE IF NOT EXISTS cx_analysis(fid INTEGER PRIMARY KEY,language TEXT,level INTEGER,
 encoding TEXT,issues TEXT,version INTEGER);
CREATE TABLE IF NOT EXISTS cx_edges(fid INTEGER,src TEXT,rel TEXT,dst TEXT,line INTEGER,
 status TEXT,analyzer TEXT);
CREATE INDEX IF NOT EXISTS cx_src ON cx_edges(src,fid);
CREATE INDEX IF NOT EXISTS cx_dst ON cx_edges(dst,fid);
CREATE INDEX IF NOT EXISTS cx_fid ON cx_edges(fid);
CREATE TABLE IF NOT EXISTS cx_packs(project TEXT,ext TEXT,rules TEXT,PRIMARY KEY(project,ext));
CREATE TABLE IF NOT EXISTS cx_external(project TEXT,revision TEXT,provider TEXT,path TEXT,
 src TEXT,rel TEXT,dst TEXT,line INTEGER,status TEXT,analyzer TEXT);
CREATE INDEX IF NOT EXISTS cx_external_project ON cx_external(project,revision,provider);
CREATE TABLE IF NOT EXISTS cx_checks(project TEXT,task TEXT,label TEXT,version INTEGER,
 revision TEXT,receipt TEXT,body TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(project,task,label,version));
CREATE TABLE IF NOT EXISTS cx_skips(project TEXT PRIMARY KEY,skipped INTEGER);
"""
STATUS = {'VERIFIED', 'OBSERVED', 'DECLARED', 'INFERRED', 'AMBIGUOUS', 'UNRESOLVED', 'HYPOTHESIS'}


def decode(raw):
    try:
        if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
            return raw.decode('utf-16'), 'utf-16'
        return raw.decode('utf-8-sig'), 'utf-8'
    except UnicodeError:
        try:
            return raw.decode('cp1251'), 'cp1251?'
        except UnicodeError:
            return '', 'binary'


def valid(text):
    from cortex.index.store import clean

    return (
        isinstance(text, str)
        and 0 < len(text) <= 350
        and clean(text) == text
        and not re.search(
            r'[\x00-\x1f\u202a-\u202e\u2066-\u2069]|://|[?&#=]|\b(?:token|passwd|cookie|secret)\b',
            text,
            re.I,
        )
    )


def row(fact, path):
    src, rel, dst, line, status, analyzer = (
        fact.source,
        fact.relation,
        fact.target,
        fact.line,
        fact.status,
        fact.analyzer or 'syntax',
    )
    if rel == 'CALLS_HTTP' and isinstance(dst, str):
        # Distinguish origins without persisting raw authorities, credentials or URLs.
        absolute = re.fullmatch(
            r'http:([A-Z]+) (https?://[\w.-]+(?::\d{1,5})?)(/[\w/{}.:*~<>-]{0,200})', dst
        )
        if absolute:
            from hashlib import sha256

            method, authority, route = absolute.groups()
            dst = f'http:{method} origin:{sha256(authority.encode()).hexdigest()[:24]}{route}'
    if (
        not all(map(valid, (src, dst, rel, analyzer)))
        or not re.fullmatch('[A-Z_]{1,48}', rel)
        or type(line) != int
        or not 1 <= line <= 2**31
        or status not in STATUS
    ):
        return None
    return (
        'file:' + path if src == '@file' else src,
        rel,
        'file:' + path if dst == '@file' else dst,
        line,
        status,
        analyzer,
    )


def redact(text):
    """Hide secret-like keys, their indented values and PEM bodies without moving lines."""
    from cortex.index.store import clean

    hidden = '[скрыто]'
    block = False
    parent = None
    for line in text.splitlines():
        start = line.lstrip()
        indent = len(line) - len(start)
        if '-----BEGIN ' in line:
            block = True
        if block:
            if '-----END ' in line:
                block = False
            yield hidden
            continue
        if parent is not None:
            if (
                not start
                or start.startswith('#')
                or indent > parent
                # YAML permits an indentless sequence, including a bare item marker.
                or (indent == parent and re.match(r'^-(?:\s|$)', start))
            ):
                yield hidden
                continue
            parent = None
        if clean(line) != line or re.search(
            r'(?i)\b(?:token|bearer|cookie|credentials?|connectionstring|private[_-]?key|client[_-]?secret)\b',
            line,
        ):
            # Include YAML folded/literal blocks, nested mappings and list items.
            if ':' in line or '=' in line:
                parent = indent
            yield hidden
        else:
            yield line


def index_file(db, fid, path, raw, pack=None):
    from cortex.index import graph, symbols
    from cortex.universal.worker import request

    text, encoding = decode(raw)
    issues = []
    if '\0' in text or encoding == 'binary' or re.search('[\x01-\x08\x0e-\x1f]', text):
        text, encoding = '', 'binary'
        issues.append('binary')
    if encoding == 'cp1251?':
        issues.append('encoding_guessed')
    # Redact before handing input to ANY provider; preserve line numbers.
    raw_lines = text.splitlines()
    lines = list(redact(text))
    if lines != raw_lines:
        issues.append('redacted')
    text = '\n'.join('' if s == '[скрыто]' else s for s in lines) + '\n'
    # Git, worktree overlays and folder/ZIP scans all select their provider here.
    builtin = builtin_language(path)
    if builtin is not None:
        pack = None
    lang = pack['name'] if pack else (builtin or 'text')
    level = 0
    defs = []
    refs = []
    facts = []
    if encoding != 'binary':
        data = text.encode('utf8')
        if path.rsplit('.', 1)[-1] in symbols.GRAMMARS and len(data) <= 600000:
            unbound = []
            defs, refs, partial = symbols.parse(path, data, unbound)
            facts.extend(
                Fact(
                    'symbol:' + owner, 'CALLS', 'symbol:' + callee, line, 'UNRESOLVED', 'syntax:' + lang
                )
                for owner, line, callee in unbound
            )
            if path.endswith('.py'):
                from cortex.quality.metrics import fingerprints

                clones, failed = fingerprints(data)
                partial = partial or failed
                db.executemany('INSERT INTO clones VALUES(?,?,?,?)', [(fid, *c) for c in clones])
            if partial:
                issues.append('syntax_error')
            level = 2
            facts.extend(
                Fact(
                    'symbol:' + owner,
                    kind.upper() + 'S',
                    'symbol:' + callee,
                    line,
                    'INFERRED',
                    'syntax:' + lang,
                )
                for owner, _, line, kind, _, callee in refs
            )
        elif lang in ('python', 'typescript', 'tsx'):
            issues.append('generic_syntax_only')
        if lang == 'markdown':
            level = 1
            for i, line in enumerate(lines, 1):
                if line.startswith('# '):
                    facts.append(
                        Fact('@file', 'DOCUMENTS', 'topic:' + line[2:100], i, 'DECLARED', 'markdown')
                    )
        extra = request(path, text, pack) if text.strip() and lang != 'markdown' else []
        for item in extra:
            level = max(level, item.level)
            issues.extend(item.issues)
            defs.extend(
                (s, a, b)
                for s, a, b in item.definitions
                if re.fullmatch(r'[\w$]{1,120}', s) and valid(s)
            )
            facts.extend(item.facts)
            local = set(item.local_calls) if lang == 'javascript' else set()
            if local:
                from collections import Counter
                counts = Counter(name for name, _, _ in defs)
            else:
                counts = {}
            for i, (owner, start, line, target) in enumerate(item.calls):
                if not valid(owner) or not valid(target):
                    continue
                hint = path if i in local and counts.get(target) == 1 else ''
                refs.append((owner, start, line, 'candidate', hint, target))
                facts.append(
                    Fact(
                        'symbol:' + owner,
                        'CALLS',
                        'symbol:' + target,
                        line,
                        'INFERRED',
                        'syntax:' + lang,
                    )
                )
    # Different AST nodes can share a name and a one-line span. Keep multiplicity.
    defs = [d for d in defs if valid(d[0])]
    refs = [r for r in refs if valid(r[0]) and valid(r[-1])]
    facts.extend(
        Fact('@file', 'DEFINES', 'symbol:' + symbol, start, 'DECLARED', 'syntax:' + lang)
        for symbol, start, _ in defs
    )
    rows = set()
    for fact in facts:
        record = row(fact, path)
        if record:
            rows.add(record)
        else:
            issues.append('filtered_evidence')
    if len(rows) > 30000:
        issues.append('fact_limit')
    db.executemany(
        'INSERT INTO cx_edges VALUES(?,?,?,?,?,?,?)', ((fid, *r) for r in sorted(rows)[:30000])
    )
    db.executemany('INSERT INTO symbols VALUES(?,?,?,?)', ((fid, *d) for d in defs))
    db.executemany('INSERT INTO refs VALUES(?,?,?,?,?,?,?)', ((fid, *r) for r in refs))
    if level >= 2 or defs:
        # parsed.partial is the syntax flag; content filtering is tracked separately.
        syntax_partial = bool(set(issues) - {'redacted', 'filtered_evidence'})
        db.execute('INSERT INTO parsed VALUES(?,?,?)', (fid, graph.VERSION, int(syntax_partial)))
    flags = sorted(
        set(s if re.fullmatch(r'[\w:-]{1,70}', s) else 'provider_incomplete' for s in issues)
    )[:20]
    db.execute(
        'INSERT INTO cx_analysis VALUES(?,?,?,?,?,?)',
        (fid, lang, level, encoding, json.dumps(flags), graph.VERSION),
    )
    return '\n'.join(x[:500] for x in lines)
