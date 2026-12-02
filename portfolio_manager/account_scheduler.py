"""Owner-configured recurring work in the local Portfolio Manager controller."""
import json
import sqlite3
from threading import Event, Lock, Thread
from time import time
from uuid import uuid4

from .research import _stopped


SCHEDULE_TYPES = {'performance': 'Financial performance snapshot',
                  'content': 'Content performance snapshot',
                  'research': 'Public account research (Codex)',
                  'mail': 'Read-only mailbox check'}


class AccountScheduler:
    def __init__(self, host, *, clock=time):
        self.host = host
        self.coordinator = host.coordinator
        self.clock = clock
        self.mail = {}
        self.mail_runs = {}
        self.lock = Lock()
        self.wake = Event()
        self.closed = Event()
        self.thread = None
        self.notify = lambda: None
        with self.coordinator._database(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS account_schedules (
                account_id TEXT NOT NULL REFERENCES income_accounts(id), kind TEXT NOT NULL,
                hours INTEGER NOT NULL, enabled INTEGER NOT NULL, next_due REAL,
                PRIMARY KEY(account_id,kind)
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS account_schedule_runs (
                id TEXT PRIMARY KEY, account_id TEXT NOT NULL, kind TEXT NOT NULL,
                started REAL NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL, report TEXT
            )""")
            db.execute("""UPDATE account_schedule_runs SET status='interrupted',detail=?
                          WHERE status='starting' OR (status='running' AND kind!='research')""",
                       ('The controller closed during this occurrence.',))

    def configure(self, account, kind, *, hours, enabled):
        if kind not in SCHEDULE_TYPES or type(hours) is not int or not 1 <= hours <= 8760 or type(enabled) is not bool:
            raise ValueError('Choose a schedule and interval between 1 and 8760 hours.')
        if enabled and kind == 'content' and not self.host.content_history.supports(account):
            raise ValueError('Choose an Audience & Content account for this schedule.')
        with self.coordinator._database(write=True) as db:
            if not db.execute('SELECT 1 FROM income_accounts WHERE id=?', (account,)).fetchone():
                raise ValueError('Select an ongoing account.')
            current = db.execute('SELECT * FROM account_schedules WHERE account_id=? AND kind=?',
                                 (account, kind)).fetchone()
            if current and current['hours'] == hours and bool(current['enabled']) == enabled:
                return
            db.execute("""INSERT INTO account_schedules VALUES (?,?,?,?,?)
                          ON CONFLICT(account_id,kind) DO UPDATE
                          SET hours=excluded.hours, enabled=excluded.enabled, next_due=excluded.next_due""",
                       (account, kind, hours, int(enabled), self.clock() + hours * 3600 if enabled else None))
        self.wake.set()

    def authorize_mail(self, account, password):
        mailbox = self.host.communications.mailbox(account)
        if not mailbox['host'] or not mailbox['username']:
            raise ValueError('Use Check communications to set up the account mailbox first.')
        if not isinstance(password, str) or not password or len(password) > 1024 or any(ord(char) < 32 for char in password):
            raise ValueError('Enter an IMAP password or app password.')
        with self.lock:
            self.mail[account] = (mailbox, password)

    def settings(self, account):
        with self.coordinator._database() as db:
            schedules = {row['kind']: dict(row) for row in db.execute(
                'SELECT * FROM account_schedules WHERE account_id=?', (account,))}
            recent = {}
            for kind in SCHEDULE_TYPES:
                row = db.execute("""SELECT * FROM account_schedule_runs WHERE account_id=? AND kind=?
                                    ORDER BY rowid DESC LIMIT 1""", (account, kind)).fetchone()
                if row:
                    recent[kind] = dict(row)
        return schedules, recent

    def run_now(self, account, kind):
        with self.coordinator._database(write=True) as db:
            control = self.coordinator._control(db)
            if control['stopped'] or control['emergency']:
                raise ValueError('Resume Portfolio Manager before running scheduled work.')
            if db.execute("""SELECT 1 FROM account_schedule_runs WHERE account_id=? AND kind=?
                             AND status IN ('starting','running')""", (account, kind)).fetchone():
                raise ValueError('This scheduled action is already running.')
            change = db.execute("""UPDATE account_schedules SET next_due=? WHERE account_id=? AND kind=?
                                   AND enabled=1""", (self.clock(), account, kind))
            if not change.rowcount:
                raise ValueError('Enable this schedule before running it.')
        self.wake.set()

    def _finish(self, run, status, detail, report=None, *, inform=False, disable=False):
        with self.coordinator._database(write=True) as db:
            db.execute('UPDATE account_schedule_runs SET status=?,detail=?,report=? WHERE id=?',
                       (status, detail, report, run['id']))
            if disable:
                db.execute("""UPDATE account_schedules SET enabled=0,next_due=NULL
                              WHERE account_id=? AND kind=? AND next_due=
                              (SELECT started FROM account_schedule_runs WHERE id=?)+hours*3600""",
                           (run['account_id'], run['kind'], run['id']))
        if inform:
            self.notify()

    def _start_due(self, now):
        with self.coordinator._database(write=True) as db:
            control = self.coordinator._control(db)
            if control['stopped'] or control['emergency']:
                return None
            schedule = db.execute("""SELECT s.* FROM account_schedules s WHERE s.enabled=1 AND s.next_due<=?
                AND NOT EXISTS(SELECT 1 FROM account_schedule_runs r WHERE r.account_id=s.account_id
                    AND r.kind=s.kind AND r.status IN ('starting','running'))
                ORDER BY s.next_due,s.account_id,s.kind LIMIT 1""", (now,)).fetchone()
            if not schedule:
                return None
            ident = uuid4().hex
            db.execute('INSERT INTO account_schedule_runs VALUES (?,?,?,?,?,?,NULL)',
                       (ident, schedule['account_id'], schedule['kind'], now, 'starting', 'Starting scheduled work.'))
            db.execute('UPDATE account_schedules SET next_due=? WHERE account_id=? AND kind=?',
                       (now + schedule['hours'] * 3600, schedule['account_id'], schedule['kind']))
            return {**dict(schedule), 'id': ident}

    def _dispatch(self, run):
        account, kind = run['account_id'], run['kind']
        selection = account.replace('-', ':', 1)
        if self.closed.is_set() or _stopped(self.coordinator):
            self._finish(run, 'interrupted', 'Portfolio Manager was stopped before dispatch.')
        elif kind == 'performance':
            report = self.host.finances.report(selection)
            report.pop('rows')
            self._finish(run, 'complete', 'A private financial performance snapshot is available.',
                         json.dumps(report), inform=True)
        elif kind == 'content':
            if not self.host.content_history.supports(account):
                self._finish(run, 'needs input', 'The content account is unavailable.', inform=True, disable=True)
                return
            platforms = self.host.content_history.summary(account)
            self._finish(run, 'complete', 'A private content performance snapshot is available.',
                         json.dumps(platforms), inform=True)
        elif kind == 'research':
            latest = self.host.research.latest(selection)
            if latest and latest['status'] in {'queued', 'running'}:
                self._finish(run, 'deferred', 'An account research run is already active.')
                return
            row = self.host.income_accounts.get(account)
            _, niches = self.coordinator._catalog()
            niche = next((item for item in niches if row and item['id'] == row['niche_id']), None)
            if not niche:
                self._finish(run, 'needs input', 'Select an active niche for this account.', inform=True, disable=True)
                return
            self.host.research.start_account(selection, 'business_portfolio/niches/' + niche['path'],
                                             budget='0', review_only=True, run_id=run['id'])
            self._finish(run, 'running', 'Public account research is queued.')
        else:
            if self.host.communications.status(account)[0] == 'running':
                self._finish(run, 'deferred', 'An account mailbox check is already active.')
                return
            with self.lock:
                authorised = self.mail.get(account)
            saved = self.host.communications.mailbox(account)
            if not authorised or authorised[0] != saved:
                self._finish(run, 'needs input', 'Authorise this mailbox for the current session and re-enable its schedule.',
                             inform=True, disable=True)
                return
            self.mail_runs[run['id']] = self.host.communications.check(account, password=authorised[1], **saved)
            self._finish(run, 'running', 'Read-only mailbox check in progress.')

    def tick(self):
        """Reconcile live jobs, then dispatch at most one due occurrence."""
        if self.closed.is_set():
            return False
        now = self.clock()
        with self.coordinator._database() as db:
            rows = db.execute("SELECT * FROM account_schedule_runs WHERE status='running'").fetchall()
            due = db.execute('SELECT 1 FROM account_schedules WHERE enabled=1 AND next_due<=? LIMIT 1',
                             (now,)).fetchone()
        for run in rows:
            if run['kind'] == 'research':
                status = self.host.research.run_status(run['id'])
                if not status:
                    self._finish(run, 'interrupted', 'The prior research run is unavailable.')
                elif status['status'] not in {'queued', 'running'}:
                    self._finish(run, status['status'], status['detail'], status['report'], inform=True,
                                 disable=status['status'] == 'failed')
            else:
                future = self.mail_runs.get(run['id'])
                if future and future.done():
                    del self.mail_runs[run['id']]
                    status, detail = future.result()
                    self._finish(run, status, detail, inform=status == 'failed' or (
                        status == 'complete' and not detail.startswith('0 ')), disable=status == 'failed')
        run = self._start_due(now) if due else None
        if run:
            try:
                self._dispatch(run)
            except (OSError, RuntimeError, ValueError, sqlite3.Error):
                if self.closed.is_set() or _stopped(self.coordinator):
                    self._finish(run, 'interrupted', 'Portfolio Manager stopped during dispatch.')
                else:
                    self._finish(run, 'needs input', 'Unable to start this occurrence. Review the account and try again.',
                                 inform=True, disable=True)
        return bool(rows or run)

    def start(self, notify):
        if self.thread is not None:
            return
        self.notify = notify
        self.thread = Thread(target=self._loop, daemon=True, name='portfolio-schedules')
        self.thread.start()

    def _loop(self):
        while not self.closed.is_set():
            self.wake.clear()
            try:
                active = self.tick()
            except (OSError, RuntimeError, ValueError, sqlite3.Error):
                active = False
            self.wake.wait(3 if active else 30)

    def forget_mail(self):
        with self.lock:
            self.mail.clear()

    def close(self):
        self.closed.set()
        self.forget_mail()
        self.wake.set()
        if self.thread:
            self.thread.join(timeout=3)
