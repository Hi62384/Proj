import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from portfolio_manager.integration import ManagerHost
from portfolio_manager.research import TEMPLATES
from portfolio_manager.research_library import ROLES, score
from portfolio_manager.research_tools import dispatch
from portfolio_manager.tests.test_runner import _record, _wait


class LibraryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        repo = root/'repo'
        self.project = _record(repo,'DEMO-001').relative_to(repo).as_posix()
        for name in TEMPLATES.values():
            (repo/name).write_bytes((Path(__file__).resolve().parents[2]/name).read_bytes())
        self.host = ManagerHost(repo,root/'state')
        self.addCleanup(self.host.close)
        self.jobs = self.host.research
        self.lib = self.jobs.library

    def test_measure(self):
        self.assertEqual(self.lib.measured('DEMO-001','2025-01-01'), ({},[]))
        metrics = dict(revenue_cad=100, cost_cad=20, owner_hours=3, success_pct=50)
        self.assertEqual(score(metrics)['cad_per_hour'], 10)
        self.assertIn('missing',score({}))
        for i in range(3):
            uid = self.lib.save('.', 'birds', 'Opportunity', f'Book {i}', 'Forecast',metrics=metrics)
            self.lib.compare(uid,dict(revenue_cad=25),'Ledger','Sales were low')
        with self.assertRaises(ValueError):
            self.lib.compare(uid,dict(revenue_cad=1),'Ledger','Bad')
        first = self.lib.opportunities(self.lib.rows())[0]
        self.assertEqual(first['score']['correction'],.75)
        self.assertEqual(self.lib.context('.', 'birds','birds'),[])
        self.assertEqual(self.lib.chat_rows(),[])
        self.lib.share(self.lib.results()[0]['id'],True)
        approved = SimpleNamespace(research_rows=self.lib.chat_rows())
        result = dispatch(approved,dict(op='prediction_compare'))['rows'][0]
        self.assertEqual(result['comparison']['revenue_cad']['delta'],-75)
        self.assertNotIn('Ledger',str(result))

    def test_ledger(self):
        for kind,value in [('owner_minutes',90),('payment',40),('revenue',50),('fee',2)]:
            self.host.finances.record(self.project,kind=kind,reference='event-'+kind,
                                      occurred='2025-01-30',amount=str(value))
        self.assertEqual(self.lib.measured('DEMO-001','2025-01-01')[0],
                         dict(owner_hours=1.5,revenue_cad=50,cost_cad=2))
        self.assertEqual(self.lib.measured('DEMO-001','2025-01-31')[0],{})

    def test_resume(self):
        calls = []
        def turn(ident,stage,prompt,stop,emit,save,**kwargs):
            calls.append(stage)
            if stage == 'Skeptic' and calls.count(stage)==1:
                raise ValueError('Interrupted specialist')
            url = 'https://example.test/'+stage.replace(' ','-')
            emit('RESEARCH_SOURCE_OPENED',url)
            summary = 'Check ' + url
            if stage == '1b':
                summary = json.dumps(dict(verdict='NO_GO',report=summary,candidates=[]))
            return dict(kind='result',summary=summary)
        self.jobs.turn = turn
        self.jobs.resources = None
        ident = self.jobs.start_discovery('.',review=True,depth='Deep')
        _wait(lambda: ident not in self.jobs.active,20)
        self.assertEqual(self.jobs.latest('.')['status'],'failed')
        self.jobs.resume('.')
        _wait(lambda: ident not in self.jobs.active,20)
        self.assertEqual(self.jobs.latest('.')['status'],'complete')
        self.assertEqual(calls.count('Skeptic'),2)
        for role in set(ROLES)-{'Skeptic'}:
            self.assertEqual(calls.count(role),1)
        self.assertTrue(any('Rejected' in v['detail'] for v in self.lib.context('.','','')))

    def test_tools(self):
        uid = self.lib.save('x','birds','Lesson','Migration','Seasonal traffic')
        self.lib.share(uid,True)
        w = SimpleNamespace(research_rows=self.lib.chat_rows())
        self.assertEqual(dispatch(w,dict(op='lesson_retrieve',query='migration'))['total'],1)
        self.assertTrue(dispatch(w,dict(op='research_save',kind='Lesson',title='Tip',detail='Draft'))['staged'])
        self.assertEqual(len(self.lib.rows()),1)
        self.assertTrue(self.lib.context('other','migration',''))
        self.lib.share(uid,False)
        self.assertFalse(self.lib.context('other','migration',''))
        for price in (25,30):
            self.lib.share(self.lib.save('x','birds','Competitor','Guide','Listed',metrics=dict(price=price)),True)
        self.assertEqual(self.lib.context('x','Guide','birds')[0]['changes']['price'],5)
        w.research_rows = self.lib.chat_rows()
        self.assertEqual(dispatch(w,dict(op='research_changes'))['rows'][0]['delta']['price'],5)
        for op in ('research_compare','research_context','research_gaps','opportunity_rank','source_verify'):
            self.assertTrue(dispatch(w,dict(op=op))['ok'])

    def test_deep(self):
        prompts = {}
        def turn(ident,stage,prompt,stop,emit,save,**kwargs):
            prompts[stage] = prompt
            url = 'https://example.test/'+stage.replace(' ','-')
            emit('RESEARCH_SOURCE_OPENED',url)
            summary = 'Evidence ' + url
            if stage == '1b':
                summary = json.dumps(dict(verdict='NO_GO',report=summary,candidates=[]))
            return dict(kind='result',summary=summary,tests=[json.dumps(dict(
                kind='Opportunity',title='Seed feeder',detail='Free substitute',url=url,state='Rejected'))])
        uid = self.lib.save('.','','Risk','Seed','PRIOR_FINDING')
        self.lib.share(uid,True)
        self.jobs.resources = None
        self.jobs.turn = turn
        ident = self.jobs.start_discovery('.',review=True,depth='Deep')
        _wait(lambda: ident not in self.jobs.active,20)
        job = self.jobs.latest('.')
        self.assertEqual(job['status'],'complete',job['detail'])
        self.assertEqual(set(prompts),set(ROLES)|{'1a','1b'})
        self.assertIn('PRIOR_FINDING',prompts['1a'])
        self.assertNotIn('PRIOR_FINDING',prompts['1b'])
        rows = self.lib.rows()
        self.assertEqual(rows,self.lib.rows())
        self.assertEqual(len(self.lib.sources(rows)),8)
        self.assertEqual(self.lib.opportunities(rows)[0]['state'],'Rejected')
        self.assertIn('Skeptic',self.lib.run_text(ident))
        self.lib.share(uid,False)
        self.assertTrue(self.lib.context('.','Seed',''))
        with self.host.coordinator._database(write=True) as db:
            db.execute("INSERT INTO portfolio_chat_attachments VALUES ('research',?,'[]')",(ident,))
        self.assertFalse(self.lib.context('.','Seed',''))
        self.lib.share(next(r['id'] for r in rows if r['kind']=='Opportunity'),True)
        self.assertEqual(len(self.lib.context('.','Seed','')),1)
