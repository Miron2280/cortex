"""Offline LSP snapshot importer and explicit, trusted CLI-only stdio client."""

import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
from urllib.parse import unquote, urlsplit

from cortex.universal.importers import (MAX_BYTES, MAX_DOCUMENTS, MAX_RECORDS, bound_containers,
                                        identifier, issue, objects, scoped, source_path)
from cortex.universal.model import Analysis, Fact

_LANGUAGES = {
    'py': 'python', 'pyi': 'python', 'js': 'javascript', 'jsx': 'javascriptreact',
    'mjs': 'javascript', 'cjs': 'javascript', 'ts': 'typescript', 'tsx': 'typescriptreact',
    'rs': 'rust', 'rb': 'ruby', 'cs': 'csharp', 'fs': 'fsharp', 'kt': 'kotlin', 'kts': 'kotlin',
    'h': 'c', 'cc': 'cpp', 'cxx': 'cpp', 'hpp': 'cpp', 'sh': 'shellscript', 'yml': 'yaml',
    'md': 'markdown', **{s: s for s in 'c cpp go java lua dart php swift scala html css json yaml '
                         'sql bsl xml vue svelte less scss zig kotlin groovy r'.split()},
}
_MAX_FILES = 128
_MAX_REFERENCES = 256
_MAX_MESSAGE = 4 * 1024 * 1024


def _language(path):
    return _LANGUAGES.get(Path(path).suffix[1:].lower(), 'plaintext')


def _uri_path(uri):
    # Compare as URI paths only. Never resolve a server-supplied path on disk.
    parsed = urlsplit(uri)
    if (parsed.scheme != 'file' or parsed.netloc or parsed.query or parsed.fragment
            or not parsed.path.startswith('/') or not uri.isprintable()):
        raise ValueError('not a local file URI')
    path = unquote(parsed.path, errors='strict')
    return os.path.normcase(path) if os.name == 'nt' else path


def _position(pos):
    pair = pos['line'], pos.get('character', 0)
    if not all(type(v) is int and 0 <= v < 2**31 for v in pair):
        raise ValueError('invalid LSP position')
    return pair


def _symbols(items, depth=0):
    if depth > 64:
        raise ValueError('LSP nesting limit')
    for item in objects(items):
        yield item
        if item.get('children'):
            yield from _symbols(item['children'], depth + 1)


def parse(snapshot: dict, *, client=None) -> dict[str, Analysis]:
    """Use identical normalization for recorded and live document responses."""
    docs, uris, result = {}, {}, {}
    root = snapshot.get('rootUri')
    prefix = _uri_path(root).rstrip('/\\') + os.sep if root else ''
    for doc in objects([snapshot] if 'path' in snapshot else snapshot['documents']):
        path = source_path(doc['path'])
        if path in result or len(result) >= MAX_DOCUMENTS:
            raise ValueError('duplicate or excessive LSP documents')
        docs[path] = doc
        result[path] = Analysis(identifier(doc.get('languageId')) or _language(path), 3)
        if root:
            uri = os.path.normcase(path) if os.name == 'nt' else path
            if prefix + uri in uris:
                raise ValueError('ambiguous LSP document')
            uris[prefix + uri] = path
    if not docs:
        raise ValueError('no LSP documents')

    def locate(location):
        if 'uri' in location:
            try:
                return uris.get(_uri_path(location['uri']))
            except (TypeError, ValueError, AttributeError, UnicodeError):
                return None
        if client is None and 'path' in location:
            return source_path(location['path'])
        return None

    remaining = MAX_RECORDS
    for path, doc in docs.items():
        analysis = result[path]
        items = doc.get('symbols', doc.get('documentSymbols', []))
        for symbol in _symbols(items):
            remaining -= 1
            if remaining < 0:
                raise ValueError('too many LSP symbols')
            name = identifier(symbol['name'].partition('(')[0].strip()).rsplit('.', 1)[-1]
            if not name:
                issue(analysis, 'unsupported symbol name')
                continue
            location = symbol.get('location')
            if location and locate(location) != path:
                issue(analysis, 'symbol outside its document')
                continue
            extent = (location or symbol)['range']
            first = _position(extent['start'])
            last = _position(extent.get('end', extent['start']))
            point = _position(symbol.get('selectionRange', extent)['start'])
            if not first <= point <= last:
                issue(analysis, 'invalid symbol extent')
                continue
            line = point[0] + 1
            key = 'symbol:' + scoped(name, f'lsp:{path}:{point[0]}:{point[1]}')
            analysis.definitions.append((name, first[0] + 1, max(line, last[0] + int(last[1] > 0))))
            analysis.facts.append(Fact('@file', 'DEFINES', key, line, 'VERIFIED', 'lsp'))
            if client is None:
                refs = symbol.get('references', [])
            else:
                refs = client.references(doc['uri'], point, analysis)
            for ref in objects(refs):
                remaining -= 1
                if remaining < 0:
                    raise ValueError('too many LSP references')
                target = locate(ref)
                if target not in result:
                    issue(analysis, 'reference outside selected documents')
                    continue
                at = _position(ref['range']['start'])
                if target != path or at != point:
                    result[target].facts.append(Fact('@file', 'REFERENCES', key, at[0] + 1, 'VERIFIED', 'lsp'))
    for analysis in result.values():
        analysis.facts = list(dict.fromkeys(analysis.facts))
        analysis.definitions = list(dict.fromkeys(analysis.definitions))
    return result


class _Client:
    def __init__(self, process, folders):
        self.reader, self.writer = process.stdout, process.stdin
        self.folders = folders
        self.sequence = 0
        self.messages = 4096
        self.budget = 32 * 1024 * 1024
        self.requests = _MAX_REFERENCES
        self.supported = True

    def send(self, **payload):
        body = json.dumps({'jsonrpc': '2.0', **payload}, ensure_ascii=False).encode()
        self.writer.write(f'Content-Length: {len(body)}\r\n\r\n'.encode() + body)
        self.writer.flush()

    def read(self):
        self.messages -= 1
        length = None
        for _ in range(16):
            header = self.reader.readline(1025)
            if header == b'\r\n':
                break
            if not header.endswith(b'\r\n') or len(header) > 1024:
                raise ValueError('invalid LSP header')
            name, _, size = header.partition(b':')
            if name.lower() == b'content-length':
                if length is not None or not size.strip().isdigit():
                    raise ValueError('invalid LSP content length')
                length = int(size)
        else:
            raise ValueError('too many LSP headers')
        if self.messages < 0 or not length or length > min(self.budget, _MAX_MESSAGE):
            raise ValueError('invalid or excessive LSP input')
        self.budget -= length
        body = self.reader.read(length)
        if len(body) != length:
            raise ValueError('short LSP message')
        bound_containers(body)
        message = json.loads(body.decode('utf-8'))
        if message.get('jsonrpc') != '2.0':
            raise ValueError('invalid JSON-RPC version')
        return message

    def request(self, method, params=None):
        self.sequence += 1
        self.send(id=self.sequence, method=method, params=params)
        while True:
            message = self.read()
            if 'id' not in message:  # diagnostics, logs and other notifications
                continue
            key = message['id']
            if 'method' in message:
                op = message['method']
                if op == 'workspace/configuration':
                    items = message['params']['items']
                    if not isinstance(items, list) or len(items) > 256:
                        raise ValueError('invalid configuration request')
                    self.send(id=key, result=[None] * len(items))
                elif op == 'workspace/workspaceFolders':
                    self.send(id=key, result=self.folders)
                elif op in ('window/workDoneProgress/create', 'window/showMessageRequest'):
                    self.send(id=key, result=None)
                else:
                    self.send(id=key, error={'code': -32601, 'message': 'Unsupported request'})
                continue
            if type(key) is not int or key != self.sequence:
                raise ValueError('unexpected LSP response')
            if 'error' in message:
                if method == 'textDocument/references' and message['error']['code'] == -32601:
                    self.supported = False
                    return None
                raise ValueError('LSP request failed')
            return message['result']

    def references(self, uri, point, analysis):
        if not self.supported or not self.requests:
            issue(analysis, 'reference request limit' if self.supported else 'references unsupported')
            return []
        self.requests -= 1
        response = self.request('textDocument/references', {
            'textDocument': {'uri': uri}, 'position': {'line': point[0], 'character': point[1]},
            'context': {'includeDeclaration': False}})
        if not self.supported:
            issue(analysis, 'references unsupported')
        return response or []

    def run(self, workspace, docs):
        info = self.request('initialize', {
            'processId': None, 'rootUri': workspace.as_uri(), 'workspaceFolders': self.folders,
            'capabilities': {'workspace': {'configuration': True, 'workspaceFolders': True},
                             'textDocument': {'documentSymbol': {'hierarchicalDocumentSymbolSupport': True}}}})
        if not isinstance(info, dict):
            raise ValueError('missing initialize result')
        self.supported = info['capabilities'].get('referencesProvider') is not False
        self.send(method='initialized', params={})
        for doc in docs:
            self.send(method='textDocument/didOpen', params={'textDocument': {
                'uri': doc['uri'], 'languageId': doc['languageId'], 'version': 1, 'text': doc.pop('text')}})
        for doc in docs:
            doc['symbols'] = self.request('textDocument/documentSymbol', {'textDocument': {'uri': doc['uri']}}) or []
        result = parse({'documents': docs, 'rootUri': workspace.as_uri()}, client=self)
        self.request('shutdown')
        self.send(method='exit')
        self.writer.close()
        return result


# A venv redirector can spawn its real interpreter before Popen returns. Gate
# startup in an isolated base interpreter until the job owns the process. Use
# an unbuffered 1-byte handshake, leaving the LSP stream untouched thereafter.
_WINDOWS_GATE = '''
import os, subprocess, sys
if os.read(0, 1) != b'!':
    sys.exit(1)
sys.exit(subprocess.call(sys.argv[1:], stdin=sys.stdin, stdout=sys.stdout,
                         stderr=sys.stderr, shell=False, close_fds=True))
'''


def _windows_job(proc):
    """Group the server and its workers before sending it any source."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    job = wintypes.HANDLE(kernel.CreateJobObjectW(None, None))
    if not job:
        raise OSError('cannot create language server job')
    if not kernel.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle))):
        kernel.CloseHandle(job)
        raise OSError('cannot isolate language server')

    def close():
        # TerminateJobObject is asynchronous: waiting only for the parent can
        # race rmdir while an indexing worker still owns the working directory.
        try:
            if kernel.WaitForSingleObject(job, 2000) != 0:
                raise OSError('language server workers did not exit')
        finally:
            kernel.CloseHandle(job)

    return lambda: kernel.TerminateJobObject(job, 1), close


def _run(command, workspace, docs, timeout):
    home = str(workspace.parent)
    env = {k: os.environ[k] for k in ('SystemRoot', 'WINDIR', 'LANG') if k in os.environ}
    env.update(HOME=home, USERPROFILE=home, TMPDIR=home, TEMP=home, TMP=home, PYTHONNOUSERSITE='1',
               PYTHONSAFEPATH='1', PYTHONDONTWRITEBYTECODE='1', PATH=os.defpath if os.name != 'nt' else '')
    if os.name == 'nt':
        command = [str(Path(sys.base_prefix) / 'python.exe'), '-I', '-S', '-B', '-c', _WINDOWS_GATE, *command]
    # Keep even the selected sources off the server's implicit cwd import path.
    with subprocess.Popen(command, cwd=home, env=env, shell=False, close_fds=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          start_new_session=os.name != 'nt') as proc:
        try:
            if os.name == 'nt':
                kill, close = _windows_job(proc)
            else:
                def kill():
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass

                def close():
                    pass
        except BaseException:
            proc.kill()
            raise
        expired = threading.Event()

        def expire():
            expired.set()
            kill()

        # Interrupt blocked writes, reads, and shutdown alike. No reader threads
        # or unbounded stderr captures survive early exit or malformed output.
        timer = threading.Timer(timeout, expire)
        timer.start()
        try:
            client = _Client(proc, [{'name': 'sources', 'uri': workspace.as_uri()}])
            if os.name == 'nt':
                client.writer.write(b'!')
            result = client.run(workspace, docs)
            if proc.wait():
                raise ValueError('language server exited unsuccessfully')
            return result
        finally:
            timer.cancel()
            timer.join()
            try:
                kill()
            finally:
                close()
            try:
                if proc.stdin is not None:
                    proc.stdin.close()
            except OSError:
                pass  # do not mask a timeout with a broken buffered write
            if expired.is_set():
                raise TimeoutError('language server deadline exceeded') from None


def _copy(root, workspace, paths):
    docs = []
    remaining = MAX_BYTES
    for path in dict.fromkeys(paths):
        source = root
        for part in source_path(path).split('/'):
            source = source / part
            if source.is_symlink() or source.is_junction():
                raise ValueError('linked source path')
        language = _language(path)
        if (language == 'plaintext' or not source.is_file() or not source.resolve().is_relative_to(root)):
            raise ValueError('not an allowed source file')
        with source.open('rb') as stream:
            data = stream.read(min(remaining, 1024 * 1024) + 1)
        if len(data) > min(remaining, 1024 * 1024) or b'\x00' in data:
            raise ValueError('oversized or binary LSP input')
        remaining -= len(data)
        dest = workspace / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open('xb') as out:
            out.write(data)
        docs.append({'path': path, 'uri': dest.as_uri(), 'languageId': language, 'text': data.decode('utf-8')})
    return docs


def collect(command: list[str], root: Path, paths: list[str], *, timeout: float = 20) -> dict[str, Analysis]:
    """Run only an explicitly trusted argv; never use this API for untrusted servers."""
    if (not isinstance(command, list) or not command or not all(isinstance(s, str) for s in command)
            or not isinstance(paths, list) or not 1 <= len(paths) <= _MAX_FILES
            or not math.isfinite(timeout) or not 0 < timeout <= 300):
        raise ValueError('invalid language server parameters')
    exe = Path(command[0])
    if not exe.is_absolute() or str(exe).startswith(('\\\\', '//')):
        raise ValueError('expected absolute local executable')
    root, exe = root.resolve(strict=True), exe.resolve(strict=True)
    if (not exe.is_file() or exe.is_relative_to(root) or exe.suffix.lower() in ('.bat', '.cmd')
            or (os.name == 'nt' and exe.suffix.lower() != '.exe')):
        raise ValueError('expected trusted executable outside the project')
    with tempfile.TemporaryDirectory(prefix='cortex-lsp-') as tmp:
        workspace = Path(tmp).resolve() / 'sources'
        workspace.mkdir()
        docs = _copy(root, workspace, paths)
        try:
            return _run([str(exe), *command[1:]], workspace, docs, timeout)
        except TimeoutError:
            raise
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OSError, OverflowError):
            raise ValueError('language server failed or sent invalid data') from None
