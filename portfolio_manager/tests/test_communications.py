from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch

from portfolio_manager.accounts import Accounts
from portfolio_manager.communications import Communications, fetch_imap, _message
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.tests.test_runner import _record


ORIGINAL = (b'From: sender@example.test\r\nSubject: Review request\r\n'
            b'Message-ID: <a@example.test>\r\n\r\nPlease review the assigned task.')
FOLLOWUP = (b'From: sender@example.test\r\nSubject: Re: Review request\r\n'
            b'Message-ID: <b@example.test>\r\nReferences: <a@example.test>\r\n\r\nThe deadline changed.')


class CommunicationsTests(unittest.TestCase):
    def test_transport_uses_tls_read_only_and_bounded_peek(self):
        import threading
        client = Mock()
        client.select.return_value = ('OK', [b'100'])
        client.response.return_value = ('UIDVALIDITY', [b'5'])
        client.uid.side_effect = [('OK', [b'100']), ('OK', [(b'100 FETCH', ORIGINAL)])]
        with patch('portfolio_manager.communications.imaplib.IMAP4_SSL', return_value=client) as connection:
            rows = fetch_imap('mail.example.test', 'owner@example.test', 'INBOX', 'secret', threading.Event())
        self.assertEqual(rows[0][2], 'Review request')
        self.assertTrue(connection.call_args.kwargs['ssl_context'].check_hostname)
        client.select.assert_called_once_with('"INBOX"', readonly=True)
        self.assertEqual([call.args[0] for call in client.uid.call_args_list], ['SEARCH', 'FETCH'])
        self.assertEqual(client.uid.call_args_list[0].args[-1], '71:*')
        self.assertIn('BODY.PEEK[]<0.65536>', client.uid.call_args_list[1].args[-1])
        client.logout.assert_called_once()

    def test_rescan_deduplicates_and_followup_updates_private_assignment(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            repo = root / 'repo'
            _record(repo, 'TEST-001')
            coordinator = Coordinator(repo, root / 'private/state.sqlite3')
            accounts = Accounts(coordinator)
            account = accounts.create('N-demo', 'Account')
            other = accounts.create('N-demo', 'Another account')
            first = _message(ORIGINAL, 'source', '1:1')
            followup = _message(FOLLOWUP, 'source', '1:2')
            self.assertEqual(first[1], followup[1])
            inbox = Communications(coordinator, lambda *args: [first, followup])
            try:
                for added in (2, 0):
                    inbox.check(account, 'mail.example.test', 'owner@example.test', 'INBOX', 'secret')
                    deadline = time.monotonic() + 3
                    while inbox.status(account)[0] == 'running' and time.monotonic() < deadline:
                        time.sleep(.02)
                    self.assertEqual(inbox.status(account), ('complete', f'{added} new messages saved for review.'))
                inbox.save_assignment(account, first[0], 'Review fixture', '2030-04-01')
                inbox.save_assignment(account, followup[0], 'Review fixture', '2030-04-03')
                with self.assertRaisesRegex(ValueError, 'newer message'):
                    inbox.save_assignment(account, first[0], 'Stale edit', '2030-04-01')
                rows = inbox.messages(account)
                self.assertEqual(len(rows), 2)
                self.assertEqual({row['due_date'] for row in rows}, {'2030-04-03'})
                self.assertTrue(all(row['reviewed'] for row in rows))
                self.assertEqual(inbox.messages(other), [])
                self.assertNotIn('password', inbox.mailbox(account))
                with coordinator._database() as db:
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM income_assignments').fetchone()[0], 1)
            finally:
                inbox.close()
                inbox.executor.shutdown(wait=True)
