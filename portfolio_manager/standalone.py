"""Portfolio Manager desktop host with portfolio-only, local Windows IPC."""
import json
from multiprocessing import AuthenticationError
import os
import re
import secrets
from threading import BoundedSemaphore, Event, Lock, Thread
from time import monotonic
from uuid import uuid4

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QMenu, QStyle, QSystemTrayIcon

from apps.codex_desktop_assistant.assistant.chrome_bridge import MultiplexPipeListener, private_json
from portfolio_autopilot.codex_relay.diagnostics import sanitize
from .integration import ManagerHost, OPERATIONS
from .approval_popup import ApprovalPopup
from .workspace_window import WorkspaceWindow


class PortfolioEndpoint:
    """Keep existing Portfolio Manager chat clients working without computer controls."""

    def __init__(self, manager, directory, show):
        self.manager = manager
        self.show = show
        self.clients = {}
        self.lock = Lock()
        self.closed = Event()
        self.slots = BoundedSemaphore(16)
        self.registration = directory / 'computer-bridge.json'
        key = secrets.token_bytes(32)
        address = r'\\.\pipe\codex-computer-' + uuid4().hex
        self.listener = MultiplexPipeListener(address, key)
        try:
            private_json(self.registration, {'version': 1, 'address': address, 'key': key.hex(), 'pid': os.getpid()})
        except Exception:
            self.listener.close()
            raise
        Thread(target=self._serve, daemon=True, name='portfolio-ipc').start()

    def _serve(self):
        while not self.closed.is_set():
            try:
                connection = self.listener.accept()
            except (OSError, EOFError, AuthenticationError):
                self.closed.wait(.1)
                continue
            if not self.slots.acquire(blocking=False):
                connection.close()
                continue
            Thread(target=self._handle, args=(connection,), daemon=True).start()

    def _handle(self, connection):
        try:
            with connection:
                if not connection.poll(5) or self.closed.is_set():
                    return
                try:
                    row = json.loads(connection.recv_bytes(150000))
                    if (not isinstance(row, dict) or set(row) != {'client', 'operation', 'arguments', 'request'}
                            or not isinstance(row['request'], str) or not re.fullmatch('[a-f0-9]{32}', row['request'])):
                        raise ValueError('Invalid local controller request.')
                    result = self.call(row['client'], row['operation'], row['arguments'])
                    response = {'ok': True, 'result': result}
                    payload = json.dumps(response, ensure_ascii=False, allow_nan=False).encode()
                except Exception as error:
                    payload = json.dumps({'ok': False, 'error': sanitize(error)[:600]}).encode()
                connection.send_bytes(payload)
        except (OSError, EOFError):
            pass
        finally:
            self.slots.release()

    def call(self, client, operation, arguments):
        if (not isinstance(client, str) or not re.fullmatch('[a-f0-9]{32}', client)
                or not isinstance(operation, str) or not isinstance(arguments, dict)):
            raise ValueError('Invalid local controller request.')
        host = self.manager
        if operation == 'bridge_stop':
            host.emergency_stop()
            return {'stopped': True, 'emergency': True}
        with self.lock:
            now = monotonic()
            self.clients = {ident: at for ident, at in self.clients.items() if now - at < 45}
            if operation == 'bridge_mcp_connected':
                if client not in self.clients and len(self.clients) >= 64:
                    raise ValueError('Too many connected Codex chats.')
                self.clients[client] = now
                return {'mcp_initialized': True}
            if operation == 'bridge_mcp_heartbeat':
                if client in self.clients:
                    self.clients[client] = now
                return {'connected': client in self.clients}
            if operation == 'bridge_detach':
                self.clients.pop(client, None)
                return {'disconnected': True}
            if operation in {'bridge_health', 'bridge_status', 'bridge_get_active_work', 'bridge_start_services'}:
                return {'pid': os.getpid(), 'portfolio_manager': True, 'standalone': True,
                        'computer_access': False, **host.control()}
            if operation == 'bridge_get_pending_requests':
                return {'requests': []}
            if operation == 'bridge_cancel_call':
                return {'cancelled': False}
            if operation == 'bridge_open_portfolio':
                self._show(host.workspace('0' * 32, {}))
                return {'requested': True}
            if operation == 'bridge_bind_codex_session':
                workspace = host.workspaces.reserve_codex_session(arguments.get('session_id'))
                if arguments.get('show') is True:
                    self._show(workspace)
                return {'reconnect_key': workspace['reconnect_key']}
            if operation in {'portfolio_open', 'portfolio_select', 'portfolio_context',
                             'portfolio_start_selected', 'portfolio_stop_selected'}:
                selection = (arguments if operation in {'portfolio_open', 'portfolio_select'}
                             else {key: arguments[key] for key in ('reconnect_key',) if key in arguments})
                workspace = host.workspace(client, selection, active_clients=tuple(self.clients))
                if operation == 'portfolio_open':
                    self._show(workspace)
                if operation == 'portfolio_start_selected':
                    return {**workspace, 'worker': host.start_workspace_worker(workspace['id'])}
                if operation == 'portfolio_stop_selected':
                    return {**workspace, **host.stop_workspace_worker(workspace['id'])}
                if operation == 'portfolio_context':
                    return {**workspace, **host.control(), **host.context_info(workspace)}
                return {**workspace, **host.control()}
        if operation in OPERATIONS:
            return host.call(operation, arguments)
        raise ValueError('Computer Access requires the optional Computer Bridge controller.')

    def _show(self, workspace):
        self.show({key: value for key, value in workspace.items() if key != 'reconnect_key'})

    def close(self):
        self.closed.set()
        self.listener.close()
        try:
            self.registration.unlink(missing_ok=True)
        except OSError:
            pass


class PortfolioDesktop(QObject):
    show_requested = Signal(object)
    schedule_ready = Signal()

    def __init__(self, app, repo, directory, *, background):
        super().__init__()
        self.windows = {}
        self.host = ManagerHost(repo, directory)
        self.show_requested.connect(self.show_workspace)
        try:
            self.endpoint = PortfolioEndpoint(self.host, directory, self.show_requested.emit)
        except Exception:
            self.host.close()
            raise
        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(app.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon), self)
            self.tray.setToolTip('Portfolio Manager')
            self.tray_menu = QMenu()
            self.tray_menu.addAction('Open Portfolio Manager', self.open_root)
            self.tray_menu.addAction('Emergency Stop', self.host.emergency_stop)
            self.tray_menu.addAction('Quit Portfolio Manager', app.quit)
            self.tray.setContextMenu(self.tray_menu)
            self.tray.activated.connect(self._tray_activate)
            self.tray.show()
        app.setQuitOnLastWindowClosed(self.tray is None and not background)
        app.aboutToQuit.connect(self.close)
        self.schedule_ready.connect(self.show_schedule_notice)
        self.approvals = ApprovalPopup(self, self.host.coordinator)
        self.host.schedules.start(self.schedule_ready.emit)
        self.host.restore()
        from .program_reload import ProgramReload
        self.program_reload = ProgramReload(self)
        if not self.program_reload.reopen() and not background:
            self.open_root()

    def _tray_activate(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.open_root()

    def open_root(self):
        workspace = self.host.workspace('0' * 32, {})
        self.show_workspace({key: value for key, value in workspace.items() if key != 'reconnect_key'})

    def show_schedule_notice(self):
        message = 'Open Notifications in the Portfolio Manager menu to review recent events.'
        if self.tray is not None:
            self.tray.showMessage('Portfolio Manager scheduled work', message)
        for window in self.windows.values():
            window.notice.setText(message)
            window.notice.show()

    def show_workspace(self, workspace):
        ident = workspace['id']
        window = self.windows.get(ident)
        if window is None:
            window = WorkspaceWindow(
                self.host, workspace, on_emergency=self.host.emergency_stop,
                on_stop_all=None, on_access=None, on_close=self.windows.pop,
                on_resume=lambda: self.host.coordinator.resume(clear_emergency=True))
            self.windows[ident] = window
        else:
            window.apply_workspace(workspace)
        window.reveal_selected_project()
        if window.isMinimized():
            window.showNormal()
        else:
            window.show()
        window.raise_()
        window.activateWindow()

    def close(self):
        self.approvals.close()
        self.endpoint.close()
        self.host.close()
        if self.tray is not None:
            self.tray.hide()
