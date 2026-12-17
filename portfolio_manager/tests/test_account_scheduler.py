"""Persistent account schedules, bounded dispatch, and safe session recovery."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from portfolio_manager.account_scheduler import AccountScheduler
from portfolio_manager.communications import _message
from portfolio_manager.finances import SCALE
from portfolio_manager.integration import ManagerHost
from portfolio_manager.tests.test_communications import ORIGINAL
from portfolio_manager.tests.test_runner import _record, _wait


class AccountScheduleTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        repo = root / 'repo'
        _record(repo, 'FAKE-001')
        self.host = ManagerHost(repo, root / 'state')
        for service in (self.host.communications, self.host.research, self.host.conversations):
            self.addCleanup(service.executor.shutdown, wait=True)
        self.addCleanup(self.host.close)
        self.account = self.host.income_accounts.create('N-demo', 'Fixture account')
        self.selection = self.account.replace('-', ':', 1)
        self.now = 1_800_000_000.0
        self.scheduler = self.host.schedules
        self.scheduler.clock = lambda: self.now
        self.scheduler.set_manager(self.account, True)

    def test_autonomy_gate_and_owner_dispatch(self):
        self.scheduler.set_manager(self.account, False)
        self.scheduler.configure(self.account, 'performance', hours=1, enabled=True)
        self.now += 7200
        ident = self.host.franchise_tasks.create(self.selection, 'Prepare a local report', 10)
        with patch.object(self.host.task_runner, 'start') as start:
            self.assertFalse(self.scheduler.tick())
            self.assertIsNone(self._settings('performance')[1])
            self.scheduler.set_manager(self.account, True, dispatch=True)
            self.scheduler.tick()
            start.assert_not_called()
            self.host.franchise_tasks.control(ident, 'Manager', 1)
            self.scheduler.tick()
            start.assert_called_once_with(self.account, independent=True, ident=ident)
            self.scheduler.set_manager(self.account, False)
            self.scheduler.tick()
            self.assertEqual(start.call_count, 1)

    def test_standalone_task(self):
        sub = self.host.repo / 'business_portfolio/niches/demo/birds'
        sub.mkdir()
        (sub / 'NICHE.json').write_text(json.dumps(dict(id='N-birds', path='demo/birds', parent='N-demo')))
        tasks = self.host.franchise_tasks
        with self.assertRaises(ValueError):
            tasks.create('business_portfolio/niches/demo', 'Parent', 7)
        ident = tasks.create('business_portfolio/niches/demo/birds', 'Draft a script', 7)
        self.assertEqual(tasks.list_all()[0]['parent'], 'N-birds')
        self.assertEqual(tasks.by_id(ident)['title'], 'Draft a script')

    def test_project_dispatch_once_and_only_with_matching_owner(self):
        path = self.host.repo / 'business_portfolio/niches/demo/projects/fake-001.md'
        path.write_text(path.read_text().replace('"parent_project": null', '"parent_project": null, "account_id": "' + self.account + '"'))
        other = self.host.income_accounts.create('N-demo','Other')
        with self.assertRaises(ValueError):
            self.scheduler.queue_project(other, 'FAKE-001', 1, '0', 7)
        self.scheduler.queue_project(self.account, 'FAKE-001', 1, '0', 7)
        with patch.object(self.host.project_work, 'start', return_value='started') as start:
            self.scheduler.tick()
            start.assert_not_called()
            self.scheduler.set_manager(self.account, True, dispatch=True)
            self.scheduler.tick()
            self.scheduler.tick()
            start.assert_called_once_with(path.relative_to(self.host.repo).as_posix(), budget='0', days=7)

    def test_manager_event_is_scoped_and_does_not_disclose_email(self):
        self.scheduler.configure(self.account, 'manager', hours=24, enabled=True)
        self.scheduler.tick()
        message = _message(ORIGINAL, 'fixture','001')
        self.host.communications.fetcher = lambda *args: [message]
        self.host.communications.check(self.account,'mail.example.test','owner@example.test',
                                       'INBOX','fixture-password').result(timeout=10)
        with patch.object(self.host.research, 'start_account') as start:
            self.scheduler.tick()
            self.assertEqual(start.call_count, 1)
            self.assertEqual(start.call_args.kwargs['report_kind'], 'franchise_tasks')
            self.assertNotIn('reviewed_evidence', start.call_args.kwargs)
            self.assertIn('Inbox', [item['kind'] for item in self.scheduler.notifications()])
            self.scheduler.tick()
            self.assertEqual(start.call_count, 1)

    def test_independent_tasks_survive_manager_shutdown(self):
        ids = [self.host.franchise_tasks.create(self.selection, title, 7) for title in ('First','Second')]
        started = {key: Event() for key in ids}
        release = Event()
        def turn(task, *args, **kwargs):
            started[task['id']].set()
            release.wait(5)
            raise InterruptedError()
        from portfolio_manager.franchise_tasks import FranchiseTaskRunner
        runner = FranchiseTaskRunner(self.host.franchise_tasks, turn=turn)
        try:
            for key in ids:
                runner.start(self.account, independent=True, ident=key)
            for event in started.values():
                self.assertTrue(event.wait(3))
            self.scheduler.set_manager(self.account, False)
            runner.stop(self.account, ids[0])
            with runner.lock:
                self.assertFalse(runner.active[self.account,ids[1]][1].is_set())
        finally:
            release.set()
            runner.close()

    def test_feed_off_by_default_and_deduplicated(self):
        inbox = self.host.communications
        feed = inbox.feed_directory(self.account) / 'events.json'
        feed.write_text(json.dumps([dict(id='01',platform='Example',subject='Update',body='Message')]))
        self.scheduler.configure(self.account,'feed',hours=1,enabled=True)
        self.scheduler.set_manager(self.account,False)
        self.now += 3601
        self.scheduler.tick()
        self.assertEqual(inbox.messages(self.account),[])
        self.scheduler.set_manager(self.account,True)
        self.scheduler.tick()
        self.now += 3601
        self.scheduler.tick()
        self.assertEqual(len(inbox.messages(self.account)),1)

    def test_franchise_pause_stops_workers_but_normal_disable_does_not(self):
        with patch.object(self.host.task_runner, 'stop') as stop:
            self.scheduler.set_manager(self.account, False)
            stop.assert_not_called()
            self.scheduler.pause_franchise(self.account)
            stop.assert_called_once_with(self.account)

    def test_autonomous_review_to_verified_local_task(self):
        stages = []
        def research(ident, stage, prompt, stop, emit, save):
            url = 'https://example.test/' + stage
            emit('RESEARCH_SOURCE_OPENED', url)
            stages.append(stage)
            task = dict(title='Script', description='Write script', acceptance=['Script exists'],
                        outputs=['deliverables/script.md'], deadline_days=2, delivery='local')
            return dict(kind='result', summary=json.dumps(dict(report='Reviewed ' + url, tasks=[dict(task,priority=1)], strategy='Prioritize short scripts')))
        def worker(task, stage, *args):
            stages.append(stage)
            if stage == 'work':
                folder = self.host.franchise_tasks.folder(self.account,task['id'])/'deliverables'
                folder.mkdir(exist_ok=True)
                (folder/'script.md').write_text('Test script')
                return dict(kind='result',summary='Prepared')
            return dict(kind='result',summary=json.dumps(dict(verdict='GO',checked=['Script exists'],report='Verified')))
        self.host.research.turn = research
        self.host.task_runner.turn = worker
        self.scheduler.set_manager(self.account, True, dispatch=True)
        self.scheduler.configure(self.account,'manager',hours=24,enabled=True)
        self.scheduler.run_now(self.account,'manager')
        with patch.object(self.host.research,'_prompt',return_value='Fixture'):
            self.scheduler.tick()
            _wait(lambda: self.host.research.latest(self.selection)['status'] not in ('running','queued'))
        self.scheduler.tick()
        self.assertEqual(self._settings('manager')[1]['status'],'complete')
        _wait(lambda: not self.host.franchise_tasks.list(self.account))
        self.assertEqual(stages,['1a','1b','work','verify'])
        completed, = self.host.franchise_tasks.list(self.account,completed=True)
        self.assertEqual(json.loads(completed['plan'])['priority'],1)
        self.now += 86400
        with patch.object(self.host.research,'start_account') as next_review:
            self.scheduler.tick()
            self.assertIn('Prioritize short scripts',next_review.call_args.kwargs['instructions'])
        self.assertEqual(self.host.franchise_tasks.list(self.account,completed=True)[0]['status'],'absorbed')

    def test_owner_commands_are_scoped(self):
        from portfolio_manager.manager_commands import command
        ident = self.host.franchise_tasks.create(self.selection, 'Write script', 5)
        other = self.host.income_accounts.create('N-demo','Other')
        with self.assertRaises(ValueError):
            command(self.scheduler, other, 'pause task Write script', None)
        for action in ('queue','prioritize'):
            command(self.scheduler,self.account,action+' task Write script',None)
        self.assertIn('Manager · P1',command(self.scheduler,self.account,'status report',None))
        command(self.scheduler,self.account,'remove task '+ident,None)
        self.assertEqual(self.host.franchise_tasks.list_all()[0]['mode'],'Removed')

    def test_follow_only_verified_handoffs(self):
        record = dict(id='FAKE-001',path='niches/demo/projects/fake-001.md',project_phase='working_phase_1',workflow_version=3)
        self.scheduler.set_manager(self.account,True,dispatch=True)
        with patch.object(self.scheduler,'projects',return_value={'FAKE-001':record}), patch.object(
                self.host.project_work,'start',return_value='started') as start:
            self.scheduler.queue_project(self.account,'FAKE-001',1,'0',7,follow=True)
            self.scheduler.tick()
            self.scheduler.tick()
            self.assertEqual(start.call_count,1)
            for phase, actor in [(2,'codex'),(3,'user')]:
                target = f'working_phase_{phase}'
                record['phase_history'] = [{'actor':actor,'from':record['project_phase'],'to':target,
                                            'workflow_version':3,'evidence':'fixture'}]
                record['project_phase'] = target
                self.scheduler.tick()
                self.assertEqual(start.call_count,2)
            self.assertEqual(self.scheduler.project_queue(self.account)['FAKE-001']['state'],'review')

    def test_platform_tokens_ephemeral_and_metrics_filtered(self):
        from portfolio_manager.social_checks import snapshot
        with patch('portfolio_manager.social_checks.http.client.HTTPSConnection') as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"items":[{"statistics":{"videoCount":"5","extra":"private"}}]}'
            self.assertEqual(snapshot('youtube','fixture-token'),{'videoCount':5})
            response.read.return_value = b'{"data":{"user":{"follower_count":8}}}'
            self.assertEqual(snapshot('tiktok','fixture-token'),{'follower_count':8})
            response.status = 302
            with self.assertRaises(ValueError):
                snapshot('youtube','fixture-token')
            response.status = 200
            response.read.return_value = b'{"data":{"user":{"follower_count":8,"likes_count":13,"video_count":2}}}'
            self.scheduler.social.authorize(self.account,'tiktok','fixture-token')
            self.scheduler.configure(self.account,'tiktok',hours=1,enabled=True)
            self.scheduler.run_now(self.account,'tiktok')
            self.scheduler.tick()
            _wait(lambda: next(iter(self.scheduler.social.pending.values()))[1].done())
            self.scheduler.tick()
            from portfolio_manager.management_evidence import build_evidence
            self.assertEqual(build_evidence(self.host,self.account)['tiktok_statistics'],
                             dict(followers=8,likes=13,videos=2,checked_unix=int(self.now)))
            self.scheduler.set_manager(self.account,False)
            self.assertFalse(self.scheduler.social.tokens)
            self.assertNotIn(b'fixture-token',self.host.coordinator.db_path.read_bytes())

    def _settings(self, kind):
        configured, recent = self.scheduler.settings(self.account)
        return configured[kind], recent.get(kind)

    def test_background_performance_uses_one_occurrence_after_missed_intervals(self):
        self.assertFalse(self.scheduler.tick())
        self.host.finances.record(self.selection, kind='payment', reference='fixture payment',
                                  occurred='2026-01-15', amount='25')
        self.scheduler.configure(self.account, 'performance', hours=1, enabled=True)
        self.assertFalse(self.scheduler.tick())
        self.now += 10 * 3600
        self.host.emergency_stop()
        self.assertFalse(self.scheduler.tick())
        self.assertIsNone(self._settings('performance')[1])
        self.host.coordinator.resume(clear_emergency=True)
        notice = Event()
        self.scheduler.start(notice.set)
        self.assertTrue(notice.wait(5))
        state, result = self._settings('performance')
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(state['next_due'], self.now + 3600)
        self.assertEqual(json.loads(result['report'])['amounts']['CAD']['payment'], 25 * SCALE)
        self.scheduler.close()
        recovered = AccountScheduler(self.host, clock=lambda: self.now)
        self.addCleanup(recovered.close)
        self.assertFalse(recovered.tick())
        self.assertEqual(recovered.settings(self.account)[1]['performance']['id'], result['id'])

    def test_scheduled_mail_authorization_is_session_bound_and_never_saved(self):
        calls = []
        message = _message(ORIGINAL, 'fixture-source', '1:1')

        def fetch(host, username, folder, password, stop):
            calls.append(password)
            return [message] if len(calls) > 1 else []

        self.host.communications.fetcher = fetch
        self.host.communications.check(self.account, 'mail.example.test', 'owner@example.test',
                                       'INBOX', 'setup-fixture-password').result(timeout=10)
        self.scheduler.authorize_mail(self.account, 'scheduled-fixture-password')
        self.scheduler.configure(self.account, 'mail', hours=3, enabled=True)
        self.scheduler.run_now(self.account, 'mail')
        self.scheduler.tick()
        _wait(lambda: next(iter(self.scheduler.mail_runs.values())).done())
        self.scheduler.tick()
        self.assertEqual(self._settings('mail')[1]['status'], 'complete')
        self.assertEqual(len(self.host.communications.messages(self.account)), 1)
        self.assertNotIn(b'scheduled-fixture-password', self.host.coordinator.db_path.read_bytes())
        recovered = AccountScheduler(self.host, clock=lambda: self.now)
        self.addCleanup(recovered.close)
        recovered.run_now(self.account, 'mail')
        recovered.tick()
        settings, runs = recovered.settings(self.account)
        self.assertFalse(settings['mail']['enabled'])
        self.assertEqual(runs['mail']['status'], 'needs input')
        self.assertEqual(calls, ['setup-fixture-password', 'scheduled-fixture-password'])

    def test_scheduled_public_research_uses_independent_review_and_saves_no_project(self):
        stages = []

        def turn(ident, stage, prompt, stop, emit, save):
            stages.append(stage)
            url = f'https://example.test/{stage}'
            emit('RESEARCH_SOURCE_OPENED', url)
            return {'kind': 'result', 'summary': f'Fixture research evidence at {url}'}

        self.host.research.turn = turn
        self.scheduler.configure(self.account, 'research', hours=168, enabled=True)
        self.scheduler.run_now(self.account, 'research')
        with patch.object(self.host.research, '_prompt', return_value='Fixture prompt'):
            self.scheduler.tick()
            _, run = self._settings('research')
            current = run['id']
            _wait(lambda: self.host.research.run_status(current)['status'] == 'complete')
        self.scheduler.tick()
        _, run = self._settings('research')
        self.assertEqual(run['status'], 'complete')
        self.assertIn('https://example.test/1b', run['report'])
        self.assertEqual(stages, ['1a', '1b'])
        self.assertEqual(set(self.host.coordinator._catalog()[0]), {'FAKE-001'})
