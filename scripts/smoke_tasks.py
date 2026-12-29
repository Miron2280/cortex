"""Проверка двух независимых stdio-процессов с временным Git, без реальных проектов."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import subprocess
from contextlib import asynccontextmanager,closing
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
from cortex.index.store import connect,index
from cortex.integrations.clients import TOOLS


@asynccontextmanager
async def client(folder):
    params=StdioServerParameters(command=sys.executable,
        args=[str(Path(__file__).resolve().parents[1] / 'dev.py'),'--data',str(folder),'serve'])
    async with stdio_client(params) as (r,w), ClientSession(r,w) as c:
        await c.initialize()
        assert TOOLS=={t.name for t in (await c.list_tools()).tools}
        async def invoke(tool,deny=False,**args):
            response=await c.call_tool(tool,args)
            assert bool(getattr(response,'isError'))==deny,tool
            if not deny:
                return json.loads(getattr(response.content[0],'text'))
            return {}
        yield invoke


def fixture(folder):
    repo=Path(folder)/'repo'
    repo.mkdir()
    def git(*args):
        subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',*args],
                       cwd=repo,check=True,capture_output=True,timeout=10)
    git('init','-q')
    (repo/'flow.py').write_bytes(b'def step(): return 1\ndef route(): return step()\n')
    git('add','flow.py');git('commit','-qm','fixture')
    with closing(connect(folder)) as db:
        return index(db,'sample',repo,'HEAD')['sha']


async def main():
    with tempfile.TemporaryDirectory() as folder:
        sha=fixture(folder)
        opts: dict=dict(project='sample',task='FIX-1')
        async with client(folder) as first,client(folder) as second:
            info=await second('workbench',operation='health',params={})
            assert info['projects']==['sample']
            await second('resume',deny=True)
            request: dict=dict(**opts,expected_sha=sha,version=0,changes=[
                dict(op='create',id='research',note='Find the route'),
                dict(op='requirement',id='R1',note='Resolve the caller'),
                dict(op='question',id='Q1',note='Which format?')])
            await first('task_update',**request)
            await second('task_update',deny=True,**request)
            state=await second('workbench',operation='handover',project='sample',params={'task':'FIX-1'})
            assert state['question']['id']=='Q1' and state['version']==3
            await second('task_update',**opts,expected_sha=sha,version=3,
                         changes=[dict(op='answer',id='Q1',note='Return path and line')])
            assert (await first('task_status',**opts))['pending']=={'R1':'open'}
        async with client(folder) as reopened:
            state=await reopened('task_status',**opts)
            assert state['version']==4 and state['items']['Q1']['state']=='answered'
        print('MCP handoff OK: version 4, duplicate rejected, reopened')


if __name__=='__main__':
    asyncio.run(asyncio.wait_for(main(),timeout=60))
