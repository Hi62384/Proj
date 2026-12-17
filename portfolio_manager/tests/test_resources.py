"""Managed project, research and chat turns share one admission gate."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch

from portfolio_manager.account_browsers import AccountBrowsers
from portfolio_manager.accounts import Accounts
from portfolio_manager.conversations import Conversations
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.finances import Finances
from portfolio_manager.research import ResearchJobs
from portfolio_manager.resources import ResourceLimits
from portfolio_manager.runner import Supervisor
from portfolio_manager.tests.test_runner import FictionalTurns, _record, _wait


class ResourceTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        repo = root / 'repo'
        self.selection = _record(repo, 'FAKE-001').relative_to(repo).as_posix()
        self.coordinator = Coordinator(repo, root / 'state' / 'coordinator.sqlite3')
        # Keep concurrency tests independent of unrelated programs on the host.
        # The memory admission test below uses its own variable probe.
        self.resources = ResourceLimits(self.coordinator, memory_probe=lambda: (8192, 4096))

    def test_waiting_turn_can_cancel_and_limits_survive_reconnect(self):
        limits = self.resources
        limits.update(ai_turns=3, browser_sessions=4, max_workers=6, reduced=True, timeout_retries=2, repair_retries=7)
        cancelled = Event()
        result = []

        def wait_for_slot():
            with limits.ai_slot(cancelled) as granted:
                result.append(granted)

        with limits.ai_slot(Event()) as granted:
            self.assertTrue(granted)
            waiter = Thread(target=wait_for_slot)
            waiter.start()
            try:
                _wait(lambda: limits.snapshot()['waiting_ai'] == 1)
            finally:
                cancelled.set()
                waiter.join(timeout=3)
            self.assertEqual(result, [False])
            self.assertEqual(limits.snapshot()['active_ai'], 1)
        self.assertEqual(limits.snapshot()['active_ai'], 0)
        persisted = ResourceLimits(self.coordinator).snapshot()
        self.assertEqual(persisted['ai_turns'], 3)
        self.assertEqual(persisted['max_workers'], 6)
        self.assertEqual(persisted['timeout_retries'], 2)
        self.assertEqual(persisted['repair_retries'], 7)
        with self.assertRaises(ValueError):
            limits.update(ai_turns=3, browser_sessions=4, max_workers=6, reduced=True, timeout_retries=-1)
        self.assertEqual(persisted['effective_ai_turns'], 1)
        self.assertEqual(persisted['effective_browsers'], 1)
        self.assertEqual(self.coordinator.control()['max_workers'], 6)

    def test_memory_admission_pauses_new_work_and_preserves_active_work(self):
        available = [4096]
        limits = ResourceLimits(self.coordinator, memory_probe=lambda: (8192, available[0]))
        limits.update(ai_turns=3, browser_sessions=3, max_workers=4, reduced=False, memory_floor_mib=1024)
        admitted, release = Event(), Event()
        def next_turn():
            with limits.ai_slot(Event()) as granted:
                if granted:
                    admitted.set()
                    release.wait(5)
        with limits.ai_slot(Event()) as granted:
            self.assertTrue(granted)
            available[0] = 256
            with limits.condition:
                limits._sample_time = None
            self.assertTrue(limits.snapshot()['memory_pressure'])
            self.assertEqual(limits.snapshot()['active_ai'], 1)
            thread = Thread(target=next_turn)
            thread.start()
            try:
                _wait(lambda: limits.snapshot()['waiting_ai'] == 1)
                self.assertFalse(admitted.is_set())
                available[0] = 3072
                with limits.condition:
                    limits._sample_time = None
                    limits.condition.notify_all()
                self.assertTrue(admitted.wait(3))
                status = limits.snapshot()
                self.assertEqual(status['active_ai'], 2)
                self.assertEqual(status['peak_active_ai'], 2)
                self.assertEqual(status['lowest_available_mib'], 256)
                self.assertFalse(status['memory_pressure'])
            finally:
                release.set()
                thread.join(5)
        self.assertEqual(limits.snapshot()['active_ai'], 0)
        self.assertEqual(ResourceLimits(self.coordinator).snapshot()['memory_floor_mib'], 1024)

    def test_low_memory_blocks_new_browser_only(self):
        accounts = Accounts(self.coordinator)
        account = accounts.create('N-demo', 'Fixture')
        limits = ResourceLimits(self.coordinator, memory_probe=lambda: (4096, 128))
        limits.update(ai_turns=2, browser_sessions=2, max_workers=2, reduced=False, memory_floor_mib=512)
        service = AccountBrowsers(accounts, resources=limits)
        self.addCleanup(service.close)
        with patch.object(service, '_run', return_value={'title':'Fixture'}):
            with self.assertRaisesRegex(ValueError, 'below the configured floor'):
                service.navigate(account, 'https://example.invalid/')
            self.assertEqual(service.session_count(), 0)
            limits.update(ai_turns=2, browser_sessions=2, max_workers=2, reduced=False, memory_floor_mib=0)
            service.navigate(account, 'https://example.invalid/').result(timeout=5)
            self.assertEqual(service.session_count(), 1)

    def test_project_worker_research_and_conversation_wait_for_the_same_slot(self):
        self.resources.update(ai_turns=1, browser_sessions=2, max_workers=4, reduced=False)
        finances = Finances(Accounts(self.coordinator))
        calls = []

        def turn(ident, stage, prompt, stop, emit, save):
            calls.append(stage)
            emit('CODEX_TOKEN_USAGE', (ident, stage, 12, 3))
            self.assertEqual(self.resources.snapshot()['active_ai'], 1)
            return {'kind': 'owner', 'summary': 'Fixture response'}

        class MeteredExecutor(FictionalTurns):
            def run(self, claim, workspace, cancelled, emit, save_session):
                emit('CODEX_TOKEN_USAGE', ('worker-fixture', 'turn', 18, 5))
                return super().run(claim, workspace, cancelled, emit, save_session)

        executor = MeteredExecutor({})
        worker = Supervisor(self.coordinator, executor, poll_seconds=.03, resources=self.resources,
                            finances=finances)
        research = ResearchJobs(self.coordinator, turn, resources=self.resources, finances=finances)
        chat = Conversations(self.coordinator, turn, resources=self.resources, finances=finances)
        self.addCleanup(chat.executor.shutdown, wait=True)
        self.addCleanup(chat.close)
        self.addCleanup(research.executor.shutdown, wait=True)
        self.addCleanup(research.close)
        self.addCleanup(worker.close)
        scope = chat.scope(self.selection)
        conversation = chat.create(self.selection, 'Research')
        registered = self.coordinator.register('demo', kind='background', project_id='FAKE-001')
        with patch.object(research, '_prompt', return_value='Fixture query'):
            with self.resources.ai_slot(Event()):
                worker.start(registered['id'])
                research.start_discovery('.')
                chat.send(conversation, scope, 'Fixture question')
                _wait(lambda: self.resources.snapshot()['waiting_ai'] == 3)
                self.assertEqual(calls, [])
                self.assertEqual(executor.claimed, [])
                self.assertEqual(chat.messages(conversation, scope)[-1]['status'], 'queued')
            _wait(lambda: len(calls) == 2 and len(executor.claimed) == 1)
            _wait(lambda: chat.messages(conversation, scope)[-1]['status'] == 'complete')
        self.assertCountEqual(calls, ['1a', 'conversation'])
        self.assertEqual(finances.report(self.selection)['measured_ai'],
                         {'turns': 2, 'input_tokens': 30, 'output_tokens': 8})
        self.assertEqual(finances.report('.')['measured_ai'],
                         {'turns': 3, 'input_tokens': 42, 'output_tokens': 11})

    def test_account_browser_admission_uses_reduced_limit(self):
        accounts = Accounts(self.coordinator)
        first = accounts.create('N-demo', 'First')
        second = accounts.create('N-demo', 'Second')
        service = AccountBrowsers(accounts, resources=self.resources)
        self.addCleanup(service.close)
        self.resources.update(ai_turns=4, browser_sessions=3, max_workers=4, reduced=True)
        with patch.object(service, '_run', return_value={'title': 'Fixture'}):
            service.navigate(first, 'https://example.invalid/').result(timeout=5)
            self.assertEqual(service.session_count(), 1)
            with self.assertRaisesRegex(ValueError, 'browser limit is 1'):
                service.navigate(second, 'https://example.invalid/')
            self.resources.update(ai_turns=4, browser_sessions=3, max_workers=4, reduced=False)
            service.navigate(second, 'https://example.invalid/').result(timeout=5)
            self.assertEqual(service.session_count(), 2)
