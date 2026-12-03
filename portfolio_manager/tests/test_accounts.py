from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

from business_portfolio.tools.build_browser import parse_project
from portfolio_manager.accounts import Accounts
from portfolio_manager.account_completion import finish_locked
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.finances import Finances, SCALE
from portfolio_manager.project_lifecycle import _single_writer, read_completions, set_phase
from portfolio_manager.project_management import create_project, move_project
from portfolio_manager.tests.test_runner import _record


class AccountTests(unittest.TestCase):
    def test_root_franchise_rejects_stale_niche_and_serializes_with_catalog_changes(self):
        with TemporaryDirectory() as temp:
            repo = Path(temp)
            _record(repo, 'DEMO-099')
            accounts = Accounts(Coordinator(repo))
            with self.assertRaisesRegex(ValueError, 'active niche'):
                accounts.create('N-missing', 'Would be invisible')
            with _single_writer(repo / 'business_portfolio'):
                with self.assertRaisesRegex(ValueError, 'another chat'):
                    accounts.create('N-demo', 'Concurrent deletion')
            self.assertEqual(accounts.list(), [])

    def test_moving_franchise_preserves_identity_and_rejects_a_cycle(self):
        with TemporaryDirectory() as temp:
            repo = Path(temp)
            _record(repo, 'DEMO-099')
            accounts = Accounts(Coordinator(repo))
            parent = accounts.create('N-demo', 'Parent')
            child = accounts.create('N-demo', 'Child', parent_id=parent)
            with self.assertRaisesRegex(ValueError, 'Circular'):
                accounts.move(parent, child, expected_parent=None)
            self.assertTrue(accounts.move(child, 'DEMO-099', expected_parent=parent))
            self.assertEqual(accounts.get(child)['parent_id'], 'DEMO-099')
            self.assertTrue(accounts.move(child, None, expected_parent='DEMO-099'))
            self.assertEqual(accounts.get(child)['id'], child)

    def test_project_move_changes_effective_owner_and_rejects_mixed_cycle(self):
        import hashlib
        from business_portfolio.tools.project_ownership import account_owner

        with TemporaryDirectory() as temp:
            repo = Path(temp)
            path = _record(repo, 'DEMO-099')
            portfolio = repo / 'business_portfolio'
            template = portfolio / 'tools/browser_template.html'
            template.parent.mkdir()
            template.write_bytes(
                (Path(__file__).resolve().parents[2] / 'business_portfolio/tools/browser_template.html').read_bytes())
            coordinator = Coordinator(repo)
            accounts = Accounts(coordinator)
            owner = accounts.create('N-demo', 'Franchise')
            child = accounts.create('N-demo', 'Child franchise', parent_id='DEMO-099')
            def move(parent):
                return move_project(repo, path, parent, accounts=accounts,
                                    expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            with self.assertRaisesRegex(ValueError, 'Circular'):
                move(child)
            move(owner)
            records, _ = coordinator._catalog()
            self.assertEqual(account_owner(records['DEMO-099'], records), owner)
            self.assertEqual(accounts.get(child)['parent_id'], 'DEMO-099')
            move(None)
            records, _ = coordinator._catalog()
            self.assertIsNone(account_owner(records['DEMO-099'], records))
            self.assertTrue(path.is_file())

    def test_account_status_changes_are_audited_and_optimistic(self):
        with TemporaryDirectory() as temp:
            repo = Path(temp)
            _record(repo, 'DEMO-099')
            coordinator = Coordinator(repo, Path(temp) / 'private' / 'coordinator.sqlite3')
            accounts = Accounts(coordinator)
            ident = accounts.create('N-demo', 'Account')
            self.assertTrue(accounts.update_status(ident, 'active', expected='planning'))
            self.assertFalse(accounts.update_status(ident, 'active', expected='active'))
            self.assertEqual(accounts.get(ident)['status'], 'active')
            with coordinator._database() as db:
                events = [dict(row) for row in db.execute(
                    "SELECT kind,payload FROM income_account_history WHERE account_id=?", (ident,))]
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]['kind'], 'status_changed')
            self.assertEqual(json.loads(events[0]['payload'])['previous_status'], 'planning')
            for status in ('paused', 'discontinued', 'planning'):
                current = accounts.get(ident)['status']
                accounts.update_status(ident, status, expected=current)
            with self.assertRaisesRegex(ValueError, 'status changed'):
                accounts.update_status(ident, 'paused', expected='active')
            with self.assertRaisesRegex(ValueError, 'Choose planning'):
                accounts.update_status(ident, 'deleted', expected='planning')

    def test_mixed_descendants_keep_identity_files_and_conversations_after_ancestor_completion(self):
        import hashlib
        from business_portfolio.tools.franchise_hierarchy import FranchiseHierarchy
        from portfolio_manager.conversations import Conversations
        from portfolio_manager.project_management import delete_project, set_continuing_project

        with TemporaryDirectory() as temp:
            repo = Path(temp) / 'repo'
            _record(repo, 'DEMO-099')
            template = repo / 'business_portfolio/tools/browser_template.html'
            template.parent.mkdir()
            template.write_bytes(
                (Path(__file__).resolve().parents[2] / 'business_portfolio/tools/browser_template.html').read_bytes())
            coordinator = Coordinator(repo, Path(temp) / 'private/coordinator.sqlite3')
            accounts = Accounts(coordinator)
            niche = 'business_portfolio/niches/demo'
            root = create_project(repo, niche, 'Set up operation')
            owner = accounts.create('N-demo', 'Operation', parent_id=root['id'])
            setup = create_project(repo, niche, 'Set up subsidiary', accounts=accounts, account_id=owner)
            branch = accounts.create('N-demo', 'Subsidiary', parent_id=setup['id'])
            child = create_project(repo, niche, 'Active deliverable', accounts=accounts, account_id=branch)
            grandchild = create_project(repo, niche, 'Nested deliverable', accounts=accounts, parent_project=child['id'])
            nested = accounts.create('N-demo', 'Nested operation', parent_id=grandchild['id'])
            leaf = create_project(repo, niche, 'Ongoing work', accounts=accounts, account_id=nested)
            continuing = create_project(repo, niche, 'Follow-up', accounts=accounts, parent_project=setup['id'])
            continuing_path = repo / continuing['path']
            set_continuing_project(repo, continuing_path, True,
                expected_sha256=hashlib.sha256(continuing_path.read_bytes()).hexdigest())
            continuing_franchise = accounts.create('N-demo', 'Follow-up operation', parent_id=continuing['id'])
            survivors = (child, grandchild, leaf, continuing)
            original = {}
            for row in survivors:
                path = repo / row['path']
                (path.parent / 'work/artifact.txt').write_text(row['id'], encoding='utf-8')
                original[row['id']] = path.read_bytes()
            chats = Conversations(coordinator, lambda *args: {'summary': 'Unused fixture'})
            self.addCleanup(chats.executor.shutdown, wait=True)
            self.addCleanup(chats.close)
            chat_id = chats.create(leaf['path'], 'Execution planning', 'Retained conversation')
            for row in (setup, root):
                path = repo / row['path']
                meta, body = parse_project(path.read_text(encoding='utf-8'))
                meta.update(project_phase='working_phase_4', draft=False)
                path.write_text('---\n' + json.dumps(meta) + '\n---\n' + body, encoding='utf-8')
                set_phase(repo, row['path'], 'complete', actor='codex', accounts=accounts,
                    evidence='Finite setup acceptance checks passed in fixture', description='Verified setup',
                    sale_urls=['https://example.test/access'], marketing_urls=['https://example.test/promo'])
            self.assertFalse((repo / setup['path']).exists())
            self.assertEqual(accounts.get(branch)['parent_id'], owner)
            self.assertEqual(accounts.get(continuing_franchise)['parent_id'], continuing['id'])
            self.assertEqual(accounts.get(nested)['parent_id'], grandchild['id'])
            records, _ = coordinator._catalog()
            hierarchy = FranchiseHierarchy(records.values(), accounts.list())
            self.assertIsNone(hierarchy.owning_franchise(root['id']))
            self.assertEqual(records[root['id']]['project_phase'], 'complete')
            self.assertEqual(hierarchy.owning_franchise(child['id']), branch)
            self.assertEqual(hierarchy.owning_franchise(grandchild['id']), branch)
            self.assertEqual(hierarchy.owning_franchise(leaf['id']), nested)
            self.assertEqual(hierarchy.owning_franchise(continuing['id']), owner)
            for row in survivors:
                path = repo / row['path']
                self.assertEqual((path.parent / 'work/artifact.txt').read_text(), row['id'])
                before, _ = parse_project(original[row['id']].decode('utf-8'))
                self.assertEqual(records[row['id']]['due_date'], before['due_date'])
                if row != continuing:
                    self.assertEqual(path.read_bytes(), original[row['id']])
            self.assertEqual(chats.list('project:' + leaf['id'])[0]['id'], chat_id)
            self.assertEqual({row['id'] for row in read_completions(repo)}, {root['id']})
            self.assertEqual({row['id'] for row in accounts.completed_projects(owner)}, {setup['id']})
            with self.assertRaisesRegex(ValueError, 'Move the subfranchises'):
                delete_project(repo, root['path'], accounts=accounts)
            with self.assertRaisesRegex(ValueError, 'active parent project'):
                create_project(repo, niche, 'New task', parent_project=root['id'], accounts=accounts)
            with self.assertRaisesRegex(ValueError, 'active parent project'):
                accounts.create('N-demo', 'New operation', parent_id=root['id'])

    def test_account_planning_and_history_survive_reopen(self):
        with TemporaryDirectory() as temp:
            repo = Path(temp)
            _record(repo, 'DEMO-100')
            coordinator = Coordinator(repo)
            accounts = Accounts(coordinator)
            ident = accounts.create('N-demo', 'Channel', platforms=['YouTube', 'youtube'])
            self.assertTrue(accounts.record_event(ident, 'research-1', 'research', {'result': 'pending'}))
            reopened = Accounts(Coordinator(repo))
            self.assertEqual(reopened.list('N-other'), [])
            row, = reopened.list('N-demo')
            self.assertEqual((row['id'], row['status'], row['platforms']), (ident, 'planning', ['YouTube']))
            self.assertFalse(reopened.record_event(ident, 'research-1', 'research', {'result': 'pending'}))
            with self.assertRaises(ValueError):
                reopened.record_event(ident, 'research-1', 'research', {'result': 'changed'})

    def test_nested_work_is_absorbed_and_retry_preserves_single_event(self):
        with TemporaryDirectory() as temp:
            repo = Path(temp) / 'repo'
            _record(repo, 'DEMO-100')
            portfolio = repo / 'business_portfolio'
            template = portfolio / 'tools/browser_template.html'
            template.parent.mkdir()
            template.write_bytes(
                (Path(__file__).resolve().parents[2] / 'business_portfolio/tools/browser_template.html').read_bytes())
            coordinator = Coordinator(repo, Path(temp) / 'private' / 'coordinator.sqlite3')
            accounts = Accounts(coordinator)
            first = accounts.create('N-demo', 'Printing Tool Business')
            second = accounts.create('N-demo', 'Unrelated Business')
            niche = 'business_portfolio/niches/demo'
            parent = create_project(repo, niche, 'Parent', accounts=accounts, account_id=first)
            with self.assertRaisesRegex(ValueError, 'inherit'):
                create_project(repo, niche, 'Wrong owner', accounts=accounts, account_id=second,
                               parent_project=parent['id'])
            child = create_project(repo, niche, 'Child', accounts=accounts, parent_project=parent['id'])
            continuing = create_project(repo, niche, 'Follow-up', accounts=accounts, parent_project=parent['id'])
            import hashlib
            from portfolio_manager.project_management import set_continuing_project
            continuing_path = repo / continuing['path']
            set_continuing_project(repo, continuing_path, True,
                                   expected_sha256=hashlib.sha256(continuing_path.read_bytes()).hexdigest())
            franchise = accounts.create('N-demo', 'Continuing franchise', parent_id=child['id'])
            ledger = Finances(accounts)
            ledger.record(child['path'], kind='invoice', reference='test-invoice', occurred='2026-01-15', amount='70')
            ledger.record(child['path'], kind='revenue', reference='test-earnings', occurred='2026-01-15', amount='70')
            for project in (parent, child):
                path = repo / project['path']
                meta, body = parse_project(path.read_text(encoding='utf-8'))
                meta.update(project_phase='working_phase_4', draft=False)
                path.write_text('---\n' + json.dumps(meta) + '\n---\n' + body, encoding='utf-8')
            artifact = (repo / child['path']).parent / 'work/artifact.txt'
            artifact.write_text('Completed deliverable', encoding='utf-8')
            evidence = dict(actor='codex', description='Verified test project', evidence='Fixture evidence',
                            sale_urls=['https://example.test/access'], marketing_urls=['https://example.test/promo'],
                            accounts=accounts)
            with self.assertRaisesRegex(ValueError, 'Finish nested'):
                set_phase(repo, parent['path'], 'complete', **evidence)
            with patch('portfolio_manager.account_completion._move_to_recovery', side_effect=OSError('Injected move failure')):
                with self.assertRaisesRegex(OSError, 'Injected'):
                    set_phase(repo, child['path'], 'complete', **evidence)
            self.assertTrue(artifact.exists())
            with _single_writer(portfolio):
                result = finish_locked(repo, child['id'], accounts)
                self.assertEqual(finish_locked(repo, child['id'], accounts), result)
            self.assertFalse(artifact.exists())
            self.assertEqual(accounts.get(franchise)['parent_id'], parent['id'])
            self.assertEqual((Path(result['recovery']) / 'work/artifact.txt').read_text(), 'Completed deliverable')
            child_receipt, = accounts.completed_projects(first)
            self.assertEqual((repo / child_receipt['artifact_directory'] / 'artifact.txt').read_text(),
                             'Completed deliverable')
            self.assertEqual(read_completions(repo), [])
            with patch('portfolio_manager.account_completion._move_to_recovery', side_effect=OSError('Interrupted move')):
                with self.assertRaisesRegex(OSError, 'Interrupted'):
                    set_phase(repo, parent['path'], 'complete', **evidence)
            with _single_writer(portfolio):
                finish_locked(repo, parent['id'], accounts)
            following, _ = parse_project(continuing_path.read_text(encoding='utf-8'))
            self.assertEqual((following['id'], following['parent_id']), (continuing['id'], first))
            self.assertFalse(following['continues_after_parent'])
            self.assertEqual(accounts.get(franchise)['parent_id'], first)
            self.assertEqual({row['id'] for row in accounts.completed_projects(first)}, {parent['id'], child['id']})
            parent_receipt, = [row for row in accounts.completed_projects(first) if row['id'] == parent['id']]
            self.assertEqual(parent_receipt['completed_children'][0]['id'], child['id'])
            self.assertEqual(parent_receipt['franchise_relocations'],
                             [{'id': franchise, 'from': parent['id'], 'to': first}])
            self.assertEqual(accounts.completed_projects(second), [])
            self.assertEqual({row['id'] for row in accounts.all_completed_projects()}, {parent['id'], child['id']})
            account_scope = first.replace('-', ':', 1)
            ledger.record(account_scope, kind='payment', reference='test-payment', occurred='2026-01-16',
                          amount='30', invoice_ref='test-invoice')
            totals = ledger.report(account_scope)['amounts']['CAD']
            self.assertEqual(totals['revenue'], 70 * SCALE)
            self.assertEqual(totals['outstanding'], 40 * SCALE)
            self.assertEqual(ledger.report('.')['amounts']['CAD'], totals)
            self.assertEqual(ledger.report(second.replace('-', ':', 1))['rows'], [])
            with coordinator._database() as db:
                history = db.execute('SELECT account_id, event_id FROM income_account_history ORDER BY event_id').fetchall()
            self.assertEqual([tuple(row) for row in history],
                             [(first, 'completed:' + ident) for ident in sorted((parent['id'], child['id']))])
