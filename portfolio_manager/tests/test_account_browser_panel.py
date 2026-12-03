import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QDialog
from portfolio_manager.account_browser_panel import AccountBrowserPanel


class AccountBrowserPanelTests(unittest.TestCase):
    def test_form_is_sent_only_after_explicit_dialog_acceptance(self):
        app = QApplication.instance() or QApplication([])
        browsers = Mock()
        panel = AccountBrowserPanel(browsers)
        panel.account = 'fixture-account'
        review = {'form_review': 'a' * 32, 'destination': 'https://example.test/submit',
                  'label': 'Send', 'fields': [{'name': 'subject', 'value': 'Fixture'}]}
        try:
            with patch.object(panel, '_start') as start, patch.object(QDialog, 'exec', return_value=QDialog.DialogCode.Rejected):
                panel._confirm_form(review)
                start.assert_not_called()
            with patch.object(panel, '_start') as start, patch.object(QDialog, 'exec', return_value=QDialog.DialogCode.Accepted):
                panel._confirm_form(review)
                start.assert_called_once_with(browsers.send_form, review['form_review'])
        finally:
            panel.deleteLater()
            app.processEvents()
