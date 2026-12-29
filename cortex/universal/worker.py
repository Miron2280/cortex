"""One restartable process per indexer. A stalled native grammar cannot hold the DB forever."""

import atexit
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import sys
import threading
from cortex.universal.model import Analysis, Fact
from cortex.universal.registry import language, literal


def analyze(path, text, pack):
    lang = pack.get('grammar', language(path)) if pack else language(path)
    results = []
    if pack and not pack.get('grammar'):
        return [literal(pack, text)]
    # Dispatch data formats by the selected grammar, not a custom extension.
    # The synthetic suffix is only a parser hint; storage always uses the original path.
    routed = path.rsplit('.', 1)[0] + '.' + lang if pack else path
    if lang in ('bsl', 'xml'):
        from cortex.universal import onec

        provider = onec.analyze(routed, text)
        if provider is not None:
            results.append(provider)
    if (
        not results
        and lang not in ('text', 'markdown', 'xml', 'yaml', 'json', 'sql')
        and (
            lang not in ('python', 'typescript', 'tsx')
            or not path.endswith(('.py', '.ts', '.tsx'))
            or len(text.encode()) > 600000
        )
    ):
        from cortex.universal.syntax import extract

        try:
            results.append(extract(lang, text.encode()))
        except (ValueError, LookupError, TypeError, OSError):
            results.append(Analysis(lang, issues=['grammar_unavailable']))
    if not results or lang != 'bsl':
        from cortex.universal import domain

        more = domain.analyze(routed, text)
        if more is not None:
            results.append(more)
    if pack and not results:
        results.append(Analysis(lang, issues=['no_extracted_facts']))
    return results


def main():
    for line in sys.stdin.buffer:
        try:
            results = analyze(*json.loads(line))
            value = json.dumps([asdict(it) for it in results], ensure_ascii=True)
            if len(value) > 12_000_000:
                value = 'null'
        except Exception as exc:
            value = json.dumps(type(exc).__name__)
        print(value, flush=True)


_lock = threading.Lock()
_child = None


@atexit.register
def stop():
    global _child
    child, _child = _child, None
    if child:
        child.kill()
        child.wait(timeout=4)
        child.stdin.close()
        child.stdout.close()


def request(path, text, pack):
    global _child
    root = Path(__file__).resolve().parents[2]
    with _lock:
        if not _child:
            cmd = 'import sys; sys.path.insert(0,sys.argv[1]); from cortex.universal.worker import main; main()'
            _child = subprocess.Popen(
                [sys.executable, '-I', '-u', '-c', cmd, str(root)],
                cwd=root,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        child = _child
        timer = threading.Timer(30, child.kill)
        timer.daemon = True
        timer.start()
        try:
            child.stdin.write(json.dumps([path, text, pack]).encode() + b'\n')
            child.stdin.flush()
            payload = json.loads(child.stdout.readline(12_000_002))
            if not isinstance(payload, list):
                return [Analysis(language(path), issues=['provider_failed'])]
            for row in payload:
                row['facts'] = [Fact(**item) for item in row['facts']]
            return [Analysis(**item) for item in payload]
        except (OSError, ValueError, TypeError):
            stop()
            return [Analysis(language(path), issues=['provider_timeout_or_exit'])]
        finally:
            timer.cancel()
