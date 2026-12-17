"""Read-only account inboxes and private assignment tracking."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from email import policy
from email.parser import BytesParser
import hashlib
import imaplib
import json
import re
import ssl
import threading

from .research import _stopped

MAX_MESSAGES = 30
MAX_BYTES = 65_536


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _line(value, size):
    return ' '.join(str(value or '').split())[:size]


def _message(raw, source, uid):
    parsed = BytesParser(policy=policy.default).parsebytes(raw)
    def header(name, limit):
        return _line(parsed[name], limit)
    message_id = header('Message-ID', 500)
    subject = header('Subject', 300) or '(No subject)'
    sender = header('From', 300)
    thread_headers = header('References', 4000) or header('In-Reply-To', 500)
    ancestors = re.findall(r'<[^<>\s]+>', thread_headers)
    fingerprint = hashlib.sha256(raw).hexdigest()
    # A repeated message is harmless; different bytes under the same Message-ID
    # are retained as distinct messages in the same thread for review.
    identity = hashlib.sha256((source + ':' + (message_id or uid) + ':' + fingerprint).encode()).hexdigest()
    thread = hashlib.sha256((source + ':' + (ancestors[0] if ancestors else message_id or uid)).encode()).hexdigest()
    body = ''
    for part in parsed.walk():
        if part.get_content_type() == 'text/plain' and part.get_content_disposition() != 'attachment':
            try:
                payload = part.get_content()
                if isinstance(payload, str):
                    body = payload.replace('\x00', '')[:20_000]
                    break
            except (LookupError, ValueError, UnicodeError):
                continue
    return identity, thread, subject, sender, header('Date', 120), body


def fetch_imap(host, user, folder, password, stop):
    """Fetch only a recent bounded slice with EXAMINE and BODY.PEEK."""
    client = imaplib.IMAP4_SSL(host, ssl_context=ssl.create_default_context(), timeout=12)
    try:
        client.login(user, password)
        if stop.is_set():
            raise InterruptedError()
        status, counts = client.select('"' + folder + '"', readonly=True)
        if status != 'OK':
            raise ValueError('Unable to open the configured mailbox.')
        count = int(counts[0])
        if not count:
            return []
        status, data = client.uid('SEARCH', None, f'{max(1, count - MAX_MESSAGES + 1)}:*')
        if status != 'OK':
            raise ValueError('Unable to list messages in the configured mailbox.')
        origin = hashlib.sha256(f'{host}\n{user}\n{folder}'.encode()).hexdigest()
        _, validity = client.response('UIDVALIDITY')
        generation = validity[0].decode('ascii') if validity and validity[0] else ''
        if not re.fullmatch(r'\d+', generation):
            raise ValueError('The mailbox did not supply a valid UID generation.')
        messages = []
        for uid in data[0].split()[-MAX_MESSAGES:]:
            if stop.is_set():
                raise InterruptedError()
            if not uid.isdigit():
                continue
            status, parts = client.uid('FETCH', uid, f'(BODY.PEEK[]<0.{MAX_BYTES}>)')
            if status != 'OK':
                raise ValueError('A message could not be read. Try again after checking the mailbox.')
            for part in parts:
                if isinstance(part, tuple) and isinstance(part[1], bytes):
                    messages.append(_message(part[1][:MAX_BYTES], origin, generation + ':' + uid.decode('ascii')))
                    break
        return messages
    finally:
        try:
            client.logout()
        except (OSError, imaplib.IMAP4.error):
            pass


class Communications:
    def __init__(self, coordinator, fetcher=fetch_imap):
        self.coordinator = coordinator
        self.fetcher = fetcher
        self.lock = threading.Lock()
        self.active = {}
        self.results = {}
        self.closed = False
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='portfolio-inbox')
        with coordinator._database(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS income_mailboxes (
                account_id TEXT PRIMARY KEY REFERENCES income_accounts(id),
                host TEXT NOT NULL, username TEXT NOT NULL, folder TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS income_messages (
                account_id TEXT NOT NULL REFERENCES income_accounts(id),
                id TEXT NOT NULL, thread_key TEXT NOT NULL, subject TEXT NOT NULL,
                sender TEXT NOT NULL, message_date TEXT NOT NULL, body TEXT NOT NULL,
                received_at TEXT NOT NULL, reviewed INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(account_id,id)
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS income_assignments (
                account_id TEXT NOT NULL REFERENCES income_accounts(id),
                thread_key TEXT NOT NULL, title TEXT NOT NULL, due_date TEXT,
                latest_message TEXT NOT NULL, updated_at TEXT NOT NULL,
                PRIMARY KEY(account_id,thread_key)
            )""")

    def feed_directory(self, account):
        from .runner import _ensure_private_dir
        root = self.coordinator.db_path.parent
        if root.resolve().is_relative_to(self.coordinator.repo) or not re.fullmatch(r'account-[a-f0-9]{32}', account):
            raise ValueError('Notification files require a private franchise directory.')
        return _ensure_private_dir(root / 'notifications' / account, root)

    def read_feed(self, account):
        """Read a bounded snapshot from an owner-connected local integration."""
        from .coordinator import _safe_path
        root = self.feed_directory(account)
        sources = sorted(p for p in root.iterdir() if re.fullmatch(
            r'events(?:-[a-z0-9_-]{1,48})?\.json', p.name))
        if len(sources) > 16:
            raise ValueError('Use up to 16 platform notification files.')
        rows = []
        for source in sources:
            rows.extend(self._feed_rows(account, _safe_path(root, source)))
        if not rows:
            return 0
        with self.coordinator._database(write=True) as db:
            count = db.executemany('INSERT OR IGNORE INTO income_messages VALUES (?,?,?,?,?,?,?,?,?)', rows).rowcount
        if count:
            with self.lock:
                if account not in self.active:
                    self.results[account] = ('complete', f'{count} new platform notifications at {_now()}')
        return count

    @staticmethod
    def _feed_rows(account, path):
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise ValueError('Use an events.json file up to 64 KiB.')
        with path.open('rb') as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError('Notification file exceeds 64 KiB.')
        events = json.loads(raw)
        if not isinstance(events, list) or len(events) > 100:
            raise ValueError('Provide up to 100 notification objects.')
        rows = []
        for item in events:
            keys = {'platform','id','subject','body'}
            if not isinstance(item,dict) or set(item)!=keys or any(
                    not isinstance(item[k],str) or not item[k].strip() for k in keys):
                raise ValueError('Expected platform, id, subject and body strings.')
            key = hashlib.sha256(json.dumps(['local',item['platform'],item['id']]).encode()).hexdigest()
            rows.append((account,key,key,_line(item['subject'],300),'Local feed · '+_line(item['platform'],120),
                         _now(),item['body'][:20000],_now(),0))
        return rows

    def mailbox(self, account):
        with self.coordinator._database() as db:
            row = db.execute('SELECT host,username,folder FROM income_mailboxes WHERE account_id=?',
                             (account,)).fetchone()
        return dict(row) if row else {'host': '', 'username': '', 'folder': 'INBOX'}

    def validate_mailbox(self, host, username, folder, password):
        if _stopped(self.coordinator):
            raise ValueError('Resume Portfolio Manager before checking communications.')
        if self.coordinator.db_path.resolve().is_relative_to(self.coordinator.repo):
            raise ValueError('Mailboxes require private controller storage outside the repository.')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]{0,252}', host) or '..' in host:
            raise ValueError('Enter the mail provider’s IMAP hostname.')
        if not re.fullmatch(r'[^\x00-\x20\x7f(){}%*"]{1,200}', username):
            raise ValueError('Enter the mailbox username.')
        if not re.fullmatch(r'[A-Za-z0-9 _./&+=-]{1,120}', folder):
            raise ValueError('Enter a folder name without quotes or control characters.')
        if not password or len(password) > 1024 or any(ord(char) < 32 for char in password):
            raise ValueError('Enter the provider-supported IMAP password or app password.')

    def check(self, account, host, username, folder, password):
        self.validate_mailbox(host, username, folder, password)
        with self.lock:
            if self.closed or account in self.active:
                raise ValueError('This account already has a check running or the controller has closed.')
            with self.coordinator._database(write=True) as db:
                if not db.execute('SELECT 1 FROM income_accounts WHERE id=?', (account,)).fetchone():
                    raise ValueError('The selected account is unavailable.')
                db.execute("""INSERT INTO income_mailboxes VALUES (?,?,?,?)
                              ON CONFLICT(account_id) DO UPDATE SET host=excluded.host,
                              username=excluded.username,folder=excluded.folder""",
                           (account, host, username, folder))
            stop = self.active[account] = threading.Event()
            self.results[account] = ('running', 'Checking the mailbox…')
            return self.executor.submit(self._fetch, account, host, username, folder, password, stop)

    def _fetch(self, account, host, username, folder, password, stop):
        outcome = ('failed', 'Unable to read the mailbox. Check the connection, IMAP settings, and credentials.')
        try:
            if stop.is_set() or _stopped(self.coordinator):
                raise InterruptedError()
            messages = self.fetcher(host, username, folder, password, stop)
            if stop.is_set() or _stopped(self.coordinator):
                raise InterruptedError()
            with self.coordinator._database(write=True) as db:
                added = self.store(db, account, messages)
            outcome = ('complete', f'{added} new messages saved for review.')
        except InterruptedError:
            outcome = ('interrupted', 'Communication check stopped.')
        except Exception:
            # Provider errors and exception chains can contain mailbox secrets.
            pass
        finally:
            with self.lock:
                self.results[account] = outcome
                self.active.pop(account, None)
        return outcome

    @staticmethod
    def store(db, account, messages):
        return db.executemany("INSERT OR IGNORE INTO income_messages VALUES (?,?,?,?,?,?,?,?,0)",
                              [(account, *message, _now()) for message in messages]).rowcount

    def status(self, account):
        with self.lock:
            return self.results.get(account, ('idle', ''))

    def messages(self, account):
        with self.coordinator._database() as db:
            return [dict(row) for row in db.execute("""SELECT m.*,a.title AS assignment,a.due_date
                FROM income_messages m LEFT JOIN income_assignments a
                ON a.account_id=m.account_id AND a.thread_key=m.thread_key
                WHERE m.account_id=? ORDER BY m.reviewed,m.rowid DESC LIMIT 250""", (account,))]

    def review(self, account, ident):
        with self.coordinator._database(write=True) as db:
            db.execute('UPDATE income_messages SET reviewed=1 WHERE account_id=? AND id=?', (account, ident))

    def save_assignment(self, account, ident, title, due_date=None, *, create_project=False):
        if not isinstance(title, str) or not title.strip() or len(title) > 180 or _line(title, 180) != title.strip():
            raise ValueError('Enter an assignment title on one line.')
        if due_date:
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', due_date):
                raise ValueError('Enter the due date as YYYY-MM-DD.')
            date.fromisoformat(due_date)
        if type(create_project) is not bool:
            raise ValueError('Choose whether to create a private project.')
        if create_project:
            from .private_projects import PrivateProjects, _version
            projects = PrivateProjects(self.coordinator)
            projects._require_private_storage()
        with self.coordinator._database(write=True) as db:
            source = db.execute('SELECT rowid,thread_key FROM income_messages WHERE account_id=? AND id=?',
                                (account, ident)).fetchone()
            if not source:
                raise ValueError('This message is unavailable in the selected account.')
            prior = db.execute("""SELECT m.rowid FROM income_assignments a JOIN income_messages m
                                  ON m.account_id=a.account_id AND m.id=a.latest_message
                                  WHERE a.account_id=? AND a.thread_key=?""", (account, source['thread_key'])).fetchone()
            if prior and prior['rowid'] > source['rowid']:
                raise ValueError('A newer message already updated this assignment. Review that message to edit it.')
            db.execute("""INSERT INTO income_assignments VALUES (?,?,?,?,?,?)
                          ON CONFLICT(account_id,thread_key) DO UPDATE SET title=excluded.title,
                          due_date=excluded.due_date,latest_message=excluded.latest_message,
                          updated_at=excluded.updated_at""",
                       (account, source['thread_key'], title.strip(), due_date or None, ident, _now()))
            db.execute('UPDATE income_messages SET reviewed=1 WHERE account_id=? AND id=?', (account, ident))
            if create_project:
                linked = db.execute('SELECT id FROM private_account_projects WHERE account_id=? AND thread_key=?',
                                    (account, source['thread_key'])).fetchone()
                if linked:
                    return linked['id']
                assignment = projects._source(db, account, source['thread_key'])
                return projects._insert(db, account, source['thread_key'], title.strip(), due_date or None,
                                        _version(assignment))

    def stop_all(self):
        with self.lock:
            for stop in self.active.values():
                stop.set()

    def close(self):
        with self.lock:
            self.closed = True
        self.stop_all()
        self.executor.shutdown(wait=False)
