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


    def test_scoped_form_review_revalidates_scope_and_destination(self):
        app = QApplication.instance() or QApplication([])
        browsers = Mock()
        panel = AccountBrowserPanel(browsers)
        panel.account = 'project-DEMO-001'
        scope = dict(account=panel.account, title='Release', binding={'milestone': 'release-01'},
                     target=dict(mode='public', platform='Example', host='example.test', criteria='Published'),
                     files=[])
        review = dict(form_review='a'*32, destination='https://example.test/publish',
                      label='Publish', fields=[dict(name='title', value='Fixture')])
        try:
            with patch.object(panel, 'refresh'), patch.object(panel, '_start') as start:
                panel.set_delivery_context(lambda: scope.copy())
                with patch.object(QDialog, 'exec', return_value=QDialog.DialogCode.Accepted):
                    panel._confirm_form(dict(review, destination='https://other.test/publish'))
                    start.assert_not_called()
                    panel._confirm_form(review)
                    start.assert_called_once()
                    authorize = start.call_args.kwargs['authorize']
                    authorize()
                    scope['binding'] = {'milestone': 'release-02'}
                    with self.assertRaisesRegex(ValueError, 'delivery changed'):
                        authorize()
        finally:
            panel.deleteLater()
            app.processEvents()

    def test_scoped_delivery_uses_verified_file_and_rejects_changed_review(self):
        app = QApplication.instance() or QApplication([])
        browsers = Mock()
        panel = AccountBrowserPanel(browsers)
        panel.account = 'fixture-account'
        panel.observation = 'observation'
        panel.upload_targets = [{'destination': 'https://other.test/upload', 'element': 1, 'label': 'Other'},
                                {'destination': 'https://example.test/upload', 'element': 2, 'label': 'File'}]
        chosen = dict(name='deliverables/summary.md', path='/private/summary.md', sha256='a'*64)
        scope = dict(account=panel.account, title='Task',
                     target=dict(mode='account', platform='Example', host='example.test', criteria='Delivered'),
                     files=[chosen])
        try:
            with patch.object(panel, 'refresh'):
                panel.set_delivery_context(lambda: scope)
                with patch.object(panel, '_start') as start, patch(
                        'portfolio_manager.account_browser_panel.QInputDialog.getItem',
                        return_value=(chosen['name'], True)), patch(
                        'portfolio_manager.account_browser_panel.QFileDialog.getOpenFileName') as picker:
                    panel._stage_upload()
                    picker.assert_not_called()
                    start.assert_called_once_with(browsers.stage_upload, 'observation', 2, chosen['path'])
                with self.assertRaisesRegex(ValueError, 'staged bytes'):
                    panel._display(dict(upload_review='b'*32, file='summary.md', sha256='b'*64,
                                        destination='https://example.test/upload'))
                panel._display(dict(upload_review='b'*32, file='summary.md', sha256=chosen['sha256'],
                                    destination='https://example.test/upload', bytes=10, field='file', csrf=0))
                scope['files'] = []
                with patch.object(panel, '_start') as start:
                    panel._approve_upload()
                    start.assert_not_called()
                    self.assertIsNone(panel.pending_upload)
        finally:
            panel.deleteLater()
            app.processEvents()
