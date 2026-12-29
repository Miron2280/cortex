"""Здесь SQLite имитирует только формат счётчиков, не реальный расход пользователя."""
import sqlite3
from tests.test_local import RepoCase
from cortex.navigator import call
from cortex.agents.usage import meter


class Usage(RepoCase):
    def test_meter(self):
        call(self.db,'record','demo',version=0,task='T',kind='goal',note='проверка')
        path=self.repo.parent/'fake.db'
        src=sqlite3.connect(path)
        self.addCleanup(src.close)
        src.executescript("""CREATE TABLE sessions(id,source,parent_session_id,billing_provider,
          input_tokens,output_tokens,cache_read_tokens,cache_write_tokens,api_call_count,actual_cost_usd);
          INSERT INTO sessions VALUES('p','local',NULL,'a',5,4,50,0,1,NULL);
          INSERT INTO sessions VALUES('unused','local',NULL,'a',999,999,999,0,1,NULL);""")
        def measure(op) -> dict:
            with self.db:
                return meter(self.db,{'name':'demo'},'T',op,'p',path)
        measure('start')
        with self.assertRaises(ValueError):
            measure('start')
        src.executescript("""UPDATE sessions SET input_tokens=8 WHERE id='p';
           INSERT INTO sessions VALUES('child','subagent','p','b',3,2,70,0,1,NULL);
           INSERT INTO sessions VALUES('grandchild','subagent','child','b',2,1,7,0,1,NULL);""")
        self.assertEqual(measure('peek')['sessions'],3)
        self.assertEqual(measure('stop')['counters']['input_tokens'],8)
        self.assertEqual(measure('report')['hermes_closed']['cache_read_tokens'],77)
        with self.assertRaises(ValueError):
            measure('stop')
        measure('start')
        src.execute("UPDATE sessions SET input_tokens=1 WHERE id='p'");src.commit()
        with self.assertRaises(ValueError):
            measure('stop')

    def test_same_response_different_queries(self):
        def search(q):
            call(self.db,'search','demo',query=q,task_id='Z')
        search('nothingA')
        search('nothingB')
        self.assertFalse(call(self.db,'usage','demo',task='Z')['exact_repeats'])
        search('nothingA')
        out=call(self.db,'usage','demo',task='Z')['exact_repeats']
        self.assertEqual(out[0]['repeats'],1)
        self.assertGreater(out[0]['repeated_chars'],0)
        self.assertFalse(call(self.db,'usage','demo',task='B')['exact_repeats'])

    def test_reads(self):
        for _ in range(2):
            call(self.db,'context','demo',task='sample',task_id='A')
        call(self.db,'search','demo',query='sample',task_id='A')
        r=call(self.db,'usage','demo',task='A')
        self.assertEqual(len(r['local_reads']),2)
        self.assertEqual(r['local_reads'][0]['repeated'],1)
        self.assertIsNone(r['hermes_closed'])
        self.assertFalse(call(self.db,'usage','demo',task='B')['local_reads'])
