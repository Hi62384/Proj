"""Local owner controls for a private account project."""
import difflib
import hashlib
import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from .private_projects import STATES
from .record_form import edit_record


class PrivateProjectPanel(QWidget):
    saved = Signal()

    def __init__(self, store, contracts, drafts=None):
        super().__init__()
        self.store = store
        self.contracts = contracts
        self.drafts = drafts
        self.ident = None
        self.record = None
        self.check_futures = {}
        layout = QVBoxLayout(self)
        self.source = QLabel()
        self.source.setTextFormat(Qt.TextFormat.PlainText)
        self.source.setWordWrap(True)
        layout.addWidget(self.source)
        self.delivery_info = QPlainTextEdit()
        self.delivery_info.setReadOnly(True)
        self.delivery_info.setAccessibleName('Agreed deliverable and customer acceptance')
        self.delivery_info.setMaximumHeight(125)
        self.delivery_info.hide()
        layout.addWidget(self.delivery_info)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.addLayout(form)
        self.title = QLineEdit()
        self.title.setMaxLength(180)
        form.addRow('Private project title', self.title)
        self.due = QLineEdit()
        self.due.setPlaceholderText('YYYY-MM-DD')
        form.addRow('Due date', self.due)
        self.deadline_origin = QLabel()
        self.deadline_origin.setWordWrap(True)
        form.addRow('', self.deadline_origin)
        self.state = QComboBox()
        for key, label in STATES.items():
            self.state.addItem(label, key)
        form.addRow('Status', self.state)
        self.progress = QSpinBox()
        self.progress.setRange(-1, 99)
        self.progress.setSpecialValueText('Unknown')
        self.progress.setSuffix('%')
        form.addRow('Progress estimate', self.progress)
        self.platforms = QLineEdit()
        self.platforms.setPlaceholderText('Platforms, comma-separated')
        form.addRow('Platform tags', self.platforms)
        self.continuing = QCheckBox('Continue after parent project completes')
        form.addRow(self.continuing)
        self.notes = QPlainTextEdit()
        self.notes.setAccessibleName('Private project notes and evidence')
        self.notes.setPlaceholderText('Tasks, progress, delivery evidence, and next step')
        layout.addWidget(self.notes, 1)
        actions = QGridLayout()
        layout.addLayout(actions)
        self.accept_source = QPushButton('Acknowledge assignment update')
        self.accept_source.clicked.connect(lambda: self._save(accept=True))
        actions.addWidget(self.accept_source, 0, 0)
        self.delivery_acceptance = QPushButton('Record customer acceptance…')
        self.delivery_acceptance.clicked.connect(self._record_delivery_acceptance)
        self.delivery_acceptance.hide()
        actions.addWidget(self.delivery_acceptance, 1, 0)
        self.save = QPushButton('Save private work')
        self.save.clicked.connect(self._save)
        actions.addWidget(self.save, 2, 0)
        reload = QPushButton('Reload saved project')
        reload.clicked.connect(self.reload)
        actions.addWidget(reload, 3, 0)
        self.files = QPushButton('Open private files')
        self.files.clicked.connect(self._open_files)
        layout.addWidget(self.files)
        draft_actions = QGridLayout()
        self.start_draft = QPushButton('Prepare draft with Codex…')
        self.start_draft.clicked.connect(self._start_draft)
        self.continue_draft = QPushButton('Draft from file…')
        self.continue_draft.clicked.connect(lambda: self._start_from_file())
        self.start_files = QPushButton('Prepare files with Codex…')
        self.start_files.clicked.connect(lambda: self._start_draft(mode='files'))
        self.start_files_from_file = QPushButton('Prepare files from file…')
        self.start_files_from_file.clicked.connect(lambda: self._start_from_file(mode='files'))
        self.replace_private_file = QPushButton('Update a private file with Codex…')
        self.replace_private_file.clicked.connect(self._replace_private_file)
        self.check_files = QPushButton('Run isolated draft tests')
        self.check_files.setToolTip('Runs the draft’s own tests in a networkless snapshot. These tests are not independent assurance.')
        self.check_files.clicked.connect(self._check_files)
        self.apply_files = QPushButton('Review and add draft files…')
        self.apply_files.clicked.connect(self._apply_files)
        self.restore_file = QPushButton('Restore previous file version…')
        self.restore_file.clicked.connect(self._restore_private_file)
        self.resume_draft = QPushButton('Resume draft')
        self.resume_draft.clicked.connect(self._resume_draft)
        self.stop_draft = QPushButton('Stop draft')
        self.stop_draft.clicked.connect(self._stop_draft)
        for index, button in enumerate((self.start_draft, self.continue_draft, self.resume_draft, self.stop_draft)):
            draft_actions.addWidget(button, index, 0)
        layout.addLayout(draft_actions)
        files_actions = QGridLayout()
        files_actions.addWidget(self.start_files, 0, 0)
        files_actions.addWidget(self.start_files_from_file, 1, 0)
        files_actions.addWidget(self.replace_private_file, 2, 0)
        layout.addLayout(files_actions)
        layout.addWidget(self.check_files)
        layout.addWidget(self.apply_files)
        layout.addWidget(self.restore_file)
        self.draft_status = QLabel()
        self.draft_status.setTextFormat(Qt.TextFormat.PlainText)
        self.draft_status.setWordWrap(True)
        layout.addWidget(self.draft_status)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

    def set_project(self, ident):
        if ident == self.ident:
            return
        self.ident = ident
        self.setVisible(ident is not None)
        if ident:
            self.reload()
        else:
            self.record = None
            self.title.clear()
            self.due.clear()
            self.deadline_origin.clear()
            self.notes.clear()
            self.source.clear()
            self.delivery_info.clear()
            self.status.clear()
            self.draft_status.clear()

    def reload(self):
        try:
            record = self.store.get(self.ident)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.record = None
            self.status.setText(str(error))
            self.save.setEnabled(False)
            self.files.setEnabled(False)
            self.accept_source.hide()
            self.delivery_info.hide()
            self.delivery_acceptance.hide()
            return
        self.record = record
        self.title.setText(record['title'])
        self.due.setText(record['due_date'] or '')
        source = {'planning': 'Planning deadline', 'assignment': 'Assignment deadline',
                  'owner': 'Owner-set deadline', 'recorded': 'Previously recorded deadline'}.get(
                      record.get('deadline_source'), 'Deadline')
        self.deadline_origin.setText(source + ' · ' + record.get('deadline_timezone', 'UTC'))
        self.state.setCurrentIndex(self.state.findData(record['state']))
        estimate = record['progress_percent']
        self.progress.setValue(-1 if estimate is None else estimate)
        self.platforms.setText(', '.join(record['platform_tags']))
        self.continuing.setVisible(bool(record['parent_id']))
        self.continuing.setChecked(bool(record['continues_after_parent']))
        self.notes.setPlainText(record['notes'])
        self._show_source()
        self.save.setEnabled(True)
        self.files.setEnabled(True)
        self.status.clear()
        self._refresh_draft()

    def refresh_source(self):
        if self.record is None:
            return
        self._refresh_draft()
        current = self.store.get(self.ident)
        if self.record['revision'] != current['revision']:
            self.status.setText('The saved project changed in another window. Reload before saving.')
        if current['latest_version'] != self.record['latest_version']:
            for key in ('latest_version', 'latest_title', 'latest_due'):
                self.record[key] = current[key]
            self._show_source()

    def _refresh_draft(self):
        if not self.drafts or not self.ident:
            for button in (self.start_draft, self.continue_draft, self.start_files, self.start_files_from_file,
                           self.replace_private_file, self.check_files, self.apply_files, self.restore_file,
                           self.resume_draft, self.stop_draft):
                button.hide()
            return
        row = self.drafts.latest(self.ident)
        state = row['status'] if row else ''
        live = state in {'queued', 'running'}
        future = self.check_futures.get(self.ident)
        if future and future.done():
            self.check_futures.pop(self.ident, None)
            try:
                future.result()
            except (OSError, ValueError, sqlite3.Error, RuntimeError) as error:
                self.status.setText(str(error)[:400])
            future = None
        checking = bool(future)
        handing_off = bool(row and row.get('auto_apply') == 1)
        can_start = not live and bool(self.record) and self.record['state'] != 'complete'
        self.start_draft.setVisible(can_start)
        self.continue_draft.setVisible(can_start)
        self.start_files.setVisible(can_start)
        self.start_files_from_file.setVisible(can_start)
        self.replace_private_file.setVisible(can_start)
        self.resume_draft.setVisible(can_start and state in {'failed', 'interrupted'})
        self.stop_draft.setVisible(live or checking or handing_off)
        self.check_files.setVisible(bool(row and row.get('mode') == 'files' and state == 'complete' and not live))
        self.check_files.setEnabled(not checking)
        self.apply_files.setVisible(bool(row and row.get('mode') == 'files' and state == 'complete' and can_start))
        self.apply_files.setEnabled(not checking and not handing_off)
        self.apply_files.setText('Review and apply file update…' if row and row.get('replace_path')
                                 else 'Review and add draft files…')
        self.restore_file.setVisible(bool(row and row.get('replace_path') and row.get('auto_apply') == 2
                                          and self.record and self.record['state'] != 'complete'))
        self.restore_file.setEnabled(not checking and not handing_off and not live)
        detail = (state.title() + ' · ' + row['detail']) if row else ''
        if checking:
            detail += '\nChecking an isolated snapshot…'
        elif handing_off:
            detail += '\nAutomatic file handoff is pending or running.'
        elif row:
            check = self.drafts.latest_check(self.ident)
            if check and check['job_id'] == row['id']:
                detail += '\n' + check['detail']
        self.draft_status.setText(detail)

    def _check_files(self):
        try:
            self.check_futures[self.ident] = self.drafts.check_files(self.ident)
        except (OSError, ValueError, sqlite3.Error, RuntimeError) as error:
            self.status.setText(str(error)[:400])
        self._refresh_draft()

    def _apply_files(self):
        ident = self.ident
        try:
            preview = self.drafts.preview_application(ident)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Review private project files')
        dialog.resize(700, 520)
        layout = QVBoxLayout(dialog)
        explanation = QLabel('Review the tested changes below. Only the explicitly selected file may be replaced, '
                             'and only when its original contents still match the reviewed snapshot. A private backup '
                             'is retained. Other different files are never overwritten. Draft-supplied tests are not independent assurance.')
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        contents = QPlainTextEdit()
        contents.setReadOnly(True)
        contents.setAccessibleName('Files to add or replace in the private project')
        sections = []
        for item in preview['files']:
            if item['replace']:
                diff = difflib.unified_diff(item['original_content'].splitlines(keepends=True),
                                            item['content'].splitlines(keepends=True),
                                            fromfile='original/' + item['path'], tofile='updated/' + item['path'])
                sections.append(f"--- REPLACE {item['path']} · original SHA-256 {item['original_sha256']} · "
                                f"new SHA-256 {item['sha256']} ---\n" + ''.join(diff))
            else:
                sections.append(f"--- ADD {item['path']} · SHA-256 {item['sha256']}" +
                                (' · already identical' if item['exists'] else '') + f" ---\n{item['content']}")
        contents.setPlainText('\n\n'.join(sections))
        layout.addWidget(contents, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Apply reviewed file changes')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        dialog.deleteLater()
        if not accepted or self.ident != ident:
            return
        try:
            result = self.drafts.apply_files(ident, job_id=preview['job_id'],
                                             snapshot_sha256=preview['snapshot_sha256'])
            self.status.setText(f"Applied {result['files']} project file changes. Replaced-file recovery copies are kept in private manager storage.")
            self._refresh_draft()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText('Some files may already be added. Review again to resume. ' + str(error)[:300])

    def _start_draft(self, context='', *, mode='text'):
        if not isinstance(context, str):
            context = ''
        ident = self.ident
        task, accepted = QInputDialog.getMultiLineText(self, 'Prepare a private project draft',
            'Describe the task and include only information you are authorized to send to hosted Codex. '
            'Only this task and any separately reviewed excerpt will be shared:')
        if accepted and self.ident == ident and ident:
            try:
                self.drafts.start(ident, task, context=context, mode=mode)
            except (OSError, ValueError, sqlite3.Error) as error:
                self.status.setText(str(error)[:400])
            self._refresh_draft()

    def _start_from_file(self, *, mode='text'):
        from .excerpt_dialog import review_excerpt
        ident = self.ident
        if not ident:
            return
        try:
            folder = self.store.work_folder(ident)
            path, _ = QFileDialog.getOpenFileName(self, 'Choose a private project text file', str(folder),
                                                  'Text files (*.md *.txt *.json *.csv *.py)')
            if not path or self.ident != ident:
                return
            text = self.drafts.project_text(ident, path)
            excerpt = review_excerpt(self, text, accessible_name='Reviewed private project excerpt')
            if excerpt and self.ident == ident:
                self._start_draft(excerpt, mode=mode)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])

    def _replace_private_file(self):
        from .coordinator import _safe_path
        from .excerpt_dialog import review_excerpt
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout
        ident = self.ident
        if not ident:
            return
        try:
            folder = self.store.work_folder(ident)
            path, _ = QFileDialog.getOpenFileName(self, 'Choose a private file to update', str(folder),
                                                  'Text files (*.md *.txt *.json *.csv *.py *.js *.mjs *.cjs *.html *.css *.toml *.yaml *.yml *.xml *.sql)')
            if not path or self.ident != ident:
                return
            safe = _safe_path(folder, Path(path).absolute())
            if not safe.is_file() or safe.stat().st_size > 9000:
                raise ValueError('Choose a complete text file no larger than 9,000 characters.')
            original = safe.read_bytes().decode('utf-8')
            digest = hashlib.sha256(original.encode('utf-8')).hexdigest()
            dialog = QDialog(self)
            dialog.setWindowTitle('Review complete file before sharing')
            dialog.resize(650, 480)
            layout = QVBoxLayout(dialog)
            note = QLabel('The complete selected file below will be sent to hosted Codex with your task. '
                          'Remove protected information by choosing another file. This action authorizes a tested '
                          'update to this file only; the manager keeps a private copy of its original contents.')
            note.setWordWrap(True)
            layout.addWidget(note)
            layout.addWidget(QLabel('Selected file: ' + safe.relative_to(folder).as_posix() + ' · SHA-256 ' + digest))
            view = QPlainTextEdit(original)
            view.setReadOnly(True)
            view.setAccessibleName('Complete private file reviewed for sharing')
            layout.addWidget(view, 1)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Share this complete file')
            buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            approved = dialog.exec() == QDialog.DialogCode.Accepted
            dialog.deleteLater()
            if not approved or self.ident != ident:
                return
            task, accepted = QInputDialog.getMultiLineText(self, 'Update a private project file',
                'Describe the changes needed. Only this task and the complete file shown above will be shared:')
            if accepted and self.ident == ident:
                self.drafts.start_replacement(ident, task, safe, expected_sha256=digest)
                self._refresh_draft()
        except (OSError, UnicodeError, ValueError, sqlite3.Error, RuntimeError) as error:
            self.status.setText(str(error)[:400])

    def _restore_private_file(self):
        from PySide6.QtWidgets import QMessageBox
        row = self.drafts.latest(self.ident) if self.ident else None
        if not row:
            return
        answer = QMessageBox.question(self, 'Restore previous private file',
            'Restore the saved original version of ' + row['replace_path'] + '? This is allowed only if the current file still exactly matches Codex’s saved replacement.')
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = self.drafts.restore_replacement(self.ident, row['id'])
            self.status.setText('Restored ' + result['path'] + ' from its private recovery copy.')
            self._refresh_draft()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])

    def _resume_draft(self):
        try:
            self.drafts.resume(self.ident)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
        self._refresh_draft()

    def _stop_draft(self):
        self.drafts.stop(self.ident)
        self._refresh_draft()

    def _show_source(self):
        record = self.record
        delivery = record.get('delivery')
        self.delivery_info.setVisible(bool(delivery))
        self.delivery_acceptance.setVisible(bool(delivery))
        self.delivery_acceptance.setEnabled(record['state'] != 'complete')
        if delivery:
            self.accept_source.hide()
            self.source.setText('Delivery project linked to an accepted agreement.')
            parts = [delivery['scope']]
            if delivery['acceptance']:
                parts.extend(('', 'Accepted · ' + delivery['accepted_at'], delivery['acceptance']))
            if delivery['feedback']:
                parts.extend(('', 'Customer feedback', delivery['feedback']))
            self.delivery_info.setPlainText('\n'.join(parts))
            return
        if record.get('source_version') == 'owner-created':
            self.accept_source.hide()
            self.source.setText('Owner-created private project. Stored in the private controller database.')
            return
        changed = record['source_version'] != record['latest_version']
        self.source.setText(f"Updated assignment: {record['latest_title']}\n"
                            f"Source due date: {record['latest_due'] or 'None'}" if changed
                            else 'Linked to a reviewed mailbox assignment. Stored in the private controller database.')
        self.accept_source.setVisible(changed)

    def _save(self, checked=False, *, accept=False):
        record = self.record
        if record is None:
            return
        try:
            result = self.store.save(self.ident, revision=record['revision'], title=self.title.text(),
                            due=self.due.text().strip(), state=self.state.currentData(),
                            notes=self.notes.toPlainText(),
                            progress=self.progress.value(),
                            platforms=[tag.strip() for tag in self.platforms.text().split(',') if tag.strip()],
                            continues_after_parent=self.continuing.isChecked(),
                            accept_assignment=record['latest_version'] if accept else None)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error))
        else:
            self.reload()
            self.status.setText('Private project saved; moving its files is pending. Reopen the files to retry.'
                                if result.get('files_pending') else 'Private project saved.')
            self.saved.emit()

    def _record_delivery_acceptance(self):
        record, ident = self.record, self.ident
        if not record or not record.get('delivery'):
            return
        delivery = record['delivery']
        fields = [('Observed acceptance evidence', delivery['acceptance'], True),
                  ('Customer feedback', delivery['feedback'], True)]

        def save(values, _):
            if self.ident != ident:
                raise ValueError('Reopen the intended delivery project before recording acceptance.')
            self.contracts.record_acceptance(ident, revision=record['revision'],
                                             evidence=values[0], feedback=values[1])

        saved, _ = edit_record(self, 'Record customer acceptance', fields, save)
        if saved and self.ident == ident:
            self.record = self.store.get(ident)
            self._show_source()
            self.status.setText('Customer acceptance saved.')

    def _open_files(self):
        try:
            folder = self.store.work_folder(self.ident)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error))
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self.status.setText('The private workspace folder could not be opened.')
