"""Локальные настройки MCP и проверка транспорта без ключей и модели."""
import asyncio
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import sys
from contextlib import closing

CLIENTS = ('claude','codex','hermes')
TOOLS = {'search','impact','inspect_file','context','record','resume',
         'task_status','task_update','quality','usage','workbench'}


def local_spec(folder) -> dict:
    return {'command': str(Path(sys.executable).absolute()),
            'args': [str(Path(__file__).resolve().parents[2] / 'dev.py'), '--data',
                     str(Path(folder).resolve()), 'serve']}


def connection(folder,client,ssh_host='',shell='auto') -> dict:
    if client not in CLIENTS:
        raise ValueError('Неизвестный клиент')
    spec: dict=local_spec(folder)
    name='devsystem'
    if ssh_host:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,62}',ssh_host):
            raise ValueError('Нужен безопасный псевдоним из SSH config')
        name='devsystem-remote'
        spec=dict(command='ssh',args=['-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
                                      '-o','ClearAllForwardings=yes','-o','ForwardAgent=no',
                                      ssh_host,'cortex-mcp'])
    prefix={'hermes':['hermes','mcp','add',name,'--command',spec['command'],'--args'],
            'claude':['claude','mcp','add','--transport','stdio','--scope','user',name,'--',spec['command']],
            'codex':['codex','mcp','add',name,'--',spec['command']]}[client]
    argv=prefix+spec['args']
    if any(any(c in item for c in '\r\n\0') for item in argv):
        raise ValueError('Некорректный путь')
    if shell=='auto':
        shell='powershell' if os.name=='nt' else 'sh'
    render=shlex.join(argv) if shell=='sh' else '& '+' '.join("'"+a.replace("'","''")+"'" for a in argv)
    return dict(name=name,client=client,transport='stdio',target='ssh' if ssh_host else 'local',
                install=render,check=f'{client} mcp '+('test ' if client=='hermes' else 'get ')+name,
                configuration=spec,changed=False)


def health(folder,name) -> dict:
    from cortex.index.brief import workspace
    from cortex.index.store import project
    file=Path(folder).resolve()/'local.db'
    result: dict=dict(service='cortex',project=name,storage='sqlite',registered=False)
    if not file.is_file():
        return dict(result,state='uninitialized')
    with closing(sqlite3.connect(file.as_uri()+'?mode=ro',uri=True,timeout=3)) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        if not name:
            return dict(result,state='choose_project',projects=[r[0] for r in db.execute(
                'SELECT name FROM projects ORDER BY name LIMIT 100')])
        p=project(db,name)
        state=workspace(p)
        result.update(registered=True,sha=p['sha'],workspace={k:v for k,v in state.items() if k!='root'})
    return result


def require_project(action,name,operation=''):
    from cortex.workflow import products
    if not name and not (action=='workbench' and operation in {'preview','health',*products.OPERATIONS}):
        raise ValueError('Укажите project явно; список: workbench health')


async def probe(folder,project='') -> dict:
    from mcp import ClientSession,StdioServerParameters
    from mcp.client.stdio import stdio_client
    path=Path(folder).resolve()/'local.db'
    if not path.is_file():
        raise ValueError('Сначала зарегистрируйте проект: --project NAME index DIRECTORY HEAD')
    # Не исполняем команду из стороннего конфига.
    async with stdio_client(StdioServerParameters(**local_spec(folder))) as streams, ClientSession(*streams) as session:
        await session.initialize()
        found={item.name for item in (await session.list_tools()).tools}
        reply=await session.call_tool('workbench',{'operation':'health','params':{},'project':project})
    if found!=TOOLS or getattr(reply,'is_error',getattr(reply,'isError',True)) or not reply.content:
        raise RuntimeError('Не совпал контракт MCP или неизвестен проект')
    state=json.loads(getattr(reply.content[0],'text'))
    if state['project']!=project or state['service']!='cortex' or (project and not state['registered']):
        raise RuntimeError('Не совпал проект или сервис')
    return dict(database=str(path),transport='stdio',tools=sorted(found),state=state,
                model_called=False,client_login='not_checked',openrouter_env=bool(os.getenv('OPENROUTER_API_KEY')))


def register(commands):
    setup=commands.add_parser('connect',help='Вывести подключение без изменения настроек')
    setup.add_argument('client',choices=CLIENTS)
    setup.add_argument('--ssh-host',default='')
    setup.add_argument('--shell',choices=('auto','sh','powershell'),default='auto')
    commands.add_parser('doctor',help='Проверить реальный локальный MCP без модели')
    commands.add_parser('models',help='Открытый каталог OpenRouter без ключа и авторизации')


def handle(action,folder,project,options):
    if action=='connect':
        return connection(folder,**options)
    if action=='models':
        from cortex.agents.model_routes import catalog
        return catalog()
    return asyncio.run(asyncio.wait_for(probe(folder,project),timeout=45))
