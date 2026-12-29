"""GitLab MCP: читаем ветки, публикуем только явно запрошенный draft и перечитываем по IID."""
import asyncio
import json
import sys


async def execute(req):
    from importlib import import_module
    _load_mcp_config=import_module('tools.mcp.config')._load_mcp_config
    MCPServerTask=import_module('tools.mcp.client').MCPServerTask
    config=_load_mcp_config().get('gitlab')
    if not config or config.get('enabled') is not True:
        raise ValueError('gitlab disabled')
    if config.get('command')=='npx':
        config=dict(config,env={**config.get('env',{}),'npm_config_offline':'true','npm_config_ignore_scripts':'true'})
    server=MCPServerTask('gitlab')
    repo=str(req['repo_id'])
    async def invoke(action,fields,**params):
        if server.session is None:
            raise RuntimeError('gitlab unavailable')
        result=await server.session.call_tool(action,dict(project_id=repo,jmespath=fields,**params))
        if getattr(result,'is_error',getattr(result,'isError',True)):
            raise RuntimeError('mcp_error')
        raw=json.loads(result.content[0].text)
        if isinstance(raw,dict) and 'result' in raw:
            raw=json.loads(raw['result']) if isinstance(raw['result'],str) else raw['result']
        return raw
    try:
        await server.start(config)
        if server.session is None:
            raise RuntimeError('gitlab offline')
        names={tool.name for tool in (await server.session.list_tools()).tools}
        if 'discover_tools' in names:
            for key,category in [('get_branch','branches'),('list_merge_requests','merge_requests')]:
                if key not in names:
                    await server.session.call_tool('discover_tools',dict(category=category))
        info=await invoke('get_project','{id:id,http:http_url_to_repo,ssh:ssh_url_to_repo}')
        target=await invoke('get_branch','{sha:commit.id,name:name}',branch_name=req['target'])
        if 'payload' not in req:
            return dict(project=info,target=target)
        data=req['payload']
        if str(info['id'])!=repo or req['origin'] not in (info['http'],info['ssh']) or target['sha']!=req['base']:
            raise ValueError('project_or_base')
        if target['name']!=data['target_branch'] or not data['source_branch'].startswith('dev-system/'):
            raise ValueError('branch')
        source=await invoke('get_branch','{sha:commit.id}',branch_name=data['source_branch'])
        if str(source['sha'])!=req['tip']:
            raise ValueError('tip')
        existing=await invoke('list_merge_requests','[].iid',source_branch=data['source_branch'],
                              target_branch=req['target'],state='opened',scope='all',per_page=2)
        if not isinstance(existing,list) or len(existing)>1:
            raise ValueError('ambiguous')
        if existing:
            iid=existing[0]
        else:
            if req.get('action')!='create_draft' or not sys.stdin.isatty():
                raise ValueError('interactive only')
            confirmation=input()
            if confirmation!='draft '+repo+' '+req['tip']:
                raise ValueError('not confirmed')
            mr=await invoke('create_merge_request','{iid:iid}',**data,draft=True,allow_collaboration=False)
            iid=mr['iid']
        saved=await invoke('get_merge_request','{iid:iid,project:project_id,from:source_branch,to:target_branch,'
                          'state:state,draft:draft,sha:sha,url:web_url,title:title,description:description}',
                          merge_request_iid=str(iid))
        if not (str(saved['project'])==repo and saved['state']=='opened' and saved['draft'] is True
                and saved['from']==data['source_branch'] and saved['to']==data['target_branch']
                and saved['description']==data['description'] and saved['title']==data['title']
                and saved['sha']==req['tip'] and str(saved['iid'])==str(iid)):
            raise ValueError('readback')
        return {k:saved[k] for k in ('iid','state','sha','url','draft')}
    finally:
        await server.shutdown()


if __name__=='__main__':
    try:
        request=json.loads(sys.argv[1])
        output=asyncio.run(asyncio.wait_for(execute(request),timeout=100))
    except Exception as exc:
        output={'error':type(exc).__name__}
    print(json.dumps(output))
