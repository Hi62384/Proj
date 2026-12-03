from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from portfolio_manager.accounts import Accounts
from portfolio_manager.account_notes import AccountNotes
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.tests.test_runner import _record
from portfolio_manager.integration import ManagerHost
from portfolio_manager.management_evidence import build_evidence, checked_evidence
from portfolio_manager.discovery import _check_private_duplicates, materialize_discovery
from portfolio_manager.account_notes_dialog import AccountNotesDialog
from PySide6.QtWidgets import QApplication


class AccountNotesTests(unittest.TestCase):
    def test_profile_and_private_completion_are_available_for_owner_review(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            host = ManagerHost(repo, root / 'private')
            try:
                account = host.income_accounts.create('N-demo', 'Science channel',
                    purpose='Original science videos', platforms=['YouTube', 'TikTok'])
                evidence = build_evidence(host, account)
                self.assertEqual(evidence['profile'], dict(title='Science channel', purpose='Original science videos',
                    status='planning', platforms=['YouTube', 'TikTok']))
                for invalid in ({**evidence['profile'], 'purpose': 'sk-' + 'a' * 30},
                                {**evidence['profile'], 'platforms': ['YouTube', 'youtube']},
                                {**evidence['profile'], 'status': 'complete'}):
                    with self.assertRaises(ValueError):
                        checked_evidence({'profile': invalid})
                with host.coordinator._database(write=True) as db:
                    project = host.private_projects._insert(db, account, None, 'Private deliverable',
                                                            '2030-01-01', 'owner-created')
                def save(state, notes):
                    current = host.private_projects.get(project)
                    host.private_projects.save(project, revision=current['revision'], title=current['title'],
                        due=current['due_date'], state=state, notes=notes)
                save('complete', 'Verified delivery details')
                evidence = build_evidence(host, account)
                self.assertEqual(evidence['history']['completed_projects'], 1)
                self.assertEqual(evidence['completed_work']['items'], [dict(id=project,
                    title='Private deliverable', description='Verified delivery details')])
                save('working', 'Reopened for revision')
                self.assertEqual(build_evidence(host, account)['history']['completed_projects'], 0)
                save('complete', 'Revised delivery accepted')
                evidence = build_evidence(host, account)
                self.assertEqual(evidence['history']['completed_projects'], 1)
                self.assertEqual(evidence['completed_work']['items'][0]['description'], 'Revised delivery accepted')
                secret = host.income_accounts.create('N-demo', 'Private profile', purpose='sk-' + 'a' * 30)
                self.assertNotIn('profile', build_evidence(host, secret))
            finally:
                host.close()

    def test_revisions_are_private_account_scoped_and_reject_stale_edits(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            accounts = Accounts(Coordinator(repo, root / 'private' / 'coordinator.sqlite3'))
            first = accounts.create('N-demo', 'First')
            second = accounts.create('N-demo', 'Second')
            notes = AccountNotes(accounts)
            ident = notes.save(first, category='Strategy', body='Original plan')
            notes.save(first, note=ident, expected=1, category='Strategy', body='Revised plan')
            with self.assertRaisesRegex(ValueError, 'changed'):
                notes.save(first, note=ident, expected=1, category='Strategy', body='Stale edit')
            with self.assertRaisesRegex(ValueError, 'changed'):
                notes.save(second, note=ident, expected=2, category='Strategy', body='Cross-account edit')
            notes.save(first, note=ident, expected=2, category='Strategy', body='Revised plan', status='resolved')
            self.assertEqual(notes.list(first)[0]['status'], 'resolved')
            self.assertEqual([row['body'] for row in notes.history(first, ident)],
                             ['Revised plan', 'Revised plan', 'Original plan'])
            self.assertEqual(notes.list(second), [])
            self.assertEqual(AccountNotes(Accounts(Coordinator(repo, root / 'private' / 'coordinator.sqlite3')))
                             .history(first, ident)[-1]['body'], 'Original plan')

    def test_refuses_storage_inside_checkout(self):
        with TemporaryDirectory() as temp:
            repo = Path(temp)
            _record(repo, 'FAKE-001')
            notes = AccountNotes(Accounts(Coordinator(repo)))
            self.assertFalse(notes.available)
            with self.assertRaisesRegex(ValueError, 'private controller storage'):
                notes.list('account')

    def test_management_disclosure_includes_only_bounded_active_notes_and_requires_valid_shape(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            host = ManagerHost(repo, root / 'private')
            try:
                account = host.income_accounts.create('N-demo', 'Fixture')
                host.account_notes.save(account, category='Strategy', body='A' * 700)
                host.account_notes.save(account, category='Lesson', body='Resolved', status='resolved')
                host.account_notes.save(account, category='Other', body='sk-' + 'a' * 30)
                section = build_evidence(host, account)['notes']
                self.assertEqual(section, {'items': [{'category': 'Strategy', 'text': 'A' * 600}]})
                self.assertEqual(checked_evidence({'notes': section}), {'notes': section})
                with self.assertRaises(ValueError):
                    checked_evidence({'notes': {'items': [{'category': 'Strategy', 'text': 'A' * 601}]}})
                with self.assertRaises(ValueError):
                    checked_evidence({'notes': {'items': [{'category': 'Strategy', 'text': 'sk-' + 'a' * 30}]}})
                with self.assertRaises(ValueError):
                    checked_evidence({'completed_work': {'items': [{'id': 'DEMO-001', 'title': 'Work',
                        'description': 'sk-' + 'a' * 30}]}})
                with host.coordinator._database(write=True) as db:
                    for number in range(22):
                        db.execute('''INSERT INTO private_account_projects
                            (id,account_id,thread_key,title,due_date,state,notes,source_version)
                            VALUES (?,?,NULL,?,?,'working','private details','fixture')''',
                            (f'fixture-{number}', account, f'Project {number:02d}', '2027-01-01'))
                    db.execute('''INSERT INTO private_account_projects
                        (id,account_id,thread_key,title,due_date,state,notes,source_version)
                        VALUES (?,?,NULL,?,NULL,'working','','fixture')''', ('secret', account, 'sk-' + 'a' * 30))
                open_work = build_evidence(host, account)['open_work']
                self.assertEqual((len(open_work['items']), open_work['omitted']), (20, 3))
                self.assertEqual(open_work['items'][0], {'title': 'Project 00', 'state': 'working', 'due': '2027-01-01'})
                self.assertNotIn('private details', str(open_work))
                self.assertEqual(checked_evidence({'open_work': open_work}), {'open_work': open_work})
                child = host.income_accounts.create('N-demo', 'Child franchise',
                                                    purpose='Private operating plan', parent_id=account)
                host.income_accounts.create('N-demo', 'Grandchild franchise', parent_id=child)
                host.income_accounts.create('N-demo', 'Unrelated franchise')
                summary = build_evidence(host, account)['subfranchises']
                self.assertEqual(summary, {'items': [{'title': 'Child franchise', 'status': 'planning'},
                                                     {'title': 'Grandchild franchise', 'status': 'planning'}],
                                           'omitted': 0})
                with self.assertRaisesRegex(ValueError, 'matches an active private project'):
                    _check_private_duplicates(host.income_accounts, account,
                                              [SimpleNamespace(title='  PROJECT   00 ')])
                with patch('portfolio_manager.discovery.create_project') as create:
                    with self.assertRaisesRegex(ValueError, 'matches an active private project'):
                        materialize_discovery(repo, host.income_accounts,
                            [({'id': 'N-demo', 'path': 'demo'}, None, [SimpleNamespace(title='Project 00')])],
                            {'account_id': account, 'days': 21}, lambda: False)
                    create.assert_not_called()
                other = host.income_accounts.create('N-demo', 'Other account')
                _check_private_duplicates(host.income_accounts, other, [SimpleNamespace(title='Project 00')])
                with self.assertRaises(ValueError):
                    checked_evidence({'open_work': {'items': [{'title': 'x', 'state': 'working',
                                                                'due': 'not-a-date'}], 'omitted': 0}})
            finally:
                host.close()

    def test_dialog_shows_history_and_resolve_reopen(self):
        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            accounts = Accounts(Coordinator(repo, root / 'private' / 'coordinator.sqlite3'))
            account = accounts.create('N-demo', 'Fixture')
            notes = AccountNotes(accounts)
            ident = notes.save(account, category='Lesson', body='First lesson')
            dialog = AccountNotesDialog(None, notes, account)
            try:
                self.assertIn('First lesson', dialog.preview.toPlainText())
                dialog._toggle()
                self.assertEqual(notes.list(account)[0]['status'], 'resolved')
                dialog._toggle()
                self.assertEqual(notes.list(account)[0]['status'], 'active')
                self.assertEqual(len(notes.history(account, ident)), 3)
                self.assertIn('Revision 1', dialog.preview.toPlainText())
            finally:
                dialog.deleteLater()
                app.processEvents()
