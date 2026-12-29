"""Явный маршрут запроса. Внешний ключ живёт только в окружении CLI."""
import http.client
import json
import os
import re

HOST = 'openrouter.ai'
FAMILIES = ('anthropic', 'deepseek', 'qwen', 'moonshotai', 'z-ai', 'minimax')


def destination(model=''):
    if model == '':
        return {'provider': 'openai-codex'}
    if not isinstance(model, str) or not re.fullmatch(r'[a-z0-9-]+/[A-Za-z0-9][A-Za-z0-9._-]{0,95}', model):
        raise ValueError('Укажите точное имя семейства и модели')
    if model.split('/')[0] not in FAMILIES:
        raise ValueError('Маршрут не разрешён')
    return {'provider': 'openrouter', 'model': model, 'host': HOST,
            'policy': {'allow_fallbacks': False, 'data_collection': 'deny', 'zdr': True},
            'max_tokens': 4096}


def credential():
    key = os.environ.get('OPENROUTER_API_KEY', '')
    if not key or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
        raise ValueError('Нужен OPENROUTER_API_KEY в окружении запуска')
    return key


def _request(method, path, timeout, body=None, key=None):
    headers = {'Accept': 'application/json'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    payload = None
    if body is not None:
        headers['Content-Type'] = 'application/json'
        payload = json.dumps(body, ensure_ascii=False).encode('utf-8')
    import urllib.error
    import urllib.request

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    try:
        req = urllib.request.Request('https://' + HOST + path, data=payload, headers=headers, method=method)
        with urllib.request.build_opener(NoRedirect).open(req, timeout=timeout) as response:
            if response.status != 200:
                raise RuntimeError(f'OpenRouter HTTP {response.status}; повтор не выполнен')
            limit = 320_000 if method == 'POST' else 16_000_000
            raw = response.read(limit + 1)
        if len(raw) > limit:
            raise RuntimeError('Слишком большой ответ OpenRouter')
        result = json.loads(raw)
        if not isinstance(result, dict) or 'error' in result:
            raise RuntimeError('OpenRouter вернул ошибку')
        return result
    except urllib.error.HTTPError as error:
        error.close()
        raise RuntimeError(f'OpenRouter HTTP {error.code}; повтор не выполнен') from None
    except (OSError, http.client.HTTPException, ValueError):
        raise RuntimeError('Ответ OpenRouter не подтверждён, повтор не выполнен') from None


def catalog():
    rows = _request('GET', '/api/v1/models', 20).get('data', [])
    available = {k: [] for k in FAMILIES}
    for row in rows:
        if not isinstance(row, dict) or 'tools' not in (row.get('supported_parameters') or []):
            continue
        try:
            route = destination(row.get('id') or '')
        except ValueError:
            continue
        if 'model' in route:
            available[route['model'].split('/')[0]].append(route['model'])
    return {'models': available, 'key_in_env': bool(os.environ.get('OPENROUTER_API_KEY')),
            'verified': 'public catalog only; not authentication, billing or route availability'}


def completion(model, policy, text, timeout) -> dict:
    route = destination(model)
    if not model or not 1 < timeout <= 100:
        raise ValueError('Неверные параметры внешнего запроса')
    body = dict(model=model, messages=[dict(role='system', content=policy),
                dict(role='user', content=text)], provider=route['policy'],
                stream=False, max_tokens=route['max_tokens'])
    result = _request('POST', '/api/v1/chat/completions', timeout, body, credential())
    try:
        choice = result['choices'][0]
        message = choice['message']
        content = message['content']
        valid = (result['model'] == model and choice['finish_reason'] == 'stop'
                 and not message.get('tool_calls') and not message.get('function_call')
                 and isinstance(content, str) and 0 < len(content) <= 120000)
        usage = result.get('usage') or {}
        details = usage.get('prompt_tokens_details') or {}
        bill = {'input_total': usage.get('prompt_tokens'), 'output': usage.get('completion_tokens'),
                'cached': details.get('cached_tokens')}
    except (AttributeError, KeyError, TypeError, IndexError):
        raise RuntimeError('Некорректный ответ модели') from None
    if not valid or any(v is not None and (type(v) is not int or v < 0) for v in bill.values()):
        raise RuntimeError('Маршрут, формат или счётчики не совпали')
    return dict(model=model, text=content, usage=bill)
