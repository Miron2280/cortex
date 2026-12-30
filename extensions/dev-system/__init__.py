"""В Hermes нет зависимостей Dev System. Изолируем и их, и одноимённые модули."""
import re
import json
import os
from pathlib import Path
import subprocess

PACKAGE = Path(__file__).resolve().parent
# После копирования пакета в Hermes ядро остаётся в доверенной локальной установке.
ROOT = PACKAGE.parents[1] if PACKAGE.parent.name == 'extensions' else Path.home() / 'dev-system'


def read_local(*, cwd=None, **query):
    local = os.environ.get('LOCALAPPDATA', '')
    if not Path(local).is_absolute() or local.startswith(('\\\\', '//')):
        return {'error': 'database'}
    python = ROOT / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if not python.is_file():
        return {'error': 'runtime'}
    # Не наследуем конфигурацию, ключи или окружение сеанса. В argv нет данных чата.
    env = {k: os.environ[k] for k in ('SystemRoot', 'LOCALAPPDATA') if k in os.environ}
    try:
        result = subprocess.run(
            [str(python), '-IB', str(PACKAGE / 'reader.py')], cwd=ROOT, env=env,
            input=json.dumps(dict(cwd=cwd, **query)).encode('ascii'), stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, check=True, timeout=1.5 if cwd is not None else 5,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {'error': 'runtime'}


def _companion(cwd, op, **payload):
    # Доверенный интерпретатор и каталог ядра, а не каталог пользователя из сообщения.
    python = ROOT / '.venv' / ('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    local = os.environ.get('LOCALAPPDATA','')
    if not Path(local).is_absolute() or local.startswith(('\\\\','//')):
        return {}
    env = {k:os.environ[k] for k in ('SystemRoot','LOCALAPPDATA','APPDATA','PATH','USERPROFILE','HOME') if k in os.environ}
    env.update(GIT_OPTIONAL_LOCKS='0',GIT_NO_LAZY_FETCH='1',GIT_TERMINAL_PROMPT='0',GIT_ALLOW_PROTOCOL='')
    data = json.dumps(dict(cwd=str(cwd),op=op,payload=payload)).encode('ascii')
    out = subprocess.run([str(python),'-IB',str(ROOT / 'cortex' / 'integrations' / 'companion.py')],cwd=ROOT,env=env,input=data,
        stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True,timeout=4 if op=='turn' else 1.5,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    return json.loads(out.stdout)


def classify(user_message):
    # Передаём только категорию и короткие имена, никогда исходный запрос.
    text=user_message[:3000] if isinstance(user_message,str) else ''
    graph=re.search(r'\b(?:зависим|архитект|кто (вызыва|использу)|влияни|граф\b|impact\b|dependencies\b|callers\b)',text,re.I)
    many=re.search(r'решени|истори|повтор|похож|несколько|продолж|контекст|предыдущ|regression',text,re.I)
    # Do not forward arbitrary words from the prompt. Non-ASCII names need an explicit
    # symbol position (call question or inline code).
    words=re.findall(r'(?<![\w/\\.-])[a-zA-Z_]\w{1,63}(?![\w/\\-]|\.\w)',text)
    if graph:
        words += re.findall(r'(?i)(?:кто (?:вызывает|использует)\s+|`)([^\W\d]\w{1,63})(?![\w/\\-]|\.\w)',text)
    names=[s for s in words if not re.search(r'(?i)secret|token|key|auth|passw|credential|парол|секрет|токен|ключ|\d{5}',s)]
    names.sort(key=lambda t:('_' not in t and not any(x.isupper()for x in t),len(t)))
    # Only a fixed topic, never a copy of the user's wording.
    for tag,pattern in (('grades',r'\bгрейд|\bценообразован|установк\w* цен'),
                        ('margin',r'\bмарж'),('commission',r'\bкомисси'),
                        ('gross_profit',r'\bвалов\w* прибыл'),('conversion',r'\bконверси')):
        if re.search(pattern,text,re.I):
            names.insert(0,tag)
    return dict(route='graph' if graph else 'packet' if many else 'git',names=list(dict.fromkeys(names))[:12])


def active(binding,call,args):
    return bool(binding and binding[-1] and call and isinstance(args,dict))


def admit(tool,args):
    if tool!='delegate_task':
        return 1
    if args.get('action','spawn')!='spawn' or not isinstance(args.get('tasks'),list):
        return 0
    return len(args['tasks'])


def completed_ok(status,result):
    if status not in ('ok','success') or not result:
        return False
    try:
        obj=json.loads(result) if isinstance(result,str) else result
    except ValueError:
        return True
    return not isinstance(obj,dict) or not (obj.get('error') or obj.get('success') is False)


def install_tools(ctx,turns,lock):
    def track(*,tool_name='',args=None,session_id='',turn_id='',tool_call_id='',finish=False,
              result=None,status='',**kwargs):
        with lock:
            binding=turns.get((session_id,turn_id))
        if not active(binding,tool_call_id,args) or not binding or args is None:
            return None
        if tool_name not in ('read_file','search_files','delegate_task','patch','write_file','execute_code','terminal','skill_view'):
            return None
        cwd,name,parent,_control=binding
        quantity=admit(tool_name,args)
        if not quantity:
            return None
        try:
            if not parent and str(ctx.session_cwd())!=cwd:
                return None
            path=args.get('path','') if tool_name=='read_file' else ''
            if not isinstance(path,str) or len(path)>512:
                return None
            units=json.dumps([args.get('offset',1),args.get('limit',2000)])
            ok=completed_ok(status,result)
            info=_companion(cwd,'action',session=session_id,parent=parent,project=name,turn=turn_id,
               tool=tool_name,call=tool_call_id,quantity=quantity,path=path,slice=units,finish=finish,ok=ok,
               size=len(result.encode('utf-8')) if isinstance(result,str) else 0)
            if not finish and info.get('action')=='block':
                return {'action':'block','message':str(info['message'])[:250]}
            if finish and info.get('hint') and tool_name=='read_file' and isinstance(result,str):
                obj=json.loads(result)
                if isinstance(obj,dict) and 'error' not in obj:
                    obj['cortex_note']=info['hint']
                    return json.dumps(obj,ensure_ascii=False)
        except Exception:
            return None
        return None

    def received(**kwargs):
        return track(finish=True,**kwargs)

    ctx.register_hook('pre_tool_call',track)
    ctx.register_hook('transform_tool_result',received)


def register(ctx):
    from threading import Lock
    from collections import OrderedDict
    from hashlib import sha256
    lock=Lock()
    turns=OrderedDict()
    previous=OrderedDict()

    def remember(session_id,turn_id,is_first_turn,cwd,name,parent_session_id,text,control):
        key=(session_id,turn_id)
        marker=sha256(text.encode()).digest()
        with lock:
            turns[key]=(str(cwd),name,parent_session_id,control)
            same=previous.get(session_id)==marker and not is_first_turn
            previous[session_id]=marker
            for table in (turns,previous):
                table.move_to_end(key if table is turns else session_id)
                if len(table)>256:
                    table.popitem(last=False)
        return same

    def surface(platform):
        if platform=='local':
            return getattr(ctx,'session_surface',lambda:'')()
        return platform

    def before(*,platform='',session_id='',turn_id='',is_first_turn=False,parent_session_id='',**_):
        platform=surface(platform)
        if platform not in ('desktop','cli') and not (platform=='subagent' and parent_session_id):
            return None
        try:
            cwd=ctx.session_cwd()
            if platform=='subagent' and not cwd:
                cwd=str(Path.home())
            if not cwd:
                return None
            data=_companion(cwd,'turn',session=session_id,parent=parent_session_id,turn=turn_id,**classify(_.get('user_message')))
            name=data.get('project')
            if not name:
                if data.get('error'):
                    return {'context':'Cortex: сверка недоступна. Перед изменениями проверь HEAD и context.'}
                if is_first_turn and platform=='desktop' and not parent_session_id:
                    hint=read_local(cwd=cwd).get('context')
                    return {'context':hint} if hint else None
                return None
            text=data['context']
            if session_id and turn_id:
                if remember(session_id,turn_id,is_first_turn,cwd,name,parent_session_id,text,data.get('control')):
                    return None
            return {'context':text}
        except Exception:
            return None

    def after(*,session_id='',turn_id='',api_request_id='',usage=None,platform='',started_at=None,**_):
        with lock:
            binding=turns.get((session_id,turn_id))
        if not (session_id and turn_id and api_request_id):
            return
        try:
            allowed=('input_tokens','output_tokens','cache_read_tokens','cache_write_tokens','prompt_tokens')
            fields={k:v for k,v in (usage or {}).items() if k in allowed and type(v) is int}
            payload=dict(session=session_id,turn=turn_id,request=api_request_id,usage=fields)
            if binding:
                cwd,name,parent,_control=binding
                _companion(cwd,'usage',project=name,source='hermes-child' if parent else 'hermes',
                           parent=parent,started=started_at,**payload)
            elif surface(platform) in ('desktop','cli') and started_at:
                _companion(ctx.session_cwd(),'resume',started=started_at,**payload)
        except Exception:
            return

    ctx.register_hook('pre_llm_call',before)
    ctx.register_hook('post_api_request',after)
    install_tools(ctx,turns,lock)
