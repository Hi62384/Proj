"""Owner controls for one account's background browser."""
from concurrent.futures import CancelledError
from copy import deepcopy
import sqlite3

from PySide6.QtCore import QSignalBlocker, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from .excerpt_dialog import review_excerpt


class AccountBrowserPanel(QWidget):
    analyze_excerpt = Signal(str, str)

    def __init__(self, browsers):
        super().__init__()
        self.browsers = browsers
        self.account = None
        self.future = None
        self.observation = None
        self.download_links = []
        self.upload_targets = []
        self.extended_upload_targets = []
        self.submit_targets = []
        self.pending_upload = None
        self.delivery_context = None
        self.scoped_upload = None
        self.last_status = None
        self._seen_agent_prepared = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.toggle = QPushButton('Account browser')
        self.toggle.setCheckable(True)
        layout.addWidget(self.toggle)
        self.content = QWidget()
        self.content.hide()
        self.toggle.toggled.connect(self.content.setVisible)
        layout.addWidget(self.content)
        content = QVBoxLayout(self.content)
        content.setContentsMargins(0, 0, 0, 0)
        address = QHBoxLayout()
        content.addLayout(address)
        self.url = QLineEdit()
        self.url.setPlaceholderText('https://…')
        self.url.setAccessibleName('Account browser address')
        self.url.returnPressed.connect(self._navigate)
        self.open_page = self._button(address, 'Open page', self._navigate)
        address.insertWidget(0, self.url, 1)

        actions = QHBoxLayout()
        content.addLayout(actions)
        self.inspect = self._button(actions, 'Inspect', lambda: self._read('inspect'))
        self.screenshot = self._button(actions, 'Screenshot', lambda: self._read('screenshot'))
        navigation_actions = QHBoxLayout()
        content.addLayout(navigation_actions)
        self.close_browser = self._button(navigation_actions, 'Close browser', self._stop)
        self.navigation = QPushButton('⋯')
        self.navigation.setAccessibleName('Browser navigation')
        menu = QMenu(self.navigation)
        self.navigation_actions = [menu.addAction(label, lambda checked=False, op=command: self._read(op))
                                   for label, command in (('Back', 'back'), ('Forward', 'forward'), ('Reload', 'reload'))]
        menu.addSeparator()
        self.manual_sign_in = menu.addAction('Sign in manually…', self._sign_in)
        self.review_page = menu.addAction('Analyze page excerpt with Codex…', self._review_page)
        menu.addSeparator()
        self.open_link = menu.addAction('Open page link…', self._open_link)
        self.download_link = menu.addAction('Download attachment…', self._download)
        self.show_downloads = menu.addAction('Open account downloads folder', self._open_downloads)
        self.attach_file = menu.addAction('Choose file for upload…', self._stage_upload)
        self.leave_delivery = menu.addAction('Leave verified delivery mode', self._leave_delivery)
        self.leave_delivery.setVisible(False)
        self.approve_upload = menu.addAction('Review and upload…', self._approve_upload)
        self.show_uploads = menu.addAction('Upload history…', self._upload_history)
        self.review_form = menu.addAction('Review prepared form…', self._review_form)
        self.show_forms = menu.addAction('Form submission history…', self._form_history)
        self.navigation.setMenu(menu)
        navigation_actions.addWidget(self.navigation)
        self.agent_share = QCheckBox('Share with project workers')
        self.agent_share.setToolTip('Shared page text, screenshots, link labels, and text attachments a worker downloads may be sent to hosted Codex. '
                                    'Screenshot form controls are masked, but other private page content may be visible. '
                                    'Workers can inspect, follow GET links, and save attachments to this account’s private downloads; known action URLs are blocked, '
                                    'but a site can still attach side effects to a GET. Workers can prepare form fields locally; '
                                    'traffic pauses and the owner must explicitly review any supported form submission. '
                                    'Share before starting a worker or its next turn.')
        self.agent_share.toggled.connect(self._share_agent)
        content.addWidget(self.agent_share)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        content.addWidget(self.status)
        self.page_text = QPlainTextEdit()
        self.page_text.setReadOnly(True)
        self.page_text.setAccessibleName('Account browser page preview')
        self.page_text.setMaximumHeight(130)
        content.addWidget(self.page_text)
        self.image = QLabel()
        self.image.setAccessibleName('Account browser screenshot')
        self.image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Maximum)
        self.image.hide()
        content.addWidget(self.image)

        form = QVBoxLayout()
        content.addLayout(form)
        self.fields = QComboBox()
        self.fields.setAccessibleName('Form field')
        self.fields.setMinimumContentsLength(10)
        self.fields.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        form.addWidget(self.fields, 1)
        self.prepare = self._button(form, 'Prepare field…', self._prepare)
        self.close_browser.setEnabled(False)

    @staticmethod
    def _button(layout, label, handler):
        button = QPushButton(label)
        button.clicked.connect(handler)
        layout.addWidget(button)
        return button

    def set_account(self, account):
        if account == self.account:
            return
        self._leave_delivery()
        self.account, self.future = account, None
        self.last_status = None
        self._seen_agent_prepared = False
        self.setVisible(account is not None)
        self.url.clear()
        self.status.clear()
        self._clear_page()
        self.refresh()

    def set_delivery_context(self, provider):
        scope = provider()
        if scope['account'] != self.account:
            raise ValueError('Open the owning account first.')
        self.delivery_context = provider
        self.scoped_upload = self.pending_upload = None
        self.leave_delivery.setVisible(True)
        self.attach_file.setText('Choose verified deliverable…')
        self.status.setText('Verified delivery: ' + scope['title'] + ' · Open the approved upload page, then choose a verified deliverable.')
        self.refresh()

    def _leave_delivery(self):
        self.delivery_context = self.scoped_upload = self.pending_upload = None
        self.leave_delivery.setVisible(False)
        self.attach_file.setText('Choose file for upload…')

    def _clear_page(self):
        self.observation = None
        self.download_links = []
        self.upload_targets = []
        self.extended_upload_targets = []
        self.submit_targets = []
        self.pending_upload = self.scoped_upload = None
        self.fields.clear()
        self.page_text.clear()
        self.image.clear()
        self.image.hide()

    def _start(self, operation, *args, **kwargs):
        try:
            self.future = operation(self.account, *args, **kwargs)
        except (ValueError, RuntimeError, OSError) as error:
            self.status.setText(str(error)[:400])
        else:
            self.pending_upload = None
            self.status.setText('Browser action in progress…')
        self.refresh()

    def _navigate(self):
        self._start(self.browsers.navigate, self.url.text())

    def _share_agent(self, enabled):
        try:
            self.browsers.share_with_agent(self.account, enabled)
        except (ValueError, RuntimeError, OSError) as error:
            self.status.setText(str(error)[:400])
            with QSignalBlocker(self.agent_share):
                self.agent_share.setChecked(bool(self.browsers.agent_share_token(self.account)))

    def _sign_in(self):
        self._start(self.browsers.sign_in, self.url.text())

    def _read(self, operation):
        self._start(self.browsers.read, operation)

    def _download(self):
        account, observation = self.account, self.observation
        links = list(self.download_links)
        if not links or not account or not observation:
            return
        labels = [f"{index}. {link['label'][:45] or 'Link'} · {link['url'][:105]}"
                  for index, link in enumerate(links, 1)]
        choice, accepted = QInputDialog.getItem(
            self, 'Download account attachment', 'Choose one link to save in this account’s private downloads folder.',
            labels, editable=False)
        if accepted and self.account == account and self.observation == observation:
            self._start(self.browsers.download, observation, links[labels.index(choice)]['element'])

    def _open_link(self):
        account, observation = self.account, self.observation
        links = list(self.download_links)
        if not links or not account or not observation:
            return
        labels = [f"{index}. {link['label'][:45] or 'Link'} · {link['url'][:105]}"
                  for index, link in enumerate(links, 1)]
        choice, accepted = QInputDialog.getItem(
            self, 'Open page link', 'Choose a same-origin read link from the inspected page.', labels, editable=False)
        if accepted and self.account == account and self.observation == observation:
            self._start(self.browsers.follow_link, observation, links[labels.index(choice)]['element'])

    def _open_downloads(self):
        try:
            folder = self.browsers.download_folder(self.account)
        except (ValueError, OSError) as error:
            self.status.setText(str(error)[:400])
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self.status.setText('Could not open the account downloads folder.')

    def _review_form(self):
        account, observation = self.account, self.observation
        targets = list(self.submit_targets)
        if not account or not observation or not targets:
            return
        labels = [f"{index}. {item['label'][:60]} · {item['destination'][:100]}"
                  for index, item in enumerate(targets, 1)]
        choice, accepted = QInputDialog.getItem(self, 'Choose form', 'Choose a prepared form to review:', labels, 0, False)
        if accepted and self.account == account and self.observation == observation:
            self._start(self.browsers.stage_form, observation, targets[labels.index(choice)]['element'])

    def _confirm_form(self, review):
        account = self.account
        provider = self.delivery_context
        authorize = None
        if provider:
            from .delivery_context import verify_form_scope
            try:
                expected = deepcopy(provider())
                verify_form_scope(provider, account, expected, review)
            except (ValueError, OSError, RuntimeError) as error:
                self.status.setText(str(error)[:400])
                return
            authorize = lambda: verify_form_scope(provider, account, expected, review)
        dialog = QDialog(self)
        dialog.setWindowTitle('Review form submission')
        dialog.resize(620, 480)
        layout = QVBoxLayout(dialog)
        warning = QLabel('Review the destination and all values. Sending may communicate externally. '
                         'A successful HTTP response does not establish the business outcome.')
        warning.setWordWrap(True)
        layout.addWidget(warning)
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        preview.setAccessibleName('Exact prepared form for owner review')
        preview.setPlainText('POST ' + review['destination'] + '\nControl: ' + review['label'] + '\n\n' +
                             '\n\n'.join(field['name'] + ':\n' + field['value'] for field in review['fields']))
        layout.addWidget(preview, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Send once')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        dialog.deleteLater()
        if accepted and self.account == account and self.delivery_context is provider:
            if authorize:
                try:
                    authorize()
                except (ValueError, OSError, RuntimeError) as error:
                    self.status.setText(str(error)[:400])
                    return
                self._start(self.browsers.send_form, review['form_review'], authorize=authorize)
            else:
                self._start(self.browsers.send_form, review['form_review'])
        else:
            self.status.setText('Form submission cancelled.')

    def _form_history(self):
        try:
            items = self.browsers.form_history(self.account)
        except (ValueError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
            return
        dialog = QMessageBox(self)
        dialog.setWindowTitle('Form submission history')
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText('Recent form attempts. An acknowledgement does not prove the intended outcome.')
        labels = {'pending': 'pending or interrupted; outcome unknown', 'uncertain': 'outcome uncertain',
                  'acknowledged': 'HTTP acknowledgement'}
        dialog.setDetailedText('\n\n'.join(
            f"{item['timestamp']} UTC · {labels.get(item['status'], item['status'])} · HTTP {item['http_status'] or 'unknown'}\n"
            f"POST {item['endpoint']}\nAttempt fingerprint {item['sha256']}" for item in items) or 'No form attempts recorded.')
        dialog.exec()

    def _stage_upload(self):
        account, observation = self.account, self.observation
        provider = self.delivery_context
        targets = list(self.upload_targets)
        if provider:
            by_element = {target['element']: target for target in targets}
            by_element.update({target['element']: target for target in self.extended_upload_targets})
            targets = list(by_element.values())
        if not account or not observation or not targets:
            return
        scope = None
        if provider:
            from .delivery_verification import account_url
            try:
                scope = deepcopy(provider())
                if scope['account'] != account:
                    raise ValueError('The delivery belongs to another account.')
                valid = []
                for target in targets:
                    try:
                        account_url(target['destination'], scope['target'])
                    except ValueError:
                        continue
                    valid.append(target)
                targets = valid
                if not targets:
                    raise ValueError('Inspect an upload field on the approved delivery platform.')
            except (ValueError, OSError, RuntimeError) as error:
                self.status.setText(str(error))
                return
        target = targets[0]
        if len(targets) > 1:
            labels = [f"{index}. {item['label'][:45] or 'File'} · {item['destination'][:105]}"
                      for index, item in enumerate(targets, 1)]
            label, accepted = QInputDialog.getItem(
                self, 'Choose upload field', 'Choose the destination for this file.', labels, editable=False)
            if not accepted:
                return
            target = targets[labels.index(label)]
        chosen = None
        if scope:
            names = [item['name'] for item in scope['files']]
            if not names:
                self.status.setText('No independently verified uploadable files are available for this target.')
                return
            label, accepted = QInputDialog.getItem(self, 'Verified deliverables', 'Choose an independently verified file.', names, editable=False)
            if not accepted:
                return
            chosen = scope['files'][names.index(label)]
            path = chosen['path']
        else:
            path, _ = QFileDialog.getOpenFileName(self, 'Choose the file to review for upload')
        if path and account == self.account and observation == self.observation and provider is self.delivery_context:
            self.scoped_upload = (provider, account, chosen, scope) if chosen else None
            if target.get('scoped'):
                self._start(self.browsers.stage_upload, observation, target['element'], path, scoped=True)
            else:
                self._start(self.browsers.stage_upload, observation, target['element'], path)

    def _approve_upload(self):
        pending, account = self.pending_upload, self.account
        if not pending or not account:
            return
        scoped = self.scoped_upload
        authorize = None
        if self.delivery_context:
            from .delivery_context import verify_upload_scope
            try:
                if not scoped or scoped[0] is not self.delivery_context:
                    raise ValueError('Prepare the verified deliverable again.')
                verify_upload_scope(*scoped[:3], pending, expected=scoped[3])
            except (ValueError, OSError, RuntimeError) as error:
                self.pending_upload = self.scoped_upload = None
                self.status.setText(str(error))
                self.refresh()
                return
            # This callback runs on the browser worker, using immutable review
            # data and host records, never Qt widgets or a model grant.
            authorize = lambda: verify_upload_scope(*scoped[:3], pending, expected=scoped[3])
        if pending.get('scoped'):
            if not authorize:
                self.status.setText('Open an approved delivery before reviewing publication metadata.')
                return
            dialog = QDialog(self)
            dialog.setWindowTitle('Approve publication or upload')
            dialog.resize(620, 480)
            layout = QVBoxLayout(dialog)
            warning = QLabel('Review the exact destination, file, and all visible form values. This may publish or communicate externally. No automatic retry is allowed.')
            warning.setWordWrap(True)
            layout.addWidget(warning)
            detail = QPlainTextEdit()
            detail.setReadOnly(True)
            detail.setPlainText(f"POST {pending['destination']}\nControl: {pending['label']}\n"
                                f"File: {pending['file']} ({pending['bytes']:,} bytes)\n"
                                f"SHA-256: {pending['sha256']}\nFile field: {pending['field']}\n"
                                f"Verification fields: {pending['csrf']}\n\n" +
                                '\n\n'.join(field['name'] + ':\n' + field['value'] for field in pending['fields']))
            layout.addWidget(detail, 1)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Submit once')
            buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            dialog.deleteLater()
            if self.account == account and self.pending_upload is pending:
                self.pending_upload = None
                if accepted:
                    self._start(self.browsers.send_upload, pending['upload_review'], authorize=authorize)
                else:
                    self.status.setText('Publication cancelled.')
                    self.refresh()
            return
        dialog = QMessageBox(self)
        dialog.setWindowTitle('Approve account file upload')
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(f"Send {pending['file']} to this website?")
        dialog.setInformativeText(f"POST {pending['destination']}\nFile field  {pending['field']}\n"
                                  f"Bytes  {pending['bytes']:,}\nSHA-256  {pending['sha256']}\n"
                                  f"Page verification fields  {pending['csrf']}")
        dialog.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
        dialog.button(QMessageBox.StandardButton.Ok).setText('Upload once')
        dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
        accepted = dialog.exec() == QMessageBox.StandardButton.Ok
        if self.account == account and self.pending_upload is pending:
            self.pending_upload = None
            if accepted:
                if authorize:
                    self._start(self.browsers.send_upload, pending['upload_review'], authorize=authorize)
                else:
                    self._start(self.browsers.send_upload, pending['upload_review'])
            else:
                self.status.setText('Upload cancelled.')
                self.refresh()

    def _upload_history(self):
        try:
            items = self.browsers.upload_history(self.account)
        except (ValueError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
            return
        dialog = QMessageBox(self)
        dialog.setWindowTitle('Account upload history')
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText('Recent upload attempts' if items else 'This account has no upload attempts yet.')
        if items:
            labels = {'pending': 'Outcome needs review', 'uncertain': 'Outcome needs review',
                      'acknowledged': 'Site acknowledged'}
            details = []
            for item in items:
                status = labels[item['status']]
                if item['http_status'] is not None:
                    status += f" (HTTP {item['http_status']})"
                details.append(f"{item['timestamp']} UTC · {status}\n{item['filename']} · {item['size']:,} bytes\n"
                               f"POST {item['endpoint']} · {item['field']}\nSHA-256 {item['sha256']}")
            dialog.setDetailedText('\n\n'.join(details))
        dialog.exec()

    def _review_page(self):
        account, observation = self.account, self.observation
        page = self.page_text.toPlainText()
        if not account or not page.strip():
            return
        selection = self.page_text.textCursor().selectedText().replace('\u2029', '\n')
        excerpt = review_excerpt(self, selection or page, accessible_name='Approved browser excerpt')
        if excerpt and account == self.account and observation == self.observation:
            self.analyze_excerpt.emit(account, excerpt)

    def _stop(self):
        self.browsers.stop(self.account)
        self.future = None
        self._clear_page()
        self.status.setText('Closing the account browser…')
        self.refresh()

    def _prepare(self):
        field = self.fields.currentData()
        if not field:
            return
        account, observation = self.account, self.observation
        instructions = 'Set the selected field locally. Page traffic is paused during preparation.'
        if field['type'] in {'checkbox', 'radio'}:
            selection, accepted = QInputDialog.getItem(self, 'Prepare form field', instructions,
                                                       ['Checked', 'Unchecked'], editable=False)
            operation, value = 'check', selection == 'Checked'
        elif field['tag'] == 'SELECT':
            choices = field.get('options') or []
            if not choices:
                return
            labels = [f'{i + 1}. {item["label"]}' for i, item in enumerate(choices)]
            choice, accepted = QInputDialog.getItem(self, 'Prepare form field', instructions,
                                                    labels, editable=False)
            operation, value = 'select', choices[labels.index(choice)]['value'] if accepted else ''
        else:
            value, accepted = QInputDialog.getMultiLineText(self, 'Prepare form field', instructions, field['value'])
            operation = 'fill'
        if accepted and self.account == account and self.observation == observation:
            self._start(self.browsers.prepare, observation, field['element'], operation=operation, value=value)

    def _display(self, result):
        if isinstance(result, bytes):
            pixmap = QPixmap()
            if pixmap.loadFromData(result, 'PNG'):
                self.image.setPixmap(pixmap.scaled(min(520, max(1, self.content.width())), 220,
                                                   Qt.AspectRatioMode.KeepAspectRatio,
                                                   Qt.TransformationMode.SmoothTransformation))
                self.image.show()
            self.status.setText('Account browser screenshot')
            return
        if result.get('manual'):
            self._clear_page()
            self.status.setText('Finish in the separate account browser window, then close it.' if not
                                result.get('navigation_failed') else
                                'The sign-in page did not load. Enter its address in the separate account browser.')
            return
        if 'upload_review' in result:
            if self.delivery_context:
                from .delivery_context import verify_upload_scope
                if not self.scoped_upload or self.scoped_upload[0] is not self.delivery_context:
                    raise ValueError('Prepare a verified deliverable for this scope.')
                verify_upload_scope(*self.scoped_upload[:3], result, expected=self.scoped_upload[3])
            self.pending_upload = result
            self.status.setText(f"{result['file']} is ready. Open the menu and choose Review and upload…")
            return
        if 'form_review' in result:
            self._confirm_form(result)
            return
        self._clear_page()
        if 'download' in result:
            self.status.setText(f"Saved {result['download']} ({result['bytes']:,} bytes).")
            return
        if 'upload_acknowledged' in result:
            self.status.setText(f"The site acknowledged {result['upload_acknowledged']} (HTTP {result['http_status']}).")
            return
        if result.get('form_acknowledged'):
            self.status.setText(f"The site acknowledged the form (HTTP {result['http_status']}). Verify the outcome on the site.")
            return
        self.observation = result.get('observation')
        self.download_links = result.get('download_links') or []
        self.upload_targets = result.get('upload_targets') or []
        self.extended_upload_targets = result.get('scoped_upload_targets') or []
        self.submit_targets = result.get('submit_targets') or []
        self.page_text.setPlainText(result.get('text') or '')
        self.status.setText(f'{result.get("title") or "Page"} · {result.get("url") or ""}')
        for field in result.get('controls') or ():
            if field['disabled'] or field['private']:
                continue
            if field['editable'] or field['tag'] in {'SELECT', 'TEXTAREA'} or field['type'] in {
                    'text', 'email', 'number', 'search', 'tel', 'url', 'checkbox', 'radio'}:
                self.fields.addItem(field['label'][:80] or 'Form field', field)

    def refresh(self):
        if not self.account:
            return
        status = self.browsers.status(self.account)
        agent_prepared = status == 'open' and self.browsers.agent_has_prepared_form(self.account)
        if agent_prepared and not self._seen_agent_prepared:
            self.status.setText('A project worker prepared a form locally. Inspect it to review; page traffic is paused.')
        self._seen_agent_prepared = agent_prepared
        if status == 'closing' or (status == 'closed' and self.last_status not in {None, 'closed'}):
            self._clear_page()
            self.status.setText('Account browser closed.' if status == 'closed' else 'Closing the account browser…')
        if status == 'manual' and self.last_status != 'manual':
            self._clear_page()
            self.status.setText('Finish in the separate account browser window, then close it.')
        self.last_status = status
        if self.future is not None and self.future.done():
            future, self.future = self.future, None
            try:
                result = future.result()
                if status not in {'closed', 'closing'}:
                    self._display(result)
            except (ValueError, RuntimeError, OSError, CancelledError) as error:
                self._clear_page()
                self.status.setText(str(error)[:400] or 'Browser action stopped.')
        self.open_page.setEnabled(status in {'open', 'closed', 'idle'})
        self.agent_share.setEnabled(status == 'open')
        with QSignalBlocker(self.agent_share):
            self.agent_share.setChecked(bool(self.browsers.agent_share_token(self.account)))
        self.inspect.setEnabled(status == 'open')
        self.screenshot.setEnabled(status == 'open')
        for action in self.navigation_actions:
            action.setEnabled(status == 'open')
        self.manual_sign_in.setEnabled(status == 'closed')
        self.review_page.setEnabled(status == 'open' and self.page_text.document().characterCount() > 1)
        self.open_link.setEnabled(status == 'open' and bool(self.download_links))
        self.download_link.setEnabled(status == 'open' and bool(self.download_links))
        self.attach_file.setEnabled(status == 'open' and bool(self.upload_targets or
                                    (self.delivery_context and self.extended_upload_targets)))
        self.approve_upload.setEnabled(status == 'open' and self.pending_upload is not None)
        self.review_form.setEnabled(status == 'open' and bool(self.submit_targets))
        self.navigation.setEnabled(status in {'open', 'closed'})
        self.close_browser.setEnabled(status in {'busy', 'open', 'idle', 'manual'})
        self.prepare.setEnabled(status == 'open' and self.fields.count() > 0)
