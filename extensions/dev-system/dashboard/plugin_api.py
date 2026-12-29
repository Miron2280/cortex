"""Единственный GET. Hermes импортирует этот файл отдельно от Python-пакета."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import re

from fastapi import APIRouter, Request, Response

spec = spec_from_file_location('dev_system_bridge', Path(__file__).resolve().parents[1] / '__init__.py')
if not spec or not spec.loader:
    raise ImportError('Не найден адаптер Dev System')
bridge = module_from_spec(spec)
spec.loader.exec_module(bridge)
router = APIRouter()


@router.get('/snapshot')
def snapshot(request: Request, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    if not request.client or request.client.host not in ('127.0.0.1', '::1', 'localhost'):
        response.status_code = 403
        return {'error': 'local'}
    q = request.query_params
    project = q.get('project', '')
    if len(q.multi_items()) != len(q) or len(project) > 60:
        response.status_code = 400
        return {'error': 'query'}
    # Старые клиенты с параметрами журнала не смешиваем с проекцией проекта.
    if 'view' in q or not {'task','offset','part'}.intersection(q):
        view = q.get('view', 'project')
        roots = q.get('roots', '')
        lookup, node = q.get('lookup', ''), q.get('node', '0')
        if (set(q) - {'project','view','roots','lookup','node'} or
                view not in ('project','links','quality','knowledge','costs','reads') or
                (not project and view != 'project') or
                (roots and (project or not re.fullmatch(r'[0-9a-f]{16}(?:\.[0-9a-f]{32}){1,32}', roots))) or
                (lookup and (view != 'links' or not re.fullmatch(r'[0-9a-f]{16}\.[0-9a-f]{32}', lookup))) or
                not re.fullmatch('[0-9]{1,15}', node) or (node != '0' and not lookup)):
            response.status_code = 400
            return {'error':'query'}
        return bridge.read_local(project=project, view=view, roots=roots, lookup=lookup, node=int(node))
    if set(q) - {'project','task','offset','part'}:
        response.status_code = 400
        return {'error': 'query'}
    task = q.get('task', '')
    offset, part = q.get('offset', '0'), q.get('part', '0')
    if (len(project) > 60 or len(task) > 80 or (task and not project) or
            any(not s.isascii() or not s.isdecimal() or len(s) > 7 for s in (offset, part))):
        response.status_code = 400
        return {'error': 'query'}
    return bridge.read_local(project=project, task=task, offset=int(offset), part=int(part))
