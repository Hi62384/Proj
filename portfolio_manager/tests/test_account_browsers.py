"""Verifies background browser isolation using an owner-controlled fixture only."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from portfolio_manager.account_browsers import AccountBrowsers, ManualAccountBrowser
from portfolio_manager.accounts import Accounts
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.tests.test_runner import _record


class BrowserSite(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.requests.append((self.path, self.headers.get('Cookie', '')))
        if self.path == '/redirect-out':
            self.send_response(302)
            self.send_header('Location', f'http://localhost:{self.server.server_port}/unexpected')
            self.end_headers()
            return
        body = b'''<!doctype html><title>Account fixture</title>
            <p>Session: <span id="account"></span></p>
            <label>Draft <input name="draft"></label>
            <script>
              document.querySelector('#account').textContent =
                document.cookie.includes('fixture=first') ? 'first' : 'empty';
              document.querySelector('input').addEventListener('input', () => {
                fetch('/draft-write', {method:'POST', body:'draft'});
                fetch('/draft-read');
              });
            </script>'''
        self.send_response(200)
        if self.path == '/save-session':
            self.send_header('Set-Cookie', 'fixture=first; Path=/; Max-Age=3600')
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.server.requests.append((self.path, 'POST'))
        self.send_error(405)


@unittest.skipUnless(find_spec('playwright') and os.environ.get('PM_TEST_CHROMIUM') == '1',
                     'Explicit local Playwright fixture opt-in is required')
class RealAccountBrowserTests(unittest.TestCase):
    def test_parallel_profiles_retain_separate_sessions_and_hold_form_traffic(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            accounts = Accounts(Coordinator(repo, root / 'state' / 'coordinator.sqlite3'))
            first = accounts.create('N-demo', 'First account')
            second = accounts.create('N-demo', 'Second account')
            browsers = AccountBrowsers(accounts)
            competing_controller = AccountBrowsers(accounts)
            with ThreadingHTTPServer(('127.0.0.1', 0), BrowserSite) as site:
                site.requests = []
                server = Thread(target=site.serve_forever, daemon=True)
                server.start()
                address = f'http://127.0.0.1:{site.server_port}'
                try:
                    first_page = browsers.navigate(first, address + '/save-session')
                    second_page = browsers.navigate(second, address + '/')
                    self.assertIn('Session: first', first_page.result(timeout=60)['text'])
                    self.assertIn('Session: empty', second_page.result(timeout=60)['text'])
                    with self.assertRaisesRegex(ValueError, 'origin has not been approved'):
                        browsers.navigate(second, address + '/redirect-out').result(timeout=20)
                    self.assertFalse(any(path == '/unexpected' for path, _ in site.requests))
                    with self.assertRaisesRegex(ValueError, 'profile is already in use'):
                        competing_controller.navigate(first, address).result(timeout=20)
                    self.assertTrue(browsers.read(first, 'screenshot').result(timeout=20).startswith(b'\x89PNG'))
                    browsers.stop(first)
                    self._await_closed(browsers, first)
                    restarted = browsers.navigate(first, address + '/').result(timeout=60)
                    self.assertIn('Session: first', restarted['text'])
                    field = next(row for row in restarted['controls'] if row['type'] == 'text')
                    prepared = browsers.prepare(first, restarted['observation'], field['element'],
                                                operation='fill', value='private local fixture')
                    self.assertEqual(next(row['value'] for row in prepared.result(timeout=20)['controls']
                                          if row['type'] == 'text'), 'private local fixture')
                    self.assertIn('Session: first', browsers.read(first, 'inspect').result(timeout=20)['text'])
                    self.assertFalse(any(path.startswith('/draft-') for path, _ in site.requests))
                    with self.assertRaisesRegex(ValueError, 'discard the prepared form'):
                        browsers.navigate(first, address + '/').result(timeout=20)
                    with self.assertRaisesRegex(ValueError, 'Close the background browser'):
                        browsers.sign_in(second, address + '/save-session')
                    browsers.stop(second)
                    self._await_closed(browsers, second)
                    # Exercise the real profile and owner-session lifecycle without
                    # opening a native window on the owner's physical desktop.
                    with patch.object(ManualAccountBrowser, 'headless', True):
                        ready = browsers.sign_in(second, address + '/save-session')
                        self.assertEqual(ready.result(timeout=45), {'manual': True})
                        self.assertEqual(browsers.status(second), 'manual')
                        with self.assertRaisesRegex(ValueError, 'Close the manual sign-in'):
                            browsers.read(second, 'inspect')
                        with self.assertRaisesRegex(ValueError, 'profile is already in use'):
                            competing_controller.navigate(second, address).result(timeout=20)
                        browsers.stop(second)
                        self._await_closed(browsers, second)
                    self.assertIn('Session: first', browsers.navigate(second, address).result(timeout=45)['text'])
                    browsers.coordinator.stop_all(emergency=True)
                    browsers.stop_all()
                    with self.assertRaisesRegex(ValueError, 'Resume Portfolio Manager'):
                        browsers.navigate(first, address)
                finally:
                    competing_controller.close()
                    browsers.close()
                    self._await_closed(competing_controller, first)
                    self._await_closed(competing_controller, second)
                    self._await_closed(browsers, first)
                    self._await_closed(browsers, second)
                    site.shutdown()
                    server.join(timeout=3)

    def _await_closed(self, browsers, account):
        deadline = monotonic() + 30
        while browsers.status(account) != 'closed' and monotonic() < deadline:
            sleep(.02)
        self.assertEqual(browsers.status(account), 'closed')
