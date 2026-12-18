"""Idle-only handoff to a fresh standalone process after a reviewed program change."""
import json
import os
from pathlib import Path
import subprocess
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit

from .attachment_composer import AttachmentComposer
from .conversations import GLOBAL

RESTORE = 'PORTFOLIO_REOPEN_WINDOWS'


def busy_reason(host, windows):
    if QApplication.activeModalWidget() or any(
            isinstance(widget, QDialog) and widget.isVisible() and
            all(widget is not w.portfolio_chat for w in windows)
            for widget in QApplication.topLevelWidgets()):
        return 'finish the open dialog'
    resources = host.resources.snapshot()
    if (resources['active_ai'] or resources['waiting_ai'] or host.conversations.active or host.research.active
            or host.task_runner.active or host.private_drafts.active or host.communications.active
            or host.schedules.sources.active or host.schedules.mail_runs
            or any(row['state'] == 'working' for row in host.supervisor.status().values())):
        return 'waiting for active work'
    with host.account_browsers._lock:
        host.account_browsers._collect_closed()
        browsers = bool(host.account_browsers._sessions)
    with host.graphical.lock:
        host.graphical._collect()
        graphical = bool(host.graphical.sessions)
    if browsers or graphical:
        return 'close active browser or graphical sessions'
    for window in windows:
        if window._project_creation or window._project_deletion:
            return 'waiting for a record update'
        for editor in window.findChildren(QPlainTextEdit):
            if editor.isVisible() and not editor.isReadOnly() and editor.document().isModified() and editor.toPlainText():
                return 'finish editing text'
        for editor in window.findChildren(AttachmentComposer):
            if editor.editor.toPlainText() or editor.entries():
                return 'send or clear pending drafts'
        for panel in (window.conversation_panel, window.creation_panel,
                      window.portfolio_chat.panel if window.portfolio_chat else None):
            if panel is None:
                continue
            current = panel.selection if panel is window.creation_panel else panel._draft_key
            if any(text or entries for key, (text, entries) in panel.drafts.items() if key != current):
                return 'send or clear saved drafts'
    return ''


class ProgramReload:
    def __init__(self, desktop):
        self.desktop = desktop
        self.restore = None
        self.timer = QTimer(desktop)
        self.timer.timeout.connect(self.try_reload)
        self.timer.setInterval(1500)
        desktop.host.reload_program = self.request
        desktop.host.program_updates = self
        self.requested = False
        self.setting = desktop.host.coordinator.db_path.parent / 'watch-local-source'
        self.watch = QTimer(desktop)
        self.watch.setInterval(2500)
        self.watch.timeout.connect(self.scan)
        self.loaded = {}
        self.changed = None
        if self.setting.is_file():
            self.watch.start()

    def request(self):
        self.requested = True
        self.timer.start()

    def watch_edits(self, enabled):
        if enabled:
            self.setting.touch()
            self.watch.start()
            self.scan()
        else:
            self.setting.unlink(missing_ok=True)
            self.watch.stop()
            self.loaded.clear()
            self.changed = None
            if not self.requested:
                self.timer.stop()

    def scan(self):
        # Watch only loaded Python modules belonging to this app, never project deliverables.
        root = self.desktop.host.repo
        for module in tuple(sys.modules.values()):
            name = getattr(module, '__file__', None)
            if not name or not isinstance(name, str) or not name.endswith('.py'):
                continue
            path = Path(name)
            if path in self.loaded or not path.is_relative_to(root):
                continue
            relative = path.relative_to(root).as_posix()
            if relative.startswith(('portfolio_manager/', 'business_portfolio/tools/',
                                    'apps/codex_desktop_assistant/', 'portfolio_autopilot/codex_relay/')):
                self.loaded[path] = self.signature(path)
        changes = {path: now for path, previous in self.loaded.items()
                   if (now := self.signature(path)) != previous}
        if not changes or changes != self.changed:
            self.changed = changes
            return
        try:
            for path in changes:
                compile(path.read_bytes(), str(path), 'exec', dont_inherit=True)
        except (ValueError, SyntaxError, OSError):
            return
        if not self.timer.isActive():
            self.timer.start()

    @staticmethod
    def signature(path):
        try:
            stat = path.stat()
            return stat.st_mtime_ns, stat.st_size
        except OSError:
            return None

    def try_reload(self):
        if not self.requested and self.watch.isActive():
            prior = self.changed
            self.scan()
            if not self.changed or self.changed != prior:
                self.timer.stop()
                return
        windows = list(self.desktop.windows.values())
        reason = busy_reason(self.desktop.host, windows)
        if reason:
            for window in windows:
                text = 'Update ready · ' + reason + '. Portfolio Manager will reopen automatically.'
                window.notice.setText(text)
                window.notice.show()
                if window.portfolio_chat:
                    window.portfolio_chat.panel.status.setText(text)
            return
        self.timer.stop()
        self.restore = []
        for window in windows:
            chat = window.portfolio_chat
            thread = ''
            if chat and chat.isVisible():
                thread = chat.panel.threads.currentData() if chat.panel.scope == GLOBAL else chat.prior
            self.restore.append([window.workspace_id, bytes(window.saveGeometry().toBase64()).decode(), thread])
        QApplication.quit()

    def reopen(self):
        state = os.environ.pop(RESTORE, '')
        if not state:
            return False
        from PySide6.QtCore import QByteArray
        for ident, geometry, thread in json.loads(state):
            workspace = self.desktop.host.workspaces.get(ident)
            self.desktop.show_workspace(workspace)
            window = self.desktop.windows[ident]
            window.restoreGeometry(QByteArray.fromBase64(geometry.encode()))
            if thread:
                window._open_portfolio_chat()
                window.portfolio_chat.panel._reload(thread)
        return bool(self.desktop.windows)

    def launch(self):
        if self.restore is not None:
            return subprocess.Popen([sys.executable, *sys.argv], env={**os.environ, RESTORE: json.dumps(self.restore)},
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
