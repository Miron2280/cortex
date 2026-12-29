"""Local-only controls. MCP never chooses executables, source directories or rule packs."""

from contextlib import closing
import json
from pathlib import Path
import re
import sys
import time
from cortex.index.store import clean, connect, project
from cortex.universal.registry import validate_pack
from cortex.universal.store import row
from cortex.universal.model import Fact
from cortex.universal.witness import require, state


def register(commands):
    scan = commands.add_parser('scan-source')
    scan.add_argument('source')
    scan.add_argument('--pack', type=json.loads)
    scan.add_argument('--unknown', action='store_true')
    scan.add_argument('--node', default='')
    scan.add_argument('--symbol', default='')
    pack = commands.add_parser('add-pack')
    pack.add_argument('expected_sha')
    pack.add_argument('rules', type=json.loads)
    external = commands.add_parser('import-analysis')
    external.add_argument('expected_sha')
    external.add_argument('provider', choices=['scip', 'lsp', 'otlp', 'openlineage', 'hypotheses'])
    live = commands.add_parser('collect-lsp')
    live.add_argument('expected_sha')
    live.add_argument('paths', nargs='+')
    live.add_argument('--trusted-command', type=json.loads, required=True)
    watch = commands.add_parser('watch-index')
    watch.add_argument('--interval', type=int, default=10)
    watch.add_argument('--cycles', type=int, default=0)
    distill = commands.add_parser('distill')
    distill.add_argument('--budget', type=int, default=2000)
    return {'scan-source', 'add-pack', 'import-analysis', 'distill', 'collect-lsp', 'watch-index'}


def distill(data, budget) -> dict:
    require(400 <= budget <= 12000 and len(data) <= 2_000_000, 'budget: 400..12000, stdin up to 2 MB')
    from cortex.universal.store import redact

    lines = list(redact(data.decode('utf8', 'replace')))
    priority = re.compile(
        r'(?i)\b(error|fail(?:ed|ure)?|exception|fatal|traceback|warning|panic|ошибка|отказ)\b|^(?:diff --git|@@)'
    )
    selected = {}
    seen = set()
    used = 0
    hidden = 0
    for n, line in sorted(enumerate(lines, 1), key=lambda x: (not priority.search(x[1]), x[0])):
        text = clean(line)
        if (
            text == '[скрыто]'
            or text != line
            or re.search(r'(?i)\b(?:token|cookie|key|auth|passwd)\b|[\x00-\x08\x0e-\x1f]', line)
        ):
            hidden += 1
            continue
        if not text.strip() or text in seen:
            continue
        seen.add(text)
        entry = f'{n}: {text[:300]}' + ('…' if len(text) > 300 else '')
        if used + len(entry) + 1 <= budget:
            selected[n] = entry
            used += len(entry) + 1
    body = '\n'.join(selected.values())
    return dict(
        text=body,
        lines=len(lines),
        omitted=len(lines) - len(selected),
        redacted=hidden,
        input_bytes=len(data),
        output_bytes=len(body.encode()),
        partial=True,
    )


def ingest(db, p, kind, payload):
    project_name, sha = p['name'], p['sha']
    records = []
    filtered = issue_count = 0
    files = {r[0] for r in db.execute('SELECT path FROM files WHERE project=?', (project_name,))}
    if kind == 'hypotheses':
        items = json.loads(payload)
        require(isinstance(items, list) and len(items) <= 100, 'Expected up to 100 hypotheses')
        for item in items:
            require(
                isinstance(item, dict) and set(item) == {'path', 'source', 'relation', 'target', 'line'},
                'Bad hypothesis',
            )
            path = item['path']
            require(path in files, 'Unknown path')
            edge = row(
                Fact(
                    item['source'], item['relation'], item['target'], item['line'], 'HYPOTHESIS', 'agent'
                ),
                path,
            )
            if not edge:
                raise ValueError('Unsafe hypothesis')
            records.append((path, *edge))
    else:
        from cortex.universal import importers

        groups = importers.load(kind, payload) if isinstance(payload, bytes) else payload
        for path, analysis in groups.items():
            require(
                path in files or (path == '@events' and kind in ('openlineage', 'otlp')),
                'Unknown import path',
            )
            issue_count += len(analysis.issues)
            for fact in analysis.facts:
                edge = row(fact, path)
                if edge:
                    records.append((path, *edge))
                else:
                    filtered += 1
                require(len(records) <= 100000, 'Too many facts')
    require(records, 'No usable facts; existing evidence retained')
    with db:
        db.execute('BEGIN IMMEDIATE')
        require(project(db, project_name)['sha'] == sha, 'Snapshot changed during import')
        db.execute(
            'DELETE FROM cx_external WHERE project=? AND revision=? AND provider=?',
            (project_name, sha, kind),
        )
        db.executemany(
            'INSERT INTO cx_external VALUES(?,?,?,?,?,?,?,?,?,?)',
            ((project_name, sha, kind, *record) for record in records),
        )
    return dict(
        provider=kind,
        revision=sha,
        imported=len(records),
        filtered=filtered,
        issues=issue_count,
        basis='External evidence for caller-specified revision',
    )


def watch(db, name, interval, cycles):
    from cortex.agents.continuity import setting, ensure

    require(interval >= 2 and cycles >= 0, 'interval >=2 seconds; cycles >=0')
    rounds = 0
    while True:
        p = project(db, name)
        require(setting(db, p), 'Enable follow explicitly before watch-index')
        ensure(db, name)
        rounds += 1
        if rounds == cycles:
            return dict(project=name, sha=project(db, name)['sha'], cycles=rounds)
        time.sleep(interval)


def execute(folder, name, action, args):
    if action == 'distill':
        return distill(sys.stdin.buffer.read(2_000_001), **args)
    if action == 'scan-source':
        from cortex.universal.sources import scan

        return scan(**args)
    require(name, 'Explicit project required')
    with closing(connect(folder)) as db:
        if action == 'watch-index':
            return watch(db, name, **args)
        p = project(db, name)
        require(p['sha'] == args['expected_sha'], 'Unexpected SHA')
        if action == 'add-pack':
            rules = validate_pack(args['rules'])
            with db:
                db.execute('BEGIN IMMEDIATE')
                require(project(db, name)['sha'] == p['sha'], 'Snapshot changed')
                require(
                    not db.execute(
                        'SELECT 1 FROM cx_packs WHERE project=? AND ext=?', (name, rules['extension'])
                    ).fetchone(),
                    'Pack exists',
                )
                db.execute(
                    'INSERT INTO cx_packs VALUES(?,?,?)', (name, rules['extension'], json.dumps(rules))
                )
            return dict(extension=rules['extension'], next='Reindex this project to apply')
        if action == 'collect-lsp':
            from cortex.universal.lsp import collect

            cmd = args['trusted_command']
            require(
                isinstance(cmd, list) and cmd and all(isinstance(s, str) for s in cmd),
                'Expected an argument array',
            )
            binary = Path(cmd[0])
            root = Path(p['root'])
            require(
                binary.is_absolute()
                and binary.is_file()
                and not binary.resolve().is_relative_to(root)
                and binary.suffix.lower() not in ('.bat', '.cmd'),
                'Use a trusted absolute executable outside this repo',
            )
            require(
                state(p) == 'matches' and 1 <= len(args['paths']) <= 32,
                'Clean worktree, 1..32 paths required',
            )
            for path in args['paths']:
                require(
                    db.execute(
                        'SELECT 1 FROM files WHERE project=? AND path=?', (name, path)
                    ).fetchone(),
                    'Unknown source',
                )
            results = collect(cmd, root, args['paths'])
            require(state(p) == 'matches', 'Changed worktree')
            return ingest(db, p, 'lsp', results)
        data = sys.stdin.buffer.read(16 * 1024 * 1024 + 1)
        require(len(data) <= 16 * 1024 * 1024, 'Maximum import size: 16 MiB')
        return ingest(db, p, args['provider'], data)
