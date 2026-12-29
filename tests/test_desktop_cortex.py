"""Регрессионные проверки Cortex. Все пути, Git и SQLite изолированы во временной папке."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import struct
import tempfile
import unittest
from unittest.mock import patch

from cortex.index.store import connect
from tests.test_desktop import BRIDGE, PACKAGE, PRIVATE, SHA


def index_entry(path, name, oid):
    info = path.stat()
    name = name.encode()
    entry = struct.pack('>10I20sH', 0, 0, *divmod(info.st_mtime_ns, 10**9), 0, 0,
                        0o100644, 0, 0, info.st_size, bytes.fromhex(oid), len(name)) + name
    return entry + bytes(8 - len(entry) % 8)


def index_bytes(entries):
    data = struct.pack('>4sII', b'DIRC', 2, len(entries)) + b''.join(entries)
    return data + hashlib.sha1(data).digest()


def fixture(db, root):
    git = root / '.git'
    (git / 'refs/heads').mkdir(parents=True)
    (git / 'refs/heads/main').write_text(SHA + '\n')
    (git / 'HEAD').write_text('ref: refs/heads/main\n')
    files = [('app.py','code'), ('guide.md','docs'), ('test_app.py','test')]
    entries = []
    for i, (name, kind) in enumerate(files, 1):
        path = root / name
        path.write_text(PRIVATE)
        db.execute('INSERT INTO files(rowid,project,path,oid,kind) VALUES(?,?,?,?,?)', (i,'demo',name,SHA,kind))
        entries.append(index_entry(path, name, SHA))
    (git / 'index').write_bytes(index_bytes(entries))
    # Записи с одинаковыми именами и приватные поля не должны пересечь границу проекта.
    db.execute("INSERT INTO files VALUES('other','app.py',?,'code')", (SHA,))
    db.executemany('INSERT INTO parsed VALUES(?,3,?)', [(1,0),(3,1),(4,0)])
    db.executemany('INSERT INTO symbols VALUES(?,?,?,?)', [
        (1,'read_data',1,3), (1,'render',4,8), (1,'private_'+PRIVATE,9,10),
        (3,'check_data',6,10), (4,'read_data',1,3)])
    db.executemany('INSERT INTO refs VALUES(?,?,?,?,?,?,?)', [
        (1,'render',4,5,'call','app.py','read_data'), (3,'check_data',6,7,'reference','app.py','render'),
        (1,'render',4,6,PRIVATE,'app.py','private_'+PRIVATE), (4,PRIVATE,1,2,'call','app.py','render')])
    db.execute("INSERT INTO debt VALUES('demo',?,?,?,?,'open',?,?,1)", (PRIVATE,PRIVATE,PRIVATE,PRIVATE,SHA,SHA))
    db.execute("INSERT INTO sightings VALUES('demo',?,?,?)", (PRIVATE,SHA,PRIVATE))
    db.execute("INSERT INTO imported_ci VALUES('demo',1,?,'success',?,CURRENT_TIMESTAMP)", (SHA,PRIVATE))
    db.executemany('INSERT INTO clones VALUES(1,?,?,?)', [('render',4,PRIVATE),('read_data',1,PRIVATE)])
    db.executemany('INSERT INTO events(project,task,version,kind,sha,note) VALUES(?,?,?,?,?,?)', [
        ('demo',PRIVATE,i,k,'b'*40,PRIVATE) for i,k in enumerate([
            'task/lesson/one','task/lesson/two','task/retire/one','task/decision/','rejected'],1)])
    db.execute("INSERT INTO studies(project,task,rev,sha,body) VALUES('demo',?,1,?,?)", (PRIVATE,SHA,PRIVATE))
    db.execute("INSERT INTO traffic(project,task,action,chars,elapsed_ms) VALUES('demo',?,'context',74,12)", (PRIVATE,))
    db.commit()
    return git


class Cortex(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='cortex-')
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=tmp.name))
        self.db = connect(folder / 'DevSystem')
        self.addCleanup(self.db.close)
        self.dbpath = folder / 'DevSystem/local.db'
        self.root = folder / PRIVATE
        self.db.executemany('INSERT INTO projects VALUES(?,?,?)', [
            ('demo', str(self.root), SHA), ('other', str(self.root/'sub'), SHA)])
        self.git = fixture(self.db, self.root)

    def view(self, view='project', project='demo', **query):
        data = BRIDGE['read_local'](view=view, project=project, **query)
        text = json.dumps(data)
        for forbidden in (PRIVATE,'app.py','test_app','guide.md',str(self.root),SHA,'tasks','ideas','jobs'):
            self.assertNotIn(forbidden, text)
        return data

    def test_composition_and_local_scope(self):
        before = self.dbpath.read_bytes()
        d = self.view()
        self.assertEqual(BRIDGE['read_local'](project='demo'), d)
        self.assertEqual(d['files'], {'code':1,'docs':1,'test':1})
        self.assertEqual((d['definitions'],d['parsed'],d['partial']), (4,2,1))
        self.assertEqual((d['git']['state'],d['git']['branch'],d['git']['head']), ('matches','main',SHA[:10]))
        self.assertEqual(d['git']['changes']['total'], 0)
        self.assertTrue({'costs','reads','links','knowledge','quality'}.isdisjoint(d))
        self.assertIsNone(self.view(project='')['project'])
        self.assertEqual(self.view(project='absent'), {'error':'query'})
        nonce = '0123456789abcdef'
        def key(path):
            s = path.as_posix()
            return hashlib.sha256((nonce+':'+(s.lower() if os.name=='nt' else s)).encode()).hexdigest()[:32]
        roots = '.'.join((nonce,key(self.root/'sub'),key(self.root)))
        self.assertEqual(self.view(project='',roots=roots)['project'],'other')
        self.assertEqual(self.view(project='',roots=nonce+'.'+key(self.root))['project'],'demo')
        self.assertEqual(self.view(roots=roots),{'error':'query'})
        self.assertEqual(self.view('unknown'), {'error':'query'})
        self.assertEqual(before, self.dbpath.read_bytes())

    def test_legacy_router_contract(self):
        def old(task, **kw):
            return BRIDGE['read_local'](project='demo', task=task, offset=0, part=0, **kw)
        self.assertIn('tasks', BRIDGE['read_local'](project='other', task='', offset=0, part=0))
        for view in ('project','links','knowledge','quality','costs','reads'):
            self.assertEqual(old(':cx2:'+view), self.view(view))
        nonce='0123456789abcdef'
        key=hashlib.sha256((nonce+':symbol:render').encode()).hexdigest()[:32]
        lookup=nonce+'.'+key
        self.assertEqual(old(':cx2:links:'+lookup), self.view('links',lookup=lookup))
        for bad in (':cx2:bad',':cx2:links:plain',':cx2:project:'+lookup,':cx2:links:'+lookup+':-1'):
            self.assertEqual(old(bad), {'error':'query'})

    def test_state_changes_are_not_cached_or_mislabelled(self):
        (self.root/'guide.md').unlink()
        (self.root/'app.py').write_text('changed')
        (self.root/'test_new.py').touch()
        changes = self.view()['git']
        self.assertEqual(changes['state'],'dirty')
        self.assertEqual(changes['changes'], dict(modified=1,missing=1,delta=0,added=0,outside=1,total=3,
                         kinds=dict(code=1,docs=1,test=1,other=0)))
        self.db.execute("UPDATE files SET oid=? WHERE project='demo' AND path='app.py'", ('b'*40,))
        self.db.commit()
        g = self.view()['git']
        self.assertEqual((g['changes']['delta'],g['changes']['total']), (1,3))
        (self.git/'HEAD').write_text('a'*10+'b'*30)
        g = self.view()['git']
        self.assertTrue(g['detached'])
        self.assertEqual(g['state'],'different_head')  # короткие SHA совпали
        (self.git/'HEAD').write_text('ref: refs/heads/secret_'+PRIVATE)
        (self.git/'packed-refs').write_text(SHA+' refs/heads/secret_'+PRIVATE+'\n')
        g = self.view()['git']
        self.assertIsNone(g['branch'])
        self.assertEqual(g['head'],SHA[:10])

    def test_untrusted_git_and_bad_index_fail_closed(self):
        (self.git/'config').write_text('[core]\nfsmonitor = '+PRIVATE+'\n')
        (self.git/'HEAD').write_text('ref: refs/heads/../../HEAD')
        self.assertEqual(self.view()['git']['state'],'unavailable')
        (self.git/'HEAD').write_text(SHA)
        for data in (b'bad', index_bytes([index_entry(self.root/'app.py','../app.py',SHA)])):
            (self.git/'index').write_bytes(data)
            git = self.view()['git']
            self.assertEqual((git['state'],git['changes']), ('unknown',None))
        self.db.execute("UPDATE projects SET root=? WHERE name='demo'", ('//invalid/'+PRIVATE,))
        self.db.commit()
        self.assertEqual(self.view()['git']['state'],'unavailable')

    def test_git_does_not_open_code_or_execute_commands(self):
        inspect = runpy.run_path(str(PACKAGE/'cortex_git.py'))['inspect']
        project = self.db.execute("SELECT * FROM projects WHERE name='demo'").fetchone()
        allowed = {self.git/'HEAD', self.git/'refs/heads/main', self.git/'index'}
        original = Path.open

        def guarded(path, mode='r', *args, **kwargs):
            self.assertIn(path, allowed)
            self.assertEqual(mode, 'rb')
            return original(path, mode, *args, **kwargs)

        (self.git/'config').write_text('[core]\nfsmonitor = '+PRIVATE+'\n')
        with patch.object(Path, 'open', guarded), patch('subprocess.Popen', side_effect=AssertionError):
            self.assertEqual(inspect(self.db,project,lambda s: True)['state'],'matches')
        (self.git/'HEAD').unlink()
        os.link(self.root/'app.py', self.git/'HEAD')
        self.assertEqual(self.view()['git']['state'],'unavailable')

    def test_links_disambiguation_scope_and_privacy(self):
        d = self.view('links')['links']
        self.assertEqual(d['choices'],['render'])
        d = self.view('links',symbol='render')['links']
        self.assertEqual([x['symbol'] for x in d['incoming']],['check_data'])
        self.assertEqual([x['symbol'] for x in d['outgoing']],['read_data'])
        self.assertTrue(d['outgoing_limited'])
        self.assertEqual(self.view('links',symbol='read_data')['links']['line'],1)
        self.assertEqual(self.view('links',symbol='private_'+PRIVATE),{'error':'query'})
        self.assertEqual(self.view('links',symbol='../bad'),{'error':'query'})
        self.db.execute("INSERT INTO symbols VALUES(3,'render',11,14)")
        self.db.commit()
        choice = self.view('links',symbol='render')['links']['candidates']
        self.assertEqual(len(choice),2)
        self.assertEqual(self.view('links',symbol='render',node=choice[1]['id'])['links']['line'],11)
        self.assertEqual(self.view('links',project='other',symbol='render',node=choice[1]['id'])['links']['candidates'],[])

    def test_knowledge_quality_costs_reads(self):
        d = self.view('knowledge')['knowledge']
        self.assertEqual((d['lessons'],d['recheck'],d['studies'],d['older'],d['decisions'],d['rejected']), (1,1,1,0,1,1))
        self.assertTrue(d['recent'][0]['rejected'])
        q = self.view('quality')['quality']
        self.assertEqual((q['groups'],q['copies'],q['debt'],q['seen'],q['ci']), (1,2,{'open':1},1,'success'))
        self.assertEqual(self.view('costs')['costs']['chars'],74)
        self.assertIsNone(self.view('costs')['costs']['closed']['input_tokens'])
        self.db.execute("INSERT INTO traffic(project,action,created) VALUES('demo',?,?)", (PRIVATE,PRIVATE))
        self.db.commit()
        first, second = self.view('reads')['reads']
        self.assertEqual(first, dict(action=None,utc=None,chars=None,ms=None))
        self.assertEqual((second['action'],second['chars'],second['ms']), ('context',74,12))
        self.assertEqual(self.view('reads',project='other')['reads'],[])
        self.db.execute('DROP TABLE traffic')
        self.db.commit()
        self.assertEqual(self.view()['project'],'demo')
        self.assertEqual(self.view('reads'),{'error':'database'})


if __name__ == '__main__':
    unittest.main()
