"""Сравнение объёма ответов в копии базы без загрязнения метрик."""
import argparse
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import statistics
import time
from cortex.index.store import connect
from cortex.navigator import call


def measure(db,project,action,name):
    timings=[]
    text=''
    args={'symbol' if action=='impact' else 'query':name}
    for _ in range(11):
        start=time.perf_counter()
        text=json.dumps(call(db,action,project,**args),ensure_ascii=False)
        timings.append((time.perf_counter()-start)*1000)
    return {'ms':round(statistics.median(timings[1:]),3),'chars':len(text)}


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('project')
    parser.add_argument('symbols',nargs='+')
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        path=(args.folder/'local.db').resolve().as_uri()+'?mode=ro'
        with closing(sqlite3.connect(path,uri=True)) as src,closing(connect(tmp)) as db:
            src.backup(db)
            for symbol in args.symbols:
                print(symbol,{op:measure(db,args.project,op,symbol) for op in ('search','impact')})
