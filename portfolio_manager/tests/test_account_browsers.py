"""Verifies background browser isolation using an owner-controlled fixture only."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from portfolio_manager.account_browsers import AccountBrowsers, ManualAccountBrowser
from portfolio_manager.accounts import Accounts
from portfolio_manager.browser_downloads import MAX_BYTES
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.runner import Supervisor
from portfolio_manager.tests.test_runner import _call, _record
from portfolio_manager.worker_uploads import ACTION, TOOL_NAME


class BrowserSite(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.requests.append((self.path, self.headers.get('Cookie', '')))
        if self.path in {'/redirect-out', '/attachment-redirect'}:
            self.send_response(302)
            self.send_header('Location', f'http://localhost:{self.server.server_port}/unexpected')
            self.end_headers()
            return
        if self.path.startswith('/attachment'):
            if self.path == '/attachment-stalled':
                self.server.stalled.set()
                self.server.release.wait(10)
                return
            if self.path == '/attachment-unbounded':
                self.send_response(200)
                self.send_header('Content-Disposition', 'attachment; filename="stream.txt"')
                self.end_headers()
                self.wfile.write(b'file contents exceed a small limit')
                return
            if self.path == '/attachment-truncated':
                self.send_response(200)
                self.send_header('Content-Disposition', 'attachment; filename="partial.txt"')
                self.send_header('Content-Length', '50')
                self.end_headers()
                self.wfile.write(b'partial')
                return
            if self.path == '/attachment-oversized':
                self.send_response(200)
                self.send_header('Content-Disposition', 'attachment; filename="large.txt"')
                self.send_header('Content-Length', str(MAX_BYTES + 1))
                self.end_headers()
                return
            if 'fixture=first' not in self.headers.get('Cookie', ''):
                self.send_error(403)
                return
            body = b'fixture attachment'
            self.send_response(200)
            self.send_header('Content-Disposition', 'attachment; filename="../../receipt.txt"')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        body = b'''<!doctype html><title>Account fixture</title>
            <p>Session: <span id="account"></span></p>
            <label>Draft <input name="draft"></label>
            <label>Password <input type="password" name="password"></label>
            <a href="/view">View page</a>
            <a href="/attachment?signature=fixture-private">Receipt</a>
            <a href="/attachment-redirect">Redirected file</a>
            <a href="/attachment-truncated">Partial file</a>
            <a href="/attachment-oversized">Oversized file</a>
            <a href="/attachment-unbounded">Unbounded file</a>
            <a href="/attachment-stalled">Stalled file</a>
            <a href="/?action=delete">Unsafe link</a>
            <a href="https://example.invalid/attachment">Other origin</a>
            <form action="/receive-file" method="post" enctype="multipart/form-data">
              <label>Upload fixture <input type="file" name="document"></label>
              <input type="hidden" name="csrf_token" value="fixture-csrf">
              <button type="submit">Upload file</button>
            </form>
            <form action="/receive-uncertain" method="post" enctype="multipart/form-data">
              <label>Uncertain fixture <input type="file" name="document"></label>
              <button type="submit">Upload file</button>
            </form>
            <form action="/publish" method="post" enctype="multipart/form-data">
              <label>Publish fixture <input type="file" name="document"></label>
              <button type="submit">Publish</button>
            </form>
            <form action="/publish" method="post" enctype="multipart/form-data">
              <label>Release package <input type="file" name="package" aria-label="Release package" required></label>
              <label>Release title <input name="title" aria-label="Release title" required></label>
              <label>Description <textarea name="description">Initial description</textarea></label>
              <input type="hidden" name="csrf_token" value="fixture-private-csrf">
              <button type="submit" name="action" value="publish">Publish</button>
            </form>
            <form action="/submit-fixture" method="post">
              <label>Subject <input name="subject"></label>
              <input type="hidden" name="csrf_token" value="fixture-csrf">
              <button type="submit" name="action" value="send">Send fixture</button>
            </form>
            <form action="/submit-fixture" method="post">
              <label>Secret password <input type="password" name="secret"></label>
              <button type="submit">Sensitive fixture</button>
            </form>
            <form action="/submit-uncertain" method="post">
              <label>Message <input name="message"></label>
              <input type="hidden" name="csrf_token" value="first-token">
              <button type="submit">Uncertain submission</button>
            </form>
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
        if self.path in {'/receive-file', '/receive-uncertain', '/submit-fixture', '/submit-uncertain', '/publish'}:
            self.server.uploads.append((self.path, self.headers.get('Cookie', ''),
                                        self.rfile.read(int(self.headers['Content-Length']))))
            if self.path == '/submit-uncertain' or (self.path == '/receive-uncertain' and not getattr(self.server, 'acknowledge_retry', False)):
                self.send_error(503)
                return
            self.send_response(201)
            self.end_headers()
            return
        self.send_error(405)


@unittest.skipUnless(find_spec('playwright') and os.environ.get('PM_TEST_CHROMIUM') == '1',
                     'Explicit local Playwright fixture opt-in is required')
class RealAccountBrowserTests(unittest.TestCase):
    def test_agent_sharing_is_scoped_revocable_and_ends_on_form_preparation(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            record = _record(repo, 'FAKE-001')
            coordinator = Coordinator(repo, root / 'state' / 'coordinator.sqlite3')
            accounts = Accounts(coordinator)
            first = accounts.create('N-demo', 'First account')
            second = accounts.create('N-demo', 'Second account')
            record.write_text(record.read_text(encoding='utf-8').replace(
                '"parent_project": null', f'"parent_project": null,\n  "account_id": "{first}"'), encoding='utf-8')
            browsers = AccountBrowsers(accounts)
            with ThreadingHTTPServer(('127.0.0.1', 0), BrowserSite) as site:
                site.requests = []
                server = Thread(target=site.serve_forever, daemon=True); server.start()
                address = f'http://127.0.0.1:{site.server_port}'
                try:
                    browsers.navigate(first, address + '/save-session').result(timeout=45)
                    browsers.navigate(second, address + '/').result(timeout=45)
                    browsers.share_with_agent(first, True)
                    token = browsers.agent_share_token(first)
                    self.assertTrue(token)
                    self.assertIsNone(browsers.agent_share_token(second))
                    from portfolio_manager.worker_browser import WorkerBrowser
                    worker = WorkerBrowser(coordinator, browsers)
                    self.assertEqual(worker.available('FAKE-001'), (first, token))
                    from base64 import b64decode
                    from PySide6.QtGui import QImage
                    session = browsers._sessions[first]
                    position = session.executor.submit(lambda: session.browser.page.evaluate(
                        "() => { const e=document.querySelector('input[name=draft]'); e.value='Private value'; "
                        "const r=e.getBoundingClientRect(); return {x:Math.floor(r.left+r.width/2),y:Math.floor(r.top+r.height/2)}; }")).result(timeout=10)
                    screenshot = worker.command('FAKE-001', first, token,
                        {'operation': 'screenshot', 'observation': '', 'element': 0}, Event())
                    image = QImage.fromData(b64decode(screenshot.url.split(',', 1)[1]), 'PNG')
                    self.assertFalse(image.isNull())
                    pixel = image.pixelColor(position['x'], position['y'])
                    self.assertEqual((pixel.red(), pixel.green(), pixel.blue()), (0, 0, 0))
                    page = worker.command('FAKE-001', first, token,
                        {'operation': 'inspect', 'observation': '', 'element': 0}, Event())
                    self.assertNotIn('controls', page)
                    receipt = next(row for row in page['links'] if row['label'] == 'Receipt')
                    downloaded = worker.command('FAKE-001', first, token,
                        {'operation': 'download', 'observation': page['observation'], 'element': receipt['element']}, Event())
                    self.assertEqual((downloaded['download'], downloaded['bytes'], downloaded['location']),
                                     ('receipt.txt', 18, 'private account downloads'))
                    contents = worker.command('FAKE-001', first, token,
                        {'operation': 'read_download', 'observation': downloaded['download_id'], 'element': 0}, Event())
                    self.assertEqual(contents['text'], 'fixture attachment')
                    self.assertEqual(next(browsers.download_folder(first).iterdir()).read_bytes(), b'fixture attachment')
                    self.assertEqual(list(browsers.download_folder(second).iterdir()), [])
                    page = worker.command('FAKE-001', first, token,
                        {'operation': 'inspect', 'observation': '', 'element': 0}, Event())
                    link = next(row for row in page['links'] if row['label'] == 'View page')
                    followed = worker.command('FAKE-001', first, token,
                        {'operation': 'follow', 'observation': page['observation'], 'element': link['element']}, Event())
                    self.assertEqual(followed['url'], address + '/view')
                    session.executor.submit(lambda: session.browser.page.evaluate(
                        "() => { const a=document.createElement('a'); a.href='/safe-looking'; a.textContent='Delete'; document.body.append(a); }")).result(timeout=10)
                    raw_page = browsers.read(first, 'inspect').result(timeout=20)
                    dangerous = next(row for row in raw_page['download_links'] if row['label'] == 'Delete')
                    with self.assertRaisesRegex(ValueError, 'may perform an action'):
                        worker.command('FAKE-001', first, token,
                            {'operation': 'follow', 'observation': raw_page['observation'],
                             'element': dangerous['element']}, Event())
                    with self.assertRaisesRegex(ValueError, 'may perform an action'):
                        worker.command('FAKE-001', first, token,
                            {'operation': 'download', 'observation': raw_page['observation'],
                             'element': dangerous['element']}, Event())
                    self.assertFalse(any(path == '/safe-looking' for path, _ in site.requests))
                    browsers.share_with_agent(first, False)
                    self.assertIsNone(browsers.agent_share_token(first))
                    with self.assertRaisesRegex(ValueError, 'revoked'):
                        worker.command('FAKE-001', first, token,
                            {'operation': 'read_download', 'observation': downloaded['download_id'], 'element': 0}, Event())
                    browsers.share_with_agent(first, True)
                    replacement = browsers.agent_share_token(first)
                    self.assertNotEqual(replacement, token)
                    with self.assertRaisesRegex(ValueError, 'no longer shared'):
                        browsers.agent_command(first, token, 'inspect')
                    token = replacement
                    browsers.navigate(first, address + '/').result(timeout=20)
                    self.assertIsNone(browsers.agent_share_token(first))
                    browsers.share_with_agent(first, True)
                    token = browsers.agent_share_token(first)
                    page = worker.command('FAKE-001', first, token,
                        {'operation': 'inspect', 'observation': '', 'element': 0}, Event())
                    field = next(row for row in page['fields'] if row['type'] == 'text')
                    self.assertFalse(any(row['type'] == 'password' for row in page['fields']))
                    prepared = worker.command('FAKE-001', first, token,
                        {'operation': 'fill', 'observation': page['observation'], 'element': field['element'],
                         'value': 'Prepared by worker'}, Event())
                    self.assertIn('owner review', prepared['notice'])
                    self.assertTrue(browsers.agent_has_prepared_form(first))
                    self.assertNotIn('Prepared by worker', str(prepared))
                    page = browsers.read(first, 'inspect').result(timeout=20)
                    field = next(row for row in page['controls'] if row['type'] == 'text')
                    self.assertEqual(field['value'], 'Prepared by worker')
                    browsers.prepare(first, page['observation'], field['element'], operation='fill', value='Private draft').result(timeout=20)
                    self.assertIsNone(browsers.agent_share_token(first))
                    with self.assertRaisesRegex(ValueError, 'no longer shared'):
                        browsers.agent_command(first, token, 'inspect')
                    self.assertNotIn(('/draft-write', 'POST'), site.requests)
                    self.assertFalse(any(path == '/draft-read' for path, _ in site.requests))
                finally:
                    browsers.stop_all()
                    self._await_closed(browsers, first); self._await_closed(browsers, second)
                    site.shutdown(); server.join(timeout=3)

    def test_prepared_form_requires_review_and_records_one_attempt(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'FAKE-001')
            coordinator = Coordinator(repo, root / 'state' / 'coordinator.sqlite3')
            accounts = Accounts(coordinator)
            first = accounts.create('N-demo', 'First account')
            browsers = AccountBrowsers(accounts)
            with ThreadingHTTPServer(('127.0.0.1', 0), BrowserSite) as site:
                site.requests = []; site.uploads = []
                server = Thread(target=site.serve_forever, daemon=True); server.start()
                address = f'http://127.0.0.1:{site.server_port}'
                try:
                    page = browsers.navigate(first, address + '/save-session').result(timeout=45)
                    field = next(row for row in page['controls'] if row['label'].strip() == 'Subject')
                    page = browsers.prepare(first, page['observation'], field['element'],
                                            operation='fill', value='Reviewed draft').result(timeout=20)
                    target = next(row for row in page['submit_targets'] if row['label'] == 'Send fixture')
                    self.assertNotIn('Sensitive fixture', {row['label'] for row in page['submit_targets']})
                    self.assertNotIn(('/submit-fixture', 'POST'), site.requests)
                    review = browsers.stage_form(first, page['observation'], target['element']).result(timeout=20)
                    self.assertEqual(review['destination'], address + '/submit-fixture')
                    self.assertIn({'name': 'subject', 'value': 'Reviewed draft'}, review['fields'])
                    self.assertIn({'name': 'csrf_token', 'value': '[verification field]'}, review['fields'])
                    self.assertNotIn('fixture-csrf', str(review))
                    self.assertNotIn(('/submit-fixture', 'POST'), site.requests)
                    response = browsers.send_form(first, review['form_review']).result(timeout=20)
                    self.assertEqual(response, {'form_acknowledged': True, 'http_status': 201})
                    self.assertEqual(len(site.uploads), 1)
                    page = browsers.read(first, 'inspect').result(timeout=20)
                    target = next(row for row in page['submit_targets'] if row['label'] == 'Send fixture')
                    review = browsers.stage_form(first, page['observation'], target['element']).result(timeout=20)
                    browsers._sessions[first].executor.submit(lambda: browsers._sessions[first].browser.page.evaluate(
                        "document.querySelector('[name=subject]').value='Changed after review'" )).result(timeout=10)
                    with self.assertRaisesRegex(ValueError, 'changed'):
                        browsers.send_form(first, review['form_review']).result(timeout=20)
                    self.assertEqual(len(site.uploads), 1)
                    self.assertEqual(site.uploads[0][2], b'subject=Reviewed+draft&csrf_token=fixture-csrf&action=send')
                    browsers._sessions[first].executor.submit(lambda: browsers._sessions[first].browser.page.evaluate(
                        "document.querySelector('form[action=\"/submit-fixture\"] [name=csrf_token]').value='rotated-token'" )).result(timeout=10)
                    page = browsers.read(first, 'inspect').result(timeout=20)
                    field = next(row for row in page['controls'] if row['label'].strip() == 'Subject')
                    page = browsers.prepare(first, page['observation'], field['element'],
                                            operation='fill', value='Reviewed draft').result(timeout=20)
                    target = next(row for row in page['submit_targets'] if row['label'] == 'Send fixture')
                    review = browsers.stage_form(first, page['observation'], target['element']).result(timeout=20)
                    with self.assertRaisesRegex(ValueError, 'already attempted'):
                        browsers.send_form(first, review['form_review']).result(timeout=20)
                    self.assertEqual(len(site.uploads), 1)
                    page = browsers.read(first, 'inspect').result(timeout=20)
                    message = next(row for row in page['controls'] if row['label'].strip() == 'Message')
                    page = browsers.prepare(first, page['observation'], message['element'],
                                            operation='fill', value='One uncertain attempt').result(timeout=20)
                    target = next(row for row in page['submit_targets'] if row['label'] == 'Uncertain submission')
                    review = browsers.stage_form(first, page['observation'], target['element']).result(timeout=20)
                    with self.assertRaisesRegex(ValueError, 'HTTP 503'):
                        browsers.send_form(first, review['form_review']).result(timeout=20)
                    self.assertEqual(len(site.uploads), 2)
                    browsers._sessions[first].executor.submit(lambda: browsers._sessions[first].browser.page.evaluate(
                        "document.querySelector('form[action=\"/submit-uncertain\"] [name=csrf_token]').value='rotated-token'" )).result(timeout=10)
                    page = browsers.read(first, 'inspect').result(timeout=20)
                    target = next(row for row in page['submit_targets'] if row['label'] == 'Uncertain submission')
                    review = browsers.stage_form(first, page['observation'], target['element']).result(timeout=20)
                    with self.assertRaisesRegex(ValueError, 'already attempted'):
                        browsers.send_form(first, review['form_review']).result(timeout=20)
                    self.assertEqual(len(site.uploads), 2)
                    history = browsers.form_history(first)
                    self.assertEqual({row['status'] for row in history}, {'acknowledged', 'uncertain'})
                    self.assertNotIn('Reviewed draft', str(history))
                    self.assertNotIn('One uncertain attempt', str(history))
                finally:
                    browsers.stop_all()
                    self._await_closed(browsers, first)
                    site.shutdown(); server.join(timeout=3)

    def test_follow_inspected_link_is_account_scoped_and_rejects_stale_observation(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'FAKE-001')
            accounts = Accounts(Coordinator(repo, root / 'state' / 'coordinator.sqlite3'))
            first = accounts.create('N-demo', 'First account')
            second = accounts.create('N-demo', 'Second account')
            browsers = AccountBrowsers(accounts)
            with ThreadingHTTPServer(('127.0.0.1', 0), BrowserSite) as site:
                site.requests = []
                server = Thread(target=site.serve_forever, daemon=True); server.start()
                address = f'http://127.0.0.1:{site.server_port}'
                try:
                    page = browsers.navigate(first, address + '/save-session').result(timeout=45)
                    other = browsers.navigate(second, address + '/').result(timeout=45)
                    link = next(item for item in page['download_links'] if item['label'] == 'View page')
                    with self.assertRaisesRegex(ValueError, 'Inspect this page again'):
                        browsers.follow_link(first, other['observation'], link['element']).result(timeout=20)
                    page = browsers.read(first, 'inspect').result(timeout=20)
                    link = next(item for item in page['download_links'] if item['label'] == 'View page')
                    result = browsers.follow_link(first, page['observation'], link['element']).result(timeout=20)
                    self.assertEqual(result['url'], address + '/view')
                    self.assertIn(('/view', 'fixture=first'), site.requests)
                    self.assertNotIn('Unsafe link', {item['label'] for item in result['download_links']})
                    self.assertNotIn('Other origin', {item['label'] for item in result['download_links']})
                finally:
                    browsers.stop_all()
                    self._await_closed(browsers, first); self._await_closed(browsers, second)
                    site.shutdown(); server.join(timeout=3)

    def test_worker_proposal_pauses_for_owner_and_dispatches_exactly_once(self):
        self._check_worker_upload(uncertain=False)

    def test_worker_upload_with_uncertain_result_resumes_after_owner_verification(self):
        self._check_worker_upload(uncertain=True)

    def test_verified_failed_upload_retries_only_after_fresh_approval(self):
        self._check_worker_upload(uncertain=True, retry=True)

    def _check_worker_upload(self, *, uncertain, retry=False):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            record = _record(repo, 'FAKE-001')
            coordinator = Coordinator(repo, root / 'state' / 'coordinator.sqlite3')
            accounts = Accounts(coordinator)
            account = accounts.create('N-demo', 'Owner')
            record.write_text(record.read_text(encoding='utf-8').replace(
                '"parent_project": null', f'"parent_project": null,\n  "account_id": "{account}"'),
                              encoding='utf-8')
            browsers = AccountBrowsers(accounts)
            test = self

            class Executor:
                def run(self, claim, workspace, cancelled, emit, save_session):
                    checkpoint = claim['checkpoint'] or ''
                    if not any(mark in checkpoint for mark in ('acknowledged the exact reviewed file',
                                                               'confirmed the approved action took effect')):
                        test.assertIn(TOOL_NAME, workspace.extra_tools)
                        _call(workspace, 'write', 'result.md', 'Exact approved attachment', 'new')
                        proposal = workspace.call_extra(TOOL_NAME, {
                            'path': 'result.md', 'form': '2' if uncertain else '1',
                            'reason': 'Upload the fictional task artifact.'})
                        test.assertEqual(proposal['status'], 'prepared for owner approval')
                    else:
                        _call(workspace, 'write', 'result.md', 'Site acknowledged the reviewed artifact.', 'new')
                    return {'kind': 'result', 'summary': 'Fictional result', 'question': '', 'tests': []}

            worker = coordinator.register('demo', kind='background', project_id='FAKE-001')
            supervisor = Supervisor(coordinator, Executor(), account_browsers=browsers)
            with ThreadingHTTPServer(('127.0.0.1', 0), BrowserSite) as site:
                site.requests, site.uploads = [], []
                server = Thread(target=site.serve_forever, daemon=True)
                server.start()
                address = f'http://127.0.0.1:{site.server_port}'
                try:
                    browsers.navigate(account, address + '/save-session').result(timeout=45)
                    claim = coordinator.claim(worker['id'])
                    self.assertTrue(supervisor._run_turn(worker['id'], claim, Event()), supervisor.status())
                    request, = coordinator.snapshot()['requests']
                    self.assertEqual(request['action'], ACTION)
                    endpoint = '/receive-uncertain' if uncertain else '/receive-file'
                    self.assertIn(address + endpoint, request['scope'])
                    self.assertEqual(site.uploads, [])
                    self.assertIsNone(coordinator.claim(worker['id']))
                    self.assertEqual(coordinator.control()['mode'], 'human')
                    self.assertEqual(coordinator.set_mode('afk')['mode'], 'human')
                    # Availability is not authorization. An upload must remain
                    # parked until the owner uses the matching approval action.
                    with self.assertRaisesRegex(ValueError, 'matching'):
                        coordinator.resolve_request(request['id'], 'complete')
                    self.assertEqual(coordinator.snapshot()['requests'][0]['status'], 'pending')
                    self.assertEqual(site.uploads, [])
                    self.assertIsNone(coordinator.claim(worker['id']))
                    coordinator.resolve_request(request['id'], 'approve')
                    resumed = coordinator.claim(worker['id'])
                    if uncertain:
                        self.assertFalse(supervisor._run_turn(worker['id'], resumed, Event()))
                        self.assertIsNone(coordinator.claim(worker['id']))
                        project = coordinator.snapshot()['projects'][0]
                        effect, = project['uncertain_effects']
                        self.assertIn(endpoint, effect['scope'])
                        self.assertEqual(len(site.uploads), 1)
                        restarted = Coordinator(repo, coordinator.db_path)
                        if retry:
                            with self.assertRaisesRegex(ValueError, 'only after a verified failure'):
                                restarted.review_effect(project['project_id'], effect['id'], status='verified',
                                                        request_retry=True, note='Fixture outcome')
                        result = restarted.review_effect(project['project_id'], effect['id'],
                            status='failed_verified' if retry else 'verified', request_retry=retry,
                            note='The synthetic provider confirmed the outcome.')
                        self.assertEqual(result['requeued'], not retry)
                        if retry:
                            fresh, = restarted.snapshot()['requests']
                            self.assertNotEqual(fresh['id'], request['id'])
                            self.assertEqual(fresh['scope'], request['scope'])
                            self.assertIsNone(restarted.claim(worker['id']))
                            self.assertEqual(len(site.uploads), 1)
                            site.acknowledge_retry = True
                            browsers.read(account, 'inspect').result(timeout=20)
                            restarted.resolve_request(fresh['id'], 'approve')
                        resumed = coordinator.claim(worker['id'])
                        self.assertNotIn('synthetic provider', resumed['checkpoint'])
                    self.assertTrue(supervisor._run_turn(worker['id'], resumed, Event()), supervisor.status())
                    self.assertEqual(len(site.uploads), 2 if retry else 1)
                    self.assertIn(b'Exact approved attachment', site.uploads[0][2])
                    if retry:
                        self.assertIn(b'Exact approved attachment', site.uploads[1][2])
                        self.assertEqual([item['status'] for item in browsers.upload_history(account)],
                                         ['acknowledged', 'uncertain'])
                    with coordinator._database() as db:
                        states = [row['state'] for row in db.execute('SELECT state FROM effects ORDER BY created_at')]
                        self.assertEqual(states, ['failed_verified', 'verified'] if retry else ['verified'])
                    self.assertEqual(coordinator.snapshot()['projects'][0]['milestones'][0]['status'], 'completed')
                finally:
                    supervisor.close()
                    browsers.close()
                    self._await_closed(browsers, account)
                    site.shutdown()
                    server.join(timeout=3)

    def test_scoped_publication_upload_preserves_metadata_and_requires_review(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            accounts = Accounts(Coordinator(repo, root / 'state' / 'coordinator.sqlite3'))
            account = accounts.create('N-demo', 'Publication account')
            browsers = AccountBrowsers(accounts)
            file = root / 'fixture.txt'
            file.write_text('verified release bytes', encoding='utf-8')
            with ThreadingHTTPServer(('127.0.0.1', 0), BrowserSite) as site:
                site.requests, site.uploads = [], []
                server = Thread(target=site.serve_forever, daemon=True)
                server.start()
                address = f'http://127.0.0.1:{site.server_port}'
                def stage(page):
                    target = next(row for row in page['scoped_upload_targets'] if row['label'] == 'Release package')
                    return browsers.stage_upload(account, page['observation'], target['element'],
                                                 str(file), scoped=True).result(timeout=20)
                try:
                    page = browsers.navigate(account, address).result(timeout=45)
                    self.assertNotIn('Release package', {row['label'] for row in page['upload_targets']})
                    field = next(row for row in page['controls'] if row['label'].strip() == 'Release title')
                    page = browsers.prepare(account, page['observation'], field['element'], operation='fill',
                                            value='Reviewed release').result(timeout=20)
                    review = stage(page)
                    self.assertEqual(review['destination'], address + '/publish')
                    self.assertIn({'name':'title','value':'Reviewed release'}, review['fields'])
                    self.assertIn({'name':'action','value':'publish'}, review['fields'])
                    self.assertNotIn('fixture-private-csrf', str(review))
                    with self.assertRaisesRegex(ValueError, 'scoped publication form'):
                        browsers.send_upload(account, review['upload_review']).result(timeout=20)
                    self.assertEqual(site.uploads, [])
                    page = browsers.read(account, 'inspect').result(timeout=20)
                    review = stage(page)
                    session = browsers._sessions[account]
                    session.executor.submit(lambda: session.browser.page.eval_on_selector(
                        'input[name=title]', "e => e.value='Changed title'")).result(timeout=10)
                    with self.assertRaisesRegex(ValueError, 'form field changed after inspection|upload form changed'):
                        browsers.send_upload(account, review['upload_review'], authorize=lambda: None).result(timeout=20)
                    self.assertEqual(site.uploads, [])
                    page = browsers.read(account, 'inspect').result(timeout=20)
                    review = stage(page)
                    approved = []
                    response = browsers.send_upload(account, review['upload_review'],
                                                    authorize=lambda: approved.append(True)).result(timeout=20)
                    self.assertEqual(approved, [True])
                    self.assertEqual(response['http_status'], 201)
                    self.assertEqual(len(site.uploads), 1)
                    body = site.uploads[0][2]
                    self.assertIn(b'Changed title', body)
                    self.assertIn(b'Initial description', body)
                    self.assertIn(b'verified release bytes', body)
                    page = browsers.read(account, 'inspect').result(timeout=20)
                    review = stage(page)
                    with self.assertRaisesRegex(ValueError, 'already has an upload attempt'):
                        browsers.send_upload(account, review['upload_review'], authorize=lambda: None).result(timeout=20)
                    self.assertEqual(len(site.uploads), 1)
                finally:
                    browsers.close()
                    self._await_closed(browsers, account)
                    site.shutdown()
                    server.join(timeout=3)

    def test_upload_needs_review_and_preserves_attempts_across_reopen(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            accounts = Accounts(Coordinator(repo, root / 'state' / 'coordinator.sqlite3'))
            first = accounts.create('N-demo', 'First account')
            second = accounts.create('N-demo', 'Second account')
            browsers = AccountBrowsers(accounts)
            file = root / 'fixture.txt'
            file.write_text('reviewed bytes', encoding='utf-8')
            with ThreadingHTTPServer(('127.0.0.1', 0), BrowserSite) as site:
                site.requests, site.uploads = [], []
                server = Thread(target=site.serve_forever, daemon=True)
                server.start()
                address = f'http://127.0.0.1:{site.server_port}'

                def stage(account, page, label):
                    target = next(row for row in page['upload_targets'] if row['label'] == label)
                    return browsers.stage_upload(account, page['observation'], target['element'],
                                                 str(file)).result(timeout=10)

                try:
                    page = browsers.navigate(first, address + '/save-session').result(timeout=45)
                    browsers.navigate(second, address).result(timeout=45)
                    self.assertEqual({row['label'] for row in page['upload_targets']},
                                     {'Upload fixture', 'Uncertain fixture'})
                    stale = stage(first, page, 'Upload fixture')
                    session = browsers._sessions[first]
                    session.executor.submit(lambda: session.browser.page.eval_on_selector(
                        'form', "f => f.action='/different-upload'")).result(timeout=10)
                    with self.assertRaisesRegex(ValueError, 'upload form changed'):
                        browsers.send_upload(first, stale['upload_review']).result(timeout=10)
                    self.assertEqual(site.uploads, [])
                    self.assertNotIn(('/different-upload', 'POST'), site.requests)
                    page = browsers.navigate(first, address + '/save-session').result(timeout=20)
                    review = stage(first, page, 'Upload fixture')
                    self.assertEqual(review['destination'], address + '/receive-file')
                    self.assertNotIn('fixture-csrf', str(review))
                    self.assertEqual(site.uploads, [])
                    with self.assertRaisesRegex(ValueError, 'review expired'):
                        browsers.send_upload(second, review['upload_review']).result(timeout=10)
                    file.write_text('changed after review', encoding='utf-8')
                    response = browsers.send_upload(first, review['upload_review']).result(timeout=10)
                    self.assertEqual(response, {'upload_acknowledged': 'fixture.txt', 'http_status': 201})
                    path, cookie, body = site.uploads[0]
                    self.assertEqual((path, cookie), ('/receive-file', 'fixture=first'))
                    self.assertIn(b'\r\n\r\nreviewed bytes\r\n', body)
                    self.assertIn(b'\r\n\r\nfixture-csrf\r\n', body)
                    self.assertNotIn(b'changed after review', body)
                    page = browsers.read(first, 'inspect').result(timeout=20)
                    review = stage(first, page, 'Uncertain fixture')
                    with self.assertRaisesRegex(ValueError, 'Check the account website'):
                        browsers.send_upload(first, review['upload_review']).result(timeout=10)
                    browsers.close()
                    self._await_closed(browsers, first)
                    self._await_closed(browsers, second)
                    browsers = AccountBrowsers(accounts)
                    page = browsers.navigate(first, address).result(timeout=45)
                    review = stage(first, page, 'Uncertain fixture')
                    with self.assertRaisesRegex(ValueError, 'already has an upload attempt'):
                        browsers.send_upload(first, review['upload_review']).result(timeout=10)
                    self.assertEqual(len(site.uploads), 2)
                    self.assertEqual([(row['status'], row['http_status']) for row in browsers.upload_history(first)],
                                     [('uncertain', 503), ('acknowledged', 201)])
                    self.assertEqual(browsers.upload_history(second), [])
                finally:
                    browsers.close()
                    self._await_closed(browsers, first)
                    self._await_closed(browsers, second)
                    site.shutdown()
                    server.join(timeout=3)

    def test_attachment_downloads_are_bounded_private_and_account_scoped(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            accounts = Accounts(Coordinator(repo, root / 'state' / 'coordinator.sqlite3'))
            first = accounts.create('N-demo', 'First account')
            second = accounts.create('N-demo', 'Second account')
            browsers = AccountBrowsers(accounts)
            with ThreadingHTTPServer(('127.0.0.1', 0), BrowserSite) as site:
                site.requests = []
                site.stalled = Event()
                site.release = Event()
                server = Thread(target=site.serve_forever, daemon=True)
                server.start()
                address = f'http://127.0.0.1:{site.server_port}'

                def download(account, page, label):
                    link = next(link for link in page['download_links'] if link['label'] == label)
                    return browsers.download(account, page['observation'], link['element']).result(timeout=20)

                try:
                    page = browsers.navigate(first, address + '/save-session').result(timeout=45)
                    other = browsers.navigate(second, address + '/').result(timeout=45)
                    self.assertNotIn('fixture-private', str(page['download_links']))
                    self.assertEqual({link['label'] for link in page['download_links']},
                                     {'View page', 'Receipt', 'Redirected file', 'Partial file', 'Oversized file',
                                      'Unbounded file', 'Stalled file'})
                    with self.assertRaisesRegex(ValueError, 'returned HTTP 403'):
                        download(second, other, 'Receipt')
                    with self.assertRaisesRegex(ValueError, 'Inspect this page again'):
                        download(first, other, 'Receipt')
                    self.assertEqual(download(first, page, 'Receipt'), {'download': 'receipt.txt', 'bytes': 18})
                    folder = browsers.download_folder(first)
                    saved, = list(folder.iterdir())
                    self.assertEqual(saved.read_bytes(), b'fixture attachment')
                    self.assertTrue(saved.name.endswith('-receipt.txt'))
                    self.assertFalse(folder.is_relative_to(repo))
                    self.assertEqual(list(browsers.download_folder(second).iterdir()), [])
                    page = browsers.read(first, 'inspect').result(timeout=20)
                    session = browsers._sessions[first]
                    session.executor.submit(lambda: session.browser.page.eval_on_selector(
                        'a[href^="/attachment?"]', "e => e.href='/unexpected'")).result(timeout=20)
                    with self.assertRaisesRegex(ValueError, 'download link changed'):
                        download(first, page, 'Receipt')
                    for label, error in (('Redirected file', 'HTTP 302'), ('Partial file', 'incomplete'),
                                         ('Oversized file', '32 MiB')):
                        page = browsers.read(first, 'inspect').result(timeout=20)
                        with self.assertRaisesRegex(ValueError, error):
                            download(first, page, label)
                        self.assertEqual(list(folder.iterdir()), [saved])
                    page = browsers.read(first, 'inspect').result(timeout=20)
                    with patch('portfolio_manager.browser_downloads.MAX_BYTES', 5):
                        with self.assertRaisesRegex(ValueError, 'download limit'):
                            download(first, page, 'Unbounded file')
                    self.assertEqual(list(folder.iterdir()), [saved])
                    self.assertNotIn('/unexpected', [path for path, cookie in site.requests])
                    page = browsers.read(first, 'inspect').result(timeout=20)
                    link = next(link for link in page['download_links'] if link['label'] == 'Stalled file')
                    transfer = browsers.download(first, page['observation'], link['element'])
                    self.assertTrue(site.stalled.wait(5))
                    browsers.stop(first)
                    with self.assertRaises((ValueError, RuntimeError)):
                        transfer.result(timeout=7)
                    self.assertEqual(list(folder.iterdir()), [saved])
                finally:
                    site.release.set()
                    browsers.close()
                    self._await_closed(browsers, first)
                    self._await_closed(browsers, second)
                    site.shutdown()
                    server.join(timeout=3)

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
