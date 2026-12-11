"""End-to-end scoped adaptive lifecycle with simulated inference/observations."""
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest

from business_portfolio.tools.build_browser import parse_project
from business_portfolio.tools.income_models import adaptive_draft_body
from portfolio_manager.adaptive_execution import AdaptiveExecutor, artifact_root
from portfolio_manager.adaptive_plan import PHASES
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.delivery_verification import verify_delivery
from portfolio_manager.project_lifecycle import read_completions, project_phase
from portfolio_manager.runner import Supervisor
from portfolio_manager.tests.test_runner import _record
from portfolio_manager.tests.test_adaptive_plan import fixture


class FixtureExecutor:
    def __init__(self):
        self.stages = []
        self.models = []
        self.refuse_review = False

    @contextmanager
    def session(self, workspace, cancelled):
        yield SimpleNamespace(model='', reasoning_effort='')

    def _turn(self, config, prompt, restricted, stop, emit, save):
        request = json.loads(prompt)
        spec = request['spec']
        self.models.append((config.model, config.reasoning_effort))
        def call(op, name='', content='', sha=''):
            return restricted.call(dict(operation=op,path=name,content=content,sha256=sha))
        if 'host_tests_run' in request:
            self.stages.append('verify')
            call('read','PROJECT.md')
            for name in [*spec['inputs'], *spec['outputs']]:
                call('read',name)
            with unittest.TestCase().assertRaises(ValueError):
                call('write', spec['outputs'][0], 'Changed', 'new')
            return dict(kind='result',summary=json.dumps(dict(verdict='NO_GO' if self.refuse_review else 'GO',
                        checked=spec['criteria'], report='Independently checked the actual fixture files.')))
        self.stages.append('work')
        call('read','PROJECT.md')
        for name in spec['inputs']:
            call('read',name)
            with unittest.TestCase().assertRaises(ValueError):
                call('write', name, 'Changed', 'new')
        for name in spec['outputs']:
            existing = call('read',name)
            call('write',name,'Actual fixture deliverable\n',existing['sha256'])
        return dict(kind='result',summary='Actual files prepared.')


class FixtureDelivery:
    def __init__(self):
        self.passed = False

    def verify(self, **kwargs):
        kwargs = {k:v for k,v in kwargs.items() if k not in {'account','model','effort'}}
        url = 'https://example.org/results/actual'
        def turn(prompt, emit, private):
            if self.passed:
                emit('RESEARCH_SOURCE_OPENED',url)
            return dict(kind='result',summary=json.dumps(dict(verdict='GO',url=url,report='Observed fixture delivery.')))
        return verify_delivery(**kwargs,turn=turn)


class AdaptiveExecutionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.repo = root/'repo'
        legacy = _record(self.repo, 'DEMO-081')
        meta, _ = parse_project(legacy.read_text(encoding='utf-8'))
        niche = self.repo/'business_portfolio/niches/paid-work'
        niche.mkdir()
        (niche/'NICHE.json').write_text(json.dumps(dict(id='N-paid',path='paid-work',title='Paid work',
                    parent=None,priority=1,working=False)),encoding='utf-8')
        child = niche/'remote-employment'
        child.mkdir()
        (child/'NICHE.json').write_text(json.dumps(dict(id='N-remote',path='paid-work/remote-employment',
                    title='Remote work',parent='N-paid',priority=1,working=False)),encoding='utf-8')
        project = child/'demo-081'
        (project/'work').mkdir(parents=True)
        self.path = project/'project.md'
        legacy.unlink()
        self.plan = fixture()
        self.plan['phases'][PHASES[1]][0]['target']['mode']='public'
        meta.update(niche_id='N-remote',niche_path='paid-work/remote-employment',record_type='income_opportunity',
                    workflow_version=3,project_phase=PHASES[0],draft=False,research_verdict='GO',
                    research_verification={f'phase_{n}':'approved' for n in (1,2,3)},phase_plan=self.plan)
        body = adaptive_draft_body(meta['title'],'Remote work',meta) + '\nEvidence: https://example.org/research\n'
        self.path.write_text('---\n'+json.dumps(meta)+'\n---\n'+body,encoding='utf-8')
        self.manager=Coordinator(self.repo,root/'private'/'state.sqlite3')
        self.executor=FixtureExecutor()
        self.delivery=FixtureDelivery()
        self.supervisor=Supervisor(self.manager)
        self.supervisor.adaptive_executor=AdaptiveExecutor(self.manager,self.delivery,executor=self.executor)
        self.pid=meta['id']

    def phase(self):
        return project_phase(parse_project(self.path.read_text(encoding='utf-8'))[0])

    def run_phase(self):
        phase=self.phase()
        worker=self.manager.register('paid-work/remote-employment',kind='background',project_id=self.pid,
            work_options=dict(phase=phase,adaptive_plan=True,model_choice='fixture',effort='low'))
        claim=self.manager.claim(worker['id'])
        self.assertIsNotNone(claim)
        self.supervisor._run_turn(worker['id'],claim,threading.Event())
        if self.manager.worker(worker['id'])['state']=='running':
            self.manager.set_worker_state(worker['id'],'stopped')
        return claim

    def test_actual_files_blocked_delivery_and_verified_completion(self):
        self.run_phase()
        self.assertEqual(self.phase(),PHASES[1])
        root=artifact_root(self.manager,self.pid)
        self.assertEqual((root/'deliverables/sample.md').read_text(encoding='utf-8'),'Actual fixture deliverable\n')
        self.run_phase()
        self.assertEqual(self.phase(),PHASES[1])
        self.assertFalse(read_completions(self.repo))
        self.delivery.passed=True
        self.run_phase()
        self.assertEqual(self.phase(),PHASES[2])
        self.run_phase()
        self.assertEqual(self.phase(),'complete')
        receipt,=read_completions(self.repo)
        self.assertEqual(receipt['id'],self.pid)
        self.assertEqual(receipt['sale_links'],['https://example.org/results/actual'])
        self.assertTrue((root/'deliverables/review.md').is_file())
        self.assertEqual(self.executor.stages,['work','verify','work','verify'])
        self.assertTrue(all(value==('fixture','low') for value in self.executor.models))

    def test_no_advance_after_failed_independent_acceptance(self):
        self.executor.refuse_review=True
        self.run_phase()
        self.assertEqual(self.phase(),PHASES[0])
        row=next(r for r in self.manager.snapshot()['projects'] if r['id']==self.pid)
        self.assertEqual(row['milestones'][0]['status'],'blocked')
        self.executor.refuse_review=False
        self.run_phase()
        self.assertEqual(self.phase(),PHASES[1])

    def test_standalone_delivery_profile_is_project_scoped(self):
        from portfolio_manager.accounts import Accounts
        from portfolio_manager.account_browsers import AccountBrowsers
        from portfolio_manager.delivery_context import delivery_profile, project_delivery_context
        browsers = AccountBrowsers(Accounts(self.manager))
        self.addCleanup(browsers.close)
        self.assertIsNone(delivery_profile(self.manager, self.pid))
        self.run_phase()
        profile = 'project-' + self.pid
        self.assertEqual(delivery_profile(self.manager, self.pid), profile)
        self.assertTrue(browsers._valid_profile(profile))
        self.assertFalse(browsers._valid_profile('project-NOT-999'))
        host = SimpleNamespace(coordinator=self.manager, repo=self.repo,
                               project_work=SimpleNamespace(_project=lambda _: (
                                   self.path, parse_project(self.path.read_text(encoding='utf-8'))[0])))
        scope = project_delivery_context(host, str(self.path))
        self.assertEqual(scope['account'], profile)
        self.assertEqual([f['name'] for f in scope['files']], ['deliverables/sample.md'])
        with self.assertRaisesRegex(ValueError, 'approved project delivery'):
            browsers.send_form(profile, 'a'*32)
        with self.assertRaisesRegex(ValueError, 'approved project delivery'):
            browsers.send_upload(profile, 'a'*32)
        (artifact_root(self.manager,self.pid)/'deliverables/sample.md').write_text('Changed', encoding='utf-8')
        with self.assertRaises(ValueError):
            project_delivery_context(host, str(self.path))

    def test_changed_prior_output_blocks_later_delivery(self):
        self.run_phase()
        root=artifact_root(self.manager,self.pid)
        (root/'deliverables/sample.md').write_text('Changed after verification',encoding='utf-8')
        self.delivery.passed=True
        self.run_phase()
        self.assertEqual(self.phase(),PHASES[1])
        self.assertFalse(read_completions(self.repo))


    def test_completed_project_cannot_be_reclaimed(self):
        self.run_phase()
        self.delivery.passed = True
        self.run_phase()
        self.run_phase()
        self.assertEqual(self.phase(), 'complete')
        worker = self.manager.register('paid-work/remote-employment', kind='background')
        self.assertIsNone(self.manager.claim(worker['id']))
        view = next(r for r in self.manager.snapshot()['projects'] if r['id']==self.pid)
        self.assertEqual(view['status'],'completed')
        self.assertEqual(view['progress_pct'],100)
        self.assertFalse(view['eligible'])
