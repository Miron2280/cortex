"""Навигация без доступа к данным пользователя."""
import asyncio
import tempfile
from scripts.smoke_tasks import client,fixture


async def main():
    with tempfile.TemporaryDirectory() as folder:
        sha=fixture(folder)
        async with client(folder) as read:
            page=await read('impact',project='sample',symbol='step')
            assert page['definitions'][0]['incoming'][0]['owner']=='route'
            brief=await read('context',project='sample',task='step',expected_sha=sha)
            assert brief['workspace']['state']=='matches'
            await read('inspect_file',project='sample',path='../.env',deny=True)
            wrong=await read('context',project='sample',task='step',expected_sha='0'*40)
            assert 'blocked' in wrong and 'code' not in wrong
    print('MCP navigation OK')


if __name__=='__main__':
    asyncio.run(asyncio.wait_for(main(),timeout=45))
