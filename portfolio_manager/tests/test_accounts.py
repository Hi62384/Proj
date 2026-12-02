from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from portfolio_manager.accounts import Accounts
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.tests.test_runner import _record


class AccountTests(unittest.TestCase):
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
