"""Вызывается только явной CLI-командой в Python установленного Hermes, без инструментов."""
import json
import sys


def run(request):
    from agent.auxiliary_client import resolve_provider_client
    from hermes_cli.config import load_config
    config=load_config()['model']
    if config.get('provider')!='openai-codex' or not config.get('default'):
        raise ValueError('provider_not_pinned')
    client,model=resolve_provider_client(provider='openai-codex',model=config['default'])
    if client is None or type(client).__name__!='CodexAuxiliaryClient' or model!=config['default']:
        raise ValueError('provider_unavailable')
    response=client.chat.completions.create(model=model,timeout=request['timeout'],messages=[
        dict(role='system',content=request['policy']),dict(role='user',content=request['packet'])])
    item=response.choices[0].message
    usage=response.usage
    details=getattr(usage,'prompt_tokens_details',None)
    bill=dict(input_total=getattr(usage,'prompt_tokens',None),
              cached=getattr(details,'cached_tokens',None),output=getattr(usage,'completion_tokens',None))
    if not item.content or getattr(item,'tool_calls',None):
        raise ValueError('no_text')
    return dict(model=model,usage=bill,text=item.content)


if __name__=='__main__':
    try:
        output=run(json.loads(sys.stdin.buffer.read(200000)))
    except Exception as exc:
        output={'error':type(exc).__name__}
    print(json.dumps(output,ensure_ascii=True))
