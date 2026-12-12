"""One asynchronous model discovery cache per controller host."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from time import monotonic

from portfolio_autopilot.codex_relay.diagnostics import sanitize


class ModelCatalog:
    def __init__(self, discover, *, ttl=900, coordinator=None):
        self.coordinator = coordinator
        self.preferences = {}
        if coordinator is not None:
            with coordinator._database(write=True) as db:
                db.execute('CREATE TABLE IF NOT EXISTS model_preferences(scope TEXT PRIMARY KEY, model TEXT NOT NULL, effort TEXT NOT NULL)')
        self.discover = discover
        self.ttl = ttl
        self.lock = Lock()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="portfolio-model-catalog")
        self.cancelled = Event()
        self.models = {}
        self.status = "idle"
        self.error = ""
        self.updated = None
        self.generation = 0

    def preference(self, scope):
        if scope is None:
            return '', ''
        if self.coordinator is None:
            return self.preferences.get(scope, ('', ''))
        with self.coordinator._database() as db:
            row = db.execute('SELECT model,effort FROM model_preferences WHERE scope=?', (str(scope),)).fetchone()
        return (row['model'], row['effort']) if row else ('', '')

    def save_preference(self, scope, model, effort):
        if scope is None:
            return
        if self.coordinator is None:
            self.preferences[scope] = (model, effort)
            return
        with self.coordinator._database(write=True) as db:
            db.execute('INSERT INTO model_preferences VALUES (?,?,?) ON CONFLICT(scope) DO UPDATE SET model=excluded.model,effort=excluded.effort',
                       (str(scope), model, effort))

    def snapshot(self):
        with self.lock:
            return self.status, dict(self.models), self.error, self.generation

    def refresh(self, *, force=False):
        with self.lock:
            if self.cancelled.is_set() or self.status == "loading":
                return False
            if not force and (self.status == "failed" or
                              self.updated is not None and monotonic() - self.updated < self.ttl):
                return False
            self.status = "loading"
            self.error = ""
            self.generation += 1
            self.executor.submit(self._load)
            return True

    def _load(self):
        try:
            models = self.discover(self.cancelled)
            if self.cancelled.is_set():
                return
            self.record(models)
        except Exception as exc:
            with self.lock:
                self.status = "failed"
                self.error = sanitize(exc)[:400]
                self.generation += 1

    def record(self, models):
        with self.lock:
            if self.cancelled.is_set():
                return
            self.models = dict(models)
            self.updated = monotonic()
            self.status = "ready"
            self.error = ""
            self.generation += 1

    def close(self):
        with self.lock:
            self.cancelled.set()
        self.executor.shutdown(wait=False, cancel_futures=True)
