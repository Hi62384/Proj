import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from portfolio_manager.conversations import GLOBAL
from portfolio_manager.integration import ManagerHost
from portfolio_manager.portfolio_chat import inventory, shared, manager_plan, parse_reply, apply_reviewed
from portfolio_manager.tests.test_runner import _record, _wait


class PortfolioChatTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        path = _record(root / 'repo', 'DEMO-001')
        path.write_text(path.read_text().replace('"schema_version": 1', '"schema_version": 1, "project_phase": "working_phase_1"'))
        host = self.host = ManagerHost(root / 'repo', root / 'state')
        self.addCleanup(host.close)
        self.account = host.income_accounts.create('N-demo', 'Birds')
        host.franchise_tasks.create(self.account.replace('-', ':', 1), 'Write script', 7)
        self.chat = host.conversations
        self.chat.native_turn = None
        self.chat.resources = None
        self.thread = self.chat.create(GLOBAL, 'Management')
        self.prompts = []
        self.chat.turn = self.fake

    def fake(self, ident, kind, prompt, *args):
        self.prompts.append(prompt)
        return dict(summary=self.reply)

    def propose(self, kind, op, text=''):
        rows = inventory(self.host)
        i = next(i for i, r in enumerate(rows) if r['kind'] == kind)
        self.reply = 'For review.\nPORTFOLIO_ACTION ' + json.dumps(dict(op=op, target=i, text=text))
        self.chat.send(self.thread, GLOBAL, 'Please help', portfolio_context=rows)
        _wait(lambda: self.chat.messages(self.thread, GLOBAL)[-1]['status'] in ('failed', 'complete'))
        turn = self.chat.messages(self.thread, GLOBAL)[-1]
        self.assertEqual(turn['status'], 'complete', turn['detail'])
        return turn

    def test_brainstorm_and_validation(self):
        rows = inventory(self.host)
        self.assertTrue({'project', 'franchise', 'task'} <= {r['kind'] for r in rows})
        self.assertFalse(any('selection' in r for r in shared(rows)))
        for data in ('{}', '{"target":true,"op":"open"}', '{"target":0,"op":"enable"}',
                     '{"target":0,"op":"run"}', '{"target":-1,"op":"chat"}'):
            self.assertFalse(parse_reply('PORTFOLIO_ACTION ' + data, rows)[1])
        self.assertEqual(parse_reply('Ideas', rows), ('Ideas', ''))
        with self.assertRaises(ValueError):
            self.chat.send(self.thread, GLOBAL, 'help')

    def test_manager_only_after_review(self):
        turn = self.propose('franchise', 'enable')
        self.assertNotIn('Prepare a local handoff', self.prompts[0])
        self.assertFalse(self.host.schedules.manager(self.account)['enabled'])
        plan = manager_plan(self.host, self.account)
        apply_reviewed(self.host, turn, plan=plan)
        self.assertTrue(self.host.schedules.manager(self.account)['enabled'])
        turn = self.propose('franchise', 'disable')
        apply_reviewed(self.host, turn, plan=manager_plan(self.host, self.account))
        self.assertFalse(self.host.schedules.manager(self.account)['enabled'])

    def test_research_once(self):
        turn = self.propose('project', 'research_chat', 'Study birds')
        self.reply = 'Research ideas'
        thread = apply_reviewed(self.host, turn)
        scope = 'project:DEMO-001'
        self.assertEqual(self.chat.messages(thread, scope)[0]['message'], 'Study birds')
        _wait(lambda: self.chat.messages(thread, scope)[0]['status'] == 'complete')
        with self.assertRaises(ValueError):
            apply_reviewed(self.host, turn)
        self.assertEqual([c['purpose'] for c in self.chat.list(scope)], ['Research', 'Execution planning'])

    def test_planning_only_record_can_chat_without_body(self):
        file = _record(self.host.repo, 'DEMO-002')
        file.write_text(file.read_text().replace('"public"', '"public_planning_only"'))
        project = next(r for r in inventory(self.host) if r['id'] == 'DEMO-002')
        self.assertEqual(project['context'], 'messages only')
        thread = self.chat.create(project['selection'], 'Research')
        self.reply = 'Here are ideas'
        self.chat.send(thread, 'project:DEMO-002', 'Research birds')
        _wait(lambda: self.chat.messages(thread, 'project:DEMO-002')[-1]['status'] == 'complete')
        self.assertNotIn('Fictional work only', self.prompts[-1])

    def test_send_to_named_chat(self):
        target = self.chat.create(self.account.replace('-', ':', 1), 'Management', 'Bird strategy')
        turn = self.propose('conversation', 'message', 'Explore bird topics')
        self.reply = 'Ideas'
        self.assertEqual(apply_reviewed(self.host, turn), target)
        scope = 'account:' + self.account
        _wait(lambda: self.chat.messages(target, scope)[0]['status'] == 'complete')
        self.assertEqual(self.chat.messages(target, scope)[0]['message'], 'Explore bird topics')

    def test_task_research_is_discussion_only(self):
        turn = self.propose('task', 'research_chat', 'Explore')
        with patch.object(self.host.research, 'start_creation') as start:
            apply_reviewed(self.host, turn, limits=dict(days=10, budget='0'))
            start.assert_called_once_with(json.loads(turn['proposal'])['row']['selection'],
                                          instructions='Explore', creation_mode='none', days=10, budget='0')

    def test_stop_and_stale_manager(self):
        turn = self.propose('franchise', 'enable')
        plan = manager_plan(self.host, self.account)
        self.host.schedules.set_manager(self.account, False, instructions='New guidance')
        with self.assertRaisesRegex(ValueError, 'settings changed'):
            apply_reviewed(self.host, turn, plan=plan)
        self.host.coordinator.stop_all(emergency=True)
        with self.assertRaisesRegex(ValueError, 'Resume'):
            apply_reviewed(self.host, turn, plan=manager_plan(self.host, self.account))
        self.assertFalse(self.host.schedules.manager(self.account)['enabled'])

    def test_superseded_action_and_limits(self):
        old = self.propose('project', 'research', 'Explore')
        new = self.propose('project', 'research', 'Explore')
        limits = dict(days=14, budget='35')
        with patch.object(self.host.research, 'start_project') as start:
            with self.assertRaises(ValueError):
                apply_reviewed(self.host, old, limits=limits)
            apply_reviewed(self.host, new, limits=limits)
            start.assert_called_once_with(json.loads(new['proposal'])['row']['selection'], instructions='Explore', **limits)
