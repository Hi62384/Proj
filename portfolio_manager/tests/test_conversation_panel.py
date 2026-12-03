"""Programmatic drafts and reviews must reveal their conversation workspace."""
import os
import unittest
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication
    from portfolio_manager.conversation_panel import ConversationPanel
except ModuleNotFoundError:
    QApplication = None


@unittest.skipUnless(QApplication, 'PySide6 is required')
class ConversationPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def panel(self):
        conversations = Mock()
        conversations.scope.return_value = 'account:account-test'
        threads = []
        conversations.list.side_effect = lambda scope: list(threads)
        conversations.messages.return_value = []

        def create(selection, purpose, *, title):
            ident = 'thread-' + str(len(threads))
            threads.append({'id': ident, 'title': title})
            return ident

        conversations.create.side_effect = create
        panel = ConversationPanel(conversations)
        panel.set_selection('account:test')
        self.addCleanup(panel.deleteLater)
        return panel, conversations

    def test_every_programmatic_review_requests_visible_chat_even_when_already_open(self):
        panel, conversations = self.panel()
        opened = []
        panel.conversation_opened.connect(lambda: opened.append(panel.threads.currentData()))
        for action in ('analyze_communication', 'analyze_browser_excerpt', 'draft_job_application',
                       'draft_contract_proposal', 'analyze_content_results'):
            with self.subTest(action=action):
                previous = len(opened)
                getattr(panel, action)('account-test', 'Owner-approved excerpt')
                self.assertEqual(len(opened), previous + 1)
                self.assertEqual(opened[-1], panel.threads.currentData())
                self.assertTrue(panel.toggle.isChecked())
                self.assertIn('Owner-approved excerpt', conversations.send.call_args.args[-1])

    def test_send_error_is_revealed_but_stale_account_does_not_switch_chat(self):
        panel, conversations = self.panel()
        opened = Mock()
        panel.conversation_opened.connect(opened)
        conversations.send.side_effect = ValueError('This conversation is already responding.')
        panel.draft_job_application('account-test', 'Approved opportunity')
        opened.assert_called_once_with()
        self.assertIn('already responding', panel.status.text())
        opened.reset_mock()
        conversations.send.reset_mock()
        panel.analyze_content_results('another-account', 'Wrong account')
        opened.assert_not_called()
        conversations.send.assert_not_called()


if __name__ == '__main__':
    unittest.main()
