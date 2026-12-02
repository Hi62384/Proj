"""Private account profiles with a separate headless browser and thread per active account."""
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
import re
import sqlite3
from threading import RLock

from apps.codex_desktop_assistant.assistant.browser import Browser
from apps.codex_desktop_assistant.assistant.permissions import Denied, Permissions, origin
from apps.codex_desktop_assistant.assistant.web_policy import safe_text

from .coordinator import _safe_path


class ReadOnlyNetworkBrowser(Browser):
    """Allow local form preparation while withholding network writes and files."""

    preparing = False

    def route(self, route):
        if self.preparing or route.request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            route.abort('blockedbyclient')
            return
        super().route(route)

    def websocket(self, ws, page):
        ws.close(code=1008, reason='Background account preview')


@dataclass
class AccountBrowserSession:
    permissions: Permissions
    browser: Browser
    executor: ThreadPoolExecutor
    action: Future | None = None
    closing: Future | None = None
    lease: sqlite3.Connection | None = None


class AccountBrowsers:
    def __init__(self, accounts, *, maximum=2):
        self.accounts = accounts
        self.coordinator = accounts.coordinator
        self.maximum = maximum
        self._lock = RLock()
        self._sessions = {}
        self._closed = False

    def _collect_closed(self):
        for key, session in list(self._sessions.items()):
            if session.closing is not None and session.closing.done():
                del self._sessions[key]

    def _new_session(self, account):
        root = self.coordinator.db_path.parent
        if root.is_relative_to(self.coordinator.repo):
            raise ValueError('Account browser profiles require a private state folder outside the checkout.')
        directory = root / 'account-browsers' / account
        for folder in (directory.parent, directory):
            folder.mkdir(exist_ok=True)
            _safe_path(root, folder)
        profile = directory / 'browser-profile'
        profile.mkdir(exist_ok=True)
        _safe_path(root, profile)
        permissions = Permissions()
        permissions.resume(account)
        permissions.browser = permissions.observe = True
        browser = ReadOnlyNetworkBrowser(directory, permissions, headless=True,
                                         downloads=False, chromium_sandbox=True)
        browser.access.ask = None
        return AccountBrowserSession(
            permissions, browser, ThreadPoolExecutor(max_workers=1, thread_name_prefix='account-browser'))

    @staticmethod
    def _run(session, command, *, url=None):
        permissions, browser = session.permissions, session.browser
        if permissions.halted.is_set():
            raise Denied('The account browser was stopped.')
        action = command['operation']
        if browser.preparing and action in {'navigate', 'reload', 'back', 'forward'}:
            raise ValueError('Close the account browser to discard the prepared form before continuing navigation.')
        if url is not None:
            # The URL came from a separate owner action. Retrieved page
            # content cannot expand this profile's destination set.
            permissions.origins = {origin(url)}
        try:
            if session.lease is None:
                lease_path = browser.directory / 'profile-lock.sqlite3'
                try:
                    _safe_path(browser.directory, lease_path)
                except FileNotFoundError:
                    pass
                lease = sqlite3.connect(lease_path, timeout=0)
                try:
                    lease.execute('BEGIN EXCLUSIVE')
                except sqlite3.OperationalError:
                    lease.close()
                    raise ValueError('This account profile is already in use or its private storage is unavailable.') from None
                session.lease = lease
            if action in {'fill', 'check', 'select'}:
                # Keep routing disabled even for GET while the page holds
                # prepared values. Inspect and screenshot still work locally.
                browser.preparing = True
            result = browser.call(command)
            if permissions.halted.is_set():
                raise Denied('The account browser was stopped.')
        except (ValueError, Denied) as error:
            raise ValueError(safe_text(error)[:400]) from None
        except Exception as error:
            detail = str(error).lower()
            if 'executable doesn\'t exist' in detail or 'playwright install' in detail:
                raise RuntimeError('Install the Playwright Chromium runtime to open an account browser.') from None
            if isinstance(error, ModuleNotFoundError) and error.name == 'playwright':
                raise RuntimeError('Install Playwright to open an account browser.') from None
            raise RuntimeError('The account browser could not complete the action (' +
                               type(error).__name__ + ').') from None
        finally:
            if browser.context is None and session.lease is not None:
                session.lease.close()
                session.lease = None
        if isinstance(result, bytes):
            return result
        return {key: result.get(key) for key in ('url', 'title', 'text', 'controls', 'observation', 'diagnostics')}

    def navigate(self, account, url):
        url = url.strip()
        if len(url) > 2000 or '\\' in url or any(ord(char) < 32 for char in url):
            raise ValueError('Enter an HTTP or HTTPS page address.')
        origin(url)
        return self._submit(account, {'operation': 'navigate', 'url': url}, url=url)

    def read(self, account, operation):
        if operation not in {'inspect', 'screenshot', 'reload', 'back', 'forward'}:
            raise ValueError('Choose a supported account browser command.')
        return self._submit(account, {'operation': operation})

    def prepare(self, account, observation, element, *, operation, value):
        if operation not in {'fill', 'check', 'select'} or type(element) is not int:
            raise ValueError('Choose a form control from the current page.')
        if operation == 'check':
            if type(value) is not bool:
                raise ValueError('Choose whether to check the form control.')
            field = {'checked': value}
        else:
            if not isinstance(value, str) or len(value) > 20000:
                raise ValueError('Enter a form value of up to 20,000 characters.')
            field = {'text': value}
        return self._submit(account, {'operation': operation, 'element': element, 'observation': observation, **field})

    def _submit(self, account, command, *, url=None):
        with self._lock:
            control = self.coordinator.control()
            if self._closed or control['stopped'] or control['emergency']:
                raise ValueError('Resume Portfolio Manager before opening account browser work.')
            self._collect_closed()
            session = self._sessions.get(account)
            if session is None:
                if url is None:
                    raise ValueError('Open a page in this account browser first.')
                if (not isinstance(account, str) or not re.fullmatch(r'account-[a-f0-9]{32}', account)
                        or self.accounts.get(account) is None):
                    raise ValueError('Select an ongoing account to open its browser.')
                if len(self._sessions) >= self.maximum:
                    raise ValueError('Close another account browser before opening this one.')
                session = self._sessions[account] = self._new_session(account)
            if session.closing is not None:
                raise ValueError('This account browser is still closing.')
            if session.action is not None and not session.action.done():
                raise ValueError('This account browser is busy.')
            session.action = session.executor.submit(self._run, session, command, url=url)
            return session.action

    def status(self, account):
        with self._lock:
            self._collect_closed()
            session = self._sessions.get(account)
            if session is None:
                return 'closed'
            if session.closing is not None:
                return 'closing'
            if session.action is not None and not session.action.done():
                return 'busy'
            return 'open' if session.browser.context is not None else 'idle'

    @staticmethod
    def _close_session(session):
        try:
            session.browser.close()
        finally:
            if session.lease is not None:
                session.lease.close()
                session.lease = None

    def stop(self, account):
        with self._lock:
            session = self._sessions.get(account)
            if session and session.closing is None:
                session.permissions.halt()
                if session.action is not None:
                    session.action.cancel()
                session.closing = session.executor.submit(self._close_session, session)
                session.executor.shutdown(wait=False)

    def stop_all(self):
        with self._lock:
            for account in self._sessions:
                self.stop(account)

    def close(self):
        with self._lock:
            self._closed = True
            self.stop_all()
