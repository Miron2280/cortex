"""Настоящий локальный MCP stdio и CLI на одной временной базе."""
import asyncio
import json
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from tests.test_dispatch import Sandbox, future


class Stdio(Sandbox):
    def test_stdio(self):
        asyncio.run(asyncio.wait_for(self.exercise(),timeout=35))

    async def exercise(self):
        params=StdioServerParameters(command=sys.executable,
            args=[str(Path(__file__).resolve().parents[1] / 'dev.py'),'--data',str(self.folder),'serve'])
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            names={x.name for x in (await client.list_tools()).tools}
            self.assertIn('workbench',names)
            self.assertFalse(names.intersection({'accept','dispatch','worker','import-ci'}))

            async def invoke(tool='workbench',deny=False,**args):
                result=await client.call_tool(tool,dict(project='demo',**args))
                self.assertEqual(bool(getattr(result,'isError')),deny)
                if deny:
                    return {}
                return json.loads(getattr(result.content[0],'text'))

            for operation in ('dispatch','shell','accept','import-ci','develop','verify','adopt','gitlab-ci','confirm-live','collect'):
                await invoke(operation=operation,params={},deny=True)
            refs=await invoke(operation='pyrefs',params=dict(path='sample.py',symbol='sample',line=1))
            self.assertEqual(refs['engine'],'python ast')
            self.assertTrue(refs['total'])
            contracts=await invoke(operation='contracts',params=dict(path='sample.py'))
            self.assertIn('links',contracts)
            cost=await invoke(operation='efficiency',params=dict(paths=['sample.py'],task='T'))
            self.assertGreater(cost['totals']['git_bytes'],0)
            await invoke(operation='pyrefs',params=dict(path='../sample.py',symbol='sample',line=1),deny=True)
            green=await invoke(operation='preview',params=dict(text='Создай новый продукт с нуля'))
            self.assertEqual(green['route'],'product')
            proposal=await invoke(operation='propose',params=dict(id='fleet',text='Создай новый продукт'))
            self.assertEqual(proposal['state'],'discovery')
            await invoke(operation='materialize',params={},deny=True)
            preview=await invoke(operation='preview',params=dict(text='Исправь результат поиска'))
            job=await invoke(operation='start',params=dict(task='MANAGED',mode='fix',goal='Исправь результат поиска',
                expected_sha=self.sha,items=preview['items']))
            self.assertEqual(job['next'],'assign')
            self.assertEqual((await invoke(operation='inbox',params={}))['items'][0]['task'],'MANAGED')
            self.assertEqual((await invoke(operation='flow',params=dict(task='MANAGED')))['version'],3)
            await invoke('task_update',task='T',version=1,expected_sha=self.sha,
                         changes=[dict(op='source',id='R1',note='Сверить список')])
            state=await invoke('task_status',task='T')
            self.assertEqual(state['coverage']['missing'],['R1'])
            await invoke('task_update',task='T',version=2,expected_sha=self.sha,
                         changes=[dict(op='accept',note='Запрещено')],deny=True)
            row=await invoke(operation='enqueue',params=dict(task='T',expected_sha=self.sha,
                             job='task_report',deadline=future()))
            result=await asyncio.to_thread(self.cli,'dispatch','--until',future())
            self.assertEqual(result['stop'],'empty')
            jobs=await invoke(operation='jobs',params=dict(id=row['id']))
            self.assertEqual(jobs['items'][0]['state'],'done')
            self.assertEqual(jobs['items'][0]['result']['board']['status'],'in_progress')
            self.assertEqual((await invoke('task_status',task='T'))['version'],2)
