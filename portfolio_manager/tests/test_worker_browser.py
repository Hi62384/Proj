from concurrent.futures import Future
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from portfolio_manager.worker_browser import WorkerBrowser


class WorkerBrowserTests(unittest.TestCase):
    def setUp(self):
        self.coordinator = SimpleNamespace(repo=Path('/repo'), db_path=Path('/private/state'))
        self.account = 'account-' + 'a' * 32
        self.coordinator._catalog = lambda: ({'P-001': {'id': 'P-001', 'account_id': self.account}}, [])
        self.browsers = Mock()
        self.browsers.agent_share_token.return_value = 'share-token'
        self.browsers.status.return_value = 'open'
        self.service = WorkerBrowser(self.coordinator, self.browsers)

    def test_shared_page_is_scoped_and_strips_forms_and_private_fields(self):
        self.assertEqual(self.service.available('P-001'), (self.account, 'share-token'))
        self.assertIsNone(self.service.available('P-999'))
        future = Future()
        future.set_result({'title': 'Page', 'url': 'https://example.test/', 'text': 'Visible page',
                           'observation': 'obs', 'download_links': [{'element': 1, 'label': 'View',
                                                                    'url': 'https://example.test/view'},
                                                                   {'element': 2, 'label': 'Delete',
                                                                    'url': 'https://example.test/item/1'},
                                                                   {'element': 3, 'label': 'Open',
                                                                    'url': 'https://example.test/delete/item'}],
                           'controls': [{'value': 'Private form value'}], 'upload_targets': ['private'],
                           'diagnostics': ['private']})
        self.browsers.agent_command.return_value = future
        result = self.service.command('P-001', self.account, 'share-token',
                                      {'operation': 'inspect', 'observation': '', 'element': 0}, Event())
        self.assertEqual(result['links'][0]['label'], 'View')
        self.assertEqual(len(result['links']), 1)
        self.assertNotIn('Private form value', str(result))
        self.assertNotIn('upload_targets', result)
        self.browsers.agent_command.assert_called_once_with(self.account, 'share-token', 'inspect', observation='', element=0)

    def test_revoked_share_and_protected_text_are_not_returned(self):
        future = Future(); future.set_result({'text': 'sk-' + 'a' * 24})
        self.browsers.agent_command.return_value = future
        with self.assertRaisesRegex(ValueError, 'protected credentials'):
            self.service.command('P-001', self.account, 'share-token',
                                 {'operation': 'inspect', 'observation': '', 'element': 0}, Event())
        self.browsers.agent_share_token.return_value = None
        with self.assertRaisesRegex(ValueError, 'revoked'):
            self.service.command('P-001', self.account, 'share-token',
                                 {'operation': 'inspect', 'observation': '', 'element': 0}, Event())
        with patch.object(self.service, 'owner', return_value='different-account'):
            with self.assertRaisesRegex(ValueError, 'account changed'):
                self.service.command('P-001', self.account, 'share-token',
                                     {'operation': 'inspect', 'observation': '', 'element': 0}, Event())

    def test_shared_screenshot_is_returned_as_a_bounded_image(self):
        future = Future(); future.set_result(b'\x89PNG\r\n\x1a\nfixture')
        self.browsers.agent_command.return_value = future
        result = self.service.command('P-001', self.account, 'share-token',
                                      {'operation': 'screenshot', 'observation': '', 'element': 0}, Event())
        self.assertTrue(result.url.startswith('data:image/png;base64,'))
        self.browsers.agent_share_token.return_value = None
        with self.assertRaisesRegex(ValueError, 'revoked'):
            self.service.command('P-001', self.account, 'share-token',
                                 {'operation': 'screenshot', 'observation': '', 'element': 0}, Event())

    def test_download_metadata_is_bounded_to_the_saved_attachment(self):
        future = Future(); future.set_result({'download': 'report.txt', 'bytes': 42, 'private': 'hidden'})
        self.browsers.agent_command.return_value = future
        result = self.service.command('P-001', self.account, 'share-token',
                                      {'operation': 'download', 'observation': 'obs', 'element': 2}, Event())
        self.assertEqual(result, {'download': 'report.txt', 'bytes': 42, 'location': 'private account downloads'})
        self.browsers.agent_share_token.return_value = None
        with self.assertRaisesRegex(ValueError, 'revoked'):
            self.service.command('P-001', self.account, 'share-token',
                                 {'operation': 'download', 'observation': 'obs', 'element': 2}, Event())
