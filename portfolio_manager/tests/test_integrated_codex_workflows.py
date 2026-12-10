"""Real manager-to-Codex client flow with a disposable protocol peer.

Only the OS provisioning/authentication session and external RPC peer are
substituted. No hosted inference, external URLs, credentials or live accounts
are used. The real Codex request/event handler, OfficialExecutor adapter,
research gates, conversation persistence and local materialization all run.
"""
from contextlib import contextmanager
import json
from pathlib import Path
import queue
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from business_portfolio.tools.build_browser import load_portfolio, parse_project
from business_portfolio.tools.project_ownership import account_owner
from portfolio_autopilot.codex_relay.codex import Codex, OUTPUT_SCHEMA
from portfolio_autopilot.codex_relay.config import Config
from portfolio_manager.integration import ManagerHost
from portfolio_manager.project_management import create_project
from portfolio_manager.research import TEMPLATES
from portfolio_manager.runner import OfficialExecutor
from portfolio_manager.tests.test_project_update import VERIFIED_BODY, verified_fields
from portfolio_manager.tests.test_runner import _record


class ProtocolPeer:
    """A strict in-process App Server peer with distinct threads and turn IDs."""
    def __init__(self, answer):
        self.answer = answer
        self.lock = threading.Lock()
        self.threads = set()
        self.calls = []
        self.prompts = []
        self.next_thread = 0
        self.next_turn = 0

    def connect(self, config, **_):
        peer = self

        class Connection:
            def __init__(self):
                self.events = queue.Queue()
                self.thread = None

            def request(self, method, params, **_):
                with peer.lock:
                    peer.calls.append((method, dict(params)))
                    if method == 'permissionProfile/list':
                        return {'data': [{'id': 'relay-locked', 'allowed': True}]}
                    if method == 'command/exec':
                        return {'exitCode': 0, 'stdout': 'CODEX_RELAY_SANDBOX_OK\n', 'stderr': ''}
                    if method == 'thread/start':
                        assert params['dynamicTools'] == []
                        assert params['config']['web_search'] == 'live'
                        assert params['permissions'] == 'relay-locked'
                        peer.next_thread += 1
                        self.thread = f'fixture-thread-{peer.next_thread}'
                        peer.threads.add(self.thread)
                        return {'thread': {'id': self.thread}}
                    if method == 'thread/resume':
                        self.thread = params['threadId']
                        assert self.thread in peer.threads
                        assert params['excludeTurns'] is True
                        return {'thread': {'id': self.thread}}
                    if method == 'model/list':
                        assert params['limit'] == 100
                        return {'data': [{'model': 'fixture-visible', 'hidden': False},
                                         {'model': 'fixture-hidden', 'hidden': True}]}
                    if method == 'mcpServerStatus/list':
                        return {'data': []}
                    if method == 'turn/start':
                        assert params['threadId'] == self.thread
                        assert params['permissions'] == 'relay-locked'
                        assert params['outputSchema'] == OUTPUT_SCHEMA
                        peer.next_turn += 1
                        turn = f'fixture-turn-{peer.next_turn}'
                        prompt = json.loads(params['input'][0]['text'].rsplit('\n\n', 1)[-1])
                        peer.prompts.append((self.thread, turn, prompt))
                        summary, source = peer.answer(prompt)
                        identity = {'threadId': self.thread, 'turnId': turn}
                        # Same-thread delayed events from a different turn must not
                        # contribute evidence or replace the current reply.
                        stale = {'threadId': self.thread, 'turnId': 'old-turn'}
                        self.events.put({'method': 'item/completed', 'params': {
                            **stale, 'item': {'type': 'webSearch', 'action': {
                                'type': 'openPage', 'url': 'https://example.test/stale'}}}})
                        if source:
                            self.events.put({'method': 'item/started', 'params': {
                                **identity, 'item': {'type': 'webSearch'}}})
                            self.events.put({'method': 'item/completed', 'params': {
                                **identity, 'item': {'type': 'webSearch', 'action': {
                                    'type': 'openPage', 'url': source}}}})
                        self.events.put({'method': 'item/completed', 'params': {
                            **identity, 'item': {'type': 'agentMessage', 'text': json.dumps({
                                'kind': 'result', 'summary': summary, 'question': '', 'tests': []})}}})
                        self.events.put({'method': 'item/completed', 'params': {
                            **stale, 'item': {'type': 'agentMessage', 'text': 'Stale reply, not current JSON'}}})
                        self.events.put({'method': 'turn/completed', 'params': {
                            'threadId': self.thread, 'turn': {'id': turn, 'status': 'completed'}}})
                        return {'turn': {'id': turn}}
                    raise AssertionError('Unexpected protocol request: ' + method)

            def send(self, value):
                raise AssertionError('Unexpected request from fixture peer')

            def close(self):
                pass

        return Connection()


class IntegratedCodexWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix='portfolio-protocol-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / 'repo'
        _record(self.repo, 'TEST-001')
        source = Path(__file__).resolve().parents[2]
        template = self.repo / 'business_portfolio/tools/browser_template.html'
        template.parent.mkdir()
        template.write_bytes((source / 'business_portfolio/tools/browser_template.html').read_bytes())
        for name in TEMPLATES.values():
            (self.repo / name).write_bytes((source / name).read_bytes())
        self.project = create_project(self.repo, 'business_portfolio/niches/demo')
        self.host = ManagerHost(self.repo, self.root / 'state')
        self.addCleanup(self.host.close)
        self.addCleanup(self.host.research.executor.shutdown, wait=True)
        self.addCleanup(self.host.conversations.executor.shutdown, wait=True)

    def peer(self, answer):
        peer = ProtocolPeer(answer)

        @contextmanager
        def disposable_session(executor, workspace, cancelled=None, *, conversation=None):
            # The normal runtime already requires private storage. The fixture
            # replaces OS provisioning and never reads an actual login.
            self.assertFalse(workspace.root.resolve().is_relative_to(self.repo.resolve()))
            config = Config(workspace=workspace.root,
                            data_dir=self.root / 'fixture-runtime' / workspace.run_dir.name)
            config.validate()
            yield config

        session = patch.object(OfficialExecutor, 'session', disposable_session)
        factory = patch('portfolio_manager.research.Codex',
                        side_effect=lambda config, **kw: Codex(config, peer.connect, **kw))
        session.start()
        factory.start()
        def finish_peer():
            try:
                # Keep the disposable peer installed even if an assertion fails
                # while a research or conversation task is still queued.
                self.host.research.executor.shutdown(wait=True, cancel_futures=True)
                self.host.conversations.executor.shutdown(wait=True, cancel_futures=True)
            finally:
                factory.stop()
                session.stop()
        self.addCleanup(finish_peer)
        return peer

    def await_terminal(self, getter):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            row = getter()
            if row and row['status'] not in {'queued', 'running'}:
                self.assertEqual(row['status'], 'complete', row.get('detail', ''))
                return row
            time.sleep(.025)
        self.fail('The integrated run did not settle.')

    def test_project_and_franchise_chats_use_separate_native_threads(self):
        peer = self.peer(lambda context: ('Protocol reply: ' + context['message'], None))
        accounts = self.host.income_accounts
        account = accounts.create('N-demo', 'Private fixture franchise', 'Unshared fixture purpose')
        service = self.host.conversations
        project, franchise = self.project['path'], account.replace('-', ':', 1)
        scopes = [service.scope(project), service.scope(franchise)]
        chats = [service.create(project, 'Research'), service.create(franchise, 'Management')]

        def last(index):
            rows = service.messages(chats[index], scopes[index])
            return rows[-1] if rows else None

        service.send(chats[0], scopes[0], 'Project question')
        service.send(chats[1], scopes[1], 'Franchise question')
        rows = [self.await_terminal(lambda index=index: last(index)) for index in range(2)]
        self.assertNotEqual(rows[0]['runtime_thread'], rows[1]['runtime_thread'])
        self.assertEqual(rows[0]['reply'], 'Protocol reply: Project question')
        self.assertEqual(rows[1]['reply'], 'Protocol reply: Franchise question')
        self.assertEqual(service.messages(chats[0], scopes[1]), [])
        with self.assertRaisesRegex(ValueError, 'workspace'):
            service.send(chats[0], scopes[1], 'Wrong scope')
        for i, message in enumerate(('Project follow-up', 'Franchise follow-up')):
            service.send(chats[i], scopes[i], message)
        for i in range(2):
            result = self.await_terminal(lambda i=i: last(i))
            self.assertEqual(result['runtime_thread'], rows[i]['runtime_thread'])
            self.assertEqual(len(service.messages(chats[i], scopes[i])), 2)
        self.assertEqual(sum(method == 'thread/start' for method, _ in peer.calls), 2)
        self.assertEqual(sum(method == 'thread/resume' for method, _ in peer.calls), 2)
        for _, _, prompt in peer.prompts:
            self.assertNotIn('Unshared fixture purpose', json.dumps(prompt))
            if prompt['message'].startswith('Project'):
                self.assertEqual(prompt['context']['id'], self.project['id'])
            else:
                self.assertNotIn('original_project', prompt)
                self.assertNotIn('body', prompt['context'])

    def test_explicit_file_and_image_inputs_reach_real_protocol(self):
        from portfolio_manager.chat_attachments import image_attachment
        from PIL import Image
        from io import BytesIO
        peer = self.peer(lambda context: ('Reviewed attachments', None))
        service = self.host.conversations
        project = self.project['path']
        scope = service.scope(project)
        chat = service.create(project, 'Research')
        png = BytesIO()
        Image.new('RGB', (4, 3), 'red').save(png, format='PNG')
        image = image_attachment('fixture.png', png.getvalue())
        service.send(chat, scope, 'Review these', attachments=[
            dict(name='notes.txt', kind='text', data='Fixture file contents'), image])
        result = self.await_terminal(lambda: service.messages(chat, scope)[-1])
        self.assertEqual(result['attachment_names'], ['notes.txt', 'fixture.png'])
        request, = [params for method, params in peer.calls if method == 'turn/start']
        self.assertEqual(request['input'][1], {'type': 'image', 'url': 'data:' + image['mime'] + ';base64,' + image['data']})
        context = peer.prompts[0][2]
        self.assertEqual(context['attachments'][0]['text'], 'Fixture file contents')
        self.assertNotIn(image['data'], request['input'][0]['text'])

    def test_creation_attachments_survive_both_independent_research_passes(self):
        from portfolio_manager.chat_attachments import image_attachment
        from PIL import Image
        from io import BytesIO
        peer = self.peer(self.answer_research)
        jobs = self.host.research
        selection = self.project['path']
        png = BytesIO()
        Image.new('RGB', (8, 6), 'blue').save(png, format='PNG')
        image = image_attachment('reference.png', png.getvalue())
        jobs.start_creation(selection, instructions='Research a child based on these materials',
                            attachments=[dict(name='brief.txt', kind='text', data='Fixture brief'), image])
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            row = jobs.latest(selection)
            if row and row['status'] not in {'queued', 'running'}:
                break
            time.sleep(.025)
        self.assertEqual(row['status'], 'awaiting approval', row.get('detail', ''))
        self.assertEqual(jobs.creation_history(selection)[0]['attachment_names'], ['brief.txt', 'reference.png'])
        self.assertEqual(jobs.available_models, ['fixture-visible'])
        self.assertEqual(sum(method == 'model/list' for method, _ in peer.calls), 2)
        requests = [params for method, params in peer.calls if method == 'turn/start']
        self.assertEqual(len(requests), 2)
        self.assertNotEqual(requests[0]['threadId'], requests[1]['threadId'])
        for request in requests:
            self.assertEqual(request['input'][1]['url'], 'data:' + image['mime'] + ';base64,' + image['data'])
        for _, _, context in peer.prompts:
            self.assertEqual(context['attachments'][0]['text'], 'Fixture brief')

    @staticmethod
    def plan(title, source):
        return dict(title=title, body=VERIFIED_BODY + '\n' + source, deadline_days=5,
                    deadline_rationale='Fixture workload, not an external commitment.',
                    estimated_effort_hours=2, cost_cad='0', priority='P2', platforms=['YouTube'],
                    checks=verified_fields()['research_verification'])

    def answer_research(self, context):
        if 'phase_1a_draft' not in context:
            return 'Fixture evidence and initial research draft', 'https://example.test/initial'
        source = 'https://example.test/independent'
        if 'original_project' in context:
            meta, _ = parse_project(context['original_project'])
            meta.update(title='Independently checked fixture', record_type='product_candidate',
                        draft=False, project_update_base_sha256=context['BASE_SHA256'])
            meta.update(verified_fields())
            return '---\n' + json.dumps(meta) + '\n---\n\n' + VERIFIED_BODY + '\n' + source, source
        if 'selected_parent_project' in context:
            candidates = [dict(kind='project', niche='demo', project=self.plan('Verified attached child', source))]
        elif 'reviewed_account_evidence' in context:
            candidates = [dict(kind='project', niche='demo', project=self.plan('New content', source))]
        else:
            candidates = [
                dict(kind='project', niche='demo', project=self.plan('Standalone utility', source)),
                dict(kind='franchise', niche='demo', title='Fixture video franchise',
                     purpose='Produce original educational content', platforms=['YouTube'],
                     projects=[self.plan('Prepare channel', source)]),
            ]
        return json.dumps(dict(verdict='GO', report='Independent fixture review ' + source,
                               candidates=candidates)), source

    def test_research_creation_and_franchise_management_use_two_independent_turns(self):
        peer = self.peer(self.answer_research)
        jobs = self.host.research
        selection = self.project['path']
        jobs.start_project(selection, instructions='Research the supplied utility idea', days=10)
        project_result = self.await_terminal(lambda: jobs.latest(selection))
        meta, _ = parse_project((self.repo / selection).read_text(encoding='utf-8'))
        self.assertEqual(meta['project_phase'], 'working_phase_2')
        self.assertFalse(meta['execution_authorized'])

        niche = 'business_portfolio/niches/demo'
        jobs.start_discovery(niche, instructions='', days=10)
        discovery = self.await_terminal(lambda: jobs.latest(niche))
        account, = self.host.income_accounts.list('N-demo')
        profile = {key: account[key] for key in ('title', 'purpose', 'status', 'platforms')}
        franchise = account['id'].replace('-', ':', 1)
        jobs.start_account(franchise, niche, instructions='Research a new content idea',
                           reviewed_evidence={'profile': profile}, days=10)
        managed = self.await_terminal(lambda: jobs.latest(franchise))
        records = {row['id']: row for row in load_portfolio(self.repo / 'business_portfolio')['records']}
        generated = {row['title']: row for row in records.values()
                     if row.get('origin') == 'integrated_discovery'}
        self.assertEqual(set(generated), {'Standalone utility', 'Prepare channel', 'New content'})
        self.assertIsNone(account_owner(generated['Standalone utility'], records))
        self.assertEqual(account_owner(generated['Prepare channel'], records), account['id'])
        self.assertEqual(account_owner(generated['New content'], records), account['id'])
        self.assertTrue(all(row['project_phase'] == 'working_phase_2' and
                            not row['execution_authorized'] for row in generated.values()))
        for row in (project_result, discovery, managed):
            self.assertNotEqual(row['thread_a'], row['thread_b'])
            self.assertEqual(json.loads(row['evidence_a']), ['https://example.test/initial'])
            self.assertEqual(json.loads(row['evidence_b']), ['https://example.test/independent'])
        self.assertEqual(sum(method == 'thread/start' for method, _ in peer.calls), 6)
        self.assertEqual(sum(method == 'thread/resume' for method, _ in peer.calls), 0)
        self.assertEqual(len({thread for thread, _, _ in peer.prompts}), 6)
        self.assertEqual(peer.prompts[2][2]['owner_instructions'], '')
        self.assertEqual(peer.prompts[4][2]['reviewed_account_evidence']['profile'], profile)

    def test_stale_turn_source_cannot_approve_a_research_result(self):
        self.peer(lambda context: ('Unsubstantiated reply', None))
        selection = self.project['path']
        before = (self.repo / selection).read_bytes()
        jobs = self.host.research
        jobs.start_project(selection)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            row = jobs.latest(selection)
            if row and row['status'] not in {'queued', 'running'}:
                self.assertEqual(row['status'], 'failed')
                self.assertIn('No direct page opens', row['detail'])
                self.assertEqual((self.repo / selection).read_bytes(), before)
                return
            time.sleep(.025)
        self.fail('The rejected research run did not settle.')


if __name__ == '__main__':
    unittest.main()
