from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from portfolio_manager.accounts import Accounts
from portfolio_manager.account_notes import AccountNotes
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.tests.test_runner import _record
from portfolio_manager.integration import ManagerHost
from portfolio_manager.management_evidence import build_evidence, checked_evidence
from portfolio_manager.account_notes_dialog import AccountNotesDialog
from PySide6.QtWidgets import QApplication


class AccountNotesTests(unittest.TestCase):
    def test_revisions_are_private_account_scoped_and_reject_stale_edits(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            accounts = Accounts(Coordinator(repo, root / 'private' / 'coordinator.sqlite3'))
            first = accounts.create('niche', 'First')
            second = accounts.create('niche', 'Second')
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
