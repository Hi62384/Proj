"""Private account profiles with serialized background and owner-operated browser sessions."""
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
import re
import sqlite3
from threading import RLock
from time import monotonic
from uuid import uuid4

from apps.codex_desktop_assistant.assistant.browser import Browser, display_url
from apps.codex_desktop_assistant.assistant.permissions import Denied, Permissions, origin
from apps.codex_desktop_assistant.assistant.web_policy import safe_text

from .coordinator import _safe_path
from .browser_downloads import account_download_folder, agent_read_link, download_link, save_attachment
from .browser_uploads import StagedUpload, upload_history, upload_target
from .browser_forms import StagedForm, form_history, form_target


class ReadOnlyNetworkBrowser(Browser):
    """Allow local form preparation while withholding network writes and files."""

    preparing = False
    staged_upload = None
    staged_form = None

    def agent_screenshot(self, _command):
        if self.preparing:
            raise Denied('Close the prepared form before sharing an account screenshot.')
        from .runner import SENSITIVE_TEXT
        page = self.inspect()
        if SENSITIVE_TEXT.search(page.get('text') or ''):
            raise Denied('The page appears to contain protected credentials or links; no screenshot was shared.')
        return self.screenshot(mask_all_forms=True)

    def inspect(self):
        result = super().inspect()
        self.download_links = {}
        self.upload_targets = {}
        self.scoped_upload_targets = {}
        links = []
        uploads = []
        scoped_uploads = []
        submissions = []
        if not self.preparing and result.get('observation'):
            allowed = origin(self.page.url)
            frame = self.page.main_frame
            candidates = [field for field in result['controls']
                          if field['tag'] == 'A' and self.element_frames[field['element']] == frame]
            if candidates:
                urls = frame.evaluate('(links) => links.map(e => e.isConnected ? e.href : null)',
                                      [self.elements[field['element']] for field in candidates])
                for field, url in zip(candidates, urls):
                    if download_link(url, allowed):
                        index = field['element']
                        self.download_links[index] = url
                        links.append({'element': index, 'label': field['label'],
                                      'url': safe_text(display_url(url))[:350]})
            for field in result['controls']:
                index = field['element']
                if field['type'] == 'file' and not field['private'] and self.element_frames[index] == frame:
                    target = upload_target(self.elements[index], allowed)
                    if target:
                        self.upload_targets[index] = target
                        uploads.append({'element': index, 'label': field['label'].strip(),
                                        'field': target['field'],
                                        'destination': safe_text(display_url(target['url']))[:350]})
        if result.get('observation'):
            allowed = origin(self.page.url)
            for field in result['controls']:
                index = field['element']
                if (field['type'] == 'file' and not field['private'] and not field['disabled']
                        and self.element_frames[index] == self.page.main_frame):
                    try:
                        target = upload_target(self.elements[index], allowed, scoped=True)
                    except Exception:
                        target = None
                    if target:
                        self.scoped_upload_targets[index] = target
                        scoped_uploads.append(dict(element=index, label=field['label'].strip(),
                                                   field=target['field'], destination=display_url(target['url']),
                                                   scoped=True))
        if self.preparing and result.get('observation'):
            allowed = origin(self.page.url)
            for field in result['controls']:
                index = field['element']
                if (self.element_frames[index] == self.page.main_frame and field['type'] == 'submit'
                        and not field['disabled']):
                    try:
                        target = form_target(self.elements[index], allowed)
                    except Exception:
                        target = None  # An unstable or nonstandard form is not reviewable.
                    if target:
                        submissions.append({'element': index, 'label': target['label'],
                                            'destination': display_url(target['url'])})
        result['download_links'] = links
        result['upload_targets'] = uploads
        result['scoped_upload_targets'] = scoped_uploads
        result['submit_targets'] = submissions
        return result

    def stage_form(self, command):
        if not self.preparing or not self.observation:
            raise Denied('Prepare and inspect a form before reviewing submission.')
        element = self.target(command)
        target = form_target(element, origin(self.page.url))
        if not target or self.element_frames[command['element']] != self.page.main_frame:
            raise Denied('This form cannot be safely reviewed. Use the separate manual browser if appropriate.')
        self.staged_form = StagedForm.create(self.observation, command['element'], target)
        return self.staged_form.review()

    def send_form(self, command):
        staged, self.staged_form = self.staged_form, None
        if not staged or staged.ident != command['review'] or monotonic() >= staged.until:
            raise Denied('The form review expired. Inspect and review the form again.')
        element = self.target({'observation': staged.observation, 'element': staged.element})
        if not self.preparing or form_target(element, origin(self.page.url)) != staged.target:
            raise Denied('The form changed. Inspect and review it again.')
        self.observation = None
        return staged.send(command['coordinator'], command['account'], self.permissions,
                           self.context.cookies([staged.target['url']]), authorize=command.get('authorize'))

    def save_link(self, command):
        if self.preparing or not self.page or not self.observation:
            raise Denied('Open an account page and inspect it before downloading an attachment.')
        target = self.target(command)
        url = self.download_links.get(command['element'])
        if not url or target.evaluate('e => e.href') != url or not download_link(url, origin(self.page.url)):
            raise Denied('The selected download link changed. Inspect the account page again.')
        if command.get('agent_guard'):
            label = target.evaluate("e => e.getAttribute('aria-label') || e.innerText || e.name || ''")
            if not agent_read_link(url, label, origin(self.page.url)):
                raise Denied('This link may perform an action and cannot be opened by the project worker.')
        self.observation = None
        return save_attachment(url, self.directory, self.permissions, self.context.cookies([url]),
                               worker_reference=bool(command.get('agent_guard')))

    def follow_link(self, command):
        if self.preparing or not self.page or not self.observation:
            raise Denied('Inspect an unmodified account page before opening a link.')
        target = self.target(command)
        url = self.download_links.get(command['element'])
        if not url or target.evaluate('e => e.href') != url or not download_link(url, origin(self.page.url)):
            raise Denied('The selected link changed or is not a permitted read. Inspect the page again.')
        if command.get('agent_guard'):
            label = target.evaluate("e => e.getAttribute('aria-label') || e.innerText || e.name || ''")
            if not agent_read_link(url, label, origin(self.page.url)):
                raise Denied('This link may perform an action and cannot be opened by the project worker.')
        return self.call({'operation': 'navigate', 'url': url})

    def stage_attachment(self, command):
        scoped = command.get('scoped') is True
        if (self.preparing and not scoped) or not self.observation:
            raise Denied('Inspect the account page before attaching a file.')
        index = command['element']
        element = self.target(command)
        targets = self.scoped_upload_targets if scoped else self.upload_targets
        target = targets.get(index)
        if not target or upload_target(element, origin(self.page.url), scoped=scoped) != target:
            raise Denied('The upload form changed. Inspect the account page again.')
        self.staged_upload = StagedUpload.read(self.observation, index, target, command['path'])
        return self.staged_upload.review()

    def send_attachment(self, command):
        staged, self.staged_upload = self.staged_upload, None
        if not staged or staged.ident != command['review'] or monotonic() >= staged.until:
            raise Denied('The upload review expired. Select the attachment again.')
        element = self.target({'observation': staged.observation, 'element': staged.element})
        scoped = staged.target.get('scoped') is True
        if scoped and command.get('authorize') is None:
            raise Denied('Review the exact scoped publication form before submitting.')
        if (self.preparing and not scoped) or upload_target(element, origin(self.page.url), scoped=scoped) != staged.target:
            raise Denied('The upload form changed. Inspect the account page again.')
        self.observation = None
        return staged.send(command['coordinator'], command['account'], self.permissions,
                           self.context.cookies([staged.target['url']]), authorize=command.get('authorize'),
                           retry_of=command.get('retry_of'))

    def prepare_worker_upload(self, command):
        if self.preparing or not self.observation:
            raise Denied('Open and inspect the owning account’s upload page first.')
        candidates = [index for index, target in self.upload_targets.items()
                      if (target['url'], target['field']) == (command['destination'], command['field'])]
        if len(candidates) != 1:
            raise Denied('Open the exact upload form in the owning account browser.')
        if self.staged_upload and monotonic() < self.staged_upload.until:
            raise Denied('Finish the current account upload review first.')
        result = self.stage_attachment({**command, 'observation': self.observation, 'element': candidates[0]})
        if command['preview']:
            self.staged_upload = None
        return result

    def route(self, route):
        if self.preparing or route.request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            route.abort('blockedbyclient')
            return
        super().route(route)

    def websocket(self, ws, page):
        ws.close(code=1008, reason='Background account preview')


class ManualAccountBrowser:
    """Open a dedicated browser window that only the owner operates."""

    headless = False

    def __init__(self, directory):
        self.directory = directory

    def run(self, url, stopped, ready):
        from playwright.sync_api import Error, sync_playwright

        with sync_playwright() as playwright:
            if stopped.is_set():
                raise ValueError('The account browser was stopped.')
            context = playwright.chromium.launch_persistent_context(
                str(self.directory / 'browser-profile'), headless=self.headless,
                chromium_sandbox=True, accept_downloads=False, timeout=15000)
            try:
                if stopped.is_set():
                    raise ValueError('The account browser was stopped.')
                page = next(iter(context.pages), None) or context.new_page()
                try:
                    page.goto(url, wait_until='commit', timeout=12000)
                except Error:
                    # An owner can retry or use the address bar if the site
                    # timed out. Keep the window open for manual recovery.
                    ready.set_result({'manual': True, 'navigation_failed': True})
                else:
                    ready.set_result({'manual': True})
                while not stopped.is_set() and context.pages:
                    try:
                        context.pages[0].wait_for_timeout(150)
                    except Error:
                        # The active tab may have closed during an SSO popup.
                        if context.browser is None or not context.browser.is_connected():
                            break
            finally:
                context.close()


@dataclass
class AccountBrowserSession:
    permissions: Permissions
    browser: Browser | ManualAccountBrowser
    executor: ThreadPoolExecutor
    action: Future | None = None
    closing: Future | None = None
    ready: Future | None = None
    lease: sqlite3.Connection | None = None
    upload_targets: tuple = ()
    agent_origin: str | None = None
    agent_token: str | None = None
    page_origin: str | None = None
    agent_preparing: bool = False


class AccountBrowsers:
    def __init__(self, accounts, *, maximum=2, resources=None):
        self.accounts = accounts
        self.coordinator = accounts.coordinator
        self.maximum = maximum
        self.resources = resources
        self._lock = RLock()
        self._sessions = {}
        self._closed = False

    def _valid_profile(self, account):
        if not isinstance(account, str):
            return False
        if re.fullmatch(r'account-[a-f0-9]{32}', account):
            return self.accounts.get(account) is not None
        if account.startswith('project-'):
            from .delivery_context import delivery_profile
            return delivery_profile(self.coordinator, account[len('project-'):]) == account
        return False

    def _collect_closed(self):
        for key, session in list(self._sessions.items()):
            if (session.closing is not None and session.closing.done()) or (
                    session.ready is not None and session.action is not None and session.action.done()
                    and session.closing is None):
                session.executor.shutdown(wait=False)
                del self._sessions[key]

    def _new_session(self, account, *, manual):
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
        if manual:
            browser = ManualAccountBrowser(directory)
        else:
            browser = ReadOnlyNetworkBrowser(directory, permissions, headless=True,
                                             downloads=False, chromium_sandbox=True)
            browser.access.ask = None
        return AccountBrowserSession(
            permissions, browser, ThreadPoolExecutor(max_workers=1, thread_name_prefix='account-browser'))

    @staticmethod
    def _take_profile(session):
        directory = session.browser.directory
        lease_path = directory / 'profile-lock.sqlite3'
        try:
            _safe_path(directory, lease_path)
        except FileNotFoundError:
            pass
        lease = sqlite3.connect(lease_path, timeout=0)
        try:
            lease.execute('BEGIN EXCLUSIVE')
        except sqlite3.OperationalError:
            lease.close()
            raise ValueError('This account profile is already in use or its private storage is unavailable.') from None
        session.lease = lease

    @staticmethod
    def _release_profile(session):
        if session.lease is not None:
            session.lease.close()
            session.lease = None

    @staticmethod
    def _browser_error(error):
        if isinstance(error, (ValueError, Denied)):
            return ValueError(safe_text(error)[:400])
        detail = str(error).lower()
        if 'executable doesn\'t exist' in detail or 'playwright install' in detail:
            return RuntimeError('Install the Playwright Chromium runtime to open an account browser.')
        if isinstance(error, ModuleNotFoundError) and error.name == 'playwright':
            return RuntimeError('Install Playwright to open an account browser.')
        return RuntimeError('The account browser could not complete the action (' + type(error).__name__ + ').')

    @staticmethod
    def _run(session, command, *, url=None, agent_token=None):
        permissions, browser = session.permissions, session.browser
        if permissions.halted.is_set():
            raise Denied('The account browser was stopped.')
        action = command['operation']
        if agent_token is not None and (session.agent_token != agent_token or
                                        (session.browser.preparing and not session.agent_preparing)
                                        or session.page_origin != session.agent_origin):
            raise Denied('This account browser is no longer shared with its project worker.')
        if browser.preparing and action in {'navigate', 'follow_link', 'reload', 'back', 'forward'}:
            raise ValueError('Close the account browser to discard the prepared form before continuing navigation.')
        if url is not None:
            # The URL came from a separate owner action. Retrieved page
            # content cannot expand this profile's destination set.
            permissions.origins = {origin(url)}
        try:
            if session.lease is None:
                AccountBrowsers._take_profile(session)
            if action not in {'send_upload', 'worker_stage_upload'}:
                browser.staged_upload = None
            if action not in {'stage_form', 'send_form'}:
                browser.staged_form = None
            if action in {'fill', 'check', 'select'}:
                # Keep routing disabled even for GET while the page holds
                # prepared values. Inspect and screenshot still work locally.
                browser.preparing = True
                if agent_token is not None:
                    session.agent_preparing = True
            if agent_token is not None and action in {'follow_link', 'download_link'}:
                command = {**command, 'agent_guard': True}
            direct = {'download_link': browser.save_link, 'follow_link': browser.follow_link,
                      'agent_screenshot': browser.agent_screenshot, 'stage_upload': browser.stage_attachment,
                      'send_upload': browser.send_attachment, 'worker_stage_upload': browser.prepare_worker_upload,
                      'stage_form': browser.stage_form, 'send_form': browser.send_form}
            if action in {'navigate', 'inspect', 'reload', 'back', 'forward', 'fill', 'check', 'select',
                          'download_link', 'follow_link', 'agent_screenshot', 'send_upload'}:
                session.upload_targets = ()
            result = direct[action](command) if action in direct else browser.call(command)
            session.page_origin = origin(browser.page.url) if browser.page and browser.page.url.startswith(('http://', 'https://')) else None
            if isinstance(result, dict) and 'upload_targets' in result:
                session.upload_targets = tuple((item['destination'], item['field'], item['label'][:80])
                                               for item in result['upload_targets']
                                               if item['destination'] == browser.upload_targets[item['element']]['url'])
            if permissions.halted.is_set():
                raise Denied('The account browser was stopped.')
        except Exception as error:
            raise AccountBrowsers._browser_error(error) from None
        finally:
            if browser.context is None:
                AccountBrowsers._release_profile(session)
        if isinstance(result, bytes) or action in direct:
            return result
        return {key: result.get(key) for key in ('url', 'title', 'text', 'controls', 'observation',
                                                  'diagnostics', 'download_links', 'upload_targets', 'scoped_upload_targets', 'submit_targets')}

    @staticmethod
    def _url(url):
        if not isinstance(url, str):
            raise ValueError('Enter an HTTP or HTTPS page address.')
        url = url.strip()
        if len(url) > 2000 or '\\' in url or any(ord(char) < 32 for char in url):
            raise ValueError('Enter an HTTP or HTTPS page address.')
        origin(url)
        return url

    def notification_rows(self, account, url, selector, stop):
        """Reserve an idle profile for a single check. Never navigate an owner's open page."""
        from .website_inbox import validate_page
        url = validate_page(url)
        return self._submit(account, dict(operation='notifications', selector=selector, stop=stop), url=url).result()

    @staticmethod
    def _notifications(session, command, url):
        from .website_inbox import read_rows
        try:
            if command['stop'].is_set():
                raise InterruptedError()
            AccountBrowsers._take_profile(session)
            session.permissions.origins = {origin(url)}
            return read_rows(session.browser, url, command['selector'], command['stop'])
        finally:
            AccountBrowsers._close_session(session)

    def navigate(self, account, url):
        url = self._url(url)
        return self._submit(account, {'operation': 'navigate', 'url': url}, url=url)

    def sign_in(self, account, url):
        return self._submit(account, None, url=self._url(url), manual=True)

    @staticmethod
    def _run_manual(session, url):
        try:
            if session.permissions.halted.is_set():
                raise ValueError('The account browser was stopped.')
            AccountBrowsers._take_profile(session)
            session.browser.run(url, session.permissions.halted, session.ready)
        except Exception as error:
            if not session.ready.done():
                session.ready.set_exception(AccountBrowsers._browser_error(error))
        finally:
            AccountBrowsers._release_profile(session)

    def read(self, account, operation):
        if operation not in {'inspect', 'screenshot', 'reload', 'back', 'forward'}:
            raise ValueError('Choose a supported account browser command.')
        return self._submit(account, {'operation': operation})

    def download(self, account, observation, element):
        if not isinstance(observation, str) or type(element) is not int:
            raise ValueError('Choose a link from the current account page.')
        return self._submit(account, {'operation': 'download_link', 'observation': observation, 'element': element})

    def follow_link(self, account, observation, element):
        if not isinstance(observation, str) or type(element) is not int:
            raise ValueError('Choose a link from the current account page.')
        return self._submit(account, {'operation': 'follow_link', 'observation': observation, 'element': element})

    def share_with_agent(self, account, enabled):
        if type(enabled) is not bool:
            raise ValueError('Choose whether to share this account page.')
        with self._lock:
            session = self._sessions.get(account)
            if not session or self.status(account) != 'open' or session.ready is not None:
                raise ValueError('Open an account page before sharing it.')
            if enabled and (session.browser.preparing or not session.page_origin):
                raise ValueError('Close the prepared form before sharing an account page.')
            session.agent_origin = session.page_origin if enabled else None
            session.agent_token = uuid4().hex if enabled else None

    def agent_share_token(self, account):
        with self._lock:
            session = self._sessions.get(account)
            if (not session or session.closing is not None or session.ready is not None or
                    not session.agent_token or (session.browser.preparing and not session.agent_preparing)
                    or not session.page_origin):
                return None
            return session.agent_token if session.page_origin == session.agent_origin else None

    def agent_command(self, account, token, operation, *, observation='', element=0, value=None):
        with self._lock:
            if not token or self.agent_share_token(account) != token:
                raise ValueError('This account browser is no longer shared with its project worker.')
            if operation == 'inspect':
                command = {'operation': 'inspect'}
            elif operation == 'screenshot':
                command = {'operation': 'agent_screenshot'}
            elif operation == 'follow' and isinstance(observation, str) and type(element) is int:
                command = {'operation': 'follow_link', 'observation': observation, 'element': element}
            elif operation == 'download' and isinstance(observation, str) and type(element) is int:
                command = {'operation': 'download_link', 'observation': observation, 'element': element}
            elif operation in {'fill', 'select', 'check'} and isinstance(observation, str) and type(element) is int:
                if operation == 'check' and type(value) is bool:
                    field = {'checked': value}
                elif operation in {'fill', 'select'} and isinstance(value, str) and len(value) <= 20000:
                    field = {'text': value}
                else:
                    raise ValueError('Provide a valid form value.')
                command = {'operation': operation, 'observation': observation, 'element': element, **field}
            else:
                raise ValueError('Choose an inspected account link or inspect the page.')
            return self._submit(account, command, agent_token=token)

    def agent_has_prepared_form(self, account):
        with self._lock:
            session = self._sessions.get(account)
            return bool(session and session.agent_preparing and session.browser.preparing)

    def download_folder(self, account):
        if not self._valid_profile(account):
            raise ValueError('Select an ongoing account to see its downloads.')
        root = self.coordinator.db_path.parent
        if root.is_relative_to(self.coordinator.repo):
            raise ValueError('Account downloads require private controller state.')
        try:
            directory = _safe_path(root, root / 'account-browsers' / account)
        except FileNotFoundError:
            raise ValueError('This account has no downloads yet.') from None
        return account_download_folder(directory)

    def stage_upload(self, account, observation, element, path, *, scoped=False):
        if not isinstance(observation, str) or type(element) is not int or not isinstance(path, str):
            raise ValueError('Choose an upload field and local file.')
        if type(scoped) is not bool:
            raise ValueError('Choose an inspected scoped upload form.')
        return self._submit(account, {'operation': 'stage_upload', 'observation': observation,
                                      'element': element, 'path': path, 'scoped': scoped})

    def stage_form(self, account, observation, element):
        if not isinstance(observation, str) or type(element) is not int:
            raise ValueError('Choose a submit control from the inspected form.')
        return self._submit(account, {'operation': 'stage_form', 'observation': observation, 'element': element})

    def send_form(self, account, review, *, authorize=None):
        if not isinstance(review, str) or not re.fullmatch(r'[a-f0-9]{32}', review):
            raise ValueError('Review the form before submitting it.')
        if isinstance(account, str) and account.startswith('project-') and authorize is None:
            raise ValueError('Review the approved project delivery before submitting.')
        return self._submit(account, {'operation': 'send_form', 'review': review, 'account': account,
                                      'coordinator': self.coordinator, 'authorize': authorize})

    def send_upload(self, account, review, *, authorize=None, retry_of=None):
        if not isinstance(review, str) or not re.fullmatch(r'[a-f0-9]{32}', review):
            raise ValueError('Review the attachment before sending it.')
        if isinstance(account, str) and account.startswith('project-') and authorize is None:
            raise ValueError('Review the approved project delivery before uploading.')
        return self._submit(account, {'operation': 'send_upload', 'review': review, 'account': account,
                                      'coordinator': self.coordinator, 'authorize': authorize, 'retry_of': retry_of})

    def stage_worker_upload(self, account, *, destination, field, path, preview=False):
        return self._submit(account, {'operation': 'worker_stage_upload', 'destination': destination,
                                      'field': field, 'path': path, 'preview': preview})

    def worker_upload_targets(self, account):
        with self._lock:
            session = self._sessions.get(account)
            return session.upload_targets if session and self.status(account) == 'open' else ()

    def upload_history(self, account):
        if not self._valid_profile(account):
            raise ValueError('Select an ongoing account to see its upload history.')
        if self.coordinator.db_path.is_relative_to(self.coordinator.repo):
            raise ValueError('Account upload history requires private controller state.')
        return upload_history(self.coordinator, account)

    def form_history(self, account):
        if not self._valid_profile(account):
            raise ValueError('Select an ongoing account to see its form history.')
        if self.coordinator.db_path.is_relative_to(self.coordinator.repo):
            raise ValueError('Account form history requires private controller state.')
        return form_history(self.coordinator, account)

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

    def _submit(self, account, command, *, url=None, manual=False, agent_token=None):
        with self._lock:
            control = self.coordinator.control()
            if self._closed or control['stopped'] or control['emergency']:
                raise ValueError('Resume Portfolio Manager before opening account browser work.')
            self._collect_closed()
            session = self._sessions.get(account)
            if isinstance(account, str) and account.startswith('project-') and not self._valid_profile(account):
                raise ValueError('The standalone project delivery scope is no longer active.')
            checking = command and command['operation'] == 'notifications'
            if session is not None:
                if checking:
                    from .website_inbox import ProfileBusy
                    raise ProfileBusy()
                if agent_token is not None and self.agent_share_token(account) != agent_token:
                    raise ValueError('This account browser is no longer shared with its project worker.')
                if session.closing is not None:
                    raise ValueError('This account browser is still closing.')
                if session.ready is not None:
                    raise ValueError('Close the manual sign-in window before using this account browser.')
                if manual:
                    raise ValueError('Close the background browser before opening manual sign-in.')
                if agent_token is None and command and command['operation'] in {'navigate', 'fill', 'check', 'select', 'stage_form'}:
                    session.agent_origin = session.agent_token = None
            if session is None:
                if url is None:
                    raise ValueError('Open a page in this account browser first.')
                if not self._valid_profile(account):
                    raise ValueError('Select an active delivery project or ongoing account to open its browser.')
                limits = self.resources.snapshot() if self.resources else {}
                if checking and (limits.get('memory_pressure') or
                                 len(self._sessions) >= limits.get('effective_browsers', self.maximum)):
                    from .website_inbox import BrowserCapacity
                    raise BrowserCapacity()
                if limits.get('memory_pressure'):
                    raise ValueError('Available host RAM is below the configured floor. Close unused applications or adjust resource limits.')
                maximum = limits.get('effective_browsers', self.maximum)
                if len(self._sessions) >= maximum:
                    raise ValueError(f'The account browser limit is {maximum}. Close an account browser to free a slot.')
                session = self._sessions[account] = self._new_session(account, manual=manual)
            if checking:
                session.action = session.executor.submit(self._notifications, session, command, url)
                session.closing = session.action
                return session.action
            if session.action is not None and not session.action.done():
                raise ValueError('This account browser is busy.')
            if manual:
                session.ready = Future()
                session.action = session.executor.submit(self._run_manual, session, url)
                return session.ready
            session.action = session.executor.submit(self._run, session, command, url=url, agent_token=agent_token)
            return session.action

    def status(self, account):
        with self._lock:
            self._collect_closed()
            session = self._sessions.get(account)
            if session is None:
                return 'closed'
            if session.closing is not None:
                return 'closing'
            if session.ready is not None:
                return ('manual' if session.ready.done() and not session.ready.cancelled()
                        and session.ready.exception() is None else 'busy')
            if session.action is not None and not session.action.done():
                return 'busy'
            return 'open' if session.browser.context is not None else 'idle'

    def session_count(self):
        with self._lock:
            self._collect_closed()
            return len(self._sessions)

    @staticmethod
    def _close_session(session):
        try:
            if session.ready is None:
                session.browser.close()
        finally:
            AccountBrowsers._release_profile(session)

    def stop(self, account):
        with self._lock:
            session = self._sessions.get(account)
            if session and session.closing is None:
                session.permissions.halt()
                if session.action is not None and session.action.cancel() and session.ready is not None:
                    session.ready.cancel()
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
