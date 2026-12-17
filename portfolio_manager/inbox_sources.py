"""Franchise-scoped, recurring inbox sources. Secrets and running checks stay in memory."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Event
from uuid import uuid4
import json

from .website_inbox import BrowserCapacity, CheckProblem, ProfileBusy, messages, validate_page
from .runner import SENSITIVE_TEXT
from .research import _stopped


class Website:
    fields = ('url', 'selector')
    title = 'Website notifications'
    secret = False

    @staticmethod
    def validate(host, config, password):
        config['url'] = validate_page(config['url'])
        if len(config['selector']) > 300 or SENSITIVE_TEXT.search(config['selector']):
            raise ValueError('Use a short CSS selector without secrets.')

    @staticmethod
    def read(host, account, config, label, stop, password):
        rows = host.account_browsers.notification_rows(account, stop=stop, **config)
        return list(messages(config['url'], label, rows))


class Email:
    fields = ('host', 'username', 'folder')
    title = 'Email (IMAP)'
    secret = True

    @staticmethod
    def validate(host, config, password):
        host.communications.validate_mailbox(password=password, **config)
        config['host'] = config['host'].lower()

    @staticmethod
    def read(host, account, config, label, stop, password):
        if not password:
            raise CheckProblem('Authorize this email for the session.')
        rows = host.communications.fetcher(config['host'],config['username'],config['folder'],password,stop)
        return [(key,thread,subject,label+' - '+sender,date,body)
                for key,thread,subject,sender,date,body in rows]


class LocalFeed:
    fields = ()
    title = 'Local notification feeds'
    secret = False

    @staticmethod
    def validate(host, config, password):
        pass

    @staticmethod
    def read(host, account, config, label, stop, password):
        return host.communications.feed_items(account)


PROVIDERS = {'website':Website, 'email':Email, 'feed':LocalFeed}


class InboxSources:
    def __init__(self, scheduler):
        self.scheduler = scheduler
        self.coordinator = scheduler.coordinator
        self.host = scheduler.host
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='inbox-sources')
        self.active = {}
        self.secrets = {}
        with self.coordinator._database(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS inbox_sources (
                id TEXT PRIMARY KEY, account TEXT NOT NULL REFERENCES income_accounts(id),
                kind TEXT NOT NULL, label TEXT NOT NULL, config TEXT NOT NULL, minutes INTEGER NOT NULL,
                enabled INTEGER NOT NULL, due REAL NOT NULL, detail TEXT NOT NULL,
                UNIQUE(account,kind,config))""")

    def list(self, account):
        with self.coordinator._database() as db:
            return [dict(r, config=json.loads(r['config'])) for r in db.execute(
                'SELECT * FROM inbox_sources WHERE account=? ORDER BY rowid', (account,))]

    def connect(self, account, kind, label, *, minutes=15, password='', **config):
        label = ' '.join(label.split())
        if not label or len(label)>100 or SENSITIVE_TEXT.search(label):
            raise ValueError('Enter a short source name without secrets.')
        if type(minutes) is not int or not 1 <= minutes <= 1440:
            raise ValueError('Choose an interval between 1 and 1440 minutes.')
        if self.coordinator.db_path.resolve().is_relative_to(self.coordinator.repo):
            raise ValueError('Inbox connections require private controller storage.')
        provider = PROVIDERS.get(kind)
        if not provider or set(config) != set(provider.fields):
            raise ValueError('Choose a supported source and supply its connection settings.')
        provider.validate(self.host, config, password)
        payload = json.dumps(config, sort_keys=True)
        with self.scheduler.dispatch_lock:
            with self.coordinator._database(write=True) as db:
                if not db.execute("SELECT 1 FROM income_accounts WHERE id=? AND status IN ('planning','active')",
                                  (account,)).fetchone():
                    raise ValueError('Choose an active franchise.')
                row = db.execute('SELECT id FROM inbox_sources WHERE account=? AND kind=? AND config=?',
                                 (account,kind,payload)).fetchone()
                ident = row[0] if row else uuid4().hex
                db.execute("""INSERT OR REPLACE INTO inbox_sources VALUES (?,?,?,?,?,?,1,0,'Ready')""",
                           (ident,account,kind,label,payload,minutes))
            self._cancel(account,ident)
            if provider.secret:
                self.secrets[ident] = password
        self.scheduler.wake.set()
        return ident

    def _cancel(self, account, ident=None):
        running = self.active.get(account)
        if running and (ident is None or running[0]==ident):
            running[1].set()

    def change(self, account, ident, action):
        with self.scheduler.dispatch_lock:
            with self.coordinator._database(write=True) as db:
                if action=='remove':
                    result = db.execute('DELETE FROM inbox_sources WHERE account=? AND id=?',(account,ident))
                elif action in ('pause','resume','check'):
                    if action=='check' and (_stopped(self.coordinator) or not self.scheduler.manager(account)['enabled']):
                        raise ValueError('Enable the autonomous manager and resume Portfolio Manager first.')
                    result = db.execute("""UPDATE inbox_sources SET enabled=?,due=0,detail=?
                        WHERE account=? AND id=? AND (enabled=1 OR ?!='check')""",
                        (action!='pause','Paused' if action=='pause' else 'Ready',account,ident,action))
                else:
                    raise ValueError('Unknown source action.')
                if not result.rowcount:
                    raise ValueError('Select an available source.')
            if action in ('remove','pause'):
                self._cancel(account,ident)
                self.secrets.pop(ident,None)
        self.scheduler.wake.set()

    def stop(self, account=None):
        with self.scheduler.dispatch_lock:
            if account is None:
                self.secrets.clear()
                for key in self.active:
                    self._cancel(key)
            else:
                self._cancel(account)
                for row in self.list(account):
                    self.secrets.pop(row['id'],None)

    def close(self):
        self.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def _allowed(db, row):
        return db.execute("""SELECT 1 FROM inbox_sources s JOIN manager_settings m ON m.account_id=s.account
            JOIN income_accounts a ON a.id=s.account
            WHERE s.id=? AND s.account=? AND s.enabled=1 AND m.enabled=1 AND a.status IN ('planning','active')""",
            (row['id'],row['account'])).fetchone()

    def tick(self, now):
        # Called under the dispatch lock. Serialize a franchise's checks so two
        # sites never compete for the same signed-in browser profile.
        for account, (_, _, future) in list(self.active.items()):
            if future.done():
                del self.active[account]
                if future.result():
                    self.scheduler.notify()
        if len(self.active) >= 2:
            return True
        with self.coordinator._database() as db:
            rows = db.execute("""SELECT s.* FROM inbox_sources s
                JOIN manager_settings m ON m.account_id=s.account JOIN income_accounts a ON a.id=s.account
                WHERE m.enabled=1 AND s.enabled=1 AND a.status IN ('planning','active') AND s.due<=?
                ORDER BY s.due,s.rowid""",(now,)).fetchall()
        for row in rows:
            account = row['account']
            if account in self.active:
                continue
            stop = Event()
            future = self.pool.submit(self._check,dict(row),stop,self.secrets.get(row['id']))
            self.active[account] = (row['id'],stop,future)
            future.add_done_callback(lambda _: self.scheduler.wake.set())
            if len(self.active)>=2:
                break
        return bool(self.active)

    def _check(self, row, stop, password):
        account, ident = row['account'], row['id']
        inbox = self.host.communications
        delay = row['minutes'] * 60
        result = None
        with self.coordinator._database() as db:
            if stop.is_set() or not self._allowed(db,row) or _stopped(self.coordinator):
                return 0
        try:
            config = json.loads(row['config'])
            provider = PROVIDERS[row['kind']]
            result = provider.read(self.host,account,config,row['label'],stop,password)
        except BrowserCapacity:
            delay = 60
            detail = 'Waiting for memory or a browser slot. Retrying in one minute.'
        except ProfileBusy:
            delay = 60
            detail = 'Franchise browser in use. Retrying in one minute.'
        except CheckProblem as error:
            detail = str(error)
        except Exception:
            detail = 'Check failed. Review sign-in, connection settings and available resources.'
        count = 0
        with self.coordinator._database(write=True) as db:
            control = self.coordinator._control(db)
            if stop.is_set() or control['stopped'] or control['emergency'] or not self._allowed(db,row):
                return 0
            if result is not None:
                count = inbox.store(db, account, result)
                detail = f'{count} new items from {len(result)} rows.'
            now = self.scheduler.clock()
            status = datetime.fromtimestamp(now).strftime('%Y-%m-%d %H:%M')+' · '+detail
            db.execute('UPDATE inbox_sources SET due=?,detail=? WHERE id=?',(now+delay,status,ident))
        if count:
            with inbox.lock:
                if account not in inbox.active:
                    inbox.results[account] = ('complete', row['label']+' · '+status)
        return count
