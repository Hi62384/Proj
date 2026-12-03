from unittest import TestCase
from unittest.mock import Mock
from unittest.mock import patch
from contextlib import contextmanager
from hashlib import sha256
import sqlite3
from urllib.parse import urlencode

from portfolio_manager.browser_forms import StagedForm, form_target
from apps.codex_desktop_assistant.assistant.permissions import Denied


class BrowserFormTests(TestCase):
    def test_destinations_and_hidden_fields_are_scoped(self):
        element = Mock()
        target = {'url': 'https://example.test/submit', 'label': 'Send',
                  'pairs': [{'name': 'subject', 'value': 'Fixture', 'hidden': False},
                            {'name': 'csrf_token', 'value': 'verification', 'hidden': True}]}
        element.evaluate.return_value = target
        self.assertEqual(form_target(element, 'https://example.test:443'), target)
        for url in ('https://elsewhere.test/submit', 'https://example.test/checkout',
                    'https://example.test/auth', 'https://example.test/submit?secret=1'):
            element.evaluate.return_value = {**target, 'url': url}
            self.assertIsNone(form_target(element, 'https://example.test:443'))
        element.evaluate.return_value = {**target, 'pairs': [{'name': 'secret', 'value': 'x', 'hidden': True}]}
        self.assertIsNone(form_target(element, 'https://example.test:443'))

    def test_legacy_raw_fingerprint_still_blocks_exact_replay(self):
        db = sqlite3.connect(':memory:')
        db.execute('''CREATE TABLE account_form_attempts (account TEXT, endpoint TEXT, sha256 TEXT,
                   status TEXT, http_status INTEGER, timestamp TEXT, PRIMARY KEY(account,endpoint,sha256))''')
        target = {'url': 'https://example.test/submit', 'label': 'Send', 'pairs': [
            {'name': 'subject', 'value': 'Fixture', 'hidden': False},
            {'name': 'csrf_token', 'value': 'verification', 'hidden': True}]}
        body = urlencode([(pair['name'], pair['value']) for pair in target['pairs']]).encode('ascii')
        db.execute("INSERT INTO account_form_attempts VALUES (?,?,?,'uncertain',NULL,'now')",
                   ('account', target['url'], sha256(body).hexdigest()))
        @contextmanager
        def database(*, write=False):
            yield db
        coordinator = Mock()
        coordinator._database.side_effect = database
        @contextmanager
        def request(*args, before_send, **kwargs):
            before_send()
            yield Mock(status=200), None
        try:
            with patch('portfolio_manager.browser_forms.account_request', side_effect=request):
                with self.assertRaisesRegex(Denied, 'already attempted'):
                    StagedForm.create('observation', 1, target).send(coordinator, 'account', Mock(), [])
        finally:
            db.close()
