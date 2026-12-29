"""Ссылки TypeScript по точке исходника в виртуальном Git-снимке."""
import json
from pathlib import Path
import re
import subprocess
import shutil


def references(db,p,path,symbol,line,column=0,offset=0):
    if not all(type(v) is int and 0<=v<=2**31-1 for v in (line,column,offset)):
        raise ValueError('Неверные координаты или смещение')
    if not re.fullmatch(r'[\w$]{1,120}',symbol) or line<1:
        raise ValueError('Нужно точное имя и номер строки от 1')
    files={}
    size=0
    for row in db.execute("SELECT f.path,docs.body FROM files f JOIN docs ON docs.rowid=f.rowid "
                          "WHERE project=? AND (f.path LIKE '%.ts' OR f.path LIKE '%.tsx')",(p['name'],)):
        size+=len(row[1])
        if size>32_000_000:
            raise ValueError('Слишком большой набор TS для локального процесса')
        files[row[0]]=row[1]
    if path not in files:
        raise ValueError('Нужен проиндексированный TS/TSX-файл')
    node=shutil.which('node')
    if not node:
        raise ValueError('Нужен Node.js')
    script=Path(__file__).with_name('semantic.cjs').resolve()
    payload=json.dumps(dict(files=files,path=path,symbol=symbol,line=line,column=column,offset=offset),ensure_ascii=False).encode()
    import os
    env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','PATH','WINDIR','TEMP','TMP')}
    result=subprocess.run([node,'--max-old-space-size=768',str(script)],env=env,cwd=script.parent,
                          input=payload,capture_output=True,timeout=40)
    if result.returncode:
        raise ValueError('Не удалось запустить локальный TypeScript; проверьте npm ci --ignore-scripts')
    reply=json.loads(result.stdout)
    if reply['matches']!=1:
        raise ValueError('Неоднозначная точка: проверьте строку и column от 1')
    return dict(**reply,scope='indexed filtered sources; no external types or project aliases')
