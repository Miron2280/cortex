"""Только чтение через настроенный и разрешённый в Hermes сервер gitlab."""
import asyncio
import json
import sys


async def read(repo_id,pipeline_id,deploy=0):
    from tools.mcp.config import _load_mcp_config
    from tools.mcp.client import MCPServerTask
    config=_load_mcp_config().get('gitlab')
    if not config or config.get('enabled') is not True:
        raise ValueError('gitlab disabled')
    if config.get('command')=='npx':
        config=dict(config,env={**config.get('env',{}),'npm_config_offline':'true','npm_config_ignore_scripts':'true'})
    server=MCPServerTask('gitlab')

    async def get(tool,fields,**params):
        if server.session is None:
            raise RuntimeError('gitlab offline')
        result=await server.session.call_tool(tool,dict(project_id=str(repo_id),jmespath=fields,**params))
        if getattr(result,'is_error',getattr(result,'isError',True)):
            raise ValueError('mcp_error')
        data=json.loads(result.content[0].text)
        if isinstance(data,dict) and 'result' in data:
            data=json.loads(data['result']) if isinstance(data['result'],str) else data['result']
        return data

    try:
        await server.start(config)
        project=await get('get_project','{id:id,http:http_url_to_repo,ssh:ssh_url_to_repo}')
        if server.session is None:
            raise RuntimeError('gitlab offline')
        names={tool.name for tool in (await server.session.list_tools()).tools}
        if 'get_pipeline' not in names and 'discover_tools' in names:
            await server.session.call_tool('discover_tools',dict(category='pipelines'))
        run=await get('get_pipeline','{id:id,project_id:project_id,sha:sha,ref:ref,status:status,source:source}',
                      pipeline_id=str(pipeline_id))
        result=dict(project=project,pipeline=run)
        if deploy:
            if 'discover_tools' in names and 'get_pipeline_job' not in {t.name for t in (await server.session.list_tools()).tools}:
                await server.session.call_tool('discover_tools',dict(category='ci'))
            result['deploy']=await get('get_pipeline_job',
                '{id:id,name:name,status:status,stage:stage,ref:ref,pipeline:pipeline.id,sha:commit.id,project:pipeline.project_id}',
                job_id=str(deploy))
        return result
    finally:
        await server.shutdown()


if __name__=='__main__':
    try:
        info=asyncio.run(asyncio.wait_for(read(*map(int,sys.argv[1:])),timeout=30))
    except Exception as exc:
        info={'error':type(exc).__name__}
    print(json.dumps(info))
